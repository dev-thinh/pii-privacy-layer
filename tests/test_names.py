import pytest

from app.contracts import Failure
from app.core import Candidate, Policy, restore
from app.names import repeated_names


def hit(text, value, kind="PERSON"):
    start = text.index(value)
    return Candidate(kind, start, start + len(value))


@pytest.mark.parametrize("part", ["Võ", "Thị Lan", "Võ Thị", "Thị"])
def test_recover_partial_and_missing_occurrences(part):
    name = "Võ Thị Lan"
    text = f"🙂 {name} called. Ask {name}. Thanks, {name}!"
    last = text.rindex(name)
    raw = [hit(text, part), Candidate("PERSON", last, last + len(name))]
    found = repeated_names(text, raw)
    content = Policy(frozenset(), 3).build(text, found)
    assert content.preview == "🙂 [PERSON_1] called. Ask [PERSON_1]. Thanks, [PERSON_1]!"
    assert len(content.groups) == 1
    assert restore(content.preview, {"[PERSON_1]": name}, len(text)) == text
    with pytest.raises(Failure, match="INPUT_TOO_LARGE"):
        Policy(frozenset(), 2).build(text, found)


def test_boundaries_and_no_normalization():
    name = "Zoë O’Neil-Smith"
    text = f"{name}. ('{name}') X{name} {name}x {name}-Lee {name}\u0301 Zoe\u0308 O’Neil-Smith zoë O’Neil-Smith"
    assert len(repeated_names(text, [hit(text, name)])) == 2
    decomposed = "Zoe\u0308 Smith"
    text = f"{decomposed} and {decomposed}."
    assert len(repeated_names(text, [hit(text, decomposed)])) == 2


def test_no_inference_from_single_word_or_other_session():
    text = "May met May in May."
    assert repeated_names(text, [hit(text, "May")]) == [hit(text, "May")]
    text = "Jane Lane called Jane Lane."
    assert len(repeated_names(text, [hit(text, "Jane Lane")])) == 2
    assert repeated_names(text, []) == []


def test_avoid_structured_match_and_preserve_actual_conflicts():
    text = "Ada Bell contacted Ada Bell@example.org"
    raw = [hit(text, "Ada Bell"), hit(text, "Bell@example.org", "EMAIL")]
    assert repeated_names(text, raw) == raw
    with pytest.raises(Failure, match="DETECTOR_UNAVAILABLE"):
        repeated_names(text, raw + [hit(text, "Ada Bell contacted")])
    text = "Eva Chen met Chen Lee. Eva Chen Lee called."
    with pytest.raises(Failure, match="DETECTOR_UNAVAILABLE"):
        repeated_names(text, [hit(text, "Eva Chen"), hit(text, "Chen Lee")])


@pytest.mark.parametrize("marker", ["❌", "⚠️", "👩🏽‍💻"])
def test_symbol_attached_to_partial_person(marker):
    text = f"Notify Võ Minh Ánh today. Võ Minh Ánh {marker} | Võ Minh Anh"
    raw = [hit(text, "Võ Minh Ánh"), hit(text, f"Ánh {marker}"), hit(text, "Võ Minh Anh")]
    groups = Policy(frozenset(), 3).build(text, repeated_names(text, raw))
    assert groups.preview == f"Notify [PERSON_1] today. [PERSON_1] {marker} | [PERSON_2]"
    assert restore(groups.preview, {g.placeholder: g.value for g in groups.groups}, 200) == text


def test_person_across_status_marker_preserves_both_sides():
    text = "Võ Minh Anh ⚠️\nCafé"
    found = repeated_names(text, [hit(text, text)])
    assert found == [hit(text, "Võ Minh Anh"), hit(text, "Café")]


def test_crossing_person_with_extra_letters_still_fails_closed():
    text = "Notify Võ Minh Ánh today. Võ Minh Ánh Smith"
    with pytest.raises(Failure, match="DETECTOR_UNAVAILABLE"):
        repeated_names(text, [hit(text, "Võ Minh Ánh"), hit(text, "Ánh Smith")])


@pytest.mark.parametrize("separator", [",", ";", " • ", " / ", "🔷", "\t", "\n", "|", "：", "—"])
def test_names_and_separators_do_not_cross(separator):
    name = "Võ Quang Bình"
    other = "Ana O’Neil-Smith"
    text = f"Notify {name}. {name}{separator}{other}"
    raw = [hit(text, name), hit(text, f"Quang Bình{separator}{other}")]
    groups = Policy(frozenset(), 3).build(text, repeated_names(text, raw))
    assert groups.preview == f"Notify [PERSON_1]. [PERSON_1]{separator}[PERSON_2]"
    assert groups.groups[1].value == other
    assert (
        restore(groups.preview, {g.placeholder: g.value for g in groups.groups}, len(text)) == text
    )


@pytest.mark.parametrize("value", ["A7/ZX", "ref-3:abc", "R2.D2", "β2::tag"])
def test_compact_alphanumeric_predictions_remain_fully_masked(value):
    text = f"Review {value} today"
    raw = [hit(text, value)]
    assert repeated_names(text, raw) == raw
    assert Policy(frozenset(), 1).build(text, raw).preview == "Review [PERSON_1] today"
