import pytest

from app.contracts import Failure, Patch
from app.core import Candidate as C
from app.core import Policy, reject_reserved, restore

policy = Policy(frozenset(), 512)


@pytest.mark.parametrize(
    "bad",
    [
        "[PERSON",
        "[Person_1]",
        "[IP0",
        "[email]",
        "[REDACTED]",
        "[CUSTOM 1]",
        "[PHONE_01]",
        "[" * 16000 + "[IP_",
    ],
)
def test_reserved(bad):
    with pytest.raises(Failure):
        reject_reserved(bad)
    if bad != "[REDACTED]":
        with pytest.raises(Failure):
            restore(bad, {}, 100000)


def test_render():
    t = "ab abc ab [PERSONA] 🙂e\u0301"
    content = policy.build(t, [C("PERSON", 0, 2), C("PERSON", 0, 2), C("PERSON", 7, 9)])
    assert content.preview == "[PERSON_1] abc [PERSON_1] [PERSONA] 🙂e\u0301"
    assert (
        restore("[PERSON_1] [NOTE][REDACTED]", {"[PERSON_1]": "[IP_1]"}, 100)
        == "[IP_1] [NOTE][REDACTED]"
    )
    p = Patch(version=1, additional_entities=[dict(type="CUSTOM", start=len(t) - 2, end=len(t))])
    assert policy.patch(t, content, p).preview.endswith("🙂[CUSTOM_1]")


def test_overlap():
    assert policy.build("a@b.co", [C("PERSON", 0, 1), C("EMAIL", 0, 6)]).preview == "[EMAIL_1]"
    for c in [C("PHONE", 0, 2), C("PERSON", 1, 7), C("PERSON", -1, 1), C("PERSON", True, 2)]:
        with pytest.raises(Failure):
            policy.build("a@b.co!", [c, C("EMAIL", 0, 6)])
