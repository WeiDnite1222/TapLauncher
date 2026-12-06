#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 || -z $1 ]]; then
    printf 'Usage: %s <tag-or-commit-sha>\n' "${0##*/}" >&2
    exit 1
fi

requested_version=$1
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

if [[ ! -e core_lib/.git ]]; then
    git submodule update --init --checkout -- core_lib
fi

git -C core_lib fetch origin --tags

if ! core_lib_commit=$(git -C core_lib rev-parse --verify --quiet --end-of-options "refs/tags/${requested_version}^{commit}") &&
   ! core_lib_commit=$(git -C core_lib rev-parse --verify --quiet --end-of-options "${requested_version}^{commit}"); then
    printf 'Error: Could not resolve the requested core_lib version "%s".\n' "$requested_version" >&2
    exit 1
fi

git -C core_lib checkout --detach "$core_lib_commit"

if git diff --quiet --ignore-submodules=dirty HEAD -- core_lib; then
    printf 'core_lib is already pinned to %s.\n' "$core_lib_commit"
    exit 0
elif [[ $? -ne 1 ]]; then
    exit 1
fi

git diff --submodule=log --ignore-submodules=dirty HEAD -- core_lib
git commit --only -m "Pin core_lib to $requested_version" -- core_lib
