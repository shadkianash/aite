"""Chunking and metadata validation for document ingestion."""

from __future__ import annotations

import json

import pytest

from backend.knowledge.ingestion import chunk_text, load_metadata

METADATA = {
    "manufacturer": "Palo Alto Networks",
    "product": "cortex_xdr",
    "version": "1.0",
    "category": "agent",
    "doc_type": "official",
    "source": "vendor-doc-1",
    "updated_at": "2024-05-01",
    "approval_status": "approved",
}


def test_chunk_text_respects_size_and_overlap():
    text = "\n\n".join(["a" * 250, "b" * 250, "c" * 250])
    chunks = chunk_text(text, max_chars=300, overlap=50)
    assert all(len(chunk) <= 300 for chunk in chunks)
    assert len(chunks) >= 3


def test_chunk_text_rejects_invalid_configuration():
    with pytest.raises(ValueError):
        chunk_text("x", max_chars=100, overlap=10)
    with pytest.raises(ValueError):
        chunk_text("x", max_chars=300, overlap=300)


def test_load_metadata_requires_sidecar(tmp_path):
    document = tmp_path / "doc.md"
    document.write_text("contenido", encoding="utf-8")
    with pytest.raises(ValueError, match="sidecar"):
        load_metadata(document)


def test_load_metadata_validates_required_fields(tmp_path):
    document = tmp_path / "doc.md"
    document.write_text("contenido", encoding="utf-8")
    document.with_suffix(".md.meta.json").write_text(
        json.dumps({"manufacturer": "x"}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="Metadatos incompletos"):
        load_metadata(document)


def test_load_metadata_accepts_draft_for_human_review(tmp_path):
    document = tmp_path / "doc.md"
    document.write_text("contenido", encoding="utf-8")
    metadata = dict(METADATA, approval_status="draft")
    document.with_suffix(".md.meta.json").write_text(json.dumps(metadata), encoding="utf-8")
    loaded = load_metadata(document)
    assert loaded["approval_status"] == "draft"


def test_load_metadata_rejects_invalid_date(tmp_path):
    document = tmp_path / "doc.md"
    document.write_text("contenido", encoding="utf-8")
    metadata = dict(METADATA, updated_at="ayer")
    document.with_suffix(".md.meta.json").write_text(json.dumps(metadata), encoding="utf-8")
    with pytest.raises(ValueError, match="fecha ISO"):
        load_metadata(document)
