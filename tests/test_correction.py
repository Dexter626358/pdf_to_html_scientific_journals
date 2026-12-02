"""Unit tests for neural correction (no real network)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from pdfbench.correction.cache import CorrectionCache, make_cache_key
from pdfbench.correction.detector import looks_suspicious
from pdfbench.correction.pricing import estimate_cost, format_cost_line
from pdfbench.correction.providers.base import ProviderResult
from pdfbench.correction.providers.cloud_ru import CloudRuProvider, MissingApiKeyError
from pdfbench.correction.schemas import Correction, ParagraphReview
from pdfbench.correction.service import parse_review_response, run_correction
from pdfbench.correction.validators import (
    extract_protected_tokens,
    protected_tokens_preserved,
    reclassify_whitespace_category,
    validate_correction,
)


class FakeProvider:
    def __init__(self, responses: list[str] | None = None) -> None:
        self.responses = list(responses or [])
        self.calls = 0

    def complete(self, **kwargs: Any) -> ProviderResult:
        self.calls += 1
        if not self.responses:
            content = json.dumps(
                {
                    "block_id": "x",
                    "status": "ok",
                    "corrections": [],
                },
                ensure_ascii=False,
            )
        else:
            content = self.responses.pop(0)
        return ProviderResult(content=content, prompt_tokens=10, completion_tokens=5)


def _minimal_docling_json(texts: list[dict[str, Any]]) -> dict[str, Any]:
    body_children = [{"$ref": t["self_ref"]} for t in texts]
    return {
        "schema_name": "DoclingDocument",
        "version": "1.7.0",
        "name": "test",
        "origin": {
            "mimetype": "application/pdf",
            "binary_hash": 1,
            "filename": "test.pdf",
        },
        "furniture": {"self_ref": "#/furniture", "children": [], "content_layer": "furniture", "name": "_root_", "label": "unspecified"},
        "body": {
            "self_ref": "#/body",
            "children": body_children,
            "content_layer": "body",
            "name": "_root_",
            "label": "unspecified",
        },
        "groups": [],
        "texts": texts,
        "pictures": [],
        "tables": [],
        "key_value_items": [],
        "form_items": [],
        "pages": {"1": {"size": {"width": 100, "height": 100}, "page_no": 1}},
    }


def _text_item(idx: int, text: str, label: str = "text") -> dict[str, Any]:
    return {
        "self_ref": f"#/texts/{idx}",
        "parent": {"$ref": "#/body"},
        "children": [],
        "content_layer": "body",
        "label": label,
        "prov": [
            {
                "page_no": 1,
                "bbox": {"l": 0, "t": 0, "r": 10, "b": 10, "coord_origin": "BOTTOMLEFT"},
                "charspan": [0, len(text)],
            }
        ],
        "orig": text,
        "text": text,
    }


def test_parse_valid_json() -> None:
    raw = json.dumps(
        {
            "block_id": "#/texts/1",
            "status": "corrected",
            "corrections": [
                {
                    "operation": "replace",
                    "old": "Встатье",
                    "new": "В статье",
                    "category": "missing_space",
                    "confidence": 0.99,
                    "explanation": "space",
                }
            ],
        }
    )
    review = parse_review_response(raw, "#/texts/1")
    assert review.status == "corrected"
    assert review.corrections[0].new == "В статье"


def test_reject_invalid_json() -> None:
    with pytest.raises((json.JSONDecodeError, ValidationError, ValueError)):
        parse_review_response("{not json", "#/texts/1")
    with pytest.raises(ValidationError):
        ParagraphReview.model_validate({"block_id": "x", "status": "weird", "corrections": []})


def test_confidence_bounds() -> None:
    with pytest.raises(ValidationError):
        Correction(
            operation="replace",
            old="a",
            new="b",
            category="missing_space",
            confidence=1.5,
        )


def test_missing_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLOUD_RU_API_KEY", raising=False)
    monkeypatch.setattr("pdfbench.config.load_dotenv", lambda *args, **kwargs: False)
    provider = CloudRuProvider()
    with pytest.raises(MissingApiKeyError, match="CLOUD_RU_API_KEY"):
        provider.complete(
            system="s",
            user="u",
            model="openai/gpt-oss-120b",
            temperature=0,
            max_completion_tokens=10,
        )


def test_protect_numbers_doi_email() -> None:
    text = "См. DOI: 10.1234/abc и user@example.com стр. 12–14 [3]"
    tokens = extract_protected_tokens(text)
    assert any("10.1234/abc" in t or "DOI:" in t for t in tokens)
    assert any("@" in t for t in tokens)
    assert protected_tokens_preserved(text, text.replace("См.", "См."))
    assert not protected_tokens_preserved(text, text.replace("10.1234/abc", "X"))


def test_validate_missing_space_ok() -> None:
    corr = Correction(
        operation="replace",
        old="Встатье",
        new="В статье",
        category="missing_space",
        confidence=0.5,
    )
    v = validate_correction(
        block_text="Встатье рассматривается",
        correction=corr,
        max_change_ratio=0.15,
        auto_categories={"missing_space", "false_space", "hyphenation"},
    )
    assert v.ok


def test_validate_false_space_ok() -> None:
    corr = Correction(
        operation="replace",
        old="буду щее",
        new="будущее",
        category="false_space",
        confidence=0.99,
    )
    v = validate_correction(
        block_text="как буду щее время",
        correction=corr,
        max_change_ratio=0.15,
        auto_categories={"missing_space", "false_space", "hyphenation"},
    )
    assert v.ok


def test_validate_ignores_confidence() -> None:
    corr = Correction(
        operation="replace",
        old="Врамках",
        new="В рамках",
        category="missing_space",
        confidence=0.1,
    )
    v = validate_correction(
        block_text="Врамках исследования",
        correction=corr,
        max_change_ratio=0.15,
        auto_categories={"missing_space", "false_space", "hyphenation"},
    )
    assert v.ok


def test_reject_affix_split_neteologic() -> None:
    corr = Correction(
        operation="replace",
        old="нетелеологично",
        new="не телеологично",
        category="missing_space",
        confidence=0.99,
    )
    v = validate_correction(
        block_text="время нетелеологично поэтому",
        correction=corr,
        max_change_ratio=0.5,
        auto_categories={"missing_space", "false_space", "hyphenation"},
    )
    assert not v.ok
    assert "affix" in (v.reason or "")


def test_reject_dash_spacing_collapse() -> None:
    corr = Correction(
        operation="replace",
        old="XX - начала",
        new="XX-начала",
        category="false_space",
        confidence=0.98,
    )
    v = validate_correction(
        block_text="конца XX - начала XXI в.",
        correction=corr,
        max_change_ratio=0.5,
        auto_categories={"missing_space", "false_space", "hyphenation"},
    )
    assert not v.ok
    assert "dashes" in (v.reason or "")


def test_reject_latin_url_ocr_typo() -> None:
    corr = Correction(
        operation="replace",
        old="moderntech",
        new="modern-tech",
        category="ocr_typo",
        confidence=0.95,
    )
    v = validate_correction(
        block_text="см. moderntech.org",
        correction=corr,
        max_change_ratio=0.5,
        auto_categories={"missing_space"},
        textlayer_confirms=True,
    )
    assert not v.ok
    assert "latin/url" in (v.reason or "")


def test_validate_rejects_false_space_that_changes_chars() -> None:
    corr = Correction(
        operation="replace",
        old="онтологии - картины",
        new="онтологии — картины",
        category="false_space",
        confidence=0.99,
    )
    v = validate_correction(
        block_text="онтологии - картины мира",
        correction=corr,
        max_change_ratio=0.5,
        auto_categories={"missing_space", "false_space", "hyphenation"},
    )
    assert not v.ok
    assert "non-whitespace" in (v.reason or "")


def test_validate_max_change_ratio() -> None:
    corr = Correction(
        operation="replace",
        old="короткий",
        new="к о р о т к и й",
        category="missing_space",
        confidence=0.99,
    )
    v = validate_correction(
        block_text="короткий",
        correction=corr,
        max_change_ratio=0.15,
        auto_categories={"missing_space"},
    )
    assert not v.ok
    assert "change_ratio" in (v.reason or "")


def test_validate_ocr_typo_rejected_without_textlayer() -> None:
    corr = Correction(
        operation="replace",
        old="онтологя",
        new="онтология",
        category="ocr_typo",
        confidence=0.99,
    )
    v = validate_correction(
        block_text="онтологя мира",
        correction=corr,
        max_change_ratio=0.5,
        auto_categories={"missing_space"},
        textlayer_confirms=None,
    )
    assert not v.ok
    assert v.reason == "ocr_typo/punctuation requires textlayer confirmation"


def test_reclassify_whitespace_from_ocr_typo() -> None:
    corr = Correction(
        operation="replace",
        old="Встатье",
        new="В статье",
        category="ocr_typo",
        confidence=0.98,
    )
    fixed = reclassify_whitespace_category(corr)
    assert fixed.category == "missing_space"
    v = validate_correction(
        block_text="Встатье рассматривается",
        correction=fixed,
        max_change_ratio=0.15,
        auto_categories={"missing_space", "false_space", "hyphenation"},
    )
    assert v.ok


def test_reclassify_false_space_from_ocr_typo() -> None:
    corr = Correction(
        operation="replace",
        old="про цессов",
        new="процессов",
        category="ocr_typo",
        confidence=0.98,
    )
    fixed = reclassify_whitespace_category(corr)
    assert fixed.category == "false_space"


def test_reject_hyphen_insertion() -> None:
    corr = Correction(
        operation="replace",
        old="moderntech",
        new="modern-tech",
        category="hyphenation",
        confidence=0.98,
    )
    v = validate_correction(
        block_text="см. moderntech.org",
        correction=corr,
        max_change_ratio=0.5,
        auto_categories={"missing_space", "false_space", "hyphenation"},
    )
    assert not v.ok
    assert "joining" in (v.reason or "")


def test_allow_hyphen_join() -> None:
    corr = Correction(
        operation="replace",
        old="про- цессов",
        new="процессов",
        category="hyphenation",
        confidence=0.99,
    )
    v = validate_correction(
        block_text="внешним вместилищем про- цессов",
        correction=corr,
        max_change_ratio=0.5,
        auto_categories={"missing_space", "false_space", "hyphenation"},
    )
    assert v.ok


def test_detector_flags_known_artifacts() -> None:
    assert looks_suspicious("Встатье рассматривается будущее")
    assert looks_suspicious("Врамках интернальной онтологии")
    assert looks_suspicious("как буду щее время")
    assert not looks_suspicious("В статье рассматривается будущее")


def test_dry_run_does_not_write_corrected(tmp_path: Path) -> None:
    texts = [_text_item(0, "Встатье рассматривается будущее")]
    payload = _minimal_docling_json(texts)
    (tmp_path / "result.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    response = json.dumps(
        {
            "block_id": "#/texts/0",
            "status": "corrected",
            "corrections": [
                {
                    "operation": "replace",
                    "old": "Встатье",
                    "new": "В статье",
                    "category": "missing_space",
                    "confidence": 0.99,
                    "explanation": "space",
                }
            ],
        },
        ensure_ascii=False,
    )
    provider = FakeProvider([response])
    result = run_correction(
        tmp_path,
        {"correction": {"cache": True, "suspicious_only": True}, "docling": {"cleanup_text": False, "unglue_dropcaps_geometric": False, "extract_inline_artifacts": False}},
        apply=False,
        provider=provider,  # type: ignore[arg-type]
    )
    assert result.applied_count == 1
    assert not (tmp_path / "result.corrected.html").exists()
    assert (tmp_path / "corrections.json").exists()
    assert (tmp_path / "correction-review.md").exists()
    # original untouched
    original = json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))
    assert original["texts"][0]["text"].startswith("Встатье")


def test_apply_writes_corrected_files(tmp_path: Path) -> None:
    texts = [_text_item(0, "Встатье рассматривается будущее")]
    (tmp_path / "result.json").write_text(
        json.dumps(_minimal_docling_json(texts), ensure_ascii=False),
        encoding="utf-8",
    )
    response = json.dumps(
        {
            "block_id": "#/texts/0",
            "status": "corrected",
            "corrections": [
                {
                    "operation": "replace",
                    "old": "Встатье",
                    "new": "В статье",
                    "category": "missing_space",
                    "confidence": 0.99,
                    "explanation": "space",
                }
            ],
        },
        ensure_ascii=False,
    )
    result = run_correction(
        tmp_path,
        {
            "correction": {"cache": False, "suspicious_only": True},
            "docling": {
                "html_fragment": True,
                "html_captions_only": True,
                "cleanup_text": False,
                "unglue_dropcaps_geometric": False,
                "extract_inline_artifacts": False,
            },
        },
        apply=True,
        provider=FakeProvider([response]),  # type: ignore[arg-type]
    )
    assert result.applied_count == 1
    assert (tmp_path / "result.corrected.html").exists()
    assert (tmp_path / "result.corrected.md").exists()
    assert (tmp_path / "result.corrected.json").exists()
    corrected = json.loads(
        (tmp_path / "result.corrected.json").read_text(encoding="utf-8")
    )
    assert "В статье" in corrected["texts"][0]["text"]
    original = json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))
    assert "Встатье" in original["texts"][0]["text"]


def test_merge_with_next(tmp_path: Path) -> None:
    texts = [
        _text_item(0, "Это начало"),
        _text_item(1, "продолжения фразы."),
    ]
    (tmp_path / "result.json").write_text(
        json.dumps(_minimal_docling_json(texts), ensure_ascii=False),
        encoding="utf-8",
    )
    response = json.dumps(
        {
            "block_id": "#/texts/0",
            "status": "corrected",
            "corrections": [
                {
                    "operation": "merge_with_next",
                    "old": "Это начало",
                    "new": "Это начало продолжения фразы.",
                    "category": "broken_paragraph",
                    "confidence": 0.99,
                    "explanation": "split",
                }
            ],
        },
        ensure_ascii=False,
    )
    # One response for target block; second eligible block gets a matching ok.
    ok_next = json.dumps(
        {"block_id": "#/texts/1", "status": "ok", "corrections": []},
        ensure_ascii=False,
    )
    result = run_correction(
        tmp_path,
        {
            "correction": {
                "cache": False,
                "suspicious_only": False,
                # join grows the string; keep ratio gate from rejecting first
                "max_change_ratio": 0.6,
            },
            "docling": {"cleanup_text": False, "unglue_dropcaps_geometric": False, "extract_inline_artifacts": False},
        },
        apply=True,
        check_all=True,
        provider=FakeProvider([response, ok_next]),  # type: ignore[arg-type]
    )
    assert result.report.applied == []
    assert len(result.report.rejected) == 1
    assert result.report.rejected[0].operation == "merge_with_next"
    assert result.report.rejected[0].category == "broken_paragraph"
    # apply must not rewrite sources or create corrected files for rejected ops
    assert not (tmp_path / "result.corrected.html").exists()
    original = json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))
    assert original["texts"][0]["text"] == "Это начало"
    assert original["texts"][1]["text"] == "продолжения фразы."


def test_parse_review_rejects_block_id_mismatch() -> None:
    raw = json.dumps(
        {
            "block_id": "#/texts/999",
            "status": "ok",
            "corrections": [],
        }
    )
    with pytest.raises(ValueError, match="block_id mismatch"):
        parse_review_response(raw, "#/texts/0")


def test_force_bypasses_cache(tmp_path: Path) -> None:
    texts = [_text_item(0, "Встатье рассматривается")]
    (tmp_path / "result.json").write_text(
        json.dumps(_minimal_docling_json(texts), ensure_ascii=False),
        encoding="utf-8",
    )
    response = json.dumps(
        {
            "block_id": "#/texts/0",
            "status": "corrected",
            "corrections": [
                {
                    "operation": "replace",
                    "old": "Встатье",
                    "new": "В статье",
                    "category": "missing_space",
                    "confidence": 0.99,
                    "explanation": "space",
                }
            ],
        },
        ensure_ascii=False,
    )
    cfg = {"correction": {"cache": True, "suspicious_only": True}, "docling": {"cleanup_text": False, "unglue_dropcaps_geometric": False, "extract_inline_artifacts": False}}
    provider1 = FakeProvider([response])
    run_correction(tmp_path, cfg, apply=False, provider=provider1)  # type: ignore[arg-type]
    assert provider1.calls == 1

    provider2 = FakeProvider([response])
    run_correction(tmp_path, cfg, apply=False, force=True, provider=provider2)  # type: ignore[arg-type]
    assert provider2.calls == 1
    assert provider2.responses == []  # consumed, not served from cache


def test_cache_avoids_second_provider_call(tmp_path: Path) -> None:
    texts = [_text_item(0, "Встатье рассматривается")]
    (tmp_path / "result.json").write_text(
        json.dumps(_minimal_docling_json(texts), ensure_ascii=False),
        encoding="utf-8",
    )
    response = json.dumps(
        {
            "block_id": "#/texts/0",
            "status": "corrected",
            "corrections": [
                {
                    "operation": "replace",
                    "old": "Встатье",
                    "new": "В статье",
                    "category": "missing_space",
                    "confidence": 0.99,
                    "explanation": "space",
                }
            ],
        },
        ensure_ascii=False,
    )
    provider = FakeProvider([response])
    cfg = {"correction": {"cache": True, "suspicious_only": True}, "docling": {"cleanup_text": False, "unglue_dropcaps_geometric": False, "extract_inline_artifacts": False}}
    run_correction(tmp_path, cfg, apply=False, provider=provider)  # type: ignore[arg-type]
    assert provider.calls == 1
    provider2 = FakeProvider([response])  # would fail if called without response reused from cache
    # Empty responses → ok if cache hit
    provider2.responses = []
    result = run_correction(tmp_path, cfg, apply=False, provider=provider2)  # type: ignore[arg-type]
    assert provider2.calls == 0
    assert result.report.usage.cached_requests >= 1


def test_401_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    class AuthError(Exception):
        status_code = 401

    class BoomClient:
        def __init__(self) -> None:
            self.calls = 0
            self.chat = self

        @property
        def completions(self) -> BoomClient:
            return self

        def create(self, **kwargs: Any) -> Any:
            self.calls += 1
            raise AuthError("unauthorized")

    client = BoomClient()
    provider = CloudRuProvider(client=client, max_retries=3)
    with pytest.raises(AuthError):
        provider.complete(
            system="s",
            user="u",
            model="m",
            temperature=0,
            max_completion_tokens=10,
        )
    assert client.calls == 1


def test_429_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    class RateError(Exception):
        status_code = 429

    class FlakyClient:
        def __init__(self) -> None:
            self.calls = 0
            self.chat = self

        @property
        def completions(self) -> FlakyClient:
            return self

        def create(self, **kwargs: Any) -> Any:
            self.calls += 1
            if self.calls < 3:
                raise RateError("rate")

            class Msg:
                content = '{"block_id":"x","status":"ok","corrections":[]}'

            class Choice:
                message = Msg()

            class Usage:
                prompt_tokens = 1
                completion_tokens = 1

            class Resp:
                choices = [Choice()]
                usage = Usage()
                id = "1"

            return Resp()

    sleeps: list[float] = []
    monkeypatch.setattr(
        "pdfbench.correction.providers.cloud_ru.time.sleep",
        lambda s: sleeps.append(s),
    )
    client = FlakyClient()
    provider = CloudRuProvider(client=client, max_retries=3, backoff_seconds=0.01)
    out = provider.complete(
        system="s",
        user="u",
        model="m",
        temperature=0,
        max_completion_tokens=10,
    )
    assert client.calls == 3
    assert sleeps
    assert "ok" in out.content


def test_api_key_not_in_report_or_logs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "SECRET_KEY_VALUE_XYZ"
    monkeypatch.setenv("CLOUD_RU_API_KEY", secret)
    texts = [_text_item(0, "Встатье")]
    (tmp_path / "result.json").write_text(
        json.dumps(_minimal_docling_json(texts), ensure_ascii=False),
        encoding="utf-8",
    )
    response = json.dumps(
        {
            "block_id": "#/texts/0",
            "status": "ok",
            "corrections": [],
        }
    )
    with caplog.at_level(logging.INFO):
        run_correction(
            tmp_path,
            {"correction": {"cache": True}, "docling": {"cleanup_text": False, "unglue_dropcaps_geometric": False, "extract_inline_artifacts": False}},
            apply=False,
            provider=FakeProvider([response]),  # type: ignore[arg-type]
        )
    report_text = (tmp_path / "corrections.json").read_text(encoding="utf-8")
    assert secret not in report_text
    assert secret not in caplog.text
    # cache files
    for path in (tmp_path / ".correction_cache").glob("*.json"):
        assert secret not in path.read_text(encoding="utf-8")


def test_estimate_cost_cloud_ru_tariff() -> None:
    # 1M in + 1M out → 15.86 + 61.00
    cost = estimate_cost(1_000_000, 1_000_000)
    assert cost["input_rub"] == 15.86
    assert cost["output_rub"] == 61.00
    assert cost["total_rub"] == 76.86
    # article-sized sample from dry-run ballpark
    sample = estimate_cost(27253, 15467)
    assert sample["total_rub"] > 0
    assert "RUB" in format_cost_line(sample)


def test_run_correction_writes_cost(tmp_path: Path) -> None:
    texts = [_text_item(0, "Встатье рассматривается")]
    (tmp_path / "result.json").write_text(
        json.dumps(_minimal_docling_json(texts), ensure_ascii=False),
        encoding="utf-8",
    )
    response = json.dumps(
        {
            "block_id": "#/texts/0",
            "status": "ok",
            "corrections": [],
        }
    )
    result = run_correction(
        tmp_path,
        {
            "correction": {
                "cache": False,
                "suspicious_only": True,
                "pricing": {
                    "input_per_million": 15.86,
                    "output_per_million": 61.0,
                },
            },
            "docling": {"cleanup_text": False, "unglue_dropcaps_geometric": False, "extract_inline_artifacts": False},
        },
        apply=False,
        provider=FakeProvider([response]),  # type: ignore[arg-type]
    )
    assert result.report.usage.cost is not None
    assert result.report.usage.billed_prompt_tokens == 10
    assert result.report.usage.cost["total_rub"] >= 0.01


def test_cache_key_stable() -> None:
    a = make_cache_key(
        model="m",
        prompt_version="v1",
        previous_text="p",
        target_text="t",
        next_text="n",
    )
    b = make_cache_key(
        model="m",
        prompt_version="v1",
        previous_text="p",
        target_text="t",
        next_text="n",
    )
    assert a == b
    cache = CorrectionCache(Path("."), enabled=False)
    assert cache.get("x") is None


@pytest.mark.integration
def test_integration_cloud_ru_optional() -> None:
    import os

    if os.environ.get("RUN_CLOUD_RU_INTEGRATION") != "1":
        pytest.skip("set RUN_CLOUD_RU_INTEGRATION=1 to enable paid Cloud.ru test")
    if not os.environ.get("CLOUD_RU_API_KEY"):
        pytest.skip("CLOUD_RU_API_KEY not set")
    sample = (
        Path(__file__).resolve().parents[1]
        / "data"
        / "output"
        / "docling"
        / "467780-1240381-1-SM"
    )
    if not (sample / "result.json").exists():
        pytest.skip("sample result.json missing")
    from pdfbench.config import load_config

    cfg = load_config()
    result = run_correction(
        sample,
        cfg,
        apply=False,
        force=True,
        pdf_path=sample.parents[2] / "input" / "467780-1240381-1-SM.pdf",
    )
    assert result.reviewed_blocks >= 1
    assert (sample / "corrections.json").exists()


def _correction(
    old: str,
    new: str,
    *,
    category: str = "missing_space",
    operation: str = "replace",
) -> Correction:
    return Correction(
        operation=operation,
        old=old,
        new=new,
        category=category,
        confidence=0.9,
    )


def test_p03_literature_section_excluded() -> None:
    """P03: записи списка литературы не попадают в нейрокоррекцию."""
    from docling_core.types.doc import DocItemLabel, DoclingDocument

    from pdfbench.correction.service import _iter_eligible

    doc = DoclingDocument(name="lit-test")
    doc.add_text(label=DocItemLabel.TEXT, text="Основной текст статьи. " * 3)
    doc.add_heading(text="СПИСОК ЛИТЕРАТУРЫ", level=1)
    doc.add_text(
        label=DocItemLabel.TEXT,
        text="Иванов И.И. Статья // Журнал. 2020. Т. 1. С. 1-10.",
    )
    texts = [(item.text or "") for item in _iter_eligible(doc)]
    assert any("Основной текст" in t for t in texts)
    assert not any("Иванов" in t for t in texts)


def test_p03_protected_tokens_both_directions() -> None:
    """P03: числа/DOI/URL нельзя ни удалить, ни добавить."""
    base = "облучение при 500 °C"

    removed = validate_correction(
        block_text=base,
        correction=_correction("500 ", ""),
        max_change_ratio=1.0,
        auto_categories={"missing_space"},
    )
    assert not removed.ok
    assert "protected token removed" in removed.reason

    added = validate_correction(
        block_text=base,
        correction=_correction("при 500", "при 500 000"),
        max_change_ratio=1.0,
        auto_categories={"missing_space"},
    )
    assert not added.ok
    assert "protected token added" in added.reason

    url = validate_correction(
        block_text="см. https://example.org/x",
        correction=_correction("https://example.org/x", "https://example.org/y"),
        max_change_ratio=1.0,
        auto_categories={"missing_space"},
    )
    assert not url.ok
    assert "protected token removed" in url.reason


def test_p03_rejects_noop_correction() -> None:
    """P03: old == new отклоняется."""
    verdict = validate_correction(
        block_text="текст абзаца",
        correction=_correction("текст", "текст"),
        max_change_ratio=1.0,
        auto_categories={"missing_space"},
    )
    assert not verdict.ok
    assert verdict.reason == "no-op correction"


def test_p03_url_change_inside_block_rejected() -> None:
    """P03: правка внутри URL отклоняется, даже если old/new — не URL."""
    verdict = validate_correction(
        block_text="URL: https://example.org/moderntech",
        correction=_correction("moderntech", "modern tech"),
        max_change_ratio=1.0,
        auto_categories={"missing_space"},
    )
    assert not verdict.ok
    assert "protected token" in verdict.reason


def test_p03_space_fix_near_protected_token_allowed() -> None:
    """P03: обычный пробел рядом с защищённым токеном по-прежнему исправим."""
    verdict = validate_correction(
        block_text="Образец 500 °C, метод  описан",
        correction=_correction(
            "метод  описан", "метод описан", category="false_space"
        ),
        max_change_ratio=1.0,
        auto_categories={"false_space"},
    )
    assert verdict.ok, verdict.reason


def test_p04_minimal_change_span() -> None:
    """P04: вычисляется минимальный изменённый диапазон, а не весь абзац."""
    from pdfbench.correction.service import minimal_change_span

    prefix, middle, suffix = minimal_change_span(
        "рост зерна при 500 °C",
        "рост зерна при 550 °C",
    )
    assert prefix.endswith("5")
    assert middle == "5"
    assert suffix == "0 °C"


def test_p04_confirms_only_changed_fragment() -> None:
    """P04: неизменённое начало абзаца не подтверждает правку в конце."""
    from pdfbench.correction.service import _textlayer_confirms

    old = "Начало абзаца остаётся неизменным и длинным, а в конце слово тест."
    new = "Начало абзаца остаётся неизменным и длинным, а в конце слово текст."
    blob = old  # текстовый слой ещё содержит старый вариант

    # Первые 40 символов нового текста совпадают с текстовым слоем — именно
    # на этой проверке старое поведение давало ложное подтверждение.
    assert new[:40] in blob
    assert _textlayer_confirms(old, new, blob) is False

    # Текстовый слой содержит именно исправленный фрагмент — подтверждение есть.
    assert _textlayer_confirms(old, new, new) is True
    # Без текстового слоя подтвердить нечем.
    assert _textlayer_confirms(old, new, "") is None


def test_p04_hyphen_not_confirmed_without_hyphen() -> None:
    """P04: вставку значимого дефиса нельзя подтвердить текстом без дефиса."""
    from pdfbench.correction.service import _textlayer_confirms

    old = "научный обзор"
    new = "науч-ный обзор"
    assert _textlayer_confirms(old, new, "научный обзор") is False
    assert _textlayer_confirms(old, new, "науч-ный обзор") is True


def test_p05_accent_removal_rejected_when_pdf_confirms_original() -> None:
    """P05: снятие ударения («ви́дение» → «видение») отклоняется, если PDF
    подтверждает исходное написание."""
    from pdfbench.correction.service import _textlayer_confirms

    old = "ви́дение"
    new = "видение"
    # В текстовом слое стоит исходное написание с ударением — снятие не подтверждено.
    assert _textlayer_confirms(old, new, "речь идёт про ви́дение") is False
    verdict = validate_correction(
        block_text="речь идёт про ви́дение",
        correction=_correction("ви́дение", "видение", category="ocr_typo"),
        max_change_ratio=1.0,
        auto_categories={"missing_space"},
        textlayer_confirms=False,
    )
    assert not verdict.ok
