"""Per-agent RAG document upload, listing, approval and deletion."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.agents.catalog import BUILTIN_KEYS, CORTEX_KEY, ORCHESTRATOR_KEY
from backend.agents.specialists.profiles import BUILTIN_PROFILE_BY_KEY
from backend.agents.technology import TECHNOLOGY_BY_KEY
from backend.core.db import get_session
from backend.core.files import FileValidationError, save_upload
from backend.knowledge.agent_docs import COLLECTION_BY_DOC_TYPE
from backend.knowledge.documents import (
    DocumentExtractionError,
    extract_text,
    validate_document_name,
)
from backend.models.agent import AgentKnowledgeDocument, CustomAgent
from backend.schemas.agent_knowledge import (
    AgentKnowledgeDocumentRead,
    AgentKnowledgeList,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/agents", tags=["agent-knowledge"])

DOC_TYPES = frozenset(COLLECTION_BY_DOC_TYPE)
APPROVAL_STATUSES = frozenset({"approved", "draft"})


def _read(document: AgentKnowledgeDocument) -> AgentKnowledgeDocumentRead:
    return AgentKnowledgeDocumentRead.model_validate(
        {
            "id": document.id,
            "agent_key": document.agent_key,
            "filename": document.filename,
            "doc_type": document.doc_type,
            "collection": document.collection,
            "version": document.version,
            "category": document.category,
            "source": document.source,
            "approval_status": document.approval_status,
            "status": document.status,
            "chunk_count": document.chunk_count,
            "size_bytes": document.size_bytes,
            "error": document.error,
            "created_at": document.created_at,
            "updated_at": document.updated_at,
        }
    )


async def _agent_vendor(session: AsyncSession, key: str) -> str:
    row = await session.scalar(select(CustomAgent).where(CustomAgent.key == key))
    if row is not None:
        return row.vendor
    if key == ORCHESTRATOR_KEY or key not in BUILTIN_KEYS:
        raise HTTPException(status_code=404, detail="Agente no encontrado.")
    if key == CORTEX_KEY:
        return TECHNOLOGY_BY_KEY[CORTEX_KEY].vendor
    profile = BUILTIN_PROFILE_BY_KEY.get(key)
    if profile is None:
        raise HTTPException(status_code=404, detail="Agente no encontrado.")
    return profile.vendor


async def _document_or_404(
    session: AsyncSession, key: str, document_id: uuid.UUID
) -> AgentKnowledgeDocument:
    document = await session.scalar(
        select(AgentKnowledgeDocument).where(
            AgentKnowledgeDocument.id == document_id,
            AgentKnowledgeDocument.agent_key == key,
        )
    )
    if document is None:
        raise HTTPException(status_code=404, detail="Documento no encontrado.")
    return document


def _safe_stored_path(settings, raw: str) -> Path:
    path = Path(raw)
    root = settings.storage_root.resolve()
    try:
        resolved = path.resolve()
        resolved.relative_to(root)
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=500, detail="Ruta de documento inválida.") from exc
    return resolved


@router.get(
    "/{key}/knowledge",
    response_model=AgentKnowledgeList,
    summary="Listar documentación RAG del agente",
)
async def list_agent_knowledge(
    key: str,
    session: AsyncSession = Depends(get_session),
) -> AgentKnowledgeList:
    await _agent_vendor(session, key)
    rows = (
        await session.scalars(
            select(AgentKnowledgeDocument)
            .where(AgentKnowledgeDocument.agent_key == key)
            .order_by(AgentKnowledgeDocument.created_at.desc())
        )
    ).all()
    return AgentKnowledgeList(items=[_read(row) for row in rows])


@router.post(
    "/{key}/knowledge",
    response_model=AgentKnowledgeList,
    status_code=status.HTTP_201_CREATED,
    summary="Subir documentación al knowledge base del agente",
    description=(
        "Acepta .md, .txt, .html, .json, .csv, .xml y .pdf. Los documentos aprobados "
        "se indexan en Qdrant con filtro por agente; los borradores quedan pendientes."
    ),
)
async def upload_agent_knowledge(
    key: str,
    request: Request,
    files: list[UploadFile] = File(...),
    doc_type: str = Form("internal"),
    version: str | None = Form(None),
    category: str = Form("general"),
    source: str | None = Form(None),
    approval_status: str = Form("approved"),
    session: AsyncSession = Depends(get_session),
) -> AgentKnowledgeList:
    vendor = await _agent_vendor(session, key)
    if doc_type not in DOC_TYPES:
        raise HTTPException(
            status_code=422, detail=f"doc_type debe ser uno de: {', '.join(sorted(DOC_TYPES))}."
        )
    if approval_status not in APPROVAL_STATUSES:
        raise HTTPException(status_code=422, detail="approval_status inválido.")
    settings = request.app.state.settings
    if not files:
        raise HTTPException(status_code=422, detail="No se recibieron archivos.")
    if len(files) > settings.upload_max_files_per_request:
        raise HTTPException(status_code=422, detail="Demasiados archivos en una sola carga.")

    max_file_bytes = settings.upload_max_file_size_mb * 1024 * 1024
    max_total_bytes = settings.upload_max_total_size_mb * 1024 * 1024
    total = 0
    created: list[AgentKnowledgeDocument] = []
    root = settings.storage_root / "agent_knowledge" / key
    clean_version = (version or "").strip() or None
    clean_category = (category or "").strip()[:120] or "general"
    clean_source = (source or "").strip()[:500]

    for upload in files:
        try:
            filename = validate_document_name(upload.filename or "")
        except FileValidationError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        document_id = uuid.uuid4()
        suffix = Path(filename).suffix.lower()
        destination = root / f"{document_id}{suffix}"
        try:
            size, digest = await save_upload(upload, destination, max_bytes=max_file_bytes)
        except FileValidationError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        total += size
        if total > max_total_bytes:
            destination.unlink(missing_ok=True)
            raise HTTPException(
                status_code=413, detail="La carga total supera el máximo permitido."
            )
        try:
            text = extract_text(filename, destination.read_bytes())
        except (DocumentExtractionError, FileValidationError) as exc:
            destination.unlink(missing_ok=True)
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        document = AgentKnowledgeDocument(
            id=document_id,
            agent_key=key,
            filename=filename,
            stored_path=str(destination),
            size_bytes=size,
            sha256=digest,
            content_type=upload.content_type,
            doc_type=doc_type,
            collection=COLLECTION_BY_DOC_TYPE[doc_type],
            version=clean_version,
            category=clean_category,
            source=clean_source or filename,
            approval_status=approval_status,
            status="pending_approval" if approval_status == "draft" else "indexing",
            chunk_count=0,
        )
        session.add(document)
        await session.commit()
        await session.refresh(document)
        if approval_status == "approved":
            try:
                chunks = await request.app.state.knowledge_service.index(
                    document, text=text, manufacturer=vendor
                )
            except Exception as exc:  # noqa: BLE001 - surface a controlled error
                logger.warning(
                    "Agent knowledge indexing failed",
                    extra={"agent_key": key, "document_id": str(document.id)},
                )
                document.status = "error"
                document.error = str(exc)[:500]
                await session.commit()
                raise HTTPException(
                    status_code=502,
                    detail="No se pudo indexar el documento. Revisá Qdrant y Ollama.",
                ) from exc
            document.status = "indexed"
            document.chunk_count = chunks
            document.error = None
            await session.commit()
            await session.refresh(document)
        created.append(document)

    return AgentKnowledgeList(items=[_read(document) for document in created])


@router.post(
    "/{key}/knowledge/{document_id}/approve",
    response_model=AgentKnowledgeDocumentRead,
    summary="Aprobar e indexar un documento pendiente",
)
async def approve_agent_knowledge(
    key: str,
    document_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> AgentKnowledgeDocumentRead:
    document = await _document_or_404(session, key, document_id)
    vendor = await _agent_vendor(session, key)
    settings = request.app.state.settings
    path = _safe_stored_path(settings, document.stored_path)
    if not path.is_file():
        raise HTTPException(status_code=410, detail="El archivo del documento ya no existe.")
    try:
        text = extract_text(document.filename, path.read_bytes())
        document.approval_status = "approved"
        chunks = await request.app.state.knowledge_service.index(
            document, text=text, manufacturer=vendor
        )
    except (DocumentExtractionError, FileValidationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - controlled storage/vector error
        document.status = "error"
        document.error = str(exc)[:500]
        await session.commit()
        raise HTTPException(status_code=502, detail="No se pudo indexar el documento.") from exc
    document.status = "indexed"
    document.chunk_count = chunks
    document.error = None
    await session.commit()
    await session.refresh(document)
    return _read(document)


@router.delete(
    "/{key}/knowledge/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Eliminar documentación del agente",
)
async def delete_agent_knowledge(
    key: str,
    document_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> Response:
    document = await _document_or_404(session, key, document_id)
    path = _safe_stored_path(request.app.state.settings, document.stored_path)
    try:
        await request.app.state.knowledge_service.delete(document)
    except Exception as exc:  # noqa: BLE001 - do not delete the row if vectors remain
        logger.warning(
            "Agent knowledge deletion failed",
            extra={"agent_key": key, "document_id": str(document.id)},
        )
        raise HTTPException(
            status_code=502, detail="No se pudo borrar el documento de Qdrant."
        ) from exc
    path.unlink(missing_ok=True)
    await session.delete(document)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
