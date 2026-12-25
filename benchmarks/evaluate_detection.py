import json
import resource
import sys
import time
from collections import Counter
from math import ceil
from pathlib import Path


def scores(tp, fp, fn):
    def ratio(a, b):
        return round(a / b, 4) if b else None

    return dict(
        tp=tp,
        fp=fp,
        fn=fn,
        precision=ratio(tp, tp + fp),
        recall=ratio(tp, tp + fn),
        f1=ratio(2 * tp, 2 * tp + fp + fn),
    )


def evaluate(backend):
    start = time.perf_counter()
    if backend == "presidio":
        from benchmarks.presidio import Presidio as Model
    elif backend == "direct":
        from app.detection import LocalDetector as Model
    else:
        raise ValueError()
    model = Model()
    model.detect("Warm up", "en")
    cold = time.perf_counter() - start
    cases = list(map(json.loads, Path("tests/synthetic_v1.jsonl").read_text().splitlines()))
    counts = Counter()
    missed = []
    extra = []
    times = []
    cpu = time.process_time()
    for run in range(5):
        for case in cases:
            t = time.perf_counter()
            found = {(c.type, c.start, c.end) for c in model.detect(case["text"], "en")}
            times.append((time.perf_counter() - t) * 1000)
            if run:
                continue
            truth = set(map(tuple, case["expected"]))
            for key, items in [("tp", truth & found), ("fp", found - truth), ("fn", truth - found)]:
                for kind, _, _ in items:
                    counts[kind, key] += 1
                    counts["micro", key] += 1
                    if kind == "PHONE" and case["category"] in ("VN", "US", "GB"):
                        counts[case["category"], key] += 1
                    if kind == "PERSON" and case["category"] in ("vn", "accent"):
                        counts[case["category"], key] += 1
            if truth - found:
                missed.append(case["id"])
            if found - truth:
                extra.append(case["id"])
    times.sort()
    return dict(
        backend=backend,
        cases=len(cases),
        samples=len(times),
        cold_s=cold,
        cpu_s=time.process_time() - cpu,
        peak_kib=resource.getrusage(0).ru_maxrss,
        p50_ms=times[ceil(len(times) * 0.5) - 1],
        p95_ms=times[ceil(len(times) * 0.95) - 1],
        misses=missed,
        extra=extra,
        metrics={
            k: scores(*(counts[k, m] for m in ("tp", "fp", "fn")))
            for k in (
                "PERSON",
                "EMAIL",
                "PHONE",
                "IP_ADDRESS",
                "micro",
                "VN",
                "US",
                "GB",
                "vn",
                "accent",
            )
        },
    )


if __name__ == "__main__":
    print(json.dumps(evaluate(sys.argv[1]), indent=2))
