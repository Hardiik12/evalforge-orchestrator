"""Unit tests for workflow state transitions and cancellation."""

import pytest

from app.contracts.enums import ExecutionStatus
from app.services.orchestration.state_machine import (
    InvalidStateTransitionError,
    is_terminal_status,
    validate_run_transition,
)


def test_valid_transitions():
    """Verify standard happy-path lifecycle transitions."""
    # QUEUED -> RUNNING
    validate_run_transition(ExecutionStatus.QUEUED, ExecutionStatus.RUNNING)
    # RUNNING -> AGGREGATING
    validate_run_transition(ExecutionStatus.RUNNING, ExecutionStatus.AGGREGATING)
    # AGGREGATING -> COMPLETED
    validate_run_transition(ExecutionStatus.AGGREGATING, ExecutionStatus.COMPLETED)


def test_queued_cancellation():
    """Verify immediate cancellation from QUEUED state."""
    validate_run_transition(ExecutionStatus.QUEUED, ExecutionStatus.CANCELLED)


def test_in_flight_cancellation():
    """Verify cancellation during RUNNING state."""
    validate_run_transition(ExecutionStatus.RUNNING, ExecutionStatus.CANCELLED)


def test_illegal_transitions():
    """Verify illegal transitions trigger InvalidStateTransitionError."""
    # Cannot transition from COMPLETED back to RUNNING
    with pytest.raises(InvalidStateTransitionError):
        validate_run_transition(ExecutionStatus.COMPLETED, ExecutionStatus.RUNNING)

    # Cannot transition from FAILED to COMPLETED
    with pytest.raises(InvalidStateTransitionError):
        validate_run_transition(ExecutionStatus.FAILED, ExecutionStatus.COMPLETED)

    # Cannot transition directly from QUEUED to AGGREGATING
    with pytest.raises(InvalidStateTransitionError):
        validate_run_transition(ExecutionStatus.QUEUED, ExecutionStatus.AGGREGATING)


def test_terminal_statuses():
    """Verify terminal status detection."""
    assert is_terminal_status(ExecutionStatus.COMPLETED) is True
    assert is_terminal_status(ExecutionStatus.COMPLETED_WITH_FAILURES) is True
    assert is_terminal_status(ExecutionStatus.FAILED) is True
    assert is_terminal_status(ExecutionStatus.CANCELLED) is True
    assert is_terminal_status(ExecutionStatus.TIMED_OUT) is True

    assert is_terminal_status(ExecutionStatus.QUEUED) is False
    assert is_terminal_status(ExecutionStatus.RUNNING) is False
    assert is_terminal_status(ExecutionStatus.AGGREGATING) is False

