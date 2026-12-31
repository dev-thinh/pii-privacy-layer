"""Run each adapter in a fresh process. Only aggregate measurements go to stdout."""

import argparse
import hashlib
import json
import math
import resource
import sys
import time
from collections import Counter, defaultdict

from benchmarks.evaluate_detection import scores
from benchmarks.make_corpus import OUTPUT

TYPES = (
    "PERSON",
    "EMAIL",
    "PHONE",
    "IP_ADDRESS",
    "BANK_ACCOUNT",
    "VN_TAX_ID",
    "VN_NATIONAL_ID",
    "MAC_ADDRESS",
    "SECRET",
    "CREDIT_CARD",
)
CORPUS_SHA = "55b97f532db775b953aea692aedda2bb7a4c0368874005bf6e8a55a5da5fbf58"


def build(name):
    if name == "multilingual":
        from app.gliner import MultilingualDetector

        return MultilingualDetector()
    if name == "direct":
        from app.detection import LocalDetector

        return LocalDetector()
    if name == "presidio":
        from benchmarks.presidio import Presidio

        return Presidio()
    from benchmarks.onnx_ner import OnnxDetector

    return OnnxDetector(name)


def percentiles(values):
    ordered = sorted(values)
    return {
        key: round(ordered[math.ceil(len(ordered) * p) - 1], 3)
        for key, p in (("p50", 0.5), ("p95", 0.95))
    }


def measure(cases, model):
    from app.core import Failure, Policy, restore

    timing = []
    counter = Counter()
    examples = Counter()
    groups = Counter()
    categories = Counter()
    policy = Policy(frozenset(), 512)
    cpu = time.process_time()
    for case in cases:
        category = case["category"]
        categories[category, "cases"] += 1
        text = case["text"]
        start = time.perf_counter()
        try:
            candidates = model.detect(text, "en")
        except Failure as exc:
            if exc.code != "DETECTOR_UNAVAILABLE":
                raise
            timing.append(1000 * (time.perf_counter() - start))
            examples["rejected"] += 1
            categories[category, "rejected"] += 1
            candidates = []
        else:
            timing.append(1000 * (time.perf_counter() - start))
            content = policy.build(text, candidates)
            mapping = {g.placeholder: g.value for g in content.groups}
            if restore(content.preview, mapping, 64000) != text:
                raise RuntimeError("Restoration mismatch")
        truth = set(map(tuple, case["expected"]))
        found = {(c.type, c.start, c.end) for c in candidates}
        for stat, items in (("tp", truth & found), ("fp", found - truth), ("fn", truth - found)):
            categories[category, stat] += len(items)
            for kind, a, b in items:
                counter[kind, stat] += 1
                counter["micro", stat] += 1
                if kind == "PERSON":
                    counter[case["category"], stat] += 1
                    if stat == "fn" and any(k == kind and s < b and e > a for k, s, e in found):
                        examples["partial_person"] += 1
        if found and not truth:
            examples["false_positive_controls"] += 1
        repeated = defaultdict(list)
        for k, a, b in truth:
            repeated[k, text[a:b]].append((k, a, b))
        for (kind, _), spans in repeated.items():
            if len(spans) > 1:
                groups[kind, "eligible"] += 1
                if all(span in found for span in spans):
                    groups[kind, "complete"] += 1
    return dict(
        cases=len(cases),
        roundtrips=len(cases) - examples["rejected"],
        rejected=examples["rejected"],
        by_category={
            category: {
                "cases": categories[category, "cases"],
                "rejected": categories[category, "rejected"],
                **scores(*(categories[category, stat] for stat in ("tp", "fp", "fn"))),
            }
            for category in sorted({r["category"] for r in cases})
        },
        cpu_s=round(time.process_time() - cpu, 4),
        latency_ms=percentiles(timing),
        partial_person=examples["partial_person"],
        false_positive_controls=examples["false_positive_controls"],
        repetitions={
            k: {m: groups[k, m] for m in ("eligible", "complete")}
            for k in TYPES
            if groups[k, "eligible"]
        },
        metrics={
            k: scores(*(counter[k, m] for m in ("tp", "fp", "fn")))
            for k in (*TYPES, "micro", *sorted({r["category"] for r in cases}))
        },
    )


def main(name, split):
    data = OUTPUT.read_bytes()
    if hashlib.sha256(data).hexdigest() != CORPUS_SHA:
        raise RuntimeError("Corpus changed")
    rows = [json.loads(line) for line in data.splitlines()]
    start = time.perf_counter()
    model = build(name)
    model.detect("Welcome Alice Smith.", "en")
    cold = time.perf_counter() - start
    result = dict(backend=name, sha256=CORPUS_SHA, cold_s=round(cold, 3))
    for part in ("dev", "test") if split == "all" else [split]:
        result[part] = measure([r for r in rows if r["split"] == part], model)
        print(part, result[part]["metrics"]["PERSON"], file=sys.stderr, flush=True)
    # Fixed length, one inference at a time. Do not count warmup.
    base = (
        "A request arrived from 192.0.2.5. Please confirm the meeting and update the review notes. "
    )
    sample = (base * 12)[:966] + " Please contact Maya Wright today."
    sample = sample.ljust(1000)
    assert len(sample) == 1000
    elapsed = []
    for i in range(22):
        start = time.perf_counter()
        model.detect(sample, "en")
        if i >= 2:
            elapsed.append(1000 * (time.perf_counter() - start))
    result["at_1000_ms"] = percentiles(elapsed)
    result["peak_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("name", choices=("direct", "presidio", "xlm", "gliner", "multilingual"))
    parser.add_argument("--split", choices=("dev", "test", "all"), default="all")
    args = parser.parse_args()
    print(json.dumps(main(args.name, args.split), indent=2))
