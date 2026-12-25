#!/bin/sh
# Foreground launcher for the devbox bind mount and SSH StreamLocal forwarding.
set -eu
cd "$(dirname "$0")/.."
if [ ! -x .venv/bin/python ] || [ ! -r .env ]; then
    echo "Missing .venv/bin/python or .env in the devbox project." >&2
    exit 1
fi
set -a
. ./.env
set +a
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
exec .venv/bin/python -m scripts.devbox
