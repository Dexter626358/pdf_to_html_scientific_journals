from pdfbench.labels import ENGINE_TITLE, engine_label


def test_engine_label_known() -> None:
    assert engine_label("docling") == "Docling"
    assert engine_label("textlayer") == "текстовый слой"


def test_engine_label_unknown_passthrough() -> None:
    assert engine_label("custom_engine") == "custom_engine"
    assert engine_label("marker") == "marker"


def test_engine_title_keys() -> None:
    assert set(ENGINE_TITLE) == {"docling", "textlayer"}
