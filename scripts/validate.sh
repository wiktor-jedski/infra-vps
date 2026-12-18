#!/usr/bin/env bash
set -euo pipefail

if [[ $# == 0 && -f docker-compose.yml ]]; then
    docker compose --env-file /dev/null -f docker-compose.yml config --quiet
fi

# A submodule stores its Git history outside the working tree.
mounts=(-v "$PWD:$PWD:ro")
if [[ -f .git ]]; then
    git_dir=$(git rev-parse --absolute-git-dir)
    mounts+=(-v "$git_dir:$git_dir:ro")
fi

exec docker run --rm --pull=never --platform linux/amd64 \
    --user "$(id -u):$(id -g)" "${mounts[@]}" -w "$PWD" infra-validator:local "$@"
