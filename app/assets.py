"""Offline model manifest. Downloads are confined to an explicit preparation step."""

import hashlib
from pathlib import Path

ROOT = Path.home() / ".cache" / "pii-service"
REVISION = "6ddaeb9413b0e71ad8457da1aab378a165b24058"
FILES = {
    "onnx/model_fp16.onnx": "9cec3c771bfa7e886e029cd013326b13ad7d18f58fac33824f43c106fbdfe920",
    "tokenizer.json": "914bd3c8fb7b525af9e23b60d0ec7b1248ddb2b99014efd9c02ebeb022f8cab7",
}


def verified(path: Path, checksum: str) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == checksum


def verify_assets():
    for key, digest in FILES.items():
        if not verified(ROOT / Path(key).name, digest):
            raise RuntimeError("Model assets missing or corrupt")
