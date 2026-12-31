#!/bin/sh
# Local container acceptance. Requires .env, curl, jq and a free loopback port.
set -eu
engine=${1:?supply docker or podman}
case "$engine" in docker|podman) ;; *) exit 2;; esac
"$engine" build -t pii-service:local .
"$engine" image inspect --format '{{.Size}}' pii-service:local
"$engine" build --target test -t pii-service:test .
"$engine" run --rm --network none pii-service:test
id=$("$engine" run -d --network none --env-file .env pii-service:local)
cleanup() {
    "$engine" stop "$id" >/dev/null
    "$engine" rm "$id" >/dev/null
}
trap cleanup EXIT
wait_for_service() {
    i=0
    until "$engine" exec "$id" python -c '
import os,urllib.request
assert os.getuid()==10001
for path in ("health","docs","openapi.json","static/swagger-ui-bundle.js"):
    assert urllib.request.urlopen("http://127.0.0.1:8000/"+path,timeout=3).status==200
' 2>/dev/null; do
        i=$((i+1))
        if [ "$i" -ge 60 ]; then echo "Readiness failed" >&2; exit 1; fi
        sleep 1
    done
}
wait_for_service
"$engine" exec -i "$id" python - < scripts/offline_check.py
cleanup
trap - EXIT
id=$("$engine" run -d --env-file .env -p 127.0.0.1:8000:8000 pii-service:local)
trap cleanup EXIT
wait_for_service
"$engine" exec -i "$id" python - < scripts/offline_check.py
scripts/demo.sh
