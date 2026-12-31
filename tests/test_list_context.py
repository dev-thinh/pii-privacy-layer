import hashlib
import json
import unicodedata

import pytest

from app.core import Candidate, Policy, resolve, restore
from app.gliner import windows, WIDTH
from app.list_context import reconcile, row_blocks
from benchmarks.lists import cases


def hit(text, value, kind="PERSON"):
    start = text.index(value)
    return Candidate(kind, start, start + len(value))


def run(text, first, extra):
    def predict(context):
        return [hit(context, value) for value in extra]

    return resolve(text, reconcile(text, resolve(text, first), WIDTH, predict))


def test_line_and_paragraph_breaks():
    pieces = [[1]] * 700
    slices = list(windows(pieces, 200, {100: 2, 160: 2, 190: 1, 382: 1}))
    assert slices[0] == (0, 160)
    assert slices[-1][1] == len(pieces)
    assert all(y - x <= 200 for x, y in slices)
    assert all(b - a >= WIDTH and c > b for (_, b), (a, c) in zip(slices, slices[1:]))
    assert next(windows(pieces, 200, {100: 1, 189: 1})) == (0, 189)


def test_rows_use_source_offsets_and_require_full_prediction():
    name = unicodedata.normalize("NFD", "Phạm Ngọc Tâm")
    text = f"🙂 Notes:\r\n  1. {name}  \r\n• Emma Jones\r\n- Emma Jones Lee"
    found = run(text, [], [name, "Emma Jones"])
    assert [text[c.start : c.end] for c in found] == [name, "Emma Jones"]
    policy = Policy(frozenset(), 4).build(text, found)
    assert policy.preview == "🙂 Notes:\r\n  1. [PERSON_1]  \r\n• [PERSON_2]\r\n- Emma Jones Lee"
    assert (
        restore(policy.preview, {g.placeholder: g.value for g in policy.groups}, len(text)) == text
    )


def test_whole_row_consistency_and_partial_extension():
    text = "Ada Bell\nAda Bell Lee\n\nNotify Ada Bell Lee and Ada Bell."
    short = hit(text, "Ada Bell")
    start = text.index("Ada Bell Lee and")
    partial = Candidate("PERSON", start, start + len("Ada Bell"))
    found = run(text, [short, partial], ["Ada Bell Lee"])
    assert [text[h.start : h.end] for h in found] == ["Ada Bell", "Ada Bell Lee", "Ada Bell Lee"]
    assert not run(text, [], [])


@pytest.mark.parametrize("suffix", ["son", "-Young", "’s", "\u0301", " Gray"])
def test_never_infer_by_prefix(suffix):
    text = f"Ada Bell\nRuby Park\n\nCall Ada Bell{suffix}"
    i = text.rindex("Ada")
    raw = Candidate("PERSON", i, i + 3)
    assert raw in run(text, [raw], ["Ada Bell"])


def test_avoid_conflicts_and_cross_line_suggestions():
    text = "Avery Clark\nRuby Park\nCall 0912 345 678"
    phone = hit(text, "0912 345 678", "PHONE")
    first = hit(text, "Avery Clark\nRuby")
    assert run(text, [first, phone], ["Avery Clark", "Ruby Park", "Call 0912 345 678"]) == [
        first,
        phone,
    ]
    assert run(text, [phone], ["Avery Clark, Ruby Park"]) == [phone]


def test_no_extra_inference_for_complete_rows_or_records():
    def forbidden(_):
        pytest.fail("unexpected inference")

    text = "Oliver Lane\nIvan King\n\ncustomer,person\nIP:192.0.2.1"
    first = [hit(text, x) for x in ("Oliver Lane", "Ivan King")]
    assert resolve(text, reconcile(text, first, WIDTH, forbidden)) == first
    assert list(row_blocks("Single row\n\nAnother row", WIDTH)) == [[(0, 10), (12, 23)]]


def test_list_corpus_is_frozen():
    rows = list(cases())
    assert len(rows) == 24 and sum(len(r["expected"]) for r in rows) == 252
    assert (
        hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
        == "22ce05da99ca0a78b2f914ac866762ed5cfc4abd72645edc789bad483443a4bf"
    )


def test_only_unconfirmed_rows_reach_second_pass():
    text = "Eva Clark\nTô Thanh Uyên\n\nEmail team@example.org"
    first = [hit(text, "Eva Clark"), hit(text, "team@example.org", "EMAIL")]
    calls = []

    def predict(view):
        calls.append(view)
        return [Candidate("PERSON", 0, len(view))]

    found = resolve(text, reconcile(text, first, WIDTH, predict))
    assert calls == ["Tô Thanh Uyên"]
    assert [text[c.start : c.end] for c in found] == [
        "Eva Clark",
        "Tô Thanh Uyên",
        "team@example.org",
    ]


@pytest.mark.parametrize("separator", [" | ", "\t", "; ", " • ", ", ", "\n\n"])
def test_delimited_preserves_first_pass_source(separator):
    text = "Ada Bell" + separator + "Ruby Park"
    first = Candidate("PERSON", 0, 8, "ner", 0.91)
    hits = run(text, [first], ["Ruby Park"])
    assert [h.source for h in hits] == ["ner", "list_context"]
    assert hits[0].score == 0.91


def test_bullets_with_roles_and_blank_lines():
    text = "- Nguyễn Văn An - Trưởng nhóm\n\n- Trần Thị Mai (Kế toán)"
    expected = ["Nguyễn Văn An", "Trần Thị Mai"]
    assert [text[h.start : h.end] for h in run(text, [], expected)] == expected
