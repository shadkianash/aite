"""Health aggregation rules."""

from __future__ import annotations

import time

from backend.core.health import ComponentStatus, HealthService
from tests.support import StubProbe


async def test_all_components_ok():
    report = await HealthService(
        [StubProbe("postgres"), StubProbe("qdrant"), StubProbe("ollama", critical=False)]
    ).check()

    assert report.status is ComponentStatus.OK
    assert [c.name for c in report.components] == ["postgres", "qdrant", "ollama"]
    assert all(c.status is ComponentStatus.OK for c in report.components)
    assert all(c.latency_ms >= 0 for c in report.components)


async def test_non_critical_failure_degrades():
    report = await HealthService(
        [
            StubProbe("postgres"),
            StubProbe("ollama", critical=False, error=ConnectionError("connection refused")),
        ]
    ).check()

    assert report.status is ComponentStatus.DEGRADED
    ollama = report.components[1]
    assert ollama.status is ComponentStatus.UNAVAILABLE
    assert "ConnectionError" in ollama.detail
    assert "connection refused" in ollama.detail


async def test_non_critical_degraded_result_degrades():
    report = await HealthService(
        [
            StubProbe("postgres"),
            StubProbe(
                "ollama",
                critical=False,
                status=ComponentStatus.DEGRADED,
                detail="model missing",
            ),
        ]
    ).check()

    assert report.status is ComponentStatus.DEGRADED
    assert report.components[1].detail == "model missing"


async def test_critical_failure_is_unavailable():
    report = await HealthService(
        [
            StubProbe("postgres", error=RuntimeError("db down")),
            StubProbe("qdrant"),
        ]
    ).check()

    assert report.status is ComponentStatus.UNAVAILABLE


async def test_critical_degraded_result_is_not_unavailable():
    report = await HealthService([StubProbe("postgres", status=ComponentStatus.DEGRADED)]).check()

    assert report.status is ComponentStatus.DEGRADED


async def test_probe_timeout_is_reported_as_unavailable():
    report = await HealthService([StubProbe("qdrant", delay=0.3)], timeout_seconds=0.05).check()

    component = report.components[0]
    assert component.status is ComponentStatus.UNAVAILABLE
    assert component.detail is not None and "timed out" in component.detail
    assert report.status is ComponentStatus.UNAVAILABLE


async def test_probes_run_concurrently():
    probes = [StubProbe(f"probe-{i}", delay=0.25) for i in range(4)]
    started = time.perf_counter()
    report = await HealthService(probes, timeout_seconds=2).check()
    elapsed = time.perf_counter() - started

    assert report.status is ComponentStatus.OK
    assert elapsed < 0.7, f"probes were not concurrent: {elapsed:.2f}s"


async def test_error_detail_is_truncated():
    report = await HealthService([StubProbe("postgres", error=RuntimeError("x" * 500))]).check()

    detail = report.components[0].detail or ""
    assert detail.startswith("RuntimeError: ")
    assert len(detail) <= len("RuntimeError: ") + 200


def test_factory_names_llm_probe_after_selected_provider(make_settings):
    from backend.core.health import build_health_service

    settings = make_settings(
        llm_provider="openrouter",
        openrouter_model="openai/gpt-4o-mini",
    )
    service = build_health_service(
        settings,
        database=object(),  # type: ignore[arg-type]
        qdrant=object(),  # type: ignore[arg-type]
        llm=object(),  # type: ignore[arg-type]
    )

    assert [probe.name for probe in service._probes] == ["postgres", "qdrant", "openrouter"]  # noqa: SLF001
