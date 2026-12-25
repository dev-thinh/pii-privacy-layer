"""Deterministic multiline evaluation, separate from the v2 template suite."""

import argparse
import hashlib
import json
import random
import resource
import time
import unicodedata

from app.core import resolve
from app.detection import structured
from app.gliner import MAX_IDS, MAX_WORDS, MultilingualDetector
from benchmarks.compare import measure
from benchmarks.make_corpus import annotate, EN_FIRST, EN_LAST, VN_FIRST, VN_LAST, VN_MID


class SinglePass(MultilingualDetector):
    """Pre-list pipeline for this suite. Inputs must fit one window."""

    def detect(self, text, language):
        spans = structured(text, self.region)
        with self.lock:
            spans.extend(self._names(text))
        return resolve(text, spans)


def cases(seed=1953):
    rng = random.Random(seed)

    def pick(pool):
        return rng.choice(pool[1].split())

    for i in range(24):
        values = {}
        category = ("list_vn", "list_en", "list_mixed", "list_controls")[i % 4]
        rows = []
        separator = ("\n", "\r\n")[i // 4 % 2]
        for j in range(10):
            if category == "list_controls":
                rows.append(
                    (
                        "Network Operations",
                        "New Zealand",
                        "Annual Review",
                        "System Settings",
                        "Hong Kong",
                        "North America",
                        "South Africa",
                        "Release Notes",
                        "Financial Planning",
                        "San Francisco",
                    )[(j + i // 4) % 10]
                )
                continue
            if category == "list_vn" or (category == "list_mixed" and j % 2):
                value = " ".join(map(pick, (VN_LAST, VN_MID, VN_FIRST)))
            else:
                value = pick(EN_FIRST) + " " + pick(EN_LAST)
            if j == 1:
                value = values["n0"][1] + " " + pick(VN_FIRST if category == "list_vn" else EN_LAST)
            if j == 5:
                value = unicodedata.normalize("NFD", value)
            values[f"n{j}"] = ("PERSON", value)
            rows.append("{n" + str(j) + "}")
        if i // 4 % 3 == 1:
            rows.insert(5, "")
        if i // 4 % 3 == 2:
            rows = ["  • " + row for row in rows]
        template = "Review the following entries for the quarterly report.\n\n" + separator.join(
            rows
        )
        if values:
            template += "\n\nYesterday {n0} met {n1}. Please call {n5} and {n9}."
        template += f"\n\nBatch {i + 1}. Retain the original order."
        text, expected = annotate(template, values)
        yield dict(id=i + 1, text=text, expected=expected, category=category)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--seed", type=int, default=1953)
    args = parser.parse_args()
    rows = list(cases(args.seed))
    start = time.perf_counter()
    detector = (SinglePass if args.baseline else MultilingualDetector)()
    cold = time.perf_counter() - start
    for case in rows:
        pieces, _ = detector._encode(case["text"])
        if (
            len(pieces) > MAX_WORDS
            or sum(map(len, pieces)) + len(detector.prefix) + len(detector.suffix) > MAX_IDS
        ):
            raise ValueError("List comparison expects single-window inputs")
    print(
        json.dumps(
            dict(
                sha256=hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest(),
                cold_s=round(cold, 3),
                test=measure(rows, detector),
                peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            ),
            indent=2,
        )
    )
