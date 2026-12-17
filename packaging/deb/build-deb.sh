#!/usr/bin/env bash
# Makes dome-copilot-local_<version>_amd64.deb from the one-folder PyInstaller build for Linux.
#
# Usage: packaging/deb/build-deb.sh VERSION BUILD_DIR OUT_DIR
#   VERSION    the release version, such as 0.1.0 (a leading v is dropped)
#   BUILD_DIR  the PyInstaller folder, such as dist/dome-copilot, holding the dome-copilot program
#   OUT_DIR    where the .deb is written
#
# The app goes to /opt/dome-copilot-local, with a link at /usr/bin/dome-copilot and a menu entry.
set -euo pipefail

[ $# -eq 3 ] || { echo "usage: $0 VERSION BUILD_DIR OUT_DIR" >&2; exit 2; }
version="${1#v}"
build_dir="$2"
out_dir="$3"
here="$(cd "$(dirname "$0")" && pwd)"
root_dir="$(cd "$here/../.." && pwd)"

[ -x "$build_dir/dome-copilot" ] || { echo "No dome-copilot program in $build_dir" >&2; exit 1; }
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+([.a-z0-9]*)$ ]] || {
  echo "The version $version is not in the form 1.2.3" >&2
  exit 1
}
# Debian sorts 0.2.0~rc1 before 0.2.0, as Python sorts 0.2.0rc1 before 0.2.0.
deb_version="$(printf '%s' "$version" | sed -E 's/\.?(a|b|rc|dev)([0-9]+)/~\1\2/g')"
# The lowest glibc the program can use is the one of the machine that built it.
glibc="$(ldd --version | head -n 1 | grep -oE '[0-9]+\.[0-9]+$')"

package="dome-copilot-local"
# Set DEB_MAINTAINER to the person or team who answers for the package.
maintainer="${DEB_MAINTAINER:-DOME Copilot Local maintainers <noreply@github.com>}"
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
chmod 0755 "$stage"
install -d -m 0755 "$stage/DEBIAN" "$stage/opt/$package" "$stage/usr/bin" \
  "$stage/usr/share/applications" "$stage/usr/share/doc/$package"

cp -a "$build_dir/." "$stage/opt/$package/"
ln -s "/opt/$package/dome-copilot" "$stage/usr/bin/dome-copilot"
install -m 0644 "$here/dome-copilot-local.desktop" "$stage/usr/share/applications/"
install -m 0644 "$root_dir/LICENSE" "$stage/usr/share/doc/$package/copyright"
if [ -f "$root_dir/NOTICE" ]; then
  install -m 0644 "$root_dir/NOTICE" "$stage/usr/share/doc/$package/NOTICE"
fi

# Files readable by all, programs and folders runnable by all, nothing writable by others.
find "$stage/opt" -type d -exec chmod 0755 {} +
find "$stage/opt" -type f -exec chmod go-w,a+r {} +
chmod 0755 "$stage/opt/$package/dome-copilot"

size_kb="$(du -sk --exclude=DEBIAN "$stage" | cut -f1)"
cat > "$stage/DEBIAN/control" <<EOF
Package: $package
Version: $deb_version
Architecture: amd64
Maintainer: $maintainer
Section: science
Priority: optional
Installed-Size: $size_kb
Depends: libc6 (>= $glibc)
Homepage: https://github.com/gavinf97/dome-copilot-local
Description: Draft DOME entries for machine learning papers with your own model
 DOME Copilot Local reads a paper and drafts the 21 answers of a DOME Registry
 entry with the model you choose, on this computer or with your own key. Every
 draft must be checked by a person. Start it with: dome-copilot serve
EOF

mkdir -p "$out_dir"
out="$out_dir/${package}_${deb_version}_amd64.deb"
dpkg-deb --root-owner-group --build "$stage" "$out" >/dev/null
echo "$out"
