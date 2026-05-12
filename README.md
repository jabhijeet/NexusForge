# NexusForge

> An AI multi-agent framework that runs a full software development team on your machine — Planner, Developer, Reviewer, QA, and Memory — coordinated by an asyncio orchestrator, with all state stored in plain YAML files. No database. No server. No cloud dependency.

---

## What Is NexusForge?

NexusForge turns a backlog of tasks into shipped, reviewed, tested code by running five specialized AI agents in a loop:

| Agent | What it does |
|---|---|
| **Planner** | Reads the backlog, queries past lessons, and assigns tasks to the Developer |
| **Developer** | Implements assigned tasks and transitions them to review |
| **Reviewer** | Reviews diffs, writes `.nexus/reviews/<task>.md`, approves or sends back for rework |
| **QA** | Generates and runs tests, gates the `review → done` transition on a passing run |
| **Memory** | Logs every decision and reflection; surfaces lessons to Planner before each sprint |

You create tasks. The agents do the rest. You approve features and deliveries when they are ready. State survives restarts, crashes, and concurrent writes because every write is atomic and append-only logs use advisory file locking.

---

## How It Is Different

| Capability | NexusForge | Typical AI coding assistants | Multi-agent platforms (AutoGen, CrewAI, etc.) |
|---|---|---|---|
| **State persistence** | YAML files — survive crash and restart | Session memory only | Usually in-memory or proprietary DB |
| **Agent specialization** | Fixed roles with enforced contracts | Single-agent or generic roles | Flexible but often unstructured |
| **Human-in-the-loop** | Approval gates built into the workflow (`nexus approve`) | Ad-hoc | Optional, rarely enforced |
| **Audit trail** | Every transition, decision, and reflection logged | None | Varies |
| **Crash recovery** | Kill-9 tested; atomic writes guarantee no partial state | None | None |
| **Provider agnostic** | OpenAI, Anthropic, any Ollama-compatible local model | Usually one vendor | Varies |
| **No cloud required** | Runs fully offline with a local Ollama model | Requires vendor API | Usually cloud |
| **CLI-first** | Full `nexus` CLI; scriptable; no GUI required | GUI or IDE plugin | Python API only |
| **Lifecycle enforcement** | State machines with illegal-transition guards | None | None |

The core differentiator: NexusForge treats software development as a **stateful, recoverable process** rather than a single prompt-response cycle. Work survives restarts. Agents learn from past failures via the reflection log. You stay in control via explicit approval gates.

---

## Requirements

- Python 3.11 or 3.12
- [`uv`](https://github.com/astral-sh/uv) package manager (install: `curl -Lsf https://astral.sh/uv/install.sh | sh`)
- An API key for at least one LLM provider, **or** a running [Ollama](https://ollama.com) instance for fully local operation

---

## Installation

```bash
git clone https://github.com/your-org/nexusforge
cd NexusForge
uv sync
```

Verify the install:

```bash
uv run nexus version
# nexusforge 0.1.0
```

---

## Getting Started in 5 Minutes

### 1. Initialize your project

Run this inside the directory you want NexusForge to manage:

```bash
cd my-project
uv run nexus init
```

Output:
```
Initialized /home/user/my-project/.nexus
```

This creates `.nexus/` with empty state files. Edit `.nexus/config.yaml` before proceeding (see [Configuration](#configuration)).

### 2. Check your environment

```bash
uv run nexus doctor
```

Output:
```
           NexusForge Doctor
┌──────────────────────┬────────┬──────────────────────┐
│ Check                │ Status │ Detail               │
├──────────────────────┼────────┼──────────────────────┤
│ .nexus/ directory    │ OK     │                      │
│ config.yaml          │ OK     │ phase=1, provider=.. │
│ API key              │ OK     │ ANTHROPIC_API_KEY set │
│ Provider probe       │ OK     │ claude-opus-4-7      │
└──────────────────────┴────────┴──────────────────────┘
```

If any check fails, fix it before running `nexus start`.

### 3. Create your first task

```bash
uv run nexus task create --title "Add user authentication with JWT"
# Created NF-1: Add user authentication with JWT
```

Group tasks under a feature:

```bash
uv run nexus feature create --title "Auth System"
# Created NF-F1: Auth System

uv run nexus task create --title "Implement JWT token generation" --feature NF-F1
# Created NF-2: Implement JWT token generation

uv run nexus task create --title "Add login endpoint" --feature NF-F1
# Created NF-3: Add login endpoint
```

### 4. Start the orchestrator

```bash
uv run nexus start
# Orchestrator started (PID 12345)
```

The orchestrator runs until all tasks reach `done` or you press `Ctrl+C`. Watch what's happening in another terminal:

```bash
uv run nexus status
# Tasks: 3 total
#   defined: 1
#   in_progress: 1
#   review: 1

uv run nexus logs --follow
# [planner.log] Planner received task NF-2
# [developer.log] Developer received task NF-2
# [qa.log] QA received task NF-2 — passed
# [reviewer.log] Reviewer received task NF-2 — approved
```

### 5. Approve completed features

When all tasks in a feature reach `done`, the feature moves to `ready_for_test`. You review `.nexus/reviews/` and then approve:

```bash
uv run nexus reviews
# ┌──────────┬──────────┐
# │ Task ID  │ Verdict  │
# ├──────────┼──────────┤
# │ NF-2     │ approved │
# │ NF-3     │ approved │
# └──────────┴──────────┘

uv run nexus approve feature NF-F1 --reason "All tests pass, code reviewed"
# Approved NF-F1
```

### 6. Query what the agents learned

```bash
uv run nexus memory query --kind reflection --limit 5
# ┌─────────────────────┬───────────┬────────────┬────────────────────────────────┐
# │ Timestamp           │ Agent     │ Kind       │ Summary                        │
# ├─────────────────────┼───────────┼────────────┼────────────────────────────────┤
# │ 2026-05-11 14:32    │ developer │ reflection │ NF-2 returned from review: ... │
# └─────────────────────┴───────────┴────────────┴────────────────────────────────┘
```

---

## Configuration

All configuration lives in `.nexus/config.yaml`. Edit it with any text editor.

```yaml
# Which phase of development this project is in (1–6, controls feature rollout)
phase: 1

# LLM provider: anthropic | openai | local
model_provider: anthropic

# Model name passed to the provider API
model_name: claude-opus-4-7

# Maximum tokens the provider may return per call
max_context_tokens: 200000

# HTTP timeout for each LLM request (seconds)
request_timeout_seconds: 120

# Retry policy for rate limits and transient errors
retry_max_attempts: 3
retry_backoff_base: 2.0     # seconds for first retry
retry_backoff_max: 30.0     # cap on any single backoff delay

# Only used when model_provider = "local"
local_base_url: http://localhost:11434
```

### Provider options

**Anthropic (default)**
```yaml
model_provider: anthropic
model_name: claude-opus-4-7   # or claude-sonnet-4-6, claude-haiku-4-5-20251001
```
```bash
export ANTHROPIC_API_KEY=sk-ant-...
```

**OpenAI**
```yaml
model_provider: openai
model_name: gpt-4o   # or gpt-4o-mini, o1, etc.
```
```bash
export OPENAI_API_KEY=sk-...
```

**Local (Ollama — fully offline)**
```yaml
model_provider: local
model_name: llama3.2   # any model you have pulled in Ollama
local_base_url: http://localhost:11434
```
```bash
ollama pull llama3.2
ollama serve   # or it runs automatically
```

**API key via OS keyring (optional)**

Instead of environment variables, store keys in your OS keyring:

```bash
python -c "import keyring; keyring.set_password('nexusforge', 'ANTHROPIC_API_KEY', 'sk-ant-...')"
```

NexusForge resolves `keyring:nexusforge:ANTHROPIC_API_KEY` automatically at startup. Keys are never written to disk.

---

## Full Command Reference

### Lifecycle

```
nexus init [--force] [--yes]      Scaffold .nexus/ state directory
nexus start                        Start orchestrator and all agents
nexus stop                         Graceful shutdown via SIGTERM
nexus status                       Tasks by state + in-progress list
nexus version                      Print version and exit
nexus doctor                       Health check: config, keys, provider
```

### Tasks

```
nexus task list [--state STATE] [--agent AGENT]
nexus task show <id>
nexus task create --title TEXT [--feature FEATURE_ID]
```

### Features and Deliveries

```
nexus feature list
nexus feature show <id>
nexus feature create --title TEXT [--description TEXT] [--delivery DELIVERY_ID]

nexus delivery list
nexus delivery create --title TEXT
```

### Reviews and Approvals

```
nexus reviews [--pending]
nexus approve feature|delivery <id> [--reason TEXT]
nexus reject  feature|delivery <id>  --reason TEXT
nexus blockers
nexus why <task-id>
```

### Observability

```
nexus logs [--agent NAME] [--tail N] [--follow]
nexus memory query [--tag T]... [--substring S] [--kind K]... [--limit N]
```

---

## State Files

Everything is human-readable. You can inspect and edit YAML files directly — just restart the orchestrator afterward.

```
.nexus/
├── config.yaml        Configuration (provider, model, phase)
├── tasks.yaml         Task list with states and assignments
├── features.yaml      Feature groups with child task IDs
├── deliveries.yaml    Delivery groups with child feature IDs
├── approvals.yaml     Approval records (feature and delivery)
├── progress.yaml      Append-only log of every state transition
├── memory.log         Append-only agent decision log
├── reflection.log     Append-only lessons-learned log
├── logs/              Per-agent structured log files
│   ├── planner.log
│   ├── developer.log
│   ├── qa.log
│   ├── reviewer.log
│   └── memory.log
└── reviews/           Per-task reviewer write-ups
    └── NF-1.md
```

### Task lifecycle

```
defined → in_progress → review → done
    ↓           ↓
 blocked     blocked
    ↑           ↑
(unblocked) (unblocked)
```

A task can only reach `done` after QA passes. All transitions are logged to `progress.yaml`.

### Feature lifecycle

```
planned → dev_complete → ready_for_test → completed
```

`completed` requires: all tasks `done` + human approval via `nexus approve feature`.

### Delivery lifecycle

```
planned → in_progress → pending_approval → released
```

`released` requires: all features `completed` + human approval via `nexus approve delivery`.

---

## Expected Output Walk-Through

Here is what a complete cycle looks like from the terminal.

**Initialize and configure:**
```bash
$ uv run nexus init
Initialized /home/user/my-project/.nexus

$ uv run nexus doctor
           NexusForge Doctor          
┌──────────────────┬────────┬─────────────────────┐
│ Check            │ Status │ Detail              │
├──────────────────┼────────┼─────────────────────┤
│ .nexus/ dir      │ OK     │                     │
│ config.yaml      │ OK     │ phase=1             │
│ API key          │ OK     │ ANTHROPIC_API_KEY   │
│ Provider probe   │ OK     │ claude-opus-4-7     │
└──────────────────┴────────┴─────────────────────┘
```

**Create work:**
```bash
$ uv run nexus feature create --title "User Registration"
Created NF-F1: User Registration

$ uv run nexus task create --title "Add /register endpoint" --feature NF-F1
Created NF-1: Add /register endpoint

$ uv run nexus task create --title "Write registration tests" --feature NF-F1
Created NF-2: Write registration tests
```

**Run the orchestrator:**
```bash
$ uv run nexus start
Orchestrator started (PID 42891)
```

In another terminal, watch progress:
```bash
$ uv run nexus logs --follow
[planner.log]   Planner received task NF-1
[planner.log]   Planner LLM for NF-1: Assigned to developer
[developer.log] Developer received task NF-1
[developer.log] Developer LLM for NF-1: Implementation complete
[qa.log]        QA received task NF-1 — tests passed
[reviewer.log]  Reviewer received task NF-1 — approved
[planner.log]   Planner received task NF-2
...

$ uv run nexus status
Tasks: 2 total
  done: 2

$ uv run nexus feature list
┌────────┬────────────────────┬────────────────┬───────┐
│ ID     │ Title              │ State          │ Tasks │
├────────┼────────────────────┼────────────────┼───────┤
│ NF-F1  │ User Registration  │ ready_for_test │ 2     │
└────────┴────────────────────┴────────────────┴───────┘
```

**Review and approve:**
```bash
$ uv run nexus reviews
┌──────────┬──────────┐
│ Task ID  │ Verdict  │
├──────────┼──────────┤
│ NF-1     │ approved │
│ NF-2     │ approved │
└──────────┴──────────┘

$ cat .nexus/reviews/NF-1.md
# Review: NF-1

**Verdict:** approved

**Comments:** Implementation is clean. Tests cover happy path and validation errors.

$ uv run nexus approve feature NF-F1 --reason "All tests pass, reviewed manually"
Approved NF-F1
```

**Debug a slow task:**
```bash
$ uv run nexus why NF-3
Task NF-3 — Implement password reset
  State:    blocked
  ✗ Blocked: waiting for email service credentials

Parent Feature: NF-F2 — User Auth
  State: dev_complete
  Pending sibling tasks: NF-4(defined)

Related reflections (1):
  [2026-05-11 14:15] NF-3 returned from review for rework
    Issue: Email service not configured
    Action: Add SMTP credentials to environment before retry
```

---

## Running Offline with a Local Model

NexusForge works entirely without an internet connection when paired with Ollama.

```bash
# Pull a capable model (one-time)
ollama pull llama3.2

# Edit .nexus/config.yaml
model_provider: local
model_name: llama3.2
local_base_url: http://localhost:11434

# Start Ollama (or it starts automatically)
ollama serve

# NexusForge connects to it
uv run nexus start
```

Smaller models produce lower-quality code and reviews. `mistral`, `deepseek-coder`, and `codellama` are reasonable choices. The provider interface is identical — no code changes needed.

---

## Development

All commands assume you are in the project root.

```bash
# Format
uv run ruff format .

# Lint
uv run ruff check .

# Type check (strict mode)
uv run mypy src --strict

# Tests with 85% coverage gate
uv run pytest -q

# Security scan
uv run bandit -r src/ -q

# Dependency vulnerability audit
uv run pip-audit
```

All six checks run automatically in CI for every push (Linux, macOS, Windows × Python 3.11, 3.12).

---

## Project Layout

```
NexusForge/
├── src/nexusforge/
│   ├── cli.py              Typer CLI entry point
│   ├── orchestrator.py     asyncio event loop + state machine
│   ├── agents/             Five agent implementations
│   ├── providers/          LLM provider abstractions (OpenAI, Anthropic, Local)
│   ├── persistence/        Atomic writes + advisory locking
│   └── models/             Pydantic v2 domain models
├── tests/
│   ├── unit/               Fast tests using tmp_path + FakeProvider
│   └── integration/        Subprocess-based crash and contention tests
└── .nexus/                 Runtime state (created by nexus init)
```

---

## Exit Codes

| Code | Meaning |
|---|---|
| `0` | Success |
| `1` | Runtime error — config, provider failure, persistence error |
| `2` | User error — entity not found, illegal transition, bad input |
| `130` | Interrupted by Ctrl+C (SIGINT) |

---

## License

MIT
