"""Pydantic models for neural paragraph correction."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

CorrectionCategory = Literal[
    "missing_space",
    "false_space",
    "hyphenation",
    "ocr_typo",
    "punctuation",
    "broken_paragraph",
]

CorrectionOperation = Literal["replace", "merge_with_next"]
ParagraphStatus = Literal["ok", "corrected"]


class Correction(BaseModel):
    operation: CorrectionOperation
    old: str
    new: str
    category: CorrectionCategory
    confidence: float
    explanation: str = ""

    @field_validator("confidence")
    @classmethod
    def _clamp_confidence(cls, value: float) -> float:
        if value < 0.0 or value > 1.0:
            raise ValueError("confidence must be between 0 and 1")
        return value


class ParagraphReview(BaseModel):
    block_id: str
    status: ParagraphStatus
    corrections: list[Correction] = Field(default_factory=list)


class ContextBlock(BaseModel):
    id: str
    text: str


class ReviewRequest(BaseModel):
    previous: ContextBlock | None = None
    target: ContextBlock
    next: ContextBlock | None = None


class UsageStats(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    billed_prompt_tokens: int = 0
    billed_completion_tokens: int = 0
    requests: int = 0
    cached_requests: int = 0
    cost: dict[str, Any] | None = None

    def add(
        self,
        *,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        requests: int = 0,
        cached_requests: int = 0,
        billed: bool = False,
    ) -> None:
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.requests += requests
        self.cached_requests += cached_requests
        if billed:
            self.billed_prompt_tokens += prompt_tokens
            self.billed_completion_tokens += completion_tokens


class CorrectionRecord(BaseModel):
    block_id: str
    operation: CorrectionOperation
    category: CorrectionCategory
    confidence: float
    old: str
    new: str
    explanation: str = ""
    reason: str | None = None


class CorrectionsReport(BaseModel):
    source: str
    model: str
    prompt_version: str
    applied: list[CorrectionRecord] = Field(default_factory=list)
    rejected: list[CorrectionRecord] = Field(default_factory=list)
    usage: UsageStats = Field(default_factory=UsageStats)
    dry_run: bool = True
    extra: dict[str, Any] = Field(default_factory=dict)

    def model_dump_json_file(self, path: Any) -> None:
        from pathlib import Path

        Path(path).write_text(
            self.model_dump_json(indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
