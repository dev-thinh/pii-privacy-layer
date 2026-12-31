# Decisions

The [windowed GLiNER decision](#windowed-gliner-for-person) supersedes the original spaCy selection and repetition heuristic below.

## Original design

Use CPython 3.12, spaCy 3.8 with the compatible MIT English small model, and shared structured validation. Compare Presidio's NLP recognizer against direct NER on the same inputs before final selection. Direct construction avoids startup download helpers, registry defaults and additional sensitive logging surfaces. Keep upstream licenses in installed distributions and vendor Swagger with notices.

Follow sections 3–7 of the coding spec for the wire format and state machine. Use one locked dictionary and immutable review snapshots. A single model lock protects spaCy temporary vocabulary and two admission slots bound active and waiting inference. The bearer identity, never the client, owns the session. Resolve decisions before matching additions against staged groups. List groups by allocation order even when later selections precede them. Treat exact mask membership as the canonical grammar check. No persistence or outbound processing.

## Initial selection after measurement

Select direct spaCy for production. See the [comparison](research.md). The shared structured adapter excludes dotted network literals as phone syntax before overlap resolution. This avoids an observed phone-library false positive while preserving fail-closed handling of conflicting candidates.

Use flat modules for this single service. Session state is encoded by the frozen map and digest, with the immutable preview serving as final text. Counters are derived from existing groups because groups are never deleted. Only English is supported so the language need not survive inference. Require two distinct bearer secrets with at least 32 characters before optional padding. Use the published CPython patch tag for the image and checksum the separate model. The service entry point binds to loopback unless invoked with the container flag. The host development environment and temporary slim-root check are independent of the outstanding container acceptance gate.

## Exact repetitions of person names

Use the local model's complete multiword PERSON predictions as evidence for other occurrences in the same request. First resolve raw detections using the original conflict rules. Within the detector, extend partial predictions or fill missed instances only when the full literal occurs at word boundaries. Retain the longest enclosing exact match and fail closed on crossing spans. Never infer across a validated structured span. Core grouping, placeholder allocation, review permissions and restoration are unchanged.

The repeat scan is bounded to 128 code points per candidate with at most 128 distinct lengths at each uppercase word start. It uses uppercase-initial words separated by single spaces, accepts accents, combining marks, hyphens and apostrophes, and preserves case and original code points. Longer or other name shapes still receive the standard model predictions. No aliases, single-word propagation, cross-request dictionary or exceptions for particular names or cities. A false positive with a matching shape can also repeat. If the model never finds the whole name, manual review remains necessary.

## Standalone status symbols

After validating raw candidates, separate standalone symbol tokens such as emoji from PERSON spans before repeating names. Preserve text on either side as candidates and retain the exact original markers during rendering. This handles a partial surname prediction that includes a status marker and would otherwise cross a repeated full name. Raw conflicts and unresolved crossing names still fail closed. Email recognition now accepts internal ASCII apostrophes so the full local part is protected.

## Structured fields before person recognition

A model tokenizer can treat adjacent fields as one token, even when their contents have distinct validated types. Parse full email addresses, then IP literals in the remaining slices, then phone numbers in unclaimed slices. Translate each slice offset to the original document. This prevents a neighboring phone matcher from consuming an address prefix and keeps numeric email local parts intact.

For spaCy, mark all validated spans as blocked before running NER. Split tokenizer tokens only at exact field boundaries when needed, preserving the full document and its whitespace. Require identical document text and exact alignment before inference. Both detector adapters use the same annotated document. No synthetic replacement text, per-record format detection or additional model passes are needed.

This generalizes the earlier status-symbol adjustment. Before looking for repeated names, separate lexical runs inside PERSON predictions at field delimiters, symbols and line breaks. Keep internal name punctuation and attached combining marks. A compact alphanumeric identifier misclassified as a person stays masked as a unit rather than exposing punctuation or multiplying false positives. All raw detector conflicts and unresolved crossing predictions remain subject to the original fail-closed rules.

## Detector review after the second evaluation (superseded)

Keep direct spaCy for this MVP. [GLiNER FP32](detector-evaluation.md) produced the highest exact PERSON F1, but its evaluated adapter cannot process the full input limit and costs substantially more per request. Revisit only after testing full-length boundary handling, deployment constraints and artifact licensing. Keep name recognition model-driven. Avoid lists of cities, names or greetings derived from examples. Correct only the structured field boundaries using address syntax and bracket balance. Review remains necessary for missed or partial names.

## Windowed GLiNER for PERSON

Select the [FP16 multilingual detector](multilingual.md) for the API. Keep direct spaCy and Presidio for comparison tests only. The detector prioritizes exact name boundaries over the earlier low latency target. The wire contract, input limits, owner checks and session policy remain unchanged. One positive logit threshold and flat confidence ranking apply to every input. No vocabulary of sample names, locations, greetings or field labels participates in classification.

Overlapping windows provide context for names crossing boundaries. Duplicate span proposals compete before decoding the flat set of PERSON candidates. Exact repeats are grouped by the privacy engine only when detected individually. This avoids treating a short name as evidence for the beginning of a different long name. A missed occurrence can remain visible and must be reviewed. Never fall back to another classifier after a model failure.

## Multiline review

The production detector now prefers paragraph and line boundaries near a window end. It revisits incomplete blocks of short rows with explicit separators and accepts only complete model-confirmed row matches. Exact confirmed rows can fill skipped rows and extend partial predictions with matching starts. All raw conflicts still pass through the original resolver first. The [development record](qua-trinh-phat-trien.md) includes the measured accuracy gain, remaining errors and added CPU latency.

## Bounded sentence checks for PERSON

After normal resolution and list reconciliation, a document with a confirmed multiword, initial-capital PERSON can trigger [local checks](../app/local_context.py). The original positive-logit acceptance threshold remains in force. The first pass now also retains multiword proposals with logits in (-1, 0] for potential confirmation. A proposal must have a name-like shape and match a positive PERSON span on a short original sentence exactly.

A separate source of proposals uses the lowercase word immediately preceding a recognized full name and the exact final component of that name. If that pair recurs together, ignoring case only on the preceding word, request a local prediction. Accept the short component if the local prediction covers that component alone or the pair exactly. The preceding word stays unchanged. This heuristic can mistake an ordinary word for a form of address. It has no stored names, titles, closing phrases or cross-request memory. Do not infer a shared identity. Distinct source values have separate placeholders and restoration entries.

Recheck at most four sentence fragments of up to 128 original code points each per request. The cap applies only to supplemental inference. All primary windows still run. Existing spans cannot be replaced or overlapped, and inference failures propagate. Punctuation can split abbreviations and decimal strings. Long sentences, names with unfamiliar capitalization and signatures without another confirmed name can still be missed. The API language setting remains unchanged. Review every preview.

## Standalone references in conversation

An exact final token of a confirmed multiword PERSON can also be proposed when the original preceding word is absent or different. Skip adjacent capitalized words that could form another proper noun and honor word boundaries, including combining marks and apostrophes. Existing matches remain protected. A proposal alone never masks text. Require a positive GLiNER prediction for exactly that token within its original clause. Commas and semicolons can separate clauses, allowing a short reference to be evaluated apart from a nearby full name.

Sentence checks run first. Both routes share the same limit of four supplemental fragments of up to 128 code points each. The service can miss references when that budget runs out or the local prediction includes extra words. Short references group only by their own exact value. No link to a full name is implied. No title, place or name dictionaries participate.
