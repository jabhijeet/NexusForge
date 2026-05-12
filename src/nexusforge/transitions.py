"""State machine validation for NexusForge entity lifecycles."""

from __future__ import annotations

from nexusforge.errors import IllegalTransitionError
from nexusforge.models.delivery import DeliveryState
from nexusforge.models.feature import FeatureState
from nexusforge.models.task import TaskState

_VALID_TASK_TRANSITIONS: dict[TaskState, frozenset[TaskState]] = {
    TaskState.DEFINED: frozenset({TaskState.IN_PROGRESS, TaskState.BLOCKED}),
    TaskState.IN_PROGRESS: frozenset({TaskState.REVIEW, TaskState.BLOCKED}),
    TaskState.REVIEW: frozenset(
        {TaskState.DONE, TaskState.IN_PROGRESS, TaskState.BLOCKED}
    ),
    TaskState.BLOCKED: frozenset(
        {TaskState.DEFINED, TaskState.IN_PROGRESS, TaskState.REVIEW}
    ),
    TaskState.DONE: frozenset(),
}

_VALID_FEATURE_TRANSITIONS: dict[FeatureState, frozenset[FeatureState]] = {
    FeatureState.PLANNED: frozenset({FeatureState.DEV_COMPLETE}),
    FeatureState.DEV_COMPLETE: frozenset({FeatureState.READY_FOR_TEST}),
    FeatureState.READY_FOR_TEST: frozenset({FeatureState.COMPLETED}),
    FeatureState.COMPLETED: frozenset(),
}

_VALID_DELIVERY_TRANSITIONS: dict[DeliveryState, frozenset[DeliveryState]] = {
    DeliveryState.PLANNED: frozenset({DeliveryState.IN_PROGRESS}),
    DeliveryState.IN_PROGRESS: frozenset({DeliveryState.PENDING_APPROVAL}),
    DeliveryState.PENDING_APPROVAL: frozenset({DeliveryState.RELEASED}),
    DeliveryState.RELEASED: frozenset(),
}


def validate_task_transition(from_state: TaskState, to_state: TaskState) -> None:
    """Raise IllegalTransitionError if the task transition is not permitted.

    Args:
        from_state: Current task state.
        to_state: Desired target state.

    Raises:
        IllegalTransitionError: Transition not in allowed set.
    """
    allowed = _VALID_TASK_TRANSITIONS.get(from_state, frozenset())
    if to_state not in allowed:
        raise IllegalTransitionError(
            f"Task transition {from_state.value!r} → {to_state.value!r} not permitted. "
            f"Allowed from {from_state.value!r}: "
            f"{sorted(s.value for s in allowed) or 'none (terminal state)'}"
        )


def validate_feature_transition(
    from_state: FeatureState, to_state: FeatureState
) -> None:
    """Raise IllegalTransitionError if the feature transition is not permitted.

    Args:
        from_state: Current feature state.
        to_state: Desired target state.

    Raises:
        IllegalTransitionError: Transition not in allowed set.
    """
    allowed = _VALID_FEATURE_TRANSITIONS.get(from_state, frozenset())
    if to_state not in allowed:
        raise IllegalTransitionError(
            f"Feature transition {from_state.value!r} → {to_state.value!r} "
            f"not permitted. Allowed from {from_state.value!r}: "
            f"{sorted(s.value for s in allowed) or 'none (terminal state)'}"
        )


def validate_delivery_transition(
    from_state: DeliveryState, to_state: DeliveryState
) -> None:
    """Raise IllegalTransitionError if the delivery transition is not permitted.

    Args:
        from_state: Current delivery state.
        to_state: Desired target state.

    Raises:
        IllegalTransitionError: Transition not in allowed set.
    """
    allowed = _VALID_DELIVERY_TRANSITIONS.get(from_state, frozenset())
    if to_state not in allowed:
        raise IllegalTransitionError(
            f"Delivery transition {from_state.value!r} → {to_state.value!r} "
            f"not permitted. Allowed from {from_state.value!r}: "
            f"{sorted(s.value for s in allowed) or 'none (terminal state)'}"
        )
