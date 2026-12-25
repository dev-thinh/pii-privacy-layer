#!/bin/sh
# Run from repository root with default policy. Never enable shell tracing.
set -eu
if [ -z "${PII_AUTH_TOKEN_A:-}" ]; then . ./.env; fi
base=http://127.0.0.1:8000
curl -fsS "$base/health" | jq -e '.status=="ready"' >/dev/null
token=$PII_AUTH_TOKEN_A
call() {
    method=$1 path=$2 expected=$3
    shift 3
    result=$(printf 'Authorization: Bearer %s\n' "$token" |
        curl -sS --header @- -H 'Content-Type: application/json' -X "$method" "$base/v1/$path" -w '\n%{http_code}' "$@")
    status=$(printf '%s' "$result" | tail -1)
    if [ "$status" != "$expected" ]; then echo "Unexpected HTTP $status" >&2; exit 1; fi
    printf '%s\n' "$result" | sed '$d'
}
text='Contact Alice at alice@example.com. Project Phoenix is private.'
review=$(call POST detect 200 -d "$(jq -nc --arg text "$text" '{text:$text}')")
printf '%s\n' "$review" | jq '{entities,preview}'
ref=$(echo "$review" | jq -c '{session_id,version}')
path=sessions/$(echo "$ref"|jq -er .session_id)
token=$PII_AUTH_TOKEN_B
call DELETE "$path" 404 | jq -e '.error.code=="SESSION_NOT_FOUND"'
token=$PII_AUTH_TOKEN_A
deny=$(echo "$review"|jq -ec '{version,decisions:[{entity_id:(.entities[]|select(.type=="EMAIL").id),action:"keep"}]}')
call PATCH "$path" 403 -d "$deny" | jq -e '.error.code=="POLICY_DENIED"'
patch=$(echo "$review"|jq -c --arg t "$text" '
    {version,additional_entities: (["Project Phoenix","Alice"] | map(
        . as $s | ($t|index($s)) as $i | {start:$i,end:($i+($s|length)),type:"CUSTOM"}))} as $p |
    .entities as $groups | $p | .additional_entities |= map(
        . as $span | select(any($groups[].spans[]; .[0] <= $span.start and .[1] >= $span.end)|not))')
updated=$(call PATCH "$path" 200 -d "$patch")
echo "$updated"|jq '{version,preview}'
call POST dehydrate 409 -d "$(echo "$ref"|jq -c '.+{approved:true}')" | jq -e '.error.code=="STALE_VERSION"'
approved=$(call POST dehydrate 200 -d "$(echo "$updated"|jq -c '{session_id,version,approved:true}')")
email=$(echo "$updated"|jq -er '.entities[]|select(.type=="EMAIL" and .action=="mask" and .value=="alice@example.com").placeholder')
echo "$approved"|jq -e --argjson review "$updated" --arg e "$email" '.text==$review.preview and (.text|contains($e))'
reply=$(echo "$approved"|jq -c --arg e "$email" '{session_id,version,text:("Contact "+$e+" for details.")}')
restored=$(call POST rehydrate 200 -d "$reply")
echo "$restored"|jq -e '.text=="Contact alice@example.com for details."'
echo "$restored"|jq .text
test "$(call POST rehydrate 200 -d "$reply")" = "$restored"
call DELETE "$path" 204
call POST rehydrate 404 -d "$reply"|jq -e '.error.code=="SESSION_NOT_FOUND"'
echo "Demo passed"
