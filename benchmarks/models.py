"""Fetch pinned research assets only on explicit invocation. Never called by the service."""

import hashlib
import os
import shutil
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(os.environ.get("PII_MODEL_DIR", Path.home() / ".cache" / "pii-eval"))
MODELS = {
    "xlm": (
        "jiting/xlm-roberta-base-ner-hrl_onnx",
        "478a2a3e99ef680e4a107c80a7d0c59d51f185ae",
        {
            "onnx/model_quantized.onnx": "d97008ae8849af960154ea16fc41c610ad178569d13bf00586f1adfe72871220",
            "tokenizer.json": "b74659c780d49afad7a7b9799868f75cbd3014fb6c34956e85a793028d38094a",
            "config.json": "d878607f5e405bee406bee75928e291958493871ec3e1c22bba040bea9d2afff",
        },
    ),
    "gliner": (
        "onnx-community/gliner_multi-v2.1",
        "6ddaeb9413b0e71ad8457da1aab378a165b24058",
        {
            "onnx/model.onnx": "57af7f3d8d72a3ca4e5619c247344b4b5ee362a5ebcf307c0634d67b65e721c0",
            "tokenizer.json": "914bd3c8fb7b525af9e23b60d0ec7b1248ddb2b99014efd9c02ebeb022f8cab7",
        },
    ),
}


def matches(file, checksum):
    with file.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest() == checksum


def prepare(name, download=False):
    repo, revision, files = MODELS[name]
    dest = ROOT / name
    for key, digest in files.items():
        path = dest / Path(key).name
        if path.exists() and matches(path, digest):
            continue
        if not download:
            raise RuntimeError("Missing or corrupt research files. Run python -m benchmarks.models")
        dest.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest) as tmp:
            pending = Path(tmp) / "file"
            with (
                urllib.request.urlopen(
                    f"https://huggingface.co/{repo}/resolve/{revision}/{key}", timeout=120
                ) as remote,
                pending.open("wb") as out,
            ):
                shutil.copyfileobj(remote, out)
            if not matches(pending, digest):
                raise RuntimeError("Artifact verification failed")
            pending.replace(path)
    return dest


if __name__ == "__main__":
    for model in MODELS:
        prepare(model, download=True)
