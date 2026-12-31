# Headless Xschem Bundle (Cloud Sandbox Tarball & GHCR Image)

`cktir-eda` ships a single build pipeline (`.github/workflows/headless-xschem-bundle.yml` + `docker/Dockerfile.headless-xschem`) that produces two lightweight headless verification artifacts (`<= 10 MB` compressed tarball, ~250–350 MB Docker image — ~30x smaller than full `iic-osic-tools`):

1. **Relocatable Debian 12 x86_64 Tarball (`cktir-headless-xschem-debian12-x86_64.tar.gz`)** — for Docker-less cloud sandboxes.
2. **GHCR Docker Image (`ghcr.io/why250/cktir-eda-headless:latest`)** — for GitHub Actions CI and local Docker hosts.

Both artifacts contain the exact same compiled `xschem` binary (`3.4.7` default), a relocatable `bin/xschem` wrapper (auto-setting `XSCHEM_SHAREDIR`, `PDK_ROOT`, and enabling native `-x` headless mode when `DISPLAY` is unset — zero Xvfb needed), and symbol-only Xschem libraries for **three open PDKs** (all upstream SHAs pinned in `BUNDLE_VERSION`):
- `sky130A`: `sky130_fd_pr`, `sky130_stdcells`, `xschemrc`
- `ihp-sg13g2`: `libs.tech/xschem/{sg13g2_pr,sg13g2_io,xschemrc,xschem-drc,xschem-menu}` + `libs.ref/{sg13g2_stdcell,sg13g2_io}/sym/xschem`
- `gf180mcuD`: `gf180mcu_fd_pr`, `xschemrc`, `xschem-menu`

> **Scope Boundary:** This bundle intentionally omits multi-GB SPICE simulation models, `.gds`, and `.lef` files. Use it for fast headless `xschem -n -s -q` netlist extraction, `1-WL SVS` parity checks, and `xschem print svg/pdf` -> PNG visual inspection. Full `ngspice` PDK transistor simulation remains on the live host / full PDK container (`Gate G4`/`G5`).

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

## 3. Verified Live Troubleshooting Notes (`V1` / `IHP SG13G2` & `iic-osic-tools`)

| Symptom | Root Cause | Verified Fix |
| --- | --- | --- |
| `xschem -q -x --svg --plotfile out.svg` produces a ~`3.1 KB` blank canvas | No `zoom_full` executed before exporting the viewport | Use `--command "xschem load <sch>; xschem zoom_full center; xschem print svg <svg>; xschem print pdf <pdf>; xschem exit"` and rasterize PDF via `gs -sDEVICE=png16m -r180` |
| `podman` fails with `libc.so.6: cannot apply additional memory protection` or unexpected option `bash` | RHEL SELinux labeling + `iic-osic-tools` entrypoint parsing | Pass `--security-opt label=disable --userns=keep-id` to `podman run`, and put `--skip` as the **first** argument after the image name |
| `xschem -n -s -q -x` returns `RC=10` despite `#net == 0` | Silent ERC errors suppressed by `-q` (e.g., overlapping `VDD`/`VSS` markers or `.sym`/`.sch` pin `dir=` mismatch) | Re-run without `-q` (`--no_x`) to inspect `Error: overlapped instance found`, and align every custom `.sym` `B 5 ... dir=` with its `.sch` `ipin`/`opin`/`iopin` |
| `ngspice-47` `.control` fails `meas ac dc_gain find vdb(voutp,voutn) at=100` (`no such vector`) | `meas` requires a defined vector name instead of a two-node expression | Compute `let mag_diff = vdb(voutp,voutn)` first, then `meas ac dc_gain find mag_diff at=100` |
| `1-WL SVS` rejects raw `xschem -n` extracted SPICE | Native output wraps top cell in `**.subckt`/`**.ends`, prefixes `XX` on primitives, and embeds `**** begin/end user architecture code` | Normalize with `scripts/render_xschem_blind_compare.py svs` (`clean_xschem_extracted_spice`) before importing into `cktir` |
| Horizontal (`R90`/`R270`) MOS dummy short triggers `reanchor_fallback` | On `sg13g2_pr` MOS symbols, `B` sits collinearly between `D` and `S` | Route the dummy `D`-to-`S` tie with a U-shaped detour around `B`, avoiding collinear traversal |
| Portrait schematics render sideways in PDF exports | Xschem auto-rotates `height > width` PDF pages 90° CW | Rotate display comparison PNGs 90° CCW via `scripts/render_xschem_blind_compare.py compare --rotate-upright ...` |
| Sub-instance signal wires cross/fallback (`reanchor_fallback` on multi-stage filters) | Netlist pin polarity swapped relative to left-to-right flow (e.g., `v_a` on right, `v_b` on left) | Mirror the instance (`orient="MY"`) to match true netlist bindings instead of assuming `v_a -> v_b` left-to-right |
