"""Recover exact repetitions of multiword PERSON spans within one document."""

import re
import unicodedata
from bisect import bisect_left

from .core import Candidate, resolve

# Limit enrichment work independently of the number of distinct names. Longer
# detections remain protected as returned by the model.
MAX_REPEAT_LENGTH = 128
JOINERS = "'’-‐‑"


def _word_char(char: str) -> bool:
    return char.isalnum() or char == "_" or unicodedata.category(char).startswith("M")


def name_boundary(text: str, index: int, step: int) -> bool:
    """Do not split words, decomposed letters, or compound surnames."""
    if not 0 <= index < len(text):
        return True
    char = text[index]
    if char in JOINERS and 0 <= index + step < len(text):
        return not _word_char(text[index + step])
    return not _word_char(char)


def name_shape(value: str) -> bool:
    # Do not propagate single ambiguous words, punctuation or phrases across lines.
    words = value.split(" ")
    return (
        len(words) >= 2
        and all(w and w[0].isupper() for w in words)
        and all(
            c.isalpha() or c in JOINERS + " " or unicodedata.category(c).startswith("M")
            for c in value
        )
    )


def _person_parts(text: str, span: Candidate):
    """Emit lexical runs within a PERSON prediction using original offsets.

    Separators stay in the original. Retain all letters, digits and attached
    combining marks, plus internal name joiners and spaces between words.
    """
    if span.type != "PERSON":
        yield span
        return

    # A compact identifier mistaken for a person has no reliable linguistic
    # boundaries. Keep the full prediction masked, including internal punctuation.
    value = text[span.start : span.end]
    if (
        any(c.isdigit() for c in value)
        and any(c.isalpha() for c in value)
        and not any(c.isspace() for c in value)
    ):
        yield span
        return

    start = end = None
    for i in range(span.start, span.end):
        char = text[i]
        if char.isalnum() or char == "_":
            if start is None:
                start = i
            end = i + 1
        elif start is not None and i == end and unicodedata.category(char).startswith("M"):
            end = i + 1
        elif start is not None and (
            char in " \u00a0"
            or (char in JOINERS + "." and i == end and i + 1 < span.end and text[i + 1].isalpha())
        ):
            continue
        elif start is not None:
            yield Candidate("PERSON", start, end)
            start = end = None
    if start is not None:
        yield Candidate("PERSON", start, end)


def repeated_names(text: str, candidates: list[Candidate]) -> list[Candidate]:
    # A raw recognizer conflict must never be hidden by enrichment.
    original = [part for c in resolve(text, candidates) for part in _person_parts(text, c)]
    seeds = {
        text[c.start : c.end]
        for c in original
        if c.type == "PERSON"
        and c.end - c.start <= MAX_REPEAT_LENGTH
        and name_boundary(text, c.start - 1, -1)
        and name_boundary(text, c.end, 1)
        and name_shape(text[c.start : c.end])
    }
    if not seeds:
        return original

    lengths = sorted({len(name) for name in seeds}, reverse=True)
    structured = [c for c in original if c.type != "PERSON"]
    ends = [c.end for c in structured]
    enriched = set(original)
    for start, char in enumerate(text):
        if not char.isupper() or not name_boundary(text, start - 1, -1):
            continue
        for length in lengths:
            end = start + length
            if end > len(text) or text[start:end] not in seeds or not name_boundary(text, end, 1):
                continue
            # Never grow an inferred span into an email, phone or address.
            i = bisect_left(ends, start + 1)
            if i == len(ends) or structured[i].start >= end:
                enriched.add(Candidate("PERSON", start, end))
                break

    # An exact repeated full name subsumes any partial names at that occurrence.
    # Crossing spans remain conflicts and are rejected by the normal resolver.
    result = []
    for span in sorted(enriched, key=lambda c: (c.start, -c.end)):
        if result and result[-1].end >= span.end:
            continue
        result.append(span)
    return resolve(text, result)


def clean_people(text, names, fields):
    """Subtract validated intervals before resolving, preserving every outside name fragment."""
    from .local_context import TITLE

    ends = [h.end for h in fields]
    result = []
    for h in resolve(text, names):
        # Avoid turning parameter names in function declarations into people.
        if (
            "_" in text[h.start : h.end]
            and text[h.start : h.end].isidentifier()
            and re.search(r"\bdef\s+\w+\([^)]*$", text[max(0, h.start - 256) : h.start])
        ):
            continue
        cursor = h.start
        parts = []
        i = bisect_left(ends, cursor + 1)
        while i < len(fields) and fields[i].start < h.end:
            parts.append((cursor, fields[i].start))
            cursor = fields[i].end
            i += 1
        parts.append((cursor, h.end))
        for a, b in parts:
            if a >= b:
                continue
            if len(parts) > 1:
                while a < b and not text[a].isalnum():
                    a += 1
                while b > a and not (
                    text[b - 1].isalnum() or _word_char(text[b - 1]) and text[b - 1] != "_"
                ):
                    b -= 1
                if not any(c.isalpha() for c in text[a:b]) or TITLE.fullmatch(text[a:b]):
                    continue
            title = TITLE.match(text, a, b)
            if title and title.end() < b and text[title.end()].isupper():
                a = title.end()
            result.append(Candidate("PERSON", a, b, h.source, h.score))
    return result


def exact_repeats(text, hits):
    """Compare NFC token sequences but keep distinct raw values for restoration."""
    seeds = {}
    for h in hits:
        value = text[h.start : h.end]
        if (
            h.type == "PERSON"
            and (h.score or 0) >= 0.8
            and len(value) <= MAX_REPEAT_LENGTH
            and name_shape(value)
            and name_boundary(text, h.start - 1, -1)
            and name_boundary(text, h.end, 1)
        ):
            normalized = unicodedata.normalize("NFC", value)
            seeds.setdefault(normalized.split()[0], set()).add(normalized)
    if not seeds:
        return hits
    ends = [h.end for h in hits]
    extra = []
    for match in re.finditer(r"[^\W\d_][\w\u0300-\u036f'’‐‑-]*", text):
        a = match.start()
        options = seeds.get(unicodedata.normalize("NFC", match[0]))
        if not options or not name_boundary(text, a - 1, -1):
            continue
        i = bisect_left(ends, a + 1)
        if i < len(hits) and hits[i].start <= a or extra and extra[-1].end > a:
            continue
        limit = min(a + MAX_REPEAT_LENGTH, hits[i].start if i < len(hits) else len(text))
        for b in range(limit, match.end(), -1):
            if (
                not name_boundary(text, b, 1)
                or unicodedata.normalize("NFC", text[a:b]) not in options
            ):
                continue
            following = text[b : b + MAX_REPEAT_LENGTH].lstrip(" \t")
            if not following or not following[0].isupper():
                extra.append(Candidate("PERSON", a, b, "repeat"))
            break
    return resolve(text, hits + extra)
