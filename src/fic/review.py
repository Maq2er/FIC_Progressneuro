"""Local, bounded comparison of OCR transcripts. Never corrects the source.

Ranges are half-open Unicode code-point offsets into the original strings.
Whitespace is ignored only during comparison; all excerpts retain original text.
"""
from __future__ import annotations

from array import array
from difflib import SequenceMatcher
import re
import unicodedata
from typing import Iterator

MAX_INPUT_CHARS = 250_000
MAX_REPORTED_ISSUES = 1_000
_WINDOW = 512
_ANCHOR = 12
_MAX_ALIGNMENT_WORK = 8_000_000

# Visual similarities are a flag, not proof that one character is correct.
_GROUPS = ("AА", "BВ8", "CС", "EЕ", "HН", "KК", "MМ", "OО0",
           "PР", "TТ", "XХ", "YУ", "aа", "cс", "eе", "oо0", "pр",
           "xх", "yу", "IІl1|", "З3", "S5", "Б6")
_PAIRS = {(a, b) for group in _GROUPS for a in group for b in group if a != b}
_CONFUSABLE = frozenset("".join(_GROUPS))
_DATE = re.compile(r"(?<!\d)\d{1,4}[./-]\d{1,2}[./-]\d{1,4}(?!\d)")
_AMOUNT = re.compile(r"(?<!\d)\d+(?:[ \u00a0\u202f]\d{3})*[,.]\d{2}(?!\d)")
_LABELED_ID = re.compile(
    r"(?<!\w)(?:№|номер|идентификатор|ID|ИНН|КПП|СНИЛС|ОГРН)\s*[:№]?\s*"
    r"([^\W_]+(?:[-/._][^\W_]+)*)", re.IGNORECASE | re.UNICODE
)
_TOKEN = re.compile(r"[^\W_]+(?:[-/._][^\W_]+)*", re.UNICODE)


def _normalize(text: str) -> tuple[str, array, int]:
    stop = min(len(text), MAX_INPUT_CHARS)
    chars = []
    offsets = array("I")
    for pos in range(stop):
        char = text[pos]
        if not char.isspace():
            chars.append(char)
            offsets.append(pos)
    return "".join(chars), offsets, stop


def _span(text: str, offsets: array, stop: int, start: int, end: int) -> dict:
    first = offsets[start] if start < len(offsets) else stop
    last = offsets[end - 1] + 1 if end > start else first
    return {"start": first, "end": last, "text": text[first:last]}


def _local_diff(a: str, b: str, i: int, j: int, ni: int, nj: int) -> Iterator[tuple[str, int, int, int, int]]:
    # Never run quadratic difflib on an entire document.
    assert ni - i <= _WINDOW and nj - j <= _WINDOW
    for kind, a0, a1, b0, b1 in SequenceMatcher(
        None, a[i:ni], b[j:nj], autojunk=False
    ).get_opcodes():
        if kind != "equal":
            yield kind, i + a0, i + a1, j + b0, j + b1


def _anchor(a: str, b: str, i: int, j: int, aend: int, bend: int) -> tuple[int, int] | None:
    starts = {}
    for skip in range(max(0, min(_WINDOW, bend - j - _ANCHOR) + 1)):
        starts.setdefault(b[j + skip:j + skip + _ANCHOR], skip)
    best = None
    for skip in range(max(0, min(_WINDOW, aend - i - _ANCHOR) + 1)):
        other = starts.get(a[i + skip:i + skip + _ANCHOR])
        if other is None or skip + other == 0:
            continue
        rank = (skip + other, max(skip, other), skip, other)
        if best is None or rank < best:
            best = rank
    return (best[2], best[3]) if best is not None else None


def _diff(a: str, b: str, flags: set[str]) -> Iterator[tuple[str, int, int, int, int]]:
    i = j = 0
    work_left = _MAX_ALIGNMENT_WORK
    aend, bend = len(a), len(b)
    while i < aend and j < bend and a[i] == b[j]:
        i += 1
        j += 1
    while aend > i and bend > j and a[aend - 1] == b[bend - 1]:
        aend -= 1
        bend -= 1
    while i < aend or j < bend:
        if i == aend:
            yield ("insert", i, i, j, bend)
            return
        if j == bend:
            yield ("delete", i, aend, j, j)
            return
        if a[i] == b[j]:
            i += 1
            j += 1
            continue
        if aend - i <= _WINDOW and bend - j <= _WINDOW:
            # A bounded final mismatch, not dependent on total document length.
            if (aend - i) * (bend - j) <= work_left:
                yield from _local_diff(a, b, i, j, aend, bend)
            else:
                flags.add("alignment_work_limited")
                yield ("replace", i, aend, j, bend)
            return
        anchor = _anchor(a, b, i, j, aend, bend)
        if anchor is not None:
            di, dj = anchor
            cost = di * dj
            if cost <= work_left:
                work_left -= cost
                yield from _local_diff(a, b, i, j, i + di, j + dj)
            else:
                flags.add("alignment_work_limited")
                kind = "replace" if di and dj else "delete" if di else "insert"
                yield (kind, i, i + di, j, j + dj)
            i += di
            j += dj
        else:
            # No reliable local alignment: report a broader interval rather
            # than pretending characters at the same indices correspond.
            flags.add("bounded_alignment")
            ni, nj = min(aend, i + _WINDOW), min(bend, j + _WINDOW)
            yield ("replace", i, ni, j, nj)
            i, j = ni, nj


def _overlaps(start: int, end: int, lo: int, hi: int) -> bool:
    return (lo < start < hi) if start == end else (start < hi and end > lo)


def _field_reasons(source: str, span: dict) -> set[str]:
    start, end = span["start"], span["end"]
    left, right = max(0, start - 80), min(len(source), end + 80)
    ranges = [(left, min(right, start + 80))]
    if right > start + 80:
        ranges.append((max(left, end - 80), right))
    reasons = set()
    for lo, hi in ranges:
        piece = source[lo:hi]
        for match in _LABELED_ID.finditer(piece):
            if _overlaps(start, end, lo + match.start(1), lo + match.end(1)):
                reasons.add("identifier")
        for kind, pattern in (("date", _DATE), ("amount", _AMOUNT), ("identifier", _TOKEN)):
            for match in pattern.finditer(piece):
                if not _overlaps(start, end, lo + match.start(), lo + match.end()):
                    continue
                if kind != "identifier":
                    reasons.add(kind)
                else:
                    token = match.group()
                    if any(c.isdigit() for c in token):
                        reasons.add("numeric")
                        if any(c.isalpha() for c in token):
                            reasons.add("identifier")
    if "date" in reasons:
        reasons.discard("amount")
    if any(c.isdigit() for c in span["text"]):
        reasons.add("numeric")
    return reasons


def _issue(kind: str, a: str, b: str, first: dict, second: dict) -> dict:
    reasons = _field_reasons(a, first) | _field_reasons(b, second)
    if kind == "replace":
        av = "".join(c for c in first["text"] if not c.isspace())
        bv = "".join(c for c in second["text"] if not c.isspace())
        if len(av) == len(bv) and any((x, y) in _PAIRS for x, y in zip(av, bv)):
            reasons.add("confusable")
    return {
        "type": {"replace": "substitution", "insert": "insertion", "delete": "deletion"}[kind],
        "priority": "high" if reasons else "normal",
        "reasons": sorted(reasons) or ["text_difference"],
        "primary": first,
        "alternate": second,
        "evidence": "ocr_disagreement",
    }


def _limit(max_issues: int, warnings: list[str]) -> int:
    if isinstance(max_issues, bool) or not isinstance(max_issues, int):
        raise TypeError("max_issues must be an integer")
    if max_issues < 0:
        raise ValueError("max_issues must not be negative")
    if max_issues > MAX_REPORTED_ISSUES:
        warnings.append("issue_limit_clamped")
    return min(MAX_REPORTED_ISSUES, max_issues)


def _counts(issues: list[dict]) -> dict:
    counts = dict(total=len(issues), high=0, normal=0, substitution=0,
                  insertion=0, deletion=0, mixed_identifier=0)
    for issue in issues:
        counts[issue["priority"]] += 1
        counts[issue["type"]] += 1
    return counts


def compare_ocr(primary: str, alternate: str, *,
                primary_engine: str = "tesseract", alternate_engine: str = "rapidocr",
                max_issues: int = 250) -> dict:
    """Compare input prefixes with source-attributed excerpts, never corrected text.

    Counts describe only emitted issues. Truncated means reporting is
    incomplete; warnings are stable machine-readable codes.
    """
    if not isinstance(primary, str) or not isinstance(alternate, str):
        raise TypeError("OCR inputs must be strings")
    if not isinstance(primary_engine, str) or not isinstance(alternate_engine, str):
        raise TypeError("engine names must be strings")
    warnings: list[str] = []
    limit = _limit(max_issues, warnings)
    a, ao, astop = _normalize(primary)
    b, bo, bstop = _normalize(alternate)
    truncated = astop < len(primary) or bstop < len(alternate)
    if astop < len(primary):
        warnings.append("primary_input_truncated")
    if bstop < len(alternate):
        warnings.append("alternate_input_truncated")
    flags: set[str] = set()
    issues = []
    for kind, i, ni, j, nj in _diff(a, b, flags):
        if len(issues) >= limit:
            warnings.append("issue_limit_reached")
            truncated = True
            break
        issues.append(_issue(kind, primary, alternate,
                             _span(primary, ao, astop, i, ni),
                             _span(alternate, bo, bstop, j, nj)))
    warnings.extend(sorted(flags))
    return {
        "primary_engine": primary_engine,
        "alternate_engine": alternate_engine,
        "offset_unit": "unicode_codepoint",
        "whitespace_ignored": True,
        "issues": issues,
        "counts": _counts(issues),
        "truncated": truncated,
        "warnings": warnings,
    }


def _script(char: str) -> str:
    name = unicodedata.name(char, "")
    if name.startswith("CYRILLIC "):
        return "cyrillic"
    if name.startswith("LATIN "):
        return "latin"
    return ""


def flag_text(text: str, max_issues: int = 250) -> dict:
    """Flag plausible mixed-script identifier candidates; not proven errors."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    warnings: list[str] = []
    limit = _limit(max_issues, warnings)
    stop = min(len(text), MAX_INPUT_CHARS)
    truncated = stop < len(text)
    if truncated:
        warnings.append("primary_input_truncated")
    issues = []
    for match in _TOKEN.finditer(text, 0, stop):
        token = match.group()
        scripts = {_script(c) for c in token}
        if not {"latin", "cyrillic"} <= scripts:
            continue
        if not (any(c.isdigit() for c in token) or token.isupper() or any(c in _CONFUSABLE for c in token)):
            continue
        if len(issues) >= limit:
            warnings.append("issue_limit_reached")
            truncated = True
            break
        issues.append({
            "type": "mixed_identifier",
            "priority": "high",
            "reasons": ["mixed_scripts", "possible_confusable_identifier"],
            "primary": {"start": match.start(), "end": match.end(), "text": token},
            "alternate": None,
            "evidence": "suspected",
        })
    return {
        "primary_engine": None,
        "alternate_engine": None,
        "offset_unit": "unicode_codepoint",
        "whitespace_ignored": False,
        "issues": issues,
        "counts": _counts(issues),
        "truncated": truncated,
        "warnings": warnings,
    }
