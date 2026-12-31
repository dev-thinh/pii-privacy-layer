# GLiNER multi-v2.1 FP16 validation

This report covers the original FP16 rollout. See the [subsequent list evaluation and development history](qua-trinh-phat-trien.md) for the current multiline behavior and validation.

The API uses the local CPU model in [app/gliner.py](../app/gliner.py). The previous spaCy adapter remains a research baseline. API fields and the English language setting are unchanged. No user prompts, person dictionaries, customer labels or exclusion lists are used for classification. A fixed synthetic probe verifies all four recognizers at startup.

## Installation and isolation

Install the runtime lock and run `python -m scripts.prepare_model` once as the service user. The Dockerfile does this at build time. The [manifest](../app/assets.py) pins revision 6ddaeb9413b0e71ad8457da1aab378a165b24058 and SHA-256 digests of the 579,717,643-byte graph and 16,331,948-byte tokenizer. Use a private cache directory. Each startup rechecks both files without downloading anything. On failure the API remains unavailable. Stop the service, rerun preparation with network access and restart. The detector uses ONNX Runtime 1.23.2 with SimplifiedLayerNormFusion disabled because that optimization failed to initialize this graph. Model weights stay in the cache and the built image.

[Upstream GLiNER](https://huggingface.co/urchade/gliner_multi-v2.1) identifies Apache 2.0. The [community conversion](https://huggingface.co/onnx-community/gliner_multi-v2.1) lacks a separate verified licensing declaration. Verify permissions and include licenses, attribution, applicable notices and change records before redistributing an image. See [library provenance](detector-evaluation.md#research-assets).

## Exact matching

Measured on the [same synthetic set](detector-evaluation.md) with networking disabled. The 100 development cases and 400 test cases have separate names and templates. Earlier candidate results were already known when this adapter was designed. This is a regression comparison and cannot establish performance on unseen customer traffic. The 128 Vietnamese labels below represent names in English sentences. Vietnamese conversation quality remains unverified.

| Test metric | Previous direct spaCy | GLiNER FP16 |
|---|---:|---:|
| PERSON TP / FP / FN | 301 / 97 / 275 | 505 / 0 / 71 |
| Precision / recall / F1 | .7563 / .5226 / .6181 | 1 / .8767 / .9343 |
| Vietnamese names | 56/128 | 120/128 |
| English names | 90/128 | 122/128 |
| Unicode and lookalikes | 118/240 | 183/240 |
| Structured record names | 37/80 | 80/80 |
| All occurrences of repeated names detected | 45/96 | 87/96 |
| Negative controls flagged | 9/80 | 0/80 |
| Micro TP / FP / FN | 549 / 97 / 275 | 753 / 0 / 71 |
| Micro precision / recall / F1 | .8498 / .6663 / .7469 | 1 / .9138 / .9550 |

Both recovered 88/88 email, 80/80 phone and 80/80 IP labels with no extra structured predictions. All 400 previews round-tripped exactly, with zero rejections. Missing names stay visible even if the preview restores perfectly. The provisional 90% PERSON recall goal is unmet. The new pipeline uses NFC for prediction only, windowed inference and no prefix propagation. The results measure these changes together.

## Performance

Measured on December 25, 2026 in the same [shared environment](benchmarks.md), one model thread, single worker, no external network. The two benchmarks overlapped for part of their runs. OS caches were not flushed. The [detector run](../benchmarks/results/v2/multilingual.json) took 11.751 s to first prediction and 183.33 CPU seconds for test scoring. Peak RSS was 1,590,236 KiB. The 1,000-character sample took 1,852 / 2,091 ms p50 / p95 after two warmups over 20 iterations. This exceeds the provisional one-second goal. The model trades latency for improved exact detection.

The [loopback run](../benchmarks/results/v2/api.json) reached HTTP readiness after 21.64 seconds. Each row had four warmups and six measured workflows with five HTTP requests each. P95 here is the slowest of six requests per endpoint. All 120 measured requests succeeded. Peak server RSS reached 1,673,664 KiB. Cells give p50 / p95 in milliseconds.

| Characters | Clients | Detect | PATCH | Dehydrate | Rehydrate | DELETE | Requests/s | CPU s |
|---:|---:|---|---|---|---|---|---:|---:|
| 128 | 1 | 562 / 811 | 5.7 / 9.8 | 4.6 / 5.8 | 4.5 / 6.2 | 3.3 / 3.9 | 7.72 | 3.82 |
| 128 | 2 | 1261 / 1416 | 6.6 / 8.5 | 5.7 / 8.2 | 5.3 / 6.3 | 3.4 / 7.7 | 7.65 | 3.96 |
| 1024 | 1 | 1677 / 1948 | 6.5 / 9.3 | 4.9 / 5.4 | 5.0 / 6.2 | 3.3 / 3.7 | 2.86 | 10.42 |
| 1024 | 2 | 2931 / 3074 | 5.7 / 8.6 | 5.5 / 10.1 | 5.0 / 8.0 | 3.4 / 6.3 | 3.32 | 9.00 |

A separate two-session capacity run returned 429 on overflow, 404 after expiry, then 200 for a new session. Captured server output was empty through malformed request probes. To repeat with dev.txt installed, use a free loopback port 8000 and preloaded assets.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python -m benchmarks.compare multilingual
python -m benchmarks.benchmark_api --flows 6
python -m pytest -q -s
```

## Verification status

156 tests passed with external networking disabled. Two dependency warnings concerned Starlette and the spaCy baseline. The synthetic 16,000-code-point test took 30.207 seconds for detection in one run. It found the names at the start, across a window boundary and at the end, plus the final email. This single probe is not a latency bound. The supplied long user prompt was not rerun.

The curl demo and the Chromium Swagger workflow both passed on an isolated loopback interface. Browser verification used Playwright 1.66.1 and locally available DejaVu fonts. Static asset checksums, Ruff and installed dependency checks passed. An existing SSH launcher continues with its loaded model until restarted.

**A01 NOT VERIFIED for the new build.** The local Docker socket was absent and the workspace lacked enough free disk even for a second copy of the model. The updated Dockerfile prepares the model for both targets but image builds, image size, non-root OCI execution and offline container startup still need verification on both engines. See [container commands](../README.md#tests-and-measurements) and [prior engine failures](benchmarks.md#acceptance-record).

## CPU thread experiment

On 2026-12-28 the shared Xeon E5-2690 v3 environment exposed 16 logical CPUs. Each configuration ran in a fresh Linux process with two warmups and ten timed calls to the detector on the same 1,024-character synthetic English text used by the HTTP benchmark. All calls returned the expected email span. Peak RSS covers the whole process including initialization.

| Intra-op threads | Median ms | Peak RSS KiB |
|---:|---:|---:|
| 1 | 1475.60 | 1621328 |
| 2 | 653.58 | 1586576 |
| 4 | 1153.12 | 1596568 |
| 8 | 2362.31 | 1604308 |

The eight-thread run overlapped the start of the test suite. Load varied across runs. These short measurements exclude HTTP, concurrent clients and queueing. They cannot establish p95, general accuracy or a portable speedup. The default remains one thread. Reproduce with the prepared model and runtime dependencies.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
for n in 1 2 4 8; do python -m benchmarks.threads "$n"; done
```
