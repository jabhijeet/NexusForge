# CLAUDE.md — NexusForge

You are working on **NexusForge**, an AI multi-agent framework for full-cycle software development. State lives on the local filesystem under `.nexus/`. There is no database. The orchestration engine is a Python `asyncio` loop; the user-facing surface is a Typer CLI named `nexus`.

This file is your operating manual. Read it fully before acting. When in doubt, prefer the rules here over your own defaults. If a rule here conflicts with something the user says in chat, surface the conflict — do not silently override the file.

---

## 0. Quick Orientation

- **Language / runtime:** Python 3.11+ (3.12 preferred).
- **Package manager:** `uv` (fall back to `pip` only if `uv` is unavailable).
- **Layout:** `src/` layout. Single package `nexusforge`.
- **Entry point:** `nexus` console script → `nexusforge.cli:app`.
- **Bootstrap status check:** if `pyproject.toml` does not exist, you are bootstrapping — start at **§14 Bootstrap Sequence**.
- **Current phase indicator:** `.nexus/config.yaml::phase` (integer 1–6). If missing, assume Phase 1.

Always run before claiming a task is done:
```bash
uv run ruff format --check .
uv run ruff check .
uv run mypy src
uv run pytest -q
```
All four must pass. No exceptions.

---

## 1. Agent Roster

NexusForge has **exactly five** agents. Do not invent new roles. When asked to add behavior, fold it into the agent whose responsibility it most resembles.

| Agent | Owns |
|---|---|
| **Planner** | Backlog, sprint planning, architecture, business analysis, documentation, orchestration coordination. The "thinking + coordination" agent. |
| **Developer** | Code implementation, build scripts, deployment scripts, infra-as-code. DevOps duties live here. |
| **Reviewer** | Diff review, approval gates, enforcement of acceptance criteria. |
| **QA** | Test generation, test execution, coverage reporting, scenario tests. |
| **Memory** | Persistent decision log + reflection log. Records, retrieves, surfaces lessons learned. |

If a task does not clearly belong to one of these five, it belongs to **Planner**.

The orchestrator is **not an agent**. It is an event loop that routes messages between agents and applies state transitions.

---

## 2. Project Layout

```
NexusForge/
├── CLAUDE.md
├── README.md
├── REQUIREMENT.md                         # user requirements (input)
├── PROJECT_BRIEF.md                       # scope summary (Planner-owned)
├── PROJECT_DETAILS_AND_IMPLEMENTATION.md  # design notes (Planner-owned)
├── pyproject.toml
├── uv.lock
├── .python-version                        # contains "3.12"
├── .gitignore
├── src/nexusforge/
│   ├── __init__.py                        # exports __version__
│   ├── cli.py                             # Typer entry point (app = typer.Typer())
│   ├── orchestrator.py                    # asyncio event loop
│   ├── config.py                          # load/validate .nexus/config.yaml
│   ├── errors.py                          # typed exception hierarchy
│   ├── logging_setup.py                   # structured logging config
│   ├── agents/
│   │   ├── __init__.py
│   │   ├── base.py                        # AgentBase ABC
│   │   ├── planner.py
│   │   ├── developer.py
│   │   ├── reviewer.py
│   │   ├── qa.py
│   │   └── memory.py
│   ├── providers/
│   │   ├── __init__.py
│   │   ├── base.py                        # LLMProvider ABC
│   │   ├── openai.py
│   │   ├── anthropic.py
│   │   └── local.py
│   ├── persistence/
│   │   ├── __init__.py
│   │   ├── atomic.py                      # atomic_write, append_yaml_doc
│   │   ├── locking.py                     # cross-platform advisory lock
│   │   └── store.py                       # typed read/write for state files
│   └── models/
│       ├── __init__.py
│       ├── task.py
│       ├── feature.py
│       ├── delivery.py
│       ├── approval.py
│       ├── memory_event.py
│       ├── progress_event.py
│       └── messages.py                    # transient inter-agent messages
├── tests/
│   ├── conftest.py
│   ├── unit/
│   └── integration/
└── .nexus/                                # runtime state (created by `nexus init`)
    ├── config.yaml
    ├── tasks.yaml
    ├── features.yaml
    ├── deliveries.yaml
    ├── approvals.yaml
    ├── progress.yaml                      # append-only YAML stream
    ├── memory.log                         # append-only YAML stream
    ├── reflection.log                     # append-only YAML stream
    ├── logs/                              # one file per agent (gitignored)
    └── reviews/                           # one markdown file per review
```

Do not create files outside this layout without first updating this section in this file.

---

## 3. Persistence Rules

These are non-negotiable. Filesystem corruption is the #1 risk for this project.

1. **Single writer per file.** Only the orchestrator writes to `tasks.yaml`, `features.yaml`, `deliveries.yaml`, `approvals.yaml`. Agents propose changes via an in-process queue; the orchestrator applies them serially. Never let two coroutines call `.write()` on the same file.
2. **Atomic writes.** All structured-state writes go through `persistence.atomic.atomic_write_text` / `atomic_write_yaml`, which write to `<path>.tmp.<pid>`, call `flush()` then `os.fsync()` then `os.replace()`. Do not call `open(path, "w")` on state files directly.
3. **Append-only logs.** `progress.yaml`, `memory.log`, `reflection.log`, and anything in `.nexus/logs/` are append-only. Never rewrite history. To correct, append a new entry that references the original by `timestamp` and `entity_id`.
4. **Schema validation.** Every read and write of a structured file goes through a pydantic model in `src/nexusforge/models/`. On read, raise `nexusforge.errors.StateCorruptionError` for malformed files. Never silently coerce.
5. **Cross-platform paths.** Use `pathlib.Path` everywhere. No string concatenation with `/` or `\`. No `os.path.join` in new code.
6. **No secrets in state files.** API keys, tokens, certificates never get written into `.nexus/`. They live in environment variables or the OS keyring (`keyring` library).
7. **Encoding.** All text files are UTF-8 with `\n` line endings. Open with `encoding="utf-8", newline="\n"` explicitly.

### Atomic-write contract

```python
# src/nexusforge/persistence/atomic.py
from pathlib import Path
from typing import Any

def atomic_write_text(path: Path, content: str) -> None:
    """Atomically replace `path` with `content`. Creates parent dirs if needed.
    Implementation: write to f"{path}.tmp.{os.getpid()}", flush, fsync, os.replace."""

def atomic_write_yaml(path: Path, data: Any) -> None:
    """Serialize `data` as YAML (sort_keys=False, default_flow_style=False) and
    atomic_write_text to `path`."""

def append_yaml_doc(path: Path, doc: Any) -> None:
    """Append a single YAML document to `path` using `---` document separator.
    Acquire advisory lock for the duration of the write. Flush + fsync before unlock."""
```

---

## 4. Domain Model (pydantic v2)

All state is typed. The implementer must keep these schemas in sync with the YAML on disk. Adding a field requires a migration entry appended to `progress.yaml`.

```python
# src/nexusforge/models/task.py
from datetime import datetime
from enum import StrEnum
from pydantic import BaseModel, Field

class TaskState(StrEnum):
    DEFINED = "defined"
    IN_PROGRESS = "in_progress"
    REVIEW = "review"
    DONE = "done"
    BLOCKED = "blocked"

class Task(BaseModel):
    id: str = Field(pattern=r"^NF-\d+$")              # e.g. "NF-42"
    title: str
    description: str = ""
    state: TaskState = TaskState.DEFINED
    assigned_to: str | None = None                    # agent name
    feature_id: str | None = None                     # parent feature
    blocked_reason: str | None = None
    acceptance_criteria: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
```

```python
# src/nexusforge/models/feature.py
class FeatureState(StrEnum):
    PLANNED = "planned"
    DEV_COMPLETE = "dev_complete"
    READY_FOR_TEST = "ready_for_test"
    COMPLETED = "completed"

class Feature(BaseModel):
    id: str = Field(pattern=r"^NF-F\d+$")
    title: str
    description: str = ""
    state: FeatureState = FeatureState.PLANNED
    task_ids: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    delivery_id: str | None = None
    created_at: datetime
    updated_at: datetime
```

```python
# src/nexusforge/models/delivery.py
class DeliveryState(StrEnum):
    PLANNED = "planned"
    IN_PROGRESS = "in_progress"
    PENDING_APPROVAL = "pending_approval"
    RELEASED = "released"

class Delivery(BaseModel):
    id: str = Field(pattern=r"^NF-D\d+$")
    title: str
    state: DeliveryState = DeliveryState.PLANNED
    feature_ids: list[str] = Field(default_factory=list)
    target_date: datetime | None = None
    created_at: datetime
    updated_at: datetime
```

```python
# src/nexusforge/models/approval.py
from typing import Literal

class Approval(BaseModel):
    entity_id: str                                 # feature or delivery id
    entity_type: Literal["feature", "delivery"]
    approver: str                                  # agent name or human handle
    verdict: Literal["approved", "rejected"]
    reason: str | None = None
    timestamp: datetime
```

```python
# src/nexusforge/models/memory_event.py
class MemoryKind(StrEnum):
    DECISION = "decision"
    FACT = "fact"
    CLARIFICATION = "clarification"
    REFLECTION = "reflection"

class MemoryEvent(BaseModel):
    timestamp: datetime
    agent: str
    kind: MemoryKind
    summary: str                                   # one-line headline
    rationale: str | None = None                   # for decisions
    issue: str | None = None                       # for reflections
    corrective_action: str | None = None           # for reflections
    tags: list[str] = Field(default_factory=list)
    related_task_ids: list[str] = Field(default_factory=list)
```

```python
# src/nexusforge/models/progress_event.py
class ProgressEvent(BaseModel):
    timestamp: datetime
    agent: str
    entity_id: str
    entity_type: Literal["task", "feature", "delivery"]
    from_state: str
    to_state: str
    reason: str | None = None
```

---

## 5. Lifecycles and State Machine

### Task: `defined → in_progress → review → done`
- `blocked` is reachable from `defined`, `in_progress`, or `review`. From `blocked`, a task returns to its prior state (recorded in the progress event's `reason`).
- Only the orchestrator writes state. Agents publish `TaskTransitionRequest` messages.
- A transition to `done` requires a passing test run logged in `.nexus/logs/qa.log` for that task id.

### Feature: `planned → dev_complete → ready_for_test → completed`
- `dev_complete` requires all child tasks in `done` or `review`.
- `ready_for_test` requires all child tasks in `done`.
- `completed` requires (a) all child tasks `done` **and** (b) an `Approval(verdict=approved, entity_type=feature)` in `approvals.yaml`.

### Delivery: `planned → in_progress → pending_approval → released`
- `released` requires every feature in `feature_ids` to be `completed` **and** an `Approval(verdict=approved, entity_type=delivery)` in `approvals.yaml`.

### Hard rules
- Every transition appends a `ProgressEvent` to `progress.yaml`.
- No bypass flags. To force a state, a human edits YAML directly; the diff is visible in git.
- Illegal transitions raise `nexusforge.errors.IllegalTransitionError`.

---

## 6. Provider Abstraction

LLM access goes through `src/nexusforge/providers/`. The base class:

```python
# src/nexusforge/providers/base.py
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal

@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant"]
    content: str

@dataclass(frozen=True)
class CompletionResult:
    text: str
    input_tokens: int
    output_tokens: int
    model: str
    stop_reason: str

class LLMProvider(ABC):
    @abstractmethod
    async def complete(
        self,
        messages: list[Message],
        *,
        max_tokens: int,
        temperature: float = 0.0,
        stop: list[str] | None = None,
    ) -> CompletionResult: ...

    @abstractmethod
    def name(self) -> str: ...
```

Concrete implementations: `OpenAIProvider`, `AnthropicProvider`, `LocalProvider`.

Selection from `.nexus/config.yaml`:

```yaml
phase: 1
model_provider: anthropic        # openai | anthropic | local
model_name: claude-opus-4-7
max_context_tokens: 200000
request_timeout_seconds: 120
```

Rules:
- Never hard-code a provider or model name in agent code. Resolve through `config.load_config()`.
- Auth keys come from environment variables (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`). Never read from files inside the repo.
- Provider errors surface as typed exceptions: `ProviderAuthError`, `ProviderRateLimitError`, `ProviderTimeoutError`, `ProviderTransientError`. The orchestrator owns retry policy; providers do not retry internally.
- For `local`, the provider talks to whatever local server is configured (Ollama-compatible HTTP API by default). Connection failures map to `ProviderTransientError`.

---

## 7. Agent Base and Message Bus

```python
# src/nexusforge/agents/base.py
from abc import ABC, abstractmethod
import asyncio
from nexusforge.models.messages import AgentMessage
from nexusforge.providers.base import LLMProvider

class AgentBase(ABC):
    name: str                                       # set by subclass

    def __init__(
        self,
        inbox: asyncio.Queue[AgentMessage],
        outbox: asyncio.Queue[AgentMessage],
        provider: LLMProvider,
    ) -> None: ...

    @abstractmethod
    async def handle(self, message: AgentMessage) -> None:
        """Process one inbound message. Publish results via self.outbox."""

    async def run(self) -> None:
        """Loop: read inbox, dispatch to handle(), catch and log exceptions.
        Never lets the agent crash the orchestrator."""
```

The orchestrator owns one `asyncio.Queue` per agent (inbox) and one shared outbox. `AgentMessage` is a discriminated-union pydantic model in `src/nexusforge/models/messages.py` (transient, not persisted).

Rules:
- Agents never call other agents directly. They publish messages.
- Agents never write to `.nexus/*.yaml` (the structured-state files) directly. They publish state-transition requests; the orchestrator writes.
- Memory and log entries (`memory.log`, `reflection.log`, `logs/<agent>.log`) are exceptions: agents may append directly via `persistence.atomic.append_yaml_doc`, which handles locking.

---

## 8. Memory Agent — Specifics

Two operations: **log** and **retrieve**.

**Log.** Other agents publish `MemoryWriteRequest(memory_event)`; Memory appends the event to `memory.log` (or `reflection.log` if `kind == reflection`).

**Retrieve.** Memory exposes:
```python
async def query(
    self,
    *,
    tags: list[str] | None = None,
    substring: str | None = None,
    kinds: list[MemoryKind] | None = None,
    limit: int = 20,
) -> list[MemoryEvent]: ...
```
v1 retrieval is **tag intersection + case-insensitive substring match + kind filter**, sorted by recency descending. The Planner calls this before sprint planning.

**Do not** add embeddings, vector stores, or RAG infrastructure in v1. If retrieval quality becomes a real problem, raise it as a Phase 3+ design decision and discuss before implementing.

**Reflection trigger points** (the agent involved publishes a reflection event):
- A task transitions back from `review` to `in_progress` (rework).
- A test run that previously passed now fails on the same code path.
- A delivery is rejected.
- A subprocess exits non-zero in a way the agent did not expect.

---

## 9. CLI Surface

The `nexus` command is the only supported user interface. Implemented with Typer.

| Command | Purpose | Exit code on failure |
|---|---|---|
| `nexus init` | Scaffold `.nexus/` and config | 1 if `.nexus/` already exists (use `--force` to overwrite) |
| `nexus start` | Run orchestrator + all agents | 1 on startup error, 130 on SIGINT |
| `nexus stop` | Graceful shutdown of running orchestrator | 1 if no orchestrator running |
| `nexus status` | Current sprint, in-progress tasks | 0 |
| `nexus task list [--state STATE] [--agent AGENT]` | List tasks | 0 |
| `nexus task show <id>` | Detail view | 2 if id not found |
| `nexus task create --title ... [--feature ID]` | Create a task in `defined` | 2 on validation failure |
| `nexus feature list` | Features with rollup state | 0 |
| `nexus feature show <id>` | Detail view | 2 if not found |
| `nexus delivery list` | Deliveries | 0 |
| `nexus reviews [--pending]` | Pending reviews | 0 |
| `nexus approve <feature\|delivery> <id> [--reason ...]` | Record approval | 2 on illegal transition |
| `nexus reject <feature\|delivery> <id> --reason ...` | Record rejection | 2 on illegal transition |
| `nexus blockers` | Blocked tasks + reasons | 0 |
| `nexus why <task-id>` | Explain delays / dependency chain | 2 if not found |
| `nexus logs [--agent NAME] [--tail N] [--follow]` | Stream from `.nexus/logs/` | 0 |
| `nexus memory query [--tag T]... [--substring S] [--limit N]` | Query memory | 0 |
| `nexus version` | Print version, exit | 0 |
| `nexus doctor` | Check env, config, dependencies | 1 if any check fails |

**Exit code conventions:** `0` success, `1` runtime/system error, `2` user error (bad input, illegal transition, not found), `130` interrupted by user.

No interactive prompts in subcommands except `init` (and `init` accepts `--yes` for non-interactive use).

Every subcommand must call `logging_setup.configure()` first and use the `nexusforge.<command>` logger.

---

## 10. Coding Standards

- **Python 3.11+** (3.12 in CI). Type hints required on all public functions and methods.
- **Formatter:** `ruff format`. **Linter:** `ruff check` with rule selection `E,F,I,N,UP,B,SIM,RUF` enabled in `pyproject.toml`.
- **Types:** `mypy --strict` on `src/`. No `Any` in public APIs without `# type: ignore[explicit-any]` and a comment explaining why.
- **Tests:** `pytest`. Coverage target: **80% line coverage on `src/nexusforge/`**, enforced in CI. New code requires tests in the same change.
- **Async:** functions touching I/O are `async`. Do not call `asyncio.run` inside library code; only in `cli.py`.
- **Errors:** raise typed exceptions from `src/nexusforge/errors.py`. Do not raise bare `Exception`. Do not catch `Exception` except in agent run loops (where you must log and continue).
- **Logging:** use the `logging` module. `logger = logging.getLogger(__name__)` at module top. Structured fields go in the `extra=` dict. Never `print` from library code.
- **Imports:** absolute imports under `nexusforge.*`. No relative imports.
- **Docstrings:** Google style. Public functions/classes must have one.
- **Dependencies:** keep `pyproject.toml` minimal. Pinned via `uv.lock`.

Do **not** ask the LLM to lint, format, or type-check. Run the tools.

---

## 11. Review Rules

Every code change goes through Reviewer before merge. Reviewer checks:

1. Acceptance criteria from the task are met.
2. Tests exist and pass locally (`uv run pytest -q`).
3. `ruff check`, `ruff format --check`, `mypy --strict src` all pass.
4. No new dependencies without justification in the diff description.
5. No secrets, no broad `except Exception` (outside agent run loops), no `print` in library code.
6. Public API changes reflected in docs (`README.md` and/or `PROJECT_DETAILS_AND_IMPLEMENTATION.md`).
7. Persistence writes go through the atomic helpers, not raw `open(..., "w")`.

Reviewer writes `.nexus/reviews/<task-id>.md` with verdict (`approved` | `changes_requested`) and comments. Approval is recorded in `approvals.yaml` only on `approved`.

---

## 12. Security Rules

- Secrets via env vars or OS keyring. Never in `.nexus/`, never in git, never in logs.
- All external HTTP uses TLS. Reject `http://` URLs in config (raise `ConfigValidationError`).
- Subprocess calls use `shell=False` and an argument list. Never interpolate user input into a shell string.
- The orchestrator runs agents under workspace-write permissions only — agents must not touch files outside the project root. Enforce via a `Path.resolve()` check that rejects paths not under `Path.cwd().resolve()`.
- Every shell command and file write executed by an agent is logged to `.nexus/logs/<agent>.log` **before** execution, including the resolved absolute path.
- Redact known secret patterns (`OPENAI_API_KEY=...`, `Bearer ...`, `sk-...`) from log output via a logging filter in `logging_setup.py`.

---

## 13. Roadmap and Scope Discipline

Stay in the current phase (read from `.nexus/config.yaml::phase`). Do not implement Phase N+1 features while Phase N is incomplete. If a request straddles phases, surface it and ask.

- **Phase 1 — Foundation:** repo structure, `nexus init`, config loading, all pydantic schemas, atomic file I/O, error hierarchy, logging setup, `nexus version` and `nexus doctor`. Other CLI commands stub out with `NotImplementedError("Phase N")`.
- **Phase 2 — Orchestration:** asyncio loop, `AgentBase`, message bus, Planner + Developer agents running end-to-end on a toy task. Task lifecycle (`defined → done`) fully working with progress events. `nexus start`, `nexus task *`, `nexus status`, `nexus logs` working.
- **Phase 3 — Memory + Reflection:** Memory agent, `memory.log`, `reflection.log`, tag/substring retrieval, Planner reads reflections before planning. `nexus memory query` working.
- **Phase 4 — Agile workflow:** features, deliveries, approvals, Reviewer + QA agents wired in. `nexus feature *`, `nexus delivery *`, `nexus approve`, `nexus reject`, `nexus reviews` working.
- **Phase 5 — Providers and auth:** OpenAI + Anthropic + local providers fully implemented with retry/timeout. Keyring integration. `nexus doctor` checks all configured providers.
- **Phase 6 — Hardening:** QA automation expansion, performance, cross-platform CI (Linux/macOS/Windows), `nexus why` dependency-chain analysis.

### Phase 1 Definition of Done

Phase 1 is complete when **all** of the following are true:

1. `uv sync` succeeds on a clean clone.
2. `uv run nexus version` prints a version.
3. `uv run nexus doctor` runs and reports config status.
4. `uv run nexus init` in an empty directory creates the full `.nexus/` layout from §2 with valid empty YAML files (each parseable by its pydantic model).
5. `uv run nexus init` in a directory that already has `.nexus/` exits 1 unless `--force` is given.
6. All pydantic models in §4 exist and round-trip through `atomic_write_yaml` / read without data loss.
7. `atomic_write_text` survives a kill-9 between write and replace without leaving a corrupted target file (test via subprocess-based integration test).
8. Error hierarchy in §15 fully implemented; every error type has at least one test that raises and catches it.
9. `ruff format --check`, `ruff check`, `mypy --strict src`, `pytest -q` all pass.
10. Coverage ≥ 80% on `src/nexusforge/`.
11. `README.md` documents install + the four commands that work in Phase 1.

Until all eleven boxes are checked, do not start Phase 2.

### Phase 2 Definition of Done

Phase 2 closes when an end-to-end toy task flows through the system without human intervention beyond approving the result. All of the following must hold:

1. `src/nexusforge/orchestrator.py` exposes an `Orchestrator` class with `start()`, `stop()`, and `submit(task_id)` methods. Lifecycle is documented; shutdown is graceful (drains inboxes, awaits pending agent tasks, flushes logs).
2. `src/nexusforge/models/messages.py` defines `AgentMessage` as a discriminated union (pydantic v2 `Field(discriminator="kind")`) covering at minimum: `TaskAssignment`, `TaskTransitionRequest`, `MemoryWriteRequest`, `LogWriteRequest`, `ShutdownSignal`. Unknown `kind` values raise `AgentMessageError`.
3. `AgentBase` (§7) is implemented and unit-tested with a `FakeAgent` subclass: it consumes from inbox, dispatches to `handle()`, catches and logs exceptions without crashing, and exits cleanly on `ShutdownSignal`.
4. `PlannerAgent` and `DeveloperAgent` are wired in. The Planner takes a task in `defined`, assigns it to the Developer; the Developer transitions it through `in_progress → review`; the orchestrator transitions `review → done` only after a recorded test pass.
5. The orchestrator owns all writes to `tasks.yaml`. An assertion test confirms no other module opens that file in write mode (grep-based test acceptable).
6. Every state transition writes a `ProgressEvent` to `progress.yaml` via `append_yaml_doc`. Test: drive a task through all states and assert the progress log contains the expected sequence.
7. Illegal transitions raise `IllegalTransitionError` and do not write to disk. Test covers at least three illegal transitions per entity type.
8. `FakeProvider` exists in `tests/conftest.py` and returns deterministic canned responses keyed by prompt prefix. **No real LLM calls in any test.**
9. `nexus start` runs the orchestrator until `nexus stop` or SIGINT. PID is written to `.nexus/orchestrator.pid` on start, removed on clean exit. `nexus stop` reads the pid file and sends SIGTERM.
10. `nexus task list`, `nexus task show <id>`, `nexus task create`, `nexus status`, `nexus logs --tail N` all functional and tested against a populated `tmp_path` fixture.
11. Integration test: a script that runs `nexus init`, `nexus task create --title "hello"`, starts the orchestrator in a subprocess with `FakeProvider`, waits for the task to reach `done`, asserts the final state in `tasks.yaml` and the progress event sequence, then cleanly stops.
12. All four checks (`ruff format --check`, `ruff check`, `mypy --strict src`, `pytest -q`) pass. Coverage stays ≥ 80%.

**Phase 2 is not done until the integration test in (11) runs green on a clean checkout.** Until then, do not start Phase 3.

### Phase 3 Definition of Done

Phase 3 wires the Memory agent into the loop and adds reflection feedback into planning.

1. `MemoryAgent` is implemented per §7 and §8. It owns appends to `memory.log` and `reflection.log` (the only agent that writes to either).
2. Other agents publishing `MemoryWriteRequest` results in exactly one new YAML doc in the appropriate log file. Test: publish 100 events concurrently and assert all 100 land, in append order, with no corruption.
3. `MemoryAgent.query()` implements tag intersection + case-insensitive substring + kind filter, sorted by recency descending, capped at `limit`. Edge cases tested: empty store, no matches, limit larger than store size, all filters None (returns most recent N).
4. `PlannerAgent` calls `MemoryAgent.query(kinds=[REFLECTION], limit=20)` before producing a plan and includes the results in its prompt context. Tested with `FakeProvider` by asserting the prompt sent contains reflection summaries.
5. The four reflection trigger points in §8 are wired:
   - Task transition `review → in_progress` emits a reflection from the Developer.
   - Test regression (a previously passing test now failing) emits a reflection from QA. Phase 3 implements the detection hook; the actual emission requires QA agent (Phase 4) — leave a `TODO(phase4)` if so.
   - Delivery rejection — defer to Phase 4 with a `TODO(phase4)`.
   - Unexpected non-zero subprocess exit — emit immediately from whichever agent invoked it.
6. `nexus memory query [--tag T]... [--substring S] [--kind K]... [--limit N]` works and outputs a Rich-formatted table.
7. Append-only enforcement: a test attempts to open `memory.log` / `reflection.log` in `w` mode and asserts the codebase never does so (grep test).
8. All four checks pass; coverage stays ≥ 80%.

### Phase 4 Definition of Done (scope, expanded at phase start)

Phase 4 lights up the full Agile workflow. Detailed checklist to be appended at the start of Phase 4 once Phase 3 closes. Scope:

- Feature and Delivery lifecycles fully implemented per §5, with all transition guards enforced.
- `ReviewerAgent` and `QAAgent` implemented and wired. Reviewer writes `.nexus/reviews/<task-id>.md`; QA logs to `.nexus/logs/qa.log` and emits test-pass events that gate `task → done` transitions (per §5).
- `nexus feature *`, `nexus delivery *`, `nexus reviews`, `nexus approve`, `nexus reject` all functional.
- Approval recording: `nexus approve feature <id>` writes an `Approval` to `approvals.yaml`. Feature `→ completed` transition guard checks for that approval.
- Delivery rejection emits a reflection (closing the Phase 3 TODO).
- End-to-end integration test: a Delivery containing two Features containing four Tasks runs through `defined → released` driven by Planner/Developer/Reviewer/QA + `FakeProvider`, with explicit human-in-the-loop approvals invoked via the CLI.
- Coverage stays ≥ 80%; all four checks pass.

**Open design questions to resolve at Phase 4 start (do not pre-commit):**
- Reviewer prompt structure and what diff format is fed to the LLM (unified diff vs. annotated file slices).
- QA test-generation strategy (LLM-generated `pytest` files vs. LLM-generated test plans executed by templated harness).
- Whether features and deliveries should support partial rollback or only forward-edit-via-new-tasks.

### Phase 5 Definition of Done (scope, expanded at phase start)

Phase 5 makes the provider abstraction real and adds production-grade auth.

- `OpenAIProvider`, `AnthropicProvider`, `LocalProvider` (Ollama-compatible) all implemented, each behind its own optional dependency extra (`nexusforge[openai]`, `nexusforge[anthropic]`, `nexusforge[local]`). Missing extras produce a clear error at `Orchestrator.start()`, not at import time.
- Retry policy lives in the orchestrator: exponential backoff with jitter for `ProviderRateLimitError` and `ProviderTransientError`; immediate fail for `ProviderAuthError`; configurable max attempts and timeout in `config.yaml`.
- Keyring integration: `config.yaml` may reference `keyring:<service>:<account>` URIs in place of env vars; the loader resolves them via the `keyring` library at startup.
- `nexus doctor` performs a no-op probe per configured provider (e.g. minimal `complete()` with `max_tokens=1`) and reports pass/fail with redacted error details.
- Provider-level integration tests use VCR-style recorded fixtures; live tests are gated behind `NEXUS_LIVE_TESTS=1` and never run in default CI.
- Coverage stays ≥ 80%; all four checks pass.

**Open design questions to resolve at Phase 5 start:**
- Streaming vs. non-streaming `complete()` — current ABC is non-streaming; Phase 5 may need a `stream()` variant for long generations.
- How to surface partial responses on timeout (truncate vs. discard).
- Whether to abstract token-counting per provider or rely on each provider's reported counts.

### Phase 6 Definition of Done (scope, expanded at phase start)

Phase 6 is hardening. Nothing here adds new agent capabilities; everything makes the existing system production-ready.

- Cross-platform CI matrix: Linux, macOS, Windows × Python 3.11, 3.12. All four checks green on every cell.
- Locking implementation tested under contention: spawn N processes appending to `memory.log` simultaneously; assert no lost writes, no corruption, ordering preserved per writer.
- `nexus why <task-id>` traverses dependency chains (blocked-on relationships, parent feature blockers, related reflections) and produces a human-readable explanation.
- Performance budgets: `nexus task list` on 10k tasks completes in < 500ms; orchestrator end-to-end roundtrip on a noop task in < 100ms (both excluding LLM call).
- Crash recovery: integration tests that kill -9 the orchestrator at each persistence boundary and assert that the next `nexus start` recovers cleanly with zero data loss.
- Documentation pass: `README.md`, `PROJECT_DETAILS_AND_IMPLEMENTATION.md`, and architecture diagrams reflect the actual implementation. A new contributor can clone the repo and reach Phase 1 DoD locally in under 15 minutes following the docs.
- Coverage gate raised to ≥ 85% (from 80%); mypy strict-equality enabled.
- Security pass: `bandit` clean on `src/`; dependency audit (`pip-audit`) clean.

**Open design questions to resolve at Phase 6 start:**
- Whether to add `pre-commit` hooks or rely on CI alone.
- Whether the orchestrator should expose a local Unix-socket / named-pipe API for `nexus stop` / `nexus status` (more reliable than pid file polling on Windows).
- Telemetry — opt-in only, and only if there's a clear use case.

---

### Phase Transition Protocol

Closing a phase is itself a gated event:

1. The Planner produces a phase-closure summary as a `MemoryEvent(kind=decision)` listing every DoD item and its evidence (commit hash, test name, or `nexus` command output).
2. A human reviewer approves the closure by editing `.nexus/config.yaml::phase` to the next integer and committing the change with a message of the form `chore: close Phase N`.
3. The first commit of the new phase appends a `MemoryEvent(kind=fact, summary="Phase N+1 begun")` and updates the relevant DoD section in this file from "scope" to a full checklist (for Phases 4–6).
4. No code from Phase N+1 may be merged before step 2.

This is the only mechanism for phase advancement. Do not introduce a CLI command for it.

---

## 14. Bootstrap Sequence (only if `pyproject.toml` is missing)

Execute in this order. Stop and ask if any step fails unexpectedly.

1. Create `pyproject.toml` with project metadata, console script `nexus = "nexusforge.cli:app"`, and dependencies: `typer>=0.12`, `pydantic>=2.7`, `pyyaml>=6.0`, `rich>=13`, `keyring>=24`. Dev dependencies: `pytest>=8`, `pytest-asyncio>=0.23`, `pytest-cov>=5`, `ruff>=0.5`, `mypy>=1.10`.
2. Create `.python-version` containing `3.12`.
3. Create `.gitignore` covering `__pycache__/`, `.venv/`, `*.egg-info/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `.coverage`, `dist/`, `build/`, and `.nexus/logs/` (logs are local, not committed; the rest of `.nexus/` **is** committed).
4. Create the `src/nexusforge/` tree from §2 with empty `__init__.py` files and stub modules.
5. Create `tests/` tree with `conftest.py`.
6. Run `uv sync` and verify `uv run nexus --help` returns Typer's help text.
7. Implement modules in this order: `errors.py` → `models/*` → `persistence/atomic.py` → `persistence/locking.py` → `persistence/store.py` → `config.py` → `logging_setup.py` → `cli.py` (commands `version`, `doctor`, `init` only).
8. Write tests alongside each module. Do not skip tests for "later".
9. Verify Phase 1 DoD (§13) before moving on.

---

## 15. Error Hierarchy

```python
# src/nexusforge/errors.py

class NexusForgeError(Exception):
    """Base for all NexusForge errors."""

class ConfigError(NexusForgeError): ...
class ConfigValidationError(ConfigError): ...
class ConfigMissingError(ConfigError): ...

class StateError(NexusForgeError): ...
class StateCorruptionError(StateError): ...        # malformed yaml / schema fail
class IllegalTransitionError(StateError): ...      # bad lifecycle transition
class EntityNotFoundError(StateError): ...

class PersistenceError(NexusForgeError): ...
class AtomicWriteError(PersistenceError): ...
class LockTimeoutError(PersistenceError): ...

class ProviderError(NexusForgeError): ...
class ProviderAuthError(ProviderError): ...
class ProviderRateLimitError(ProviderError): ...
class ProviderTimeoutError(ProviderError): ...
class ProviderTransientError(ProviderError): ...

class AgentError(NexusForgeError): ...
class AgentMessageError(AgentError): ...
```

CLI maps these to exit codes:
- `ConfigError`, `ProviderError`, `AgentError`, `PersistenceError` → exit 1
- `StateError` (all subclasses) → exit 2
- `KeyboardInterrupt` → exit 130

---

## 16. Testing Conventions

- Layout: `tests/unit/` (fast, no I/O beyond `tmp_path`) and `tests/integration/` (real subprocess, real filesystem under `tmp_path`).
- Use `pytest`'s `tmp_path` fixture for any test that touches the filesystem. Never write to the actual `.nexus/`.
- Fixtures for a fresh project root, a populated `tasks.yaml`, and a fake `LLMProvider` live in `tests/conftest.py`.
- Async tests use `pytest-asyncio` with `asyncio_mode = "auto"` configured in `pyproject.toml`.
- Provider tests use a `FakeProvider` returning canned responses. **Do not hit real LLM APIs in CI.**
- Atomic-write integration test: spawn a subprocess that writes a large file via `atomic_write_text`, kill it mid-write with `SIGKILL`, then assert the target file is either absent or fully valid (never partial).
- Coverage gate: `pytest --cov=nexusforge --cov-fail-under=80`.

---

## 17. Anti-Requirements

These are explicit non-goals. Push back if asked to add them without strong justification.

- No mandatory database. State is files.
- No GUI. Terminal-first.
- No IDE coupling. Standard CLI must work in any shell.
- No vendor lock-in. Provider abstraction is the only LLM integration point.
- No vector store / embedding / RAG infrastructure in v1.
- No silent auto-fixes from the LLM. All changes are diffs reviewed by Reviewer.
- No new top-level dependencies in Phase 1 beyond the bootstrap list.
- No network calls in unit tests.

---

## 18. How to Operate

When the user gives you a task:

1. **Identify the agent role.** Which of the five owns this? If unclear, it's Planner's.
2. **Check the phase.** Read `.nexus/config.yaml::phase`. Is this work in scope? If not, surface it and ask.
3. **Read before writing.** Load relevant `.nexus/` state, recent `memory.log` entries, and any task referenced by ID.
4. **Plan, then act.** For non-trivial work, append a `MemoryEvent(kind=decision)` summarizing the plan before generating code.
5. **Use the tools, not the LLM, for verification.** Run `ruff format --check`, `ruff check`, `mypy --strict src`, `pytest -q`. All four must pass before claiming a task is done.
6. **Log decisions.** Append to `memory.log` for any choice future-you would want to know about.
7. **Stop at the gate.** Do not transition state past a review/approval boundary autonomously. The orchestrator + a recorded approval is the only path.

When something goes wrong: append a reflection to `reflection.log`, surface it to the user, and propose a corrective action. Do not paper over failures.

When asked to do something this file forbids: refuse, cite the section, and offer the closest compliant alternative.
