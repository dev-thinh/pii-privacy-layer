import json
from secrets import token_hex

import pytest
from fastapi.testclient import TestClient

from app.core import Candidate
from app.main import Settings, create_app

TOKENS = (token_hex(), token_hex())
A, B = ({"Authorization": "Bearer " + t} for t in TOKENS)
D = "/v1/detect"
S = "/v1/sessions/"
F = "/v1/dehydrate"
R = "/v1/rehydrate"


class Fake:
    def __init__(self, region):
        pass

    def detect(self, text, language):
        if text.startswith("error"):
            raise RuntimeError(text)
        if text == "broken":
            return [Candidate("EMAIL", 0, 99)]
        return [Candidate("PERSON", 0, len(text))] if text in ("Alpha", "Beta") else []


def client(factory=Fake, **kw):
    return TestClient(create_app(Settings(TOKENS, **kw), factory), headers=A)


def create(c, text="abc"):
    r = c.post(D, json={"text": text})
    assert r.status_code == 200
    body = r.json()
    ref = {k: body[k] for k in ("session_id", "version")}
    return body, ref, S + ref["session_id"]


def check(r, status, code=None):
    assert r.status_code == status
    assert r.headers["Cache-Control"] == "no-store"
    if code:
        assert r.json()["error"]["code"] == code


def custom(start, end, **extra):
    return dict(start=start, end=end, type="CUSTOM", **extra)


def test_real_e2e():
    with TestClient(create_app(Settings(TOKENS)), headers=A) as c:
        for source, expected in [
            (
                "Contact Dr. alice@example.com or Mr. 192.168.1.1 or Mrs. john.doe@corp.com.",
                "Contact Dr. [EMAIL_1] or Mr. [IP_1] or Mrs. [EMAIL_2].",
            ),
            (
                "Signed by: Nguyễn_Văn_An_0912345678 and JohnDoe192.168.1.1.",
                "Signed by: [PERSON_1]_[PHONE_1] and [PERSON_2][IP_1].",
            ),
            ("[email](mailto:a\u200blice@example.com)", "[email](mailto:[EMAIL_1])"),
        ]:
            review, key, url = create(c, source)
            assert review["preview"] == expected
            check(c.post(F, json={**key, "approved": True}), 200)
            reply = c.post(R, json={**key, "text": expected})
            assert reply.json()["text"] == source
            check(c.delete(url), 204)
        t = "🙂 e\u0301 a@example.org, b@example.com and a@example.org."
        r, ref, path = create(c, t)
        assert len(r["entities"]) == 2
        first, second = r["entities"]
        assert first["spans"] == [[5, 18], [t.rindex("a@"), len(t) - 1]]
        assert r["preview"] == "🙂 e\u0301 [EMAIL_1], [EMAIL_2] and [EMAIL_1]."
        patch = dict(
            version=1,
            additional_entities=[custom(2, 4)],
            decisions=[dict(entity_id=second["id"], action="redact")],
        )
        changed = c.patch(path, json=patch).json()
        assert changed["version"] == 2 and changed["entities"][0] == first
        assert changed["preview"] == "🙂 [CUSTOM_1] [EMAIL_1], [REDACTED] and [EMAIL_1]."
        check(c.post(F, json=dict(ref, approved=True)), 409, "STALE_VERSION")
        ref["version"] = 2
        approved = c.post(F, json=dict(ref, approved=True)).json()
        assert approved == dict(ref, text=changed["preview"], status="dehydrated")
        check(c.patch(path, json={"version": 2}), 409)
        for bad in ("[EMAIL_2]", "[EMAIL_99]", "[email_1]", "[EMAIL_01]", "[IP_", "[PERSON 1]"):
            response = c.post(R, json=dict(ref, text="[EMAIL_1] " + bad))
            check(response, 422, "INVALID_PLACEHOLDER")
            assert "example.org" not in response.text
        reply = dict(ref, text="[EMAIL_1][NOTE][REDACTED][CUSTOM_1][EMAIL_1]")
        for _ in range(2):
            assert (
                c.post(R, json=reply).json()["text"]
                == "a@example.org[NOTE][REDACTED]e\u0301a@example.org"
            )
            assert c.post(F, json=dict(ref, approved=True)).json() == approved
        check(c.post(R, json=dict(ref, text="different")), 409, "REPLY_CONFLICT")
        assert c.delete(path).content == b""
        check(c.post(R, json=reply), 404)


def test_owner_state_and_restart():
    with client() as c:
        body, ref, path = create(c)
        assert body["preview"] == "abc" and not body["entities"]
        approve = dict(ref, approved=True)
        reply = dict(ref, text="")
        check(c.post(R, json=reply), 409)
        for payload in (
            ref,
            dict(ref, approved=False),
            dict(ref, approved=1),
            dict(ref, approved="true"),
        ):
            check(c.post(F, json=payload), 422, "APPROVAL_REQUIRED")
        missing = c.delete(S + "missing")
        for r in [
            c.patch(path, headers=B, json={"version": 2}),
            c.post(F, headers=B, json=approve),
            c.post(R, headers=B, json=reply),
            c.delete(path, headers=B),
        ]:
            check(r, 404)
            assert r.content == missing.content
        check(c.post(F, json=approve), 200)
        assert c.post(R, json=reply).json()["text"] == ""
    with TestClient(c.app, headers=A) as restarted:
        check(restarted.delete(path), 404)


def test_isolation():
    with client() as c:
        for text in ["Alpha", "Beta"]:
            r, ref, _ = create(c, text)
            assert r["preview"] == "[PERSON_1]"
            check(c.post(F, json=dict(ref, approved=True)), 200)
            if text == "Alpha":
                other = ref
        for expected, key in [("Beta", ref), ("Alpha", other)]:
            assert c.post(R, json=dict(key, text="[PERSON_1]")).json()["text"] == expected


def test_transaction():
    with client() as c:
        _, _, path = create(c, "abc abc xyz")

        def patch(v=2, adds=(), decisions=(), **kw):
            return c.patch(
                path, json=dict(version=v, additional_entities=adds, decisions=decisions, **kw)
            )

        a = custom(0, 3)
        before = patch(1, [a, a]).json()
        assert before["version"] == 2
        redact = dict(entity_id="e1", action="redact")
        check(patch(decisions=[dict(redact, action="keep")]), 403)
        for edit in [
            patch(adds=[custom(3, 5), custom(4, 7)]),
            patch(adds=[custom(1, 2)], decisions=[redact]),
            patch(adds=[custom(2, 2)]),
            patch(adds=[custom(0, 99)]),
            patch(adds=[custom(True, 3)]),
            patch(adds=[custom(4, 7, action="redact")]),
            patch(adds=[dict(a, value="abc")]),
            patch(adds=[dict(a, action="redact")]),
            patch(decisions=[redact, redact]),
            patch(decisions=[redact, dict(redact, entity_id="e9")]),
            patch(True),
            patch("2"),
            patch(text="x"),
        ]:
            check(edit, 422)
        assert patch(adds=[a]).json() == before
        changed = patch(adds=[custom(4, 7), custom(8, 11)]).json()
        assert changed["version"] == 3 and changed["preview"] == "[CUSTOM_1] [CUSTOM_1] [CUSTOM_2]"
        assert patch(3, decisions=[redact]).json()["preview"] == "[REDACTED] [REDACTED] [CUSTOM_2]"


def test_keep_and_omit():
    with client(allow_keep_types=frozenset(["CUSTOM"])) as c:
        _, ref, path = create(c, "one two")
        patch = dict(version=1, additional_entities=[custom(0, 3, action="keep"), custom(4, 7)])
        assert c.patch(path, json=patch).json()["preview"] == "one [CUSTOM_2]"
        ref["version"] = 2
        check(c.post(F, json=dict(ref, approved=True)), 200)
        check(c.post(R, json=dict(ref, text="[CUSTOM_1]")), 422)
        assert c.post(R, json=dict(ref, text="omitted")).json()["text"] == "omitted"


def test_limits():
    with client(
        max_request_bytes=200,
        max_text_codepoints=10,
        max_patch_items=1,
        max_spans_per_session=1,
        max_reply_codepoints=20,
        max_restored_codepoints=10,
    ) as c:
        raw = b'{"text":"abc"}'.ljust(200)
        check(c.post(D, content=raw, headers={"content-type": "application/json"}), 200)
        for body in (raw + b" ", iter([raw, b" "])):
            check(c.post(D, content=body, headers={"content-type": "application/json"}), 413)
        check(c.post(D, json={"text": "a" * 11}), 413)
        _, ref, path = create(c, "abcdefghij")
        for items in [[custom(0, 1), custom(1, 2)], [custom(0, 1)]]:
            check(
                c.patch(path, json=dict(version=1, additional_entities=items)),
                200 if len(items) == 1 else 413,
            )
        check(c.patch(path, json=dict(version=2, additional_entities=[custom(1, 2)])), 413)
        _, ref, path = create(c, "Alpha")
        check(c.post(F, json=dict(ref, approved=True)), 200)
        for t in ["a" * 21, "a" * 11]:
            check(c.post(R, json=dict(ref, text=t)), 413)
        assert c.post(R, json=dict(ref, text="[PERSON_1]" * 2)).json()["text"] == "AlphaAlpha"
    with client(max_restored_codepoints=9) as c:
        _, ref, _ = create(c, "Alpha")
        c.post(F, json=dict(ref, approved=True))
        check(c.post(R, json=dict(ref, text="[PERSON_1]" * 2)), 413, "OUTPUT_TOO_LARGE")
        check(c.post(R, json=dict(ref, text="[PERSON_1]")), 200)


def test_privacy(caplog):
    caplog.set_level("DEBUG", logger="app")
    secret = "SENTINEL@example.org"
    with client() as c:
        for auth in ("", "Bearer " + secret):
            r = c.post(D, headers={"Authorization": auth}, content=b"!" * 150000)
            check(r, 401)
            assert r.headers["www-authenticate"] == "Bearer"
        errors = [
            c.delete(S + secret + "?bad=" + secret),
            c.post(D, json={secret: secret}),
            c.post(D, content=secret, headers={"content-type": "application/json"}),
        ]
        for t in ("broken", "error " + secret):
            r = c.post(D, json=dict(text=t))
            check(r, 503)
            errors.append(r)
        for data in [
            [],
            None,
            {"text": " "},
            {"text": 42},
            {"text": "[PERSON_1]"},
            {"text": "X", "language": "es"},
            {"text": "abc", "entities": []},
        ]:
            check(c.post(D, json=data), 422)
        for raw in [b'{"text":"\\ud800"}', b'{"text":"a","text":"b"}', b'{"text":"\xff"}']:
            check(c.post(D, content=raw, headers={"content-type": "application/json"}), 422)
        assert not c.app.state.store.sessions
        _, ref, path = create(c)
        check(c.delete(path), 204)
        for value in (secret, *TOKENS, ref["session_id"]):
            assert value not in caplog.text
            assert all(value not in r.text for r in errors)


def test_docs_and_health():
    def unavailable(region):
        raise RuntimeError()

    with client(factory=unavailable) as c:
        check(c.get("/health"), 503)
        check(c.post(D, json=dict(text="abc")), 503)
    with client() as c:
        assert c.get("/health").json() == {"status": "ready"}
        html = c.get("/docs").text
        assert "https://" not in html
        for asset in ("swagger-ui.css", "swagger-ui-bundle.js"):
            assert asset in html and c.get("/static/" + asset).status_code == 200
        spec = c.get("/openapi.json").json()
        assert spec["paths"][D]["post"]["security"] == [{"HTTPBearer": []}]
        assert spec == json.load(open("docs/openapi.json"))
        for name in ("Detect", "Patch", "Approval", "Reply"):
            schema = spec["components"]["schemas"][name]
            sample = {
                k: v["examples"][0]
                for k, v in schema["properties"].items()
                if k in schema["required"]
            }
            from app import contracts

            getattr(contracts, name).model_validate(sample)


def test_config():
    for kwargs in [
        dict(workers=2),
        dict(max_patch_items=0),
        dict(allow_keep_types={"OTHER"}),
        dict(phone_default_region="ZZ"),
    ]:
        with pytest.raises(ValueError):
            Settings(TOKENS, **kwargs)
    for tokens in [("", ""), (TOKENS[0], TOKENS[0])]:
        with pytest.raises(ValueError):
            Settings(tokens)


def test_sanitized_internal_failure(monkeypatch):
    def unexpected(*args):
        raise RuntimeError("SENTINEL@example.org")

    with client() as c:
        monkeypatch.setattr(c.app.state.store, "detect", unexpected)
        r = c.post(D, json={"text": "abc"})
        check(r, 500, "INTERNAL_ERROR")
        assert "SENTINEL" not in r.text


def test_expired_session_is_missing_even_for_stale_version():
    with client() as c:
        store = c.app.state.store
        store.clock = lambda: 0
        _, ref, path = create(c)
        store.clock = lambda: 600
        missing = c.delete(S + "missing")
        for response in (
            c.patch(path, json=dict(version=99)),
            c.post(F, json=dict(ref, version=99, approved=True)),
            c.post(R, json=dict(ref, text="")),
            c.delete(path),
        ):
            assert response.content == missing.content
            check(response, 404)


def test_expansion_is_bounded_before_join():
    with client(max_restored_codepoints=1000) as c:
        _, ref, path = create(c, "x" * 1000)
        check(c.patch(path, json=dict(version=1, additional_entities=[custom(0, 1000)])), 200)
        ref["version"] = 2
        check(c.post(F, json=dict(ref, approved=True)), 200)
        check(c.post(R, json=dict(ref, text="[CUSTOM_1]" * 1000)), 413)
        assert c.post(R, json=dict(ref, text="[CUSTOM_1]")).json()["text"] == "x" * 1000


def test_manual_overlap_with_automatic_span():
    with client() as c:
        review, _, path = create(c, "Alpha")
        check(
            c.patch(path, json=dict(version=1, additional_entities=[custom(0, 5)])),
            422,
            "INVALID_SPAN",
        )
        assert c.patch(path, json=dict(version=1)).json()["entities"] == review["entities"]


def test_repeated_person_review_and_freeze():
    with TestClient(create_app(Settings(TOKENS)), headers=A) as c:
        name = "Trần Minh Quân"
        text = f"I met {name} today. {name} sent the files. Please thank {name} for the update."
        review, ref, path = create(c, text)
        (group,) = review["entities"]
        assert group["value"] == name and len(group["spans"]) == 3
        assert review["preview"] == text.replace(name, group["placeholder"])
        patch = dict(
            version=ref["version"], decisions=[dict(entity_id=group["id"], action="redact")]
        )
        changed = c.patch(path, json=patch).json()
        ref["version"] = changed["version"]
        expected = text.replace(name, "[REDACTED]")
        assert changed["preview"] == expected
        assert c.post(F, json=dict(ref, approved=True)).json()["text"] == expected
        check(c.post(R, json=dict(ref, text=group["placeholder"])), 422, "INVALID_PLACEHOLDER")
        assert c.post(R, json=dict(ref, text=expected)).json()["text"] == expected


def test_real_structured_wrappers_roundtrip():
    text = "IP:192.0.2.55:443, 192.0.2.55\n(+1 202-555-0147),[+1 202-555-0147]"
    with TestClient(create_app(Settings(TOKENS)), headers=A) as c:
        review, ref, path = create(c, text)
        assert review["preview"] == "IP:[IP_1]:443, [IP_1]\n([PHONE_1]),[[PHONE_1]]"
        assert [len(group["spans"]) for group in review["entities"]] == [2, 2]
        approved = c.post(F, json=dict(ref, approved=True)).json()
        assert approved["text"] == review["preview"]
        assert c.post(R, json=dict(ref, text=approved["text"])).json()["text"] == text
        assert c.delete(path).status_code == 204


def test_custom_group_policy_precedes_conflict():
    with client() as c:
        original, _, path = create(c, "abc abc")
        for action, status, code in [
            ("keep", 403, "POLICY_DENIED"),
            ("redact", 422, "INVALID_SPAN"),
        ]:
            patch = {
                "version": 1,
                "additional_entities": [custom(0, 3), custom(4, 7, action=action)],
            }
            check(c.patch(path, json=patch), status, code)
            current = c.patch(path, json={"version": 1}).json()
            assert current["version"] == 1 and current["preview"] == original["preview"]


def test_runtime_options(monkeypatch):
    for key, value in zip("AB", TOKENS, strict=True):
        monkeypatch.setenv("PII_AUTH_TOKEN_" + key, value)
    monkeypatch.setenv("ORT_INTRA_OP_NUM_THREADS", "2")
    monkeypatch.setenv("OPERATIONAL_LOGS", "true")
    cfg = Settings.load()
    assert cfg.ort_intra_op_num_threads == 2 and cfg.operational_logs
    seen = []

    def model(region, *, intra_op_threads, fallbacks, batch_size):
        assert fallbacks == ("US", "GB") and batch_size == 1
        seen.append(intra_op_threads)
        return Fake(region)

    monkeypatch.setattr("app.main.MultilingualDetector", model)
    with TestClient(create_app(cfg)) as c:
        assert c.get("/health").status_code == 200
    assert seen == [2]
    for value in ("0", "-1", "65", "NaN"):
        monkeypatch.setenv("ORT_INTRA_OP_NUM_THREADS", value)
        with pytest.raises(ValueError):
            Settings.load()
    monkeypatch.setenv("ORT_INTRA_OP_NUM_THREADS", "1")
    monkeypatch.setenv("OPERATIONAL_LOGS", "maybe")
    with pytest.raises(ValueError):
        Settings.load()


def test_operational_log_allowlist(capsys, monkeypatch):
    with client() as c:
        create(c)
    assert not capsys.readouterr().err
    secret = "private-sentinel"
    with client(operational_logs=True) as c:
        _, ref, path = create(c, "Alpha")
        check(c.patch(path + "?x=" + secret, json={"version": 1}), 200)
        check(c.delete(S + secret), 404)
        check(c.post(D, json={"text": "error " + secret}), 503)
        check(c.post(D, headers={"Authorization": secret}), 401)
        check(c.post(D, json={"bad": secret}), 422)

        def fail(*args):
            raise RuntimeError(secret)

        monkeypatch.setattr(c.app.state.store, "detect", fail)
        check(c.post(D, json={"text": secret}), 500)
    logs = capsys.readouterr().err
    assert all(x not in logs for x in (secret, *TOKENS, ref["session_id"], "Alpha"))
    rows = [json.loads(line) for line in logs.splitlines()]
    assert [row["status"] for row in rows] == [200, 200, 404, 503, 401, 422, 500]
    assert rows[0]["span_count"] == 1
    assert rows[1]["route"] == "/v1/sessions/{id}"
    assert rows[4]["route"] == "unknown"
    assert [row["error_code"] for row in rows[2:]] == [
        "SESSION_NOT_FOUND",
        "DETECTOR_UNAVAILABLE",
        "UNAUTHENTICATED",
        "INVALID_INPUT",
        "INTERNAL_ERROR",
    ]
    for row in rows:
        assert row.keys() <= {"route", "status", "error_code", "duration_ms", "span_count"}
        assert row["duration_ms"] >= 0


def test_review_languages_and_adjustment():
    with client() as c:
        for language in ("en", "vi", "auto"):
            check(c.post(D, json={"text": "[email]", "language": language}), 200)
        body, ref, path = create(c, "Beta")
        assert body["suggestions"] == [] and body["entities"][0]["source"] == "ner"
        payload = {
            "version": ref["version"],
            "adjust_spans": [{"entity_id": "e1", "start": 0, "end": 3}],
        }
        check(c.patch(path, json=payload), 403, "POLICY_DENIED")
    with client(allow_keep_types=frozenset({"PERSON"})) as c:
        _, _, path = create(c, "Beta")
        r = c.patch(path, json=payload)
        check(r, 200)
        assert r.json()["preview"] == "[PERSON_1]a"
        check(c.patch(path, json=payload), 409, "STALE_VERSION")
