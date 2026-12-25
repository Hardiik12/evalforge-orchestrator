"""Canonical workflow step dependency rules for EvalForge orchestration DAGs."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TypeVar

from app.contracts.enums import ProjectIdentifier, StepStatus

STEP_TERMINAL_STATUSES: frozenset[str] = frozenset(
    {
        StepStatus.COMPLETED.value,
        StepStatus.COMPLETED_WITH_FAILURES.value,
        StepStatus.FAILED.value,
        StepStatus.SKIPPED.value,
        StepStatus.CANCELLED.value,
        StepStatus.OUTCOME_UNKNOWN.value,
    }
)

# Canonical dependency graph matching StepDispatcher's upstream data/failure checks.
# Edges are restricted to projects actually present in a given run so standalone
# topologies remain roots and independent branches can run concurrently.
_UPSTREAM_DEPENDENCIES: dict[str, tuple[str, ...]] = {
    ProjectIdentifier.PROJECT_01_RAG.value: (),
    ProjectIdentifier.PROJECT_02_HALLUCINATION.value: (
        ProjectIdentifier.PROJECT_01_RAG.value,
    ),
    ProjectIdentifier.PROJECT_03_JUDGE.value: (
        ProjectIdentifier.PROJECT_01_RAG.value,
        ProjectIdentifier.PROJECT_02_HALLUCINATION.value,
    ),
    ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value: (
        ProjectIdentifier.PROJECT_01_RAG.value,
        ProjectIdentifier.PROJECT_02_HALLUCINATION.value,
    ),
    ProjectIdentifier.PROJECT_05_SAFETY_REDTEAM.value: (
        ProjectIdentifier.PROJECT_01_RAG.value,
        ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value,
    ),
}

_StepT = TypeVar("_StepT")


def get_required_predecessors(
    project_id: str,
    present_projects: set[str],
    topology: str | None = None,  # reserved for future topology-specific overrides
) -> set[str]:
    """Return prerequisite project IDs present in the run that must finish first."""
    _ = topology
    candidates = _UPSTREAM_DEPENDENCIES.get(project_id, ())
    return {dep for dep in candidates if dep in present_projects and dep != project_id}


def are_predecessors_satisfied(
    project_id: str,
    step_statuses_by_project: Mapping[str, str],
    topology: str | None = None,
) -> bool:
    """Return True only when all required predecessor steps are in a terminal state."""
    preds = get_required_predecessors(
        project_id=project_id,
        present_projects=set(step_statuses_by_project.keys()),
        topology=topology,
    )
    return all(
        step_statuses_by_project.get(dep) in STEP_TERMINAL_STATUSES
        for dep in preds
    )


def topological_sort_steps(
    steps: Iterable[_StepT],
    topology: str | None = None,
) -> list[_StepT]:
    """Order workflow steps so every step appears after its required predecessors.

    Preserves input order among steps whose dependencies are simultaneously ready.
    """
    ordered = list(steps)
    if len(ordered) <= 1:
        return ordered

    present = {s.project_id for s in ordered}
    deps_by_idx: dict[int, set[str]] = {
        idx: get_required_predecessors(s.project_id, present, topology=topology)
        for idx, s in enumerate(ordered)
    }

    result: list[_StepT] = []
    emitted_projects: set[str] = set()
    remaining = list(range(len(ordered)))

    while remaining:
        progressed = False
        for pos, idx in enumerate(remaining):
            if deps_by_idx[idx].issubset(emitted_projects):
                step = ordered[idx]
                result.append(step)
                emitted_projects.add(step.project_id)
                remaining.pop(pos)
                progressed = True
                break
        if not progressed:
            # Defensive fallback (graph is acyclic by construction)
            result.extend(ordered[idx] for idx in remaining)
            break

    return result
