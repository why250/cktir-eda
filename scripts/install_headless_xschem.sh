#!/usr/bin/env bash
# Install the prebuilt relocatable cktir-eda headless Xschem + SKY130 symbol bundle
# into a Debian 12 (bookworm) x86_64 sandbox or Linux environment without Docker.
set -euo pipefail

REPO="${CKTIR_EDA_REPO:-why250/cktir-eda}"
TAG="${CKTIR_XSCHEM_TAG:-headless-xschem-latest}"
ASSET="${CKTIR_XSCHEM_ASSET:-cktir-headless-xschem-debian12-x86_64.tar.gz}"
PREFIX="${CKTIR_XSCHEM_PREFIX:-$HOME/.local/cktir-xschem}"
INSTALL_DEPS=0

for arg in "$@"; do
  case "$arg" in
    --install-deps) INSTALL_DEPS=1 ;;
    --prefix=*) PREFIX="${arg#--prefix=}" ;;
    --tag=*) TAG="${arg#--tag=}" ;;
    -h|--help)
      cat <<'USAGE'
Usage: install_headless_xschem.sh [--install-deps] [--prefix=DIR] [--tag=RELEASE_TAG]

Downloads and unpacks the prebuilt relocatable Xschem + lightweight SKY130 symbol bundle.
  --install-deps   Install minimal Debian/Ubuntu runtime packages via sudo apt-get.
  --prefix=DIR     Installation directory (default: $HOME/.local/cktir-xschem).
  --tag=TAG        GitHub Release tag (default: headless-xschem-latest).
USAGE
      exit 0
      ;;
    *)
      echo "Unknown argument: $arg" >&2
      exit 2
      ;;
  esac
done

if [ "$INSTALL_DEPS" -eq 1 ]; then
  sudo apt-get update -qq
  sudo apt-get install -y -qq --no-install-recommends \
    ca-certificates ghostscript libcairo2 libtcl8.6 libtk8.6 \
    libx11-6 libxpm4 libxrender1 poppler-utils tcl8.6 tk8.6 xauth xvfb
fi

URL="https://github.com/${REPO}/releases/download/${TAG}/${ASSET}"
TMP_TAR="$(mktemp /tmp/cktir-headless-xschem.XXXXXX.tar.gz)"
trap 'rm -f "$TMP_TAR"' EXIT

echo "Downloading ${URL} ..."
curl -fsSL -o "$TMP_TAR" "$URL"

rm -rf "$PREFIX"
mkdir -p "$PREFIX"
tar -xzf "$TMP_TAR" -C "$PREFIX"

echo "Installed headless Xschem bundle to ${PREFIX}:"
"${PREFIX}/bin/xschem" --version | head -n 1

cat <<EOF

Add to your shell environment:
  export PATH="${PREFIX}/bin:\$PATH"
  export PDK_ROOT="${PREFIX}/share/pdk"
  export XSCHEM_SHAREDIR="${PREFIX}/share/xschem"
EOF
