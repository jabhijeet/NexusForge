"""Tests for nexus plan command and JSON extraction helper."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from nexusforge.cli import _extract_plan_json, app
from nexusforge.persistence.store import read_model_list
from nexusforge.providers.fake import FakeProvider

runner = CliRunner()

# ---------------------------------------------------------------------------
# _extract_plan_json — pure function, no I/O
# ---------------------------------------------------------------------------

_VALID_PLAN = {
    "features": [
        {
            "title": "User Auth",
            "description": "Login and registration",
            "tasks": [
                {
                    "title": "Add login endpoint",
                    "description": "POST /login with JWT",
                    "acceptance_criteria": ["Returns 200 on valid creds"],
                }
            ],
        }
    ]
}


class TestExtractPlanJson:
    def test_bare_json_object(self) -> None:
        text = json.dumps(_VALID_PLAN)
        result = _extract_plan_json(text)
        assert result is not None
        assert "features" in result

    def test_json_in_markdown_fence(self) -> None:
        text = f"Here is the plan:\n```json\n{json.dumps(_VALID_PLAN)}\n```\n"
        result = _extract_plan_json(text)
        assert result is not None
        assert len(result["features"]) == 1

    def test_json_in_plain_code_fence(self) -> None:
        text = f"```\n{json.dumps(_VALID_PLAN)}\n```"
        result = _extract_plan_json(text)
        assert result is not None

    def test_json_with_surrounding_text(self) -> None:
        text = f"Sure! Here is my plan: {json.dumps(_VALID_PLAN)} Hope that helps!"
        result = _extract_plan_json(text)
        assert result is not None
        assert "features" in result

    def test_invalid_json_returns_none(self) -> None:
        assert _extract_plan_json("this is not json") is None

    def test_json_array_not_dict_returns_none(self) -> None:
        assert _extract_plan_json("[1, 2, 3]") is None

    def test_empty_string_returns_none(self) -> None:
        assert _extract_plan_json("") is None

    def test_partial_json_with_valid_span(self) -> None:
        text = 'preamble {"features": []} trailing garbage'
        result = _extract_plan_json(text)
        assert result == {"features": []}

    def test_nested_braces_parsed_correctly(self) -> None:
        data = {"features": [{"title": "F", "tasks": [{"title": "T", "criteria": []}]}]}
        result = _extract_plan_json(json.dumps(data))
        assert result is not None
        assert result["features"][0]["title"] == "F"


# ---------------------------------------------------------------------------
# nexus plan — CLI integration (FakeProvider via config)
# ---------------------------------------------------------------------------


def _fake_plan_response() -> str:
    return json.dumps(
        {
            "features": [
                {
                    "title": "User Authentication",
                    "description": "Login, registration, and session management",
                    "tasks": [
                        {
                            "title": "Implement JWT login endpoint",
                            "description": "POST /auth/login returns a signed JWT",
                            "acceptance_criteria": [
                                "Returns 200 with token on valid credentials",
                                "Returns 401 on invalid credentials",
                            ],
                        },
                        {
                            "title": "Add user registration with validation",
                            "description": "POST /auth/register with uniqueness check",
                            "acceptance_criteria": [
                                "Validates email format",
                                "Rejects duplicate emails with 409",
                            ],
                        },
                    ],
                },
                {
                    "title": "Password Reset",
                    "description": "Allow users to reset forgotten passwords",
                    "tasks": [
                        {
                            "title": "Create password reset flow",
                            "description": "Email token-based reset with expiry",
                            "acceptance_criteria": [
                                "Token expires after 1 hour",
                                "Old password no longer works after reset",
                            ],
                        }
                    ],
                },
            ]
        }
    )


class TestPlanCommand:
    def _setup_nexus_with_fake_provider(self, isolated_nexus: Path) -> None:
        """Patch .nexus/config.yaml to use fake provider."""
        config = isolated_nexus / "config.yaml"
        config.write_text(
            "phase: 1\nmodel_provider: fake\nmodel_name: fake-model\n"
            "max_context_tokens: 4096\nrequest_timeout_seconds: 30\n"
            "retry_max_attempts: 1\nretry_backoff_base: 1.0\nretry_backoff_max: 5.0\n",
            encoding="utf-8",
        )

    def test_plan_file_not_found_exits_2(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["plan", "nonexistent.md"])
        assert r.exit_code == 2

    def test_plan_empty_file_exits_2(
        self, tmp_path: Path, isolated_nexus: Path
    ) -> None:
        empty = tmp_path / "empty.md"
        empty.write_text("", encoding="utf-8")
        r = runner.invoke(app, ["plan", str(empty)])
        assert r.exit_code == 2

    def test_plan_not_initialized_exits_1(self, tmp_path: Path) -> None:
        reqs = tmp_path / "REQUIREMENTS.md"
        reqs.write_text("# Requirements\n- Login feature\n", encoding="utf-8")
        r = runner.invoke(app, ["plan", str(reqs)])
        assert r.exit_code == 1

    def test_plan_dry_run_prints_preview_without_writing(
        self, isolated_nexus: Path, monkeypatch: object
    ) -> None:
        from pytest import MonkeyPatch

        assert isinstance(monkeypatch, MonkeyPatch)
        self._setup_nexus_with_fake_provider(isolated_nexus)

        reqs_file = isolated_nexus.parent / "REQUIREMENTS.md"
        reqs_file.write_text("# Auth\n- Users need to log in\n", encoding="utf-8")

        # Make FakeProvider return valid JSON for any prompt.
        import nexusforge.providers.fake as fake_mod

        async def _fake_complete(
            self: FakeProvider, messages: object, *, max_tokens: int, **_: object
        ) -> object:
            from nexusforge.providers.base import CompletionResult

            return CompletionResult(
                text=_fake_plan_response(),
                input_tokens=10,
                output_tokens=50,
                model="fake",
                stop_reason="stop",
            )

        monkeypatch.setattr(fake_mod.FakeProvider, "complete", _fake_complete)

        r = runner.invoke(app, ["plan", str(reqs_file), "--dry-run"])
        assert r.exit_code == 0, r.output
        assert "dry-run" in r.output
        assert "User Authentication" in r.output

        # Nothing written to disk
        from nexusforge.models.feature import Feature

        features = read_model_list(isolated_nexus / "features.yaml", Feature)
        assert features == []

    def test_plan_writes_features_and_tasks(
        self, isolated_nexus: Path, monkeypatch: object
    ) -> None:
        from pytest import MonkeyPatch

        assert isinstance(monkeypatch, MonkeyPatch)
        self._setup_nexus_with_fake_provider(isolated_nexus)

        reqs_file = isolated_nexus.parent / "REQUIREMENTS.md"
        reqs_file.write_text("# Auth\n- Login\n- Register\n", encoding="utf-8")

        import nexusforge.providers.fake as fake_mod

        async def _fake_complete(
            self: FakeProvider, messages: object, *, max_tokens: int, **_: object
        ) -> object:
            from nexusforge.providers.base import CompletionResult

            return CompletionResult(
                text=_fake_plan_response(),
                input_tokens=10,
                output_tokens=50,
                model="fake",
                stop_reason="stop",
            )

        monkeypatch.setattr(fake_mod.FakeProvider, "complete", _fake_complete)

        r = runner.invoke(app, ["plan", str(reqs_file)])
        assert r.exit_code == 0, r.output
        assert "Created" in r.output

        from nexusforge.models.feature import Feature
        from nexusforge.models.task import Task

        features = read_model_list(isolated_nexus / "features.yaml", Feature)
        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)

        assert len(features) == 2
        assert features[0].id == "NF-F1"
        assert features[1].id == "NF-F2"
        assert features[0].title == "User Authentication"

        assert len(tasks) == 3
        assert tasks[0].id == "NF-1"
        assert tasks[0].feature_id == "NF-F1"
        assert len(tasks[0].acceptance_criteria) == 2
        # Every task must link impl + tests — acceptance criteria should exist
        assert all(t.acceptance_criteria for t in tasks)

    def test_plan_tasks_have_descriptions(
        self, isolated_nexus: Path, monkeypatch: object
    ) -> None:
        from pytest import MonkeyPatch

        assert isinstance(monkeypatch, MonkeyPatch)
        self._setup_nexus_with_fake_provider(isolated_nexus)

        reqs_file = isolated_nexus.parent / "REQUIREMENTS.md"
        reqs_file.write_text("# Feature\n- Do something\n", encoding="utf-8")

        import nexusforge.providers.fake as fake_mod

        async def _fake_complete(
            self: FakeProvider, messages: object, *, max_tokens: int, **_: object
        ) -> object:
            from nexusforge.providers.base import CompletionResult

            return CompletionResult(
                text=_fake_plan_response(),
                input_tokens=10,
                output_tokens=50,
                model="fake",
                stop_reason="stop",
            )

        monkeypatch.setattr(fake_mod.FakeProvider, "complete", _fake_complete)
        runner.invoke(app, ["plan", str(reqs_file)])

        from nexusforge.models.task import Task

        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)
        assert all(t.description for t in tasks)

    def test_plan_increments_ids_after_existing(
        self, isolated_nexus: Path, monkeypatch: object
    ) -> None:
        """plan --append: new features/tasks get IDs after existing ones."""
        from pytest import MonkeyPatch

        assert isinstance(monkeypatch, MonkeyPatch)
        from datetime import UTC, datetime

        from nexusforge.models.feature import Feature, FeatureState
        from nexusforge.models.task import Task, TaskState
        from nexusforge.persistence.store import write_model_list

        self._setup_nexus_with_fake_provider(isolated_nexus)

        now = datetime.now(UTC)
        # Pre-populate with 2 existing features and 3 existing tasks
        write_model_list(
            isolated_nexus / "features.yaml",
            [
                Feature(
                    id="NF-F1",
                    title="Existing F",
                    state=FeatureState.PLANNED,
                    created_at=now,
                    updated_at=now,
                ),
                Feature(
                    id="NF-F2",
                    title="Existing F2",
                    state=FeatureState.PLANNED,
                    created_at=now,
                    updated_at=now,
                ),
            ],
        )
        write_model_list(
            isolated_nexus / "tasks.yaml",
            [
                Task(
                    id=f"NF-{i}",
                    title=f"Old Task {i}",
                    state=TaskState.DONE,
                    created_at=now,
                    updated_at=now,
                )
                for i in range(1, 4)
            ],
        )

        reqs_file = isolated_nexus.parent / "REQUIREMENTS.md"
        reqs_file.write_text("# New\n- Something new\n", encoding="utf-8")

        import nexusforge.providers.fake as fake_mod

        async def _fake_complete(
            self: FakeProvider, messages: object, *, max_tokens: int, **_: object
        ) -> object:
            from nexusforge.providers.base import CompletionResult

            return CompletionResult(
                text=_fake_plan_response(),
                input_tokens=10,
                output_tokens=50,
                model="fake",
                stop_reason="stop",
            )

        monkeypatch.setattr(fake_mod.FakeProvider, "complete", _fake_complete)
        r = runner.invoke(app, ["plan", str(reqs_file)])
        assert r.exit_code == 0, r.output

        from nexusforge.models.feature import Feature
        from nexusforge.models.task import Task

        features = read_model_list(isolated_nexus / "features.yaml", Feature)
        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)

        new_features = [f for f in features if f.id not in ("NF-F1", "NF-F2")]
        new_tasks = [t for t in tasks if t.id not in ("NF-1", "NF-2", "NF-3")]

        assert new_features[0].id == "NF-F3"
        assert new_tasks[0].id == "NF-4"
