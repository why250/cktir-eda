#!/usr/bin/env bash
# One-command Gate G5 Stage 3 live SKY130 ngspice parity sign-off runner.
# Works with local docker/podman (hpretl/iic-osic-tools:latest), native host PDK, or SSH host ($CKTIR_OPEN_EDA_SSH).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

SERDES_REPO="${SERDES_REPO:-${REPO_ROOT}/../serdes_sky130}"
BLOCKS="${BLOCKS:-tcoil_5g,ctle_5g,lf_5g,cp_v5,pfd_5g,slicer_5g,lc_vco_5g}"
SIM_BLOCKS="${SIM_BLOCKS-${BLOCKS}}"
SIM_TIER="${SIM_TIER:-auto}"
CORNER="${CORNER:-tt}"
GOLDEN_MODE="${GOLDEN_MODE:-ir}"
ALIGN_SKY130_MOS_DEFAULTS="${ALIGN_SKY130_MOS_DEFAULTS:-}"
RUNTIME="${RUNTIME:-docker}"
IMAGE="${IMAGE:-docker.io/hpretl/iic-osic-tools:latest}"
PDK_ROOT="${PDK_ROOT:-/foss/pdks}"
OUT_DIR="${OUT_DIR:-/tmp/g5-sky130-sim-signoff}"
REPORT_JSON="${REPORT_JSON:-${OUT_DIR}/g5_ngspice_parity_report.json}"

extra_args=()
if [[ -n "${CKTIR_OPEN_EDA_SSH:-}" ]]; then
  extra_args+=(--ssh-target "${CKTIR_OPEN_EDA_SSH}")
fi
if [[ "${ALIGN_SKY130_MOS_DEFAULTS}" == "true" ]]; then
  extra_args+=(--align-sky130-mos-defaults)
elif [[ "${ALIGN_SKY130_MOS_DEFAULTS}" == "false" ]]; then
  extra_args+=(--no-align-sky130-mos-defaults)
fi

mkdir -p "${OUT_DIR}"

exec python3 "${SCRIPT_DIR}/verify_serdes_native_xschem.py" \
  --serdes-repo "${SERDES_REPO}" \
  --blocks "${BLOCKS}" \
  --sim-blocks "${SIM_BLOCKS}" \
  --sim-tier "${SIM_TIER}" \
  --golden-mode "${GOLDEN_MODE}" \
  --corner "${CORNER}" \
  --runtime "${RUNTIME}" \
  --image "${IMAGE}" \
  --pdk-root "${PDK_ROOT}" \
  --lockfile-modules-only \
  --out-dir "${OUT_DIR}" \
  --report-json "${REPORT_JSON}" \
  "${extra_args[@]}" \
  "$@"
