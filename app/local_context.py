"""Generate references from this document only. Require positive local NER evidence."""

import re
import unicodedata
from bisect import bisect_left

from .core import Candidate
from .names import name_boundary, name_shape

MAX_CHECKS = 12
MAX_CONTEXT = 192
TITLE = re.compile(r"(?:Mr|Mrs|Ms|Dr|Prof)\.?(?:[ \t]+|$)|(?:anh|chị|ê)(?:[ \t]+|$)", re.IGNORECASE)
ABBREVIATION = re.compile(r"\b(?:Mr|Mrs|Ms|Dr|Prof|TP|Q|P)$", re.IGNORECASE)
SENTENCE = re.compile(r"[!?。！？\r\n]|\.(?=\s|$)")
CLAUSE = re.compile(r"[!?。！？\r\n,;，；|•\t]|\.(?=\s|$)")


def fold(value):
    value = unicodedata.normalize("NFD", value.casefold()).replace("đ", "d")
    return "".join(c for c in value if not unicodedata.combining(c))


def short_forms(text, names, tokens):
    starts = {a: i for i, (a, _, _) in enumerate(tokens)}
    cues, forms = set(), set()
    for h in names:
        parts = fold(text[h.start : h.end]).split()
        forms.update([(parts[0],), (parts[-1],)])
        if len(parts) > 2:
            forms.add(tuple(parts[-2:]))
        if len(parts) > 3 and parts[-3:-1] == ["de", "la"]:
            forms.add(tuple(parts[-3:]))
        i = starts.get(h.start)
        if i:
            _, b, cue = tokens[i - 1]
            if cue.isalpha() and cue.islower() and text[b : h.start] == " ":
                cues.add((cue, parts[-1]))
    normalized = [fold(w) for _, _, w in tokens]
    for i, (a, _, _) in enumerate(tokens):
        if not name_boundary(text, a - 1, -1):
            continue
        for size in (3, 2, 1):
            j = i + size
            if j > len(tokens) or tuple(normalized[i:j]) not in forms:
                continue
            b = tokens[j - 1][1]
            if b - a > MAX_CONTEXT or not name_boundary(text, b, 1):
                continue
            if j < len(tokens) and text[b : tokens[j][0]].isspace() and tokens[j][2][0].isupper():
                continue
            left = a
            title = re.search(
                r"\b(?:Mr\.|Mrs\.|Ms\.|Dr\.|Prof\.|anh|chị|ê)[ \t]+$",
                text[max(0, a - 16) : a],
                re.IGNORECASE,
            )
            if title:
                left -= len(title[0])
            elif i:
                start, right, cue = tokens[i - 1]
                gap = text[right:a]
                if gap == " " and (cue.lower(), normalized[i]) in cues:
                    left = start
                elif gap.isspace() and cue[0].isupper():
                    continue
            yield a, b, left
            break


def fragments(text, pattern):
    lo = 0
    for m in pattern.finditer(text):
        if m[0] == "." and ABBREVIATION.search(text[max(0, m.start() - 8) : m.start()]):
            continue
        yield lo, m.end()
        lo = m.end()
    if lo < len(text):
        yield lo, len(text)


def reference_windows(text, forms, occupied):
    """Reframe clauses with multiple references using only source boundaries."""
    pending = sorted((a, b, left) for a, b, left in forms if not any(occupied[left:b]))
    if not pending:
        return
    for lo, hi in fragments(text, CLAUSE):
        start = bisect_left(pending, (lo,))
        stop = bisect_left(pending, (hi,))
        group = pending[start:stop]
        if len(group) < 2:
            continue
        # First preserve the words between references. Then try shorter contexts
        # without competing names. Every view remains an unmodified source slice.
        for i, (a, b, left) in enumerate(group):
            if i + 1 < len(group):
                following = group[i + 1]
                if b <= following[2] and following[1] - left <= MAX_CONTEXT:
                    yield (left, following[1]), [(a, b, left), following]
            before = group[i - 1][1] if i else lo
            after = group[i + 1][2] if i + 1 < len(group) else hi
            if before <= left and b <= after:
                yield (max(before, b - MAX_CONTEXT), b), [(a, b, left)]
                yield (left, min(after, left + MAX_CONTEXT)), [(a, b, left)]


def recheck(text, hits, weak, tokenize, predict, batch=None):
    names = [
        h
        for h in hits
        if h.type == "PERSON"
        and h.end - h.start <= MAX_CONTEXT
        and len(text[h.start : h.end].split()) >= 2
        and all(
            c.isalpha() or c in " '’-‐‑" or unicodedata.combining(c) for c in text[h.start : h.end]
        )
    ]
    if not names:
        return hits
    occupied = bytearray(len(text))
    for h in hits:
        occupied[h.start : h.end] = b"\x01" * (h.end - h.start)
    proposals = {
        (a, b): a
        for a, b in weak
        if b - a <= MAX_CONTEXT
        and name_shape(text[a:b])
        and name_boundary(text, a - 1, -1)
        and name_boundary(text, b, 1)
    }
    standalone = {}
    forms = list(short_forms(text, names, list(tokenize(text))))
    additions = []
    for a, b, left in forms:
        (standalone if left == a else proposals)[a, b] = left
    jobs = {}
    for pattern, candidates in ((SENTENCE, proposals), (CLAUSE, standalone)):
        pending = sorted(
            (a, b, left) for (a, b), left in candidates.items() if not any(occupied[left:b])
        )
        if not pending:
            continue
        for lo, hi in fragments(text, pattern):
            i = bisect_left(pending, (lo,))
            while i < len(pending) and pending[i][0] < hi:
                a, b, left = pending[i]
                i += 1
                if b > hi or left < lo or b - left > MAX_CONTEXT:
                    continue
                start = max(lo, min(left - 64, hi - MAX_CONTEXT))
                start = max(start, b - MAX_CONTEXT)
                end = min(hi, start + MAX_CONTEXT)
                if start == 0 and end == len(text):
                    continue
                if len(jobs) < MAX_CHECKS or (start, end) in jobs:
                    jobs.setdefault((start, end), []).append((a, b, left))
    # A title and a known short form can be obscured by surrounding prose.
    # Retry that exact source slice within the same inference budget.
    for (a, b), left in proposals.items():
        if (
            len(jobs) < MAX_CHECKS
            and left < a
            and TITLE.fullmatch(text[left:a])
            and not any(occupied[left:b])
            and text[a:b][0].isupper()
        ):
            jobs.setdefault((left, b), []).append((a, b, left))
    for bounds, candidates in reference_windows(text, forms, occupied):
        if len(jobs) >= MAX_CHECKS:
            break
        jobs.setdefault(bounds, candidates)
    views = [text[a:b] for a, b in jobs]
    predictions = batch(views) if batch else map(predict, views)
    for ((lo, _), pending), result in zip(jobs.items(), predictions, strict=True):
        local = {(lo + h.start, lo + h.end): h for h in result}
        for a, b, left in pending:
            h = local.get((a, b)) or local.get((left, b))
            if h and not any(occupied[a:b]):
                additions.append(Candidate("PERSON", a, b, "local_context", h.score))
                occupied[a:b] = b"\x01" * (b - a)
    return hits + additions
