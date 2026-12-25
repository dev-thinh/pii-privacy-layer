"""Authenticate before reading any protected request. Limit actual ASGI bytes."""

import json
from secrets import compare_digest

from pydantic import BaseModel
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from .contracts import Failure

ERRORS = {
    "UNAUTHENTICATED": (401, "Authentication required."),
    "POLICY_DENIED": (403, "Action is not permitted."),
    "SESSION_NOT_FOUND": (404, "Session not found."),
    "STALE_VERSION": (409, "The reviewed version is no longer current."),
    "INVALID_STATE": (409, "Operation unavailable in current state."),
    "REPLY_CONFLICT": (409, "A different reply was already accepted."),
    "INPUT_TOO_LARGE": (413, "Input limit exceeded."),
    "OUTPUT_TOO_LARGE": (413, "Output limit exceeded."),
    "INVALID_INPUT": (422, "Invalid request."),
    "INVALID_SPAN": (422, "Invalid selection."),
    "INVALID_PLACEHOLDER": (422, "Invalid reserved placeholder."),
    "APPROVAL_REQUIRED": (422, "Explicit approval required."),
    "CAPACITY_EXCEEDED": (429, "Capacity exceeded."),
    "DETECTOR_UNAVAILABLE": (503, "Detector unavailable."),
    "INTERNAL_ERROR": (500, "Internal error."),
}


class Detail(BaseModel):
    code: str
    message: str


class Error(BaseModel):
    error: Detail


def error(code):
    status, message = ERRORS.get(code, ERRORS["INTERNAL_ERROR"])
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else {}
    return JSONResponse(
        {"error": {"code": code if code in ERRORS else "INTERNAL_ERROR", "message": message}},
        status_code=status,
        headers=headers,
    )


def responses(*statuses):
    result = {}
    for status in (401, 413, 422, 500, *statuses):
        examples = {
            code: {"value": {"error": {"code": code, "message": message}}}
            for code, (http, message) in ERRORS.items()
            if http == status
        }
        result[status] = {
            "model": Error,
            "description": ", ".join(examples),
            "content": {"application/json": {"examples": examples}},
        }
    return result


def authenticate(headers, tokens):
    values = headers.getlist("authorization")
    scheme, _, token = (values[0] if len(values) == 1 else "").partition(" ")
    supplied = token.encode("latin-1")
    matches = [compare_digest(supplied, t.encode()) for t in tokens]
    if scheme.lower() != "bearer" or not any(matches):
        raise Failure("UNAUTHENTICATED")
    return ("owner_a", "owner_b")[matches.index(True)]


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError()
    return result


async def bounded_body(scope, receive, limit):
    headers = Headers(scope=scope)
    try:
        if int(headers.get("content-length", "0")) > limit:
            raise Failure("INPUT_TOO_LARGE")
        data = bytearray()
        while True:
            msg = await receive()
            if msg["type"] != "http.request":
                raise ValueError()
            if len(data) + len(msg["body"]) > limit:
                raise Failure("INPUT_TOO_LARGE")
            data.extend(msg["body"])
            if not msg.get("more_body"):
                break
        if scope["method"] in ("PATCH", "POST"):
            if headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                raise ValueError()
            obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique_object)
            if not isinstance(obj, dict):
                raise ValueError()
            # Reject escaped lone surrogates, non-finite numbers and ambiguous JSON.
            json.dumps(obj, ensure_ascii=False, allow_nan=False).encode()
        elif data:
            raise ValueError()
        return bytes(data)
    except (ValueError, RecursionError):
        raise Failure("INVALID_INPUT") from None


class Boundary:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def safe_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        try:
            if scope["path"].startswith("/v1"):
                cfg = scope["app"].state.store.cfg
                scope["owner"] = authenticate(Headers(scope=scope), cfg.tokens)
                body = await bounded_body(scope, receive, cfg.max_request_bytes)

                async def replay():
                    return {"type": "http.request", "body": body, "more_body": False}

                await self.app(scope, replay, safe_send)
            else:
                await self.app(scope, receive, safe_send)
            return
        except Failure as failure:
            response = error(failure.code)
        except Exception:
            response = error("INTERNAL_ERROR")
        if not started:
            await response(scope, receive, safe_send)
