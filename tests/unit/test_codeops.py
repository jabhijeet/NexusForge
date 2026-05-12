"""Unit tests for codeops: project scanning, LLM output parsing, file writing."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from nexusforge.codeops import (
    extract_keywords,
    load_task_manifest,
    parse_llm_code_response,
    read_context_files,
    read_key_files,
    run_test_command,
    save_task_manifest,
    scan_project_tree,
    select_context_files,
    write_code_files,
)
from nexusforge.errors import AgentError

# ---------------------------------------------------------------------------
# scan_project_tree
# ---------------------------------------------------------------------------


class TestScanProjectTree:
    def test_finds_source_files(self, tmp_path: Path) -> None:
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "main.py").write_text("x = 1")
        (tmp_path / "src" / "utils.py").write_text("y = 2")

        files = scan_project_tree(tmp_path)
        names = [str(f) for f in files]
        assert any("main.py" in n for n in names)
        assert any("utils.py" in n for n in names)

    def test_skips_venv_and_cache(self, tmp_path: Path) -> None:
        (tmp_path / ".venv" / "lib").mkdir(parents=True)
        (tmp_path / ".venv" / "lib" / "bad.py").write_text("bad")
        (tmp_path / "__pycache__").mkdir()
        (tmp_path / "__pycache__" / "bad.pyc").write_text("bad")
        (tmp_path / "good.py").write_text("good")

        files = scan_project_tree(tmp_path)
        names = [str(f) for f in files]
        assert not any(".venv" in n for n in names)
        assert not any("__pycache__" in n for n in names)
        assert any("good.py" in n for n in names)

    def test_skips_binary_extensions(self, tmp_path: Path) -> None:
        (tmp_path / "image.png").write_bytes(b"\x89PNG")
        (tmp_path / "code.py").write_text("x = 1")

        files = scan_project_tree(tmp_path)
        names = [str(f) for f in files]
        assert not any(".png" in n for n in names)
        assert any("code.py" in n for n in names)

    def test_respects_max_files(self, tmp_path: Path) -> None:
        for i in range(10):
            (tmp_path / f"file{i}.py").write_text(f"x = {i}")
        files = scan_project_tree(tmp_path, max_files=3)
        assert len(files) == 3

    def test_returns_relative_paths(self, tmp_path: Path) -> None:
        (tmp_path / "a.py").write_text("a")
        files = scan_project_tree(tmp_path)
        assert all(not f.is_absolute() for f in files)


# ---------------------------------------------------------------------------
# read_key_files
# ---------------------------------------------------------------------------


class TestReadKeyFiles:
    def test_reads_readme(self, tmp_path: Path) -> None:
        (tmp_path / "README.md").write_text("# My Project\nDoes things.")
        result = read_key_files(tmp_path)
        assert "README.md" in result
        assert "My Project" in result

    def test_reads_pyproject(self, tmp_path: Path) -> None:
        (tmp_path / "pyproject.toml").write_text('[project]\nname = "myapp"')
        result = read_key_files(tmp_path)
        assert "pyproject.toml" in result
        assert "myapp" in result

    def test_empty_project_returns_empty(self, tmp_path: Path) -> None:
        assert read_key_files(tmp_path) == ""

    def test_truncates_large_files(self, tmp_path: Path) -> None:
        (tmp_path / "README.md").write_text("x" * 10_000)
        result = read_key_files(tmp_path)
        assert "truncated" in result
        assert len(result) < 5000


# ---------------------------------------------------------------------------
# select_context_files + read_context_files
# ---------------------------------------------------------------------------


class TestSelectContextFiles:
    def test_matches_by_keyword(self, tmp_path: Path) -> None:
        paths = [
            Path("auth/login.py"),
            Path("utils/helpers.py"),
            Path("auth/test_auth.py"),
        ]
        selected = select_context_files(tmp_path, paths, ["login"])
        assert Path("auth/login.py") in selected

    def test_falls_back_to_first_n_when_no_match(self, tmp_path: Path) -> None:
        paths = [Path(f"file{i}.py") for i in range(10)]
        selected = select_context_files(tmp_path, paths, ["zzznomatch"], max_files=3)
        assert len(selected) == 3

    def test_respects_max_files(self, tmp_path: Path) -> None:
        paths = [Path(f"auth_file{i}.py") for i in range(10)]
        selected = select_context_files(tmp_path, paths, ["auth"], max_files=4)
        assert len(selected) <= 4


class TestReadContextFiles:
    def test_reads_and_concatenates(self, tmp_path: Path) -> None:
        (tmp_path / "a.py").write_text("content_a")
        (tmp_path / "b.py").write_text("content_b")
        result = read_context_files(tmp_path, [Path("a.py"), Path("b.py")])
        assert "content_a" in result
        assert "content_b" in result
        assert "a.py" in result

    def test_missing_files_skipped(self, tmp_path: Path) -> None:
        result = read_context_files(tmp_path, [Path("nonexistent.py")])
        assert result == ""

    def test_truncates_long_files(self, tmp_path: Path) -> None:
        (tmp_path / "big.py").write_text("x" * 10_000)
        result = read_context_files(tmp_path, [Path("big.py")], max_chars_per_file=100)
        assert "truncated" in result


# ---------------------------------------------------------------------------
# extract_keywords
# ---------------------------------------------------------------------------


class TestExtractKeywords:
    def test_returns_meaningful_words(self) -> None:
        kws = extract_keywords("Implement JWT authentication endpoint")
        assert "jwt" in kws
        assert "authentication" in kws
        assert "endpoint" in kws

    def test_filters_stop_words(self) -> None:
        kws = extract_keywords("add the new feature for users")
        assert "the" not in kws
        assert "for" not in kws

    def test_filters_short_words(self) -> None:
        kws = extract_keywords("do it now")
        assert "do" not in kws
        assert "it" not in kws


# ---------------------------------------------------------------------------
# parse_llm_code_response
# ---------------------------------------------------------------------------


class TestParseLlmCodeResponse:
    def test_single_file(self) -> None:
        text = "## FILE: src/auth.py\n```python\ndef login():\n    pass\n```"
        files = parse_llm_code_response(text)
        assert len(files) == 1
        assert files[0][0] == "src/auth.py"
        assert "def login()" in files[0][1]

    def test_multiple_files(self) -> None:
        text = (
            "## FILE: src/auth.py\n```python\ndef login(): pass\n```\n\n"
            "## FILE: tests/test_auth.py\n```python\ndef test_login(): pass\n```"
        )
        files = parse_llm_code_response(text)
        assert len(files) == 2
        paths = [f[0] for f in files]
        assert "src/auth.py" in paths
        assert "tests/test_auth.py" in paths

    def test_no_files_returns_empty(self) -> None:
        assert parse_llm_code_response("Just some text without file blocks.") == []

    def test_handles_non_python_language_tags(self) -> None:
        text = "## FILE: index.ts\n```typescript\nconst x = 1;\n```"
        files = parse_llm_code_response(text)
        assert len(files) == 1
        assert files[0][0] == "index.ts"

    def test_preserves_indentation(self) -> None:
        code = "def f():\n    return 1"
        text = f"## FILE: a.py\n```python\n{code}\n```"
        files = parse_llm_code_response(text)
        assert files[0][1] == code


# ---------------------------------------------------------------------------
# write_code_files
# ---------------------------------------------------------------------------


class TestWriteCodeFiles:
    def test_writes_files_to_disk(self, tmp_path: Path) -> None:
        files = [("src/auth.py", "def login(): pass")]
        written = write_code_files(tmp_path, files)
        assert len(written) == 1
        assert (tmp_path / "src" / "auth.py").exists()
        assert "def login()" in (tmp_path / "src" / "auth.py").read_text()

    def test_creates_parent_directories(self, tmp_path: Path) -> None:
        files = [("deep/nested/dir/module.py", "x = 1")]
        write_code_files(tmp_path, files)
        assert (tmp_path / "deep" / "nested" / "dir" / "module.py").exists()

    def test_path_traversal_raises(self, tmp_path: Path) -> None:
        files = [("../outside.py", "evil")]
        with pytest.raises(AgentError, match="escapes project root"):
            write_code_files(tmp_path, files)

    def test_multiple_files_written(self, tmp_path: Path) -> None:
        files = [("a.py", "a = 1"), ("b.py", "b = 2")]
        written = write_code_files(tmp_path, files)
        assert len(written) == 2


# ---------------------------------------------------------------------------
# save_task_manifest / load_task_manifest
# ---------------------------------------------------------------------------


class TestTaskManifest:
    def test_save_and_load(self, tmp_path: Path) -> None:
        nexus_dir = tmp_path / ".nexus"
        nexus_dir.mkdir()
        project_dir = tmp_path
        written = [
            project_dir / "src" / "auth.py",
            project_dir / "tests" / "test_auth.py",
        ]
        save_task_manifest(nexus_dir, "NF-1", written, project_dir)

        loaded = load_task_manifest(nexus_dir, "NF-1")
        assert len(loaded) == 2
        assert any("auth.py" in f for f in loaded)

    def test_missing_manifest_returns_empty(self, tmp_path: Path) -> None:
        nexus_dir = tmp_path / ".nexus"
        nexus_dir.mkdir()
        assert load_task_manifest(nexus_dir, "NF-999") == []

    def test_empty_manifest(self, tmp_path: Path) -> None:
        nexus_dir = tmp_path / ".nexus"
        nexus_dir.mkdir()
        save_task_manifest(nexus_dir, "NF-1", [], tmp_path)
        assert load_task_manifest(nexus_dir, "NF-1") == []


# ---------------------------------------------------------------------------
# run_test_command
# ---------------------------------------------------------------------------


class TestRunTestCommand:
    async def test_passing_command(self, tmp_path: Path) -> None:
        script = tmp_path / "pass_script.py"
        script.write_text("raise SystemExit(0)")
        passed, _out = await run_test_command(tmp_path, f"{sys.executable} {script}")
        assert passed is True

    async def test_failing_command(self, tmp_path: Path) -> None:
        script = tmp_path / "fail_script.py"
        script.write_text("raise SystemExit(1)")
        passed, _out = await run_test_command(tmp_path, f"{sys.executable} {script}")
        assert passed is False

    async def test_nonexistent_command_fails_gracefully(self, tmp_path: Path) -> None:
        passed, output = await run_test_command(tmp_path, "nonexistent_command_xyz")
        assert passed is False
        assert "not found" in output.lower() or "failed" in output.lower()

    async def test_output_captured(self, tmp_path: Path) -> None:
        script = tmp_path / "output_script.py"
        script.write_text("print('hello from test')")
        passed, output = await run_test_command(tmp_path, f"{sys.executable} {script}")
        assert passed is True
        assert "hello from test" in output

    async def test_timeout_fails_gracefully(self, tmp_path: Path) -> None:
        script = tmp_path / "slow_script.py"
        script.write_text("import time\ntime.sleep(10)")
        passed, output = await run_test_command(
            tmp_path, f"{sys.executable} {script}", timeout=0.5
        )
        assert passed is False
        assert "timed out" in output.lower()
