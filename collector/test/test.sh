#!/bin/sh
# The script of the test instance: every 'docker compose' command for the test instance is typed through it.
# See README.md in this folder.
#
# It runs 'docker compose' with 2 options already set:
#   -p garden-test                              the Compose project of the test instance. Production is the project "collector"
#   -f compose.yaml -f test/compose.test.yaml   the definition of production, then the changes of the test instance
# It takes the same arguments as 'docker compose':   ./test/test.sh up -d     ./test/test.sh ps     ./test/test.sh down -v

# Go to collector/, the folder of compose.yaml
cd "$(dirname "$0")/.." || exit 1
# The folder where the backup container of the test instance writes its archives.
# Created here, by you: if Docker creates it, it belongs to root
mkdir -p test/backups
exec docker compose -p garden-test -f compose.yaml -f test/compose.test.yaml "$@"
