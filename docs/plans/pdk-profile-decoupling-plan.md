# Multi-PDK Decoupling Plan: PDK-Agnostic Core + Declarative `PdkProfile` Registry

> **Architectural Refactoring Plan** for eliminating cross-PDK coupling between `SKY130` (`why250/serdes_sky130`), `IHP SG13G2` (`iic-jku/TinyWhisper`, `why250/SG13G2_2.4GHz_LC_VCO_FPLL`), `GF180MCU`, and future private commercial PDKs inside `why250/cktir-eda`.
>
> **Canonical References:**
> - Active Roadmap: [`docs/ROADMAP.md`](../ROADMAP.md)
> - 4-Gate Acceptance Standard: [`docs/ACCEPTANCE_STANDARD.md`](../ACCEPTANCE_STANDARD.md)
> - Staged Validation Master Plan (`V0`–`V5`): [`docs/plans/ecosystem-validation-master-plan.md`](ecosystem-validation-master-plan.md)
> - Pure-Fidelity Geometry Bridge Charter: [`docs/plans/pure-fidelity-geometry-bridge-charter.md`](pure-fidelity-geometry-bridge-charter.md)

- **Effective Date:** `2026-12-30`
- **PR Classification:** `Docs` (design & execution plan; spawns scoped `Patch` PRs `PR-1` through `PR-4`)
- **Pinned Ecosystem Baselines:** `why250/cktir@d9390a5` (`#194`), `why250/cktir-flow@590b8a9` (`#258`), `why250/cktir-eda@9f1a358` (`#99`)

---

## 1. Motivation & Code-Verified PDK Coupling Inventory

As `cktir-eda` scales from `V0` (`serdes_sky130`) to `V1`/`V2` (`IHP SG13G2`) and `V4` (`GF180MCU`), PDK-specific conventions (symbol paths, model aliases, dimensionless micron vs. SI units, `spiceprefix=X`, multi-pin offsets, symbol ink-bounds/text boxes, and ngspice `.lib`/OSDI headers) are currently scattered across five modules. While project-level `xschemrc` isolation (`write_xschemrc`) already prevents runtime library clashes, tuning shared heuristics for one PDK risks silent regressions in another.

| Current File & Symbol(s) | Hardcoded PDK Coupling | Cross-PDK Regression Risk |
| --- | --- | --- |
| `src/cktir_eda/xschem_pdk.py` (`infer_pdk`, `_pdk_sym_path`, `format_sky130_micron_value`, `sky130_micron_to_si`, `normalize_xschem_spiceprefix_ref`, `resolve_xschem_device_symbol`, `infer_kind_and_pins_from_sym`) | Inline `is_sky130`, `svaricap`, `rfcmim`, `cap_mim_`, `cap_var_`, and `res_high_po` `if/elif` chains plus hand-entered pin offsets (`_SG13G2_RFCMIM_OFFSETS`, `_SG13G2_SVARICAP_OFFSETS`). | Adding new PDK devices or model aliases (`rfcmim -> cap_rfcmim`) grows ad-hoc conditionals and drifts between export (`resolve_xschem_device_symbol`) and import (`infer_kind_and_pins_from_sym`). |
| `src/cktir_eda/xschem_fidelity.py` (`_resolve_bulk_tie_positions`, `XschemSymbolProfile.resolve_device_symbol`) | Fixed `(20.0, 24.0)` fallback body half-size for all builtin PDK symbols; `sky130_fd_pr/`-only `model_text_boxes` avoidance heuristic (line 118). | Adjusting global padding, bulk-tie leader offsets, or text-box avoidance to polish `sg13g2_pr` visual ink-bounds (`V2` `G2-B`) directly risks regressing `serdes_sky130` (`V0`). |
| `src/cktir_eda/xschem_extract.py` (`_norm_design_for_xschem_svs`, `_extract_xschem_module`) | Repeats `sky130_fd_pr/` prefix restoration, `sky130_micron_to_si`, `sky130_fd_pr__res_high_po_` width stripping, and hardcoded builtin prefix tuple `("devices/", "sky130_fd_pr/", "gf180mcu_fd_pr/", "sg13g2_pr/", "cktir_")`. | Import/SVS normalization silently drifts out of sync with export rules whenever a new PDK or device alias is added. |
| `src/cktir_eda/xschem_project.py` (`_PDK_XSCHEM_PATHS`, `_PDK_DEFAULT_LIB`) & `src/cktir_eda/xschem_gui_tb.py` (`_PDK_CONFIG`, `render_gui_tb_xschemrc`) | Duplicate PDK directory and library lookup tables maintained in two separate modules. | Path or corner-library updates can diverge between `XschemBackend.materialize()` and GUI testbench export. |
| `src/cktir_eda/ngspice_parity.py`, `ngspice_ac_parity.py`, `ngspice_dynamic_parity.py` (`normalize_spice_for_bench`, `align_sky130_xschem_mos_defaults`) | Hardcoded `.lib .../sky130A/libs.tech/ngspice/sky130.lib.spice {corner}` headers and SKY130-specific `M/R/C` subckt prefix/default-parasitic rules. | Blocks reusing Tier A/B parity runners cleanly for `IHP SG13G2` (`V1`/`V2`) and `GF180MCU` (`V4a`) without duplicating runner code. |

---

## 2. Target Architecture: Two-Layer Strict Isolation

All Xschem materialization, extraction, SVS normalization, and ngspice parity code will be split into two strict layers:

### Layer 1 — PDK-Agnostic Core (Zero PDK Conditionals)

- **Scope:** `fidelity_bridge.py`, `fidelity_routes.py`, `xschem_fidelity.py`, `xschem_extract.py`, `xschem_project.py`, `xschem_gui_tb.py`, `ngspice_parity.py`, `ngspice_ac_parity.py`, and `ngspice_dynamic_parity.py`.
- **Rule:** Zero `if pdk == "sky130"` or `sym.startswith("sky130_fd_pr/")` branches. Every PDK-dependent lookup (symbol path, pin offsets, body bounding box, label keepout boxes, parameter unit conversion, SVS normalization, `xschemrc` paths, and ngspice `.lib`/OSDI headers) delegates exclusively to the active `PdkProfile`.

### Layer 2 — Single Declarative `PdkProfile` Registry

Introduce `src/cktir_eda/pdk_profile.py` (with per-PDK profile definitions for `sky130`, `ihp_sg13g2`, and `gf180mcu`, plus a runtime registration hook for user-local private commercial PDKs without touching public core files):

```python
@dataclass(frozen=True)
class SymbolGeometryMetrics:
    """Numeric geometry metadata derived from real PDK .sym files (Apache-2.0 safe)."""
    pin_offsets: dict[str, tuple[float, float]]
    body_bbox: tuple[float, float, float, float]          # (x1, y1, x2, y2) in R0 symbol-local units
    label_keepout_boxes: tuple[tuple[float, float, float, float], ...] = ()

@dataclass(frozen=True)
class PdkSimConfig:
    """Project xschemrc and ngspice/OSDI simulation configuration for one PDK."""
    pdk_env_name: str               # e.g. "sky130A", "ihp-sg13g2", "gf180mcuD"
    xschem_lib_relpath: str         # e.g. "sky130A/libs.tech/xschem"
    ngspice_lib_relpath: str        # e.g. "sky130A/libs.tech/ngspice"
    default_lib_directive: str      # .lib / .include template for code_shown.sym
    corner_supplies: Mapping[str, tuple[float, float]] = ...
    osdi_models: tuple[str, ...] = ()

class PdkProfile(Protocol):
    name: str
    model_prefixes: tuple[str, ...]
    sym_lib_prefixes: tuple[str, ...]
    sim: PdkSimConfig

    def resolve_sym_path(self, model: str) -> str | None: ...
    def normalize_export_model(self, model: str) -> str: ...
    def normalize_import_model(self, sym_path: str, raw_model: str) -> str: ...
    def normalize_export_ref(self, ref: str, sym_path: str) -> str: ...
    def get_symbol_metrics(
        self, sym_path: str, *, dev_kind: str = "", pin_names: Collection[str] = ()
    ) -> SymbolGeometryMetrics: ...
    def format_export_attrs(
        self, dev: Device, sym_path: str, rp: Callable[[str], str]
    ) -> list[str]: ...
    def normalize_import_params(
        self, sym_path: str, kind: str, attrs: Mapping[str, str]
    ) -> dict[str, str]: ...
    def normalize_svs_device(self, dev: Device, *, native_lvs: bool = False) -> Device: ...
    def normalize_bench_spice(self, spice_text: str, *, align_defaults: bool = False) -> str: ...
```

**Registry API:** `register_pdk_profile(profile)`, `get_pdk_profile(name)`, `infer_pdk_profile(design_or_mod)`, and `resolve_profile_for_sym(sym_path)`.

**Apache-2.0 / NDA Boundary:** Public profiles store **only** numeric symbol geometry metadata (`pin_offsets`, `body_bbox`, `label_keepout_boxes`) and generic parameter/model mapping rules — never raw PDK `.sym` files, proprietary netlists, or model cards. Private commercial PDKs can plug in locally via `register_pdk_profile(...)` with zero modifications to `cktir-eda`.

---

## 3. Staged Implementation Plan (`PR-1` through `PR-4`)

Each stage lands as an independent, reviewable `Patch` PR with explicit exit criteria so `V0` (`serdes_sky130`) and `V1`/`V2` (`IHP SG13G2`) never destabilize each other.

| PR | Scope & Target Files | Key Changes | Hard Exit Criteria |
| :---: | --- | --- | --- |
| **`PR-1`** | `src/cktir_eda/pdk_profile.py` *(new)*, `xschem_pdk.py`, `xschem_project.py`, `xschem_gui_tb.py` | 1. Introduce `PdkProfile`, `SymbolGeometryMetrics`, `PdkSimConfig`, and registry (`sky130`, `ihp_sg13g2`, `gf180mcu`).<br>2. Deduplicate `_PDK_XSCHEM_PATHS`, `_PDK_DEFAULT_LIB`, and `_PDK_CONFIG` into `PdkSimConfig`.<br>3. Move `sky130` (`spiceprefix=X`, micron conversion, `MF`/`VM` format overrides) and `ihp_sg13g2` (`rfcmim -> cap_rfcmim`, `cmim -> cap_cmim`, `$SUB`/extra params) device rules into their respective profile classes.<br>4. Keep `xschem_pdk.py` public functions (`infer_pdk`, `resolve_xschem_device_symbol`, `infer_kind_and_pins_from_sym`) as thin backward-compatible facades delegating to the registry. | 1. `ruff check src tests` + full `pytest -q` PASS with zero behavioral regressions.<br>2. Zero duplicate PDK path/lib tables across `xschem_project.py` and `xschem_gui_tb.py`. |
| **`PR-2`** | `scripts/extract_pdk_sym_metrics.py` *(new)*, `src/cktir_eda/pdk_profile.py`, `src/cktir_eda/xschem_fidelity.py` | 1. Add a reproducible extractor script (reusing `parse_xschem_sym_geometry` in `xschem_gui_tb.py` + `T` text-bbox parsing) that reads real PDK `.sym` files inside `iic-osic-tools` and generates numeric `SymbolGeometryMetrics` tables for `sky130_fd_pr`, `sg13g2_pr`, and `gf180mcu_fd_pr`.<br>2. Replace the hardcoded `(20.0, 24.0)` fallback and the `sky130_fd_pr/`-only `model_text_boxes` block in `xschem_fidelity.py:_resolve_bulk_tie_positions` with `profile.get_symbol_metrics(...)` transformed by D4 orientation. | 1. Zero `sky130` / `sg13g2` / `gf180` string checks in `xschem_fidelity.py` and `fidelity_bridge.py`.<br>2. `V0` SKY130 SerDes readability probe metrics (`collision_count`, `label_collision_count`, `isolated_device_count`) show zero regression.<br>3. `V2` SG13G2 `sg13g2_pr` symbols use real ink-bounds & label keepouts, unblocking `G2-B` visual polish. |
| **`PR-3`** | `src/cktir_eda/xschem_extract.py`, `ngspice_parity.py`, `ngspice_ac_parity.py`, `ngspice_dynamic_parity.py` | 1. Delegate `_extract_xschem_module` and `_norm_design_for_xschem_svs` PDK-specific model/unit/SVS normalization to `PdkProfile`.<br>2. Parameterize `ngspice_parity.py`, `ngspice_ac_parity.py`, and `ngspice_dynamic_parity.py` with `pdk: str = "sky130"` backed by `PdkSimConfig` (preserving `align_sky130_mos_defaults=False` default per `ACCEPTANCE_STANDARD.md`). | 1. Zero hardcoded `sky130.lib.spice` or `sky130_fd_pr__` checks in `xschem_extract.py` or `ngspice_*parity.py`.<br>2. Existing SKY130 parity tests + new SG13G2 `PdkSimConfig` unit tests PASS. |
| **`PR-4`** | `tests/test_pdk_isolation_guard.py` *(new)*, `.github/workflows/ci.yml` | 1. Add an AST/regex architectural guard test (`tests/test_pdk_isolation_guard.py`) asserting that PDK-agnostic core modules (`fidelity_bridge.py`, `fidelity_routes.py`, `xschem_fidelity.py`, `xschem_extract.py`, `xschem_project.py`, `xschem_gui_tb.py`, `ngspice_parity.py`, `ngspice_ac_parity.py`, `ngspice_dynamic_parity.py`) contain zero hardcoded `sky130`, `sg13g2`, or `gf180` branches.<br>2. Verify `.github/workflows/ci.yml` runs `tests/test_xschem_pdk_and_serdes.py`, `tests/test_sg13g2_xschem_fidelity.py`, and `tests/test_pdk_isolation_guard.py` on every commit as a dual-PDK regression lock. | 1. All CI jobs green on the pushed head.<br>2. Adding a mock 4th PDK via `register_pdk_profile(...)` in a unit test round-trips (`materialize -> extract -> SVS`) without editing any core file. |

---

## 4. Non-Goals & Guardrails

- **No upstream `cktir-flow` changes:** `why250/cktir-flow` remains in Post-M18 Maintenance Mode (`0` `src/` LOC changes).
- **No silent fallback or masking:** Preserves `ACCEPTANCE_STANDARD.md` two-tier simulation parity (`align_defaults=False` by default) and strict `G1 -> G2 -> G3 -> G4` gating.
- **No vendored PDK assets:** Never commit `.sym`, `.spice`, or `.lib` files from `sky130`, `ihp-sg13g2`, or `gf180mcu`; only commit numeric `SymbolGeometryMetrics` tables extracted by `scripts/extract_pdk_sym_metrics.py`.
