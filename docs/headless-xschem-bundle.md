# Headless Xschem Bundle (Cloud Sandbox Tarball & GHCR Image)

`cktir-eda` ships a single build pipeline (`.github/workflows/headless-xschem-bundle.yml` + `docker/Dockerfile.headless-xschem`) that produces two lightweight headless verification artifacts (~1–2 MB tarball, ~250–350 MB Docker image — ~30x smaller than full `iic-osic-tools`):

1. **Relocatable Debian 12 x86_64 Tarball (`cktir-headless-xschem-debian12-x86_64.tar.gz`)** — for Docker-less cloud sandboxes.
2. **GHCR Docker Image (`ghcr.io/why250/cktir-eda-headless:latest`)** — for GitHub Actions CI and local Docker hosts.

Both artifacts contain the exact same compiled `xschem` binary (`3.4.7` default), a relocatable `bin/xschem` wrapper (auto-setting `XSCHEM_SHAREDIR`, `PDK_ROOT`, and enabling native `-x` headless mode when `DISPLAY` is unset — zero Xvfb needed), and lightweight `xschem_sky130` symbol libraries (`sky130_fd_pr`, `sky130_stdcells`, `xschemrc`).

> **Scope Boundary:** This bundle intentionally omits multi-GB SKY130 SPICE simulation models. Use it for fast headless `xschem -n -s -q` netlist extraction, `1-WL SVS` parity checks, and `xschem print svg/pdf` -> PNG visual inspection. Full `ngspice-47 .op` PDK transistor simulation remains on the live host / full PDK container (`Gate G5`).

## 1. Cloud Sandbox Quickstart (No Docker Required)

```bash
bash scripts/install_headless_xschem.sh --install-deps
export PATH="$HOME/.local/cktir-xschem/bin:$PATH"
export PDK_ROOT="$HOME/.local/cktir-xschem/share/pdk"
export XSCHEM_SHAREDIR="$HOME/.local/cktir-xschem/share/xschem"

python3 scripts/verify_serdes_native_xschem.py \
  --serdes-repo ../serdes_sky130 \
  --blocks tcoil_5g \
  --sim-blocks "" \
  --runtime native \
  --pdk-root "$PDK_ROOT" \
  --geometry-source ../serdes_sky130/docs/schematics/cktir_flow \
  --lockfile-modules-only
```

## 2. Docker / CI Quickstart

```bash
docker pull ghcr.io/why250/cktir-eda-headless:latest
docker run --rm -v "$PWD:/work" -w /work ghcr.io/why250/cktir-eda-headless:latest \
  xschem -n -s -q --rcfile xschemrc -o . -N top.spice top.sch
```
