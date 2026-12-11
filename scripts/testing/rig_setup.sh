#!/usr/bin/env bash
# rig_setup.sh <rig-name> <signed WebIDE .modl> [--rig win]
#
# Brings up a fresh rig gateway (tools/rig) and gives it everything the five live suites
# assume, then writes scripts/testing/config.local.json for it. Undo with rig_teardown.sh.
#
#   - the signed module, plus stub projects Template and Other (rig modl --project)
#   - the scriptide policy folder, which a fresh gateway lacks
#   - a throwaway Postgres on its own docker network, with the oi_customer table
#   - datasources Postgres_Test and Postgres_Faulted, the `temp` user source with an
#     Administrator role and an `admin` user, and the identity provider pointed at it
#     (rig_setup_gateway.py)
#   - config.local.json with the gateway URL, container name and the admin login
#
# The suites use `docker exec` on the gateway container, so DOCKER_HOST must point at the
# rig host: the win rig is ssh://win-host. The suites read it from the environment, so run
# them with `export DOCKER_HOST=ssh://win-host` (docs/TESTING.md).
#
# Needs a signed .modl: signing keys live on the workstation, not here. The venv at
# scripts/testing/.venv is created if missing; Chromium's system libraries are not
# installed here (`sudo .venv/bin/playwright install-deps chromium` once per host).
set -euo pipefail

[ $# -ge 2 ] || { sed -n '2,3p' "$0" >&2; exit 2; }
NAME=$1; MODL=$(readlink -f "$2"); shift 2
RIGNAME=win
[ "${1:-}" = "--rig" ] && RIGNAME=${2:?--rig needs a name}
[ "$RIGNAME" = win ] || { echo "rig_setup: only the win rig is supported (docker exec over DOCKER_HOST)" >&2; exit 2; }
[ -f "$MODL" ] || { echo "rig_setup: $MODL not found" >&2; exit 2; }

HERE=$(cd "$(dirname "$0")" && pwd)
RIG=${RIG_TOOL:-$HOME/Ignition-Work/tools/rig}
export DOCKER_HOST=ssh://win-host
C=rig-$NAME; PGC=qb-postgres-$NAME; NET=qbnet-$NAME
# 18.7 is the newest minor of the previous major; 19.0 was three weeks old when this was
# written and the gateway's bundled JDBC driver had not been tried against it.
PG_IMAGE=postgres:18.7-alpine
CONFIG=$HERE/config.local.json
POLICY_DIR=/usr/local/bin/ignition/data/modules/scriptide
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT

if [ ! -x "$HERE/.venv/bin/python" ]; then
  python3 -m venv "$HERE/.venv"
  "$HERE/.venv/bin/pip" -q install playwright
  PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright "$HERE/.venv/bin/playwright" install chromium
fi

URL=$("$RIG" up "$NAME" --rig win --wait 300 | sed -n 's/.* url=\([^ ]*\) .*/\1/p')
[ -n "$URL" ] || { echo "rig_setup: rig up gave no URL" >&2; exit 1; }

for p in Template Other; do
  mkdir -p "$TMP/$p"
  printf '{"title":"%s","description":"stub for the live suites","enabled":true,"inheritable":false}\n' "$p" > "$TMP/$p/project.json"
done
"$RIG" modl "$NAME" "$MODL" --project "$TMP/Template" --project "$TMP/Other"

docker exec "$C" mkdir -p "$POLICY_DIR"

PGPW=$(python3 -c 'import secrets; print(secrets.token_urlsafe(18))')
docker network create "$NET" >/dev/null
docker network connect "$NET" "$C"
docker run -d --name "$PGC" --network "$NET" --memory 512m \
  -e POSTGRES_PASSWORD="$PGPW" -e POSTGRES_USER=qb -e POSTGRES_DB=qbtest "$PG_IMAGE" >/dev/null
for _ in $(seq 1 30); do docker exec "$PGC" pg_isready -U qb -d qbtest >/dev/null 2>&1 && break; sleep 1; done
docker exec "$PGC" pg_isready -U qb -d qbtest >/dev/null
# Only the table name and customer_code column are used by the suite (UI_TABLE / UI_COLUMN).
docker exec "$PGC" psql -q -U qb -d qbtest -c \
  "CREATE TABLE oi_customer (customer_code text PRIMARY KEY, customer_name text)"

python3 - "$CONFIG" "$HERE/config.local.json.template" "$URL" "$C" "$("$RIG" pass "$NAME")" <<'EOF'
import json, sys
path, template, url, container, password = sys.argv[1:]
c = json.load(open(template))
c.update(gateway_url=url, gateway_url_alt=url, container_name=container, username="admin", password=password,
         module_folder=str(__import__("pathlib").Path(path).resolve().parents[2] / "build"))
json.dump(c, open(path, "w"), indent=2)
EOF

SI_GATEWAY_CONFIG=$CONFIG QB_PG_HOST=$PGC QB_PG_PASSWORD=$PGPW \
  PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright "$HERE/.venv/bin/python" "$HERE/rig_setup_gateway.py"

echo "rig_setup: $C ready at $URL; config written to $CONFIG"
