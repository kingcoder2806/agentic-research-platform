from backend.ingestion.normalize import normalize_text


def test_ligatures_and_special_spaces_are_folded():
    assert normalize_text("ﬁnance report") == "finance report"


def test_nul_bytes_are_removed():
    assert normalize_text("abc\x00def") == "abcdef"


def test_lowercase_hyphenated_line_break_is_rejoined():
    assert normalize_text("electri-\ncity") == "electricity"


def test_hyphen_before_digits_is_kept():
    assert normalize_text("COVID-\n19") == "COVID-\n19"


def test_inner_whitespace_collapsed_but_indentation_kept():
    assert normalize_text("a   b\t\tc\n    indented   code") == "a b c\n    indented code"


def test_paragraph_breaks_kept_and_blank_runs_collapsed():
    assert normalize_text("one\r\n\r\n\r\n\r\ntwo\n\nthree  ") == "one\n\ntwo\n\nthree"
