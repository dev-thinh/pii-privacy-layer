import pytest

from app.contracts import Failure, Patch
from app.core import Candidate, Policy, reject_reserved, restore
from app.detection import structured


@pytest.mark.parametrize(
    "text,expected",
    [
        ("version 1.2.3.4 or Chrome 14.0.0.1, section 2.1.3.4", []),
        ("Use :: for global scope ... add:: item", []),
        ("bind :: [::] ::1 fe80::1 2001:db8::", ["::", "::", "::1", "fe80::1", "2001:db8::"]),
        (
            "db:2001:db8::1 db:::1 1:192.168.1.1 127.0.0.1:8080:80 host.1:192.168.1.1",
            ["2001:db8::1", "::1", "192.168.1.1", "127.0.0.1", "192.168.1.1"],
        ),
        (
            "-alice@example.com alice@example.com-test a\u200blice@example.com git@github.com:org/repo.git",
            ["alice@example.com", "alice@example.com", "a\u200blice@example.com"],
        ),
        (
            "090.123.45.67 và (202) 555-0147 or 415-555-0199",
            ["090.123.45.67", "(202) 555-0147", "415-555-0199"],
        ),
        ("4111 1111 1111 1112", []),
    ],
)
def test_structured(text, expected):
    assert [text[c.start : c.end] for c in structured(text, "VN")] == expected


@pytest.mark.parametrize(
    "text,kind,value",
    [
        ("MST công ty là 0312345678", "VN_TAX_ID", "0312345678"),
        ("tài khoản Vietcombank 0912345678", "BANK_ACCOUNT", "0912345678"),
        ("CCCD: 001099123456", "VN_NATIONAL_ID", "001099123456"),
        ("CMND 123456789", "VN_NATIONAL_ID", "123456789"),
        ("card 4111 1111 1111 1111", "CREDIT_CARD", "4111 1111 1111 1111"),
        ("mac 00:1A:2B:3C:4D:5E", "MAC_ADDRESS", "00:1A:2B:3C:4D:5E"),
        (
            "postgres://admin:Sup3rS3cret!@10.0.0.5/db",
            "SECRET",
            "postgres://admin:Sup3rS3cret!@10.0.0.5",
        ),
        ("key sk-proj-1234567890abcdefghijk", "SECRET", "sk-proj-1234567890abcdefghijk"),
        ("Authorization: Bearer abcdefghijklmnop", "SECRET", "Bearer abcdefghijklmnop"),
    ],
)
def test_sensitive(text, kind, value):
    hits = structured(text, "VN")
    assert [(h.type, text[h.start : h.end]) for h in hits] == [(kind, value)]
    content = Policy(frozenset(), 20).build(text, hits)
    token = content.groups[0].placeholder
    with pytest.raises(Failure):
        reject_reserved(token)
    assert restore(content.preview, {token: value}, len(text)) == text


def test_markdown():
    text = "Please fill in [email] and [phone]. [IP address] [IP] [email](mailto:a@example.org)"
    reject_reserved(text)
    assert restore(text, {}, 500) == text


def test_review_adjust_and_protection():
    text = "Nguyễn Văn An, Nguyễn Văn. 10.0.0.1"
    policy = Policy(frozenset(), 10)
    hits = [
        Candidate("PERSON", 0, 10),
        Candidate("PERSON", 15, 25),
        Candidate("IP_ADDRESS", 27, 35),
    ]
    content = policy.build(text, hits)

    def edit(key, a, b, **kw):
        return Patch(version=1, adjust_spans=[dict(entity_id=key, start=a, end=b, **kw)])

    assert policy.patch(text, content, edit("e1", 0, 10)) == content
    updated = policy.patch(text, content, edit("e1", 0, 13))
    assert updated.preview == "[PERSON_1], [PERSON_2]. [IP_1]"
    assert updated.groups[0].source == "manual"
    for invalid in [
        edit("e1", 0, 18),
        edit("e1", 0, 8),
        edit("e2", 28, 35),
        edit("e2", 27, 35, type="PERSON"),
        edit("e1", 0, 12, span_index=3),
    ]:
        with pytest.raises(Failure):
            policy.patch(text, content, invalid)
    assert content.preview == "[PERSON_1] An, [PERSON_1]. [IP_1]"


def test_exact_nfc_separate_restore():
    import unicodedata

    from app.names import exact_repeats

    n = "Vũ Thanh Hải"
    t = n + ". " + unicodedata.normalize("NFD", n) + ". " + n + " Long."
    hits = exact_repeats(t, [Candidate("PERSON", 0, len(n), "ner", 0.95)])
    result = Policy(frozenset(), 10).build(t, hits)
    assert result.preview == "[PERSON_1]. [PERSON_2]. Vũ Thanh Hải Long."
    assert restore(result.preview, {g.placeholder: g.value for g in result.groups}, 100) == t


@pytest.mark.parametrize(
    "secret",
    [
        "AKIA" + "B1" * 8,
        "ghp_" + "ab12" * 8,
        "glpat-" + "xyz" * 7,
        "xoxb-" + "3456" * 6,
        "AIza" + "1b2c" * 8,
        "eyJhbGciOiJIUzI1NiJ9.eyJ4IjoxfQ.signature",
        "-----BEGIN RSA PRIVATE KEY-----\nZmFrZQ==\n-----END RSA PRIVATE KEY-----",
    ],
)
def test_secret_formats(secret):
    assert structured(secret, "VN") == [Candidate("SECRET", 0, len(secret))]


def test_field_context():
    t = '{"version":"1.2.3.4"} mac:00:1A:2B:3C:4D:5E Paul_192.168.1.1:'
    assert [(h.type, t[h.start : h.end]) for h in structured(t, "VN")] == [
        ("MAC_ADDRESS", "00:1A:2B:3C:4D:5E"),
        ("IP_ADDRESS", "192.168.1.1"),
    ]


def test_suggestions_are_unmasked_until_selected():
    from app.contracts import Suggestion
    from app.core import Detections

    proposal = Suggestion(start=0, end=4, score=0.4)
    policy = Policy(frozenset(), 4)
    content = policy.build("Maya called", Detections([], [proposal]))
    assert content.suggestions == (proposal,) and content.preview == "Maya called"
    patch = Patch(version=1, additional_entities=[{"type": "CUSTOM", "start": 0, "end": 4}])
    updated = policy.patch("Maya called", content, patch)
    assert not updated.suggestions and updated.preview == "[CUSTOM_1] called"


def test_multiple_overlap_and_invalid_ranges():
    from app.names import clean_people

    text = "Maya a@b.co Kim 10.0.0.1 An"
    fields = structured(text, "VN")
    result = clean_people(text, [Candidate("PERSON", 0, len(text))], fields)
    assert [text[h.start : h.end] for h in result] == ["Maya", "Kim", "An"]
    with pytest.raises(Failure, match="DETECTOR_UNAVAILABLE"):
        clean_people(text, [Candidate("PERSON", -1, len(text))], fields)
