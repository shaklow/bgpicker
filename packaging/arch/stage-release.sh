#!/usr/bin/env bash
# CI only: expose the tested files for the signing repository; never sign here.
set -euo pipefail
: "${GH_REPO:?}" "${GITHUB_SHA:?}" "${GITHUB_RUN_ID:?}" "${RUNNER_TEMP:?}"
[[ $GH_REPO == shaklow/bgpicker && $GITHUB_REF == refs/heads/umbriel-arm64 ]]
work=$(mktemp -d "$RUNNER_TEMP/bgpicker-release.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
files=(); version=
for arch in aarch64 x86_64; do
  dir=$work/$arch
  gh run download "$GITHUB_RUN_ID" --name "bgpicker-umbriel-$arch-pacman" --dir "$dir"
  mapfile -t assets < <(find "$dir" -maxdepth 1 -type f -name '*.pkg.tar.zst' -printf '%f\n')
  (("${#assets[@]}" == 1))
  file=${assets[0]}
  [[ $file =~ ^bgpicker-umbriel-([0-9][a-zA-Z0-9_.+~]*-[0-9]+(\.[0-9]+)*)-$arch\.pkg\.tar\.zst$ ]]
  v=${BASH_REMATCH[1]}
  [[ -z $version || $version == "$v" ]]; version=$v
  # The build step wrote exactly one SHA for the installed and uninstalled package.
  [[ $(wc -l < "$dir/SHA256SUMS") == 1 ]]
  read -r hash listed < "$dir/SHA256SUMS"
  [[ $hash =~ ^[a-f0-9]{64}$ && $file == "$listed" ]]
  (cd "$dir"; sha256sum --strict -c SHA256SUMS)
  files+=("$dir/$file")
done
tag="bgpicker-pacman-v$version"
# Never clobber a previously published version. New bits require a pkgrel bump.
if existing=$(gh release view "$tag" --json isDraft,isPrerelease,assets 2>/dev/null); then
  [[ $(jq -r '.isDraft' <<<"$existing") == false && $(jq -r '.isPrerelease' <<<"$existing") == true ]]
  for f in "${files[@]}"; do jq -e --arg n "${f##*/}" 'any(.assets[];.name==$n)' <<<"$existing" >/dev/null; done
  echo "$tag already published; keeping the original checked bytes."
  exit 0
fi
note="Native Arch / Arch Linux ARM inputs for myarchrepo. Install the signed packages from myarchrepo.
Build: https://github.com/$GH_REPO/actions/runs/$GITHUB_RUN_ID"
# GitHub uploads all assets while the release is still a draft.
gh release create "$tag" "${files[@]}" --draft --target "$GITHUB_SHA" --prerelease --latest=false \
  --title "BgPicker for Umbriel · Arch $version" --notes "$note"
gh release edit "$tag" --draft=false --prerelease --latest=false
