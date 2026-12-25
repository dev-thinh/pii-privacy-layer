"""Explicit online preparation step. Never imported by the API."""

import shutil
import tempfile
import urllib.request
from pathlib import Path

from app.assets import FILES, REVISION, ROOT, verified


def prepare():
    ROOT.mkdir(parents=True, exist_ok=True)
    for key, digest in FILES.items():
        path = ROOT / Path(key).name
        if verified(path, digest):
            continue
        url = f"https://huggingface.co/onnx-community/gliner_multi-v2.1/resolve/{REVISION}/{key}"
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            pending = Path(temp) / "download"
            with urllib.request.urlopen(url, timeout=180) as remote, pending.open("wb") as out:
                shutil.copyfileobj(remote, out)
            if not verified(pending, digest):
                raise RuntimeError("Model checksum mismatch")
            pending.replace(path)


if __name__ == "__main__":
    prepare()
