#!/usr/bin/env bash
# Exercise the real release script against a disposable stand-in for GitHub.
set -euo pipefail
script=$PWD/.github/scripts/publish.sh
GIT_DIR=$(git rev-parse --absolute-git-dir)
export GIT_DIR
root=$(mktemp -d)
trap 'rm -r "$root"' EXIT
cd "$root"
export APP=fixture GITHUB_SHA=abcdef0123456789
mkdir candidate
echo "original candidate" > candidate/unsigned.apk
digest=$(sha256sum candidate/unsigned.apk | cut -d ' ' -f1)
jq -n --arg digest "$digest" '{input_sha256:"0123456789abcdef",output_sha256:$digest}' > candidate/receipt.json

gh() {
    case "$1 $2" in
        'release view') test -f published && cat published ;;
        'release create')
            [[ "$3" == fixture-0123456789abcdef-* ]]
            test "$6" = --target
            test "$7" = "$GITHUB_SHA"
            test "$8" = --prerelease
            test "$9" = --latest=false
            echo "$3" > tag
            mkdir remote
            cp "$4" "$5" remote/
            echo '{"isDraft":false,"isPrerelease":true,"assets":[{"name":"receipt.json","size":90,"state":"uploaded"},{"name":"unsigned.apk","size":10,"state":"uploaded"}]}' > published ;;
        'release download') test "$3" = "$(cat tag)"
            cp remote/* "$5/" ;;
        *) exit 1 ;;
    esac
}
export -f gh
bash "$script"
cmp candidate/unsigned.apk remote/unsigned.apk
bash "$script"
echo corrupted > remote/unsigned.apk
if bash "$script"; then exit 1; fi
echo '{"isDraft":true,"assets":[]}' > published
if bash "$script"; then exit 1; fi
rm published
echo corrupted > candidate/unsigned.apk
if bash "$script"; then exit 1; fi
test ! -f published
