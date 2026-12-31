# Privacy detector regression report

## Review workflow

Use `en` (default), `vi` or `auto` for language. All use the same multilingual model and configured phone regions. Review both the masked preview and the original. Up to 64 disjoint weak PERSON predictions with logits in (−1, 0] appear in `suggestions`. They remain visible until selected via `additional_entities` as CUSTOM. Span offsets count Unicode code points in the original, with an exclusive end.

Each group reports the source and optional score of its first occurrence. Model scores are sigmoid-transformed logits and have no probability calibration. Deterministic and manually selected spans have no model score. List reconciliation can recover names separated by punctuation or blank lines. Repeat matching uses NFC. Distinct raw strings keep separate placeholders for exact restoration.

To extend a partial first occurrence of Nguyễn Văn to Nguyễn Văn An at offset zero, send this PATCH to the session URL.

```json
{"version":1,"adjust_spans":[{"entity_id":"e1","span_index":0,"start":0,"end":13}]}
```

Edits must intersect their original occurrence. Overlaps with other entities abort the transaction. After a change use the returned IDs and version, since groups can split or merge. Shrinking or retyping requires keep permission on the original type. The target type must allow the final action. Keep is disabled by default. Approval freezes the mapping and the one-reply rule remains in effect.

## Detection limits

- Validated fields take precedence over intersecting name predictions. Invalid offsets, invalid model output and unresolved conflicts still fail closed.
- Phone parsing tries the primary region, then configured fallback regions for explicit phone cues or a characteristic US format. A leading dash can be a bullet. Internal hyphens in email local parts are retained to avoid leaking part of an address.
- SECRET covers common key prefixes, JWT-shaped values, bearer credentials, private key blocks and URLs with user and password. It masks the credentialed authority including the scheme and host. Arbitrary passwords, incomplete blocks and credentials in query parameters may escape recognition.
- CREDIT_CARD checks selected issuer ranges and Luhn. VN_NATIONAL_ID, VN_TAX_ID and BANK_ACCOUNT use explicit labels and length. The service masks plausible identifiers even when a checksum or issuing authority cannot be confirmed. Unlabelled identifiers can be missed.
- Review remains essential for ambiguous places, job titles, names without accents, lower-case references and long conversations. Local rechecks examine up to 12 fragments of at most 192 code points. A matching spelling alone never establishes shared identity.

## Measurements

[Paired synthetic_v2 results](../benchmarks/results/privacy/v2.json) use the same cached FP16 graph with two intra-op threads. The candidate was measured during development before the last title, field-boundary and review metadata changes. Results are regression evidence on known templates. Runs shared the host with other jobs.

| Test metric | Before | Candidate |
|---|---:|---:|
| Exact PERSON | 507/576 | 556/576 |
| PERSON false positives | 0 | 0 |
| Unicode | 183/240 | 232/240 |
| Complete repeated groups | 87/96 | 92/96 |
| Exact restorations | 400/400 | 400/400 |
| CPU seconds | 230.22 | 294.11 |

[Prompt experiments](../benchmarks/results/privacy/labels.json) use the same 36 synthetic_v3 examples, one row per inference, two intra-op threads and zero margin. The 1 and 3 label runs preceded a correction for quoted version fields. Compare PERSON only. All four runs restored 36 previews and had zero detector rejections.

| Labels in prompt order | PERSON TP | FP | FN |
|---|---:|---:|---:|
| person | 41 | 4 | 9 |
| + organization, location | 40 | 4 | 10 |
| + job title | 41 | 3 | 9 |
| + product | 41 | 3 | 9 |

The single-label default stays in place pending wider evaluation. Multi-label settings are available in the benchmark. The optional profile measures detector calls including lock wait, with one warmup per length and cumulative process peak RSS. The input limit is 16,000 code points. Category names under `metrics` describe PERSON only. Use `by_category` for all entity types together.

```sh
python -m benchmarks.privacy --labels 4 --margin 0
python -m benchmarks.privacy --threads 2 --batch 2 --clients 2 --iterations 4
```

A01 remains open. The current cache holds only the community conversion and tokenizer. Docker, Podman, original model weights, the export toolchain and OpenVINO are absent from this environment. Available disk space was about 214 MiB, less than one additional copy of the graph.

## Two-client CPU profile

[Raw measurements](../benchmarks/results/privacy/profile.json) cover two intra-op threads and batch size two on the shared Xeon E5-2690 v3. Four measured calls per length make the reported p95 the slowest sample. The timer includes time waiting on the inference lock. This configuration missed the proposed 1 second median for 1,024 code points. There is insufficient evidence to increase either default.

| Code points | p50 (s) | p95 (s) | Peak RSS (GiB) |
|---:|---:|---:|---:|
| 1,024 | 2.47 | 2.91 | 1.50 |
| 4,096 | 14.10 | 17.00 | 1.62 |
| 16,000 | 49.98 | 53.56 | 1.70 |

The same run on synthetic_v3 had zero rejections and 36 exact restorations. Both overlap examples, all four credential examples and all four list examples matched exactly. Nine of 38 conversation names were missed. Three of 11 negative controls produced four false PERSON matches.
