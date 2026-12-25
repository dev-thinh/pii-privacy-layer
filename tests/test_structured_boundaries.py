"""Cross-format coverage for the real NER and structured recognizers."""

from itertools import permutations

import pytest

from app.core import Candidate, Policy, restore
from app.detection import LocalDetector, _person_document

FIELDS = (
    ("EMAIL", "support.team+tag@sub.example.org"),
    ("PHONE", "+44 20 7946 0958"),
    ("IP_ADDRESS", "2001:db8::42"),
)


@pytest.fixture(scope="module")
def detector():
    return LocalDetector()


@pytest.mark.parametrize("separator", [",", ";", "|", "\t", "\r\n", "  ", " • "])
@pytest.mark.parametrize("order", list(permutations(FIELDS)))
def test_field_permutations(detector, separator, order):
    # Every field order must survive tokenization, rendering and restoration.
    text = "🙂 e\u0301\n" + separator.join(["Anna Lane", *(v for _, v in order), "Review"])
    found = detector.detect(text, "en")
    expected = {
        Candidate(kind, text.index(value), text.index(value) + len(value)) for kind, value in order
    }
    assert {c for c in found if c.type != "PERSON"} == expected
    for name in (c for c in found if c.type == "PERSON"):
        assert all(name.end <= field.start or field.end <= name.start for field in expected)
    content = Policy(frozenset(), 512).build(text, found)
    assert all(value not in content.preview for _, value in order)
    assert (
        restore(content.preview, {g.placeholder: g.value for g in content.groups}, len(text))
        == text
    )


def test_exact_token_boundaries_inside_single_token(detector):
    text = "🌐\nAlex|192.0.2.1|2001:db8::2|Jules\t  e\u0301"
    spans = []
    for ip in ("192.0.2.1", "2001:db8::2"):
        start = text.index(ip)
        spans.append(Candidate("IP_ADDRESS", start, start + len(ip)))
    doc = _person_document(detector.nlp, text, spans)
    assert doc.text == text
    # Every blocked token is inside a validated field, with no excess characters.
    blocked = {
        i
        for token in doc
        if token.ent_iob_ == "B"
        for i in range(token.idx, token.idx + len(token))
    }
    assert blocked == {i for c in spans for i in range(c.start, c.end)}


def test_repeated_name_beside_mixed_records(detector):
    name = "Maya Patel"
    email = "maya.patel@example.co.uk"
    phone = "+44 20 7946 0958"
    text = (
        f"Please call {name} today.\n"
        f"From: {name} <{email}>\n"
        f"{name},{email},{phone},Support\n"
        f"[09:10] {name}: {phone} ✅\n"
        "src=192.0.2.1:443 | dst=[2001:db8::42]:8080"
    )
    found = detector.detect(text, "en")
    content = Policy(frozenset(), 512).build(text, found)
    counts = {g.value: len(g.spans) for g in content.groups}
    for value in [name, email, phone, "192.0.2.1", "2001:db8::42"]:
        assert counts[value] == text.count(value)
    assert (
        restore(content.preview, {g.placeholder: g.value for g in content.groups}, len(text))
        == text
    )


@pytest.mark.parametrize("local", ["192.0.2.1", "0912345678", "ops+2025550147"])
def test_numeric_email_local_part_is_atomic(detector, local):
    email = local + "@example.org"
    text = f"🙂 {email} | 0912 345 678  192.0.2.1"
    assert [
        (c.type, text[c.start : c.end]) for c in detector.detect(text, "en") if c.type != "PERSON"
    ] == [("EMAIL", email), ("PHONE", "0912 345 678"), ("IP_ADDRESS", "192.0.2.1")]


def test_seeded_mixed_records(detector):
    """200 reproducible documents with independently shuffled fields per row."""
    from random import Random

    rng = Random(1002)
    policy = Policy(frozenset(), 512)
    for _ in range(200):
        name = rng.choice(
            [
                "Lê Quang Bình",
                "Hà Linh Mai",
                "Dylan Hayes",
                "Nora O'Neil",
                "Martin Diaz",
                "Đỗ Hồng Anh",
            ]
        )
        email = rng.choice(
            ["team.member+audit@example.org", "a.b@example.test", "a.o'neil@example.net"]
        )
        phone = rng.choice(["+44 20 7946 0958", "0912 345 678", "+1 (202) 555-0147"])
        ip = rng.choice(["192.0.2.123", "2001:db8::1", "::ffff:192.0.2.15"])
        rows = [f"Please send a copy to {name}."]
        for _ in range(4):
            separator = rng.choice([",", "  ", "\t", ";", " | ", " • ", "\n"])
            fields = [name, phone, email, ip]
            rng.shuffle(fields)
            rows.append("🔷 " + separator.join(fields) + " ✅")
        text = "\n".join(rows)
        content = policy.build(text, detector.detect(text, "en"))
        for kind, value in [("PHONE", phone), ("EMAIL", email), ("IP_ADDRESS", ip)]:
            assert any(
                g.type == kind and g.value == value and len(g.spans) == 4 for g in content.groups
            )
        assert (
            restore(content.preview, {g.placeholder: g.value for g in content.groups}, len(text))
            == text
        )
