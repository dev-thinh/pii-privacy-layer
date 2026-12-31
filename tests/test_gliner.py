"""Production NER checks, independent of the comparison corpus."""

import unicodedata
from secrets import token_hex
from time import perf_counter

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


@pytest.mark.parametrize("separator", [",", " | ", "\r\n", "\t", " • "])
def test_production_structured_boundaries(detector, separator):
    from app.core import Policy, restore

    fields = [
        ("EMAIL", "support.team+tag@sub.example.org"),
        ("IP_ADDRESS", "192.0.2.5"),
        ("PHONE", "+44 20 7946 0958"),
        ("IP_ADDRESS", "::ffff:192.0.2.1"),
    ]
    text = separator.join(
        [
            "🙂 e\u0301 Maya Patel",
            fields[0][1] + "...",
            "db:192.0.2.5:443",
            fields[2][1],
            fields[3][1] + "...",
        ]
    )
    hits = detector.detect(text, "en")
    assert [(h.type, text[h.start : h.end]) for h in hits if h.type != "PERSON"] == fields
    review = Policy(frozenset(), 32).build(text, hits)
    assert all(value not in review.preview for _, value in fields)
    assert (
        restore(review.preview, {g.placeholder: g.value for g in review.groups}, len(text)) == text
    )


def test_repeated_vietnamese_name_with_email_ellipsis_and_db_port(detector):
    from app.core import Policy, restore

    text = (
        "Nguyễn Văn An contacted Trần Thị Mai at mai@example.com... "
        "Server db:192.168.1.1:5432. Phone 0912345678. Nguyễn Văn An will respond tomorrow."
    )
    review = Policy(frozenset(), 32).build(text, detector.detect(text, "en"))
    assert review.preview == (
        "[PERSON_1] contacted [PERSON_2] at [EMAIL_1]... "
        "Server db:[IP_1]:5432. Phone [PHONE_1]. [PERSON_1] will respond tomorrow."
    )
    assert (
        restore(review.preview, {g.placeholder: g.value for g in review.groups}, len(text)) == text
    )


def test_vietnamese_context_and_signature(detector):
    from app.core import Policy, restore

    text = (
        "Kính gửi anh Nguyễn Văn An và chị Nguyễn Thị Ánh, hôm qua tôi đã trao đổi với anh "
        "Nguyễn Văn Anh tại văn phòng Công ty FPT ở Hà Nội. Anh An đề nghị liên hệ với "
        "Trần Minh Đức qua email duc.tran+work@example.com hoặc số điện thoại 0912 345 678. "
        "Trong khi đó, Nguyễn Văn Anh phụ trách máy chủ db:10.10.20.30:3306 và Nguyễn Văn An "
        "quản lý máy chủ dự phòng 172.16.0.5. Vui lòng gửi báo cáo cho Nguyễn Thị Ánh trước "
        "17:30 ngày 25/12/2026. Xin cảm ơn. Trân trọng, Lê Hoàng Phúc."
    )
    hits = detector.detect(text, "en")
    assert len(hits) == 13
    assert [text[h.start : h.end] for h in hits if h.type == "PERSON"] == [
        "Nguyễn Văn An",
        "Nguyễn Thị Ánh",
        "Nguyễn Văn Anh",
        "An",
        "Trần Minh Đức",
        "Nguyễn Văn Anh",
        "Nguyễn Văn An",
        "Nguyễn Thị Ánh",
        "Lê Hoàng Phúc",
    ]
    review = Policy(frozenset(), 32).build(text, hits)
    assert "Anh [PERSON_4] đề nghị" in review.preview
    assert review.preview.endswith("Trân trọng, [PERSON_6].")
    assert (
        restore(review.preview, {g.placeholder: g.value for g in review.groups}, len(text)) == text
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Hôm nay tôi gặp chị Trịnh Hồng Lan tại văn phòng. Chị Lan đã nhận đủ hồ sơ. Thân mến, Phan Minh Quân.",
            ["Trịnh Hồng Lan", "Lan", "Phan Minh Quân"],
        ),
        (
            "Tôi gửi anh Lý Minh Duy tài liệu rồi. Anh Duy phản hồi nhé. Kính thư, Hồ Khánh Vy.",
            ["Lý Minh Duy", "Duy", "Hồ Khánh Vy"],
        ),
        ("Talk to John May. We move to May next year.", ["John May"]),
        (
            "Xin gửi anh Đặng Văn Hùng báo cáo mới nhất. Trân trọng, Ban Giám Đốc.",
            ["Đặng Văn Hùng"],
        ),
    ],
)
def test_local_name_context(detector, text, expected):
    assert [text[h.start : h.end] for h in detector.detect(text, "en")] == expected


def test_standalone_chat_names(detector):
    from app.core import Policy, restore

    text = (
        "Ê hôm qua mình có nhắn cho Nguyễn Tuấn Kiệt rồi mà chưa thấy trả lời. "
        "Bạn thử hỏi Kiệt xem sao nhé. À còn bạn Lâm Gia Hân nữa, Hân bảo là chiều nay "
        "sẽ gửi file cho mình qua han.lam@example.com. Nếu cần gấp thì gọi 0938123456 "
        "hoặc nhắn cho chị Hoàng Thị Thu Trang qua số 0909 876 543. Chị Trang đang làm "
        "ở Shopee, gần khu vực Quận 7, TP.HCM. Mà nhớ đừng gửi nhầm cho Nguyễn Tuấn Khang "
        "nha, hai người này khác nhau đó. Server hôm trước Kiệt cấu hình có IP "
        "192.168.0.105:8080, còn con server test là 10.20.30.40. Bạn giúp mình soạn một "
        "tin nhắn nhắc mọi người hoàn thành công việc trước 5 giờ chiều thứ Sáu tuần này "
        "được không?"
    )
    hits = detector.detect(text, "en")
    assert len(hits) == 13
    assert [text[h.start : h.end] for h in hits if h.type == "PERSON"] == [
        "Nguyễn Tuấn Kiệt",
        "Kiệt",
        "Lâm Gia Hân",
        "Hân",
        "Hoàng Thị Thu Trang",
        "Trang",
        "Nguyễn Tuấn Khang",
        "Kiệt",
    ]
    review = Policy(frozenset(), 32).build(text, hits)
    assert review.preview.count("[PERSON_2]") == 2
    assert (
        restore(review.preview, {g.placeholder: g.value for g in review.groups}, len(text)) == text
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Tôi đã gặp Nguyễn Văn Nam. Nam sẽ trả lời. Hẹn gặp lại tại Việt Nam.",
            ["Nguyễn Văn Nam", "Nam"],
        ),
        ("Tôi gặp anh Lê Minh Đức. Tôi đến nước Đức tuần tới.", ["Lê Minh Đức"]),
        ("Tôi gặp Lê Hoàng Hà tại Hà Nội. Hôm nay Hà sẽ gọi lại.", ["Lê Hoàng Hà", "Hà"]),
        ("Tôi gặp Nguyễn Văn An. Chúng tôi đến An Giang.", ["Nguyễn Văn An"]),
        ("Tôi gặp Trần Thanh Bình. Tôi đến Bình Dương.", ["Trần Thanh Bình"]),
        ("Tôi gặp Lê Minh Huy. Chiều nay nhắn cho Huy nhé.", ["Lê Minh Huy", "Huy"]),
    ],
)
def test_standalone_person_or_place(detector, text, expected):
    assert [text[h.start : h.end] for h in detector.detect(text, "en")] == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        (
            "Contact Dr. alice@example.com or Mr. 192.168.1.1 or Mrs. john.doe@corp.com.",
            "Contact Dr. [EMAIL_1] or Mr. [IP_1] or Mrs. [EMAIL_2].",
        ),
        (
            "Signed by: Nguyễn_Văn_An_0912345678 and JohnDoe192.168.1.1.",
            "Signed by: [PERSON_1]_[PHONE_1] and [PERSON_2][IP_1].",
        ),
        (
            "🔎 Isabel O’Grant | Phan Hải Trang | Isabel O’Grant",
            "🔎 [PERSON_1] | [PERSON_2] | [PERSON_1]",
        ),
    ],
)
def test_regression_preview(detector, text, expected):
    from app.core import Policy, restore

    review = Policy(frozenset(), 32).build(text, detector.detect(text, "auto"))
    assert review.preview == expected
    assert (
        restore(review.preview, {g.placeholder: g.value for g in review.groups}, len(text)) == text
    )


def test_batched_local_evidence(detector, monkeypatch):
    monkeypatch.setattr(detector, "batch_size", 3)
    for text, expected in [
        (
            "Alice Smith ... Alice will reply ... Bob Jones. Bob is waiting.",
            ["Alice Smith", "Alice", "Bob Jones", "Bob"],
        ),
        (
            "Tôi gặp Nguyễn Văn An và Lê Thị Mai. Chúc anh An bình an. Hẹn gặp chị Mai vào ngày mai.",
            ["Nguyễn Văn An", "Lê Thị Mai", "An", "Mai"],
        ),
        (
            "Dr. John Smith met with Mr. Smith ... Ms. Emily Davis called Mrs. Davis.",
            ["John Smith", "Smith", "Emily Davis", "Davis"],
        ),
        (
            "Trần Minh Đức và Hoàng Thị Thu Trang. Minh Đức phụ trách backend còn Thu Trang phụ trách QA.",
            ["Trần Minh Đức", "Hoàng Thị Thu Trang", "Minh Đức", "Thu Trang"],
        ),
        ("def get_user(alice_id, bob_name)", []),
    ]:
        assert [text[h.start : h.end] for h in detector.detect(text, "auto")] == expected
