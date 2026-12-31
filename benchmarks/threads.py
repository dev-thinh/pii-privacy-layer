"""Run once per thread count in a fresh Linux process. Report warm detector timings."""

import argparse
import json
import resource
import statistics
import time

from app.core import Candidate
from app.gliner import MultilingualDetector


def measure(threads, repeats):
    detector = MultilingualDetector(intra_op_threads=threads)
    text = ("task at test@example.org. " + "more words " * 1024)[:1024]
    expected = [Candidate("EMAIL", 8, 24)]
    samples = []
    for i in range(repeats + 2):
        start = time.perf_counter()
        result = detector.detect(text, "en")
        elapsed = (time.perf_counter() - start) * 1000
        if result != expected:
            raise RuntimeError("Unexpected detection")
        if i >= 2:
            samples.append(round(elapsed, 2))
    return {
        "threads": threads,
        "length": len(text),
        "warmups": 2,
        "samples_ms": samples,
        "median_ms": statistics.median(samples),
        "peak_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("threads", type=int, choices=range(1, 65))
    parser.add_argument("--repeats", type=int, default=10)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("Expected positive repeats")
    print(json.dumps(measure(args.threads, args.repeats)))
