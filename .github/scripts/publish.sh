#!/usr/bin/env bash
set -euo pipefail

# Only trusted main supplies this script. The downloaded files stay in candidate/.
check_pair() {
    local directory=$1 expected
    expected=$(jq -er '.output_sha256' "$directory/receipt.json")
    test "$(sha256sum "$directory/unsigned.apk" | cut -d ' ' -f1)" = "$expected"
}

check_pair candidate
input=$(jq -er '.input_sha256' candidate/receipt.json)
# Tree IDs work on a shallow checkout and ignore unrelated app and README edits.
source_id=$(git ls-tree HEAD -- "apps/$APP" dw.py tools.toml gradle gradle.properties patches/build.gradle.kts settings.gradle.kts | sha256sum)
TAG="$APP-${input:0:16}-${source_id:0:12}"

if existing=$(gh release view "$TAG" --json isDraft,isPrerelease,assets); then
    jq -e '.isDraft == false and .isPrerelease == true and
           ([.assets[].name] | sort) == ["receipt.json","unsigned.apk"] and
           all(.assets[]; .state == "uploaded" and .size > 0)' <<< "$existing"
    previous=$(mktemp -d)
    trap 'rm -r "$previous"' EXIT
    gh release download "$TAG" --dir "$previous" --pattern receipt.json --pattern unsigned.apk
    check_pair "$previous"
    test "$(jq -er '.input_sha256' "$previous/receipt.json")" = "$input"
    echo "Verified existing release $TAG"
else
    gh release create "$TAG" candidate/unsigned.apk candidate/receipt.json --target "$GITHUB_SHA" \
        --prerelease --latest=false --title "$TAG" \
        --notes "Unsigned candidate. Verify receipt.json and sign locally before installation."
fi
