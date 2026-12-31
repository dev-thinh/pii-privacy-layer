# Data path and invariants

The normative [coding spec](PII-Privacy-Service-Coding-Spec.md) and generated [OpenAPI](openapi.json) describe requests. Use application/json UTF-8 objects, no duplicate keys or unknown fields. Offsets are half-open Python Unicode code points on the exact original. Never trim or normalize. In JS reject a boundary between UTF-16 surrogate halves and count `Array.from(text.slice(0, offset)).length` at each boundary. Combining marks count separately.

1. The ASGI boundary compares the bearer against both configured secrets with compare_digest, determines owner, checks declared and streamed sizes, and validates JSON before FastAPI strict models. Data responses have no-store. Public local assets, schema and health need no secret. Same-origin Swagger disables the online validator and persistent auth. Use the provided entry point with access, model and exception logging disabled.
2. The lifespan initializes the trained local model and probes all structured recognizers. Failed initialization yields not_ready. Sync routes run in worker threads. A nonblocking semaphore limits detection, including waits for the model lock. One CPU ONNX session is reused. Tokenization and inference are serialized. Detection runs outside the dictionary lock with capacity checked before and after inference.
3. Reject invalid detector spans, deduplicate identical same-type ranges, then sort by start, longest first, with validated structured matches winning ties against PERSON. The multilingual adapter subtracts validated fields from PERSON predictions before resolution. Enclosed predictions disappear. The resolver rejects unresolved crossings with 503. A new record gets a 256-bit random ID, immutable content, review version 1 and fixed monotonic expiry.
4. The lock covers owner, expiry, version, state, staged updates and commit including a final TTL check. Policy comes from immutable process settings. Group by exact type and substring. PATCH applies decisions then sorted new selections. Identical CUSTOM occurrences join on matching action. Overlap or invalid edits abort the transaction. Unchanged groups preserve version. A change increments it once. Rendering concatenates ordered original slices and replacements. IDs and per-type tokens are stable for decisions and additions. After adjust_spans, use the returned version and IDs because re-grouping can change them.
5. A missing frozen map means review. Approval freezes the immutable preview and only mask entries. An empty map is still approved. No later edits. Same-version approval always returns that text. Keep leaves text visible and redact emits [REDACTED]. Neither creates a restoration entry. Rehydration validates and counts expansion before joining slices. Store only SHA-256 of the first successful reply alongside approved state. The digest distinguishes exact retries from conflicts. No TTL extension.
6. DELETE, lazy expiry and scheduled sweeping drop records. Lifespan cancels the sweeper on shutdown. No concurrent operation can replace a deleted record. All owners share the same bounded process. A missing, expired or foreign record gets the same 404 before version or state checks. Capacity returns 429 without live eviction. Size limits return 413 without truncation.

## Placeholder grammar

Reserve bracketed entity prefixes (IP for IP_ADDRESS) followed by an underscore, a digit, whitespace plus a digit or end of input, ignoring case. Keep [REDACTED] reserved. Ordinary labels such as [email], [IP] and [IP address] are literal. Scan at most 40 characters per reserved opener. In replies only exact [REDACTED] and frozen keys such as [IP_1] are legal in this namespace. Membership enforces case, positive decimal index and no leading zero. Never rescan replacements. Ordinary [NOTE] and mutations outside the namespace stay literal. Tokens repeat across sessions, provide no authentication or encryption and can be guessed or replayed by a reply. Only the authenticated owner can restore through a live approval.

## Environment

Positive integer limits up to 2147483647 unless constrained below. Set variables in .env before start. Changing policy requires restart and loses sessions.

| Name | Default | Meaning |
|---|---:|---|
| PII_AUTH_TOKEN_A, PII_AUTH_TOKEN_B | required | Distinct independent secrets for owner_a and owner_b. Generate 32 random bytes each as hex. |
| WORKERS | 1 | Only supported value |
| SESSION_TTL_SECONDS | 600 | Fixed from creation |
| CLEANUP_INTERVAL_SECONDS | 30 | Background sweep |
| MAX_ACTIVE_SESSIONS | 100 | Process limit |
| MAX_SESSIONS_PER_OWNER | 20 | Per identity |
| MAX_CONCURRENT_DETECTIONS | 2 | In flight including model waits |
| MAX_TEXT_CODEPOINTS | 16000 | Up to 1000000 by configuration, processed in windows |
| MAX_REPLY_CODEPOINTS | 16000 | Simulated reply |
| MAX_RESTORED_CODEPOINTS | 64000 | Expanded output |
| MAX_REQUEST_BYTES | 131072 | Encoded JSON including framing inside the body |
| MAX_SPANS_PER_SESSION | 512 | Occurrences across groups |
| MAX_PATCH_ITEMS | 256 | Combined decisions and additions |
| PHONE_DEFAULT_REGION | VN | Uppercase phonenumbers region |
| PHONE_FALLBACK_REGIONS | US,GB | Up to four additional regions. Empty disables fallback. |
| ORT_BATCH_SIZE | 1 | 1–4 windows or local rechecks per inference call |
| ALLOW_KEEP_TYPES | empty | Comma-separated entity types eligible for keep, shrinking and reclassification |

Large configured bounds may exhaust local RAM. Use the measured defaults initially. Keep OPENBLAS_NUM_THREADS and OMP_NUM_THREADS at 1 for comparable CPU runs.

The [multilingual detector](multilingual.md) counts every encoded piece against a 512-token window including the label and special tokens. One first-piece marker per word aligns model output to source offsets. A single overlong word is split into subword runs with the same original span. A positive detection on a run covers that whole word. The detector never truncates the input. NFC is applied only to the model input.

The structured detectors still reserve addresses before phone matching. GLiNER proposes names independently. Class and offset conflicts go through the same fail-closed resolver as before. Only equal complete detected values share a placeholder. This path does not propagate predictions to other occurrences by searching the document for a matching prefix.

For multiline requests, [list reconciliation](../app/list_context.py) can supply exact full-row evidence to the detector. A bounded second pass runs only on unresolved rows, preserving original offsets. A row can extend an existing partial prediction in prose only at the same start and with a valid end boundary. Original structured detections remain protected. See the [measured results](qua-trinh-phat-trien.md).
