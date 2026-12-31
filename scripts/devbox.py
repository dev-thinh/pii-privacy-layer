"""Serve the same local FastAPI instance on loopback and a private SSH socket."""

import fcntl
import logging
import os
import socket
import subprocess
import warnings
from pathlib import Path

import uvicorn

SOCKET = Path("/work/.pii-swagger.sock")


def ready():
    return (
        subprocess.run(
            [
                "curl",
                "--disable",
                "--noproxy",
                "*",
                "-fs",
                "--max-time",
                "3",
                "--unix-socket",
                str(SOCKET),
                "http://localhost/health",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode
        == 0
    )


class DevboxServer(uvicorn.Server):
    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if self.started:
            if self.config.app.state.store.detector is None:
                print("Detector unavailable. Check the model installation.", flush=True)
            else:
                print("Swagger ready. Open /docs on your local SSH forwarding port.", flush=True)


def serve():
    # Load the current detector only after acquiring the lock, even on SSH handover.
    from app.main import app

    with socket.socket() as tcp, socket.socket(socket.AF_UNIX) as unix:
        tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            tcp.bind(("127.0.0.1", 8000))
        except OSError:
            raise SystemExit("Cannot bind 127.0.0.1:8000. Check for another server.") from None
        if SOCKET.is_socket() and not SOCKET.is_symlink() and SOCKET.stat().st_uid == os.geteuid():
            with socket.socket(socket.AF_UNIX) as probe:
                probe.settimeout(2)
                try:
                    probe.connect(str(SOCKET))
                except ConnectionRefusedError:
                    SOCKET.unlink()
                else:
                    raise SystemExit("Socket already in use.")
        unix.bind(str(SOCKET))
        try:
            config = uvicorn.Config(app, workers=1, access_log=False, log_config=None)
            DevboxServer(config).run(sockets=[tcp, unix])
        finally:
            SOCKET.unlink(missing_ok=True)


def main():
    os.umask(0o177)
    logging.disable(logging.CRITICAL)
    warnings.filterwarnings("ignore")
    # Lock the launcher inode. Concurrent SSH connections reuse the same store.
    with open(__file__, "rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if ready():
                print(
                    "Reusing the running service. Code and settings have not been reloaded. "
                    "Open /docs on your local SSH forwarding port.",
                    flush=True,
                )
            else:
                print("Waiting for the existing devbox service...", flush=True)
            fcntl.flock(lock, fcntl.LOCK_EX)
        serve()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
