"""Change log (P07): append-only ``changes.jsonl`` для применённых и отклонённых правок."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

RECORD_FIELDS = (
    "document_id",
    "stage",
    "rule_id",
    "block_id",
    "page_no",
    "old",
    "new",
    "evidence",
    "decision",
    "reason",
    "timestamp",
)


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class ChangeLog:
    """Журнал изменений документа: одна JSON-строка на правку.

    ``decision`` — applied | rejected; ``stage`` — postprocess | correction.
    """

    def __init__(self, path: Path | str, document_id: str, *, truncate: bool = False) -> None:
        self.path = Path(path)
        self.document_id = document_id
        self.count = 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if truncate and self.path.exists():
            self.path.unlink()

    def record(
        self,
        *,
        stage: str,
        rule_id: str,
        decision: str,
        old: str = "",
        new: str = "",
        block_id: str = "",
        page_no: int | None = None,
        evidence: str = "",
        reason: str = "",
    ) -> dict[str, Any]:
        entry = {
            "document_id": self.document_id,
            "stage": stage,
            "rule_id": rule_id,
            "block_id": block_id,
            "page_no": page_no,
            "old": old,
            "new": new,
            "evidence": evidence,
            "decision": decision,
            "reason": reason,
            "timestamp": _now(),
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self.count += 1
        return entry

    def read(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return [
            json.loads(line)
            for line in self.path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]


def record_correction_report(log: ChangeLog, report: Any) -> int:
    """P07: перенести результаты коррекции в changes.jsonl.

    ``applied`` в журнале означает фактическую правку. При dry-run кандидаты
    помечаются ``proposed``, чтобы их нельзя было принять за изменение файлов.
    """
    dry_run = bool(getattr(report, "dry_run", True))
    added = 0
    for decision, bucket in (
        ("applied", getattr(report, "applied", []) or []),
        ("rejected", getattr(report, "rejected", []) or []),
    ):
        if decision == "applied" and dry_run:
            decision = "proposed"
        for item in bucket:
            log.record(
                stage="correction",
                rule_id=str(getattr(item, "category", "") or "unknown"),
                decision=decision,
                old=str(getattr(item, "old", "") or ""),
                new=str(getattr(item, "new", "") or ""),
                block_id=str(getattr(item, "block_id", "") or ""),
                evidence=str(getattr(item, "explanation", "") or ""),
                reason=str(getattr(item, "reason", "") or ""),
            )
            added += 1
    return added
