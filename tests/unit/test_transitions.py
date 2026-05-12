"""Tests for task state machine transitions."""

from __future__ import annotations

import pytest

from nexusforge.errors import IllegalTransitionError
from nexusforge.models.task import TaskState
from nexusforge.transitions import validate_task_transition


class TestValidTaskTransitions:
    def test_defined_to_in_progress(self) -> None:
        validate_task_transition(TaskState.DEFINED, TaskState.IN_PROGRESS)

    def test_defined_to_blocked(self) -> None:
        validate_task_transition(TaskState.DEFINED, TaskState.BLOCKED)

    def test_in_progress_to_review(self) -> None:
        validate_task_transition(TaskState.IN_PROGRESS, TaskState.REVIEW)

    def test_in_progress_to_blocked(self) -> None:
        validate_task_transition(TaskState.IN_PROGRESS, TaskState.BLOCKED)

    def test_review_to_done(self) -> None:
        validate_task_transition(TaskState.REVIEW, TaskState.DONE)

    def test_review_to_in_progress_rework(self) -> None:
        validate_task_transition(TaskState.REVIEW, TaskState.IN_PROGRESS)

    def test_review_to_blocked(self) -> None:
        validate_task_transition(TaskState.REVIEW, TaskState.BLOCKED)

    def test_blocked_to_defined(self) -> None:
        validate_task_transition(TaskState.BLOCKED, TaskState.DEFINED)

    def test_blocked_to_in_progress(self) -> None:
        validate_task_transition(TaskState.BLOCKED, TaskState.IN_PROGRESS)

    def test_blocked_to_review(self) -> None:
        validate_task_transition(TaskState.BLOCKED, TaskState.REVIEW)


class TestIllegalTaskTransitions:
    def test_done_to_in_progress(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_task_transition(TaskState.DONE, TaskState.IN_PROGRESS)

    def test_done_to_review(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_task_transition(TaskState.DONE, TaskState.REVIEW)

    def test_done_to_defined(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_task_transition(TaskState.DONE, TaskState.DEFINED)

    def test_defined_to_review(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_task_transition(TaskState.DEFINED, TaskState.REVIEW)

    def test_defined_to_done(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_task_transition(TaskState.DEFINED, TaskState.DONE)

    def test_in_progress_to_defined(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_task_transition(TaskState.IN_PROGRESS, TaskState.DEFINED)

    def test_in_progress_to_done(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_task_transition(TaskState.IN_PROGRESS, TaskState.DONE)

    def test_error_message_includes_states(self) -> None:
        with pytest.raises(IllegalTransitionError, match="done"):
            validate_task_transition(TaskState.DONE, TaskState.IN_PROGRESS)
