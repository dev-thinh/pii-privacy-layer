"""Optional UI verification with local Chromium and an already running service."""

import json
import os

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8000"


def exercise(page):
    external = []

    def local(route):
        if route.request.url.startswith(BASE + "/"):
            route.continue_()
        else:
            external.append(True)
            route.abort()

    page.route("**/*", local)
    page.set_default_timeout(8000)
    page.goto(BASE + "/docs")

    def authorize(owner):
        page.locator(".auth-wrapper button").click()
        dialog = page.locator(".dialog-ux")
        if dialog.get_by_text("Logout", exact=True).count():
            dialog.get_by_text("Logout", exact=True).click()
        dialog.locator("input").fill(os.environ["PII_AUTH_TOKEN_" + owner])
        dialog.locator("button.authorize").click()
        dialog.locator("button.btn-done").click()

    def execute(method, path, status, body=None, sid=None):
        block = page.locator(".opblock-" + method.lower()).filter(has_text=path)
        if not block.locator("button.execute").count():
            block.locator(".opblock-summary-control").click()
            block.locator("button.try-out__btn").click()
        if sid:
            block.locator('input[type="text"]').fill(sid)
        if body is not None:
            block.locator("textarea.body-param__text").fill(json.dumps(body))
        with page.expect_response(
            lambda r: r.request.method == method and "/v1/" in r.url
        ) as pending:
            block.locator("button.execute").click()
        result = pending.value
        assert result.status == status
        if status != 204:
            return result.json()

    authorize("A")
    original = "Contact Alice at alice@example.com. Project Phoenix is private."
    review = execute("POST", "/v1/detect", 200, {"text": original})
    sid = review["session_id"]
    version = review["version"]
    email = next(g for g in review["entities"] if g["type"] == "EMAIL")
    authorize("B")
    execute("DELETE", "/v1/sessions", 404, sid=sid)
    authorize("A")
    execute(
        "PATCH",
        "/v1/sessions",
        403,
        dict(version=version, decisions=[dict(entity_id=email["id"], action="keep")]),
        sid,
    )
    updated = execute(
        "PATCH",
        "/v1/sessions",
        200,
        dict(
            version=version,
            additional_entities=[
                dict(type="CUSTOM", start=original.index(s), end=original.index(s) + len(s))
                for s in ("Alice", "Project Phoenix")
                if all(g["value"] != s for g in review["entities"])
            ],
        ),
        sid,
    )
    approval = dict(session_id=sid, version=version, approved=True)
    execute("POST", "/v1/dehydrate", 409, approval)
    approval.update(version=updated["version"])
    final = execute("POST", "/v1/dehydrate", 200, approval)
    assert final["text"] == updated["preview"] and email["placeholder"] in final["text"]
    reply = dict(
        session_id=sid,
        version=final["version"],
        text=f"Contact {email['placeholder']} for details.",
    )
    for _ in range(2):
        assert (
            execute("POST", "/v1/rehydrate", 200, reply)["text"]
            == "Contact alice@example.com for details."
        )
    execute("DELETE", "/v1/sessions", 204, sid=sid)
    execute("POST", "/v1/rehydrate", 404, reply)
    assert not external


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        exercise(browser.new_page())
        browser.close()
    print("Swagger workflow passed")
