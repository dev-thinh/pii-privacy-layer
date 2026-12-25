"""Linux loopback benchmark. Run with port 8000 free. Never emit sample payloads."""

import json
import os
import platform
import secrets
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from importlib.metadata import version
from math import ceil
from pathlib import Path
from time import perf_counter

import httpx


def resources(pid):
    proc = Path(f"/proc/{pid}")
    ticks = (proc / "stat").read_text().split()
    return {
        "cpu_s": (int(ticks[13]) + int(ticks[14])) / os.sysconf("SC_CLK_TCK"),
        "peak_kib": int((proc / "status").read_text().split("VmHWM:")[1].split()[0]),
    }


@contextmanager
def running(**settings):
    token = secrets.token_hex()
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LD_LIBRARY_PATH", "LANG")}
    env.update(
        settings,
        PII_AUTH_TOKEN_A=token,
        PII_AUTH_TOKEN_B=secrets.token_hex(),
        OPENBLAS_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
    )
    with httpx.Client(
        base_url="http://127.0.0.1:8000",
        headers={"Authorization": "Bearer " + token},
        trust_env=False,
        timeout=20,
    ) as client:
        try:
            client.get("/health")
        except httpx.ConnectError:
            pass
        else:
            raise RuntimeError("Port occupied")
        start = perf_counter()
        process = subprocess.Popen(
            [sys.executable, "-m", "app.main"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        try:
            while process.poll() is None and perf_counter() - start < 60:
                try:
                    if client.get("/health").status_code == 200:
                        break
                except httpx.ConnectError:
                    pass
                time.sleep(0.02)
            else:
                raise RuntimeError("Startup failed")
            yield client, process.pid, perf_counter() - start
        finally:
            process.terminate()
            output, _ = process.communicate(timeout=15)
            if output:
                raise RuntimeError("Unexpected server logging")


def workflow(client, length):
    samples = {}

    def call(name, method, path, **kw):
        start = perf_counter()
        response = client.request(method, "/v1/" + path, **kw)
        samples[name] = (perf_counter() - start) * 1000
        if response.status_code != (204 if method == "DELETE" else 200):
            raise RuntimeError("Request failed")
        if method != "DELETE":
            return response.json()

    text = ("task at test@example.org. " + "more words " * length)[:length]
    first = call("detect", "POST", "detect", json={"text": text})
    path = "sessions/" + first["session_id"]
    review = call(
        "patch",
        "PATCH",
        path,
        json=dict(
            version=first["version"], additional_entities=[{"type": "CUSTOM", "start": 0, "end": 4}]
        ),
    )
    ref = dict(session_id=review["session_id"], version=review["version"])
    final = call("dehydrate", "POST", "dehydrate", json=dict(ref, approved=True))
    assert final["text"] == review["preview"]
    restored = call("rehydrate", "POST", "rehydrate", json=dict(ref, text=final["text"]))
    assert restored["text"] == text
    call("delete", "DELETE", path)
    return samples


def load(client, pid, length, concurrency, n=40):
    with ThreadPoolExecutor(concurrency) as pool:
        list(pool.map(lambda _: workflow(client, length), range(4)))
        cpu = resources(pid)["cpu_s"]
        start = perf_counter()
        rows = list(pool.map(lambda _: workflow(client, length), range(n)))
        elapsed = perf_counter() - start
        usage = resources(pid)
    latency = {}
    for key in rows[0]:
        values = sorted(r[key] for r in rows)
        latency[key] = [round(values[ceil(n * q) - 1], 3) for q in (0.5, 0.95)]
    return dict(
        length=length,
        concurrency=concurrency,
        flows=n,
        warmup=4,
        p50_p95_ms=latency,
        seconds=elapsed,
        requests_s=5 * n / elapsed,
        error_rate=0,
        cpu_s=usage["cpu_s"] - cpu,
        peak_kib=usage["peak_kib"],
    )


def main(n=40):
    with running() as (client, pid, cold):
        loads = [load(client, pid, length, c, n) for length in (128, 1024) for c in (1, 2)]
        # Real server privacy probe, including malformed auth, query, path and JSON.
        for path in ("/v1/sessions/sentinel?bad=sentinel", "/v1/detect"):
            client.post(path, headers={"Authorization": "Bearer sentinel"}, content=b"sentinel")
        assert (
            client.post(
                "/v1/detect", headers={"Content-Type": "application/json"}, content=b'{"sentinel":'
            ).status_code
            == 422
        )
    with running(
        MAX_SESSIONS_PER_OWNER="2", SESSION_TTL_SECONDS="2", CLEANUP_INTERVAL_SECONDS="1"
    ) as (client, _, _):

        def create():
            return client.post("/v1/detect", json={"text": "task"})

        first = create()
        assert first.status_code == create().status_code == 200
        full = create().status_code
        time.sleep(3.1)
        expired = client.delete("/v1/sessions/" + first.json()["session_id"]).status_code
        free = create().status_code
        assert (full, expired, free) == (429, 404, 200)
    return dict(
        os=platform.freedesktop_os_release()["PRETTY_NAME"],
        python=platform.python_version(),
        cpu=Path("/proc/cpuinfo").read_text().split("model name")[1].splitlines()[0].strip(": \t"),
        logical=os.cpu_count(),
        affinity=len(os.sched_getaffinity(0)),
        memory=Path("/proc/meminfo").read_text().splitlines()[0],
        cgroups={
            k: Path("/sys/fs/cgroup", k).read_text().strip() for k in ("cpu.max", "memory.max")
        },
        backend="gliner_multi-v2.1-fp16",
        versions={
            p: version(p)
            for p in (
                "fastapi",
                "uvicorn",
                "pydantic",
                "onnxruntime",
                "tokenizers",
                "phonenumbers",
                "httpx",
                "numpy",
            )
        },
        cold_s=cold,
        loads=loads,
        capacity=full,
        expired=expired,
        after_cleanup=free,
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--flows", type=int, default=40)
    args = parser.parse_args()
    if args.flows < 1:
        parser.error("Expected a positive flow count")
    print(json.dumps(main(args.flows), indent=2))
