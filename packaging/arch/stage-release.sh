#!/usr/bin/env bash
# CI only: expose the tested files for the signing repository; never sign here.
set -euo pipefail
: "${GH_REPO:?}" "${GITHUB_SHA:?}" "${GITHUB_RUN_ID:?}" "${RUNNER_TEMP:?}"
[[ $GH_REPO == shaklow/bgpicker && $GITHUB_REF == refs/heads/umbriel-arm64 ]]
work=$(mktemp -d "$RUNNER_TEMP/bgpicker-release.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
state=$(python3 packaging/arch/rolling.py gate --commit "$GITHUB_SHA")
if [[ $state != ready ]]; then echo "Not publishing: $state"; exit 0; fi
gh run download "$GITHUB_RUN_ID" --name bgpicker-rolling-recipe --dir "$work/recipe"
manifest="$work/recipe/source.json"
jq -e --arg c "$GITHUB_SHA" --arg v "$EXPECTED_PACKAGE_VERSION" --arg hash "$EXPECTED_ARCHIVE_SHA256" \
  '.commit==$c and .version==$v and .archive_sha256==$hash' "$manifest" >/dev/null
files=(); version=
for arch in aarch64 x86_64; do
  dir=$work/$arch
  gh run download "$GITHUB_RUN_ID" --name "bgpicker-umbriel-$arch-pacman" --dir "$dir"
  mapfile -t assets < <(find "$dir" -maxdepth 1 -type f -name '*.pkg.tar.zst' -printf '%f\n')
  (("${#assets[@]}" == 1))
  file=${assets[0]}
  [[ $file =~ ^bgpicker-umbriel-([0-9][a-zA-Z0-9_.+~]*-[0-9]+(\.[0-9]+)*)-$arch\.pkg\.tar\.zst$ ]]
  v=${BASH_REMATCH[1]}
  [[ $v == "$EXPECTED_PACKAGE_VERSION" && ( -z $version || $version == "$v" ) ]]; version=$v
  # The build step wrote exactly one SHA for the installed and uninstalled package.
  [[ $(wc -l < "$dir/SHA256SUMS") == 1 ]]
  read -r hash listed < "$dir/SHA256SUMS"
  [[ $hash =~ ^[a-f0-9]{64}$ && $file == "$listed" ]]
  (cd "$dir"; sha256sum --strict -c SHA256SUMS)
  files+=("$dir/$file")
done
tag="bgpicker-pacman-v$version"
# Last gate under the serialized workflow. Only this branch's head may publish,
# and no existing tag (including a same-distance rewrite) may be replaced.
state=$(python3 packaging/arch/rolling.py gate --commit "$GITHUB_SHA")
if [[ $state != ready ]]; then echo "Not publishing: $state"; exit 0; fi
note="Native Arch / Arch Linux ARM inputs for myarchrepo. The repository separately verifies and signs these packages.
Source: $GITHUB_SHA
Source archive SHA-256: $EXPECTED_ARCHIVE_SHA256
Build: https://github.com/$GH_REPO/actions/runs/$GITHUB_RUN_ID"
# GitHub uploads all assets while the release is still a draft.
gh release create "$tag" "${files[@]}" "$manifest" "$work/recipe/PKGBUILD" --draft --target "$GITHUB_SHA" --prerelease --latest=false \
  --title "BgPicker for Umbriel · Arch $version" --notes "$note"
# If a new push arrived during upload, this unpublished draft stays private.
# Do not overwrite files, move tags, or publish an obsolete revision.
head_now=$(gh api "repos/$GH_REPO/git/ref/heads/umbriel-arm64" --jq '.object.sha')
if [[ $head_now != "$GITHUB_SHA" ]]; then echo "Head moved during upload; leaving this draft unpublished."; exit 0; fi
gh release edit "$tag" --draft=false --prerelease --latest=false
# Only actually published inputs trigger the downstream handoff.
printf 'published=true\n' >> "$GITHUB_OUTPUT"
