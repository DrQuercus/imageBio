#!/usr/bin/env bash
# Builds the image, runs the stack of docker-compose.yml (imageBio alone, plain http, its own
# accounts) on this machine with throw-away data, and checks from outside what
# docs/exploitation.md promises: nobody in before an account exists, the first account made on
# the command line, signing in and out, a temporary password, that an identity cannot be
# forged, personal keys, the Live mode, then a backup (which holds no password) and a restore.
#
# Run by the CI on every push. For a machine that does NOT already run imageBio: it uses its
# own project name, directories and port, and removes everything when it ends.
set -euo pipefail
cd "$(dirname "$0")"

port=${SMOKE_PORT:-8088}
password="correct horse battery staple"
given="given by an administrator"
project=imagebio-smoke
work=$(mktemp -d)
env_file=$work/env
base=http://127.0.0.1:$port
config=/etc/imagebio/imagebio.toml
root=$work/root.cookies
alice=$work/alice.cookies

dc() { docker compose --project-name "$project" --env-file "$env_file" -f docker-compose.yml "$@"; }

finish() {
    status=$?
    if [ "$status" -ne 0 ]; then
        echo "── FAILED: last lines of the service ──" >&2
        dc logs --tail 60 >&2 || true
    fi
    dc down --volumes --remove-orphans >/dev/null 2>&1 || true
    rm -rf "$work" 2>/dev/null || true
    exit "$status"
}
trap finish EXIT

ask() { curl --silent --show-error --max-time 20 "$@"; }
status_of() { ask --output /dev/null --write-out '%{http_code}' "$@" || true; }
json=(-H "Content-Type: application/json")

expect() { # expect <wanted status> <what is checked> <curl arguments...>
    local wanted=$1 what=$2 got
    shift 2
    got=$(status_of "$@")
    if [ "$got" != "$wanted" ]; then
        echo "FAILED  $what: status $got, expected $wanted" >&2
        exit 1
    fi
    echo "ok      $what ($got)"
}

field() { python3 -c 'import json, sys; print(eval(sys.argv[1], {"d": json.load(sys.stdin)}))' "$1"; }
same() { # same <got> <wanted> <what is checked>
    [ "$1" = "$2" ] || { echo "FAILED  $3: $1" >&2; exit 1; }
    echo "ok      $3: $1"
}
credentials() { python3 -c 'import json, sys; print(json.dumps({"user": sys.argv[1], "password": sys.argv[2]}))' "$1" "$2"; }
sign_in() { # sign_in <cookie jar> <name> <password> [curl arguments...]
    local jar=$1 body
    body=$(credentials "$2" "$3")
    shift 3
    ask --cookie-jar "$jar" --request POST "${json[@]}" --data "$body" "$@" "$base/api/session"
}
account() { dc exec -T imagebio imagebio account "$@" --config "$config"; }

echo "── configuration ──"
mkdir -p "$work/data" "$work/state" "$work/backups"
metrics_token=$(openssl rand -hex 16)
cat >"$env_file" <<END
IMAGEBIO_VERSION=smoke
IMAGEBIO_HTTP_PORT=$port
IMAGEBIO_UID=$(id -u)
IMAGEBIO_GID=$(id -g)
IMAGEBIO_DATA=$work/data
IMAGEBIO_STATE=$work/state
IMAGEBIO_BACKUPS=$work/backups
IMAGEBIO_METRICS_TOKEN=$metrics_token
END
dc config --quiet
echo "ok      the compose file is accepted"

echo "── image ──"
dc build --quiet imagebio
# three exposures written by the simulated microscope, as the account of the server
docker run --rm --user "$(id -u):$(id -g)" --volume "$work/data:/out" imagebio:smoke \
    simulate /out/session --count 3 --rate 36000 --size 256 >/dev/null
echo "ok      image built, a simulated session written"

echo "── stack, before any account ──"
dc up --detach --wait --wait-timeout 180
for _ in $(seq 60); do
    [ "$(status_of "$base/healthz")" = 200 ] && break
    sleep 1
done
expect 200 "the health check is open" "$base/healthz"
expect 200 "the page is served to anybody: it is where one signs in" "$base/"
expect 401 "the API answers nobody who has not signed in" "$base/api/me"
expect 401 "nor the files" "$base/api/fs/list?path=microscope"
same "$(ask "$base/api/session" | field '(d["auth_mode"], d["user"], d["setup"])')" \
    "('accounts', None, True)" "the server says that the first account is still to be made"
expect 401 "nobody signs in before an account exists" --request POST "${json[@]}" \
    --data "$(credentials root "$password")" "$base/api/session"
expect 401 "monitoring asks for its token" "$base/metrics"
expect 200 "and answers its bearer" -H "Authorization: Bearer $metrics_token" "$base/metrics"

echo "── the first account, on the command line ──"
printf '%s\n' "$password" | account set root --admin --password-stdin
account list | grep -q "^root  administrator$" ||
    { echo "FAILED  the account made is not listed as an administrator" >&2; exit 1; }
echo "ok      an administrator made with 'imagebio account set'"
expect 401 "a wrong password is refused" --request POST "${json[@]}" \
    --data "$(credentials root "not the password")" "$base/api/session"
cookie=$(sign_in "$root" root "$password" --dump-header - --output /dev/null | grep -i '^set-cookie:')
case $cookie in
*HttpOnly*SameSite=Strict*) ;;
*) echo "FAILED  the session cookie is not HttpOnly and SameSite=Strict" >&2 && exit 1 ;;
esac
case $cookie in
*Secure*) echo "FAILED  a Secure cookie over http: the browser would never send it back" >&2 && exit 1 ;;
esac
echo "ok      signing in gives a session cookie that scripts cannot read and other sites cannot use"
same "$(ask --cookie "$root" "$base/api/me" | field '(d["user"], d["admin"], d["auth_mode"])')" \
    "('root', True, 'accounts')" "the session is the administrator's"
same "$(ask "$base/api/session" | field '(d["user"], d["setup"])')" \
    "(None, False)" "somebody who has not signed in learns nothing more"

echo "── what is not believed ──"
expect 401 "a name in a header is no identity" -H "X-Forwarded-User: root" -H "X-Forwarded-Groups: admin" "$base/api/me"
same "$(ask --cookie "$root" -H "X-Forwarded-User: mallory" -H "X-Forwarded-Groups: admin" "$base/api/me" |
    field '(d["user"], d["groups"])')" "('root', [])" "beside a session, headers change nothing"
expect 403 "a request sent by another site is refused" --cookie "$root" --request DELETE \
    -H "Origin: http://evil.example" "$base/api/session"
expect 403 "signing in from another site too" --request POST "${json[@]}" -H "Origin: http://evil.example" \
    --data "$(credentials root "$password")" "$base/api/session"
expect 200 "and the session it aimed at is still open" --cookie "$root" "$base/api/me"
# no allowed_hosts in the example: an address is answered, a name somebody pointed here is not
expect 403 "the server does not answer under a name it was not given" -H "Host: imagebio.evil.example" \
    "$base/api/session"
expect 403 "nor does it sign anybody in under one" --request POST "${json[@]}" -H "Host: imagebio.evil.example" \
    --data "$(credentials root "$password")" "$base/api/session"
expect 200 "health checks are answered under any name" -H "Host: imagebio" "$base/healthz"

echo "── a second account, made in the page ──"
expect 200 "the administrator makes an account with a temporary password" --cookie "$root" --request PUT \
    "${json[@]}" --data "$(python3 -c 'import json, sys; print(json.dumps({"name": "alice", "password": sys.argv[1]}))' "$given")" \
    "$base/api/admin/passwords"
same "$(sign_in "$alice" alice "$given" | field '(d["user"], d["temporary"])')" \
    "('alice', True)" "its owner signs in with it"
expect 403 "which opens nothing" --cookie "$alice" "$base/api/me"
expect 403 "not even the files" --cookie "$alice" "$base/api/fs/list?path=microscope"
expect 200 "but lets a password be chosen" --cookie "$alice" --request PUT "${json[@]}" \
    --data "$(python3 -c 'import json, sys; print(json.dumps({"current": sys.argv[1], "new": sys.argv[2]}))' "$given" "$password of alice")" \
    "$base/api/me/password"
same "$(ask --cookie "$alice" "$base/api/me" | field '(d["user"], d["admin"])')" \
    "('alice', False)" "after which the same session is a user's"
expect 401 "the temporary password no longer works" --request POST "${json[@]}" \
    --data "$(credentials alice "$given")" "$base/api/session"
expect 403 "a user does not administer" --cookie "$alice" --request PUT "${json[@]}" \
    --data '{"name": "mallory", "password": "a password long enough"}' "$base/api/admin/passwords"
expect 403 "nor reads the configuration" --cookie "$alice" "$base/api/admin/settings"

echo "── data and Live mode ──"
ask --cookie "$alice" "$base/api/fs/list?path=microscope/session" | grep -q "Images-Disc1" ||
    { echo "FAILED  the data are not listed" >&2; exit 1; }
echo "ok      the data mounted read-only are listed"
watch=$(ask --cookie "$alice" --request POST "$base/api/live/watches?path=microscope/session" | field 'd["id"]')
acquired=0
for _ in $(seq 90); do
    acquired=$(ask --cookie "$alice" "$base/api/live/watches/$watch" | field 'd["acquired"]')
    [ "$acquired" -ge 3 ] && break
    sleep 1
done
[ "$acquired" -ge 3 ] || { echo "FAILED  the Live mode found $acquired exposure(s) of 3" >&2; exit 1; }
echo "ok      the Live mode indexed the $acquired exposures of the session"

echo "── personal keys ──"
made_key=$(ask --cookie "$alice" --request POST "${json[@]}" --data '{"name": "smoke", "days": 1}' "$base/api/me/keys")
key=$(printf '%s' "$made_key" | field 'd["key"]')
by_key() { ask -H "Authorization: Bearer $key" "$@"; }
expect 200 "a personal key reads without a session" -H "Authorization: Bearer $key" "$base/api/me"
seen=$(by_key "$base/api/live/watches/$watch" | field 'd["acquired"]')
[ "$seen" -ge 3 ] || { echo "FAILED  the key does not see alice's watch: $seen" >&2; exit 1; }
echo "ok      with the rights of its owner: alice's watch, $seen exposures"
expect 401 "a wrong key is refused" -H "Authorization: Bearer ibk_${key:4:20}wrong" "$base/api/me"
expect 403 "a key only reads" --request POST -H "Authorization: Bearer $key" \
    "$base/api/live/watches?path=microscope/session"
expect 401 "a key beside somebody else's session is no identity" --cookie "$root" \
    -H "Authorization: Bearer $key" "$base/api/me"
by_key "$base/api/ai/imagebio_ai.py" >"$work/imagebio_ai.py"
grep -q "^def serve_mcp" "$work/imagebio_ai.py" ||
    { echo "FAILED  the client for assistants is not served" >&2; exit 1; }
echo "ok      the client for assistants is served to users"
expect 200 "its owner changes password again" --cookie "$alice" --request PUT "${json[@]}" \
    --data "$(python3 -c 'import json, sys; print(json.dumps({"current": sys.argv[1], "new": sys.argv[2]}))' "$password of alice" "$password")" \
    "$base/api/me/password"
expect 401 "and the key made under the old password is revoked" -H "Authorization: Bearer $key" "$base/api/me"

echo "── signing out ──"
sign_in "$work/second.cookies" alice "$password" >/dev/null
expect 200 "a second session of the same account" --cookie "$work/second.cookies" "$base/api/me"
expect 200 "signs out" --cookie "$work/second.cookies" --request DELETE "$base/api/session"
expect 401 "and its cookie is worth nothing, whatever the browser kept" --cookie "$work/second.cookies" "$base/api/me"
expect 200 "the other session goes on" --cookie "$alice" "$base/api/me"

echo "── backup, loss, restore ──"
made=$(dc exec -T imagebio imagebio backup /backups --config "$config" --keep 14 | sed -n 's/^backup written to //p')
backup=$work/backups/$(basename "$made")
[ -f "$backup/manifest.json" ] || { echo "FAILED  no backup written" >&2; exit 1; }
# passwords and sessions stay out of backups: neither the file, nor anything it holds
[ -s "$work/state/accounts.json" ] || { echo "FAILED  no accounts file in the state directory" >&2; exit 1; }
[ -z "$(find "$backup" -name 'accounts*')" ] || { echo "FAILED  the accounts file is in the backup" >&2; exit 1; }
python3 - "$work/state/accounts.json" "$backup" <<'END'
import json, pathlib, sys

def strings(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)
    elif isinstance(value, str) and len(value) >= 32:
        yield value

secrets = set(strings(json.loads(pathlib.Path(sys.argv[1]).read_text())))
assert len(secrets) >= 4, "the accounts file holds no hash: nothing was compared"
for path in pathlib.Path(sys.argv[2]).rglob("*"):
    if path.is_file():
        held = path.read_bytes()
        for secret in secrets:
            assert secret.encode() not in held and bytes.fromhex(secret) not in held, path.name
END
echo "ok      backup written while the server runs: it holds no password hash and no session"
if dc exec -T imagebio imagebio restore "$made" --config "$config" --force 2>/dev/null; then
    echo "FAILED  a restore was accepted under a running server" >&2
    exit 1
fi
echo "ok      a restore is refused meanwhile"
dc stop imagebio >/dev/null 2>&1
rm -f "$work"/state/live.sqlite*
dc run --rm -T imagebio restore "$made" --config "$config"
dc up --detach --wait --wait-timeout 120 imagebio
for _ in $(seq 30); do
    [ "$(status_of --cookie "$alice" "$base/api/me")" = 200 ] && break
    sleep 1
done
expect 200 "after a restart, sessions are still open" --cookie "$alice" "$base/api/me"
same "$(ask --cookie "$alice" "$base/api/live/watches" | field '[(w["id"], w["path"]) for w in d["watches"]]')" \
    "[($watch, 'microscope/session')]" "after losing its index and a restore, the server shows the watch"
again=$(ask --cookie "$alice" "$base/api/live/watches/$watch" | field 'd["acquired"]')
[ "$again" -ge 3 ] || { echo "FAILED  after the restore: $again exposure(s)" >&2; exit 1; }
echo "ok      and its $again exposures"

echo "── an account removed on the command line ──"
account remove alice
sleep 2 # a running server looks at the accounts file once a second
expect 401 "is out within seconds, without a restart" --cookie "$alice" "$base/api/me"
expect 401 "and cannot sign in" --request POST "${json[@]}" \
    --data "$(credentials alice "$password")" "$base/api/session"
expect 200 "the administrator is still in" --cookie "$root" "$base/api/me"
echo "── all checks passed ──"
