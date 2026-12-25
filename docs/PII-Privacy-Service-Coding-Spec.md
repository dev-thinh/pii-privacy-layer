# PII Privacy Service — Coding Agent Implementation Specification

**Version:** 1.0 | **Target:** Local, CPU-only MVP | **Source:** `PII-Privacy-Layer-EN.md`

## 0. Instructions to the coding agent

Implement a working, tested repository, not merely a design document, code snippets, mock detector, or UI prototype. Treat this specification as the implementation contract. Inspect the existing repository and any applicable AGENTS.md before making changes; preserve unrelated code and user changes. If starting in an empty repository, use the suggested layout below.

The source document defines the product requirements and allows the API and technology choices to evolve. This document makes those requirements executable. **MUST** indicates a required behavior; **SHOULD** indicates a recommended default. Concrete configuration values, error codes, state names, policy design, token grammar and repository layout added here are implementation decisions, not quotations from the original requirements. Record any justified deviations in an architecture decision record (ADR); do not silently change privacy semantics. If a requirement cannot be verified, report it as unverified, not passing.

Do not stop after planning. Complete implementation, automated tests, local packaging, documentation and reproducible validation. Do not add a frontend, browser extension, external LLM integration, or telemetry. Do not use real PII or credentials in source, examples or benchmarks.

## 1. Objective and boundaries

Build a standalone HTTP service that:
1. Receives text from an authenticated local client.
2. Detects and groups personally identifiable information (PII).
3. Creates a temporary session and returns detected entities and a preview.
4. Accepts authorized review decisions and manual selections.
5. Atomically approves the reviewed version and finalizes the outgoing text (dehydrate).
6. Restores approved masked values in a simulated LLM response (rehydrate).
7. Deletes the session on cancellation, completion, or expiry.

The service runs on CPU in Docker and Podman, with no external processing or network dependency at runtime. Host Python must not be required for the container workflow. All source text, entity recognition and restoration remain local.

### 1.1 In scope

- PERSON (names), EMAIL, PHONE, IP_ADDRESS (IPv4 and IPv6); CUSTOM entities added manually.
- English text with synthetic Vietnamese names, accented Unicode and emoji in test data. Document actual language coverage and supported phone regions; do not promise universal recognition.
- One request and one simulated response per session; review, approval, mapping, restoration, cancellation, retries, ownership, TTL and cleanup.
- Real local detector, API authentication, policy enforcement, resource bounds and sanitized errors/logging.
- Swagger UI and curl reproducibility, OpenAPI, Dockerfile, Compose, versioned dependencies, tests, research, low-level design, benchmarks and README.

### 1.2 Explicitly out of scope

- Detecting prompts typed directly into third-party AI websites, browser extensions, interception of network traffic, system-wide monitoring, proxy/gateway.
- Custom frontend, desktop application, SDK or Rust integration.
- Real calls to an LLM, model training, GPU, universal language coverage, streaming, multi-turn conversations.
- Distributed storage, multiple service replicas, cloud hosting, Kubernetes, IaC, production CI/CD.

Swagger UI is a testing interface, not the end-user product or a requirement to copy/paste prompts into ChatGPT. The client is an abstract API consumer. No real LLM credentials are needed.

## 2. Architecture and trust boundaries

```mermaid
flowchart LR
    C[Authorized local client / Swagger / curl]
    subgraph L[Local CPU-only container]
      A[FastAPI API + auth + validation]
      D[Detector adapter]
      P[Policy + mapping + renderer]
      S[Bounded in-memory session store]
      A --> D
      A --> P
      A --> S
      D --> P
      P --> S
    end
    C <-->|HTTP request and response| A
    C -.->|Approved text only; no real call in MVP| M[Simulated LLM reply]
    M -.-> C
```

The service owns the original text, policy, authoritative mapping and approved version. The client owns the review presentation, sends decisions and maintains session ID/version, but must never supply or reconstruct authoritative mappings. The API is not an automatic outbound enforcement gateway: an untrusted client could bypass it. A successful approval records application confirmation, not proof that a human read the preview.

### 2.1 Technology baseline

- Python 3.11+ (select and pin a supported minor version), FastAPI, Pydantic; Uvicorn, one worker.
- Detector protocol with interchangeable implementations: baseline Presidio Analyzer + small CPU spaCy model + structured recognizers/validators; compare against at least direct spaCy + validators. Use local phone validation and IP address parsing, not regex alone.
- pytest and HTTPX (unit and HTTP tests); reproducible benchmark scripts.
- Single-process in-memory store; no external database.
- Choose exact dependency/model versions after research, pin direct and transitive dependencies, record model artifact checksum/version, origin and code/model licenses. Package detector artifacts and Swagger assets inside image. Do not download models on startup or reach external CDNs at runtime.
- Keep one production detector selected by configuration or documented construction. Test doubles are for deterministic unit/integration tests only.

## 3. HTTP API — normative contract

Base URL: `http://127.0.0.1:8000`. All data endpoints require `Authorization: Bearer <token>` and JSON request bodies where applicable. Health and API docs are accessible locally without credentials and contain synthetic examples only. OpenAPI must describe authentication, schemas, status codes and examples.

| Method | Path | Success | Purpose |
|---|---|---:|---|
| GET | /health | 200 | Detector ready, else 503 |
| GET | /docs | 200 | Locally served Swagger UI |
| GET | /openapi.json | 200 | OpenAPI schema |
| POST | /v1/detect | 200 | Create session with entities and preview |
| PATCH | /v1/sessions/{id} | 200 | Modify review decisions or add entities |
| POST | /v1/dehydrate | 200 | Approve exactly one current version |
| POST | /v1/rehydrate | 200 | Restore tokens in one simulated reply |
| DELETE | /v1/sessions/{id} | 204 | Cancel/close session and erase its record |

General request rules: strictly typed fields; reject unknown fields, invalid Unicode (including lone surrogates), invalid enum values and non-object bodies. Never coerce strings into boolean or integer fields; reject booleans as offsets/versions. Text is a non-empty string (whitespace-only rejected for detect); no trimming, normalization or case changes before computing offsets. Empty response text is valid for rehydration. No caller-supplied `entities` filter on detection.

### 3.1 Detect

Request `POST /v1/detect`:
```json
{"text":"Hoang and Alice are working at 192.1.3.1","language":"en"}
```
- `text` required. `language` optional, default "en"; support "en" initially; explicitly reject undocumented languages (422).
- Service always runs all required entity categories. Reject reserved placeholders in original text as described in §5.
- Validate size and readiness, then run the real detector. Resolve spans and build mapping before creating a session. On any failure, no partially created session is exposed.
- Default all detected entities to mask. A session starts at version 1, state review. TTL is fixed from creation.
- A zero-result detection still creates a review session: entities=[], preview identical to input; no claim that there is no PII.

Example response (illustrative; name detection can miss names; IDs are shortened):
```json
{
  "session_id":"sess_example",
  "version":1,
  "status":"review",
  "expires_in":600,
  "entities":[
    {"id":"e1","type":"PERSON","value":"Hoang","placeholder":"[PERSON_1]","action":"mask","allowed_actions":["mask","redact"],"spans":[[0,5]]},
    {"id":"e2","type":"PERSON","value":"Alice","placeholder":"[PERSON_2]","action":"mask","allowed_actions":["mask","redact"],"spans":[[10,15]]},
    {"id":"e3","type":"IP_ADDRESS","value":"192.1.3.1","placeholder":"[IP_1]","action":"mask","allowed_actions":["mask","redact"],"spans":[[31,40]]}
  ],
  "preview":"[PERSON_1] and [PERSON_2] are working at [IP_1]"
}
```

Schema:
- session_id: opaque unpredictable identifier; version: integer >=1; status: "review"; expires_in: integer seconds remaining (rounded up, never negative).
- entities: ordered array of unique groups. Each includes immutable id, type, exact value, placeholder, current action, server-computed allowed_actions, and one or more sorted [start,end) ranges.
- preview: rendered from authoritative original and mapping.

### 3.2 Review / update

`PATCH /v1/sessions/{id}`:
```json
{"version":1,"decisions":[{"entity_id":"e2","action":"redact"}]}
```
- `version` required; `decisions` and `additional_entities` optional arrays. Allow both in one transaction, no duplicate decisions for the same ID, no unknown entity IDs, and no invalid spans. Empty arrays or an update with no effective changes are permitted as a no-op.
- Actions: mask, redact, keep. Policy governs allowed actions. Reject forbidden actions with 403.
- For additions, client provides only start, end, type="CUSTOM" and action; omit action to default to mask. Extract value server-side from original text. Reject user-supplied entity value, placeholder, new text or mapping.
- Example in a separate session for `Hoang is working on Project Phoenix.`:
```json
{"version":1,"additional_entities":[{"start":20,"end":35,"type":"CUSTOM","action":"mask"}]}
```
- Same review response schema as detect. For first example, preview becomes `[PERSON_1] and [REDACTED] are working at [IP_1]`.
- Validate session owner, expiry, review state and exact version under lock. Stage all changes; reject the entire patch if any change is invalid. Increment version exactly once iff authoritative review content changes; a valid no-op does not increment. Maintain existing group IDs and placeholders.
- New manual spans must not overlap an existing different span or each other. Exact duplicate of same CUSTOM span/action is a no-op; duplicate with conflicting action is invalid. To change an existing entity, use decisions. To change original text, create a fresh detect session.

### 3.3 Approve / dehydrate

`POST /v1/dehydrate`:
```json
{"session_id":"sess_example","version":2,"approved":true}
```
- Require explicit boolean true; false/missing -> 422. No review changes accepted.
- Verify owner, TTL, state and version atomically, then freeze exact review preview and approved restoration map. Approval does not increment version. Version 1 can be approved directly.
- Return only session metadata and finalized text:
```json
{"session_id":"sess_example","version":2,"status":"dehydrated","text":"[PERSON_1] and [REDACTED] are working at [IP_1]"}
```
- The returned text must equal the approved preview byte-for-byte in UTF-8. Same-version successful approval retry returns the same finalized text while session remains live; stale version returns 409. Editing after approval always returns 409.
- Client may forward only the finalized text after success; never include mapping, original, session ID or preview from an unapproved version in an external request. For MVP, no request actually leaves for an LLM.

### 3.4 Rehydrate

`POST /v1/rehydrate`:
```json
{"session_id":"sess_example","version":2,"text":"[PERSON_1] has been accepted."}
```
Response:
```json
{"status":"rehydrated","text":"Hoang has been accepted."}
```
- Require owner, live session, matching approved version and approved state. Before approval -> 409.
- Restore exact approved mask tokens in a single pass, in returned order, including repetitions. Do not insert omitted values. Retain literal [REDACTED] markers. Never restore values marked keep or redact even if LLM invents their placeholder.
- Invalid/unknown reserved placeholder -> 422, no partial output, no consumption of session. No fuzzy matching or recursive substitution.
- This MVP accepts one successful reply and exact retries, not independent new replies. On first success record a SHA-256 digest of input response text (in memory, never logged), mark session rehydrated. Subsequent identical request with same version -> identical output, recomputed from frozen map; different reply -> 409. Do not persist originals or response text outside temporary process storage.
- Set an explicit output size limit and validate expansion before building output. Do not truncate. Failure leaves prior session state unchanged.

### 3.5 Cleanup and health

- DELETE requires authentication and owner check. Live review/dehydrated/rehydrated session -> erase record, return 204 with no body. Missing, expired, deleted or foreign-owner session -> indistinguishable 404. Invalid authentication -> 401.
- GET /health: 200 `{"status":"ready"}` only after model and required recognizers initialized successfully; otherwise 503 `{"status":"not_ready"}`. Do not include model internals, credentials or session counts.
- Model initialization failure must not produce a healthy service with a dummy detector. Remain not ready with 503 when detector initialization fails; document the safe recovery procedure. Invalid configuration may instead prevent startup.

## 4. Detector implementation and mapping

### 4.1 Detection

Define a protocol such as `detect(text: str, language: str) -> list[Candidate]` with candidate type, start, end, optional confidence and recognizer source. Required:
- Person: contextual NER using a local trained model; report missed names, including accented Vietnamese names in English text.
- Email: structured recognizer and documented syntax validation; avoid adjacent punctuation and document limitations. No network/DNS checks.
- Phone: validated international numbers and documented national formats; default region configurable (proposed VN for national numbers). E.164-like numbers and country codes supported as appropriate; do not modify the original matched value.
- IP: IPv4 and IPv6, including compressed IPv6, validate extracted candidates using stdlib ipaddress or equivalent, independent of whether addresses are private/public. Document zone identifiers, bracket notation, ports and CIDR treatment. Test valid/invalid and punctuation boundaries.
- Detector must process the entire text. Document the model's maximum length, align application limits to it, and reject oversize input; never silently truncate. Exceptions or missing required recognizers are errors, not an empty successful result.

### 4.2 Unicode and span normalization

Indices are Python-style Unicode code point offsets, zero-based, end-exclusive (not UTF-8 bytes, UTF-16 units or grapheme clusters). For every span enforce `0 <= start < end <= len(original)`; `original[start:end]` is authoritative. Keep original code points unchanged, including combining marks and emoji. Explain how a future JS client would convert UTF-16 indices. Do not split a surrogate pair or reinterpret offsets. Include fixtures with emoji preceding a manual span and decomposed Unicode.

Validate detector spans; merge exact duplicate same-type spans. For nested overlaps where a PERSON span is entirely covered by a validated structured EMAIL/PHONE/IP span, keep the structured span. Any other irreconcilable overlap -> safe detector error (503) rather than silently losing protection. Document and test resolution choices. Manual overlaps follow §3.2.

### 4.3 Grouping, actions and token generation

Group by exact pair (entity_type, original_substring). Do not normalize case or Unicode; two different values or types have different groups. Record every detected occurrence sorted by location. Decisions apply to the entire group. Allocate per-type counters in first-occurrence order during detect; additions allocate new counters without renumbering existing IDs or placeholders. A manual occurrence of an existing CUSTOM value joins that group if its action matches; otherwise reject conflict. Distinct spans are disjoint.

| Entity type | Placeholder prefix |
|---|---|
| PERSON | PERSON |
| EMAIL | EMAIL |
| PHONE | PHONE |
| IP_ADDRESS | IP |
| CUSTOM | CUSTOM |

Token format: `[PREFIX_n]`, n a positive base-10 integer without leading zeros. Entity IDs such as e1, e2 are stable within session; not security credentials. Placeholders are session-local and can repeat between sessions.

| Action | Rendered span | Frozen restoration map |
|---|---|---|
| mask | assigned placeholder | token -> original exact value |
| redact | [REDACTED] | absent |
| keep | original span unchanged | absent |

Generate preview by concatenating untouched text between disjoint sorted spans and their replacement strings, never by repeated global string replace (which could change other substrings or create cascades). Repeated values use the same token. Non-selected text keeps exact order and whitespace.

## 5. Privacy policy and placeholder validation

### 5.1 Server-controlled policy

Default allowed actions for every type: mask and redact. Add a configuration allowlist of entity types for which keep is permitted, default empty. This is a concrete MVP policy choice; the source's per-entity Alice example is illustrative, not a requirement for per-value rules. Policy and allowed_actions are authoritative server-side. Client cannot override them. On startup reject invalid policy configuration. Snapshot policy per session (configuration changes require restart with no surviving sessions).

### 5.2 Reserved namespace

Reserve bracketed tokens beginning with recognized prefixes PERSON, EMAIL, PHONE, IP, CUSTOM (case-insensitive; followed by underscore, digit, whitespace, closing bracket, or end), and REDACTED with the same boundary rule. Reject original inputs containing a reserved construct, including valid canonical tokens and common malformed variants. Also reject recognized reserved openers without a closing bracket. Define a bounded linear-time recognizer and test it; do not use unbounded backtracking on user text.

In replies, scan reserved constructs in one pass:
- Allow exact literal [REDACTED] as unchanged text.
- Require canonical, case-sensitive token spelling and index. Only tokens in frozen mask map are restorable.
- Reject malformed reserved syntax (e.g. [person_1], [PERSON_01], [PERSON 1], [PERSON_99] if unknown, [IP_1] if redacted). Preserve ordinary unrelated bracketed text, e.g. [NOTE].
- Never substitute a near match, infer a missing name, or recursively parse restored values.
- An arbitrary hallucinated spelling outside the recognized namespace is ordinary text and is not restored. Document this limitation rather than claiming every possible mutation can be detected.
- Tokens are placeholders, not secrets, signatures, encryption or proof of provenance. A reply can repeat a valid approved token; restoration is authorized by session owner and policy, not by token authenticity alone.

## 6. Session model, concurrency and bounds

Suggested internal representation (do not serialize this object into API replies):
```python
Session:
    id: str
    owner_id: str
    created_monotonic: float
    expires_monotonic: float
    version: int
    state: REVIEW | DEHYDRATED | REHYDRATED
    original_text: str
    language: str
    entities: list[EntityGroup]
    counters: dict[EntityType, int]
    preview: str
    frozen_text: str | None
    frozen_mask_map: dict[str, str] | None
    first_reply_digest: bytes | None
```

State transitions:
```mermaid
stateDiagram-v2
  [*] --> REVIEW: detect
  REVIEW --> REVIEW: valid PATCH
  REVIEW --> DEHYDRATED: approve current version
  DEHYDRATED --> REHYDRATED: valid reply
  DEHYDRATED --> DEHYDRATED: same approval retry
  REHYDRATED --> REHYDRATED: identical reply retry
  REVIEW --> [*]: delete / expire
  DEHYDRATED --> [*]: delete / expire
  REHYDRATED --> [*]: delete / expire
```
Approval retry is also allowed after rehydration for the same version; no state regression.

- Generate ID with cryptographically secure randomness (at least 128 bits). Never log IDs. Use monotonic time for expiry; default 600 seconds from creation, not sliding TTL. Purge expired sessions periodically (default 30 seconds) and on access/capacity check.
- Start one process/worker only. No database, filesystem session persistence, replication or sharing across processes. Restart loses all sessions. Cleanup removes references to data; Python memory cleanup is not guaranteed secure erasure.
- Use a simple lock-protected store; operations that validate state/version and commit must be atomic. Run expensive detector work outside the store lock, bound concurrent processing, and synchronize models if not thread-safe. Recheck capacity/expiry/ownership at commit; do not resurrect deleted/expired records. Start and cancel cleanup task with application lifespan. Implement safe shutdown and avoid blocking the async event loop with CPU work. Prefer simple testable transactions over distributed locks.
- Controlled concurrency test: racing patch vs approval at the same version can never finalize a preview different from the reviewed one; either patch succeeds and approval becomes stale, or approval succeeds and patch fails. Include racing deletion and TTL tests using an injected clock (avoid flaky sleeps).

### 6.1 Defaults (proposed, configurable and documented)

| Setting | Default |
|---|---:|
| SESSION_TTL_SECONDS | 600 |
| CLEANUP_INTERVAL_SECONDS | 30 |
| MAX_ACTIVE_SESSIONS | 100 |
| MAX_SESSIONS_PER_OWNER | 20 |
| MAX_CONCURRENT_DETECTIONS | 2 |
| MAX_TEXT_CODEPOINTS | 16000 |
| MAX_REPLY_CODEPOINTS | 16000 |
| MAX_RESTORED_CODEPOINTS | 64000 |
| MAX_REQUEST_BYTES | 131072 |
| MAX_SPANS_PER_SESSION | 512 |
| MAX_PATCH_ITEMS | 256 |
| PHONE_DEFAULT_REGION | VN |
| ALLOW_KEEP_TYPES | empty |
| WORKERS | 1 |

Validate limits at startup. Bound request bodies before parsing JSON, including chunked requests; reject oversize with 413. Limit spans, patch size, and restoration expansion; invalid bounds -> 413. Capacity/concurrent work exhaustion -> 429; no implicit eviction of live sessions. Document behavior. Lower limits if needed to fit selected model or machine. Do not silently truncate.

## 7. Authentication, errors and safe operation

### 7.1 Authentication and authorization

- Configure at least two distinct test identities using environment-provided bearer tokens, e.g. `PII_AUTH_TOKEN_A` -> owner_a and `PII_AUTH_TOKEN_B` -> owner_b. Use strong random secrets in actual local .env; no usable committed credentials. Reject missing/duplicate tokens at startup. Compare presented secrets in constant time; no tokens in query strings or logs. Stable owner ID determined only by authentication.
- Owner check for every data session operation, before returning any session-specific metadata. Unknown/foreign/expired/deleted sessions all get same 404 envelope. A session ID alone grants nothing.
- Raw PII is returned in authorized review responses; rehydration output may contain PII. Send `Cache-Control: no-store` on all data endpoint responses including errors. Never use wildcard CORS; no cross-origin support needed for MVP. Use same-origin docs; avoid storing auth in browser persistent storage.
- Bind published container port explicitly to 127.0.0.1; do not expose service publicly. Container may listen on 0.0.0.0:8000 internally for port mapping. Local auth is not a substitute for TLS if future deployment leaves loopback. Disable outbound networking in a verification run where practical; no runtime external AI/NER calls, external Swagger CDN, telemetry or credential transfer.

### 7.2 Error contract

All failures return a generic JSON envelope such as:
```json
{"error":{"code":"STALE_VERSION","message":"The reviewed version is no longer current."}}
```
Messages are fixed/sanitized, no exception strings, original input, mapping, IDs, credential, model content, validation input values or dynamic user-provided field names.

| HTTP | Error code(s) | Case |
|---|---|---|
| 401 | UNAUTHENTICATED | Missing/invalid bearer token; add WWW-Authenticate: Bearer |
| 403 | POLICY_DENIED | Requested action is not allowed |
| 404 | SESSION_NOT_FOUND | Unknown, expired, deleted, foreign owner |
| 409 | STALE_VERSION, INVALID_STATE, REPLY_CONFLICT | Incorrect version, edit after approval, early restore, second different reply |
| 413 | INPUT_TOO_LARGE, OUTPUT_TOO_LARGE | Body, text, span, update or output cap exceeded |
| 422 | INVALID_INPUT, INVALID_SPAN, INVALID_PLACEHOLDER, APPROVAL_REQUIRED | Schema/language/overlap/token/confirmation validation |
| 429 | CAPACITY_EXCEEDED | Session or concurrent detector limit |
| 503 | DETECTOR_UNAVAILABLE | Not ready, model/recognizer error or unresolved detector span conflict |
| 500 | INTERNAL_ERROR | Unexpected failure, sanitized |

Authentication errors should be deterministic for protected routes even if request body is malformed/oversize; authenticate before parsing expensive bodies. Check owner/expiry before state/version for well-formed session requests. Override default framework validation/exception handlers to avoid raw `input` and reflected body. No debug exception pages. Health may use its simpler status body described above.

### 7.3 Logging and data minimization

- Disable raw HTTP access logs (session IDs occur in URL paths), request/response body logging, model debug logs and framework exception output containing PII. Structured operational logs may include fixed route templates, status, safe error code, aggregate timings and counts only. No raw PII, mappings, tokens, session IDs, full paths containing IDs, query strings, validation error bodies or credentials.
- Do not save session text to files, DB, analytics, test snapshots, traces, crash dumps or benchmark results. Session maps ephemeral. Redact removes a value from restoration map, not necessarily all memory before cleanup.
- Keep real credentials out of git, Docker build context, image and documentation. .env.example uses obvious placeholders; .env ignored. Use non-root container user and minimum required dependencies; document residual risks (RAM/swap, local privileged access, client bypass, false negatives, remaining context, non-verified human approval).

## 8. Suggested repository layout

Adapt to existing repo; avoid needless architectural complexity.

```text
pii-privacy-service/
  app/
    main.py                 # app factory, lifespan, health, docs
    config.py               # validated settings
    api/
      routes.py             # endpoint orchestration
      schemas.py            # strict input/output schemas
      errors.py             # safe error handling
      auth.py               # owner identity
    detection/
      base.py               # Candidate / detector protocol
      presidio_adapter.py   # baseline
      spacy_adapter.py      # alternative research adapter or benchmark implementation
      validators.py
      spans.py
    privacy/
      mapping.py
      policy.py
      renderer.py
      tokens.py
    sessions/
      models.py
      store.py
    static/                 # local, versioned Swagger assets + licenses
  tests/
    unit/
    integration/
    end_to_end/
    fixtures/
      synthetic_pii.jsonl
  benchmarks/
    evaluate_detection.py
    benchmark_api.py
    results/                # aggregate results only
  docs/
    research.md
    architecture.md
    decisions.md
    openapi.json
    benchmarks.md
  scripts/
    demo.sh                 # full curl workflow with synthetic values
  Dockerfile
  compose.yaml
  .dockerignore
  .gitignore
  .env.example
  pyproject.toml
  <dependency lock file>
  README.md
```

No application-level real LLM client. The demo uses a deterministic synthetic reply with an approved placeholder.

## 9. Packaging and local run

Container build bundles compatible CPU-only dependencies, model artifacts and local Swagger. Pin base image tag/version (digest where practical), dependencies and compatible model version. No secrets at build time. Use a dedicated non-root user, one worker, environment configuration. Document any build-time internet requirements separately from offline runtime. Keep image small and measure final image size, especially for users with constrained disk space.

Compose must publish `127.0.0.1:8000:8000` only, use env_file .env, not mount host source by default, and use a healthcheck that does not depend on an unbundled executable. Document .env creation and random token generation. Commands:

```bash
docker compose up --build
docker build -t pii-service:local .
docker run --rm --env-file .env -p 127.0.0.1:8000:8000 pii-service:local
podman build -t pii-service:local .
podman run --rm --env-file .env -p 127.0.0.1:8000:8000 pii-service:local
```

Run each independently; do not simultaneously occupy the same port. Health: `http://127.0.0.1:8000/health`. Docs: `http://127.0.0.1:8000/docs`. Include instructions for stop/cleanup, test commands on Windows PowerShell and/or POSIX shells, and a separate reproducible test container or documented container test command. If a private registry is available, document tag/push steps, but do not require cloud accounts for local acceptance.

## 10. End-to-end demonstration

README and demo script MUST reproduce the entire loop without a real AI connection. Use a synthetic text with deterministic structured entity recognition; show the PERSON example too but report recognition misses honestly. Example:
1. Verify health and authorize in Swagger with owner A token.
2. Detect `Contact Alice at alice@example.com. Project Phoenix is private.`
3. Review returned actual entity list; confirm email appears masked. If model misses Alice, add CUSTOM span or document the miss; manually select Project Phoenix as CUSTOM with offsets computed from original text.
4. PATCH to add custom entity and optionally redact a detected entity. Keep current returned version; show new preview.
5. Approve current version. Verify finalized text equals saved preview. Do not hardcode an entity ID or version in demo code; derive from response.
6. Simulate a reply using the actual approved email placeholder, e.g. `Contact [EMAIL_1] for details.` (only if token present in approved mask map). Send reply to rehydrate with session ID and approved version.
7. Verify `Contact alice@example.com for details.`
8. Repeat same rehydrate call and verify identical output. Close using DELETE; verify later rehydrate is 404.
9. Repeat with owner B or another session to verify isolation; demonstrate forbidden keep and stale version errors.

A successful demo is not proof of detection recall. Test the detector and renderer independently.

## 11. Required automated tests and acceptance matrix

Every required assertion must be automated where feasible. Use synthetic fixtures only. Unit tests can inject deterministic candidates/clock; at least one independently run integration suite MUST exercise the actual selected detector/model. Do not patch that detector to pass accuracy tests.

| ID | Scenario | Expected result |
|---|---|---|
| A01 | Image build/run (Docker and Podman separately), host without Python | Health 200 and local docs accessible; no external calls needed |
| A02 | Actual detector: PERSON, EMAIL, PHONE, IPv4, IPv6 | Record per-category exact span precision/recall and misses; demonstrate real recognizers |
| A03 | Two distinct emails, first repeated | Two stable placeholders, all occurrence spans |
| A04 | Unicode accents, emoji, combining marks, manual span | Exact code-point selection and original unchanged outside spans |
| A05 | Patch + stale approval | 409; only current preview finalizes |
| A06 | Policy forbids keep; valid explicit allowlist | 403 and no change for forbidden; permitted keep remains visible |
| A07 | Reply omits, repeats and reorders masked tokens | Restore precisely present tokens in order; no extra values |
| A08 | Redact or keep token guessed; unknown reserved token | 422; no partial text or protected data |
| A09 | No PII detected | Empty list, identical preview, still requires approval |
| A10 | Two independent sessions both [PERSON_1] | Restore distinct session values; no cross-session mapping |
| A11 | Foreign identity accessing existing ID | 404 for PATCH, dehydrate, rehydrate, DELETE; same envelope as unknown |
| A12 | Cancel, expire, restart | 404 afterward; no session persistence |
| A13 | Retry approval and identical reply; different second reply | Stable result until expiry; different reply 409 |
| A14 | Detector fails/invalid candidate/too-long input | Sanitized error; no session or partial result |
| A15 | No authentication / wrong auth | 401; no disclosure |
| A16 | Reserved tokens in original and malformed in reply | 422; no fuzzy restoration; ordinary unrelated brackets preserved |
| A17 | Invalid manual span, overlap, unknown fields, wrong types, duplicate decisions | 422 and no mutation |
| A18 | No-op PATCH and real PATCH | No-op retains version; real change increments once; existing IDs stable |
| A19 | Patch/approve and delete/restore races | Atomic state/version checks; no resurrection |
| A20 | Session/owner/detection capacity, input/output/body limits | 429 or 413; no unbounded work or silent truncation |
| A21 | Response/log capture on malformed PII/auth/path inputs | no-store on data responses; no raw PII, credentials, IDs or bodies in logs/errors |
| A22 | Docs, ready/not-ready detector, OpenAPI example validation | Correct health codes, self-hosted assets, auth and schemas documented |
| A23 | Transactional patch (one valid + one invalid edit) | Whole patch rejected and original preview/version preserved |
| A24 | Original text containing repeated literal substrings and mask token-like near matches | Span-based render; reserved cases rejected; no global/repeated substitution |
| A25 | Approve with missing/false confirmation; rehydrate before approval; patch after approval | 422/409 as defined; no premature restoration |

Include tests for each supported action, IPv6 compressed format, valid/invalid phone numbers and IPs, repeated group occurrences and maximum exact boundary sizes. Exercise error paths with synthetic sentinel strings and check they never appear in captured application/access logs. Test OpenAPI JSON generation. Record Docker and Podman verification separately; do not claim a runtime was exercised if unavailable.

## 12. Research and benchmarking

### 12.1 Compare at least two realistic detector choices

Evaluate baseline Presidio + small spaCy + validators and at least one alternative (direct spaCy + validators recommended). Reuse a labeled dataset and same structured validation defaults where possible. If name recall is poor, assess GLiNER or ONNX INT8 NER as potential next step; do not implement every candidate. Compare:
- Actual accuracy per entity type, Vietnamese names in English sentence context, accents/Unicode, phone region/format support.
- Model and code licenses (record actual versions, source and obligations), dependency complexity, offline CPU readiness, CPU/RAM, image size, cold start and latency.
- Simplicity and maintenance; justify the chosen production backend with measured evidence. Distinguish actual measurements, outside published results and estimates.

### 12.2 Dataset and metrics

Create versioned synthetic labeled fixtures with text, expected exact type/span annotations, case ID and scenario category. Cover repeated values, two distinct values, names without/with accents, ambiguity, false positives/negatives, punctuation, invalid structured data, IPv4/IPv6, emoji and no-PII controls. Use the same frozen test set for candidates and disclose sample count per class. Do not tailor production patterns to specific fixture names. Use a separate exploratory set if tuning thresholds.

Report exact-span + type matching: TP, FP, FN; precision=TP/(TP+FP), recall=TP/(TP+FN), F1 and per-class/micro summary. Explicitly label undefined denominators. Include examples of missed synthetic entities and known limitations. Evaluate PHONE regions separately if supported. For restoration, use known deterministic mappings and verify correctness independent of detector quality.

No minimum precision/recall, latency or memory threshold is specified in the source. Do not invent official targets or declare production-grade privacy. Propose provisional targets based on results and record residual risks; all deterministic workflow/security assertions must pass.

### 12.3 Performance

Provide executable benchmark script and documented commands. On the same CPU machine/container configuration record:
- OS, CPU model, core count/limits, RAM/limits, Python, model and dependency versions, selected backend; cold-start readiness time and image size.
- Sample counts, warmup, concurrency levels, input lengths, p50/p95 latency per data endpoint (detect, PATCH, dehydrate, rehydrate, DELETE), throughput, error rates and resource usage (CPU, process/container RSS peak; label method).
- Session load at multiple concurrency levels within configured limits; capacity behavior and cleanup separately.
- Results from actual run only, no fabricated metrics. Save machine-readable aggregate data plus readable summary. If environment cannot build images or run both candidates, document exact blocker and commands to reproduce; do not claim validation complete.

## 13. Implementation order and verification gates

Execute in independently verifiable stages:

1. **Research & design:** inspect repo, compare detector candidates; create ADR and data/API contracts; choose versions and license approach. Start real-detection smoke tests early.
2. **Core engine:** strict schemas, spans, canonical grouping, deterministic rendering, policy, reserved-token parsing and one-pass restoration. Unit tests for edge cases before HTTP.
3. **Session layer:** store, TTL, bounds, owner checks, versioning, state machine and locking. Unit/concurrency tests with injected clock.
4. **Detector integration:** real local model and structured recognizers; normalize output, fail closed on detector errors, implement readiness; run labeled fixtures.
5. **HTTP service:** routes, auth, sanitized handlers, body limits, no-store, safe logging and OpenAPI. Run HTTP integration and E2E tests.
6. **Containerization:** pin dependencies/model, include offline assets, non-root image, loopback Compose, Docker/Podman smoke tests; README with host setup and complete demo.
7. **Validation:** run full tests and research/performance scripts, record real outputs, check privacy/log guarantees, compare output with acceptance matrix. Fix failures, rerun relevant suites.
8. **Delivery:** review git diff and generated artifacts, remove real credentials/intermediate sensitive data; provide implementation summary with commands, test output, measured results, known gaps and unverified checks.

Do not implement optional future features while required tests are failing. Never weaken privacy to make a test pass. If existing repository conflicts with the spec, explain and make narrowly scoped compatible changes.

## 14. Definition of done

Deliver source, versioned dependencies/model artifacts or reproducible build preparation instructions, Dockerfile, compose.yaml, .env.example, README, OpenAPI, automated tests, synthetic fixtures, research/ADR, low-level design and reproducible benchmark findings.

Completion requires:
- Real CPU-based detection, not a hard-coded example; all supported types exercised and limitations documented.
- Full local end-to-end workflow works via both Swagger UI and curl using simulated reply only.
- Correct session ownership, atomic approval, fail-closed behavior, bounded resources and cleanup; deterministic security and functional tests pass.
- Local container image can build and run with Docker and Podman, host Python not required; offline runtime and local-only docs verified.
- Research comparison and actual accuracy/performance results recorded; no inflated claims of complete anonymization or legal compliance.
- Clear README instructions, final interface reflected in OpenAPI, and no real credentials or PII in repo/image/logs.
- Any item not executed or not passing is explicitly marked NOT VERIFIED or FAILED with reason; do not label the implementation complete until required checks are satisfied.

## 15. Source traceability and decisions

| Original source section | This specification |
|---|---|
| §1 Objective/scope | §1–2 |
| §2 Proposed API/workflow | §3–6, §10 |
| §3 Processing/privacy requirements | §4–7, §11 |
| §4 Suggested stack | §2.1, §8 |
| §5 Research/implementation | §12–13 |
| §6 Packaging/local execution | §8–9, §14 |
| §7 Acceptance criteria | §10–14 |

Added defaults for implementation: strict request/error contract, explicit canonical token grammar, per-type keep allowlist, duplicate and overlap handling, one-result retry semantics, resource-cap defaults, self-hosted Swagger assets, concurrency controls and expanded tests. These clarify ambiguous choices while retaining the original workflow and local-only MVP scope. The detector choice and actual language/region/quality claims remain subject to research. No implementation or benchmark has been performed by this specification itself.
