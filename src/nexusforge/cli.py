"""Typer CLI entry point for NexusForge."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import signal as _signal
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from typing import NoReturn as _NoReturn

if TYPE_CHECKING:
    from nexusforge.config import NexusConfig

import typer
import yaml
from rich.console import Console
from rich.table import Table

from nexusforge import __version__, logging_setup
from nexusforge.providers.base import LLMProvider

app = typer.Typer(
    name="nexus",
    help="NexusForge — AI multi-agent framework for full-cycle software development.",
    no_args_is_help=True,
)

console = Console()
err_console = Console(stderr=True)

logger = logging.getLogger("nexusforge.cli")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_NEXUS_DIR = Path(".nexus")

_EMPTY_LIST_FILES = [
    "tasks.yaml",
    "features.yaml",
    "deliveries.yaml",
    "approvals.yaml",
]

_EMPTY_STREAM_FILES = [
    "progress.yaml",
    "memory.log",
    "reflection.log",
]

_DEFAULT_CONFIG: dict[str, object] = {
    "phase": 1,
    "model_provider": "anthropic",
    "model_name": "claude-opus-4-7",
    "max_context_tokens": 200_000,
    "request_timeout_seconds": 120,
    # Empty = LLM-simulated QA. Set to e.g. "uv run pytest -q" for real tests.
    "test_command": "",
    "max_context_files": 8,
}

_TAG_DEFAULT: list[str] = []


def _write_utf8(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")


def _exit_error(msg: str, code: int = 1) -> _NoReturn:
    err_console.print(f"[bold red]Error:[/bold red] {msg}")
    raise SystemExit(code)


def _resolve_provider(cfg: NexusConfig) -> LLMProvider:
    """Build a LLMProvider (wrapped with RetryingProvider) from config.

    Args:
        cfg: Validated NexusConfig instance.

    Returns:
        LLMProvider wrapped in RetryingProvider.

    Raises:
        SystemExit(1): If provider package missing or API key unavailable.
    """
    from nexusforge.errors import ProviderError
    from nexusforge.providers.retry import RetryingProvider

    try:
        inner = _build_inner_provider(cfg)
    except (ProviderError, ImportError, OSError, KeyError) as exc:
        _exit_error(str(exc), code=1)

    return RetryingProvider(
        inner,
        max_attempts=cfg.retry_max_attempts,
        backoff_base=cfg.retry_backoff_base,
        backoff_max=cfg.retry_backoff_max,
    )


def _build_inner_provider(cfg: NexusConfig) -> LLMProvider:
    """Instantiate the bare (non-retrying) provider from config.

    Args:
        cfg: Validated NexusConfig instance.

    Returns:
        LLMProvider instance for the configured backend.

    Raises:
        ProviderError: Package not installed or API key missing.
    """
    from nexusforge.providers.keyring_resolver import resolve_api_key

    if cfg.model_provider == "fake":
        from nexusforge.providers.fake import FakeProvider

        return FakeProvider()

    if cfg.model_provider == "anthropic":
        key = (
            resolve_api_key(
                os.environ.get("ANTHROPIC_API_KEY", ""),
                env_fallback=None,
            )
            if os.environ.get("ANTHROPIC_API_KEY")
            else resolve_api_key("keyring:nexusforge:ANTHROPIC_API_KEY")
        )
        from nexusforge.providers.anthropic import AnthropicProvider

        return AnthropicProvider(
            api_key=key,
            model_name=cfg.model_name,
            timeout=float(cfg.request_timeout_seconds),
        )

    if cfg.model_provider == "openai":
        key = (
            resolve_api_key(
                os.environ.get("OPENAI_API_KEY", ""),
                env_fallback=None,
            )
            if os.environ.get("OPENAI_API_KEY")
            else resolve_api_key("keyring:nexusforge:OPENAI_API_KEY")
        )
        from nexusforge.providers.openai import OpenAIProvider

        return OpenAIProvider(
            api_key=key,
            model_name=cfg.model_name,
            timeout=float(cfg.request_timeout_seconds),
        )

    if cfg.model_provider == "local":
        from nexusforge.providers.local import LocalProvider

        return LocalProvider(
            model_name=cfg.model_name,
            base_url=cfg.local_base_url,
            timeout=float(cfg.request_timeout_seconds),
        )

    from nexusforge.errors import ProviderError

    raise ProviderError(f"Unknown provider: {cfg.model_provider!r}")


# ---------------------------------------------------------------------------
# Phase 1 commands
# ---------------------------------------------------------------------------


@app.command()
def version() -> None:
    """Print the NexusForge version and exit."""
    logging_setup.configure()
    console.print(f"nexusforge {__version__}")


@app.command()
def init(
    force: bool = typer.Option(
        False, "--force", help="Overwrite existing .nexus/ directory."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Non-interactive mode."),
) -> None:
    """Scaffold the .nexus/ state directory and initial config."""
    logging_setup.configure()

    if _NEXUS_DIR.exists() and not force:
        _exit_error(
            f"{_NEXUS_DIR} already exists. Use --force to overwrite.",
            code=1,
        )

    if _NEXUS_DIR.exists() and force and not yes:
        confirm = typer.confirm(
            f"This will overwrite existing data in {_NEXUS_DIR}. Continue?",
            default=False,
        )
        if not confirm:
            console.print("Aborted.")
            raise SystemExit(0)

    try:
        _scaffold_nexus_dir()
    except OSError as exc:
        _exit_error(f"Failed to create .nexus/ layout: {exc}", code=1)

    console.print(f"[green]Initialized[/green] {_NEXUS_DIR.resolve()}")


def _scaffold_nexus_dir() -> None:
    """Create the full .nexus/ directory layout with empty state files."""
    _NEXUS_DIR.mkdir(parents=True, exist_ok=True)
    (_NEXUS_DIR / "logs").mkdir(exist_ok=True)
    (_NEXUS_DIR / "reviews").mkdir(exist_ok=True)

    config_path = _NEXUS_DIR / "config.yaml"
    _write_utf8(
        config_path,
        yaml.dump(
            _DEFAULT_CONFIG,
            sort_keys=False,
            default_flow_style=False,
            allow_unicode=True,
        ),
    )

    for name in _EMPTY_LIST_FILES:
        _write_utf8(_NEXUS_DIR / name, "[]\n")

    for name in _EMPTY_STREAM_FILES:
        path = _NEXUS_DIR / name
        if not path.exists():
            _write_utf8(path, "")

    logger.info("Scaffolded .nexus/ at %s", _NEXUS_DIR.resolve())


@app.command()
def doctor() -> None:
    """Check environment, config, and provider connectivity."""
    logging_setup.configure()
    from nexusforge.config import load_config
    from nexusforge.errors import ConfigError as CfgErr

    table = Table(title="NexusForge Doctor", show_header=True)
    table.add_column("Check", style="cyan")
    table.add_column("Status")
    table.add_column("Detail")

    all_ok = True

    nexus_ok = _NEXUS_DIR.exists() and _NEXUS_DIR.is_dir()
    table.add_row(
        ".nexus/ directory",
        "[green]OK[/green]" if nexus_ok else "[red]FAIL[/red]",
        str(_NEXUS_DIR.resolve()) if nexus_ok else "Run 'nexus init' first",
    )
    all_ok = all_ok and nexus_ok

    config_detail = ""
    config_ok = False
    cfg = None
    try:
        cfg = load_config()
        config_ok = True
        config_detail = f"phase={cfg.phase} provider={cfg.model_provider}"
    except CfgErr as exc:
        config_detail = str(exc)

    table.add_row(
        "config.yaml",
        "[green]OK[/green]" if config_ok else "[red]FAIL[/red]",
        config_detail,
    )
    all_ok = all_ok and config_ok

    env_checks = {
        "ANTHROPIC_API_KEY": "anthropic",
        "OPENAI_API_KEY": "openai",
    }
    for var, provider in env_checks.items():
        present = bool(os.environ.get(var))
        table.add_row(
            var,
            "[green]SET[/green]" if present else "[yellow]NOT SET[/yellow]",
            f"Required for {provider} provider" if not present else "",
        )

    # Phase 5: provider probe
    if config_ok and cfg is not None and cfg.model_provider != "fake":
        probe_ok, probe_detail = _probe_provider(cfg)
        table.add_row(
            "Provider probe",
            "[green]OK[/green]" if probe_ok else "[yellow]SKIP/FAIL[/yellow]",
            probe_detail,
        )

    console.print(table)

    if not all_ok:
        raise SystemExit(1)


def _probe_provider(cfg: NexusConfig) -> tuple[bool, str]:
    """Attempt a minimal completion to verify the configured provider is reachable.

    Returns (success, detail_string).
    """
    from nexusforge.errors import ProviderError
    from nexusforge.providers.base import Message

    try:
        provider = _build_inner_provider(cfg)
        result = asyncio.run(
            provider.complete([Message(role="user", content="ping")], max_tokens=1)
        )
        return True, f"{cfg.model_provider} responded ({result.model})"
    except ProviderError as exc:
        return False, _redact_str(str(exc))
    except Exception as exc:
        return False, _redact_str(str(exc))


def _redact_str(text: str) -> str:
    """Redact known secret patterns from an error string."""
    import re

    patterns = [
        (r"(sk-[A-Za-z0-9\-_]{10,})", "[REDACTED]"),
        (r"(Bearer\s+)\S+", r"\1[REDACTED]"),
    ]
    for pattern, replacement in patterns:
        text = re.sub(pattern, replacement, text)
    return text


# ---------------------------------------------------------------------------
# Requirements planning helpers
# ---------------------------------------------------------------------------

_PLAN_PROMPT = """\
You are a software project planner. Decompose the following requirements into a \
development plan.

Return ONLY a JSON object — no markdown fences, no explanation, no preamble.

Schema:
{{
  "features": [
    {{
      "title": "Short feature name (3-6 words)",
      "description": "What this feature provides to users",
      "tasks": [
        {{
          "title": "Action-oriented task title (verb phrase)",
          "description": "Implementation approach and what to verify",
          "acceptance_criteria": ["specific testable criterion", "..."],
          "depends_on_indices": []
        }}
      ]
    }}
  ]
}}

RULES:
- Each task covers BOTH implementation AND unit tests as one deliverable
- Never create a separate task just for writing tests — tests belong inside their task
- Use action verbs: "Add X", "Implement Y", "Create Z endpoint"
- Group closely related work under one feature
- Acceptance criteria must be specific and independently verifiable
- Use depends_on_indices (0-based index into this feature's task list) only when a task
  truly cannot start until another finishes — independent tasks should run in parallel
  so the orchestrator can process them concurrently

REQUIREMENTS:
{content}
"""


def _extract_plan_json(text: str) -> dict[str, Any] | None:
    """Extract a JSON object from raw LLM output.

    Tries three strategies in order:
    1. Bare JSON parse of the full text.
    2. Strip markdown code fences (```json ... ```) then parse.
    3. Slice from first ``{`` to last ``}`` then parse.

    Args:
        text: Raw LLM completion text.

    Returns:
        Parsed dict, or None if no valid JSON object found.
    """
    stripped = text.strip()

    try:
        data = json.loads(stripped)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass

    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", stripped)
    if fence:
        try:
            data = json.loads(fence.group(1).strip())
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass

    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end > start:
        try:
            data = json.loads(stripped[start : end + 1])
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass

    return None


async def _call_plan_llm(provider: LLMProvider, content: str) -> dict[str, Any] | None:
    """Send the requirements content to the LLM and parse the structured response.

    Args:
        provider: Configured LLM provider.
        content: Raw requirements file text.

    Returns:
        Parsed plan dict with a ``features`` key, or None on parse failure.
    """
    from nexusforge.providers.base import Message

    prompt = _PLAN_PROMPT.format(content=content)
    result = await provider.complete(
        [Message(role="user", content=prompt)],
        max_tokens=4096,
        temperature=0.0,
    )
    return _extract_plan_json(result.text)


def _render_plan_preview(features_raw: list[Any]) -> None:
    """Print a human-readable preview of the parsed plan.

    Args:
        features_raw: List of raw feature dicts from LLM output.
    """
    total_tasks = sum(
        len(f.get("tasks", [])) for f in features_raw if isinstance(f, dict)
    )
    console.print(
        f"\n[bold]Plan:[/bold] {len(features_raw)} features, {total_tasks} tasks\n"
    )
    for feat in features_raw:
        if not isinstance(feat, dict):
            continue
        console.print(f"[bold cyan]▶ {feat.get('title', '?')}[/bold cyan]")
        desc = str(feat.get("description", ""))
        if desc:
            console.print(f"  [dim]{desc}[/dim]")
        for task in feat.get("tasks", []):
            if not isinstance(task, dict):
                continue
            console.print(f"  [green]•[/green] {task.get('title', '?')}")
            for criterion in task.get("acceptance_criteria", []):
                console.print(f"    [dim]✓ {criterion}[/dim]")
        console.print()


def _write_plan_to_disk(features_raw: list[Any]) -> tuple[int, int]:
    """Create Feature and Task records from parsed plan data.

    Reads existing IDs so new ones never collide. Writes both
    features.yaml and tasks.yaml atomically.

    Args:
        features_raw: List of raw feature dicts from LLM output.

    Returns:
        Tuple of (features_created, tasks_created).
    """
    from nexusforge.errors import StateCorruptionError
    from nexusforge.models.feature import Feature, FeatureState
    from nexusforge.models.task import Task, TaskState
    from nexusforge.persistence.store import read_model_list, write_model_list

    try:
        existing_features = read_model_list(_NEXUS_DIR / "features.yaml", Feature)
    except StateCorruptionError:
        existing_features = []
    try:
        existing_tasks = read_model_list(_NEXUS_DIR / "tasks.yaml", Task)
    except StateCorruptionError:
        existing_tasks = []

    feature_max = max(
        (
            int(f.id.removeprefix("NF-F"))
            for f in existing_features
            if f.id.startswith("NF-F")
        ),
        default=0,
    )
    task_max = max(
        (int(t.id.split("-")[1]) for t in existing_tasks if t.id.startswith("NF-")),
        default=0,
    )

    now = datetime.now(UTC)
    new_features: list[Feature] = []
    new_tasks: list[Task] = []

    for feat_idx, feat in enumerate(features_raw, start=1):
        if not isinstance(feat, dict):
            continue

        feature_id = f"NF-F{feature_max + feat_idx}"
        tasks_raw_for_feat = [t for t in feat.get("tasks", []) if isinstance(t, dict)]

        # Pre-assign IDs for all tasks in this feature so dependency indices
        # can be resolved to real task IDs before any Task object is created.
        feat_base = task_max + len(new_tasks)
        feat_task_ids = [
            f"NF-{feat_base + j + 1}" for j in range(len(tasks_raw_for_feat))
        ]

        for j, task_raw in enumerate(tasks_raw_for_feat):
            task_id = feat_task_ids[j]

            criteria_raw = task_raw.get("acceptance_criteria", [])
            criteria = (
                [str(c) for c in criteria_raw if c]
                if isinstance(criteria_raw, list)
                else []
            )

            # Resolve depends_on_indices → task IDs within the same feature.
            dep_indices_raw = task_raw.get("depends_on_indices", [])
            depends_on = [
                feat_task_ids[i]
                for i in (dep_indices_raw if isinstance(dep_indices_raw, list) else [])
                if isinstance(i, int) and 0 <= i < len(feat_task_ids) and i != j
            ]

            new_tasks.append(
                Task(
                    id=task_id,
                    title=str(task_raw.get("title", f"Task {feat_base + j + 1}")),
                    description=str(task_raw.get("description", "")),
                    state=TaskState.DEFINED,
                    feature_id=feature_id,
                    acceptance_criteria=criteria,
                    depends_on=depends_on,
                    created_at=now,
                    updated_at=now,
                )
            )

        new_features.append(
            Feature(
                id=feature_id,
                title=str(feat.get("title", f"Feature {feature_max + feat_idx}")),
                description=str(feat.get("description", "")),
                state=FeatureState.PLANNED,
                task_ids=feat_task_ids,
                created_at=now,
                updated_at=now,
            )
        )

    write_model_list(_NEXUS_DIR / "features.yaml", [*existing_features, *new_features])
    write_model_list(_NEXUS_DIR / "tasks.yaml", [*existing_tasks, *new_tasks])
    return len(new_features), len(new_tasks)


@app.command()
def plan(
    requirements_file: Path = typer.Argument(  # noqa: B008
        Path("REQUIREMENTS.md"),
        help="Requirements file to decompose (markdown or plain text).",
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Preview plan without writing to disk."
    ),
) -> None:
    """Parse a requirements file and auto-create features and tasks using the LLM.

    Each generated task covers both implementation and unit tests — they are
    never split into separate tasks.
    """
    logging_setup.configure()
    from nexusforge.config import load_config
    from nexusforge.errors import ConfigError

    if not requirements_file.exists():
        _exit_error(f"Requirements file not found: {requirements_file}", code=2)

    content = requirements_file.read_text(encoding="utf-8").strip()
    if not content:
        _exit_error(f"Requirements file is empty: {requirements_file}", code=2)

    if not _NEXUS_DIR.exists():
        _exit_error("Not initialized. Run 'nexus init' first.", code=1)

    try:
        cfg = load_config()
    except ConfigError as exc:
        _exit_error(str(exc), code=1)
        return

    provider = _resolve_provider(cfg)
    console.print(
        f"[dim]Decomposing {requirements_file.name} with {cfg.model_name}...[/dim]"
    )

    plan_data = asyncio.run(_call_plan_llm(provider, content))
    if plan_data is None:
        _exit_error(
            "LLM returned unparseable output. "
            "Try again or simplify the requirements file.",
            code=1,
        )
        return

    features_raw = plan_data.get("features", [])
    if not features_raw or not isinstance(features_raw, list):
        _exit_error(
            "LLM returned no features. Check requirements file content.",
            code=1,
        )
        return

    _render_plan_preview(features_raw)

    if dry_run:
        console.print("[dim](dry-run — nothing written)[/dim]")
        return

    n_features, n_tasks = _write_plan_to_disk(features_raw)
    console.print(
        f"[green]Created[/green] {n_features} feature(s) and {n_tasks} task(s). "
        "Run [bold]nexus start[/bold] to begin."
    )


# ---------------------------------------------------------------------------
# Phase 2 commands
# ---------------------------------------------------------------------------


@app.command()
def start() -> None:
    """Run orchestrator + all agents."""
    logging_setup.configure()
    from nexusforge.config import load_config
    from nexusforge.errors import ConfigError
    from nexusforge.orchestrator import Orchestrator

    if not _NEXUS_DIR.exists():
        _exit_error("Not initialized. Run 'nexus init' first.", code=1)

    pid_file = _NEXUS_DIR / "orchestrator.pid"
    if pid_file.exists():
        _exit_error("Orchestrator already running (found orchestrator.pid).", code=1)

    try:
        cfg = load_config()
    except ConfigError as exc:
        _exit_error(str(exc), code=1)
        return

    provider = _resolve_provider(cfg)
    orch = Orchestrator(nexus_dir=_NEXUS_DIR, provider=provider)

    pid_file.write_text(str(os.getpid()), encoding="utf-8")
    console.print(f"[green]Orchestrator started[/green] (PID {os.getpid()})")

    def _on_sigterm(signum: int, frame: object) -> None:
        del signum, frame  # unused signal handler args
        logger.info("Received SIGTERM — requesting graceful shutdown")
        orch.request_shutdown()

    import contextlib

    with contextlib.suppress(OSError, ValueError):
        _signal.signal(_signal.SIGTERM, _on_sigterm)

    try:
        asyncio.run(orch.run())
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted.[/yellow]")
        raise SystemExit(130) from None
    finally:
        pid_file.unlink(missing_ok=True)


@app.command()
def stop() -> None:
    """Graceful shutdown of running orchestrator."""
    logging_setup.configure()

    pid_file = _NEXUS_DIR / "orchestrator.pid"
    if not pid_file.exists():
        _exit_error("No orchestrator running (orchestrator.pid not found).", code=1)

    try:
        pid = int(pid_file.read_text(encoding="utf-8").strip())
    except (ValueError, OSError) as exc:
        _exit_error(f"Cannot read PID file: {exc}", code=1)
        return

    try:
        os.kill(pid, _signal.SIGTERM)
        console.print(f"[green]Sent SIGTERM to orchestrator[/green] (PID {pid})")
    except ProcessLookupError:
        console.print("[yellow]Orchestrator not running (stale PID file).[/yellow]")
        pid_file.unlink(missing_ok=True)
    except PermissionError as exc:
        _exit_error(f"Cannot send signal: {exc}", code=1)


@app.command()
def status() -> None:
    """Show in-progress tasks and state summary."""
    logging_setup.configure()
    from nexusforge.errors import StateCorruptionError
    from nexusforge.models.task import Task, TaskState
    from nexusforge.persistence.store import read_model_list

    tasks_path = _NEXUS_DIR / "tasks.yaml"
    if not tasks_path.exists():
        _exit_error("Not initialized. Run 'nexus init' first.", code=1)

    try:
        tasks = read_model_list(tasks_path, Task)
    except StateCorruptionError as exc:
        _exit_error(str(exc), code=1)
        return

    counts: Counter[str] = Counter(t.state.value for t in tasks)
    console.print(f"[bold]Tasks:[/bold] {len(tasks)} total")
    for state_val, count in sorted(counts.items()):
        console.print(f"  {state_val}: {count}")

    in_progress = [t for t in tasks if t.state == TaskState.IN_PROGRESS]
    if in_progress:
        console.print("\n[bold]In Progress:[/bold]")
        for t in in_progress:
            console.print(f"  {t.id} — {t.title} (assigned: {t.assigned_to or '?'})")


# ---------------------------------------------------------------------------
# task subcommands
# ---------------------------------------------------------------------------

task_app = typer.Typer(help="Task management commands.")
app.add_typer(task_app, name="task")


@task_app.command("list")
def task_list(
    state: str = typer.Option("", "--state", help="Filter by state."),
    agent: str = typer.Option("", "--agent", help="Filter by assigned agent."),
) -> None:
    """List tasks."""
    logging_setup.configure()
    from nexusforge.errors import StateCorruptionError
    from nexusforge.models.task import Task
    from nexusforge.persistence.store import read_model_list

    tasks_path = _NEXUS_DIR / "tasks.yaml"
    if not tasks_path.exists():
        _exit_error("Not initialized. Run 'nexus init' first.", code=1)

    try:
        tasks = read_model_list(tasks_path, Task)
    except StateCorruptionError as exc:
        _exit_error(str(exc), code=1)
        return

    if state:
        tasks = [t for t in tasks if t.state.value == state]
    if agent:
        tasks = [t for t in tasks if t.assigned_to == agent]

    table = Table(title="Tasks", show_header=True)
    table.add_column("ID", style="cyan")
    table.add_column("Title")
    table.add_column("State")
    table.add_column("Assigned To")

    for t in tasks:
        table.add_row(t.id, t.title, t.state.value, t.assigned_to or "")

    console.print(table)


@task_app.command("show")
def task_show(task_id: str = typer.Argument(..., help="Task ID (e.g. NF-1).")) -> None:
    """Show task details."""
    logging_setup.configure()
    from nexusforge.errors import StateCorruptionError
    from nexusforge.models.task import Task
    from nexusforge.persistence.store import read_model_list

    tasks_path = _NEXUS_DIR / "tasks.yaml"
    try:
        tasks = read_model_list(tasks_path, Task)
    except StateCorruptionError as exc:
        _exit_error(str(exc), code=1)
        return

    matching = [t for t in tasks if t.id == task_id]
    if not matching:
        _exit_error(f"Task {task_id!r} not found.", code=2)
        return

    t = matching[0]
    console.print(f"[bold]ID:[/bold]          {t.id}")
    console.print(f"[bold]Title:[/bold]       {t.title}")
    console.print(f"[bold]State:[/bold]       {t.state.value}")
    console.print(f"[bold]Assigned:[/bold]    {t.assigned_to or '—'}")
    console.print(f"[bold]Feature:[/bold]     {t.feature_id or '—'}")
    if t.description:
        console.print(f"[bold]Description:[/bold] {t.description}")
    if t.acceptance_criteria:
        console.print("[bold]Criteria:[/bold]")
        for ac in t.acceptance_criteria:
            console.print(f"  • {ac}")


@task_app.command("create")
def task_create(
    title: str = typer.Option(..., "--title", help="Task title."),
    feature: str = typer.Option("", "--feature", help="Parent feature ID."),
) -> None:
    """Create a task in 'defined' state."""
    logging_setup.configure()
    from nexusforge.errors import StateCorruptionError
    from nexusforge.models.task import Task, TaskState
    from nexusforge.persistence.store import read_model_list, write_model_list

    tasks_path = _NEXUS_DIR / "tasks.yaml"
    try:
        existing = read_model_list(tasks_path, Task)
    except StateCorruptionError:
        existing = []

    max_n = 0
    for t in existing:
        try:
            n = int(t.id.split("-")[1])
            if n > max_n:
                max_n = n
        except (IndexError, ValueError):
            pass

    now = datetime.now(UTC)
    new_task = Task(
        id=f"NF-{max_n + 1}",
        title=title,
        state=TaskState.DEFINED,
        feature_id=feature or None,
        created_at=now,
        updated_at=now,
    )
    write_model_list(tasks_path, [*existing, new_task])
    console.print(f"[green]Created[/green] {new_task.id}: {new_task.title}")


# ---------------------------------------------------------------------------
# feature / delivery subcommands (Phase 4 stubs)
# ---------------------------------------------------------------------------

feature_app = typer.Typer(help="Feature management commands. (Phase 4)")
app.add_typer(feature_app, name="feature")


@feature_app.command("list")
def feature_list() -> None:
    """List features."""
    logging_setup.configure()
    from nexusforge.errors import StateCorruptionError
    from nexusforge.models.feature import Feature
    from nexusforge.persistence.store import read_model_list

    try:
        features = read_model_list(_NEXUS_DIR / "features.yaml", Feature)
    except StateCorruptionError as exc:
        _exit_error(str(exc), code=1)

    table = Table(title="Features", show_header=True)
    table.add_column("ID", style="cyan")
    table.add_column("Title")
    table.add_column("State")
    table.add_column("Tasks")
    for f in features:
        table.add_row(f.id, f.title, f.state.value, str(len(f.task_ids)))
    console.print(table)


@feature_app.command("show")
def feature_show(feature_id: str = typer.Argument(...)) -> None:
    """Show feature details."""
    logging_setup.configure()
    from nexusforge.errors import StateCorruptionError
    from nexusforge.models.feature import Feature
    from nexusforge.persistence.store import read_model_list

    try:
        features = read_model_list(_NEXUS_DIR / "features.yaml", Feature)
    except StateCorruptionError as exc:
        _exit_error(str(exc), code=1)

    matching = [f for f in features if f.id == feature_id]
    if not matching:
        _exit_error(f"Feature {feature_id!r} not found.", code=2)

    f = matching[0]
    console.print(f"[bold]ID:[/bold]       {f.id}")
    console.print(f"[bold]Title:[/bold]    {f.title}")
    console.print(f"[bold]State:[/bold]    {f.state.value}")
    console.print(f"[bold]Tasks:[/bold]    {', '.join(f.task_ids) or '—'}")
    console.print(f"[bold]Delivery:[/bold] {f.delivery_id or '—'}")


@feature_app.command("create")
def feature_create(
    title: str = typer.Option(..., "--title", help="Feature title."),
    description: str = typer.Option("", "--description", help="Feature description."),
    delivery: str = typer.Option("", "--delivery", help="Parent delivery ID."),
) -> None:
    """Create a new feature in 'planned' state."""
    logging_setup.configure()
    from datetime import UTC, datetime

    from nexusforge.errors import StateCorruptionError
    from nexusforge.models.feature import Feature, FeatureState
    from nexusforge.persistence.store import read_model_list, write_model_list

    features_path = _NEXUS_DIR / "features.yaml"
    if not features_path.exists():
        _exit_error("Not initialized. Run 'nexus init' first.", code=1)

    try:
        existing = read_model_list(features_path, Feature)
    except StateCorruptionError as exc:
        _exit_error(str(exc), code=1)

    feature_num = len(existing) + 1
    feature_id = f"NF-F{feature_num}"
    now = datetime.now(UTC)
    new_feature = Feature(
        id=feature_id,
        title=title,
        description=description,
        state=FeatureState.PLANNED,
        delivery_id=delivery or None,
        created_at=now,
        updated_at=now,
    )
    write_model_list(features_path, [*existing, new_feature])
    console.print(f"[green]Created[/green] {new_feature.id}: {new_feature.title}")


delivery_app = typer.Typer(help="Delivery management commands.")
app.add_typer(delivery_app, name="delivery")


@delivery_app.command("list")
def delivery_list() -> None:
    """List deliveries."""
    logging_setup.configure()
    from nexusforge.errors import StateCorruptionError
    from nexusforge.models.delivery import Delivery
    from nexusforge.persistence.store import read_model_list

    try:
        deliveries = read_model_list(_NEXUS_DIR / "deliveries.yaml", Delivery)
    except StateCorruptionError as exc:
        _exit_error(str(exc), code=1)

    table = Table(title="Deliveries", show_header=True)
    table.add_column("ID", style="cyan")
    table.add_column("Title")
    table.add_column("State")
    table.add_column("Features")
    for d in deliveries:
        table.add_row(d.id, d.title, d.state.value, str(len(d.feature_ids)))
    console.print(table)


@delivery_app.command("create")
def delivery_create(
    title: str = typer.Option(..., "--title", help="Delivery title."),
) -> None:
    """Create a new delivery in 'planned' state."""
    logging_setup.configure()
    from datetime import UTC, datetime

    from nexusforge.errors import StateCorruptionError
    from nexusforge.models.delivery import Delivery, DeliveryState
    from nexusforge.persistence.store import read_model_list, write_model_list

    deliveries_path = _NEXUS_DIR / "deliveries.yaml"
    if not deliveries_path.exists():
        _exit_error("Not initialized. Run 'nexus init' first.", code=1)

    try:
        existing = read_model_list(deliveries_path, Delivery)
    except StateCorruptionError as exc:
        _exit_error(str(exc), code=1)

    delivery_num = len(existing) + 1
    delivery_id = f"NF-D{delivery_num}"
    now = datetime.now(UTC)
    new_delivery = Delivery(
        id=delivery_id,
        title=title,
        state=DeliveryState.PLANNED,
        created_at=now,
        updated_at=now,
    )
    write_model_list(deliveries_path, [*existing, new_delivery])
    console.print(f"[green]Created[/green] {new_delivery.id}: {new_delivery.title}")


@app.command()
def reviews(pending: bool = typer.Option(False, "--pending")) -> None:
    """List review files in .nexus/reviews/."""
    logging_setup.configure()

    reviews_dir = _NEXUS_DIR / "reviews"
    if not reviews_dir.exists():
        console.print("[dim]No reviews yet.[/dim]")
        return

    files = sorted(reviews_dir.glob("*.md"))
    if not files:
        console.print("[dim]No reviews yet.[/dim]")
        return

    table = Table(title="Reviews", show_header=True)
    table.add_column("Task ID", style="cyan")
    table.add_column("Verdict")
    for path in files:
        text = path.read_text(encoding="utf-8")
        verdict = "unknown"
        for line in text.splitlines():
            if line.startswith("**Verdict:**"):
                verdict = line.split("**Verdict:**")[-1].strip()
                break
        if pending and verdict == "approved":
            continue
        table.add_row(path.stem, verdict)
    console.print(table)


def _write_approval_entry(
    entity_type: str, entity_id: str, verdict: str, reason: str
) -> None:
    from nexusforge.models.approval import Approval
    from nexusforge.persistence.store import read_model_list, write_model_list

    existing = read_model_list(_NEXUS_DIR / "approvals.yaml", Approval)
    new_entry = Approval(
        entity_id=entity_id,
        entity_type=entity_type,  # type: ignore[arg-type]
        approver="human",
        verdict=verdict,  # type: ignore[arg-type]
        reason=reason or None,
        timestamp=datetime.now(UTC),
    )
    write_model_list(_NEXUS_DIR / "approvals.yaml", [*existing, new_entry])


@app.command()
def approve(
    entity_type: str = typer.Argument(..., help="feature or delivery"),
    entity_id: str = typer.Argument(...),
    reason: str = typer.Option("", "--reason"),
) -> None:
    """Record an approval for a feature or delivery."""
    logging_setup.configure()
    if entity_type not in ("feature", "delivery"):
        _exit_error("entity_type must be 'feature' or 'delivery'", code=2)

    _write_approval_entry(entity_type, entity_id, "approved", reason)
    console.print(f"[green]Approved[/green] {entity_type} {entity_id}")


@app.command()
def reject(
    entity_type: str = typer.Argument(..., help="feature or delivery"),
    entity_id: str = typer.Argument(...),
    reason: str = typer.Option(..., "--reason"),
) -> None:
    """Record a rejection for a feature or delivery."""
    logging_setup.configure()
    if entity_type not in ("feature", "delivery"):
        _exit_error("entity_type must be 'feature' or 'delivery'", code=2)

    _write_approval_entry(entity_type, entity_id, "rejected", reason)

    from nexusforge.models.memory_event import MemoryEvent, MemoryKind
    from nexusforge.persistence.atomic import append_yaml_doc

    event = MemoryEvent(
        timestamp=datetime.now(UTC),
        agent="human",
        kind=MemoryKind.REFLECTION,
        summary=f"{entity_type.capitalize()} {entity_id} rejected",
        issue=reason,
        corrective_action="Address rejection reason and re-submit for approval",
    )
    append_yaml_doc(
        _NEXUS_DIR / "reflection.log",
        event.model_dump(mode="json"),
    )
    console.print(f"[yellow]Rejected[/yellow] {entity_type} {entity_id}: {reason}")


@app.command()
def blockers() -> None:
    """Show blocked tasks."""
    logging_setup.configure()
    from nexusforge.errors import StateCorruptionError
    from nexusforge.models.task import Task, TaskState
    from nexusforge.persistence.store import read_model_list

    tasks_path = _NEXUS_DIR / "tasks.yaml"
    if not tasks_path.exists():
        _exit_error("Not initialized. Run 'nexus init' first.", code=1)

    try:
        tasks = read_model_list(tasks_path, Task)
    except StateCorruptionError as exc:
        _exit_error(str(exc), code=1)
        return

    blocked = [t for t in tasks if t.state == TaskState.BLOCKED]
    if not blocked:
        console.print("[dim]No blocked tasks.[/dim]")
        return
    for t in blocked:
        console.print(f"{t.id} — {t.title}: {t.blocked_reason or 'no reason given'}")


@app.command()
def why(task_id: str = typer.Argument(...)) -> None:
    """Explain delays and dependency chain for a task."""
    logging_setup.configure()
    from nexusforge.errors import StateCorruptionError
    from nexusforge.models.task import Task, TaskState
    from nexusforge.persistence.store import read_model_list

    try:
        tasks = read_model_list(_NEXUS_DIR / "tasks.yaml", Task)
    except StateCorruptionError as exc:
        _exit_error(str(exc), code=1)

    task_map = {t.id: t for t in tasks}
    if task_id not in task_map:
        _exit_error(f"Task {task_id!r} not found.", code=2)

    task = task_map[task_id]
    _why_print_header(task)

    if task.state == TaskState.DONE:
        console.print("[green]  ✓ Complete — no delays.[/green]")
        return

    if task.state == TaskState.BLOCKED:
        console.print(
            f"[red]  ✗ Blocked:[/red] {task.blocked_reason or 'no reason given'}"
        )

    _why_print_feature_chain(task_id, task, tasks)
    _why_print_reflections(task_id)


def _why_print_header(task: object) -> None:
    """Print the task header line (id, title, state, assignee).

    Args:
        task: Task instance with id, title, state, assigned_to attributes.
    """
    from nexusforge.models.task import Task

    assert isinstance(task, Task)
    console.print(f"[bold cyan]Task {task.id}[/bold cyan] — {task.title}")
    console.print(f"  State:    {task.state.value}")
    if task.assigned_to:
        console.print(f"  Assigned: {task.assigned_to}")


def _why_print_feature_chain(
    task_id: str, task: object, all_tasks: Sequence[object]
) -> None:
    """Print parent feature, pending siblings, and parent delivery.

    Args:
        task_id: The ID of the task being explained.
        task: Task instance.
        all_tasks: All tasks loaded from tasks.yaml (for sibling lookup).
    """
    from nexusforge.errors import StateCorruptionError
    from nexusforge.models.delivery import Delivery
    from nexusforge.models.feature import Feature
    from nexusforge.models.task import Task, TaskState
    from nexusforge.persistence.store import read_model_list

    assert isinstance(task, Task)
    if not task.feature_id:
        return

    try:
        features = read_model_list(_NEXUS_DIR / "features.yaml", Feature)
    except StateCorruptionError:
        return

    feature = next((f for f in features if f.id == task.feature_id), None)
    if feature is None:
        return

    console.print(f"\n[bold]Parent Feature:[/bold] {feature.id} — {feature.title}")
    console.print(f"  State: {feature.state.value}")

    typed_tasks = [t for t in all_tasks if isinstance(t, Task)]
    pending = [
        t
        for t in typed_tasks
        if t.id != task_id and t.id in feature.task_ids and t.state != TaskState.DONE
    ]
    if pending:
        siblings = ", ".join(f"{t.id}({t.state.value})" for t in pending)
        console.print(f"  Pending sibling tasks: {siblings}")

    if not feature.delivery_id:
        return

    try:
        deliveries = read_model_list(_NEXUS_DIR / "deliveries.yaml", Delivery)
    except StateCorruptionError:
        return

    delivery = next((d for d in deliveries if d.id == feature.delivery_id), None)
    if delivery:
        console.print(
            f"\n[bold]Parent Delivery:[/bold] {delivery.id} — {delivery.title}"
        )
        console.print(f"  State: {delivery.state.value}")


def _why_print_reflections(task_id: str) -> None:
    """Print related reflection events for *task_id*.

    Args:
        task_id: Task ID to search for in reflection.log.
    """
    from nexusforge.agents.memory import query_memory
    from nexusforge.models.memory_event import MemoryKind

    reflections = query_memory(
        _NEXUS_DIR,
        kinds=[MemoryKind.REFLECTION],
        substring=task_id,
        limit=5,
    )
    if not reflections:
        return

    console.print(f"\n[bold]Related reflections ({len(reflections)}):[/bold]")
    for r in reflections:
        console.print(f"  [{r.timestamp.strftime('%Y-%m-%d %H:%M')}] {r.summary}")
        if r.issue:
            console.print(f"    Issue: {r.issue}")
        if r.corrective_action:
            console.print(f"    Action: {r.corrective_action}")


@app.command()
def logs(
    agent: str = typer.Option("", "--agent"),
    tail: int = typer.Option(50, "--tail"),
    follow: bool = typer.Option(False, "--follow"),
) -> None:
    """Stream agent logs from .nexus/logs/."""
    import time

    logging_setup.configure()

    logs_dir = _NEXUS_DIR / "logs"
    if not logs_dir.exists():
        console.print("[dim]No logs yet.[/dim]")
        return

    log_files = [logs_dir / f"{agent}.log"] if agent else sorted(logs_dir.glob("*.log"))

    if follow:
        _logs_follow(log_files, tail)
        return

    for log_file in log_files:
        if not log_file.exists():
            console.print(f"[yellow]No log found: {log_file.name}[/yellow]")
            continue
        lines = log_file.read_text(encoding="utf-8").splitlines()
        shown = lines[-tail:] if tail > 0 else lines
        console.print(f"[bold cyan]=== {log_file.name} ===[/bold cyan]")
        for line in shown:
            console.print(line)

    # silence "imported but unused" for time — it's used in _logs_follow
    _ = time


def _logs_follow(log_files: list[Path], tail: int) -> None:
    """Print the last *tail* lines of each log file, then stream new lines.

    Args:
        log_files: Log file paths to follow.
        tail: Number of historical lines to show on start.
    """
    import time

    positions: dict[Path, int] = {}

    # Show initial tail for each existing file.
    for log_file in log_files:
        if not log_file.exists():
            continue
        lines = log_file.read_text(encoding="utf-8").splitlines()
        shown = lines[-tail:] if tail > 0 else lines
        console.print(f"[bold cyan]=== {log_file.name} ===[/bold cyan]")
        for line in shown:
            console.print(line)
        positions[log_file] = log_file.stat().st_size

    console.print("[dim](Following — press Ctrl+C to stop)[/dim]")
    try:
        while True:
            time.sleep(0.1)
            # Re-discover files in case new agent logs appear.
            current = sorted(log_files[0].parent.glob("*.log")) if log_files else []
            for log_file in current:
                if not log_file.exists():
                    continue
                size = log_file.stat().st_size
                pos = positions.get(log_file, size)
                if size > pos:
                    with log_file.open(encoding="utf-8") as fh:
                        fh.seek(pos)
                        new_text = fh.read()
                    positions[log_file] = size
                    prefix = f"[bold cyan][{log_file.name}][/bold cyan] "
                    for line in new_text.splitlines():
                        console.print(prefix + line)
    except KeyboardInterrupt:
        pass


# ---------------------------------------------------------------------------
# memory subcommands (Phase 3 stubs)
# ---------------------------------------------------------------------------

memory_app = typer.Typer(help="Memory query commands. (Phase 3)")
app.add_typer(memory_app, name="memory")


@memory_app.command("query")
def memory_query(
    tag: list[str] = typer.Option(_TAG_DEFAULT, help="Filter by tag (repeatable)."),  # noqa: B008
    substring: str = typer.Option("", "--substring"),
    kind: list[str] = typer.Option(_TAG_DEFAULT, "--kind", help="Filter by kind."),  # noqa: B008
    limit: int = typer.Option(20, "--limit"),
) -> None:
    """Query the memory and reflection logs."""
    logging_setup.configure()
    from nexusforge.agents.memory import query_memory
    from nexusforge.models.memory_event import MemoryKind

    kinds: list[MemoryKind] | None = None
    if kind:
        try:
            kinds = [MemoryKind(k) for k in kind]
        except ValueError as exc:
            _exit_error(f"Invalid kind: {exc}", code=2)

    events = query_memory(
        _NEXUS_DIR,
        tags=list(tag) or None,
        substring=substring or None,
        kinds=kinds,
        limit=limit,
    )

    if not events:
        console.print("[dim]No matching memory events.[/dim]")
        return

    table = Table(title="Memory", show_header=True)
    table.add_column("Timestamp", style="dim")
    table.add_column("Agent", style="cyan")
    table.add_column("Kind")
    table.add_column("Summary")
    for e in events:
        table.add_row(
            e.timestamp.strftime("%Y-%m-%d %H:%M"),
            e.agent,
            e.kind.value,
            e.summary,
        )
    console.print(table)


if __name__ == "__main__":
    app()
