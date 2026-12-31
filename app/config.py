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
    phone_fallback_regions: tuple[str, ...] = ("US", "GB")
    ort_batch_size: int = 1
    workers: int = 1
    ort_intra_op_num_threads: int = 1
    operational_logs: bool = False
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
            or not set(self.phone_fallback_regions) <= SUPPORTED_REGIONS
            or len(self.phone_fallback_regions) > 4
            or self.ort_batch_size > 4
        ):
            raise ValueError("Invalid policy or region")
        for f in fields(self):
            v = getattr(self, f.name)
            if f.type is int and (type(v) is not int or not 1 <= v <= 2147483647):
                raise ValueError("Invalid limit")
        if self.ort_intra_op_num_threads > 64 or type(self.operational_logs) is not bool:
            raise ValueError("Invalid inference or logging configuration")
        if self.workers != 1 or self.max_text_codepoints > 1_000_000:
            raise ValueError("Unsupported worker count or text limit")

    @classmethod
    def load(cls):
        env = os.environ
        logs = env.get("OPERATIONAL_LOGS", "false").lower()
        if logs not in ("true", "false"):
            raise ValueError("Invalid operational logging setting")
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
            phone_fallback_regions=tuple(
                filter(None, env.get("PHONE_FALLBACK_REGIONS", "US,GB").split(","))
            ),
            operational_logs=logs == "true",
            **limits,
        )
