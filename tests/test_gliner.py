"""Production NER checks, independent of the comparison corpus."""

from secrets import token_hex
from time import perf_counter
import unicodedata

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import assets
from app.config import Settings
from app.core import Candidate
from app.gliner import MAX_IDS, MAX_WORDS, WIDTH, MultilingualDetector, windows, words
from app.main import create_app


def test_window_coverage():
    pieces = [[1] * (1 + i % 6) for i in range(3200)]
    slices = list(windows(pieces, 507))
    assert slices[0][0] == 0 and slices[-1][1] == len(pieces)
    for a, b in slices:
        assert a < b <= a + MAX_WORDS
        assert sum(map(len, pieces[a:b])) <= 507
    for (_, b), (a, c) in zip(slices, slices[1:]):
        assert b - a >= WIDTH and c > b
    assert list(windows([[1] * 507, [2] * 507, [3]], 507)) == [(0, 1), (1, 2), (2, 3)]


def test_combining_sequences_reference_original():
    original = "🙂 " + unicodedata.normalize("NFD", "Phạm Thùy Linh")
    tokens = list(words(original))
    assert [w for _, _, w in tokens] == ["🙂", "Phạm", "Thùy", "Linh"]
    assert original[tokens[1][0] : tokens[-1][1]] == original[2:]


def test_missing_or_corrupt_assets_fail_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(assets, "ROOT", tmp_path)
    (tmp_path / "model_fp16.onnx").write_bytes(b"bad model")
    settings = Settings((token_hex(), token_hex()))
    with TestClient(create_app(settings)) as client:
        assert client.get("/health").status_code == 503
        result = client.post(
            "/v1/detect",
            json={"text": "Test"},
            headers={"Authorization": "Bearer " + settings.tokens[0]},
        )
        assert result.status_code == 503
        assert result.json()["error"]["code"] == "DETECTOR_UNAVAILABLE"


@pytest.fixture(scope="module")
def detector():
    return MultilingualDetector()


def test_nonfinite_output_is_not_a_clean_result(detector, monkeypatch):
    def invalid(*args):
        return [np.full((1, 1, WIDTH, 1), np.nan)]

    monkeypatch.setattr(detector.model, "run", invalid)
    with pytest.raises(ValueError):
        detector.detect("test", "en")


def test_single_long_word_is_not_truncated(detector):
    text = "abcde" * 3200
    pieces, offsets = detector._encode(text)
    assert len(pieces) > 1
    assert all(pair == (0, len(text)) for pair in offsets)
    assert sum(map(len, pieces)) == len(
        detector.tokenizer.encode(text, add_special_tokens=False).ids
    )
    assert max(map(len, pieces)) + len(detector.prefix) + len(detector.suffix) <= MAX_IDS


def test_real_window_boundary_and_full_length(detector):
    # Place a name over the first window seam in a document at the input limit.
    start = "Please contact Elena Novak. "
    body = "The meeting minutes are ready for review. "
    end = " Please email Martin Brooks at team@example.org."
    text = start + (body * 400)[: 16000 - len(start) - len(end)] + end
    pieces, offsets = detector._encode(text)
    budget = MAX_IDS - len(detector.prefix) - len(detector.suffix)
    _, boundary = next(windows(pieces, budget))
    pos = offsets[boundary - 1][0]
    insert = "Maya Williams replied. "
    text = text[:pos] + insert + text[pos + len(insert) :]
    assert len(text) == 16000
    now = perf_counter()
    result = detector.detect(text, "en")
    print("16k elapsed seconds", round(perf_counter() - now, 3))
    for name in ("Elena Novak", "Maya Williams", "Martin Brooks"):
        index = text.index(name)
        assert Candidate("PERSON", index, index + len(name)) in result
    assert result[-1].type == "EMAIL" and result[-1].end == 15999


def test_vietnamese_different_full_names(detector):
    names = ("Vũ Thanh Hải", "Vũ Thanh Hà")
    text = f"{names[0]} called {names[1]}."
    assert [text[c.start : c.end] for c in detector.detect(text, "en")] == list(names)


def test_real_multiline_roundtrip(detector):
    from app.core import Policy, restore

    text = "Participants:\r\n  • Trần Thanh Vy\r\n  • Đào Hải Nam\r\n  • Bùi Khánh Duy\r\n  • Đỗ Ngọc Huyền\r\n\nContact Trần Thanh Vy at team@example.org."
    hits = detector.detect(text, "en")
    review = Policy(frozenset(), 32).build(text, hits)
    assert review.preview == (
        "Participants:\r\n  • [PERSON_1]\r\n  • [PERSON_2]\r\n  • [PERSON_3]\r\n  • [PERSON_4]"
        "\r\n\nContact [PERSON_1] at [EMAIL_1]."
    )
    assert (
        restore(review.preview, {g.placeholder: g.value for g in review.groups}, len(text)) == text
    )
