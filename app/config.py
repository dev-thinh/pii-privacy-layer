import os
import re
from dataclasses import dataclass, field, fields

from phonenumbers import SUPPORTED_REGIONS

from .contracts import KINDS


@dataclass(frozen=True)
class Settings:
    tokens: tuple[str, str] = field(repr=False)
    allow_keep_types: frozenset[str] = frozenset()
    phone_default_region: str = "VN"
    workers: int = 1
    session_ttl_seconds: int = 600
    cleanup_interval_seconds: int = 30
    max_active_sessions: int = 100
    max_sessions_per_owner: int = 20
    max_concurrent_detections: int = 2
    max_text_codepoints: int = 16000
    max_reply_codepoints: int = 16000
    max_restored_codepoints: int = 64000
    max_request_bytes: int = 131072
    max_spans_per_session: int = 512
    max_patch_items: int = 256

    def __post_init__(self):
        if (
            len(set(self.tokens)) != 2
            or len(self.tokens) != 2
            or not all(re.fullmatch(r"[a-zA-Z0-9._~+/-]{32,256}={0,2}", t) for t in self.tokens)
        ):
            raise ValueError("Provide two distinct random bearer secrets")
        if (
            not self.allow_keep_types <= set(KINDS)
            or self.phone_default_region not in SUPPORTED_REGIONS
        ):
            raise ValueError("Invalid policy or region")
        for f in fields(self):
            v = getattr(self, f.name)
            if f.type is int and (type(v) is not int or not 1 <= v <= 2147483647):
                raise ValueError("Invalid limit")
        if self.workers != 1 or self.max_text_codepoints > 1_000_000:
            raise ValueError("Unsupported worker count or text limit")

    @classmethod
    def load(cls):
        env = os.environ
        raw = env.get("ALLOW_KEEP_TYPES", "")
        try:
            limits = {
                f.name: int(env[f.name.upper()])
                for f in fields(cls)
                if f.type is int and f.name.upper() in env
            }
        except ValueError:
            raise ValueError("Invalid numeric setting") from None
        return cls(
            (env.get("PII_AUTH_TOKEN_A", ""), env.get("PII_AUTH_TOKEN_B", "")),
            frozenset(raw.split(",")) if raw else frozenset(),
            env.get("PHONE_DEFAULT_REGION", "VN"),
            **limits,
        )
