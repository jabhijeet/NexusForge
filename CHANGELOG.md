# Changelog

All notable changes to NexusForge are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versioning follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

---

## [0.1.0] — 2026-05-12

### Added

**Core infrastructure**
- Five-agent asyncio orchestrator: Planner, Developer, Reviewer, QA, Memory
- YAML-backed filesystem state — no database required
- Atomic writes (`write → fsync → os.replace`) prevent partial state on crash
- Advisory file locking for concurrent append-only log writes
- Cross-platform support: Linux, macOS, Windows; Python 3.11 and 3.12

**CLI (`nexus` command)**
- `nexus init` — scaffold `.nexus/` state directory
- `nexus plan [FILE]` — decompose requirements file into features and tasks using LLM
- `nexus start` / `nexus stop` — orchestrator lifecycle with SIGTERM handling
- `nexus doctor` — environment and provider health check
- `nexus task list / show / create`
- `nexus feature list / show / create`
- `nexus delivery list / create`
- `nexus reviews` / `nexus approve` / `nexus reject`
- `nexus blockers` / `nexus why <task-id>` — dependency chain analysis
- `nexus logs [--follow]` — real-time log streaming
- `nexus memory query` — tag/substring/kind filter over decision and reflection logs

**Agent capabilities**
- Planner scans the project file tree and reads relevant existing source files before planning
- Developer reads project context, writes real code files to disk using structured `## FILE:` format
- QA runs the configured `test_command` (real test suite) or falls back to LLM validation
- Reviewer reads the written files from the task manifest and reviews real code
- Task file manifest system (`.nexus/task_files/<id>.yaml`) tracks Developer output

**Concurrency and resilience**
- Each agent processes up to 3 messages simultaneously via `asyncio.Semaphore`
- `Task.depends_on` — declare task dependencies; orchestrator gates dispatch
- `_complete_or_block` — all LLM provider errors map to BLOCKED task state, never crash the orchestrator
- `RetryingProvider` — exponential backoff with jitter for rate limits and transient errors

**LLM providers**
- `AnthropicProvider` (optional: `nexusforge[anthropic]`)
- `OpenAIProvider` (optional: `nexusforge[openai]`)
- `LocalProvider` — Ollama-compatible HTTP API (optional: `nexusforge[local]`)
- All providers: `nexusforge[all]`
- OS keyring integration for API keys — never stored on disk

**Agile workflow**
- Task lifecycle: `defined → in_progress → review → done` with `blocked` exit state
- Feature lifecycle: `planned → dev_complete → ready_for_test → completed`
- Delivery lifecycle: `planned → in_progress → pending_approval → released`
- Human approval gates via `nexus approve feature|delivery`
- Every state transition logged to `progress.yaml`

**Observability**
- Per-agent structured logs in `.nexus/logs/`
- `memory.log` — decisions and facts
- `reflection.log` — lessons from rework, QA failures, rejections
- Secrets redacted from all log output

**Quality gates**
- 85% line coverage enforced in CI
- `mypy --strict` on all source
- `ruff format + check` (E, F, I, N, UP, B, SIM, RUF rules)
- `bandit -r src/` — zero Medium/High findings
- `pip-audit` — zero known vulnerabilities
- CI matrix: Linux / macOS / Windows × Python 3.11 / 3.12

---

[Unreleased]: https://github.com/your-org/nexusforge/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/your-org/nexusforge/releases/tag/v0.1.0
