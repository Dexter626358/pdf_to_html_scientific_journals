"""P08: manifest.json — отпечатки, reuse, reheal и redaction секретов."""

from __future__ import annotations

import json
from pathlib import Path

from pdfbench.engines.docling_engine import DoclingEngine
from pdfbench.manifest import (
    MANIFEST_NAME,
    STAGE_CONVERT,
    STAGE_POSTPROCESS,
    build_manifest_after_local,
    code_fingerprint,
    config_snapshot,
    decide_local_reuse,
    expected_postprocess_fingerprint,
    load_manifest,
    postprocess_code_files,
    raw_provenance_ok,
    sanitize_url,
    sha256_file,
    update_manifest_after_correct,
    write_manifest,
)
from pdfbench.runner import already_ok, run_engines


def _minimal_pdf(path: Path, marker: bytes = b"v1") -> Path:
    """Крошечный PDF с уникальным маркером в теле."""
    path.write_bytes(
        b"%PDF-1.1\n1 0 obj<<>>endobj\n"
        + marker
        + b"\ntrailer<<>>\n%%EOF\n"
    )
    return path


def _write_stage_artifacts(out_dir: Path, *, raw: str = "{}", cleaned: str = "{}") -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "raw.docling.json").write_text(raw, encoding="utf-8")
    (out_dir / "cleaned.json").write_text(cleaned, encoding="utf-8")
    (out_dir / "result.json").write_text(cleaned, encoding="utf-8")
    (out_dir / "result.md").write_text("# ok\n", encoding="utf-8")
    (out_dir / "result.html").write_text("<p>ok</p>", encoding="utf-8")
    (out_dir / "changes.jsonl").write_text(
        '{"stage":"postprocess","decision":"applied"}\n', encoding="utf-8"
    )


def _seed_ok_run(
    tmp_path: Path,
    *,
    pdf_marker: bytes = b"pdf-a",
    cleanup_text: bool = True,
    docling_version: str = "test-1.0",
    stem: str = "doc",
) -> tuple[Path, Path, dict]:
    pdf = _minimal_pdf(tmp_path / f"{stem}.pdf", pdf_marker)
    out_dir = tmp_path / "out" / "docling" / stem
    _write_stage_artifacts(out_dir, raw='{"raw":1}', cleaned='{"cleaned":1}')
    (out_dir / "meta.json").write_text(
        json.dumps({"status": "ok", "files": {}}), encoding="utf-8"
    )
    config = {
        "device": "cpu",
        "_docling_version": docling_version,
        "docling": {
            "do_ocr": False,
            "cleanup_text": cleanup_text,
            "do_table_structure": True,
            "do_formula_enrichment": True,
            "generate_picture_images": False,
        },
        "correction": {
            "enabled": False,
            "model": "openai/gpt-oss-120b",
            "api_key": "SECRET-SHOULD-NOT-APPEAR",
            "api_key_env": "CLOUD_RU_API_KEY",
            "base_url": "https://user:pass@example.com/v1?access_token=leak#frag",
        },
        "paths": {
            "input_dir": str(tmp_path),
            "output_dir": str(tmp_path / "out"),
        },
    }
    manifest = build_manifest_after_local(
        out_dir=out_dir,
        pdf_path=pdf,
        config=config,
        device="cpu",
        engine_version=docling_version,
    )
    write_manifest(out_dir, manifest)
    return pdf, out_dir, config


def test_sanitize_url_strips_userinfo_query_fragment() -> None:
    assert (
        sanitize_url("https://user:pass@example.com:8443/v1/path?access_token=x#y")
        == "https://example.com:8443/v1/path"
    )


def test_config_snapshot_redacts_secrets() -> None:
    snap = config_snapshot(
        {
            "docling": {"cleanup_text": True, "api_key": "x"},
            "correction": {
                "model": "m",
                "api_key": "SECRET",
                "base_url": "https://user:pass@example.com/v1?api_key=leak#frag",
                "token": "t",
            },
        }
    )
    blob = json.dumps(snap)
    assert "SECRET" not in blob
    assert "leak" not in blob
    assert "user:pass" not in blob
    assert "frag" not in blob
    assert "api_key" not in snap["correction"]
    assert "token" not in snap["correction"]
    assert snap["correction"]["model"] == "m"
    assert snap["correction"]["base_url"] == "https://example.com/v1"
    assert snap["redacted"] is True
    assert snap["sha256"]


def test_reuse_when_fingerprints_match(tmp_path: Path) -> None:
    pdf, out_dir, config = _seed_ok_run(tmp_path)
    decision = decide_local_reuse(out_dir, pdf, config)
    assert decision.can_skip_local
    assert decision.reason == "fingerprints_match"
    assert already_ok(out_dir, pdf_path=pdf, config=config)


def test_pdf_change_forces_convert(tmp_path: Path) -> None:
    pdf, out_dir, config = _seed_ok_run(tmp_path, pdf_marker=b"pdf-a")
    other = _minimal_pdf(tmp_path / "other.pdf", b"pdf-b")
    decision = decide_local_reuse(out_dir, other, config)
    assert not decision.reuse_convert
    assert decision.rebuild_from == STAGE_CONVERT
    assert decision.reason == "pdf_sha_mismatch"
    assert not already_ok(out_dir, pdf_path=other, config=config)


def test_docling_version_change_forces_convert(tmp_path: Path) -> None:
    pdf, out_dir, config = _seed_ok_run(tmp_path, docling_version="1.0.0")
    changed = dict(config)
    changed["_docling_version"] = "9.9.9"
    decision = decide_local_reuse(out_dir, pdf, changed)
    assert not decision.reuse_convert
    assert decision.rebuild_from == STAGE_CONVERT
    assert decision.reason == "convert_fingerprint_mismatch"


def test_postprocess_rule_change_rebuilds_from_postprocess(tmp_path: Path) -> None:
    pdf, out_dir, config = _seed_ok_run(tmp_path, cleanup_text=True)
    changed = dict(config)
    changed["docling"] = dict(config["docling"])
    changed["docling"]["cleanup_text"] = False
    decision = decide_local_reuse(out_dir, pdf, changed)
    assert decision.reuse_convert is True
    assert decision.reuse_postprocess is False
    assert decision.rebuild_from == STAGE_POSTPROCESS
    assert decision.reason == "postprocess_fingerprint_mismatch"
    assert not already_ok(out_dir, pdf_path=pdf, config=changed)


def test_missing_artifact_forces_rebuild(tmp_path: Path) -> None:
    pdf, out_dir, config = _seed_ok_run(tmp_path)
    (out_dir / "cleaned.json").unlink()
    decision = decide_local_reuse(out_dir, pdf, config)
    assert decision.reuse_convert is True
    assert not decision.reuse_postprocess
    assert decision.reason == "postprocess_artifact_missing_or_changed"


def test_legacy_without_manifest_forbidden(tmp_path: Path) -> None:
    pdf = _minimal_pdf(tmp_path / "doc.pdf")
    out_dir = tmp_path / "legacy"
    _write_stage_artifacts(out_dir)
    (out_dir / "meta.json").write_text(
        json.dumps({"status": "ok"}), encoding="utf-8"
    )
    decision = decide_local_reuse(out_dir, pdf, {"docling": {}})
    assert decision.reason == "forbidden_missing_manifest"
    assert decision.rebuild_from == STAGE_CONVERT
    assert not already_ok(out_dir, pdf_path=pdf, config={"docling": {}})


def test_changes_jsonl_mutation_does_not_invalidate_reuse(tmp_path: Path) -> None:
    pdf, out_dir, config = _seed_ok_run(tmp_path)
    changes = out_dir / "changes.jsonl"
    changes.write_text(
        changes.read_text(encoding="utf-8")
        + '{"stage":"correction","decision":"applied"}\n',
        encoding="utf-8",
    )
    decision = decide_local_reuse(out_dir, pdf, config)
    assert decision.can_skip_local


def test_artifact_content_change_detected(tmp_path: Path) -> None:
    pdf, out_dir, config = _seed_ok_run(tmp_path)
    (out_dir / "result.json").write_text('{"tampered":true}', encoding="utf-8")
    decision = decide_local_reuse(out_dir, pdf, config)
    assert not decision.can_skip_local
    assert decision.reason == "postprocess_artifact_missing_or_changed"


def test_postprocess_code_files_include_processing_package() -> None:
    files = postprocess_code_files()
    assert "engines/docling_postprocess.py" in files
    assert "processing/text_rules.py" in files
    assert "processing/formulas.py" in files
    assert "processing/pipeline.py" in files


def test_processing_rule_change_without_facade_changes_fingerprint(
    tmp_path: Path, monkeypatch
) -> None:
    """Смена processing/text_rules.py меняет отпечаток без правки фасада (P09)."""
    import pdfbench.manifest as manifest_mod

    root = tmp_path / "pkg"
    (root / "engines").mkdir(parents=True)
    (root / "processing").mkdir()
    (root / "engines" / "docling_postprocess.py").write_text("facade-v1\n", encoding="utf-8")
    (root / "engines" / "docling_engine.py").write_text("engine-v1\n", encoding="utf-8")
    rules = root / "processing" / "text_rules.py"
    rules.write_text("rules-v1\n", encoding="utf-8")
    (root / "processing" / "formulas.py").write_text("formulas-v1\n", encoding="utf-8")

    monkeypatch.setattr(manifest_mod, "_package_root", lambda: root)

    before = code_fingerprint(postprocess_code_files())
    rules.write_text("rules-v2\n", encoding="utf-8")
    after = code_fingerprint(postprocess_code_files())
    assert before != after

    # Фасад не меняли — отличие только из processing/*.
    facade_sha = sha256_file(root / "engines" / "docling_postprocess.py")
    assert facade_sha == sha256_file(root / "engines" / "docling_postprocess.py")



def test_build_manifest_records_stages_and_pdf_sha(tmp_path: Path) -> None:
    pdf, out_dir, config = _seed_ok_run(tmp_path)
    data = load_manifest(out_dir)
    assert data is not None
    assert data["schema_version"] == 1
    assert data["input"]["sha256"] == sha256_file(pdf)
    assert data["artifacts"]["raw.docling.json"]["input_sha256"] == sha256_file(pdf)
    assert data["stages"][STAGE_CONVERT]["status"] == "done"
    assert data["stages"][STAGE_POSTPROCESS]["fingerprint"]
    assert "raw.docling.json" in data["artifacts"]
    assert (out_dir / MANIFEST_NAME).is_file()
    raw_sha = data["artifacts"]["raw.docling.json"]["sha256"]
    assert data["stages"][STAGE_POSTPROCESS]["fingerprint"] == (
        expected_postprocess_fingerprint(
            pdf_sha256=data["input"]["sha256"],
            raw_sha256=raw_sha,
            config=config,
        )
    )


def test_run_engines_reheals_without_convert(tmp_path: Path, monkeypatch) -> None:
    """Смена правила → rebuild_from_raw; конвертер не вызывается, raw неизменен."""
    from docling_core.types.doc import DocItemLabel, DoclingDocument

    import pdfbench.runner as runner_mod

    pdf, out_dir, config = _seed_ok_run(tmp_path, stem="sample", cleanup_text=True)
    doc = DoclingDocument(name="sample")
    doc.add_text(label=DocItemLabel.TEXT, text="Встатье об этом сказано подробно.")
    raw_path = out_dir / "raw.docling.json"
    raw_path.write_text(
        json.dumps(doc.export_to_dict(), ensure_ascii=False), encoding="utf-8"
    )
    write_manifest(
        out_dir,
        build_manifest_after_local(
            out_dir=out_dir,
            pdf_path=pdf,
            config=config,
            device="cpu",
            engine_version=str(config["_docling_version"]),
        ),
    )
    raw_before = sha256_file(raw_path)

    changed = dict(config)
    changed["docling"] = dict(config["docling"])
    changed["docling"]["cleanup_text"] = False

    convert_calls: list[str] = []

    class _BoomConverter:
        def convert(self, path: str) -> None:
            convert_calls.append(path)
            raise AssertionError("convert не должен вызываться при reheal")

    def _factory(_cfg: dict) -> DoclingEngine:
        eng = DoclingEngine(_cfg)
        eng._converter = _BoomConverter()  # type: ignore[assignment]
        eng._loaded = True
        return eng

    monkeypatch.setattr(runner_mod, "get_engine_factory", lambda _name: _factory)

    results = run_engines([pdf], ["docling"], changed, force=False, workers=1)
    assert len(results) == 1
    _name, _pdf, res = results[0]
    assert res.status == "ok"
    assert convert_calls == []
    assert sha256_file(raw_path) == raw_before
    cleaned = json.loads((out_dir / "cleaned.json").read_text(encoding="utf-8"))
    assert "Встатье" in json.dumps(cleaned, ensure_ascii=False)


def test_same_name_pdf_replacement_blocks_run_correction(tmp_path: Path) -> None:
    """После подмены PDF correct не зовёт провайдера и не пишет артефакты."""
    from pdfbench.correction.service import run_correction

    pdf, out_dir, config = _seed_ok_run(tmp_path, pdf_marker=b"original")
    (out_dir / "result.json").write_text(
        json.dumps(
            {
                "schema_name": "DoclingDocument",
                "version": "1.0.0",
                "name": "doc",
                "texts": [
                    {
                        "self_ref": "#/texts/0",
                        "label": "text",
                        "text": "Встатье рассматривается будущее",
                        "orig": "Встатье рассматривается будущее",
                    }
                ],
                "body": {"self_ref": "#/body", "children": [{"$ref": "#/texts/0"}]},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    # Обновим recorded sha result.json, чтобы до подмены PDF всё сходилось.
    write_manifest(
        out_dir,
        build_manifest_after_local(
            out_dir=out_dir,
            pdf_path=pdf,
            config=config,
            engine_version=str(config["_docling_version"]),
        ),
    )

    calls: list[str] = []

    class _SpyProvider:
        def complete(self, *args, **kwargs):  # noqa: ANN002, ANN003
            calls.append("called")
            raise AssertionError("provider не должен вызываться")

    before_files = {
        "corrections.json": (out_dir / "corrections.json").exists(),
        "correction-review.md": (out_dir / "correction-review.md").exists(),
        "result.corrected.json": (out_dir / "result.corrected.json").exists(),
    }

    _minimal_pdf(pdf, b"replaced-content")
    ok, reason = raw_provenance_ok(out_dir, pdf)
    assert not ok
    assert reason == "pdf_sha_mismatch"

    try:
        run_correction(
            out_dir,
            config,
            apply=False,
            provider=_SpyProvider(),  # type: ignore[arg-type]
            pdf_path=pdf,
        )
        assert False, "ожидали отказ run_correction"
    except ValueError as exc:
        assert "pdf_sha_mismatch" in str(exc)

    assert calls == []
    assert (out_dir / "corrections.json").exists() == before_files["corrections.json"]
    assert (
        out_dir / "correction-review.md"
    ).exists() == before_files["correction-review.md"]
    assert (
        out_dir / "result.corrected.json"
    ).exists() == before_files["result.corrected.json"]
    assert update_manifest_after_correct(out_dir, pdf, config) is None


def test_correct_keeps_stale_postprocess_artifact_hashes(tmp_path: Path) -> None:
    """Ручная порча result.md остаётся устаревшей после update_manifest_after_correct."""
    pdf, out_dir, config = _seed_ok_run(tmp_path)
    recorded_md = load_manifest(out_dir)["artifacts"]["result.md"]["sha256"]
    (out_dir / "result.md").write_text("# tampered\n", encoding="utf-8")
    assert sha256_file(out_dir / "result.md") != recorded_md

    decision = decide_local_reuse(out_dir, pdf, config)
    assert not decision.can_skip_local

    from pdfbench.manifest import correct_provenance_ok

    ok2, _reason2 = correct_provenance_ok(out_dir, pdf)
    # cleaned/result.json не трогали — входы correct ещё ок,
    # но result.md не должен «исцелиться» записью correct.
    assert ok2 is True

    (out_dir / "result.corrected.json").write_text('{"ok":true}', encoding="utf-8")
    path = update_manifest_after_correct(out_dir, pdf, config, status="done")
    assert path is not None
    after = load_manifest(out_dir)
    assert after["artifacts"]["result.md"]["sha256"] == recorded_md
    assert after["artifacts"]["result.md"]["sha256"] != sha256_file(
        out_dir / "result.md"
    )
    assert "result.corrected.json" in after["artifacts"]
