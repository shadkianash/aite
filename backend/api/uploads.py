"""Multi-file upload and parsing endpoint."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.db import get_session
from backend.core.files import FileValidationError, save_upload, validate_upload_name
from backend.models.event import IncidentEvent
from backend.models.incident import Incident, IncidentFile
from backend.parsers.service import parse_bytes
from backend.schemas.incident import IncidentFileRead, UploadedFile, UploadResponse

router = APIRouter(prefix="/api/v1/incidents", tags=["uploads"])

EVENT_BATCH = 1000


async def _incident_or_404(session: AsyncSession, incident_id: uuid.UUID) -> Incident:
    incident = await session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Incidente no encontrado."
        )
    return incident


@router.post(
    "/{incident_id}/upload",
    response_model=UploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Cargar uno o más archivos de log",
    description=(
        "Acepta LOG, TXT, CSV, JSON, JSONL, XML y ZIP. Valida extensión, tamaño, "
        "codificación y contenido de archivos comprimidos antes de normalizar."
    ),
)
async def upload_files(
    incident_id: uuid.UUID,
    request: Request,
    files: list[UploadFile] = File(..., description="Uno o más archivos de log"),
    session: AsyncSession = Depends(get_session),
) -> UploadResponse:
    settings = request.app.state.settings
    if not files:
        raise HTTPException(status_code=422, detail="No se recibieron archivos.")
    if len(files) > settings.upload_max_files_per_request:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Se permiten como máximo {settings.upload_max_files_per_request} "
                "archivos por carga."
            ),
        )

    incident = await _incident_or_404(session, incident_id)
    storage_root = Path(settings.storage_root)
    max_file_bytes = settings.upload_max_file_size_mb * 1024 * 1024
    max_total_bytes = settings.upload_max_total_size_mb * 1024 * 1024
    archive_limit = settings.archive_max_uncompressed_size_mb * 1024 * 1024

    stored: list[tuple[Path, IncidentFile]] = []
    total_size = 0
    results: list[UploadedFile] = []

    try:
        for upload in files:
            try:
                safe_name = validate_upload_name(upload.filename or "")
            except FileValidationError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

            file_id = uuid.uuid4()
            relative = Path("uploads") / str(incident.id) / str(file_id) / safe_name
            destination = storage_root / relative
            try:
                size, digest = await save_upload(upload, destination, max_bytes=max_file_bytes)
            except FileValidationError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

            total_size += size
            if total_size > max_total_bytes:
                destination.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=(
                        "La carga total supera el máximo de "
                        f"{settings.upload_max_total_size_mb} MB."
                    ),
                )

            row = IncidentFile(
                id=file_id,
                incident_id=incident.id,
                original_filename=safe_name,
                stored_path=str(relative),
                size_bytes=size,
                sha256=digest,
                content_type=upload.content_type,
            )
            session.add(row)
            stored.append((destination, row))

        await session.flush()

        for destination, row in stored:
            try:
                result = parse_bytes(
                    destination.read_bytes(),
                    row.original_filename,
                    max_uncompressed_bytes=archive_limit,
                    max_compression_ratio=settings.archive_max_compression_ratio,
                )
            except FileValidationError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
            row.detected_format = result.detection.format
            row.encoding = result.detection.encoding
            row.technology = result.detection.technology
            row.event_count = len(result.events)
            row.status = "parsed"
            row.processed_at = datetime.now(UTC)

            for start in range(0, len(result.events), EVENT_BATCH):
                session.add_all(
                    [
                        IncidentEvent(
                            incident_id=incident.id,
                            file_id=row.id,
                            source_name=event.source_name,
                            line_number=event.line_number,
                            original_timestamp=event.original_timestamp,
                            timestamp=event.timestamp,
                            timestamp_ambiguous=event.timestamp_ambiguous,
                            component=event.component,
                            severity=event.severity,
                            severity_raw=event.severity_raw,
                            message=event.message,
                            event_id=event.event_id,
                            technology=event.technology,
                            format=event.format,
                        )
                        for event in result.events[start : start + EVENT_BATCH]
                    ]
                )
                await session.flush()

            results.append(
                UploadedFile(
                    file=IncidentFileRead.model_validate(row),
                    skipped_lines=result.skipped_lines,
                    truncated=result.truncated,
                )
            )

        await session.commit()
    except BaseException:
        await session.rollback()
        for destination, _ in stored:
            destination.unlink(missing_ok=True)
        raise

    return UploadResponse(
        incident_id=incident.id,
        files=results,
        total_events=sum(item.file.event_count for item in results),
    )
