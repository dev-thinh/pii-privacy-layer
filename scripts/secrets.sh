#!/bin/sh
set -eu
umask 077
set -C
a=$(openssl rand -hex 32)
b=$(openssl rand -hex 32)
printf 'PII_AUTH_TOKEN_A=%s\nPII_AUTH_TOKEN_B=%s\n' "$a" "$b" > .env
