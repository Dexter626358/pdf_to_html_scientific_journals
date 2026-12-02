"""P08: ``manifest.json`` — отпечатки входов и статусы этапов convert/postprocess/correct."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1
MANIFEST_NAME = "manifest.json"

STAGE_CONVERT = "convert"
STAGE_POSTPROCESS = "postprocess"
STAGE_CORRECT = "correct"

# Артефакты, обязательные для reuse этапа (changes.jsonl намеренно исключён — его
# дополняет correct, см. ответ Codex на Q08).
CONVERT_ARTIFACTS = ("raw.docling.json",)
POSTPROCESS_ARTIFACTS = (
    "cleaned.json",
    "result.json",
    "result.md",
    "result.html",
)
CORRECT_ARTIFACTS = (
    "result.corrected.json",
    "result.corrected.md",
    "result.corrected.html",
)

# Allowlist ключей config, влияющих на результат (без секретов / .env).
_DOCLING_PIPELINE_KEYS = (
    "do_ocr",
    "do_table_structure",
    "do_formula_enrichment",
    "generate_picture_images",
    "images_scale",
)
_DOCLING_POSTPROCESS_KEYS = (
    "filter_chart_text",
    "promote_meta_identifiers",
    "cleanup_text",
    "recover_broken_formulas",
    "verify_formulas",
    "unglue_dropcaps_geometric",
    "dropcap_size_ratio",
    "dropcap_gap_ratio",
    "extract_inline_artifacts",
    "merge_broken_paragraphs",
    "footnotes_to_end",
    "rename_images",
    "image_file_pattern",
    "number_images_in_text",
    "image_text_placeholder",
    "html_fragment",
    "html_captions_only",
    "bold_figure_captions",
    "generate_picture_images",
    "images_scale",
    "check_tables",
)
_CORRECTION_SAFE_KEYS = (
    "enabled",
    "pipeline_apply",
    "provider",
    "base_url",
    "model",
    "temperature",
    "context_window_tokens",
    "max_completion_tokens",
    "context_paragraphs",
    "suspicious_only",
    "max_change_ratio",
    "protect_numbers",
    "protect_doi",
    "protect_references",
    "protect_emails",
    "cache",
)

_SECRET_KEY_RE = re.compile(
    r"(?i)(api[_-]?key|token|password|secret|authorization|bearer|credential)"
)

_POSTPROCESS_ENGINE_FILES = (
    "engines/docling_postprocess.py",
    "engines/docling_engine.py",
)
_CORRECT_CODE_FILES = (
    "correction/service.py",
    "correction/validators.py",
    "correction/prompts.py",
    "correction/detector.py",
)


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json(obj: Any) -> str:
    """Стабильный JSON для отпечатков (sort_keys, без лишних пробелов)."""
    return json.dumps(
        obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    )


def sha256_canonical(obj: Any) -> str:
    return sha256_bytes(canonical_json(obj).encode("utf-8"))


def sanitize_url(url: str) -> str:
    """Оставить scheme/host/port/path; убрать userinfo, query и fragment."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return urlunsplit((parts.scheme, host, parts.path, "", ""))


def redact_value(key: str, value: Any) -> Any:
    if _SECRET_KEY_RE.search(key):
        return "***"
    if isinstance(value, str) and key == "base_url":
        return sanitize_url(value)
    if isinstance(value, str) and ("://" in value or "@" in value or "?" in value):
        # Любые прочие URL-подобные значения — только безопасная часть.
        if "://" in value:
            return sanitize_url(value)
        return "***"
    if isinstance(value, dict):
        return {k: redact_value(str(k), v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_value(key, item) for item in value]
    return value


def _pick(src: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in keys:
        if key in src:
            out[key] = redact_value(key, src[key])
    return out


def config_snapshot(config: dict[str, Any]) -> dict[str, Any]:
    """Разрешённые поля конфигурации без секретов и значений из .env."""
    docling = dict(config.get("docling") or {})
    correction = dict(config.get("correction") or {})
    paths = dict(config.get("paths") or {})
    snapshot = {
        "docling": {
            **_pick(docling, _DOCLING_PIPELINE_KEYS),
            **_pick(docling, _DOCLING_POSTPROCESS_KEYS),
        },
        "correction": _pick(correction, _CORRECTION_SAFE_KEYS),
        "device": config.get("device"),
        "timeout_seconds": config.get("timeout_seconds"),
        "paths": {
            k: paths[k] for k in ("input_dir", "output_dir") if k in paths
        },
    }
    return {
        "redacted": True,
        "sha256": sha256_canonical(snapshot),
        **snapshot,
    }


def _package_root() -> Path:
    return Path(__file__).resolve().parent


def postprocess_code_files() -> tuple[str, ...]:
    """Файлы, влияющие на postprocess (включая pdfbench/processing/*)."""
    proc = _package_root() / "processing"
    processing_files = tuple(
        f"processing/{path.name}"
        for path in sorted(proc.glob("*.py"))
        if path.is_file()
    )
    return _POSTPROCESS_ENGINE_FILES + processing_files


def code_fingerprint(relative_files: tuple[str, ...]) -> str:
    root = _package_root()
    parts: list[dict[str, str]] = []
    for rel in relative_files:
        path = root / rel
        if path.is_file():
            parts.append({"file": rel, "sha256": sha256_file(path)})
        else:
            parts.append({"file": rel, "sha256": "missing"})
    return sha256_canonical(parts)


def stage_fingerprint(payload: dict[str, Any]) -> str:
    return sha256_canonical(payload)


def manifest_path(out_dir: Path) -> Path:
    return Path(out_dir) / MANIFEST_NAME


def load_manifest(out_dir: Path) -> dict[str, Any] | None:
    path = manifest_path(out_dir)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.warning("Не удалось прочитать %s", path)
        return None
    if not isinstance(data, dict):
        return None
    return data


def write_manifest(out_dir: Path, manifest: dict[str, Any]) -> Path:
    path = manifest_path(out_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    payload = dict(manifest)
    payload["schema_version"] = SCHEMA_VERSION
    payload["updated_at"] = _now()
    if "created_at" not in payload:
        payload["created_at"] = payload["updated_at"]
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)
    return path


def describe_input(pdf_path: Path) -> dict[str, Any]:
    pdf_path = Path(pdf_path)
    stat = pdf_path.stat()
    return {
        "path": str(pdf_path.resolve()),
        "sha256": sha256_file(pdf_path),
        "size_bytes": stat.st_size,
        "mtime": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
        .astimezone()
        .isoformat(timespec="seconds"),
    }


def _pkg_version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:
        return "unknown"


def current_docling_version(config: dict[str, Any] | None = None) -> str:
    """Текущая версия Docling; для тестов — ``config['_docling_version']``."""
    if config is not None and "_docling_version" in config:
        return str(config["_docling_version"])
    return _pkg_version("docling")


def environment_info(
    device: str | None = None, *, docling_version: str | None = None
) -> dict[str, Any]:
    from pdfbench import __version__ as pdfbench_version

    return {
        "python": (
            f"{sys.version_info.major}."
            f"{sys.version_info.minor}."
            f"{sys.version_info.micro}"
        ),
        "pdfbench_version": pdfbench_version,
        "docling_version": docling_version or _pkg_version("docling"),
        "device": device,
    }


def artifact_entry(
    out_dir: Path,
    name: str,
    *,
    produced_by: str,
    note: str | None = None,
    input_sha256: str | None = None,
) -> dict[str, Any] | None:
    path = Path(out_dir) / name
    if not path.is_file():
        return None
    entry: dict[str, Any] = {
        "path": name,
        "sha256": sha256_file(path),
        "produced_by": produced_by,
    }
    if note:
        entry["note"] = note
    if input_sha256 is not None:
        entry["input_sha256"] = input_sha256
    return entry


def collect_artifacts(
    out_dir: Path, *, input_sha256: str | None = None
) -> dict[str, Any]:
    mapping = [
        ("raw.docling.json", STAGE_CONVERT, None),
        ("cleaned.json", STAGE_POSTPROCESS, None),
        (
            "result.json",
            STAGE_POSTPROCESS,
            "alias представления cleaned для report/align",
        ),
        ("result.md", STAGE_POSTPROCESS, None),
        ("result.html", STAGE_POSTPROCESS, None),
        ("result.corrected.json", STAGE_CORRECT, None),
        ("result.corrected.md", STAGE_CORRECT, None),
        ("result.corrected.html", STAGE_CORRECT, None),
        (
            "changes.jsonl",
            "shared",
            "append-only; не участвует в reuse по хешу этапа",
        ),
    ]
    artifacts: dict[str, Any] = {}
    for name, produced_by, note in mapping:
        bound = input_sha256 if name == "raw.docling.json" else None
        entry = artifact_entry(
            out_dir,
            name,
            produced_by=produced_by,
            note=note,
            input_sha256=bound,
        )
        if entry is not None:
            artifacts[name] = entry
    return artifacts


def expected_convert_fingerprint(
    *,
    pdf_sha256: str,
    config: dict[str, Any],
    docling_version: str | None = None,
) -> str:
    docling = dict(config.get("docling") or {})
    ver = docling_version if docling_version is not None else current_docling_version(config)
    return stage_fingerprint(
        {
            "stage": STAGE_CONVERT,
            "version": f"docling:{ver}",
            "input_digests": {"pdf_sha256": pdf_sha256},
            "config_slice": _pick(docling, _DOCLING_PIPELINE_KEYS),
            "code_fingerprint": None,
        }
    )


def expected_postprocess_fingerprint(
    *,
    pdf_sha256: str,
    raw_sha256: str,
    config: dict[str, Any],
) -> str:
    docling = dict(config.get("docling") or {})
    return stage_fingerprint(
        {
            "stage": STAGE_POSTPROCESS,
            "version": f"pdfbench-postprocess:{code_fingerprint(postprocess_code_files())}",
            "input_digests": {
                "pdf_sha256": pdf_sha256,
                "raw_sha256": raw_sha256,
            },
            "config_slice": _pick(docling, _DOCLING_POSTPROCESS_KEYS),
            "code_fingerprint": code_fingerprint(postprocess_code_files()),
        }
    )


def expected_correct_fingerprint(
    *,
    pdf_sha256: str,
    cleaned_sha256: str,
    config: dict[str, Any],
) -> str:
    correction = dict(config.get("correction") or {})
    return stage_fingerprint(
        {
            "stage": STAGE_CORRECT,
            "version": f"pdfbench-correct:{code_fingerprint(_CORRECT_CODE_FILES)}",
            "input_digests": {
                "pdf_sha256": pdf_sha256,
                "cleaned_sha256": cleaned_sha256,
            },
            "config_slice": _pick(correction, _CORRECTION_SAFE_KEYS),
            "code_fingerprint": code_fingerprint(_CORRECT_CODE_FILES),
        }
    )


def _artifacts_present_and_match(
    out_dir: Path,
    manifest: dict[str, Any],
    names: tuple[str, ...],
) -> bool:
    recorded = manifest.get("artifacts") or {}
    for name in names:
        path = Path(out_dir) / name
        if not path.is_file():
            return False
        meta = recorded.get(name) or {}
        expected = meta.get("sha256")
        if not expected or sha256_file(path) != expected:
            return False
    return True


def raw_provenance_ok(
    out_dir: Path,
    pdf_path: Path,
    manifest: dict[str, Any] | None = None,
) -> tuple[bool, str]:
    """Сырой снимок обязан быть связан с текущим PDF; result.json сырьём не считается."""
    out_dir = Path(out_dir)
    pdf_path = Path(pdf_path)
    raw_path = out_dir / "raw.docling.json"
    if not raw_path.is_file():
        return False, "missing_raw"
    if not pdf_path.is_file():
        return False, "missing_pdf"
    manifest = manifest if manifest is not None else load_manifest(out_dir)
    if manifest is None:
        return False, "forbidden_missing_manifest"
    try:
        pdf_sha = sha256_file(pdf_path)
    except OSError as exc:
        return False, f"pdf_read_error:{exc}"
    stored_pdf = ((manifest.get("input") or {}).get("sha256")) or ""
    if stored_pdf != pdf_sha:
        return False, "pdf_sha_mismatch"
    raw_meta = (manifest.get("artifacts") or {}).get("raw.docling.json") or {}
    raw_input = raw_meta.get("input_sha256") or stored_pdf
    if raw_input != pdf_sha:
        return False, "raw_input_sha_mismatch"
    recorded_raw_sha = raw_meta.get("sha256")
    if recorded_raw_sha and recorded_raw_sha != sha256_file(raw_path):
        return False, "raw_content_changed"
    return True, "ok"


def stale_correct_stage() -> dict[str, Any]:
    return {
        "version": f"pdfbench-correct:{code_fingerprint(_CORRECT_CODE_FILES)}",
        "status": "stale",
        "fingerprint": None,
        "depends_on": [STAGE_POSTPROCESS],
        "inputs": [],
        "outputs": list(CORRECT_ARTIFACTS),
        "started_at": None,
        "finished_at": None,
        "error": None,
    }


@dataclass
class ReuseDecision:
    """Решение о переиспользовании локальных этапов (без нейрокоррекции)."""

    reuse_convert: bool = False
    reuse_postprocess: bool = False
    reason: str = ""
    rebuild_from: str | None = STAGE_CONVERT
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def can_skip_local(self) -> bool:
        return self.reuse_convert and self.reuse_postprocess


def decide_local_reuse(
    out_dir: Path,
    pdf_path: Path,
    config: dict[str, Any],
    *,
    docling_version: str | None = None,
) -> ReuseDecision:
    """Проверить, можно ли пропустить convert/postprocess.

    Без ``manifest.json`` или без связи raw↔PDF — всегда convert заново.
    Версия Docling сравнивается с *текущей*, не с сохранённой в manifest.
    ``changes.jsonl`` не используется как критерий reuse.
    """
    out_dir = Path(out_dir)
    pdf_path = Path(pdf_path)
    if not pdf_path.is_file():
        return ReuseDecision(reason="missing_pdf", rebuild_from=STAGE_CONVERT)

    manifest = load_manifest(out_dir)
    if manifest is None:
        return ReuseDecision(
            reason="forbidden_missing_manifest",
            rebuild_from=STAGE_CONVERT,
        )

    ok_prov, prov_reason = raw_provenance_ok(out_dir, pdf_path, manifest)
    if not ok_prov:
        return ReuseDecision(
            reason=prov_reason,
            rebuild_from=STAGE_CONVERT,
        )

    pdf_sha = sha256_file(pdf_path)
    stages = manifest.get("stages") or {}
    convert = stages.get(STAGE_CONVERT) or {}
    postprocess = stages.get(STAGE_POSTPROCESS) or {}

    current_ver = (
        docling_version
        if docling_version is not None
        else current_docling_version(config)
    )
    expected_convert = expected_convert_fingerprint(
        pdf_sha256=pdf_sha,
        config=config,
        docling_version=current_ver,
    )
    convert_ok = (
        convert.get("status") == "done"
        and convert.get("fingerprint") == expected_convert
        and _artifacts_present_and_match(out_dir, manifest, CONVERT_ARTIFACTS)
    )
    if not convert_ok:
        why = "convert_fingerprint_mismatch"
        if convert.get("status") != "done":
            why = "convert_not_done"
        elif not _artifacts_present_and_match(out_dir, manifest, CONVERT_ARTIFACTS):
            why = "convert_artifact_missing_or_changed"
        return ReuseDecision(
            reason=why,
            rebuild_from=STAGE_CONVERT,
            details={
                "expected": expected_convert,
                "stored": convert.get("fingerprint"),
                "docling_version": current_ver,
            },
        )

    raw_meta = (manifest.get("artifacts") or {}).get("raw.docling.json") or {}
    raw_sha = raw_meta.get("sha256") or sha256_file(out_dir / "raw.docling.json")
    expected_post = expected_postprocess_fingerprint(
        pdf_sha256=pdf_sha,
        raw_sha256=raw_sha,
        config=config,
    )
    post_ok = (
        postprocess.get("status") == "done"
        and postprocess.get("fingerprint") == expected_post
        and _artifacts_present_and_match(out_dir, manifest, POSTPROCESS_ARTIFACTS)
    )
    if not post_ok:
        why = "postprocess_fingerprint_mismatch"
        if postprocess.get("status") != "done":
            why = "postprocess_not_done"
        elif not _artifacts_present_and_match(out_dir, manifest, POSTPROCESS_ARTIFACTS):
            why = "postprocess_artifact_missing_or_changed"
        return ReuseDecision(
            reuse_convert=True,
            reuse_postprocess=False,
            reason=why,
            rebuild_from=STAGE_POSTPROCESS,
            details={"expected": expected_post, "stored": postprocess.get("fingerprint")},
        )

    return ReuseDecision(
        reuse_convert=True,
        reuse_postprocess=True,
        reason="fingerprints_match",
        rebuild_from=None,
    )


def _invalidate_correct_if_needed(
    previous: dict[str, Any] | None,
    input_sha256: str,
) -> dict[str, Any]:
    if previous is None:
        return stale_correct_stage()
    prev_sha = ((previous.get("input") or {}).get("sha256")) or ""
    prev_correct = (previous.get("stages") or {}).get(STAGE_CORRECT) or {}
    if prev_sha != input_sha256:
        return stale_correct_stage()
    if prev_correct.get("status") == "done":
        # postprocess пересобран — cleaned мог измениться; correct устарел.
        return stale_correct_stage()
    return prev_correct if prev_correct else stale_correct_stage()


def build_manifest_after_local(
    *,
    out_dir: Path,
    pdf_path: Path,
    config: dict[str, Any],
    device: str | None = None,
    engine_version: str | None = None,
    convert_status: str = "done",
    postprocess_status: str = "done",
    previous: dict[str, Any] | None = None,
    preserve_convert: bool = False,
) -> dict[str, Any]:
    """Собрать manifest после convert+postprocess или только postprocess."""
    out_dir = Path(out_dir)
    pdf_path = Path(pdf_path)
    input_info = describe_input(pdf_path)
    snap = config_snapshot(config)
    ver = engine_version or current_docling_version(config)
    env = environment_info(device=device, docling_version=ver)

    raw_sha = sha256_file(out_dir / "raw.docling.json")
    convert_fp = expected_convert_fingerprint(
        pdf_sha256=input_info["sha256"],
        config=config,
        docling_version=ver,
    )
    post_fp = expected_postprocess_fingerprint(
        pdf_sha256=input_info["sha256"],
        raw_sha256=raw_sha,
        config=config,
    )
    now = _now()
    correct_stage = _invalidate_correct_if_needed(previous, input_info["sha256"])

    if (
        preserve_convert
        and previous is not None
        and ((previous.get("input") or {}).get("sha256")) == input_info["sha256"]
    ):
        convert_stage = dict((previous.get("stages") or {}).get(STAGE_CONVERT) or {})
        if not convert_stage:
            convert_stage = {
                "version": f"docling:{ver}",
                "status": convert_status,
                "fingerprint": convert_fp,
                "depends_on": [],
                "inputs": ["input.sha256", "config_snapshot.docling.pipeline_keys"],
                "outputs": list(CONVERT_ARTIFACTS),
                "started_at": now,
                "finished_at": now,
                "error": None,
            }
    else:
        convert_stage = {
            "version": f"docling:{ver}",
            "status": convert_status,
            "fingerprint": convert_fp,
            "depends_on": [],
            "inputs": ["input.sha256", "config_snapshot.docling.pipeline_keys"],
            "outputs": list(CONVERT_ARTIFACTS),
            "started_at": now,
            "finished_at": now,
            "error": None,
        }

    artifacts = collect_artifacts(out_dir, input_sha256=input_info["sha256"])
    # Не подтверждаем corrected-артефакты чужого PDF как актуальные.
    if correct_stage.get("status") != "done":
        for name in CORRECT_ARTIFACTS:
            artifacts.pop(name, None)

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "document_id": pdf_path.stem,
        "created_at": (previous or {}).get("created_at") or now,
        "updated_at": now,
        "input": input_info,
        "environment": env,
        "config_snapshot": snap,
        "code_fingerprints": {
            "postprocess": code_fingerprint(postprocess_code_files()),
            "correct": code_fingerprint(_CORRECT_CODE_FILES),
        },
        "artifacts": artifacts,
        "stages": {
            STAGE_CONVERT: convert_stage,
            STAGE_POSTPROCESS: {
                "version": (
                    f"pdfbench-postprocess:{code_fingerprint(postprocess_code_files())}"
                ),
                "status": postprocess_status,
                "fingerprint": post_fp,
                "depends_on": [STAGE_CONVERT],
                "inputs": [
                    "artifacts.raw.docling.json.sha256",
                    "input.sha256",
                    "config_snapshot.docling.postprocess_keys",
                    "code_fingerprints.postprocess",
                ],
                "outputs": list(POSTPROCESS_ARTIFACTS),
                "started_at": now,
                "finished_at": now,
                "error": None,
            },
            STAGE_CORRECT: correct_stage,
        },
        "reuse_policy": {
            "missing_manifest": "forbidden",
            "fingerprint_mismatch": "rebuild_from_first_stale_stage",
            "partial_ok": True,
            "changes_jsonl_in_reuse": False,
        },
    }
    return manifest


def correct_provenance_ok(
    out_dir: Path,
    pdf_path: Path | None,
) -> tuple[bool, str]:
    """Проверка до запуска correct: raw↔PDF и хеши входов postprocess.

    Без ``pdf_path`` разрешено только при отсутствии manifest (юнит-тесты).
    """
    out_dir = Path(out_dir)
    manifest = load_manifest(out_dir)
    if pdf_path is None:
        if manifest is not None:
            return False, "missing_pdf_for_manifest"
        return True, "legacy_no_manifest"
    pdf_path = Path(pdf_path)
    ok, reason = raw_provenance_ok(out_dir, pdf_path, manifest)
    if not ok:
        return False, reason
    assert manifest is not None
    recorded = manifest.get("artifacts") or {}
    # Вход correct — cleaned/result постпроцесса; их sha не должны «подтянуться»
    # от другого PDF или ручной правки без пересборки.
    for name in ("cleaned.json", "result.json"):
        meta = recorded.get(name)
        path = out_dir / name
        if not meta:
            continue
        if not path.is_file():
            return False, f"missing_{name}"
        if sha256_file(path) != meta.get("sha256"):
            return False, f"{name}_sha_mismatch"
    return True, "ok"


def update_manifest_after_correct(
    out_dir: Path,
    pdf_path: Path | None,
    config: dict[str, Any],
    *,
    status: str = "done",
    error: str | None = None,
) -> Path | None:
    """Обновить только этап correct и его артефакты; sha convert/postprocess не трогать."""
    out_dir = Path(out_dir)
    previous = load_manifest(out_dir)
    if pdf_path is None or not Path(pdf_path).is_file():
        logger.info(
            "PDF неизвестен — этап correct не записываю в manifest "
            "(нужна связь с входным файлом)"
        )
        return None

    pdf_path = Path(pdf_path)
    ok_prov, reason = correct_provenance_ok(out_dir, pdf_path)
    if not ok_prov:
        logger.warning(
            "correct: provenance не подтверждён (%s) — manifest не обновляю",
            reason,
        )
        return None

    if previous is None:
        previous = build_manifest_after_local(
            out_dir=out_dir,
            pdf_path=pdf_path,
            config=config,
            convert_status="done",
            postprocess_status="done",
        )

    pdf_sha = sha256_file(pdf_path)
    # input оставляем как при convert/postprocess — не переписываем «под новый» PDF здесь.

    cleaned = out_dir / "cleaned.json"
    if not cleaned.is_file():
        cleaned = out_dir / "result.json"
    cleaned_sha = sha256_file(cleaned) if cleaned.is_file() else ""
    fp = expected_correct_fingerprint(
        pdf_sha256=pdf_sha,
        cleaned_sha256=cleaned_sha,
        config=config,
    )
    now = _now()
    stages = dict(previous.get("stages") or {})
    stages[STAGE_CORRECT] = {
        "version": f"pdfbench-correct:{code_fingerprint(_CORRECT_CODE_FILES)}",
        "status": status,
        "fingerprint": fp if status == "done" else None,
        "depends_on": [STAGE_POSTPROCESS],
        "inputs": [
            "artifacts.cleaned.json.sha256",
            "input.sha256",
            "config_snapshot.correction.safe_keys",
            "code_fingerprints.correct",
        ],
        "outputs": list(CORRECT_ARTIFACTS),
        "started_at": now,
        "finished_at": now,
        "error": error,
    }
    previous["stages"] = stages

    # Обновляем только артефакты этапа correct и shared changes.jsonl.
    artifacts = dict(previous.get("artifacts") or {})
    for name in CORRECT_ARTIFACTS:
        entry = artifact_entry(out_dir, name, produced_by=STAGE_CORRECT)
        if entry is not None:
            artifacts[name] = entry
        else:
            artifacts.pop(name, None)
    changes_entry = artifact_entry(
        out_dir,
        "changes.jsonl",
        produced_by="shared",
        note="append-only; не участвует в reuse по хешу этапа",
    )
    if changes_entry is not None:
        artifacts["changes.jsonl"] = changes_entry
    previous["artifacts"] = artifacts

    # config_snapshot: обновить только safe correction-поля, docling/input не трогаем.
    snap = dict(previous.get("config_snapshot") or {})
    corr_snap = config_snapshot(config).get("correction") or {}
    snap["correction"] = corr_snap
    snap["redacted"] = True
    # Пересчёт sha снимка без изменения docling-части.
    body = {k: v for k, v in snap.items() if k not in {"sha256"}}
    snap["sha256"] = sha256_canonical(body)
    previous["config_snapshot"] = snap

    fps = dict(previous.get("code_fingerprints") or {})
    fps["correct"] = code_fingerprint(_CORRECT_CODE_FILES)
    previous["code_fingerprints"] = fps
    return write_manifest(out_dir, previous)
