#!/usr/bin/env bash
# rig_teardown.sh <rig-name>
#
# Undoes rig_setup.sh: removes the throwaway Postgres and its data volume, its docker
# network and the rig gateway. Each step runs even if an earlier one finds nothing to remove.
set -uo pipefail

[ $# -eq 1 ] || { sed -n '2,2p' "$0" >&2; exit 2; }
NAME=$1
RIG=${RIG_TOOL:-$HOME/Ignition-Work/tools/rig}
export DOCKER_HOST=ssh://win-host

"$RIG" down "$NAME"
docker rm -f -v "qb-postgres-$NAME" >/dev/null 2>&1 && echo "removed qb-postgres-$NAME"
docker network rm "qbnet-$NAME" >/dev/null 2>&1 && echo "removed qbnet-$NAME"
exit 0
