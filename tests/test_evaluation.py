import hashlib
import json
from collections import Counter, defaultdict

from app.core import Candidate, Failure
from benchmarks.compare import CORPUS_SHA, measure
from benchmarks.make_corpus import OUTPUT, generate


def test_frozen_corpus():
    data = OUTPUT.read_bytes()
    assert hashlib.sha256(data).hexdigest() == CORPUS_SHA
    rows = [json.loads(line) for line in data.splitlines()]
    assert rows == list(generate())
    assert len({r["text"] for r in rows}) == len({r["id"] for r in rows}) == 500
    assert Counter((r["split"], r["category"]) for r in rows) == {
        (split, category): count
        for split, count in (("dev", 20), ("test", 80))
        for category in ("english", "vn", "controls", "unicode", "records")
    }
    names = defaultdict(set)
    for row in rows:
        cursor = 0
        for kind, left, right in row["expected"]:
            assert cursor <= left < right <= len(row["text"])
            cursor = right
            if kind == "PERSON":
                names[row["split"]].add(row["text"][left:right])
    assert names["dev"].isdisjoint(names["test"])


def test_partial_prediction_and_failure_count_as_misses():
    class Detector:
        def detect(self, text, language):
            if text == "Test":
                raise Failure("DETECTOR_UNAVAILABLE")
            return [Candidate("PERSON", 0, 3), Candidate("PERSON", 9, 17)]

    result = measure(
        [
            dict(
                text="Sam Hill Sam Hill",
                category="english",
                expected=[("PERSON", 0, 8), ("PERSON", 9, 17)],
            ),
            dict(text="Test", category="english", expected=[("PERSON", 0, 4)]),
        ],
        Detector(),
    )
    stats = result["metrics"]["PERSON"]
    assert (stats["tp"], stats["fp"], stats["fn"]) == (1, 1, 2)
    assert result["partial_person"] == result["roundtrips"] == result["rejected"] == 1
    assert result["repetitions"]["PERSON"] == {"eligible": 1, "complete": 0}
