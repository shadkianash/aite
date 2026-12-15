"""Inspect real log samples without guessing proprietary formats.

Usage: ``python -m backend.parsers.inspect /path/to/samples/``
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from backend.parsers.service import parse_bytes


def inspect_bytes(data: bytes, filename: str, *, sample_limit: int = 5) -> dict[str, Any]:
    result = parse_bytes(data, filename)
    severity = Counter(event.severity for event in result.events)
    return {
        "file": filename,
        "format": result.detection.format,
        "encoding": result.detection.encoding,
        "technology": result.detection.technology,
        "events": len(result.events),
        "skipped_lines": result.skipped_lines,
        "truncated": result.truncated,
        "severity": dict(sorted(severity.items())),
        "sources": sorted({event.source_name for event in result.events})[:20],
        "sample": [
            {
                "source": event.source_name,
                "line": event.line_number,
                "timestamp": event.original_timestamp,
                "severity": event.severity,
                "component": event.component,
                "event_id": event.event_id,
                "message": event.message[:500],
            }
            for event in result.events[:sample_limit]
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspeccionar muestras de logs")
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--sample", type=int, default=5, help="Eventos de muestra por archivo")
    args = parser.parse_args(argv)

    files: list[Path] = []
    for path in args.paths:
        if path.is_dir():
            files.extend(sorted(item for item in path.rglob("*") if item.is_file()))
        else:
            files.append(path)

    reports = []
    for path in files:
        try:
            reports.append(inspect_bytes(path.read_bytes(), path.name, sample_limit=args.sample))
        except Exception as exc:  # noqa: BLE001 - CLI must report per-file failures
            reports.append({"file": path.name, "error": f"{type(exc).__name__}: {exc}"})
    print(json.dumps(reports, ensure_ascii=False, indent=2))
    return 0 if any("error" not in report for report in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
