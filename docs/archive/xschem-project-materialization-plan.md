# Complete Xschem Project Materialization Plan (`v0.1.0 -> v0.2.0`)

> **Baseline:** `main@44de1f9` (`5` Python files in `src/cktir_eda/`, `1,006` non-blank/non-comment LOC, largest module `src/cktir_eda/backend_xschem.py` at `302` LOC, `5` pytest tests passing, `ruff check src tests` clean, `cktir-eda==0.1.0` live on PyPI paired with `cktir==5.0.0` and `cktir-flow==0.9.1`).
> **Objective:** Upgrade `XschemBackend.materialize()` from emitting flat `.sch` + `.spice` skeletons to generating complete, hierarchically drillable, simulation-ready Xschem projects (`.sym` submodule symbols, PDK symbol mapping for `sky130`/`gf180mcu`/`ihp_sg13g2`, SerDes `K`/`S`/`B` primitives, `xschemrc`, and `code_shown.sym` simulation control blocks), verified end-to-end on `why250/serdes_sky130` and `sar_adc` benchmarks.
> **Related Docs:** [`why250/cktir:docs/improvement-plan-template.md`](https://github.com/why250/cktir/blob/main/docs/improvement-plan-template.md) · [`README.md`](../README.md) · [`CHANGELOG.md`](../CHANGELOG.md).

## 1. Code-Audited Gaps

| ID | Gap Area | Current Code Evidence (`file:symbol`) | Target Production Standard |
|---|---|---|---|
| **G1** | Missing submodule `.sym` generation & hardcoded instance pin geometry | `src/cktir_eda/backend_xschem.py:XschemBackend.render_xschem_sch` (`L163–169`) emits `C {<module>.sym}` stacked at `x=120` with hardcoded `py = inst_y + p_idx * 40`, while `XschemBackend.materialize` (`L248–256`) writes only `<root>.spice` and `<mod>.sch` — `0` `.sym` files are generated, so hierarchical designs (`sar_adc_top`, `serdes_sky130` subblocks) fail to resolve symbols or align pins in Xschem. | Generate `<mod>.sym` for every non-root `Module` (`L`/`R`/`T`/`B` pin placement on `20`-unit grid) and read exact generated pin offsets into parent `render_xschem_sch` placement & orthogonal routing (`0` dangling instance pins). |
| **G2** | Generic-only `_SYM_MAP` lacks PDK symbols & SerDes `K`/`S`/`B` primitives | `src/cktir_eda/backend_xschem.py:XschemBackend._SYM_MAP` (`L115–119`) maps only `10` generic `devices/*.sym` types; `sky130_fd_pr__*` FETs/passives downgrade to `devices/nmos4.sym` or drop `model` when `value` is `None` (`L214–215`), and `mutual` (`K`), `vswitch` (`S`), and `bsrc` (`B`) fall back to `devices/res.sym` (`L176`). | Add `src/cktir_eda/xschem_pdk.py` (`<= 350` LOC) mapping `sky130`/`gf180mcu`/`ihp_sg13g2` models to native PDK `.sym` paths + attribute schemas (`L`/`W`/`nf`/`m`), preserving `X`-subckt 2-terminal passives and emitting dedicated/embedded symbols for `mutual`, `vswitch`, and `bsrc`. |
| **G3** | Missing `xschemrc` & SPICE control blocks | `XschemBackend.materialize` (`L248–256`) emits no `xschemrc` (`XSCHEM_LIBRARY_PATH`) and no `devices/code_shown.sym` / `devices/code.sym` for `.lib`/`.include`/testbench directives, preventing out-of-the-box `xschem <top>.sch` opening and netlist simulation. | Emit project-local `xschemrc` (referencing `$PDK_ROOT` + local `.`) and `code_shown.sym` library/simulation blocks inside `<root>.sch` when `mod.includes`, `mod.libs`, or `--pdk` are present. |
| **G4** | No headless `xschem -n` native netlist SVS gate on SerDes/PDK designs | `src/cktir_eda/xschem_extract.py:verify_xschem_extraction` supports `xschem` CLI if present, but `tests/test_eda_backends.py` only tests a 5-device generic OTA (`_sample_ota_design`, `L23–40`) with no hierarchical, PDK, or `serdes_sky130` coverage. | Add unit + optional headless `xschem -n -q` SVS roundtrip tests covering hierarchical `sar_adc_top`, `sky130` FET/MIM/resistor lowering, `K`/`S`/`B` primitives, and curated `serdes_sky130` subcircuits (`0` SVS mismatches). |

## 2. Execution Matrix (Dependencies, Risk & Budget)

| PR | Version | Fixes | Depends On | Parallelizable With | Est. Runtime LOC | Test/CI LOC | Risk | CI Impact |
|---|---|---|---|---|---:|---:|---|---|
| **E1** | `v0.2.0` prep | G1 | None | E2 | `+160` | `+70` | Medium | `< 2s` |
| **E2** | `v0.2.0` prep | G2 | None | E1 | `+260` | `+90` | Medium | `< 2s` |
| **E3** | `v0.2.0` prep | G3 | E1, E2 | — | `+110` | `+55` | Low | `< 2s` |
| **E4** | `v0.2.0` | G4 | E1, E2, E3 | — | `+40` | `+120` | Medium | `+10s` (`xschem` job) |

## 3. Sequenced PR Specifications

### E1 (`v0.2.0` prep): Submodule `.sym` Materializer & Exact Hierarchical Pin Anchors
- **Fixes Gap:** `G1`
- **Target Files:**
  - `src/cktir_eda/xschem_sym.py` (new, `<= 220` LOC)
  - `src/cktir_eda/backend_xschem.py`
  - `src/cktir_eda/xschem_extract.py`
  - `tests/test_eda_backends.py`
- **Interface & File Contracts:**
  - `render_xschem_sym(mod: Module, *, grid_step: float = 20.0) -> tuple[str, dict[str, tuple[float, float]]]` returning valid Xschem `v {xschem version=3.4.5 file_version=1.2}` `G`/`K`/`V`/`S`/`E`/`B`/`L`/`T` symbol text and exact local pin offsets `{port_name: (dx, dy)}` snapped to `grid_step`.
  - Pin placement convention: `in` ports on left (`x=-80`), `out`/`inout` ports on right (`x=+80`), `power` on top, `ground` on bottom, matching `Module.ports` order.
  - `XschemBackend.materialize()` writes `<mod.name>.sym` for every non-root module in `design.modules` alongside `<mod.name>.sch`.
  - `render_xschem_sch()` uses the computed `pin_offsets` from `render_xschem_sym()` (or `geometry_plan`) when positioning `C {<inst.module_name>.sym}` and registering `all_pin_coords` / `net_pins_f`.
- **Non-Goals & Compatibility Guardrails:**
  - Keep every module `<= 450` LOC (and strictly `<= 600` LOC).
  - Preserve `verify_eda_roundtrip_svs` compatibility for single-module designs (`5` existing tests remain green).
- **Risk & Mitigation:**
  - **Risk:** `xschem_extract.py:_extract_xschem_sch_design` fails to parse `C {<subckt>.sym}` instances when extracting hierarchical `.sch` files.
  - **Mitigation:** Teach `_extract_xschem_sch_design` to read sibling `<subckt>.sym` pin coordinates (`B 5 ... {name=... dir=...}`) when resolving hierarchical instance pin nets.
- **Verification Commands & Definition of Done:**
  ```bash
  ruff check src tests
  pytest -q tests/test_eda_backends.py
  ```
  - Hierarchical 2-level design materializes `<top>.sch`, `<sub.sch>`, `<sub.sym>`, and `<top>.spice` with `0` missing `.sym` references and `0` unconnected instance pins.

### E2 (`v0.2.0` prep): PDK Symbol Catalog (`sky130`/`gf180mcu`/`sg13g2`) & `K`/`S`/`B` Primitives
- **Fixes Gap:** `G2`
- **Target Files:**
  - `src/cktir_eda/xschem_pdk.py` (new, `<= 350` LOC)
  - `src/cktir_eda/backend_xschem.py`
  - `src/cktir_eda/xschem_extract.py`
  - `tests/test_xschem_pdk_and_serdes.py` (new)
- **Interface & Mapping Contracts:**
  - `resolve_xschem_device_symbol(dev: Device, *, pdk: str | None = None) -> XschemSymbolSpec` returning `(sym_path, pin_offsets, attrs, inline_sym_text | None)`.
  - PDK mappings (first-class `sky130`, extensible to `gf180mcu` and `ihp_sg13g2`):
    - `sky130_fd_pr__nfet_*` / `pfet_*` -> `sky130_fd_pr/<model>.sym` with `L=... W=... nf=... mult=...` attributes (preserving `model=<model>` for fallback extraction).
    - `sky130_fd_pr__res_*` -> `sky130_fd_pr/<model>.sym` (`W=... L=... m=...`).
    - `sky130_fd_pr__cap_mim_*` -> `sky130_fd_pr/<model>.sym` (`W=... L=... m=...`, fixing `value=None` silent drop).
  - SerDes / SPICE primitives:
    - `bsrc` (`B`), `vswitch` (`S`), and `mutual` (`K`) emit dedicated self-contained local `.sym` stubs (`cktir_bsrc.sym`, `cktir_vswitch.sym`, `cktir_mutual.sym`) with exact SPICE `format=` templates so Xschem renders and netlists them without falling back to `devices/res.sym`.
- **Non-Goals & Compatibility Guardrails:**
  - Do NOT hardcode machine-local `$PDK_ROOT` paths into `.sch` files; keep symbol references relative to Xschem library paths (`sky130_fd_pr/...`).
  - Keep `cktir` core untouched (`0` LOC added to `why250/cktir`).
- **Risk & Mitigation:**
  - **Risk:** Pin offset differences between `sky130_fd_pr/*.sym` and generic `devices/nmos4.sym` cause off-grid wire stubs inside real Xschem.
  - **Mitigation:** Encode verified `sky130_fd_pr` symbol pin coordinates (`D/G/S/B`, `P/N`) on `20`-unit multiples and validate them against `xschem_pdk` unit assertions + `E4` headless `xschem -n` netlist check.
- **Verification Commands & Definition of Done:**
  ```bash
  ruff check src tests
  pytest -q tests/test_xschem_pdk_and_serdes.py
  ```
  - `0` devices of kind `mutual`, `vswitch`, `bsrc`, or `sky130_fd_pr__*` fall back to `devices/res.sym`.
  - Every materialized `X`-subckt passive retains its `model` and dimensional parameters (`w`, `l`, `mf`).

### E3 (`v0.2.0` prep): Project-Ready `xschemrc` & `code_shown.sym` Control Blocks
- **Fixes Gap:** `G3`
- **Target Files:**
  - `src/cktir_eda/backend_xschem.py`
  - `src/cktir_eda/xschem_project.py` (new, `<= 180` LOC)
  - `tests/test_xschem_pdk_and_serdes.py`
- **Interface & Artifact Contracts:**
  - `write_xschemrc(out_dir: Path, *, pdk: str | None = None) -> Path` writes `out_dir/xschemrc` setting `append XSCHEM_LIBRARY_PATH :.` and optional PDK xschem library paths via `env(PDK_ROOT)` (`sky130A/libs.tech/xschem`, `gf180mcuD/libs.tech/xschem`, `ihp-sg13g2/libs.tech/xschem`).
  - `render_code_blocks(design: Design, *, pdk: str | None = None) -> list[str]` emits `devices/code_shown.sym` blocks in `<root>.sch` for `.lib`/`.include` directives (when present on `design` or inferred from PDK) and `.control` / simulation hints.
  - `XschemBackend.materialize(..., pdk: str | None = None)` accepts optional `pdk` kwarg (backward-compatible default `None`, auto-inferred from device model prefixes `sky130_fd_pr__` / `sg13g2_` / `gf180mcu_` when omitted).
- **Non-Goals & Compatibility Guardrails:**
  - Do NOT overwrite a user's existing `xschemrc` unless `overwrite=True` or inside a fresh `materialize()` output directory.
- **Verification Commands & Definition of Done:**
  ```bash
  ruff check src tests
  pytest -q tests/test_eda_backends.py tests/test_xschem_pdk_and_serdes.py
  ```
  - Materialized output directory contains `xschemrc`, `<root>.sch`, `<sub.sym>`, `<sub.sch>`, and `<root>.spice` with valid `XSCHEM_LIBRARY_PATH` syntax.

### E4 (`v0.2.0` release): `serdes_sky130` & Headless `xschem -n` Roundtrip Verification + Release
- **Fixes Gap:** `G4`
- **Target Files:**
  - `tests/test_xschem_pdk_and_serdes.py`
  - `.github/workflows/ci.yml` (add optional/installed `xschem` headless smoke check)
  - `README.md`, `CHANGELOG.md`, `pyproject.toml`, `src/cktir_eda/__init__.py` (bump `v0.2.0`)
- **Verification & Release Contract:**
  - Add curated offline `serdes_sky130`-style fixture netlists (PLL charge pump / loop filter / LC VCO with `sky130_fd_pr__*` + `K`/`S`/`B` + hierarchy) verifying `import_spice_file -> XschemBackend.materialize -> _extract_xschem_sch_design -> 1-WL check_svs` (`equivalent == True`).
  - When `xschem` binary is present (including CI job installing `xschem`), execute `xschem -n -q -o <tmp> <top>.sch` and verify exit code `0` and SVS equivalence against `<top>.spice`.
  - Document the one-command workflow in `README.md` (`cktir import-spice ... && cktir materialize -b xschem ...`) and release `cktir-eda==0.2.0`.
- **Verification Commands & Definition of Done:**
  ```bash
  ruff check src tests
  pytest -q
  python -m build && twine check dist/*
  ```
  - `>= 14` pytest tests passing (`0` failures), every module in `src/cktir_eda/` `<= 450` LOC, and `serdes_sky130` representative circuits materialize complete `.sym`/`.sch`/`xschemrc` projects with `0` SVS mismatches.

## 4. Quantitative Acceptance Dashboard

| Metric / Gate | Current Baseline (`main@44de1f9`) | Target After Plan (`v0.2.0`) |
|---|---|---|
| Hierarchical `.sym` files emitted by `materialize()` | `0` | `1` per non-root submodule (`0` missing symbols) |
| Supported primitive/PDK symbol classes | `10` generic `devices/*.sym` | `10` generic + `K`/`S`/`B` + `sky130`/`gf180mcu`/`sg13g2` PDK |
| `xschemrc` + `code_shown.sym` project files | Absent | Generated automatically (`env(PDK_ROOT)` + `.`) |
| `src/cktir_eda/` max module LOC | `302` | `<= 400` (all modules well below `600` cap) |
| `pytest` passing | `5 passed` | `>= 14 passed` (`0` failures) |

## 5. Roadmap Handoff & LOC Budget Check

- **Downstream Unblock:** Enables a flagship `serdes_sky130 -> Xschem` engineering demo ("coordinate-free SPICE/CktIR to full hierarchical, simulation-ready SKY130 Xschem project in one command") for open-source IC community launch.
- **LOC Budget:** Projected `src/cktir_eda/` grows cleanly from `1,006 -> ~1,580` LOC across focused modules (`xschem_sym.py`, `xschem_pdk.py`, `xschem_project.py`), with **`+0` LOC added to `why250/cktir`**.
