# NexusForge — Project Details and Implementation

Architecture reference for contributors. Describes every major subsystem, key design decisions, and extension points.

---

## Architecture Overview

```
CLI (Typer)  ←── nexus plan / start / approve / why / ...
    └── Orchestrator (asyncio event loop + state machine)
            ├── PlannerAgent    reads project tree + existing code → plans
            ├── DeveloperAgent  reads context → generates code → writes files
            ├── ReviewerAgent   reads written files → reviews real code
            ├── QAAgent         runs test_command OR LLM validation
            └── MemoryAgent     appends decisions/reflections; answers queries
                    │
                    └── codeops.py  (project scan, LLM parse, file write, test runner)
                    └── persistence/  (atomic YAML R/W, advisory locking)
                    └── .nexus/       (state directory)
                    └── <project dir>  (real code files written by Developer)
```

The orchestrator is the central coordinator. It owns all structured-state writes to `.nexus/*.yaml`. Agents are concurrent message processors: they read from their inbox, interact with the real filesystem (project files and `.nexus/`), and publish results to the shared outbox.

---

## Code Operations (`codeops.py`)

`src/nexusforge/codeops.py` is the layer between agents and the real project filesystem. Every operation that touches the project directory goes through this module.

### Project scanning

```python
scan_project_tree(project_dir, max_files=200) -> list[Path]
```

Returns relative paths of non-binary source files. Excludes: `.nexus/`, `.git/`, `.venv/`, `venv/`, `__pycache__/`, `node_modules/`, `dist/`, `build/`, `target/`, and binary extensions (`.pyc`, `.so`, `.jar`, images, archives).

```python
read_key_files(project_dir) -> str
```

Reads `README.md`, `pyproject.toml`, `Cargo.toml`, `package.json`, `Makefile`, etc. — files that describe project architecture and conventions. Truncated at 2000 chars each.

```python
select_context_files(project_dir, file_paths, keywords, max_files=8) -> list[Path]
extract_keywords(text) -> list[str]
read_context_files(project_dir, file_paths, max_chars_per_file=3000) -> str
```

Keyword-based file selection from the scanned tree. Keywords are extracted from task title and description by stripping stop words and short tokens. Scored by keyword match frequency; falls back to first N files if no matches.

### LLM output parsing

```python
parse_llm_code_response(text) -> list[tuple[str, str]]
```

Extracts `(file_path, content)` pairs from the structured Developer output format:

```
## FILE: relative/path/to/file.py
```python
# complete file content
```
```

Uses regex to find every `## FILE:` marker followed by a fenced code block. Returns an empty list if the LLM produced no structured output (backward-compatible with simulation mode).

### File writing

```python
write_code_files(project_dir, files) -> list[Path]
```

Validates each path against `project_dir.resolve()` before writing. Raises `AgentError` on path traversal attempt. Creates parent directories. Returns list of written absolute paths.

### Task manifest

```python
save_task_manifest(nexus_dir, task_id, written_files, project_dir) -> None
load_task_manifest(nexus_dir, task_id) -> list[str]
```

Developer saves a YAML manifest to `.nexus/task_files/<task-id>.yaml` listing written relative paths. QA and Reviewer read this to know exactly which files to validate and review.

### Test execution

```python
run_test_command(project_dir, command, timeout=300.0) -> tuple[bool, str]
```

Splits `command` on whitespace and runs via `asyncio.create_subprocess_exec` (`shell=False` — no shell injection). Captures combined stdout+stderr. Returns `(exit_code == 0, output)`. Handles `TimeoutError`, `FileNotFoundError`, and `OSError` gracefully — always returns a result tuple, never raises.

---

## Agent Implementation Details

### PlannerAgent

Before planning, the Planner builds full project context:
1. `scan_project_tree` — get full file list
2. `read_key_files` — README, manifests
3. `select_context_files` with task keywords — up to 5 relevant existing files
4. `read_context_files` — actual file content
5. `query_memory(kinds=[REFLECTION])` — past lessons from reflection.log

The LLM prompt includes the file tree, key project files, and relevant code before asking for a planning response. The plan is stored as a DECISION memory event.

### DeveloperAgent

Full context build (same as Planner, up to `max_context_files`=8). Prompts the LLM with explicit output format instructions and parses the response via `parse_llm_code_response`. Writes parsed files via `write_code_files`. Saves manifest via `save_task_manifest`. If the LLM returns no structured file blocks (e.g. FakeProvider in tests), logs a warning and proceeds to REVIEW with 0 files written — the state machine still works.

### QAAgent — dual mode

**Real mode** (`test_command` is non-empty):
- Reads manifest to know what was written
- Runs `test_command` via `run_test_command`
- Pass/fail from process exit code
- Appends to `qa.log`

**Simulation mode** (`test_command` is empty):
- Reads manifest, loads file content via `read_context_files`
- Calls LLM with actual code to validate quality
- Pass/fail from presence of failure keywords in LLM response

Both modes publish `QAResult` and emit `REFLECTION` on failure.

### ReviewerAgent

- Reads manifest via `load_task_manifest`
- Loads file content via `read_context_files` (up to 4000 chars per file)
- Prompts LLM with real code content + structured checklist
- Review document lists files reviewed explicitly — creates audit trail
- Approved → `TaskTransitionRequest(DONE)`
- Rejected → `TaskTransitionRequest(IN_PROGRESS)` + REFLECTION memory event

---

## Concurrency Model

### Agent-level concurrency

Each agent processes up to `_MAX_CONCURRENT` (default: 3) messages simultaneously. `AgentBase.run()` dispatches each inbox message as an independent `asyncio.Task` gated by a shared `asyncio.Semaphore`:

```python
sem = asyncio.Semaphore(self._MAX_CONCURRENT)

async def _safe_handle(message, sem):
    async with sem:
        await self.handle(message)   # includes actual file I/O

task = asyncio.create_task(_safe_handle(message, sem))
```

Three tasks can be having their code written simultaneously by the Developer, three test suites can be running in parallel under QA, etc.

On `ShutdownSignal`, the loop stops accepting new messages and `asyncio.gather(*pending)` drains all in-flight tasks — no file writes are abandoned mid-way.

### Task dependency dispatch

```python
done_ids = {t.id for t in tasks if t.state == TaskState.DONE}
for task in tasks:
    if task.state == TaskState.DEFINED and task.id not in self._in_flight:
        if all(dep in done_ids for dep in task.depends_on):
            dispatch(task)  # planner_inbox.put(TaskAssignment)
```

`Task.depends_on: list[str]` — set by `nexus plan` from LLM-detected sequential requirements, or manually in `tasks.yaml`. Independent tasks dispatch immediately and run in parallel.

### LLM error handling

All provider errors are caught in `AgentBase._complete_or_block()`:

```python
try:
    return await self._provider.complete(messages, max_tokens=max_tokens)
except ProviderError as exc:
    reason = (
        "LLM auth failed — check API key: ..."
        if isinstance(exc, ProviderAuthError)
        else "LLM unavailable after retries: ..."
    )
# Publish TaskTransitionRequest(BLOCKED, reason=reason)
return None
```

`RetryingProvider` handles rate limits and transient errors with exponential backoff + jitter (`secrets.randbelow` for uniform distribution) before any error reaches `_complete_or_block`. Auth errors bypass retries immediately.

---

## Path Safety

`AgentBase._require_safe_path(path)` validates that any path an agent touches resolves within `_project_dir` (= `nexus_dir.parent`). This prevents path traversal attacks where a malicious task title could trick the Developer into writing to `/etc/passwd` or similar.

`codeops.write_code_files` also independently validates paths via `target.relative_to(project_dir.resolve())`. Defense-in-depth: two layers, both raise `AgentError` on violation.

---

## Event-Driven Loop

The orchestrator uses `_SignalingQueue` — a subclass of `asyncio.Queue` that signals an `asyncio.Event` on every `put()`. The main loop waits on that event instead of sleeping a fixed interval:

```python
activity.clear()
with contextlib.suppress(TimeoutError):
    await asyncio.wait_for(activity.wait(), timeout=_POLL_INTERVAL)
```

The loop wakes immediately when an agent publishes a result, without polling delay. On Windows where each `fsync` costs 10–50ms, the 50ms `_POLL_INTERVAL` cap prevents unnecessary work.

---

## Persistence Layer

### `persistence/atomic.py`

| Function | Behaviour |
|---|---|
| `atomic_write_text(path, content)` | Write to `<path>.tmp.<pid>`, flush, fsync, `os.replace` |
| `atomic_write_yaml(path, data)` | Serialize as YAML then `atomic_write_text` |
| `append_yaml_doc(path, doc)` | Acquire advisory lock, append `---\n<doc>`, flush, fsync, release |

A process killed between `open()` and `os.replace()` leaves a `.tmp.*` orphan — the target is never corrupted. Advisory locking prevents concurrent appends from interleaving.

### `persistence/locking.py`

Cross-platform advisory locking via `open(path + ".lock", O_CREAT | O_EXCL)` with exponential backoff. `O_EXCL` is atomic on both POSIX and NTFS. Timeout raises `LockTimeoutError`.

---

## Domain Models (Pydantic v2)

| File | Model | Key fields |
|---|---|---|
| `task.py` | `Task` | `id (NF-N)`, `state`, `feature_id`, `blocked_reason`, `depends_on`, `acceptance_criteria` |
| `feature.py` | `Feature` | `id (NF-FN)`, `state`, `task_ids`, `delivery_id` |
| `delivery.py` | `Delivery` | `id (NF-DN)`, `state`, `feature_ids` |
| `approval.py` | `Approval` | `entity_id`, `entity_type (feature\|delivery)`, `verdict`, `timestamp` |
| `memory_event.py` | `MemoryEvent` | `kind`, `summary`, `issue`, `corrective_action`, `related_task_ids` |
| `progress_event.py` | `ProgressEvent` | `entity_id`, `from_state`, `to_state`, `reason` |
| `messages.py` | `AgentMessage` | discriminated union on `kind` field |

`Task.depends_on: list[str]` — task IDs that must reach DONE before this task is dispatched. `Task.acceptance_criteria: list[str]` — included in Developer prompt so the LLM knows exactly what to test.

---

## State Machines

### Task

```
defined → in_progress → review → done
    ↕           ↕
 blocked     blocked
```

`done` requires a passing QA run. Every transition writes a `ProgressEvent` to `progress.yaml`.

### Feature

```
planned → dev_complete → ready_for_test → completed
```

Guards: `dev_complete` when all tasks `done|review`; `ready_for_test` when all tasks `done`; `completed` when all tasks `done` + `Approval(approved)`.

### Delivery

```
planned → in_progress → pending_approval → released
```

Guards: `released` when all features `completed` + `Approval(approved)`.

All illegal transitions raise `IllegalTransitionError` (CLI exit 2).

---

## Agent Message Bus

`AgentMessage` is a pydantic v2 discriminated union on `kind`:

| Kind | Payload | Direction |
|---|---|---|
| `task_assignment` | `task_id` | Orchestrator → agent inbox |
| `task_transition_request` | `task_id`, `to_state`, `reason`, `assigned_to` | Agent → orchestrator |
| `memory_write_request` | `MemoryEvent` | Any agent → Memory inbox |
| `log_write_request` | `log_path`, `content` | Any agent → Memory inbox |
| `shutdown_signal` | — | Orchestrator → all agent inboxes |
| `qa_result` | `task_id`, `passed`, `log_entry` | QA → orchestrator |

---

## Provider Abstraction

```python
class LLMProvider(ABC):
    async def complete(self, messages, *, max_tokens, temperature=0.0, stop=None) -> CompletionResult
    def name(self) -> str
```

| Class | Package | Role |
|---|---|---|
| `OpenAIProvider` | `openai` | GPT-4o and variants |
| `AnthropicProvider` | `anthropic` | Claude models |
| `LocalProvider` | `httpx` | Ollama-compatible HTTP API |
| `FakeProvider` | built-in | Deterministic test responses; records `last_prompt` for assertion |
| `RetryingProvider` | built-in | Wraps any provider with exponential backoff + jitter |

`FakeProvider.last_prompt` stores the last user message content — used in tests to assert that reflection summaries appear in Planner prompts, file content appears in Reviewer prompts, etc.

---

## Configuration Fields

`NexusConfig` (pydantic model in `config.py`):

| Field | Type | Default | Purpose |
|---|---|---|---|
| `phase` | int 1–6 | 1 | Feature gating |
| `model_provider` | str | `anthropic` | LLM backend |
| `model_name` | str | `claude-opus-4-7` | Model identifier |
| `max_context_tokens` | int | 200000 | Token budget cap |
| `request_timeout_seconds` | int | 120 | Per-request HTTP timeout |
| `retry_max_attempts` | int | 3 | Provider retry count |
| `retry_backoff_base` | float | 2.0 | Exponential base (seconds) |
| `retry_backoff_max` | float | 30.0 | Backoff cap (seconds) |
| `local_base_url` | str | `http://localhost:11434` | Ollama endpoint |
| `test_command` | str | `""` | QA real test command; empty = LLM simulation |
| `max_context_files` | int 1–50 | 8 | Existing files per agent prompt |

---

## Security Design

| Concern | Mitigation |
|---|---|
| Secret leakage | API keys only from env vars or keyring; never in `.nexus/`; redacted from logs via `SecretRedactingFilter` |
| Path traversal | `_require_safe_path` in `AgentBase` + `write_code_files` in `codeops` — both validate against `project_dir.resolve()` |
| Shell injection | All subprocess calls use `shell=False` with argument lists (including `test_command.split()`) |
| HTTPS enforcement | `local_base_url` validator rejects non-localhost `http://` URLs |
| Supply chain | `pip-audit` in CI on every push |
| Code scanning | `bandit -r src/` in CI; zero Medium/High findings |

---

## Testing Strategy

| Layer | Location | What it covers |
|---|---|---|
| Unit | `tests/unit/` | All logic with `tmp_path` + `FakeProvider`; no real LLM |
| Integration | `tests/integration/` | Subprocess spawn, real filesystem, concurrency, crash recovery |

Key test files:

| File | Tests |
|---|---|
| `test_codeops.py` | `scan_project_tree`, `parse_llm_code_response`, `write_code_files`, `run_test_command`, manifest system |
| `test_agents.py` | Concurrent processing (`_SlowProvider` deadlock test), `_complete_or_block` error handling, path guard |
| `test_orchestrator.py` | Full task lifecycle, progress events, dependency dispatch, state ownership |
| `test_plan_command.py` | `_extract_plan_json` (all 3 strategies), `nexus plan` CLI integration with mock provider |
| `test_contention.py` | 5 processes × 20 appends — zero data loss assertion |
| `test_crash_recovery.py` | Kill-9 at write boundary, corrupted YAML detection |
| `test_performance.py` | 10k-task list budget, orchestrator noop budget (platform-adjusted) |

---

## Phase History

| Phase | Status | Summary |
|---|---|---|
| 1 — Foundation | Complete | Scaffold, config, models, atomic I/O, CLI (version/doctor/init) |
| 2 — Orchestration | Complete | asyncio loop, AgentBase, Planner + Developer, task lifecycle |
| 3 — Memory | Complete | MemoryAgent, memory.log, reflection.log, tag/substring query |
| 4 — Agile Workflow | Complete | Reviewer + QA agents, feature/delivery lifecycles, approval gates |
| 5 — Providers & Auth | Complete | OpenAI/Anthropic/Local providers, RetryingProvider, keyring support |
| 6 — Hardening | Complete | Event-driven loop, cross-platform CI, crash recovery, contention tests, perf budgets, bandit/pip-audit |
| Post-6 additions | Complete | `nexus plan`, `feature/delivery create`, concurrent agents, task dependencies, `_complete_or_block`, real code generation via `codeops.py` |

Phase advancement requires human edit of `.nexus/config.yaml::phase`. No CLI command for phase changes.
