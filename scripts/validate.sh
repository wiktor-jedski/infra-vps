#!/usr/bin/env bash
set -euo pipefail

status=0
if [[ $# == 0 && -f docker-compose.yml ]]; then
    if [[ -n ${GITHUB_ACTIONS:-} ]]; then echo "::group::Docker Compose"; fi
    docker compose --env-file /dev/null -f docker-compose.yml config --quiet || status=$?
    if [[ -n ${GITHUB_ACTIONS:-} ]]; then echo "::endgroup::"; fi
    if (( status )); then echo "FAIL: Docker Compose" >&2; fi
fi

# A submodule stores its Git history outside the working tree.
mounts=(-v "$PWD:$PWD:ro")
if [[ ${GITHUB_EVENT_NAME:-} == pull_request ]]; then
    mounts+=(-v "$GITHUB_EVENT_PATH:/tmp/event.json:ro"
             --env GITHUB_EVENT_NAME --env GITHUB_EVENT_PATH=/tmp/event.json)
fi
if [[ -f .git ]]; then
    git_dir=$(git rev-parse --absolute-git-dir)
    mounts+=(-v "$git_dir:$git_dir:ro")
fi

docker run --rm --pull=never --platform linux/amd64 --env GITHUB_ACTIONS \
    --user "$(id -u):$(id -g)" "${mounts[@]}" -w "$PWD" infra-validator:local "$@" || status=$?
exit "$status"
