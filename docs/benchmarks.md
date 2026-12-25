# Validation report

See the [current GLiNER FP16 measurements](multilingual.md). The rest of this page records historical spaCy runs. The current benchmark_api command uses GLiNER.

Local Linux measurements, December 25, 2026. Machine-readable aggregates are in [results](../benchmarks/results). No customer text, replies, identifiers or credentials are recorded.

## Reproduction

Install dev.txt as described in the README. Use the project root. Stop other instances on port 8000. Run sequentially with the same CPU settings.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python -m benchmarks.evaluate_detection direct > benchmarks/results/direct.json
python -m benchmarks.evaluate_detection presidio > benchmarks/results/presidio.json
python -m benchmarks.benchmark_api > /tmp/benchmark-api.json
```

Ubuntu 26.04.1 LTS x86-64, Intel Xeon E5-2690 v3 at 2.60 GHz, 16 logical CPUs available, MemTotal 31858396 KiB. No cgroup CPU quota or memory maximum reported. Shared environment, no CPU isolation. CPython 3.12.11. See [runtime metadata](../benchmarks/results/api.json), [versions](research.md) and dev.txt. Host processes, no GPU. Cold timings include process or model startup as specified below, with no OS cache flush.

## Exact-span detection

[28 synthetic cases](../tests/synthetic_v1.jsonl), 31 labeled occurrences. Both [direct](../benchmarks/results/direct.json) and [Presidio](../benchmarks/results/presidio.json) had these results. Score unique (type,start,end) sets per case before conflict resolution. Intersection gives TP, excess predictions FP and missing labels FN. Precision = TP/(TP+FP), recall = TP/(TP+FN), F1 = 2TP/(2TP+FP+FN). Zero denominators yield JSON null. CUSTOM is manual and unscored.

| Class | Labels | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| PERSON | 12 | 7 | 3 | 5 | .7000 | .5833 | .6364 |
| EMAIL | 7 | 7 | 0 | 0 | 1 | 1 | 1 |
| PHONE | 5 | 5 | 0 | 0 | 1 | 1 | 1 |
| IP_ADDRESS | 7 | 7 | 0 | 0 | 1 | 1 | 1 |
| Micro | 31 | 26 | 3 | 5 | .8966 | .8387 | .8667 |

The three unaccented Vietnamese-context sentences scored 3/4 person spans including the English co-mention Alice. Accented cases scored 1/3. Each subset had one false positive. Exact misses were Alice in case 2, May in 4, Nguyen Van An in 6, Nguyễn Văn An in 9 and Lê Minh in 11. Partial names in 6 and 9 count as both FP and FN. Case 25 also produced a spurious person from malformed IP text. VN phones were 3/3, US 1/1 and GB 1/1 with zero FP in these samples. This small set cannot establish safety on unseen text.

One separate Python process per adapter. Cold seconds cover imports through one warmup. Five sequential passes of 28 cases, 140 timed detections per backend. Score first pass only. CPU seconds use process_time across all passes, peak RSS uses Linux getrusage, latency uses nearest-rank wall clock.

| Backend | Cold s | CPU s | Peak KiB | p50 ms | p95 ms |
|---|---:|---:|---:|---:|---:|
| Direct | 1.801 | .815 | 140140 | 5.41 | 8.12 |
| Presidio | 1.829 | 1.206 | 143692 | 6.58 | 14.85 |

## API performance

Direct backend, one fresh Uvicorn worker. Launch to first successful health took **3.736 s** with 20 ms polling. HTTPX loopback requests with connection reuse. Per row, four warmup sessions then 40 measured sessions of five sequential operations each. Each flow detects a structured email, adds a four-character CUSTOM span, approves, echoes the approved preview for exact restoration and deletes. Length is original code points. Concurrency counts parallel sessions. All 800 measured requests succeeded, 0% errors in each row. The harness aborts on unexpected status, content mismatch or server log output. An overlapping preliminary rerun hit another starting server during warmup and was discarded. The reported run had exclusive port use.

Latencies are p50 / p95 milliseconds, nearest rank. Requests per second cover the entire measured loop. CPU seconds are server user + system ticks from /proc per row. Peak KiB is cumulative process VmHWM including initialization.

| Length | Concurrent | Detect | PATCH | Approve | Restore | DELETE | Req/s | CPU s | Peak KiB |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 128 | 1 | 22.96 / 26.27 | 5.45 / 7.74 | 4.73 / 5.66 | 4.71 / 5.86 | 3.44 / 4.22 | 118.30 | 1.37 | 151792 |
| 128 | 2 | 48.46 / 64.92 | 7.85 / 10.43 | 8.33 / 11.85 | 7.53 / 11.99 | 4.77 / 7.08 | 124.09 | 1.94 | 152420 |
| 1024 | 1 | 55.86 / 67.32 | 6.52 / 8.93 | 5.49 / 7.18 | 5.33 / 7.44 | 3.79 / 4.76 | 63.43 | 2.70 | 155536 |
| 1024 | 2 | 105.30 / 112.07 | 7.10 / 8.94 | 6.27 / 7.67 | 6.25 / 7.66 | 4.39 / 6.77 | 75.76 | 2.99 | 158652 |

Separate run with owner cap 2, TTL 2 seconds and sweep 1 second returned 429 on the third create, 404 on expired access after 3.1 seconds and 200 on a fresh create. Clock-injected tests separately check sweeping and expiry during commit. Suggested regression goals on comparable hardware are p95 detect below 150 ms at 1024 characters and two clients, no deterministic failures, and improving exact PERSON recall above 80% on a larger held-out set while tracking false positives. These are provisional engineering goals.

## Acceptance record

- **A01 FAILED at build, runtime NOT VERIFIED.** Docker 29.1.3 daemon with VFS failed docker build with “unshare: operation not permitted”. Podman 5.7.0 VFS failed to extract /etc/gshadow because the user namespace lacked GID 42. A diagnostic single-ID import with ownership squashing and chroot isolation reached RUN and failed setting supplementary groups. No final image, image size, Compose startup, engine healthcheck, engine offline run or host-without-Python workflow was verified. Compose YAML and loopback mapping were parsed. Reproduce on a host with working namespaces using both scripts/verify-container.sh commands in the README. Neither candidate has measured image bytes.
- **Partial packaging evidence.** In a separate copy of the extracted python:3.12.11-slim-bookworm filesystem, installed the runtime lock with pip, ran pip check and launched the container command in chroot as UID/GID 10001. Health, docs and the curl demo passed. This omits OCI isolation and layer construction. The project was supplied without Git metadata, so review used file inspection.
- **A02–A25 passed locally.** 33 pytest tests passed under `unshare -Urn .venv/bin/python -m pytest -q` with no external network. Two upstream deprecation warnings concerned Starlette's AnyIO portal alias and spaCy's Click parser import. A02 records the limitations above. tests/test_detection.py exercises real categories, malformed data and the exact full input boundary. tests/test_core.py checks independent rendering, overlap and token handling. tests/test_store.py covers A12, A19 and A20 with barriers, admission control and an injected clock. tests/test_api.py covers grouping, actions, Unicode, workflow, owner/version/state checks, rollback, limits, errors, logging, readiness and schema including real-model HTTP. The benchmark additionally probes malformed requests with server output captured.
- **Live clients passed.** scripts/demo.sh ran against the service. scripts/swagger.py ran the workflow in Chromium headless shell via Playwright 1.66.1, blocking non-loopback page requests and checking none were attempted. These were local runs outside Docker and Podman.

## Follow-up on repeated names

After adding request-local exact repetition handling, 42 tests passed in a network-isolated namespace, with the same two dependency warnings. Both detector adapters were rerun on the frozen 28 cases. All accuracy counts, misses and extra case IDs matched the original report. Timing and resource figures above refer to the initial build.

Two exploratory regression examples in tests/test_detection.py each repeat one synthetic Vietnamese name three times. Before this change, the model produced two exact spans per name, one partial span and one omission overall. The updated detector produced all six exact spans. These examples were used for development and are separate from the frozen evaluation. tests/test_names.py covers partial and missed spans, Unicode boundaries, structural conflicts and limits. The HTTP regression in tests/test_api.py verifies one group decision redacts all occurrences and excludes the token from restoration.

## Structured field isolation regression

The updated implementation passed 110 pytest tests with networking disabled. The real-model suite in tests/test_structured_boundaries.py covers six field orders across seven separators, exact token alignment, mixed records, and numeric email local parts. A seeded test generates 200 additional documents with four independently shuffled rows each. It checks all structured values and counts plus exact restoration. Before the final name-boundary fix 10 of these 200 documents failed. All 200 now pass. This is regression coverage, not an estimate of person recall.

Rerunning both adapters on the original 28 cases gave the same accuracy metrics reported above. The initial performance tables predate these refinements. Two synthetic long-form reports were also exercised through the running devbox socket. The support report produced 33 groups and 88 occurrences, and the audit report produced 40 groups and 80 occurrences. Both returned HTTP 200, preserved preview equality at approval, restored the exact original from the echoed preview twice and were deleted. Reversibility does not guarantee correct classification. The support report still classified a column header and a city as people.

## Field labels and phone delimiters

The offline suite passed 149 tests with the two previously recorded dependency warnings. New coverage includes labeled IP literals, invalid IPv6, phone wrappers, balanced area codes, grouping, the frozen corpus and scoring of rejected inputs. Ruff passed and uv verified the 71 installed packages. See the [second detector evaluation](detector-evaluation.md) for current detector measurements. The container limitations in A01 still apply.
