# Local PII Privacy Service

[Quá trình phát triển MVP · Tiếng Việt](docs/qua-trinh-phat-trien.md)

Single-process CPU service for detecting and reviewing English and Vietnamese text, approving one outgoing message and restoring masks in one simulated reply. **Review every result.** GLiNER multi-v2.1 FP16 processes names locally in overlapping windows. It can miss names and mislabel ordinary text. See [regression results](docs/privacy-upgrade.md). No real LLM calls, telemetry or database.

**Verification status** — See [current validation](docs/multilingual.md) for the new model. Native Docker and Podman builds failed in the validation environment due to namespace restrictions. See [measurements and acceptance checks](docs/benchmarks.md) before relying on packaging.

## Run locally

Use a POSIX shell, OpenSSL and one container engine. The demo also needs curl and jq. No host Python is required. Build with internet access to Docker Hub, PyPI and Hugging Face for the pinned ONNX model and tokenizer. Building the test target also needs GitHub for the spaCy reference wheel. Runtime uses packaged files. From this directory, generate a private, untracked .env once.

```sh
scripts/secrets.sh
docker compose up --build
```

Alternatively run one of these pairs independently. Stop a running instance before changing engines.

```sh
docker build -t pii-service:local .
docker run --rm --env-file .env -p 127.0.0.1:8000:8000 pii-service:local
```

```sh
podman build -t pii-service:local .
podman run --rm --env-file .env -p 127.0.0.1:8000:8000 pii-service:local
```

Use [health](http://127.0.0.1:8000/health), [Swagger UI](http://127.0.0.1:8000/docs) and [OpenAPI](http://127.0.0.1:8000/openapi.json). The [checked-in schema](docs/openapi.json) also describes errors. Stop with Ctrl+C and use `docker compose down` for Compose. Remove unused images with `docker image rm pii-service:local pii-service:test` or the analogous Podman command. Restart, stop and expiry discard records. Delete the private .env when retiring the service.

If startup exits, check that both secrets are distinct, random and at least 32 permitted bearer characters and that limits are valid. If health returns 503, stop, rebuild with the pinned artifacts and working build network, and rerun isolated tests. Check health before retrying detection. Never forward a failed or unreviewed result. Model failures have no fallback. Access logs, model debug output and tracebacks stay disabled.

## CPU and diagnostics

Set these optional variables in the service environment and restart. Restarting discards sessions.

- `ORT_INTRA_OP_NUM_THREADS` accepts 1–64, default 1. It controls CPU parallelism within ONNX operations. Inter-op stays at one and inference requests still serialize. Try 2 on a multi-core host and compare [local measurements](docs/multilingual.md#cpu-thread-experiment).
- `OPERATIONAL_LOGS` accepts `true` or `false`, default `false`. When enabled, stderr receives one JSON record per HTTP response with a fixed route template or `unknown`, HTTP status, duration in milliseconds, a fixed error code when available and a span count on successful detection. Requests rejected before routing use `unknown`. Restrict access and retention even for these counts and timings. Never enable raw access logs.


## Reproduce the loop

With default settings in another terminal, run the complete [curl script](scripts/demo.sh).

```sh
curl -fsS http://127.0.0.1:8000/health
scripts/demo.sh
```

To repeat in Swagger, use **Authorize** with just the owner A secret from .env. Use **Try it out** on each operation. Keep browser history, terminals and clipboard private. Use synthetic text only.

1. POST /v1/detect with `{"text":"Contact Alice at alice@example.com. Project Phoenix is private."}`. Check actual entities and masked preview. Check whether Alice was recognized. As another PERSON probe try `{"text":"Alice Smith met Bob Jones."}` in a separate session and delete it.
2. Copy the first session ID and version. Switch to B using Logout and Authorize. DELETE /v1/sessions/{id} returns 404. Switch back to A. PATCH the same path with the returned version and a decisions array containing the returned email entity ID as entity_id and action keep. Expect 403.
3. PATCH using the actual current version. If both Alice and Project Phoenix are missing use `{"version":1,"additional_entities":[{"type":"CUSTOM","start":8,"end":13},{"type":"CUSTOM","start":36,"end":51}]}`. Omit already covered spans. Store the returned version and preview. You can also redact a group via decisions. Leave email masked.
4. POST /v1/dehydrate with session_id, old version and approved set to true. Expect 409. Repeat with the new version. Check that text exactly equals the saved preview. Only that finalized text is eligible for forwarding. No message is sent here.
5. POST /v1/rehydrate with session_id, approved version and text `Contact [EMAIL_1] for details.` using the actual masked email placeholder. Expect `Contact alice@example.com for details.` Send exactly the same reply again and check identical output. A different second reply returns 409.
6. DELETE the session for 204. Repeating rehydration returns 404. Logout and close the tab. Avoid saving generated Swagger curl commands, which include authorization.

## Tests and measurements

Run each engine check separately with a free port and .env. It builds both targets, runs pytest, checks readiness and exercises the full detect-through-delete workflow as UID 10001 with networking disabled, measures image bytes and runs the published loopback demo.

```sh
scripts/verify-container.sh docker
scripts/verify-container.sh podman
```

Optional host development on Linux x86-64 with CPython 3.12 follows. Use a fresh virtual environment.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --only-binary=:all: -r dev.txt
python -m pip check
python -m scripts.prepare_model
python -m pytest -q
python -m pytest -q tests/test_detection.py tests/test_api.py::test_real_e2e
python -m benchmarks.export_schema
sha256sum -c docs/swagger.sha256
set -a; . ./.env; set +a
python -m app.main
```

The optional browser test uses Playwright 1.66.1 with its Chromium headless shell installed separately. Run `python scripts/swagger.py` against the running service with both tokens exported in that shell. Browser installation needs internet. The test blocks off-origin requests.

See [configuration and design](docs/architecture.md), [decisions](docs/decisions.md), [research and licenses](docs/research.md) and [benchmark commands](docs/benchmarks.md). See the [500-case comparison](docs/detector-evaluation.md) for optional evaluation dependencies and measured limitations. The .in files list direct requirements. Regenerate the exact Linux locks in order using the uv commands at the tops of requirements.txt and dev.txt with uv 0.8.22 on Python 3.12. Verify the model hash before changing it.

Keep publication on loopback. No TLS or cross-origin deployment is provided. This service cannot prevent client bypass or verify human review. Originals, credentials and replies can be exposed by local privileged access, swap, crash dumps or clients. Deleting a record releases references without guaranteed memory erasure. Redaction excludes a value from restoration while the review can still reside in RAM. Remaining context may identify people. No anonymization or compliance guarantee.

## Devbox over SSH

For this devbox layout, /home/thinhnguyen/work on the SSH host mounts at /work in the running Podman container named devbox. The repo needs its local .venv, private .env and curl. Prepare the model once with `.venv/bin/python -m scripts.prepare_model` as the same user that runs the service. Allow time for model loading and wait for the readiness message. The model cache is under `~/.cache/pii-service`. A running launcher keeps its current model until the last active server exits. Restart after changes when no sessions are needed. From the client machine replace IP_SSH with your SSH host and run one command in a terminal.

```sh
ssh -tt -o ExitOnForwardFailure=yes -L 127.0.0.1:18000:/home/thinhnguyen/work/.pii-swagger.sock thinhnguyen@IP_SSH "podman exec -it devbox /work/pii-privacy-layer/scripts/devbox.sh"
```

Open http://127.0.0.1:18000/docs when ready. Keep the terminal open. Ctrl+C ends the tunnel. Rerun the command after disconnecting. Stop any previous tunnel using port 18000 first. The launcher serves the same process on devbox loopback port 8000 and a private Unix socket, replacing the temporary proxy. Do not run the separate app.main command alongside it. A server restart discards sessions.
