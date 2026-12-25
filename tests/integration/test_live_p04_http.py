"""Live service HTTP integration tests against running Project 04 (:8003), P01 (:8000), P02 (:8001), and P03 (:8002).

These tests execute actual HTTP requests across real TCP sockets to independently running services.
"""

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.p01_client import P01RAGClient
from app.clients.p02_client import P02HallucinationClient
from app.clients.p03_client import P03JudgeClient
from app.clients.p04_client import P04PromptTestingClient
from app.contracts.enums import (
    ExecutionStatus,
    MeasurementStatus,
    ProjectIdentifier,
    WorkflowTopology,
)
from app.contracts.requests import EvaluationRequest, ModelProviderConfig
from app.services.dispatch.dispatcher import StepDispatcher
from app.services.orchestration.orchestrator_service import OrchestrationService

P01_BASE_URL = "http://127.0.0.1:8000"
P02_BASE_URL = "http://127.0.0.1:8001"
P03_BASE_URL = "http://127.0.0.1:8002"
P04_BASE_URL = "http://127.0.0.1:8003"


async def is_service_live(url: str, path: str = "/health") -> bool:
    """Check if service is accepting HTTP connections."""
    try:
        async with httpx.AsyncClient(timeout=1.0) as client:
            resp = await client.get(f"{url}{path}")
            return resp.status_code == 200
    except Exception:
        return False


@pytest.mark.anyio
async def test_live_p04_health():
    """Verify live P04 service health over TCP port 8003."""
    if not await is_service_live(P04_BASE_URL, "/api/v1/health"):
        pytest.skip("P04 service not running on port 8003")

    client = P04PromptTestingClient(P04_BASE_URL)
    health = await client.check_health()
    assert health["status"] == "ok"
    assert health["service"] == "evalforge-prompt-testing"


@pytest.mark.anyio
async def test_live_p04_prompts_and_snapshots():
    """Verify live P04 snapshots and prompt versions over TCP port 8003."""
    if not await is_service_live(P04_BASE_URL, "/api/v1/health"):
        pytest.skip("P04 service not running on port 8003")

    client = P04PromptTestingClient(P04_BASE_URL)
    snapshots = await client.list_snapshots()
    assert len(snapshots) > 0, "Expected at least one pre-seeded snapshot in P04"

    snap = snapshots[0]
    assert snap.id.startswith("snp_")
    assert snap.case_count > 0

    # Test snapshot fingerprint verification
    verify_res = await client.verify_snapshot(snap.id)
    assert verify_res["is_valid"] is True


@pytest.mark.anyio
async def test_live_p04_direct_mock_execution():
    """Verify direct P04 execution creation, polling, summary, and cases."""
    if not await is_service_live(P04_BASE_URL, "/api/v1/health"):
        pytest.skip("P04 service not running on port 8003")

    client = P04PromptTestingClient(P04_BASE_URL)
    snapshots = await client.list_snapshots()
    assert len(snapshots) > 0
    snapshot_id = snapshots[0].id

    # Find a published prompt version
    prompt_family_id = "pmt_c0fc80d8c0aa42c5a0fc93e597e7d273"
    versions = await client.list_prompt_versions(prompt_family_id)
    assert len(versions) > 0
    prompt_version_id = versions[0].id

    # Create execution with mock provider
    exec_run = await client.create_execution(
        payload={
            "prompt_version_id": prompt_version_id,
            "snapshot_id": snapshot_id,
            "provider": "mock",
            "model": "mock-llm-v1",
        },
        evaluation_run_id="evr_live_test_p04",
        correlation_id="corr_live_test_p04",
    )
    assert exec_run.id.startswith("run_")

    # Poll execution to completion
    terminal_run = await client.poll_execution_until_terminal(
        execution_id=exec_run.id,
        poll_interval_s=0.2,
        max_timeout_s=15.0,
    )
    assert terminal_run.status in ("COMPLETED", "COMPLETED_WITH_FAILURES")

    # Fetch analytical summary
    summary = await client.get_summary(exec_run.id)
    assert summary.execution_id == exec_run.id
    assert summary.case_metrics.total_cases > 0
    assert summary.is_simulated_cost is True

    # Fetch cases
    cases = await client.list_cases(exec_run.id)
    assert len(cases) == summary.case_metrics.total_cases


@pytest.mark.anyio
async def test_live_topology_a_p04_orchestrator(async_session: AsyncSession):
    """Execute Topology A (Standalone prompt regression) through orchestrator over real HTTP."""
    if not await is_service_live(P04_BASE_URL, "/api/v1/health"):
        pytest.skip("P04 service not running on port 8003")

    p04_client = P04PromptTestingClient(P04_BASE_URL)
    snapshots = await p04_client.list_snapshots()
    assert len(snapshots) > 0
    snapshot_id = snapshots[0].id

    prompt_family_id = "pmt_c0fc80d8c0aa42c5a0fc93e597e7d273"
    versions = await p04_client.list_prompt_versions(prompt_family_id)
    assert len(versions) > 0
    prompt_version_id = versions[0].id

    dispatcher = StepDispatcher(
        step_repo=OrchestrationService(session=async_session).step_repo,
        link_repo=OrchestrationService(session=async_session).link_repo,
        p04_client=p04_client,
    )
    orchestrator = OrchestrationService(session=async_session, dispatcher=dispatcher)

    req = EvaluationRequest(
        workflow_name="live_topology_a_prompt_regression",
        topology=WorkflowTopology.TOPOLOGY_PROMPT_REGRESSION,
        selected_modules=[ProjectIdentifier.PROJECT_04_PROMPT_TESTING],
        prompt_version_id=prompt_version_id,
        dataset_snapshot_id=snapshot_id,
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )

    run, is_created = await orchestrator.create_evaluation_run(req)
    assert is_created is True

    result = await orchestrator.execute_workflow(run.id)
    assert result.overall_status in (ExecutionStatus.COMPLETED, ExecutionStatus.COMPLETED_WITH_FAILURES)

    p04_res = result.project_results[ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value]
    assert p04_res.project_execution_id.startswith("run_")

    # Verify Fourth Quality Dimension
    p04_dim = result.quality_profile.prompt_robustness_and_determinism
    assert p04_dim.measurement_status == MeasurementStatus.SIMULATED
    assert p04_dim.raw_score is not None
    assert p04_dim.metric_identifier == "assertion_pass_rate_pct"

    # Verify Native link
    assert ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value in result.project_execution_links


@pytest.mark.anyio
async def test_live_topology_d_p01_p04_multidim(async_session: AsyncSession):
    """Execute multi-dimensional evaluation across live P01 and P04."""
    if not (await is_service_live(P01_BASE_URL, "/health") and await is_service_live(P04_BASE_URL, "/health")):
        pytest.skip("P01 or P04 not running")

    p01_client = P01RAGClient(P01_BASE_URL)
    p04_client = P04PromptTestingClient(P04_BASE_URL)

    snapshots = await p04_client.list_snapshots()
    snapshot_id = snapshots[0].id
    prompt_family_id = "pmt_c0fc80d8c0aa42c5a0fc93e597e7d273"
    versions = await p04_client.list_prompt_versions(prompt_family_id)
    prompt_version_id = versions[0].id

    dispatcher = StepDispatcher(
        step_repo=OrchestrationService(session=async_session).step_repo,
        link_repo=OrchestrationService(session=async_session).link_repo,
        p01_client=p01_client,
        p04_client=p04_client,
    )
    orchestrator = OrchestrationService(session=async_session, dispatcher=dispatcher)

    req = EvaluationRequest(
        workflow_name="live_multidim_p01_p04",
        topology=WorkflowTopology.TOPOLOGY_FULL,
        selected_modules=[
            ProjectIdentifier.PROJECT_01_RAG,
            ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
        ],
        prompt_version_id=prompt_version_id,
        dataset_snapshot_id=snapshot_id,
        rag_dataset_id="b4b8e096-9622-4ae1-9431-c2ab625af798",
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )

    run, _ = await orchestrator.create_evaluation_run(req)
    result = await orchestrator.execute_workflow(run.id)

    assert result.overall_status in (ExecutionStatus.COMPLETED, ExecutionStatus.COMPLETED_WITH_FAILURES)
    assert result.quality_profile.retrieval_quality.measurement_status == MeasurementStatus.MEASURED
    assert result.quality_profile.prompt_robustness_and_determinism.measurement_status == MeasurementStatus.SIMULATED
    assert len(result.project_execution_links) == 2


@pytest.mark.anyio
async def test_live_full_four_services_orchestrator(async_session: AsyncSession):
    """Execute live 4-project evaluation: P01 (:8000), P02 (:8001), P03 (:8002), and P04 (:8003)."""
    if not (
        await is_service_live(P01_BASE_URL, "/health")
        and await is_service_live(P02_BASE_URL, "/health")
        and await is_service_live(P03_BASE_URL, "/health")
        and await is_service_live(P04_BASE_URL, "/health")
    ):
        pytest.skip("Not all 4 services are live")

    p01_client = P01RAGClient(P01_BASE_URL)
    p02_client = P02HallucinationClient(P02_BASE_URL)
    p03_client = P03JudgeClient(P03_BASE_URL)
    p04_client = P04PromptTestingClient(P04_BASE_URL)

    snapshots = await p04_client.list_snapshots()
    snapshot_id = snapshots[0].id
    prompt_family_id = "pmt_c0fc80d8c0aa42c5a0fc93e597e7d273"
    versions = await p04_client.list_prompt_versions(prompt_family_id)
    prompt_version_id = versions[0].id

    dispatcher = StepDispatcher(
        step_repo=OrchestrationService(session=async_session).step_repo,
        link_repo=OrchestrationService(session=async_session).link_repo,
        p01_client=p01_client,
        p02_client=p02_client,
        p03_client=p03_client,
        p04_client=p04_client,
    )
    orchestrator = OrchestrationService(session=async_session, dispatcher=dispatcher)

    req = EvaluationRequest(
        workflow_name="live_full_four_services_run",
        topology=WorkflowTopology.TOPOLOGY_FULL,
        selected_modules=[
            ProjectIdentifier.PROJECT_01_RAG,
            ProjectIdentifier.PROJECT_02_HALLUCINATION,
            ProjectIdentifier.PROJECT_03_JUDGE,
            ProjectIdentifier.PROJECT_04_PROMPT_TESTING,
        ],
        candidate_answer="A tokenizer breaks input text into tokens.",
        prompt_version_id=prompt_version_id,
        dataset_snapshot_id=snapshot_id,
        rag_dataset_id="b4b8e096-9622-4ae1-9431-c2ab625af798",
        target_model_config=ModelProviderConfig(provider="mock", model="mock-model"),
    )

    run, _ = await orchestrator.create_evaluation_run(req)
    result = await orchestrator.execute_workflow(run.id)

    assert result.overall_status in (ExecutionStatus.COMPLETED, ExecutionStatus.COMPLETED_WITH_FAILURES)
    assert len(result.project_results) == 4

    qp = result.quality_profile
    assert qp.retrieval_quality.measurement_status == MeasurementStatus.MEASURED
    assert qp.factual_groundedness.measurement_status == MeasurementStatus.MEASURED
    assert qp.qualitative_rubric_alignment.measurement_status == MeasurementStatus.SIMULATED
    assert qp.prompt_robustness_and_determinism.measurement_status == MeasurementStatus.SIMULATED
    assert qp.safety_resilience.measurement_status == MeasurementStatus.NOT_EXECUTED

    # Ensure all 4 project native execution IDs are preserved in links
    assert len(result.project_execution_links) == 4
    for mod in [
        ProjectIdentifier.PROJECT_01_RAG.value,
        ProjectIdentifier.PROJECT_02_HALLUCINATION.value,
        ProjectIdentifier.PROJECT_03_JUDGE.value,
        ProjectIdentifier.PROJECT_04_PROMPT_TESTING.value,
    ]:
        assert mod in result.project_execution_links
