"""Lifecycle state machine for unified evaluation runs."""

from app.contracts.enums import ExecutionStatus


class InvalidStateTransitionError(Exception):
    """Raised when an illegal lifecycle transition is attempted."""
    pass


# Allowed state transitions for EvaluationRun
_VALID_RUN_TRANSITIONS: dict[ExecutionStatus, set[ExecutionStatus]] = {
    ExecutionStatus.QUEUED: {
        ExecutionStatus.RUNNING,
        ExecutionStatus.CANCELLED,
        ExecutionStatus.FAILED,
    },
    ExecutionStatus.RUNNING: {
        ExecutionStatus.AGGREGATING,
        ExecutionStatus.COMPLETED_WITH_FAILURES,
        ExecutionStatus.FAILED,
        ExecutionStatus.CANCELLED,
        ExecutionStatus.TIMED_OUT,
    },
    ExecutionStatus.AGGREGATING: {
        ExecutionStatus.COMPLETED,
        ExecutionStatus.COMPLETED_WITH_FAILURES,
        ExecutionStatus.FAILED,
        ExecutionStatus.CANCELLED,
    },
    ExecutionStatus.COMPLETED: set(),
    ExecutionStatus.COMPLETED_WITH_FAILURES: set(),
    ExecutionStatus.FAILED: set(),
    ExecutionStatus.CANCELLED: set(),
    ExecutionStatus.TIMED_OUT: set(),
}


def validate_run_transition(
    current_status: ExecutionStatus | str,
    target_status: ExecutionStatus | str,
) -> None:
    """Validate that transition from current_status to target_status is permitted."""
    current = ExecutionStatus(current_status)
    target = ExecutionStatus(target_status)

    if current == target:
        return

    allowed = _VALID_RUN_TRANSITIONS.get(current, set())
    if target not in allowed:
        raise InvalidStateTransitionError(
            f"Cannot transition evaluation run from {current.value} to {target.value}. "
            f"Allowed targets: {[s.value for s in allowed]}"
        )


def is_terminal_status(status: ExecutionStatus | str) -> bool:
    """Return True if status represents a terminal non-active state."""
    s = ExecutionStatus(status)
    return s in {
        ExecutionStatus.COMPLETED,
        ExecutionStatus.COMPLETED_WITH_FAILURES,
        ExecutionStatus.FAILED,
        ExecutionStatus.CANCELLED,
        ExecutionStatus.TIMED_OUT,
    }
