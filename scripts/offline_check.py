"""Synthetic loopback workflow for the runtime image. Never print request data."""

import os
import sys

import httpx


def verify(client):
    for path in ("/health", "/docs", "/openapi.json", "/static/swagger-ui-bundle.js"):
        assert client.get(path).status_code == 200
    original = "task at test@example.org... db:192.0.2.5:443"
    result = client.post("/v1/detect", json={"text": original})
    assert result.status_code == 200
    review = result.json()
    sid = review["session_id"]
    path = "/v1/sessions/" + sid
    try:
        assert review["preview"] == "task at [EMAIL_1]... db:[IP_1]:443"
        patch = {
            "version": review["version"],
            "additional_entities": [{"type": "CUSTOM", "start": 0, "end": 4}],
        }
        result = client.patch(path, json=patch)
        assert result.status_code == 200
        updated = result.json()
        assert updated["version"] == review["version"] + 1
        ref = {"session_id": sid, "version": updated["version"]}
        final = client.post("/v1/dehydrate", json={**ref, "approved": True})
        assert final.status_code == 200
        assert final.json()["text"] == "[CUSTOM_1] at [EMAIL_1]... db:[IP_1]:443"
        reply = client.post("/v1/rehydrate", json={**ref, "text": final.json()["text"]})
        assert reply.status_code == 200 and reply.json()["text"] == original
    finally:
        assert client.delete(path).status_code == 204


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Checks require assertions")
    try:
        with httpx.Client(
            base_url="http://127.0.0.1:8000",
            headers={"Authorization": "Bearer " + os.environ["PII_AUTH_TOKEN_A"]},
            trust_env=False,
            timeout=60,
        ) as client:
            verify(client)
    except Exception:  # noqa: BLE001 - never print a client exception containing a session URL
        sys.exit("Offline workflow failed")
    print("Offline workflow passed")
