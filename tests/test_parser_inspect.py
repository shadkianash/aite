"""Sample inspection helper used to validate real customer logs."""

from __future__ import annotations

from pathlib import Path

from backend.parsers.inspect import inspect_bytes

FIXTURE = Path(__file__).parent / "fixtures" / "cortex_xdr_synthetic.log"


def test_inspect_reports_detection_and_samples():
    report = inspect_bytes(FIXTURE.read_bytes(), FIXTURE.name, sample_limit=2)
    assert report["format"] == "log"
    assert report["technology"] == "cortex_xdr"
    assert report["events"] >= 2
    assert len(report["sample"]) == 2
    assert report["sample"][0]["source"] == FIXTURE.name
