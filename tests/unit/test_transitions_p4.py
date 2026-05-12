"""Tests for feature and delivery state machine transitions."""

from __future__ import annotations

import pytest

from nexusforge.errors import IllegalTransitionError
from nexusforge.models.delivery import DeliveryState
from nexusforge.models.feature import FeatureState
from nexusforge.transitions import (
    validate_delivery_transition,
    validate_feature_transition,
)


class TestFeatureTransitions:
    def test_planned_to_dev_complete(self) -> None:
        validate_feature_transition(FeatureState.PLANNED, FeatureState.DEV_COMPLETE)

    def test_dev_complete_to_ready_for_test(self) -> None:
        validate_feature_transition(
            FeatureState.DEV_COMPLETE, FeatureState.READY_FOR_TEST
        )

    def test_ready_for_test_to_completed(self) -> None:
        validate_feature_transition(FeatureState.READY_FOR_TEST, FeatureState.COMPLETED)

    def test_planned_to_completed_illegal(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_feature_transition(FeatureState.PLANNED, FeatureState.COMPLETED)

    def test_completed_to_planned_illegal(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_feature_transition(FeatureState.COMPLETED, FeatureState.PLANNED)

    def test_dev_complete_to_planned_illegal(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_feature_transition(FeatureState.DEV_COMPLETE, FeatureState.PLANNED)

    def test_ready_for_test_to_planned_illegal(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_feature_transition(
                FeatureState.READY_FOR_TEST, FeatureState.PLANNED
            )


class TestDeliveryTransitions:
    def test_planned_to_in_progress(self) -> None:
        validate_delivery_transition(DeliveryState.PLANNED, DeliveryState.IN_PROGRESS)

    def test_in_progress_to_pending_approval(self) -> None:
        validate_delivery_transition(
            DeliveryState.IN_PROGRESS, DeliveryState.PENDING_APPROVAL
        )

    def test_pending_approval_to_released(self) -> None:
        validate_delivery_transition(
            DeliveryState.PENDING_APPROVAL, DeliveryState.RELEASED
        )

    def test_released_to_planned_illegal(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_delivery_transition(DeliveryState.RELEASED, DeliveryState.PLANNED)

    def test_planned_to_released_illegal(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_delivery_transition(DeliveryState.PLANNED, DeliveryState.RELEASED)

    def test_in_progress_to_planned_illegal(self) -> None:
        with pytest.raises(IllegalTransitionError):
            validate_delivery_transition(
                DeliveryState.IN_PROGRESS, DeliveryState.PLANNED
            )
