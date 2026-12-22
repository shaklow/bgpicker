#!/usr/bin/env bash
# Runs only in the disposable native Arch/ALARM packaging container.
set -euo pipefail
arch=$(uname -m); test "$arch" = "$PACKAGE_ARCH"
unset CARGO_TARGET_DIR BGPICKER_DIR BGPICKERCTL BGPICKER_DAEMON BGPICKER_PICKER
export LC_ALL=C
sed -i -e 's/^CheckSpace/#CheckSpace/' -e 's/^#DisableSandbox/DisableSandbox/' /etc/pacman.conf
# Minimal OCI images prune /usr/share/doc via pacman NoExtract; enable
# documentation in this temporary filesystem so -Qkk checks the complete package.
for cfg in /etc/pacman.conf /etc/pacman.d/*.conf; do
    [[ ! -f "$cfg" ]] || sed -Ei 's/^([[:space:]]*NoExtract[[:space:]]*=)/#\1/' "$cfg"
done
install -d -m755 /usr/share/doc
pacman-key --init
if [[ $arch == aarch64 ]]; then pacman-key --populate archlinuxarm; else pacman-key --populate archlinux; fi
pacman -Syu --needed --noconfirm base-devel git rust pkgconf curl ca-certificates gnupg jq
# A signed real Phonewave package, not a dummy "provides" fixture.
if [[ $arch == aarch64 ]]; then
    key=AE4108FA5E91E26BE0EE331E0F5B3AD16E023091
    ff=ffmpeg-denial-2:9.1-5-aarch64.pkg.tar.zst
    upstream=dfbb300b6f97a89752c9b9233d4975b6eec959ec
    curl --retry 3 -fsSL "https://raw.githubusercontent.com/denialwm/phonewave/$upstream/image/rootfs/usr/share/phonewave-system/denial-repo-key.asc" -o /tmp/denial.asc
    test "$(gpg --with-colons --show-keys /tmp/denial.asc | awk -F: '$1=="fpr"{print $10;exit}')" = "$key"
    pacman-key --add /tmp/denial.asc; pacman-key --lsign-key "$key"
    curl --retry 3 -fsSL "https://packages.denialwm.org/phone/aarch64/$ff" -o "/tmp/$ff"
    echo "7e4f03447ab86f25a3b6fa6798ad6ce48417e33ac620c03471880d008877dd87  /tmp/$ff" | sha256sum -c -
    # Detached signature from the official signed-package metadata.
    printf '%s' 'iHUEABYKAB0WIQQLBWWwJA2DxrvlWCNr4hyqzdDMtwUCaypVBAAKCRBr4hyqzdDMtyHMAQC5GG303wxLflFe4zPUMQ80iekGfv+obOrruzJVvQCXTQD/eDakEHAgZitApzEwZl9aS3i/98PYWrDkSc4jXQysxQ4=' | base64 -d > "/tmp/$ff.sig"
    pacman-key --verify "/tmp/$ff.sig" "/tmp/$ff"
    pacman -U --noconfirm "/tmp/$ff"
    pacman -Q ffmpeg-denial
else
    pacman -S --needed --noconfirm ffmpeg
fi
provider=$(pacman -Qqo /usr/bin/ffmpeg); ffs=$(pacman -Q "$provider")
pacman -S --noconfirm --needed libdrm libglvnd wayland libxkbcommon mesa fontconfig imagemagick util-linux gawk python noto-fonts-cjk ttf-dejavu procps-ng swaybg file
if [[ ${BGPICKER_PACKAGE_GUI:-0} == 1 ]]; then pacman -S --needed --noconfirm umbriel noctalia dbus wtype; fi
useradd --create-home -s /bin/bash builder
# No sudoers access for builder. Installation/removal occur separately under pacman.
install -d -o builder -g builder /home/builder/recipe
jq -e --arg sha "$EXPECTED_SOURCE_COMMIT" --arg ver "$EXPECTED_PACKAGE_VERSION" --arg hash "$EXPECTED_ARCHIVE_SHA256" \
    '.commit==$sha and .version==$ver and .archive_sha256==$hash' /recipe/source.json >/dev/null
grep -Fx "_commit=$EXPECTED_SOURCE_COMMIT" /recipe/PKGBUILD
cp /recipe/{PKGBUILD,UPSTREAM-NOTICE,USAGE.md} /home/builder/recipe/
cd /home/builder/recipe
# Arch Linux ARM may default to .pkg.tar.xz. Select the requested format
# explicitly in CI, not by renaming an archive or assuming a build output path.
cp /etc/makepkg.conf /tmp/bg-makepkg.conf
printf "\nSRCDEST='/home/builder/recipe'\n" >> /tmp/bg-makepkg.conf
printf '\nPKGEXT=\x27.pkg.tar.zst\x27\nPKGDEST=\x27/home/builder/recipe\x27\n' >> /tmp/bg-makepkg.conf
runuser -u builder -- env HOME=/home/builder CARGO_PROFILE_TEST_DEBUG=0 CARGO_PROFILE_DEV_DEBUG=0 makepkg --config /tmp/bg-makepkg.conf --cleanbuild --noconfirm
set -x
pkg=$(runuser -u builder -- env HOME=/home/builder makepkg --config /tmp/bg-makepkg.conf --packagelist)
test -f "$pkg"
pkgver=$(bsdtar -xOf "$pkg" .PKGINFO | sed -n 's/^pkgver = //p')
test "$pkgver" = "$EXPECTED_PACKAGE_VERSION"
test "$(vercmp "$pkgver" 0.1.0.umbriel1-3)" = 1
# Check the actual downloaded archive even after makepkg's own checksum check.
printf '%s  %s\n' "$EXPECTED_ARCHIVE_SHA256" "bgpicker-$EXPECTED_SOURCE_COMMIT.tar.gz" | sha256sum --strict -c -
test "$(basename "$pkg")" = "bgpicker-umbriel-$pkgver-$arch.pkg.tar.zst"
zstd -t -- "$pkg"
bsdtar -xOf "$pkg" .PKGINFO >/tmp/bg-PKGINFO
grep -E '^(pkgname|pkgver|arch|depend) =' /tmp/bg-PKGINFO
grep -Fx 'pkgname = bgpicker-umbriel' /tmp/bg-PKGINFO
grep -Fx "arch = $arch" /tmp/bg-PKGINFO
grep -Fx "depend = python" /tmp/bg-PKGINFO
grep -Fx "depend = ffmpeg" /tmp/bg-PKGINFO
for lib in libavcodec libavformat libavutil libswscale; do
    grep -Eq "^depend = $lib\\.so=[0-9]+-64$" /tmp/bg-PKGINFO
done
mkdir /tmp/personal; chown builder:builder /tmp/personal
pacman -U --noconfirm "$pkg"
test "$(pacman -Q "$provider")" = "$ffs"
pacman -Qkk bgpicker-umbriel
test -x /usr/share/bgpicker/noctalia_palette.py
test -r /usr/share/bgpicker/lockscreen_preview.py
test -s /usr/share/doc/bgpicker-umbriel/README.md
test -s /usr/share/doc/bgpicker-umbriel/examples/umbriel.toml
for exe in bgpicker bgpickerctl bgpicker-daemon bgpicker-picker bgpicker-layered bgpicker-splash; do
    test "$(pacman -Qqo "/usr/bin/$exe")" = bgpicker-umbriel
    if [[ $exe != bgpicker ]]; then
        readelf -h "/usr/bin/$exe" | grep -E 'AArch64|X86-64'
        ldd "/usr/bin/$exe" >/tmp/bg-ldd
        if grep -F 'not found' /tmp/bg-ldd; then exit 1; fi
    fi
done
# Installed launcher from an unrelated working directory, with no checkout in PATH.
cd /tmp/personal
runuser -u builder -- env -i HOME=/tmp/personal PATH=/usr/bin XDG_DATA_HOME=/tmp/personal/data bash -eu -o pipefail -c '
    mkdir -p wallpapers dynamic; : > simple_wallpaper.sh
    /usr/bin/bgpicker config path | grep -Fx "config_file: $HOME/.config/bgpicker/config.toml"
    /usr/bin/bgpicker config dump --json | jq -e --arg root "$XDG_DATA_HOME/bgpicker" ".paths | .wallpapers_dir == (\$root + \"/wallpapers\") and .videos_dir == (\$root + \"/dynamic\") and .layered_dir == (\$root + \"/layered\")"
    /usr/bin/bgpicker lockscreen-path | grep -Fx "$HOME/.local/state/bgpicker/lockscreen/current.png"
    test ! -e "$HOME/.local/state/bgpicker/lockscreen"
    /usr/bin/bgpicker config init
    /usr/bin/bgpicker config check
    if /usr/bin/bgpicker status --no-start; then exit 1; fi
    test -z "$(ls -A "$HOME/.config" | grep -v "^bgpicker$" || :)"
    echo sentinel > "$HOME/data-keep"
'
if [[ ${BGPICKER_PACKAGE_GUI:-0} == 1 ]]; then
    # Log exact shell/compositor versions for installed-package integration evidence.
    pacman -Q umbriel noctalia wtype
    # udmabuf usually belongs to the runner's kvm group, not this
    # container's build user. Grant only that user on this disposable node.
    if ! runuser -u builder -- test -w /dev/udmabuf; then
        chgrp "$(id -gn builder)" /dev/udmabuf
        chmod g+rw /dev/udmabuf
    fi
    runuser -u builder -- test -w /dev/udmabuf
    runuser -u builder -- env HOME=/home/builder PATH=/usr/bin BGPICKER_TEST_BINDIR=/usr/bin BGPICKER_TEST_LAUNCHER=/usr/bin/bgpicker BGPICKER_TEST_NOCTALIA=1 timeout 200 bash /inputs/tests/umbriel-smoke.sh
fi
pacman -R --noconfirm bgpicker-umbriel
test ! -e /usr/bin/bgpicker
test ! -e /usr/share/bgpicker
test -s /tmp/personal/.config/bgpicker/config.toml
test "$(cat /tmp/personal/data-keep)" = sentinel
test "$(pacman -Q "$provider")" = "$ffs"
cp "$pkg" /out/; cd /out
sha256sum ./*.pkg.tar.zst | sed 's|  ./|  |' > SHA256SUMS
cat SHA256SUMS
printf 'PASS: native %s makepkg, install/CLI/remove, original provider retained: %s\n' "$arch" "$ffs"
