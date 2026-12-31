from dataclasses import dataclass, replace
from hashlib import sha256
from math import ceil
from secrets import token_urlsafe
from threading import BoundedSemaphore, Lock
from time import monotonic

from .config import Settings
from .contracts import Approval, Detect, Failure, Final, Patch, Reply, Restored, Review
from .core import Content, Detector, Policy, reject_reserved, restore


@dataclass(frozen=True, repr=False)
class Session:
    owner: str
    expiry: float
    original: str
    content: Content
    version: int = 1
    # None denotes review. After approval content is immutable and preview is final.
    frozen: dict[str, str] | None = None
    digest: bytes | None = None


class Store:
    def __init__(self, settings: Settings, detector: Detector | None, clock=monotonic):
        self.cfg = settings
        self.detector = detector
        self.clock = clock
        self.policy = Policy(settings.allow_keep_types, settings.max_spans_per_session)
        self.slots = BoundedSemaphore(settings.max_concurrent_detections)
        self.lock = Lock()
        self.sessions: dict[str, Session] = {}

    def _purge(self, now):
        for sid in [k for k, v in self.sessions.items() if v.expiry <= now]:
            del self.sessions[sid]

    def cleanup(self):
        with self.lock:
            self._purge(self.clock())

    def _capacity(self, owner):
        self._purge(self.clock())
        if (
            len(self.sessions) >= self.cfg.max_active_sessions
            or sum(s.owner == owner for s in self.sessions.values())
            >= self.cfg.max_sessions_per_owner
        ):
            raise Failure("CAPACITY_EXCEEDED")

    def _get(self, owner, sid, version=None):
        self._purge(self.clock())
        s = self.sessions.get(sid)
        if s is None or s.owner != owner:
            raise Failure("SESSION_NOT_FOUND")
        if version is not None and version != s.version:
            raise Failure("STALE_VERSION")
        return s

    def _commit(self, sid, s):
        # Lock held throughout staging. Check TTL again at the linearization point.
        remaining = s.expiry - self.clock()
        if remaining <= 0:
            self.sessions.pop(sid, None)
            raise Failure("SESSION_NOT_FOUND")
        self.sessions[sid] = s
        return ceil(remaining)

    def _review(self, sid, s):
        return Review(
            session_id=sid,
            version=s.version,
            entities=s.content.groups,
            suggestions=s.content.suggestions,
            preview=s.content.preview,
            expires_in=self._commit(sid, s),
        )

    def detect(self, owner, body: Detect):
        if len(body.text) > self.cfg.max_text_codepoints:
            raise Failure("INPUT_TOO_LARGE")
        reject_reserved(body.text)
        if self.detector is None:
            raise Failure("DETECTOR_UNAVAILABLE")
        if not self.slots.acquire(False):
            raise Failure("CAPACITY_EXCEEDED")
        try:
            with self.lock:
                self._capacity(owner)
            try:
                candidates = self.detector.detect(body.text, body.language)
                if not isinstance(candidates, list):
                    raise TypeError()
                content = self.policy.build(body.text, candidates)
            except Failure:
                raise
            except Exception:
                raise Failure("DETECTOR_UNAVAILABLE") from None
            with self.lock:
                self._capacity(owner)
                sid = token_urlsafe(32)
                while sid in self.sessions:
                    sid = token_urlsafe(32)
                return self._review(
                    sid,
                    Session(owner, self.clock() + self.cfg.session_ttl_seconds, body.text, content),
                )
        finally:
            self.slots.release()

    def patch(self, owner, sid, body: Patch):
        with self.lock:
            s = self._get(owner, sid, body.version)
            if s.frozen is not None:
                raise Failure("INVALID_STATE")
            if (
                sum(map(len, (body.decisions, body.additional_entities, body.adjust_spans)))
                > self.cfg.max_patch_items
            ):
                raise Failure("INPUT_TOO_LARGE")
            content = self.policy.patch(s.original, s.content, body)
            if content != s.content:
                s = replace(s, content=content, version=s.version + 1)
            return self._review(sid, s)

    def approve(self, owner, body: Approval):
        with self.lock:
            s = self._get(owner, body.session_id, body.version)
            if s.frozen is None:
                s = replace(
                    s,
                    frozen={g.placeholder: g.value for g in s.content.groups if g.action == "mask"},
                )
            self._commit(body.session_id, s)
            return Final(session_id=body.session_id, version=s.version, text=s.content.preview)

    def reply(self, owner, body: Reply):
        with self.lock:
            s = self._get(owner, body.session_id, body.version)
            if s.frozen is None:
                raise Failure("INVALID_STATE")
            if len(body.text) > self.cfg.max_reply_codepoints:
                raise Failure("INPUT_TOO_LARGE")
            digest = sha256(body.text.encode()).digest()
            if s.digest is not None and digest != s.digest:
                raise Failure("REPLY_CONFLICT")
            output = restore(body.text, s.frozen, self.cfg.max_restored_codepoints)
            self._commit(body.session_id, replace(s, digest=digest))
            return Restored(text=output)

    def delete(self, owner, sid):
        with self.lock:
            self._get(owner, sid)
            del self.sessions[sid]
