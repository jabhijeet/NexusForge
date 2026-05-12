# NexusForge — Project Details and Implementation

Architecture reference for contributors. Describes every major subsystem, key design decisions, and extension points.

---

## Architecture Overview

```
CLI (Typer)
    └── Orchestrator (asyncio event loop)
            ├── PlannerAgent      inbox/outbox via asyncio.Queue
            ├── DeveloperAgent
            ├── ReviewerAgent
            ├── QAAgent
            └── MemoryAgent
                    └── persistence layer (atomic YAML R/W + advisory locking)
                                └── .nexus/ (filesystem state)
```

The orchestrator is the central coordinator. It owns all structured-state writes. Agents are pure message processors: they read from their inbox, perform LLM calls or local logic, and publish results to the shared outbox. The orchestrator drains the outbox, applies state transitions, and routes new messages.

---

## Event-Driven Loop

The orchestrator uses `_SignalingQueue` — a subclass of `asyncio.Queue` that signals an `asyncio.Event` on every `put()`. The main loop waits on that event instead of sleeping a fixed interval:

```python
activity.clear()
with contextlib.suppress(TimeoutError):
    await asyncio.wait_for(activity.wait(), timeout=_POLL_INTERVAL)
```

This makes the loop wake immediately when a message arrives, achieving sub-millisecond message latency on Linux/macOS and ~50ms on Windows (where I/O dominates).

---

## Persistence Layer

### `persistence/atomic.py`

Three primitives:

| Function | Behaviour |
|---|---|
| `atomic_write_text(path, content)` | Write to `<path>.tmp.<pid>`, flush, fsync, `os.replace`. |
| `atomic_write_yaml(path, data)` | Serialize as YAML then `atomic_write_text`. |
| `append_yaml_doc(path, doc)` | Acquire advisory lock, append `---\n<doc>`, flush, fsync, release lock. |

A process killed between `atomic_write_text`'s `open()` and `os.replace()` leaves a `.tmp.*` orphan — the target is never touched. Recovery is automatic on next write (orphan is overwritten).

### `persistence/locking.py`

Cross-platform advisory locking via `open(path + ".lock", O_CREAT | O_EXCL)` with exponential backoff. `O_EXCL` is atomic on both POSIX and NTFS. Lock file is removed in `finally` to prevent stale locks. Timeout raises `LockTimeoutError`.

### `persistence/store.py`

Typed read/write wrappers:

- `read_model_list(path, Model)` → deserializes YAML list into `list[Model]`. Raises `StateCorruptionError` on malformed input.
- `write_model_list(path, items)` → serializes pydantic models via `atomic_write_yaml`.

---

## Domain Models (Pydantic v2)

All state is typed. Models live in `src/nexusforge/models/`.

| File | Model | Key fields |
|---|---|---|
| `task.py` | `Task` | `id (NF-N)`, `state (TaskState)`, `feature_id`, `blocked_reason` |
| `feature.py` | `Feature` | `id (NF-FN)`, `state (FeatureState)`, `task_ids`, `delivery_id` |
| `delivery.py` | `Delivery` | `id (NF-DN)`, `state (DeliveryState)`, `feature_ids` |
| `approval.py` | `Approval` | `entity_id`, `entity_type`, `verdict`, `timestamp` |
| `memory_event.py` | `MemoryEvent` | `kind (MemoryKind)`, `summary`, `issue`, `corrective_action`, `related_task_ids` |
| `progress_event.py` | `ProgressEvent` | `entity_id`, `from_state`, `to_state`, `reason` |
| `messages.py` | `AgentMessage` | discriminated union on `kind` field |

Adding a model field: append a migration `ProgressEvent` to `progress.yaml` (existing YAML files have the old schema; pydantic `default` handles missing fields on read).

---

## State Machines

### Task

```
defined → in_progress → review → done
         ↕             ↕        ↑
         blocked ←─────┘        │
         blocked → in_progress ─┘
```

Transition to `done` requires a passing QA run recorded in `.nexus/logs/qa.log`.

### Feature

```
planned → dev_complete → ready_for_test → completed
```

Guards: `dev_complete` needs all tasks `done|review`. `ready_for_test` needs all tasks `done`. `completed` needs all tasks `done` + an `Approval(approved)` in `approvals.yaml`.

### Delivery

```
planned → in_progress → pending_approval → released
```

Guards: `released` needs all features `completed` + `Approval(approved)`.

All illegal transitions raise `IllegalTransitionError` (exit 2 in CLI).

---

## Agent Message Bus

`AgentMessage` is a pydantic v2 discriminated union keyed on `kind`:

| Kind | Payload | Routing |
|---|---|---|
| `task_assignment` | `task_id`, `agent_name` | Orchestrator → agent inbox |
| `task_transition_request` | `task_id`, `to_state`, `reason` | Agent → orchestrator |
| `memory_write_request` | `MemoryEvent` | Any agent → Memory inbox |
| `log_write_request` | `log_path`, `content` | Any agent → Memory inbox |
| `shutdown_signal` | — | Orchestrator → all agent inboxes |
| `qa_result` | `task_id`, `passed`, `details` | QA → orchestrator |
| `review_result` | `task_id`, `verdict`, `comments` | Reviewer → orchestrator |

Unknown `kind` values raise `AgentMessageError`.

---

## Provider Abstraction

```python
class LLMProvider(ABC):
    async def complete(self, messages, *, max_tokens, temperature=0.0, stop=None) -> CompletionResult
    def name(self) -> str
```

Implementations:

| Class | Package | Optional extra |
|---|---|---|
| `OpenAIProvider` | `openai` | `nexusforge[openai]` |
| `AnthropicProvider` | `anthropic` | `nexusforge[anthropic]` |
| `LocalProvider` | `httpx` | `nexusforge[local]` |
| `FakeProvider` | — (built-in) | test use only |

`RetryingProvider` wraps any provider with configurable exponential backoff + jitter (using `secrets.randbelow` for uniform distribution). Retries: `ProviderRateLimitError`, `ProviderTransientError`. Immediate fail: `ProviderAuthError`.

API keys resolved via `providers/keyring_resolver.py`: literal string → env var lookup → `keyring://<service>/<account>` URI.

---

## Memory Agent

Two operations: **log** and **retrieve**.

**Log:** Any agent publishes `MemoryWriteRequest`. Memory appends to `memory.log` (general events) or `reflection.log` (`kind=reflection`).

**Retrieve:** `query_memory(nexus_dir, tags, substring, kinds, limit)` — tag intersection + case-insensitive substring + kind filter, sorted by recency, capped at `limit`. Called by Planner before sprint planning.

**Reflection triggers:**
- Task transitions `review → in_progress` (rework)
- QA failure on previously-passing test path
- Delivery rejection
- Unexpected non-zero subprocess exit

---

## CLI Implementation

`src/nexusforge/cli.py` — Typer app with nested command groups. Every subcommand:
1. Calls `logging_setup.configure()`.
2. Reads `.nexus/` state via `store.py` helpers.
3. Maps domain exceptions to exit codes (§Error Codes in README).

`nexus why <task-id>` traverses: Task → Feature (via `feature_id`) → Delivery (via `delivery_id`) → related reflections (scan `reflection.log` for `related_task_ids` containing the task id). Renders as a plain-text chain with Rich.

---

## Logging

`logging_setup.py` configures:
- Structured JSON-ish output with `agent` and `task_id` in `extra={}`.
- A `SecretRedactingFilter` that strips `ANTHROPIC_API_KEY=...`, `Bearer <token>`, and `sk-...` patterns from all log records before they reach any handler.
- Per-agent file handlers writing to `.nexus/logs/<agent>.log`.

---

## Security Design

| Concern | Mitigation |
|---|---|
| Secret leakage | Never written to `.nexus/`. Resolved from env vars or keyring at startup. Redacted in logs. |
| Path traversal | All agent-written paths are `Path.resolve()`-checked against `project_root`. |
| Shell injection | All subprocess calls use `shell=False` with argument lists. |
| HTTPS enforcement | `local_base_url` validator rejects non-localhost `http://` URLs. |
| Supply chain | `pip-audit` runs in CI on every push. |
| Code quality | `bandit -r src/` runs in CI; currently zero Medium/High findings. |

---

## Testing Strategy

| Layer | Location | Characteristics |
|---|---|---|
| Unit | `tests/unit/` | `tmp_path` only, no real I/O, `FakeProvider` |
| Integration | `tests/integration/` | subprocess spawn, real filesystem under `tmp_path` |

Key fixtures (`tests/conftest.py`):
- `isolated_nexus` — creates a fully-initialized `.nexus/` under `tmp_path` and sets `os.chdir` so CLI commands resolve state correctly.
- `FakeProvider` — returns canned responses keyed by prompt prefix; no network calls.

Performance tests (`tests/unit/test_performance.py`) use platform-adjusted budgets (Windows I/O is 10-50x slower than Linux for fsync-heavy workloads).

Contention tests (`tests/integration/test_contention.py`) spawn N subprocesses appending to `memory.log` simultaneously and assert zero data loss via YAML doc count.

Crash-recovery tests (`tests/integration/test_crash_recovery.py`) `kill -9` subprocesses mid-write and assert target file integrity.

---

## Phase History

| Phase | Status | Summary |
|---|---|---|
| 1 — Foundation | Complete | Scaffold, config, models, atomic I/O, CLI (version/doctor/init) |
| 2 — Orchestration | Complete | asyncio loop, AgentBase, Planner + Developer, task lifecycle |
| 3 — Memory | Complete | MemoryAgent, memory.log, reflection.log, tag/substring query |
| 4 — Agile Workflow | Complete | Reviewer + QA agents, feature/delivery lifecycles, approval gates |
| 5 — Providers & Auth | Complete | OpenAI/Anthropic/Local providers, RetryingProvider, keyring support |
| 6 — Hardening | Complete | Event-driven loop, cross-platform CI, crash recovery, contention, perf budgets, bandit/pip-audit |

Phase advancement requires human edit of `.nexus/config.yaml::phase` and a `chore: close Phase N` commit. No CLI command for phase changes.
