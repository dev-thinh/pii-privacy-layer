import pytest

from app.core import resolve
from app.detection import LocalDetector, structured


@pytest.mark.parametrize(
    "text,values",
    [
        (
            "([2001:db8::1]:80), ::1. 192.0.2.5:90 203.0.113.4/24",
            ["2001:db8::1", "::1", "192.0.2.5", "203.0.113.4"],
        ),
        ("256.0.0.1, 2001:::2, +1 111 111 1111, invalid@foo, a..b@example.org", []),
        ("Call 0912 345 678 or +1 202-555-0147.", ["0912 345 678", "+1 202-555-0147"]),
        ("<a+tag@example.org>.", ["a+tag@example.org"]),
    ],
)
def test_validation(text, values):
    assert [text[c.start : c.end] for c in resolve(text, structured(text, "VN"))] == values


def test_real_model():
    detector = LocalDetector()
    for value, kind in [
        ("Alice Smith", "PERSON"),
        ("alpha@example.org", "EMAIL"),
        ("+1 202-555-0147", "PHONE"),
        ("192.0.2.1", "IP_ADDRESS"),
        ("2001:db8::1", "IP_ADDRESS"),
    ]:
        text = f"Yesterday I met {value} at work."
        assert (kind, value) in [
            (c.type, text[c.start : c.end]) for c in detector.detect(text, "en")
        ]
    text = "a " * 7995 + " x@abc.org"
    assert len(text) == 16000
    assert any(c.end == 16000 for c in detector.detect(text, "en"))


def test_real_repeated_names():
    detector = LocalDetector()
    for name in ("Trần Minh Quân", "Nguyễn Văn Sơn"):
        text = f"I met {name} today. {name} sent the files. Please thank {name} for the update."
        found = detector.detect(text, "en")
        assert [text[c.start : c.end] for c in found if c.type == "PERSON"] == [name] * 3


def test_email_internal_apostrophe():
    text = "To: <sam.o'neal@example.org>, 'other@example.com'."
    assert [text[c.start : c.end] for c in structured(text, "VN")] == [
        "sam.o'neal@example.org",
        "other@example.com",
    ]


@pytest.mark.parametrize("label", ["IP", "source", "client_ip", "target42", "proxy"])
@pytest.mark.parametrize(
    "literal", ["192.0.2.20", "fe80::1", "2001:db8::42", "::1", "::ffff:192.0.2.44"]
)
def test_label_is_not_part_of_ip(label, literal):
    text = f"🙂 {label}:{literal};"
    assert [text[c.start : c.end] for c in structured(text, "VN")] == [literal]


def test_label_preserves_ports_and_rejects_invalid_ipv6():
    text = "node:192.0.2.1:443, 2001:db8:::2 fe80::1%eth0 bad:::123 12345::abcd"
    assert [text[c.start : c.end] for c in structured(text, "VN")] == ["192.0.2.1", "fe80::1"]


@pytest.mark.parametrize("number", ["+44 20 7946 0958", "+1 (202) 555-0147", "0912 345 678"])
@pytest.mark.parametrize("pair", ["()", "[]", "{}"])
def test_phone_wrapper_preserves_exact_group(number, pair):
    from app.core import Policy

    text = f"Call {pair[0]}{number}{pair[1]} or {number}."
    review = Policy(frozenset(), 2).build(text, structured(text, "VN"))
    assert review.preview == f"Call {pair[0]}[PHONE_1]{pair[1]} or [PHONE_1]."
    assert review.groups[0].value == number


def test_phone_local_area_code():
    text = "Call (202) 555-0147 today."
    assert [text[c.start : c.end] for c in structured(text, "US")] == ["(202) 555-0147"]


@pytest.mark.parametrize("label", ["db", "add", "feed", "A2", "DEAD"])
@pytest.mark.parametrize("suffix", ["...", ":443", ":443...", "…"])
def test_hex_label_and_punctuation(label, suffix):
    text = f"🙂 {label}:192.0.2.5{suffix} alice@example.com..."
    assert [(c.type, text[c.start : c.end]) for c in structured(text, "VN")] == [
        ("IP_ADDRESS", "192.0.2.5"),
        ("EMAIL", "alice@example.com"),
    ]


def test_no_ipv4_suffix_extraction_from_malformed_literals():
    text = "db:256.0.0.1... db:192.0.2.1.5 2001:db8:192.0.2.1 bad:::192.0.2.1 a@a..com..."
    assert structured(text, "VN") == []
