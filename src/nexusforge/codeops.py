"""Code operation utilities: project scanning, LLM output parsing, test execution.

These helpers are used by agents to interact with the actual project codebase.
They are intentionally side-effect-free (read-only) or narrowly scoped (write).
All write operations validate paths against the project root before touching disk.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import yaml

# Directories to exclude when scanning the project tree.
_SKIP_DIRS: frozenset[str] = frozenset(
    [
        ".nexus",
        ".git",
        ".venv",
        "venv",
        ".env",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "node_modules",
        "dist",
        "build",
        ".tox",
        ".eggs",
        "target",  # Rust/Java
        ".gradle",
    ]
)

# File extensions that are binary or generated — skip them.
_SKIP_EXTENSIONS: frozenset[str] = frozenset(
    [
        ".pyc",
        ".pyo",
        ".pyd",
        ".so",
        ".dylib",
        ".dll",
        ".exe",
        ".bin",
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".ico",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".whl",
        ".class",
        ".jar",
    ]
)

# Files that describe the project — always read these for context.
_KEY_FILES: list[str] = [
    "README.md",
    "README.rst",
    "CLAUDE.md",
    "REQUIREMENTS.md",
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "package.json",
    "Cargo.toml",
    "go.mod",
    "pom.xml",
    "Makefile",
]

# Characters to truncate key files at (prevent blowing token budget).
_KEY_FILE_MAX_CHARS = 2000
_CONTEXT_FILE_MAX_CHARS = 3000


def scan_project_tree(project_dir: Path, max_files: int = 200) -> list[Path]:
    """Return relative paths of non-binary source files in the project.

    Skips hidden directories, virtual environments, build artefacts, and
    binary file types. Results are sorted by depth then alphabetically.

    Args:
        project_dir: Root of the project (parent of .nexus/).
        max_files: Hard cap on returned paths.

    Returns:
        List of ``Path`` objects relative to *project_dir*.
    """
    found: list[Path] = []
    project_parts_count = len(project_dir.resolve().parts)

    for path in sorted(project_dir.rglob("*")):
        if not path.is_file():
            continue

        # Check every directory component after project_dir.
        relative_parts = path.resolve().parts[project_parts_count:]
        if any(
            part.startswith(".") or part in _SKIP_DIRS for part in relative_parts[:-1]
        ):
            continue

        if path.suffix.lower() in _SKIP_EXTENSIONS:
            continue

        found.append(path.relative_to(project_dir))
        if len(found) >= max_files:
            break

    return found


def format_file_tree(file_paths: list[Path]) -> str:
    """Format a list of relative paths as a readable directory tree.

    Args:
        file_paths: Relative file paths from ``scan_project_tree``.

    Returns:
        Multi-line string suitable for LLM prompts.
    """
    return "\n".join(str(p) for p in file_paths)


def read_key_files(project_dir: Path) -> str:
    """Read project-describing files (README, manifests) for LLM context.

    Each file is truncated to ``_KEY_FILE_MAX_CHARS`` to control token usage.

    Args:
        project_dir: Root of the project.

    Returns:
        Concatenated content prefixed with ``=== filename ===`` headers.
        Empty string if no key files exist.
    """
    parts: list[str] = []
    for name in _KEY_FILES:
        f = project_dir / name
        if not (f.exists() and f.is_file()):
            continue
        try:
            content = f.read_text(encoding="utf-8", errors="replace")
            if len(content) > _KEY_FILE_MAX_CHARS:
                content = content[:_KEY_FILE_MAX_CHARS] + "\n...[truncated]"
            parts.append(f"=== {name} ===\n{content}")
        except OSError:
            continue
    return "\n\n".join(parts)


def select_context_files(
    project_dir: Path,
    file_paths: list[Path],
    keywords: list[str],
    max_files: int = 8,
) -> list[Path]:
    """Select file paths whose names contain any of the given keywords.

    Prioritises test files related to the task, then source files.
    Falls back to the first *max_files* files if no keyword matches.

    Args:
        project_dir: Project root (unused here, reserved for future scoring).
        file_paths: Candidates from ``scan_project_tree``.
        keywords: Lowercase terms extracted from task title and description.
        max_files: Maximum files to return.

    Returns:
        Subset of *file_paths* most likely relevant to the task.
    """
    lower_kws = [k.lower() for k in keywords if len(k) > 2]

    scored: list[tuple[int, Path]] = []
    for rel in file_paths:
        rel_str = str(rel).lower()
        score = sum(1 for kw in lower_kws if kw in rel_str)
        if score > 0:
            scored.append((score, rel))

    scored.sort(key=lambda x: x[0], reverse=True)
    matched = [p for _, p in scored[:max_files]]

    if not matched:
        # No keyword matches — fall back to first N files (gives structure context)
        return file_paths[:max_files]

    return matched


def read_context_files(
    project_dir: Path,
    file_paths: list[Path],
    max_chars_per_file: int = _CONTEXT_FILE_MAX_CHARS,
) -> str:
    """Read and concatenate the content of context files for LLM prompts.

    Args:
        project_dir: Root of the project.
        file_paths: Relative paths to read.
        max_chars_per_file: Truncation limit per file.

    Returns:
        Concatenated file contents with path headers, or empty string.
    """
    parts: list[str] = []
    for rel in file_paths:
        full = project_dir / rel
        try:
            content = full.read_text(encoding="utf-8", errors="replace")
            if len(content) > max_chars_per_file:
                content = content[:max_chars_per_file] + "\n...[truncated]"
            parts.append(f"=== {rel} ===\n{content}")
        except OSError:
            continue
    return "\n\n".join(parts)


def extract_keywords(text: str) -> list[str]:
    """Extract meaningful words from a task title or description.

    Args:
        text: Task title or description string.

    Returns:
        List of lowercased words longer than 2 characters.
    """
    stop_words = frozenset(
        [
            "the",
            "and",
            "for",
            "with",
            "that",
            "this",
            "from",
            "are",
            "into",
            "implement",
            "add",
            "create",
            "write",
            "build",
            "update",
            "make",
            "new",
            "all",
            "has",
            "have",
            "not",
            "should",
            "must",
            "will",
        ]
    )
    words = re.findall(r"[a-zA-Z]{3,}", text.lower())
    return [w for w in words if w not in stop_words]


# ---------------------------------------------------------------------------
# LLM response parsing
# ---------------------------------------------------------------------------

# Regex that matches ## FILE: path/to/file.ext or ### path/to/file.ext
# then a fenced code block (``` with optional language tag).
_FILE_BLOCK_RE = re.compile(
    r"##+ FILE:\s*(.+?)\n```[a-zA-Z0-9_\-]*\n(.*?)\n```",
    re.DOTALL,
)


def parse_llm_code_response(text: str) -> list[tuple[str, str]]:
    """Extract ``(file_path, content)`` pairs from an LLM code response.

    Recognises the canonical NexusForge output format::

        ## FILE: src/module.py
        ```python
        # code here
        ```

    Args:
        text: Raw LLM completion text.

    Returns:
        List of ``(path, content)`` pairs in order of appearance.
        Returns an empty list if the LLM produced no structured output.
    """
    files: list[tuple[str, str]] = []
    for match in _FILE_BLOCK_RE.finditer(text):
        path = match.group(1).strip()
        content = match.group(2).rstrip()
        if path and content:
            files.append((path, content))
    return files


# ---------------------------------------------------------------------------
# File writing
# ---------------------------------------------------------------------------


def write_code_files(
    project_dir: Path,
    files: list[tuple[str, str]],
) -> list[Path]:
    """Write ``(relative_path, content)`` pairs to disk.

    Creates parent directories as needed. Each write is atomic at the OS level
    (Python's ``Path.write_text`` on modern OSes flushes before close).

    Args:
        project_dir: Project root. All paths must resolve under this directory.
        files: ``(relative_path, content)`` pairs from ``parse_llm_code_response``.

    Returns:
        List of resolved absolute Paths that were written.

    Raises:
        ValueError: If any path resolves outside *project_dir*.
    """
    from nexusforge.errors import AgentError

    root = project_dir.resolve()
    written: list[Path] = []

    for rel_str, content in files:
        target = (project_dir / rel_str).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            raise AgentError(
                f"File path escapes project root: {rel_str!r} → {target}"
            ) from None
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
        written.append(target)

    return written


# ---------------------------------------------------------------------------
# Task file manifest
# ---------------------------------------------------------------------------


def save_task_manifest(
    nexus_dir: Path,
    task_id: str,
    written_files: list[Path],
    project_dir: Path,
) -> None:
    """Persist a manifest of files written by the Developer for a task.

    Reviewer and QA agents read this to know which files to review/test.

    Args:
        nexus_dir: Path to the .nexus/ directory.
        task_id: Task identifier (e.g. ``NF-1``).
        written_files: Absolute paths of files written to disk.
        project_dir: Project root used to compute relative paths.
    """
    manifest_dir = nexus_dir / "task_files"
    manifest_dir.mkdir(exist_ok=True)

    relative_paths = []
    for p in written_files:
        try:
            relative_paths.append(str(p.relative_to(project_dir)))
        except ValueError:
            relative_paths.append(str(p))

    data = {"task_id": task_id, "files": relative_paths}
    manifest = manifest_dir / f"{task_id}.yaml"
    manifest.write_text(
        yaml.dump(data, default_flow_style=False, allow_unicode=True),
        encoding="utf-8",
        newline="\n",
    )


def load_task_manifest(nexus_dir: Path, task_id: str) -> list[str]:
    """Load the file manifest for a task.

    Args:
        nexus_dir: Path to the .nexus/ directory.
        task_id: Task identifier.

    Returns:
        List of relative file path strings, or empty list if no manifest.
    """
    manifest = nexus_dir / "task_files" / f"{task_id}.yaml"
    if not manifest.exists():
        return []
    try:
        data = yaml.safe_load(manifest.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            files = data.get("files", [])
            return [str(f) for f in files if f]
        return []
    except (yaml.YAMLError, OSError):
        return []


# ---------------------------------------------------------------------------
# Test execution
# ---------------------------------------------------------------------------


async def run_test_command(
    project_dir: Path,
    command: str,
    timeout: float = 300.0,
) -> tuple[bool, str]:
    """Run the project's test suite and return ``(passed, output)``.

    Uses ``asyncio.create_subprocess_exec`` with ``shell=False`` to prevent
    shell injection. Output is captured from both stdout and stderr.

    Args:
        project_dir: Working directory for the subprocess.
        command: Whitespace-split command string (e.g. ``"uv run pytest -q"``).
        timeout: Maximum seconds to wait before killing the process.

    Returns:
        ``(True, output)`` if the command exits 0, else ``(False, output)``.
    """
    args = command.split()
    if not args:
        return False, "Empty test command"

    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            cwd=project_dir,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError:
            proc.kill()
            await proc.communicate()
            return False, f"Tests timed out after {timeout}s"

        output = stdout.decode("utf-8", errors="replace")
        return proc.returncode == 0, output

    except FileNotFoundError as exc:
        return False, f"Test command not found: {args[0]!r} — {exc}"
    except OSError as exc:
        return False, f"Failed to start test command: {exc}"
