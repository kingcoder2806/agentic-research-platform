"""Step 4: normalise text so equivalent text looks the same, without destroying structure."""

import re
import unicodedata

# "electri-\ncity" -> "electricity". Only lowercase on both sides, so "COVID-\n19" is untouched.
# Limitation: a real hyphenated word split at a line end ("well-\nknown") loses its hyphen.
_HYPHEN_LINE_BREAK = re.compile(r"([a-z])-\n([a-z])")
_INDENT = re.compile(r"^[ \t]*")
_INNER_SPACES = re.compile(r"[ \t]{2,}")
_MANY_BLANK_LINES = re.compile(r"\n{3,}")


def normalize_text(text: str) -> str:
    # NFKC folds compatibility characters: ligatures ("ﬁ" -> "fi"), non-breaking and
    # full-width spaces, etc. Side effect: some symbols change ("²" -> "2").
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\x00", "")  # Postgres text columns cannot store NUL bytes
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _HYPHEN_LINE_BREAK.sub(r"\1\2", text)

    lines = []
    for line in text.split("\n"):
        indent = _INDENT.match(line).group()  # keep indentation (code blocks, nested lists)
        body = _INNER_SPACES.sub(" ", line[len(indent) :]).rstrip()
        lines.append(indent + body if body else "")
    text = "\n".join(lines)

    # Keep paragraph breaks (the chunker splits on them), but collapse runs of blank lines.
    return _MANY_BLANK_LINES.sub("\n\n", text).strip()
