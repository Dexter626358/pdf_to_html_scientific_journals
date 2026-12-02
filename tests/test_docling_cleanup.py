from pathlib import Path

from pdfbench.engines.docling_postprocess import (
    _is_broken_url_join,
    _is_literature_header,
    _should_merge_paragraphs,
    bold_figure_captions_in_markdown,
    clean_text_content,
    geometry_suggests_prep_split,
    heal_url_spaces,
    is_artifact_only_text,
    is_figure_caption_text,
    join_false_spaces_lexical,
    normalize_meta_line,
    number_images_in_text,
    promote_meta_identifiers,
    rename_exported_images,
    split_inline_artifacts,
    split_meta_identifier_lines,
    strip_images_keep_captions,
    unglue_prepositions_lexical,
)


def test_clean_does_not_glue_normal_prep_space() -> None:
    assert clean_text_content("В статье") == "В статье"
    assert clean_text_content("В рамках") == "В рамках"
    assert clean_text_content("К русской") == "К русской"


def test_clean_works_na_glue_and_initial_false_spaces() -> None:
    assert "работ на теплоэнергетические" in clean_text_content(
        "поисковых работна теплоэнергетические подземные воды"
    )
    assert "аргона проводилось" in clean_text_content(
        "содержание радиогенного аргона проводилось на масс-спектрометре"
    )
    assert "основана на данных" in clean_text_content("основана на данных")
    assert clean_text_content("К ожурин А. И., Пинегина") == (
        "Кожурин А. И., Пинегина"
    )
    assert clean_text_content("О зорнина С. П. Диатомовые") == (
        "Озорнина С. П. Диатомовые"
    )
    # Настоящий предлог не склеиваем.
    assert clean_text_content("К русской философии") == "К русской философии"


def test_format_chemical_subscripts() -> None:
    assert clean_text_content("Al2O3") == "Al₂O₃"
    assert clean_text_content("SiO2") == "SiO₂"
    assert clean_text_content("Fe2O3") == "Fe₂O₃"
    assert clean_text_content("Na2O") == "Na₂O"
    assert clean_text_content("P2O5") == "P₂O₅"
    assert clean_text_content("SiO 2") == "SiO₂"
    # Не трогаем обычные числа / коды.
    assert "53.40" in clean_text_content("значение 53.40")
    assert clean_text_content("Кл-99") == "Кл-99"


def test_format_ion_charges_and_stoichiometry() -> None:
    assert clean_text_content("Co2+") == "Co²⁺"
    assert clean_text_content("Co 2+") == "Co²⁺"
    assert clean_text_content("Co₂+") == "Co²⁺"
    assert clean_text_content("Cо 2+") == "Co²⁺"  # кириллическая «о»
    assert clean_text_content("Ga3+") == "Ga³⁺"
    assert clean_text_content("Li +") == "Li⁺"
    assert "Li₀.₅Ga₂.₅O₄" in clean_text_content("шпинель Li₀.5 Ga₂.5 O₄")
    assert "Li₀.₅Ga₂.₅O₄" in clean_text_content("шпинель Li 0.5 Ga 2.5 O 4")
    assert "Li₀.₅Ga₂.₅O₄" in clean_text_content("шпинель Li0.5Ga2.5O4")
    assert "Li₀.₅Ga₂.₅O₄" in clean_text_content("шпинель Li₀,5 Ga₂,5 O₄")
    # Оксиды не превращаются в заряды.
    assert clean_text_content("Al2O3") == "Al₂O₃"


def test_heal_scientific_indices_nmr_abstract() -> None:
    src = (
        "дихалькогенидов Cr x NbSe₂ (x = 0.33, 0.5) зондов ядер 93 Nb. "
        "Анализ спектров ЯМР 93 Nb в Cr x NbSe₂. "
        "в Cr₀.33 NbSe₂ сверхструктуры 3a 0 × 3a [0]. "
        "в Cr₀.5 NbSe₂. перекрытие 4d-, 5sоболочек и 3dорбиталей хрома"
    )
    out = clean_text_content(src)
    assert "CrₓNbSe₂" in out
    assert "⁹³Nb" in out
    assert "Cr₀.₃₃NbSe₂" in out
    assert "Cr₀.₅NbSe₂" in out
    # P09/Codex: без подтверждения источником √3a₀ не подставляем.
    assert "3a₀ × 3a₀" in out
    assert "√3a₀" not in out
    assert "5s-оболочек" in out
    assert "3d-орбиталей" in out
    assert "93 Nb" not in out
    assert "Cr x NbSe" not in out


def test_strip_nmr_enrichment_garbage_and_knight_shift() -> None:
    src = (
        "Первый член K s s обусловлен контактным сверхтонким полем (СТП) H c , "
        "создаваемым на ядре валентными s-электронами и пропорционален спиновой "
        "восприимчивости Паули χs s , K H s s c B s s _ Ι ∪ , которая, в свою очередь, "
        "определяет2 ся плотностью состояний s-электронов на уровне Ферми "
        "∪ Ι s s N E _ , . 2 2 B s F . Второе слагаемое в (2) - это вклад d-электронов "
        "проводимости в сдвиг. Он появляется вследствие поляризации d-электронами "
        "внутренних s-оболочек и также пропорционален спиновой восприимчивости "
        "свободных d-электронов χs P d , : K H s d s d _ _ cp B Ι ∪ Ι"
    )
    out = clean_text_content(src)
    assert "K_s^s" in out
    assert "H_c" in out
    assert "χ_s^s" in out
    assert "определяется" in out
    assert "N_s(E_F)" in out
    assert "χ_s^d" in out
    assert "Ι" not in out
    assert "∪" not in out
    assert "K H s" not in out
    assert "определяет2" not in out
    src2 = (
        "H N E d _ , . B cp F Ι ∪ Ι ²H cp N d (E F ) (H cp - поле поляризации остова). "
        "Магнитные поля H c и H cp имеют разные знаки: H c > 0, H cp < 0. "
        "N d (E F ) >> N s (E F ), вклады K s s и K s d. "
        "K T s CW ,iso , . обусловлено. "
        "можно записать в виде: K T H T s CW s ,iso tr B Cr , . _ , . Ι ∪ , где H tr - поле."
    )
    out2 = clean_text_content(src2)
    assert out2.startswith("(H_cp")
    assert "H_cp" in out2
    assert "N_d(E_F)" in out2
    assert "N_s(E_F)" in out2
    assert "K_s^s" in out2
    assert "K_s^d" in out2
    assert "K_{s,iso}^{CW}(T)" in out2
    assert "H_tr" in out2
    assert "Ι" not in out2
    assert "∪" not in out2


def test_false_space_perpendikulyarna_and_author() -> None:
    assert "перпендикулярна исследуемой" in clean_text_content(
        "которая перпендикуляр на исследуемой плоскости"
    )
    assert "Воротынов c" in clean_text_content("А. М. В оротынов c , В. И.")
    assert "работ на теплоэнергетические" in clean_text_content(
        "поисковых работ на теплоэнергетические воды"
    )


def test_heal_formula_artifacts() -> None:
    assert "7.295" in clean_text_content("g//=[7]. 2 9 5±0.005")
    assert "7.295" in clean_text_content(
        r"g _ { / / } = [7]. 2 9 5 \pm [0]. 0 0 5"
    )
    assert "283" in clean_text_content(
        r"A = ( 2 8 3 \pm 2 ) \cdot 1 0 ^ { - 4 }"
    )
    assert "twice" not in clean_text_content(
        r"g = 2.203 & & \text {twice} \\ g = 4.621"
    )
    assert "см^{-1}" in clean_text_content("A=283±2⋅10−4ñì−1")
    assert "° СТС" in clean_text_content("на угол ± 4 °CТС, состоящая")
    assert "ε ≈ 1" in clean_text_content(
        "диэлектрической проницаемостью ⌡ ∝ 1 и поэтому"
    )
    assert "\\begin{array}" not in clean_text_content("$$\\begin{array} {$$")


def test_heal_formula_tails_and_align_ampersand() -> None:
    from pdfbench.engines.docling_postprocess import heal_formula_artifacts

    tail = (
        r"K _ { i s o } ( T ) = \frac { H _ { \text {tr} } } { \mu _ { B } } "
        r"\, \chi _ { s } ^ { \text {Cr} } ( T ) + K _ { 0 }. \quad ( 3 ) "
        r"\quad 4 d - 6 d + 2 \pi \,"
    )
    out = heal_formula_artifacts(tail)
    assert "( 3 )" in out
    assert "4 d" not in out
    assert "2 \\pi" not in out

    amp = (
        r"H & = g _ { x } \beta H S _ { x } + \\& + A S _ { z } I _ { z }"
    )
    out_amp = heal_formula_artifacts(amp)
    assert "H =" in out_amp or "H = " in out_amp
    assert "&" not in out_amp.replace("\\&", "")  # no bare &
    assert "H &" not in out_amp
    assert "\\&" not in out_amp

    nu = r"v _ { Q } = \frac { 3 e Q V _ { Z Z } } { 4 \pi I ( 2 I⁻ 1 ) h }"
    out_nu = heal_formula_artifacts(nu)
    assert "\\nu_{Q}" in out_nu
    assert "2 I - 1" in out_nu


def test_heal_audit_inline_indices_and_exponents() -> None:
    assert "10⁻⁷" in clean_text_content("μ 0 = 4π · 10 -7 .")
    assert "μ₀" in clean_text_content("μ 0 = 4π · 10 -7 .")
    assert "μ_r" in clean_text_content("максимальное значение μ r стали")
    assert "σ_в" in clean_text_content("стали (σ в = 1000-2000 МПа)")
    assert "10⁷" in clean_text_content("α ≈ 10 7 эрг/см")
    assert "см³" in clean_text_content("K₁ ≈ 2×10 4 эрг/см 3")
    assert "10⁴" in clean_text_content("K₁ ≈ 2×10 4 эрг/см 3")
    assert clean_text_content("сверхструктуры 3a₀ × 3a₀") == "сверхструктуры 3a₀ × 3a₀"
    assert "y-компоненты" in clean_text_content(
        "временного ряда игриковой компоненты"
    )
    assert "3d⁷" in clean_text_content("кобальта 3d 7 , L = 3")
    assert "Г₄" in clean_text_content("триплет Г 4 расщепляется")
    assert "T − T_C" in clean_text_content("χ(T) = C/(T⁻ T_C ) + χ₀")


def test_p01_no_dangerous_global_replacements() -> None:
    """P01: диапазоны, приборы, \\Omega, U+FFFD не портятся."""
    assert "10–15" in clean_text_content("см. с. 10–15 далее")
    assert "10-15" in clean_text_content("страницы 10-15")
    assert "10⁻¹⁵" not in clean_text_content("с. 10–15")
    # Диапазон после ≈/= не должен становиться степенью (замечание Codex).
    mass = clean_text_content("масса ≈ 10–15 кг")
    assert "10–15" in mass
    assert "10⁻¹⁵" not in mass
    mass2 = clean_text_content("масса ≈ 10-15 кг")
    assert "10-15" in mass2
    assert "10⁻¹⁵" not in mass2
    assert "XL7" in clean_text_content("MPMS SQUID XL7 magnetometer")
    assert "XL₇" not in clean_text_content("MPMS SQUID XL7 magnetometer")
    assert r"\Omega" in clean_text_content(r"R = 5 \Omega")
    junk = clean_text_content("Калий, % ± \ufffd")
    assert "± σ" not in junk
    assert "\ufffd" in junk or "±" in junk
    # Мат. контекст с множителем по-прежнему чинится.
    assert "10⁻⁷" in clean_text_content("μ₀ = 4π · 10 -7")
    assert "10⁷" in clean_text_content("α ≈ 10 7 эрг/см")


def test_p02_no_template_formula_substitution() -> None:
    """P02: мусор не заменяется готовой формулой из другой статьи."""
    from pdfbench.engines.docling_postprocess import (
        EXPECTED_ENERGY_FUNCTIONAL_W,
        classify_formula_text,
        FORMULA_STATUS_SUSPICIOUS,
    )

    garbage = r"H o m \ p a c h { p } { e } { \varphi } { HaMaHaMaHaHaCTME }"
    out = clean_text_content(garbage)
    assert "W =" not in out
    assert "HaMaHaMaHaHaCTME" in out or "p a c h" in out or "Hom" in out.replace(" ", "")
    assert classify_formula_text(garbage) == FORMULA_STATUS_SUSPICIOUS
    # Ожидаемый LaTeX живёт только как тестовый эталон, не в heal.
    assert "V_i" in EXPECTED_ENERGY_FUNCTIONAL_W

    ks = clean_text_content("можно записать в виде: где H_tr - наведенное")
    assert "K_{s,iso}^{CW}" not in ks
    assert "в виде: где H_tr" in ks

    orient = clean_text_content(
        "ориентационными соотношениями: 011 0001 Ψ β Ψ β ∈ Γ ' ||σσσ ;"
    )
    assert "parallel" not in orient
    assert "∈ Γ" in orient or "σσσ" in orient


def test_p02_formula_status_on_real_formula_item() -> None:
    """P02: suspicious пишется в meta и переживает model_dump (замечание Codex)."""
    from docling_core.types.doc import DocItemLabel, FormulaItem

    from pdfbench.engines.docling_postprocess import (
        FORMULA_STATUS_META_KEY,
        FORMULA_STATUS_SUSPICIOUS,
        cleanup_document_texts,
        get_formula_status,
    )

    garbage = r"H o m \ p a c h { p } { HaMaHaMaHaHaCTME }"
    item = FormulaItem(
        self_ref="#/texts/0",
        label=DocItemLabel.FORMULA,
        text=garbage,
        orig=garbage,
    )

    class _Doc:
        texts = [item]
        tables = []

    cleanup_document_texts(_Doc())
    assert get_formula_status(item) == FORMULA_STATUS_SUSPICIOUS
    dumped = item.model_dump()
    assert dumped.get("meta", {}).get(FORMULA_STATUS_META_KEY) == FORMULA_STATUS_SUSPICIOUS
    # исходный мусор сохранён для сверки
    assert "HaMaHaMaHaHaCTME" in (item.orig or "")
    assert "W =" not in (item.text or "")


def test_reconstruct_epr_constants_formula2() -> None:
    from pdfbench.engines.docling_postprocess import (
        is_broken_formula_text,
        reconstruct_epr_constants_latex,
    )

    assert is_broken_formula_text("")
    assert is_broken_formula_text("<!-- formula-not-decoded -->")
    assert is_broken_formula_text(r"B = [0]. \quad")
    # Слова PDF для формулы (2): (x0,y0,x1,y1,text)
    words = [
        (315, 630, 320, 640, "g"),
        (320, 635, 325, 643, "z"),
        (327, 630, 333, 640, "O"),
        (340, 630, 345, 640, "6"),
        (345, 630, 348, 640, "."),
        (348, 630, 364, 640, "927"),
        (375, 630, 380, 640, "0"),
        (380, 630, 383, 640, "."),
        (383, 630, 399, 640, "005"),
        (400, 630, 403, 640, ","),
        (405, 630, 411, 640, "A"),
        (415, 630, 420, 640, "O"),
        (428, 630, 444, 640, "229"),
        (444, 630, 447, 640, "."),
        (447, 630, 452, 640, "6"),
        (463, 630, 468, 640, "3"),
        (478, 630, 489, 640, "10"),
        (499, 630, 511, 640, "ñì"),
        (520, 630, 523, 640, ","),
        (315, 650, 320, 660, "g"),
        (320, 655, 324, 663, "x"),
        (340, 650, 346, 660, "1"),
        (346, 650, 349, 660, "."),
        (349, 650, 365, 660, "972"),
        (376, 650, 381, 660, "0"),
        (381, 650, 384, 660, "."),
        (384, 650, 400, 660, "002"),
        (401, 650, 404, 660, ","),
        (406, 650, 412, 660, "B"),
        (433, 650, 444, 660, "30"),
        (444, 650, 447, 660, "."),
        (447, 650, 452, 660, "4"),
        (462, 650, 468, 660, "1"),
        (477, 650, 487, 660, "10"),
        (497, 650, 510, 660, "ñì"),
        (525, 650, 538, 660, "(2)"),
        (359, 670, 363, 680, "g"),
        (364, 672, 368, 681, "y"),
        (373, 670, 378, 680, "O"),
        (385, 670, 391, 680, "2"),
        (391, 670, 394, 680, "."),
        (394, 670, 409, 680, "855"),
        (420, 670, 426, 680, "0"),
        (426, 670, 429, 680, "."),
        (429, 670, 445, 680, "005"),
        (446, 670, 449, 680, ","),
        (450, 670, 457, 680, "C"),
        (461, 670, 466, 680, "O"),
        (470, 670, 476, 680, "0"),
        (476, 670, 479, 680, "."),
    ]
    latex = reconstruct_epr_constants_latex(words)
    assert latex is not None
    assert "6.927" in latex
    assert "1.972" in latex
    assert "2.855" in latex
    assert "229.6" in latex
    assert "30.4" in latex
    assert r"10^{-4} \text{cm}^{-1}" in latex
    assert "g _ { z }" in latex
    assert "g _ { x }" in latex
    assert "g _ { y }" in latex
    assert "(2)" in latex
    assert "C = 0" in latex
    assert "A = (229.6" in latex
    assert "B = (30.4" in latex
    assert "\\begin{array}{l}" in latex
    # (2) на строке с B, g_y — следующей строкой.
    b_idx = latex.index("B = (30.4")
    eq_idx = latex.index("(2)")
    y_idx = latex.index("g _ { y }")
    assert b_idx < eq_idx < y_idx
    assert "\\\\" in latex[eq_idx:y_idx] or "\n" in latex[eq_idx:y_idx]


def test_heal_scientific_notation_and_latin() -> None:
    sci = clean_text_content(
        "константы: lK=0.581*10 -10 год -1 , lb-=4.962*10 -10 год -1 , 40 K=0.01167"
    )
    assert "λK=0.581×10^{-10}" in sci
    assert "год^{-1}" in sci
    assert "λβ=" in sci
    assert "⁴⁰K=" in sci
    # P01: U+FFFD больше не превращается в σ
    assert "± σ" not in clean_text_content("Калий, % ± \ufffd")
    assert "± 2σ" not in clean_text_content("Возраст ± 2\ufffd")
    en = clean_text_content(
        "S. A Sokolov a , (CKD). stretching. Thus CDD emergence"
    )
    assert "S. A. Sokolov" in en
    assert "(CKD) stretching" in en
    assert "CKD emergence" in en


def test_bibliography_continuation_merge() -> None:
    left = (
        "Озорнина С. П. Диатомовые водоросли (Bacillariophyta) "
        "древнеозерных отложений Центральной"
    )
    right = (
        "Камчатской депрессии // Вестник Камчатского государственного "
        "технического университета. 2011."
    )
    assert _should_merge_paragraphs(left, right)
    from pdfbench.engines.docling_postprocess import _paragraph_join

    assert "Центральной Камчатской" in _paragraph_join(left, right)
    assert _should_merge_paragraphs(left, "3. " + right)


def test_lexical_unglue_is_general_not_whitelist() -> None:
    # Слова не из «белого списка» — режем по морфологии / старту фразы.
    assert unglue_prepositions_lexical("Встатье рассматривается") == (
        "В статье рассматривается"
    )
    assert unglue_prepositions_lexical("Крусской философии времени") == (
        "К русской философии времени"
    )
    assert unglue_prepositions_lexical("Винтернальной традиции") == (
        "В интернальной традиции"
    )
    assert unglue_prepositions_lexical("Воснове подхода") == "В основе подхода"
    # Целые словарные слова не трогаем.
    assert unglue_prepositions_lexical("Вместо этого") == "Вместо этого"
    assert unglue_prepositions_lexical("Вместе с тем") == "Вместе с тем"
    assert unglue_prepositions_lexical("Красной площади") == "Красной площади"
    assert "нетелеологично" in clean_text_content("время нетелеологично")


def test_heal_url_spaces() -> None:
    assert (
        heal_url_spaces(
            "URL: https://www. hoover.org/research/apocalypse-now-peter-thiel"
        )
        == "URL: https://www.hoover.org/research/apocalypse-now-peter-thiel"
    )
    assert (
        heal_url_spaces(
            "URL: https:// www.hoover.org/research/part-ii-apocalypse"
        )
        == "URL: https://www.hoover.org/research/part-ii-apocalypse"
    )
    assert _is_broken_url_join(
        "… URL: https://www.",
        "hoover.org/research/part-ii-apocalypse-now-peter-thiel-ancient-prophecies-and-moderntech (data).",
    )
    assert _should_merge_paragraphs(
        "… URL: https://www.",
        "hoover.org/research/x",
    )
    assert not _is_broken_url_join(
        "URL: https://www.hoover.org/research/x-modern-tech.",
        "Thiel P. Part II: Apocalypse Now?",
    )
    assert "https://www.hoover.org" in clean_text_content(
        "URL: https://www. hoover.org/path"
    )
    # Не склеивать URL с « (дата обращения…)».
    assert "moderntech (дата" in clean_text_content(
        "URL: https://www.hoover.org/x-moderntech (дата обращения: 21.06.2026)."
    )


def test_join_false_spaces_lexical() -> None:
    assert "будущее" in join_false_spaces_lexical("как буду щее время")
    assert "процессов" in join_false_spaces_lexical("вместилищем про цессов")
    assert "вместо" in join_false_spaces_lexical("вме сто этого")
    assert "при этом" in join_false_spaces_lexical("при этом условии")
    assert "нетелеологично" in clean_text_content("время нетелеологично")


def test_geometry_suggests_dropcap_by_size() -> None:
    # Буквица «В» выше остальных букв.
    boxes = [
        ("В", 0.0, 0.0, 10.0, 20.0, 18.0),
        ("и", 11.0, 8.0, 16.0, 18.0, 10.0),
        ("н", 16.5, 8.0, 22.0, 18.0, 10.0),
        ("т", 22.5, 8.0, 27.0, 18.0, 10.0),
        ("е", 27.5, 8.0, 33.0, 18.0, 10.0),
    ]
    assert geometry_suggests_prep_split(boxes)


def test_geometry_rejects_uniform_word() -> None:
    boxes = [
        ("В", 0.0, 8.0, 6.0, 18.0, 10.0),
        ("м", 6.2, 8.0, 12.0, 18.0, 10.0),
        ("е", 12.2, 8.0, 17.0, 18.0, 10.0),
        ("с", 17.2, 8.0, 22.0, 18.0, 10.0),
        ("т", 22.2, 8.0, 27.0, 18.0, 10.0),
        ("о", 27.2, 8.0, 33.0, 18.0, 10.0),
    ]
    assert not geometry_suggests_prep_split(boxes)


def test_geometry_suggests_by_gap() -> None:
    boxes = [
        ("К", 0.0, 8.0, 8.0, 18.0, 10.0),
        ("р", 14.0, 8.0, 20.0, 18.0, 10.0),  # большой зазор после К
        ("у", 20.3, 8.0, 26.0, 18.0, 10.0),
        ("с", 26.3, 8.0, 31.0, 18.0, 10.0),
        ("с", 31.3, 8.0, 36.0, 18.0, 10.0),
        ("к", 36.3, 8.0, 42.0, 18.0, 10.0),
        ("о", 42.3, 8.0, 48.0, 18.0, 10.0),
        ("й", 48.3, 8.0, 54.0, 18.0, 10.0),
    ]
    assert geometry_suggests_prep_split(boxes)


def test_clean_glued_prep_after_sentence() -> None:
    assert "В этих" in clean_text_content("интересов. Вэтих условиях")
    assert "Современная" in clean_text_content("интересов. Современная эпоха")
    assert "Измерения" in clean_text_content("Ил. 1. И змерения доверия")
    assert "[1]." in clean_text_content("политики 1 . Проблема")


def test_clean_inline_udk_doi_glued_into_word() -> None:
    raw = (
        "эффективности гоИндекс УДК 316.334.3 Код ГРНТИ 04.51.35 "
        "DOI: 10.22204/2587-8956-2026-126-03-13-21 сударственного управления"
    )
    out = clean_text_content(raw)
    assert "государственного управления" in out
    # Строковая cleanup по-прежнему склеивает слово; вынос мета — в promote_*.
    assert "Индекс УДК" not in out


def test_normalize_meta_line_adds_index_prefix() -> None:
    assert normalize_meta_line(
        "УДК 32:001.18:236 Код ГРНТИ 11.01.11 DOI: 10.22204/x"
    ).startswith("Индекс УДК")


def test_split_meta_identifier_lines_vertical_and_glued() -> None:
    lines = split_meta_identifier_lines(
        "Индекс УДК 32:001.18:236Код ГРНТИ 11.01.11DOI: 10.22204/2587-8956-2026-126-03-38-47"
    )
    assert lines == [
        "Индекс УДК 32:001.18:236",
        "Код ГРНТИ 11.01.11",
        "DOI: 10.22204/2587-8956-2026-126-03-38-47",
    ]


def test_promote_meta_identifiers_from_glued_word(tmp_path: Path) -> None:
    import pymupdf
    from docling_core.types.doc import (
        BoundingBox,
        CoordOrigin,
        DocItemLabel,
        DoclingDocument,
        ProvenanceItem,
    )

    doc = DoclingDocument(name="t")
    doc.add_text(label=DocItemLabel.TEXT, text="Заголовок статьи про будущее")
    glued = (
        "приближения к состоИндекс УДК 32:001.18:236 Код ГРНТИ 11.01.11 "
        "DOI: 10.22204/2587-8956-2026-126-03-38-47 янию исторической развязки. "
        "Эсхатология возвращается в публичное пространство как диагностика."
    )
    meta_words = (
        "Индекс УДК 32:001.18:236 Код ГРНТИ 11.01.11 "
        "DOI: 10.22204/2587-8956-2026-126-03-38-47"
    )
    # P11: вырезание склейки требует координатного подтверждения из PDF.
    pdf_path = tmp_path / "glued.pdf"
    pdf = pymupdf.open()
    page = pdf.new_page(width=420, height=300)
    page.insert_text(
        (15, 100),
        meta_words,
        fontsize=6,
        fontname="arial",
        fontfile=r"C:\Windows\Fonts\arial.ttf",
    )
    pdf.save(pdf_path)
    pdf.close()

    doc.add_text(
        label=DocItemLabel.TEXT,
        text=glued,
        prov=ProvenanceItem(
            page_no=1,
            bbox=BoundingBox(
                l=10, t=215, r=415, b=190, coord_origin=CoordOrigin.BOTTOMLEFT
            ),
            charspan=(0, len(glued)),
        ),
    )
    n = promote_meta_identifiers(doc, pdf_path=pdf_path)
    assert n == 3
    texts = [
        getattr(item, "text", "") or ""
        for item, _ in doc.iterate_items()
        if getattr(item, "text", None)
    ]
    assert "Индекс УДК 32:001.18:236" in texts
    assert "Код ГРНТИ 11.01.11" in texts
    assert "DOI: 10.22204/2587-8956-2026-126-03-38-47" in texts
    body = " ".join(texts)
    assert "состоянию исторической" in body
    assert "состоИндекс" not in body
    # Столбик мета стоит перед абзацем статьи.
    udk_i = texts.index("Индекс УДК 32:001.18:236")
    grnti_i = texts.index("Код ГРНТИ 11.01.11")
    doi_i = texts.index("DOI: 10.22204/2587-8956-2026-126-03-38-47")
    body_i = next(i for i, t in enumerate(texts) if "состоянию" in t)
    assert udk_i < grnti_i < doi_i < body_i


def test_clean_preserves_standalone_udk_with_colon() -> None:
    raw = "Индекс УДК 115.4:101.1"
    out = clean_text_content(raw)
    assert "УДК 115.4:101.1" in out
    assert out == raw or "115.4:101.1" in out


def test_split_email_glued_to_sentence() -> None:
    raw = (
        "E-mail: dugin.ag@rggu.ru было зафиксировано принципиальное "
        "разграничение между вечностью"
    )
    body, arts = split_inline_artifacts(raw)
    assert arts == ["E-mail: dugin.ag@rggu.ru"]
    assert body.startswith("было зафиксировано")
    assert "E-mail" not in body


def test_split_source_glued_to_sentence() -> None:
    raw = (
        "(источник: Дугин А.Г. Время-I. М.: Академический проект, 2022. С. 45) "
        "указывая на производный характер"
    )
    body, arts = split_inline_artifacts(raw)
    assert len(arts) == 1
    assert arts[0].lower().startswith("(источник:")
    assert body.startswith("указывая на")


def test_artifact_only_meta_untouched() -> None:
    raw = ":101.1 Код ГРНТИ 02.41.21 DOI: 10.22204/2587-8956-2026-126-03-30-37"
    assert is_artifact_only_text(raw)
    body, arts = split_inline_artifacts(raw)
    assert arts == []
    assert "ГРНТИ" in body


def test_merge_skips_artifact_blocks() -> None:
    assert not _should_merge_paragraphs(
        "тем самым",
        ":101.1 Код ГРНТИ 02.41.21 DOI: 10.22204/x",
    )
    assert _should_merge_paragraphs("тем самым", "указывая на характер")


def test_clean_soft_hyphen_break() -> None:
    assert "соотечественника" in clean_text_content("сооте\u00ad чественника")
    assert "национальной" in clean_text_content("нацио\u00ad нальной")


def test_merge_after_colon() -> None:
    assert _should_merge_paragraphs("аффективную сторону:", "оценку эмпатии")
    assert not _should_merge_paragraphs("аффективную сторону:", "Оценка эмпатии")
    assert not _should_merge_paragraphs("Конец.", "Новый абзац")


def test_literature_header() -> None:
    assert _is_literature_header("ЛИТЕРАТУРА")
    assert _is_literature_header("References")
    assert not _is_literature_header("Заключение")


def test_number_images_in_text() -> None:
    raw = "A\n\n![Image](file:///x/a.png)\n\nB\n\n<!-- image -->\n\nC"
    out = number_images_in_text(raw)
    assert "1. img" in out
    assert "2. img" in out
    assert "![Image]" not in out
    assert "<!-- image -->" not in out


def test_rename_exported_images(tmp_path: Path) -> None:
    (tmp_path / "image_000002_ffff.png").write_bytes(b"c")
    (tmp_path / "image_000000_aaaa.png").write_bytes(b"a")
    (tmp_path / "image_000001_bbbb.png").write_bytes(b"b")
    (tmp_path / "readme.txt").write_text("keep", encoding="utf-8")

    out = rename_exported_images(tmp_path)
    assert [p.name for p in out] == ["Img 1.png", "Img 2.png", "Img 3.png"]
    assert (tmp_path / "Img 1.png").read_bytes() == b"a"
    assert (tmp_path / "Img 2.png").read_bytes() == b"b"
    assert (tmp_path / "Img 3.png").read_bytes() == b"c"
    assert (tmp_path / "readme.txt").exists()
    assert not any(tmp_path.glob("image_*"))


def test_bold_figure_captions_in_markdown() -> None:
    assert is_figure_caption_text("Ил. 1. Схема")
    assert not is_figure_caption_text("В.Э. БАГДАСАРЯН *")
    md = "Текст\n\nИл. 1. Схема\n\nДальше\n"
    out = bold_figure_captions_in_markdown(md)
    assert "**Ил. 1. Схема**" in out
    assert bold_figure_captions_in_markdown(out) == out  # идемпотентно


def test_strip_images_keep_captions() -> None:
    raw = (
        "<p>Текст</p>"
        '<figure><img src="images/1.png"/>'
        '<figcaption><div class="caption">Ил. 1. Схема</div></figcaption>'
        "</figure>"
        '<figure><img src="images/2.png"/>'
        '<figcaption><div class="caption">В.Э. БАГДАСАРЯН *</div></figcaption>'
        "</figure>"
        "<p>Дальше</p>"
    )
    out = strip_images_keep_captions(raw)
    assert "<img" not in out
    assert "<figure" not in out
    assert "<p><strong>Ил. 1. Схема</strong></p>" in out
    assert "<p>В.Э. БАГДАСАРЯН *</p>" in out
    assert "<p>Текст</p>" in out
    plain = strip_images_keep_captions(raw, bold_captions=False)
    assert "<p>Ил. 1. Схема</p>" in plain
