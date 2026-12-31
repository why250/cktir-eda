#!/usr/bin/env bash
# Install the prebuilt relocatable cktir-eda headless Xschem + multi-PDK symbol bundle
# (sky130A, ihp-sg13g2, gf180mcuD) into a Debian 12 x86_64 sandbox without Docker.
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

Downloads and unpacks the prebuilt relocatable Xschem + lightweight multi-PDK symbol bundle.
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
    libx11-6 libxpm4 libxrender1 poppler-utils tcl8.6 tk8.6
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
if [ -f "${PREFIX}/BUNDLE_VERSION" ]; then
  cat "${PREFIX}/BUNDLE_VERSION"
fi
echo "Verified PDK symbol directories:"
for pdk in sky130A ihp-sg13g2 gf180mcuD; do
  pdk_dir="${PREFIX}/share/pdk/${pdk}/libs.tech/xschem"
  if [ -d "${pdk_dir}" ]; then
    echo "  [OK] ${pdk}: ${pdk_dir}"
  else
    echo "  [MISSING] ${pdk}: ${pdk_dir}" >&2
    exit 1
  fi
done

cat <<EOF

Add to your shell environment:
  export PATH="${PREFIX}/bin:\$PATH"
  export PDK_ROOT="${PREFIX}/share/pdk"
  export XSCHEM_SHAREDIR="${PREFIX}/share/xschem"
EOF
