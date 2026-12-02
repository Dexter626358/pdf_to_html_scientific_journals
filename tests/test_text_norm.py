from pdfbench.text_norm import normalize_text, tokenize


def test_hyphenation_and_quotes() -> None:
    raw = "матема-\nтика «важнее» – да"
    out = normalize_text(raw)
    assert "математика" in out
    assert "«" not in out
    assert "–" not in out
    assert '"' in out or "важнее" in out


def test_tokenize() -> None:
    toks = tokenize("Alpha, beta-\ngamma!")
    assert "alpha" in toks
    assert "betagamma" in toks or "beta" in toks
