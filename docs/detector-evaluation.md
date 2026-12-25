# Offline detector comparison, 25 December 2026

This historical run used direct spaCy. The [current runtime](multilingual.md) uses a separate windowed FP16 adapter. GLiNER produced 184 more exact name matches and 91 fewer false positives than the current detector on the test partition. Neither research adapter has been validated over the service's 16,000-code-point input range. Both reject inputs above 512 encoded tokens and GLiNER also limits input to 384 words. Deploying either as measured would break long-input support.

## Reproduce

Use the [validation host setup](benchmarks.md) and an activated Python 3.12 environment. Only the install and model preparation steps require network access. Allow about 1.5 GB for models beyond the Python packages. The research model cache is separate from the runtime FP16 assets.

```sh
python -m pip install -r evaluation.txt
python -m benchmarks.models
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
mkdir -p /tmp/pii-results
for backend in direct presidio xlm gliner
do
  unshare -Urn python -m benchmarks.compare "$backend" > "/tmp/pii-results/$backend.json" || exit 1
done
```

[Model preparation](../benchmarks/models.py) pins revisions and verifies SHA-256 before loading. Set PII_MODEL_DIR to override the default ~/.cache/pii-eval. On this storage-limited host the verified GLiNER graph was held in a temporary Linux memory file. Peak process RSS excludes external cache storage. The measurement includes checksum verification on load. Do not infer total host memory requirements from process RSS alone.

## Data and scoring

The [frozen fixture](../tests/synthetic_v2.jsonl) is checked against a SHA-256 digest in the [runner](../benchmarks/compare.py). Its [generator](../benchmarks/make_corpus.py) records code point offsets during insertion. Each partition has equal numbers of English names in English prose, Vietnamese names in English prose, Unicode and similar names, structured records, and negative controls. We used 100 development cases for exploration including subword alignment and 400 separate test cases for comparison. Full names and texts are disjoint across partitions. Shared formats, repeated phone values and a small number of templates limit generalization. These data do not measure Vietnamese conversation quality.

All candidates share structured detection with VN national parsing and exact repetition recovery. spaCy blocks structured tokens before NER. The ONNX adapters resolve overlapping predictions after inference. XLM-R uses BIO labels with continuation of contiguous alphanumeric pieces within a detected name. GLiNER uses the person label, first-subword alignment, width up to 12 and greedy non-overlapping selection above 0.5. Exploratory GLiNER integer exports gave empty positive controls and FP16 produced no completed run. Only FP32 is scored.

Each prediction must match type and both offsets exactly. A partial name counts as a miss and an extra prediction. Rejected cases count as misses and do not earn restoration credit. See [aggregate JSON](../benchmarks/results/v2) for development scores, test breakdowns and undefined ratios recorded as null.

## Test results

| Detector | PERSON TP / FP / FN | Precision / recall / F1 | Micro TP / FP / FN | Micro precision / recall / F1 |
|---|---|---|---|---|
| spaCy direct | 301 / 97 / 275 | .7563 / .5226 / .6181 | 549 / 97 / 275 | .8498 / .6663 / .7469 |
| Presidio with spaCy | 301 / 97 / 275 | .7563 / .5226 / .6181 | 549 / 97 / 275 | .8498 / .6663 / .7469 |
| XLM-R INT8 | 446 / 66 / 130 | .8711 / .7743 / .8199 | 694 / 66 / 130 | .9132 / .8422 / .8763 |
| GLiNER FP32 | 485 / 6 / 91 | .9878 / .8420 / .9091 | 733 / 6 / 91 | .9919 / .8896 / .9379 |

Each detector recovered all 88 EMAIL, 80 PHONE and 80 IP_ADDRESS spans with zero extras in these classes. Each structured class had precision, recall and F1 of 1. Phone labels comprised 32 VN national, 16 VN international, 16 US and 16 GB international occurrences across only five distinct values. All four completed 400/400 exact preview round trips with zero rejected cases. Restoring the preview cannot reveal missed PII.

| Detector | English /128 | Vietnamese /128 | Unicode /240 | Records /80 | Overlapping misses | Complete repeated names /96 | Controls flagged /80 |
|---|---:|---:|---:|---:|---:|---:|---:|
| spaCy or Presidio | 90 | 56 | 118 | 37 | 85 | 45 | 9 |
| XLM-R | 119 | 88 | 170 | 69 | 53 | 63 | 0 |
| GLiNER | 122 | 120 | 163 | 80 | 6 | 73 | 0 |

The first four numeric columns count exact PERSON matches. Repetition requires every labeled occurrence of a repeated value within one case. spaCy missed Leah Dunn in case 101 and Vũ Ngọc Huy in 181, and incorrectly tagged Queue in 423. GLiNER missed 77 of 240 Unicode group labels, the largest source of its errors.

## CPU costs

Fresh process per candidate on the [same shared host](benchmarks.md), single request at a time, one initial warmup then development and test in sequence. Cold time starts before adapter imports and ends after the first detection. Test CPU seconds cover prediction, scoring, rendering and restoration. Wall times use nearest-rank detector-only percentiles. The fixed 1,000-character input uses two additional warmups and 20 timed iterations. RSS is Linux process ru_maxrss over the entire run. These measurements exclude HTTP. Host load varied, so the relative speed of the two spaCy wrappers in this run should be treated cautiously.

| Detector | Cold s | Test CPU s | Test p50 / p95 ms | 1,000 chars p50 / p95 ms | Peak MiB |
|---|---:|---:|---:|---:|---:|
| spaCy | 2.279 | 2.794 | 5.983 / 13.010 | 21.871 / 44.793 | 136.3 |
| Presidio | 2.480 | 2.244 | 5.311 / 6.774 | 16.654 / 17.778 | 141.5 |
| XLM-R | 5.063 | 30.179 | 60.925 / 164.919 | 747.770 / 1004.997 | 803.9 |
| GLiNER | 24.096 | 84.359 | 184.055 / 416.430 | 2385.690 / 2687.655 | 2344.6 |

Provisional screening goals are 90% each for PERSON precision and recall, 98% recall per structured type, exact restoration, peak RSS within 2 GiB and p95 within one second at 1,000 characters. No candidate met all goals. These are engineering preferences. The specification sets no numerical accuracy requirement.

## Research assets

The [runtime inventory](research.md) covers the approximately 15 MiB installed spaCy model and Presidio. Optional evaluation uses [ONNX Runtime 1.23.2](https://github.com/microsoft/onnxruntime) under MIT and [tokenizers 0.22.1](https://github.com/huggingface/tokenizers) under Apache 2.0. Preserve license, copyright and applicable NOTICE files and mark modifications when distributing.

- [XLM-R export](https://huggingface.co/jiting/xlm-roberta-base-ner-hrl_onnx) uses a 278,709,677-byte quantized graph. Review AFL 3.0 attribution, modification notices and source availability obligations before redistribution.
- [GLiNER upstream](https://huggingface.co/urchade/gliner_multi-v2.1) declares Apache 2.0. The [conversion](https://huggingface.co/onnx-community/gliner_multi-v2.1) uses a 1,157,129,714-byte graph. Separate licensing of that conversion remains unverified.

Neither of these research graphs is shipped. Graph sizes exclude tokenizers and dependencies. Container image size remains unverified.
