import unicodedata

import pytest

from app.core import Candidate, Policy, resolve, restore
from app.gliner import words
from app.local_context import MAX_CHECKS, MAX_CONTEXT, recheck


def hit(text, value, kind="PERSON"):
    a = text.index(value)
    return Candidate(kind, a, a + len(value))


def test_short_form_requires_local_evidence_and_stays_separate():
    text = "🙂 ask Mina Cole. Ask Cole today."
    first = [hit(text, "Mina Cole")]
    assert recheck(text, first, [], words, lambda _: []) == first
    found = recheck(text, first, [], words, lambda t: [hit(t, "Ask Cole")])
    review = Policy(frozenset(), 10).build(text, found)
    assert review.preview == "🙂 ask [PERSON_1]. Ask [PERSON_2] today."
    assert [g.value for g in review.groups] == ["Mina Cole", "Cole"]
    assert (
        restore(review.preview, {g.placeholder: g.value for g in review.groups}, len(text)) == text
    )


@pytest.mark.parametrize("phrase", ["Ask Coleman", "Ask Cole Young", "Ask Cole-Smith", "Call Cole"])
def test_no_prefix_or_unrelated_short_form(phrase):
    text = "ask Mina Cole. " + phrase + "."
    first = [hit(text, "Mina Cole")]
    assert recheck(text, first, [], words, lambda _: pytest.fail("unexpected inference")) == first


def test_only_confirm_exact_disjoint_proposals():
    value = unicodedata.normalize("NFD", "Bùi Thảo Vy")
    text = f"🙂 Eva King. {value}. Team Blue."
    known = [hit(text, "Eva King"), hit(text, "Team Blue", "EMAIL")]
    weak = [(text.index(v), text.index(v) + len(v)) for v in [value, "Team Blue"]]
    calls = []

    def predict(view):
        calls.append(view)
        return [hit(view, value)]

    assert recheck(text, known, weak, words, lambda t: [hit(t, value.split()[0])]) == known
    assert resolve(text, recheck(text, known, weak, words, predict)) == [
        known[0],
        hit(text, value),
        known[1],
    ]
    assert calls == [f" {value}."]


def test_bounded_checks_and_no_recursion():
    text = "Eva King. " + "x" * MAX_CONTEXT + " Ada Bell." + " Ada Bell." * (MAX_CHECKS + 2)
    weak = [(i, i + 8) for i in range(len(text)) if text.startswith("Ada Bell", i)]
    calls = []

    def predict(view):
        calls.append(view)
        return []

    first = [hit(text, "Eva King")]
    assert recheck(text, first, weak, words, predict) == first
    assert len(calls) == MAX_CHECKS
    assert len(calls[0]) == MAX_CONTEXT and calls[0].endswith(" Ada Bell.")
    assert calls[1:] == [" Ada Bell."] * (MAX_CHECKS - 1)


def test_uncertain_phrase_alone_is_insufficient():
    text = "Tôi đến Hà Nội. Trân trọng, Ban Giám Đốc."
    first = [hit(text, "Tôi")]
    weak = [(text.index("Ban"), len(text) - 1)]
    assert recheck(text, first, weak, words, lambda _: pytest.fail("unexpected inference")) == first


def test_standalone_needs_exact_local_confirmation_and_preserves_email():
    text = "Eva King, Mina King. Ping me, then tell King today. King@example.com"
    first = [hit(text, "Eva King"), hit(text, "Mina King"), hit(text, "King@example.com", "EMAIL")]
    assert recheck(text, first, [], words, lambda _: []) == first
    assert recheck(text, first, [], words, lambda t: [hit(t, "tell King")]) == first

    def predict(view):
        assert view == " then tell King today."
        return [hit(view, "King")]

    hits = recheck(text, first, [], words, predict)
    review = Policy(frozenset(), 8).build(text, hits)
    assert (
        review.preview == "[PERSON_1], [PERSON_2]. Ping me, then tell [PERSON_3] today. [EMAIL_1]"
    )


def test_standalone_and_sentence_checks_share_budget():
    text = "Eva King. " + "Ada Bell. " * (MAX_CHECKS - 1) + "King called. King left."
    weak = [(i, i + 8) for i in range(len(text)) if text.startswith("Ada Bell", i)]
    calls = []

    def predict(view):
        calls.append(view)
        return []

    recheck(text, [hit(text, "Eva King")], weak, words, predict)
    assert len(calls) == MAX_CHECKS and calls[-1] == " King called."


def test_multiple_references_still_require_exact_model_confirmation():
    text = "Mina Cole, Rowan Gray Bell. Cole contacted Gray Bell about the meeting."
    known = [hit(text, value) for value in ("Mina Cole", "Rowan Gray Bell")]
    assert recheck(text, known, [], words, lambda _: []) == known
    calls = []

    def predict(view):
        calls.append(view)
        assert view in text
        if view == "Cole contacted Gray Bell":
            return [hit(view, "Cole"), hit(view, "Gray Bell")]
        return []

    result = recheck(text, known, [], words, predict)
    assert [text[h.start : h.end] for h in result[len(known) :]] == ["Cole", "Gray Bell"]
    assert len(calls) <= MAX_CHECKS
