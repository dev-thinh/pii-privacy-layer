# Detector comparison and provenance

The [current runtime](multilingual.md) uses GLiNER FP16. The comparison below records the earlier spaCy baselines.

Both adapters run one English tok2vec + ner pipeline, followed by identical structured validation. The baseline uses Presidio AnalyzerEngine with an explicit SpacyRecognizer for PERSON and a locally supplied SpacyNlpEngine. This avoids default recognizers and auto-downloads. The alternative reads spaCy PERSON spans directly. Both support offline CPU inference. See [measured results](benchmarks.md).

Direct spaCy had identical exact scores, lower CPU time, lower observed peak memory and lower p95. Its narrower dependency graph avoids maintaining the registry and NLP label translation. The original runtime lock included 49 distributions including the model. Presidio adds an abstraction useful for larger recognizer sets, without measurable quality improvement here. Neither candidate's final image size was measured. No published accuracy estimates are used.

A [second evaluation](detector-evaluation.md) compares both pipelines with multilingual GLiNER FP32 and XLM-R INT8. The optional adapters run offline after explicit asset preparation. The single-window evaluation adapters are excluded from the runtime image.

## Recognition limits

- English prose only. Accented and decomposed input is preserved. English NER often misses single names or captures part of a Vietnamese name. Context may cause false positives even inside malformed address strings.
- Email supports ASCII local letters, digits, underscore, percent, plus, period, hyphen and internal ASCII apostrophes up to 64 characters. No leading, trailing or consecutive local dots. Require multiple ASCII DNS-style labels of length 1–63, alphabetic final label of length at least two, total length at most 254. Exclude trailing sentence periods including ellipses. Quoted, internationalized and unusual addresses may be missed or partially matched. No DNS lookup.
- PhoneNumberMatcher plus is_valid_number uses local metadata. National interpretation defaults to VN, including spaced and compact mobile numbers. Plus-prefixed forms include VN, US and GB in evaluation. Other selectable regions are unmeasured. Unpaired opening wrappers stay outside detected spans. Balanced area codes stay inside. Formatting heuristics can miss numbers or mistake digit strings for phones. Dotted quads with optional numeric CIDR length are outside phone syntax. An initial run showed that the library could otherwise match an IPv4 network as a phone. This adjustment used the evaluation set, so the scores are descriptive, not held-out estimates.
- IP candidates use ipaddress for complete IPv4 and IPv6 literals, compressed and mapped forms included. Brackets, IPv4 decimal ports, bracketed IPv6 ports, %zone and /CIDR suffixes remain visible. Suffixes are not validated. Unbracketed IPv6 includes any valid trailing hextet. Whitespace, parentheses and common sentence punctuation work best. A colon after a field label containing a non-hexadecimal ASCII letter or underscore can delimit a literal. Letter-led hexadecimal labels can also precede dotted IPv4 with an optional decimal port. Trailing periods remain outside the span. Adjacent identifier characters and ambiguous hexadecimal labels before IPv6 can obscure boundaries. No public/private filter.

## Active model and inference dependencies

| Artifact | Version or revision | Source and licensing evidence |
|---|---|---|
| GLiNER multi-v2.1 | Base model | [Upstream model card](https://huggingface.co/urchade/gliner_multi-v2.1) declares Apache-2.0 |
| ONNX FP16 graph and tokenizer JSON | `6ddaeb9413b0e71ad8457da1aab378a165b24058` | [Pinned conversion README](https://huggingface.co/onnx-community/gliner_multi-v2.1/blob/6ddaeb9413b0e71ad8457da1aab378a165b24058/README.md) identifies the base model without a separate license declaration. [SHA-256 manifest](../app/assets.py) |
| ONNX Runtime | 1.23.2 | MIT, [Microsoft](https://github.com/microsoft/onnxruntime) |
| Tokenizers | 0.22.1 | Apache license classifier, [Hugging Face](https://github.com/huggingface/tokenizers) |
| NumPy | 2.5.5 | [Distribution](https://pypi.org/project/numpy/2.5.5/) metadata lists BSD-3-Clause, 0BSD, MIT, Zlib and CC0-1.0. Retain bundled notices |

The conversion README was checked at the pinned revision. Redistribution of the converted weights and tokenizer remains unverified. Review provenance, license texts, changes and notices before publishing images. See the [runtime lock](../requirements.txt) for transitive dependencies.

## Shared libraries, tooling and historical baselines

The English small model, spaCy and Presidio are for evaluation or tests only. The runtime uses the ONNX graph above.

Versions and license declarations checked from installed package metadata and distributed files. Downloads come from PyPI at build time except the model. Locks include exact transitive versions. Retain copyright, license and attribution files when redistributing. MIT and BSD require preserving notices and disclaimers. Observe BSD non-endorsement and Apache 2.0 license, attribution, NOTICE and modification requirements. Review all included third-party notices before redistribution.

| Artifact | Version | License and source |
|---|---|---|
| English small model | 3.8.0 | MIT, [Explosion release wheel](https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl) |
| spaCy | 3.8.7 | MIT, [Explosion](https://github.com/explosion/spaCy) |
| Presidio Analyzer, research only | 2.2.360 | MIT, [Microsoft](https://github.com/microsoft/presidio) |
| phonenumbers | 9.0.17 | Apache 2.0, [Python port](https://github.com/daviddrysdale/python-phonenumbers) |
| FastAPI and Pydantic | 0.119.1 and 2.12.3 | MIT, [FastAPI](https://github.com/fastapi/fastapi) and [Pydantic](https://github.com/pydantic/pydantic) |
| Uvicorn | 0.38.0 | BSD-3-Clause, [Uvicorn](https://github.com/encode/uvicorn) |
| HTTPX and pytest | 0.28.1 and 8.4.2 | BSD-3-Clause and MIT, [HTTPX](https://github.com/encode/httpx) and [pytest](https://github.com/pytest-dev/pytest) |
| Swagger UI dist | 5.29.0 | Apache 2.0, [npm files via jsDelivr](https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.29.0/), vendored CSS, JS, LICENSE, NOTICE and bundle licenses under app/static. See swagger.sha256. |

Model wheel SHA-256 verified as `1932429db727d4bff3deed6b34cfc05df17794f4a52eeb26cf8928f7c1a0fb85`. The install URL enforces it. Preserve the packaged model LICENSE and LICENSES_SOURCES. The model license does not grant access to underlying training corpora. No training dataset is bundled by this project.
