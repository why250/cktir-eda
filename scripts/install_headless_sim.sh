#!/usr/bin/env bash
# Install the prebuilt relocatable cktir-eda headless ngspice (with OSDI/KLU)
# and sim-only PDK model bundles into a Debian 12 x86_64 sandbox without Docker.
# Overlays cleanly onto $HOME/.local/cktir-xschem so Xschem symbols and ngspice
# models share the same $PDK_ROOT.
set -euo pipefail

REPO="${CKTIR_EDA_REPO:-why250/cktir-eda}"
TAG="${CKTIR_SIM_TAG:-headless-sim-latest}"
NGSPICE_ASSET="${CKTIR_NGSPICE_ASSET:-cktir-headless-ngspice-debian12-x86_64.tar.gz}"
PREFIX="${CKTIR_SIM_PREFIX:-$HOME/.local/cktir-xschem}"
PDKS="ihp-sg13g2"
INSTALL_DEPS=0
DRY_RUN=0

for arg in "$@"; do
  case "$arg" in
    --install-deps) INSTALL_DEPS=1 ;;
    --dry-run) DRY_RUN=1 ;;
    --no-pdk) PDKS="" ;;
    --pdk=*) PDKS="${arg#--pdk=}" ;;
    --prefix=*) PREFIX="${arg#--prefix=}" ;;
    --tag=*) TAG="${arg#--tag=}" ;;
    -h|--help)
      cat <<'USAGE'
Usage: install_headless_sim.sh [--install-deps] [--pdk=LIST|--no-pdk] [--prefix=DIR] [--tag=TAG] [--dry-run]

Downloads and unpacks the prebuilt relocatable Debian 12 ngspice (OSDI/KLU) binary
and sim-only PDK model subset(s), overlaying cleanly onto $HOME/.local/cktir-xschem.
  --install-deps   Install minimal Debian 12 runtime packages via sudo apt-get.
  --pdk=LIST       Comma-separated PDK sim packs to install (default: ihp-sg13g2).
                   Stage 1 supports: ihp-sg13g2 (use --no-pdk for ngspice only).
  --no-pdk         Install only the headless ngspice binary without PDK models.
  --prefix=DIR     Installation directory (default: $HOME/.local/cktir-xschem).
  --tag=TAG        GitHub Release tag (default: headless-sim-latest).
  --dry-run        Print resolved download URLs and target paths without modifying disk.
USAGE
      exit 0
      ;;
    *)
      echo "Unknown argument: $arg" >&2
      exit 2
      ;;
  esac
done

# Validate requested PDK list before downloading anything.
PDK_LIST=()
if [ -n "$PDKS" ]; then
  IFS=',' read -r -a _raw_pdks <<< "$PDKS"
  for raw in "${_raw_pdks[@]}"; do
    p="$(echo "$raw" | tr '[:upper:]' '[:lower:]' | xargs)"
    case "$p" in
      ihp-sg13g2|ihp_sg13g2|sg13g2)
        PDK_LIST+=("ihp-sg13g2")
        ;;
      "")
        ;;
      *)
        echo "Unsupported PDK for Stage 1 headless sim bundle: ${raw} (supported: ihp-sg13g2)" >&2
        exit 2
        ;;
    esac
  done
fi

BASE_URL="https://github.com/${REPO}/releases/download/${TAG}"
ASSETS=("${NGSPICE_ASSET}")
for pdk in "${PDK_LIST[@]}"; do
  ASSETS+=("cktir-pdk-sim-${pdk}.tar.gz")
done

if [ "$DRY_RUN" -eq 1 ]; then
  echo "Dry-run plan:"
  echo "  prefix=${PREFIX}"
  echo "  pdk_root=${PREFIX}/share/pdk"
  for asset in "${ASSETS[@]}"; do
    echo "  download=${BASE_URL}/${asset}"
  done
  exit 0
fi

if [ "$INSTALL_DEPS" -eq 1 ]; then
  sudo apt-get update -qq
  sudo apt-get install -y -qq --no-install-recommends \
    ca-certificates curl libfftw3-double3 libgomp1 libreadline8
fi

mkdir -p "$PREFIX"
TMP_DIR="$(mktemp -d /tmp/cktir-headless-sim.XXXXXX)"
trap 'rm -rf "$TMP_DIR"' EXIT

for asset in "${ASSETS[@]}"; do
  url="${BASE_URL}/${asset}"
  tar_path="${TMP_DIR}/${asset}"
  echo "Downloading ${url} ..."
  curl -fsSL -o "$tar_path" "$url"
  tar -xzf "$tar_path" -C "$PREFIX"
done

# Relocate hardcoded build prefix inside ngspice spinit codemodel paths.
SPINIT_PATH="${PREFIX}/share/ngspice/scripts/spinit"
if [ -f "$SPINIT_PATH" ]; then
  sed -i "s|/opt/cktir-sim|${PREFIX}|g" "$SPINIT_PATH"
fi

echo "Installed headless ngspice to ${PREFIX}:"
"${PREFIX}/bin/ngspice" --version | head -n 3
if [ -f "${PREFIX}/SIM_TOOL_VERSION" ]; then
  cat "${PREFIX}/SIM_TOOL_VERSION"
fi

for pdk in "${PDK_LIST[@]}"; do
  ng_dir="${PREFIX}/share/pdk/${pdk}/libs.tech/ngspice"
  if [ "$pdk" = "ihp-sg13g2" ]; then
    if [ ! -f "${ng_dir}/models/cornerMOSlv.lib" ] || [ ! -f "${ng_dir}/osdi/psp103_nqs.osdi" ]; then
      echo "  [MISSING] ${pdk}: expected models/cornerMOSlv.lib and osdi/psp103_nqs.osdi under ${ng_dir}" >&2
      exit 1
    fi
    echo "  [OK] ${pdk}: ${ng_dir} (models + OSDI verified)"
  fi
done

cat <<EOF

Add to your shell environment:
  export PATH="${PREFIX}/bin:\$PATH"
  export PDK_ROOT="${PREFIX}/share/pdk"
  export PDK="ihp-sg13g2"
  export SPICE_USERINIT_DIR="${PREFIX}/share/pdk/ihp-sg13g2/libs.tech/ngspice"
EOF
