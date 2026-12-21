import re

_SEP_PY = r"[\s_/.\-]*"
_SEP_PG = r"[[:space:]_/.-]*"

# Pulls code-like tokens out of free text: "DV-2026-00128", "AO No. 14", "OBR #2025-01-0045",
# "1011-02-03". Prefix words below are ordinary words, not code prefixes.
_CODE_RE = re.compile(
    r"\b((?:(?:memorandum|administrative|executive|department|office|special|general)\s+)?[A-Za-z]{1,15})"
    r"\.?(?:[\s_/\-]*no\.?)?[\s_/\-#]*(\d[\w/\-.]*)"
    r"|\b(\d{2,}(?:[-/.]\d+)+)\b",
    re.I,
)
_NOT_PREFIXES = {
    "page",
    "pages",
    "p",
    "pp",
    "year",
    "of",
    "the",
    "and",
    "for",
    "in",
    "on",
    "no",
    "section",
    "sec",
    "version",
    "v",
    "top",
    "limit",
    "id",
}
_PREFIX_ALIASES = {
    "memorandum order": "MO",
    "memorandum": "Memo",
    "administrative order": "AO",
    "executive order": "EO",
    "department order": "DO",
    "special order": "SO",
    "office order": "OO",
}


def extract_reference_codes(raw: str) -> list[str]:
    """Code-like tokens in `raw`, plus common shorthand aliases (e.g. Memorandum Order 22 -> MO 22)."""
    codes: list[str] = []
    for m in _CODE_RE.finditer(raw):
        if m.group(3):
            codes.append(m.group(3))
        else:
            prefix = " ".join(m.group(1).lower().split())
            if prefix not in _NOT_PREFIXES:
                codes.append(m.group(0).rstrip(".-/"))
                if alias := _PREFIX_ALIASES.get(prefix):
                    codes.append(f"{alias} {m.group(2).rstrip('.-/')}")
    if not codes:
        token = raw.strip()
        if token and " " not in token and any(c.isdigit() for c in token):
            codes.append(token)
    return list(dict.fromkeys(codes))[:3]


def _code_body(code: str, sep: str, no_part: str) -> str | None:
    """Regex body tolerant to separators, an optional 'No.' and dropped leading zeros."""
    groups = [g for g in re.findall(r"[A-Za-z]+|\d+", code) if g.lower() != "no"]
    if not any(g.isdigit() for g in groups):
        return None  # not a reference number
    if len(groups) == 1 and len(groups[0]) < 3:
        return None  # "14" alone would match everything
    pieces = ["0*" + (g.lstrip("0") or "0") if g.isdigit() else g for g in groups]
    return (sep + no_part).join(pieces)


def build_reference_patterns(codes: list[str]) -> tuple[str, str] | None:
    """(postgres_regex, python_regex) matching any of the codes as a whole token, case-insensitive."""
    py_no = rf"(?:no\.?{_SEP_PY})?"
    pg_no = rf"(?:no[.]?{_SEP_PG})?"
    py_bodies = [b for c in codes if (b := _code_body(c, _SEP_PY, py_no))]
    pg_bodies = [b for c in codes if (b := _code_body(c, _SEP_PG, pg_no))]
    if not py_bodies:
        return None
    py = rf"(?<![A-Za-z0-9])(?:{'|'.join(py_bodies)})(?![A-Za-z0-9])"
    pg = rf"(^|[^[:alnum:]])(?:{'|'.join(pg_bodies)})([^[:alnum:]]|$)"
    return pg, py
