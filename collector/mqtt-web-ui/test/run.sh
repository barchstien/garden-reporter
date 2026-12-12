#!/bin/sh
# Runs the automated tests of mqtt-web-ui. README.md, next to this script, says what they cover.
#
#   ./test/run.sh           every test
#   ./test/run.sh logic     only the first stage: the rules of the service, which need no other container (10 seconds)
#   LIVE=test_live.Files ./test/run.sh  the first stage, then only these tests in place of the second stage. No third stage
#   SHOTS=/a/folder ./test/run.sh       also saves 6 pictures of the page into that folder
#   FONTS=/a/folder ./test/run.sh       gives the fonts of that folder to the browser, which has few of its own
#   LOG_LINES=200 ./test/run.sh         after a failure, prints the last 200 lines of the log of the service, in place of 80
#
# The script builds the image of the service from the folder above, collector/mqtt-web-ui/, under the name
# garden-mqtt-web-ui-test, and starts 3 containers on a Docker network of their own, which reaches nothing else:
# a Mosquitto, the service, and a Chromium browser without a screen. No test connects to the Mosquitto of production,
# so no message of a test reaches a heat pump.
# The script removes its containers and its network when it ends, also when it is interrupted.
# After a failure of the second or third stage, it prints the log of the service after the output of the tests.
set -eu
cd "$(dirname "$0")/.."

IMAGE=garden-mqtt-web-ui-test
NET=mqtt-web-ui-test
BROKER=$NET-mosquitto SERVICE=$NET-service BROWSER=$NET-chrome
# The Mosquitto of the tests runs the image that ../compose.yaml names for mosquitto: the tests follow production
MOSQUITTO_IMAGE=$(sed -n 's/^ *image: *\(eclipse-mosquitto:[^ #]*\).*/\1/p' ../compose.yaml | head -n 1)
# Chromium 124. The digest names 1 image: the name alone would name the newest one
BROWSER_IMAGE=zenika/alpine-chrome@sha256:eb3378c1ed0079f94db054a5fe1aaa790a254ec0d6bbc67eda052420d86a179d

[ -n "$MOSQUITTO_IMAGE" ] || { echo "../compose.yaml names no image eclipse-mosquitto" >&2; exit 2; }
for folder in "${SHOTS:-}" "${FONTS:-}"; do
    # Docker takes a value without "/" as the name of a volume, and creates a missing folder as root
    case $folder in
        '') ;;
        /*) [ -d "$folder" ] || { echo "SHOTS and FONTS take a folder that exists: $folder" >&2; exit 2; } ;;
        *) echo "SHOTS and FONTS take an absolute path: $folder" >&2; exit 2 ;;
    esac
done

clean() {
    docker rm --force --volumes "$BROKER" "$SERVICE" "$BROWSER" >/dev/null 2>&1 || true
    docker network rm "$NET" >/dev/null 2>&1 || true
}

echo "== the image of the service"
previous=$(docker image inspect --format '{{.Id}}' "$IMAGE" 2>/dev/null || true)
docker build --quiet --tag "$IMAGE" . >/dev/null
# After a change of the folder, the image of the run before has no name left: it is removed
if [ -n "$previous" ] && [ "$(docker image inspect --format '{{len .RepoTags}}' "$previous" 2>/dev/null)" = 0 ]; then
    docker image rm "$previous" >/dev/null 2>&1 || true
fi

echo "== the rules of the service (no network)"
docker run --rm --network none --volume "$PWD/test":/app/test:ro --workdir /app/test -e PYTHONPATH=/app \
    "$IMAGE" python -B -m unittest test_parts test_logic test_schedule
[ "${1:-}" = logic ] && exit 0

clean
trap clean EXIT
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM      # this shell runs the EXIT trap after "exit", not after a signal
# --internal: no route to another network. gateway_mode_ipv4=isolated: the server has no address on this network,
# so the containers reach no port of the server either
docker network create --internal --ipv6=false -o com.docker.network.bridge.gateway_mode_ipv4=isolated "$NET" >/dev/null
docker run --detach --name "$BROKER" --network "$NET" --pull never "$MOSQUITTO_IMAGE" mosquitto -c /mosquitto-no-auth.conf >/dev/null
docker run --detach --name "$SERVICE" --network "$NET" --volume /data \
    -e TZ=Europe/Paris -e MQTT_URL="mqtt://$BROKER:1883" -e TIME_SCALE=0.1 "$IMAGE" >/dev/null
docker run --detach --name "$BROWSER" --network "$NET" --pull never --cap-drop ALL --security-opt no-new-privileges --memory 1g \
    ${FONTS:+--volume "$FONTS":/usr/share/fonts/extra:ro} "$BROWSER_IMAGE" --no-sandbox --user-data-dir=/tmp/profile --remote-debugging-port=9222 about:blank >/dev/null

# The tests run in the network of the browser: from there they reach the 3 containers, and the browser reaches their relay
live() {
    docker run --rm --network "container:$BROWSER" --user "$(id -u):$(id -g)" --workdir /app/test -e PYTHONPATH=/app \
        -e MQTT_HOST="$BROKER" -e SERVICE="http://$SERVICE:8090" -e CHROME=http://127.0.0.1:9222 ${SHOTS:+-e SHOTS=/shots --volume "$SHOTS":/shots} \
        --volume "$PWD/test":/app/test:ro "$IMAGE" python -B -m unittest "$@" || failed "a test failed"
}
failed() {
    echo "== $1. The log of the service:"
    docker logs "$SERVICE" 2>&1 | tail -n "${LOG_LINES:-80}"
    exit 1
}

echo "== the service with a broker, over HTTP, and the page in a browser"
live ${LIVE:-test_live test_page}
[ -n "${LIVE:-}" ] && exit 0

echo "== Mosquitto restarts, then the service"
live test_restart.Before
docker restart "$BROKER" >/dev/null
live test_restart.AfterMosquitto
# A stop that is asked for is not a failure: the service must not write its warning of a lost connection then
lost=$(docker logs "$SERVICE" 2>&1 | grep -c "the connection to Mosquitto is lost" || true)
before=$(date +%s)
docker stop --time 20 "$SERVICE" >/dev/null
[ $(( $(date +%s) - before )) -le 5 ] || failed "the service took more than 5 seconds to stop"
[ "$(docker inspect --format '{{.State.ExitCode}}' "$SERVICE")" = 0 ] || failed "the service did not stop with status 0"
docker logs "$SERVICE" 2>&1 | grep -q "Traceback" && failed "the service wrote an error while it ran or stopped"
[ "$(docker logs "$SERVICE" 2>&1 | grep -c "the connection to Mosquitto is lost" || true)" = "$lost" ] || failed "the service wrote a warning when it stopped"
docker start "$SERVICE" >/dev/null
live test_restart.AfterService
echo "== every test passed"
