"""Evaluate synthetic regression cases and optional concurrent CPU workloads."""

import argparse
import json
import resource
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter

from app.gliner import MultilingualDetector
from benchmarks.compare import measure, percentiles

LABELS = ("person", "organization", "location", "job title", "product")


def profile(model, clients, iterations):
    for size in (1024, 4096, 16000):
        text = ("Please review the meeting notes. " * 500)[: size - 17] + " test@example.org"

        def timed(_):
            start = perf_counter()
            hits = model.detect(text, "auto")
            if not any(h.type == "EMAIL" and h.end == len(text) for h in hits):
                raise ValueError("Missing final email")
            return (perf_counter() - start) * 1000

        timed(None)
        with ThreadPoolExecutor(clients) as pool:
            samples = list(pool.map(timed, range(iterations)))
        yield dict(
            codepoints=len(text),
            clients=clients,
            iterations=iterations,
            peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            **percentiles(samples),
        )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--threads", type=int, default=2)
    p.add_argument("--batch", type=int, choices=range(1, 5), default=1)
    p.add_argument("--labels", type=int, choices=(1, 3, 4, 5), default=1)
    p.add_argument("--margin", type=float, default=0)
    p.add_argument("--clients", type=int, choices=(1, 2), default=1)
    p.add_argument("--iterations", type=int, default=0)
    args = p.parse_args()
    model = MultilingualDetector(
        intra_op_threads=args.threads,
        batch_size=args.batch,
        labels=LABELS[: args.labels],
        margin=args.margin,
    )
    cases = [json.loads(line) for line in Path("tests/synthetic_v3.jsonl").read_text().splitlines()]
    result = measure(cases, model)
    result["config"] = vars(args)
    if args.iterations:
        result["profile"] = list(profile(model, args.clients, args.iterations))
    result["peak_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
