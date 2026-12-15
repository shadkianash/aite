"""Structured diagnostic report produced by specialists."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class EvidenceSource(str, Enum):
    USER = "user"
    LOG = "log"
    INCIDENT = "incident"
    DOCUMENTATION = "documentation"


class EvidenceItem(BaseModel):
    """A verifiable piece of evidence. Never a paraphrase without location."""

    model_config = ConfigDict(extra="ignore")

    message: str = Field(description="Original message or excerpt, not paraphrased")
    file: str | None = Field(default=None, description="Source file name")
    line: int | None = Field(default=None, ge=1, description="Line number in the source file")
    timestamp: str | None = Field(default=None, description="Timestamp exactly as it appears")
    source: EvidenceSource = Field(
        default=EvidenceSource.USER,
        description="Where the evidence comes from",
    )


class TimelineEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")

    timestamp: str | None = Field(default=None, description="Timestamp as reported")
    event: str = Field(description="What happened, without inferred causality")
    file: str | None = None
    line: int | None = Field(default=None, ge=1)


class Hypothesis(BaseModel):
    """An unconfirmed explanation. Never presented as a confirmed cause."""

    model_config = ConfigDict(extra="ignore")

    statement: str = Field(description="The hypothesis itself")
    probability: Literal["alta", "media", "baja"] = Field(
        description="Subjective likelihood based on available evidence"
    )
    reasoning: str = Field(description="Which evidence supports or contradicts it")
    validation: str = Field(description="Concrete check that would confirm or discard it")


class DocumentationReference(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str
    source: str | None = Field(default=None, description="Document, URL or internal reference")
    version: str | None = None
    note: str | None = None


class DiagnosticReport(BaseModel):
    """Ten-section diagnostic plus explicit facts/hypotheses/unknowns separation."""

    model_config = ConfigDict(extra="ignore")

    summary: str = Field(min_length=1, description="Problem summary in plain language")
    environment: list[str] = Field(
        default_factory=list, description="Known environment details (product, version, host)"
    )
    evidence: list[EvidenceItem] = Field(default_factory=list)
    timeline: list[TimelineEntry] = Field(default_factory=list)
    technical_analysis: str = Field(default="", description="Reasoning over the evidence")
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    related_documentation: list[DocumentationReference] = Field(default_factory=list)
    validation_procedures: list[str] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)
    additional_information_needed: list[str] = Field(default_factory=list)
    facts: list[str] = Field(default_factory=list, description="Verified statements only")
    not_available: list[str] = Field(
        default_factory=list, description="Information that is missing or could not be checked"
    )
