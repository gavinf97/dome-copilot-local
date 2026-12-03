#!/bin/sh
# Installs DOME Copilot Local from the GitHub Releases of gavinf97/dome-copilot-local.
#
#   curl -fsSL https://raw.githubusercontent.com/gavinf97/dome-copilot-local/main/packaging/install.sh | sh
#   curl -fsSL .../install.sh | sh -s -- --version 0.1.0
#
# Linux on x86-64 with apt: installs the .deb with sudo. Other Linux on x86-64, and macOS on Apple
# silicon (experimental): unpacks the build into ~/.local/opt and links ~/.local/bin/dome-copilot.
# Every file is checked against the SHA256SUMS of its release before it is used.
set -eu

REPO="gavinf97/dome-copilot-local"
version=""
prefix="${HOME}/.local"

say() { printf '%s\n' "$*"; }
fail() { printf 'dome-copilot install: %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --version) [ $# -ge 2 ] || fail "give a version after --version, such as 0.1.0"; version="${2#v}"; shift 2 ;;
    --version=*) version="${1#--version=}"; version="${version#v}"; shift ;;
    --prefix) [ $# -ge 2 ] || fail "give a folder after --prefix"; prefix="$2"; shift 2 ;;
    -h|--help) say "usage: install.sh [--version 1.2.3] [--prefix ~/.local]"; exit 0 ;;
    *) fail "unknown option $1" ;;
  esac
done

command -v curl >/dev/null 2>&1 || fail "curl is needed, so install it first"
printf '%s' "$version" | grep -Eq '^([0-9]+\.[0-9]+\.[0-9]+[.a-z0-9]*)?$' \
  || fail "the version $version is not in the form 1.2.3"

if [ -z "$version" ]; then
  tag="$(curl -fsSL -H 'Accept: application/vnd.github+json' \
    "https://api.github.com/repos/${REPO}/releases/latest" \
    | sed -n 's/.*"tag_name": *"\([^"]*\)".*/\1/p' | head -n 1)"
  [ -n "$tag" ] || fail "no published release was found at github.com/${REPO}"
  version="${tag#v}"
fi
base="https://github.com/${REPO}/releases/download/v${version}"

os="$(uname -s)"
arch="$(uname -m)"
case "${os}/${arch}" in
  Linux/x86_64|Linux/amd64)
    if command -v apt-get >/dev/null 2>&1 && command -v dpkg >/dev/null 2>&1; then
      kind="deb"; pattern='_amd64\.deb$'
    else
      kind="tar"; pattern='-linux-x64\.tar\.gz$'
    fi ;;
  Darwin/arm64)
    kind="tar"; pattern='-macos-arm64\.tar\.gz$'
    say "The macOS build is experimental." ;;
  *)
    fail "there is no build for ${os} on ${arch}, so install the wheel with pipx, as docs/install.md says" ;;
esac

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT INT TERM

say "Getting DOME Copilot Local ${version}"
curl -fsSL -o "$work/SHA256SUMS" "$base/SHA256SUMS" \
  || fail "release v${version} was not found, so check the version"
line="$(grep -E -e "$pattern" "$work/SHA256SUMS" | head -n 1)"
[ -n "$line" ] || fail "release v${version} has no file for ${os} on ${arch}"
expected="$(printf '%s' "$line" | awk '{print $1}')"
file="$(printf '%s' "$line" | awk '{print $2}' | sed 's/^\*//')"
case "$file" in
  */*|""|.*) fail "the list of checksums has a file name that cannot be used" ;;
esac
curl -fSL --progress-bar -o "$work/$file" "$base/$file" || fail "the download of $file failed"

if command -v sha256sum >/dev/null 2>&1; then
  actual="$(sha256sum "$work/$file" | awk '{print $1}')"
else
  actual="$(shasum -a 256 "$work/$file" | awk '{print $1}')"
fi
[ "$actual" = "$expected" ] || fail "$file does not match its checksum, so it was not installed"
say "Checksum matches."

if [ "$kind" = "deb" ]; then
  sudo=""
  [ "$(id -u)" -eq 0 ] || sudo="sudo"
  say "Installing $file with apt, which may ask for your password."
  $sudo apt-get install -y "$work/$file"
  say "Installed. Start it with: dome-copilot serve"
  exit 0
fi

target="${prefix}/opt/dome-copilot-local"
mkdir -p "$prefix/opt" "$prefix/bin"
rm -rf "$target.new"
mkdir -p "$target.new"
tar -xzf "$work/$file" -C "$target.new" --strip-components 1
[ -x "$target.new/dome-copilot" ] || fail "$file does not hold the dome-copilot program"
rm -rf "$target"
mv "$target.new" "$target"
ln -sf "$target/dome-copilot" "$prefix/bin/dome-copilot"
say "Installed in $target, with dome-copilot in $prefix/bin."
case ":${PATH}:" in
  *":${prefix}/bin:"*) ;;
  *) say "Add $prefix/bin to your PATH to run dome-copilot by name." ;;
esac
say "Start it with: dome-copilot serve"
