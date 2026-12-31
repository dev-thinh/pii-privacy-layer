"""Request-local evidence for names in short, consecutive lines."""

import re
from bisect import bisect_right
from collections import defaultdict

from .core import Candidate
from .names import name_boundary

# Bound the size of strings compared at each possible start position.
MAX_ROW = 128
BULLET = re.compile(r"(?:[-*•]|\d+[.)])\s+")
LINE = re.compile(r"[^\r\n]+")
FIELD = re.compile(r"[,;:|@=\[\]{}]")


def row_blocks(text, width):
    """Select layout for a second inference pass. Layout alone never labels a name."""
    block = []
    for match in LINE.finditer(text):
        raw = match.group()
        cells = []
        for cell in re.finditer(r"[^|\t;•,]+", raw):
            value = cell[0].strip()
            line = BULLET.sub("", value, count=1)
            line = re.sub(r"^[^\w\[({]+", "", line)
            line = re.split(r"\s+[-–—]\s+|\s*\(|:", line, maxsplit=1)[0].strip()
            if (
                len(line) <= MAX_ROW
                and 2 <= len(line.split()) <= width
                and not FIELD.search(line)
                and "://" not in value
                and any(c.isupper() for c in line)
                and ("," not in raw or all(w[0].isupper() for w in line.split()))
            ):
                a = match.start() + cell.start() + cell[0].index(line)
                cells.append((a, a + len(line)))
        if not cells:
            if len(block) >= 2:
                yield block
            block = []
        else:
            block.extend(cells)
    if len(block) >= 2:
        yield block


def complete_rows(text, blocks, known, predict):
    """Reframe incomplete lists with separator tokens. Only accept entire source rows."""
    parts, positions = [], {}
    cursor = 0
    for block in blocks:
        values = [text[a:b] for a, b in block if text[a:b] not in known]
        if not values:
            continue
        if parts:
            parts.append(". ")
            cursor += 2
        for i, value in enumerate(values):
            if i:
                parts.append(", ")
                cursor += 2
            parts.append(value)
            positions[cursor, cursor + len(value)] = value
            cursor += len(value)
    if parts:
        for hit in predict("".join(parts)):
            value = positions.get((hit.start, hit.end))
            if value is not None:
                known.add(value)


def reconcile(text, hits: list[Candidate], width, predict):
    """Only expand coverage. Never merge identities by prefix or normalized spelling."""
    blocks = list(row_blocks(text, width))
    if not blocks:
        return hits
    known = {text[h.start : h.end] for h in hits if h.type == "PERSON"}
    complete_rows(text, blocks, known, predict)
    confirmed = {text[a:b] for block in blocks for a, b in block if text[a:b] in known}
    if not confirmed:
        return hits
    # Exact full rows can restore missing occurrences. In running prose extend
    # only an existing prediction with the same start, never an arbitrary substring.
    by_start = defaultdict(set)
    for value in confirmed:
        by_start[value[0]].add(len(value))
    additions = {(a, b) for block in blocks for a, b in block if text[a:b] in confirmed}
    for hit in hits:
        if hit.type != "PERSON":
            continue
        a = hit.start
        for size in sorted(by_start.get(text[a], ()), reverse=True):
            b = a + size
            if b <= hit.end or b > len(text) or text[a:b] not in confirmed:
                continue
            if not name_boundary(text, b, 1):
                continue
            # A following capitalized component may belong to a longer name.
            following = text[b : b + MAX_ROW].lstrip(" \t")
            if following and following[0].isupper():
                continue
            additions.add((a, b))
            break

    # The original hits have already passed the conflict resolver. Replace
    # only fully contained PERSON predictions, preserving every covered character.
    ends = [h.end for h in hits]
    replaced = set()
    extra = []
    for a, b in sorted(additions, key=lambda pair: (pair[0], -pair[1])):
        if extra and a < extra[-1].end:
            continue
        i = bisect_right(ends, a)
        if i < len(hits) and (hits[i].start, hits[i].end) == (a, b):
            # Keep the original inference score and source for an already complete row.
            continue
        j = i
        while j < len(hits) and hits[j].start < b:
            if hits[j].type != "PERSON" or hits[j].start < a or hits[j].end > b:
                break
            j += 1
        if j == len(hits) or hits[j].start >= b:
            replaced.update(range(i, j))
            extra.append(Candidate("PERSON", a, b, "list_context"))
    return [h for i, h in enumerate(hits) if i not in replaced] + extra
