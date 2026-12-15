# Bidirectional EDA Frontends, `extensions` Passthrough & 4×4 Compatibility Matrix Plan (`v0.2.0 -> v0.3.0`)

> **Baseline:** `main@edb835e` (`8` Python files in `src/cktir_eda/`, `1,440` non-blank/non-comment LOC, largest module `backend_xschem.py` at `326` LOC, `16` passing tests, `3` registered `cktir.backends` entry points (`xschem`, `kicad`, `ltspice`), `0` registered `cktir.frontends` entry points, `0` consumers of `cktir v5.2.0` `extensions`).
> **Objective:** Turn `cktir-eda` from a one-way schematic exporter into a symmetric bidirectional EDA plugin by implementing `XschemFrontend`, `KiCadFrontend`, and `LTspiceFrontend` under `cktir.frontends` (`F1–F3`), wiring lossless namespaced `extensions` passthrough across both import and export (`F1–F4`), and verifying the full **4×4 Compatibility Matrix** (`{spice, xschem, kicad, ltspice} -> cktir -> {spice, xschem, kicad, ltspice}`) against `cktir>=5.2.0` (`F4`).
> **Related Docs:** [`docs/archive/xschem-project-materialization-plan.md`](archive/xschem-project-materialization-plan.md) · [`why250/cktir:docs/archive/universal-circuit-language-plan.md`](https://github.com/why250/cktir/blob/main/docs/archive/universal-circuit-language-plan.md).

## 1. Code-Audited Gaps

| ID | Gap Area | Current Code Evidence (`file:symbol`) | Target Production Standard |
|---|---|---|---|
| **G1** | No `XschemFrontend` registered under `cktir.frontends` | `src/cktir_eda/xschem_extract.py:_extract_xschem_sch_design` (`L231–238`) already parses hierarchical `.sch`/`.sym` into a `Design`, but it is internal-only and not exposed as a `FrontendPlugin` in `pyproject.toml`. | Add `src/cktir_eda/frontend_xschem.py:XschemFrontend` implementing `cktir.frontend.FrontendPlugin` (`.sch` file or project dir), emitting canonical `.ckt.json` files and capturing `extensions["xschem"]`. |
| **G2** | No `KiCadFrontend` for `.kicad_sch` / S-expression `.net` | `src/cktir_eda/backends_eda.py:KiCadBackend` (`L21–170`) emits `.kicad_sch` and `.net`, but there is no importer to bring KiCad projects into CktIR; furthermore `cktir.frontend.SpiceFrontend.extensions` (`frontend.py:32`) already claims `.net`. | Add `src/cktir_eda/frontend_kicad.py:KiCadFrontend` parsing `.kicad_sch` (symbols, wires, labels, hierarchical sheets) and KiCad S-expression `.net` (via `(export ` content sniffing) into canonical `.ckt.json` with `extensions["kicad"]`. |
| **G3** | No `LTspiceFrontend` for native `.asc` schematics | `src/cktir_eda/backends_eda.py:LTspiceBackend` (`L173–268`) emits `.asc` and `.cir`, but `.asc` schematics (`SYMBOL`, `SYMATTR`, `WIRE`, `FLAG`, `TEXT`) cannot be imported into CktIR directly. | Add `src/cktir_eda/frontend_ltspice.py:LTspiceFrontend` parsing `.asc` schematics (orthogonal wire union-find, pin anchors, `FLAG` nets, `SYMATTR` values/models, SPICE directives) into canonical `.ckt.json` with `extensions["ltspice"]`. |
| **G4** | Backends drop `extensions` metadata & no 4×4 matrix gate | `xschem_pdk.py:resolve_xschem_symbol` (`L140–218`) and `backends_eda.py:KiCadBackend`/`LTspiceBackend` ignore `dev.extensions`; `pyproject.toml` pins `cktir>=5.0.0` with zero `cktir.frontends` entries and no cross-EDA matrix test. | Consume `extensions["xschem"\|"kicad"\|"ltspice"]` during emission, register all 3 frontends under `[project.entry-points."cktir.frontends"]` with `cktir>=5.2.0`, and gate CI on a 16-pair **4×4 Compatibility Matrix** test (`1-WL SVS` + lossless `extensions` + `ngspice` DC parity). |

## 2. Execution Matrix (Dependencies, Risk & Budget)

| PR | Version | Fixes | Depends On | Parallelizable With | Est. Src LOC | Test LOC | Risk | CI Impact |
|---|---|---|---|---|---:|---:|---|---|
| **F1** | `v0.3.0` prep | G1, G4 (xschem) | `cktir>=5.2.0` | F2, F3 | `+130` | `+90` | Low | `< 2s` |
| **F2** | `v0.3.0` prep | G2, G4 (kicad) | `cktir>=5.2.0` | F1, F3 | `+220` | `+110` | Medium | `< 2s` |
| **F3** | `v0.3.0` prep | G3, G4 (ltspice) | `cktir>=5.2.0` | F1, F2 | `+210` | `+110` | Medium | `< 2s` |
| **F4** | `v0.3.0` release | G4 (matrix + release) | F1, F2, F3 | None | `+40` | `+160` | Low | `< 5s` |

## 3. Sequenced PR Specifications

### F1 (`v0.3.0` prep): `XschemFrontend` & `extensions["xschem"]` Roundtrip
- **Fixes Gap:** `G1`, `G4` (Xschem side)
- **Target Files:**
  - `src/cktir_eda/frontend_xschem.py` (new, `<= 160` LOC)
  - `src/cktir_eda/xschem_extract.py` (capture `extensions["xschem"] = {"symbol": sym, ...}` on extracted `Device`s when non-default/custom attributes exist)
  - `src/cktir_eda/xschem_pdk.py` (`resolve_xschem_symbol`: honor `dev.extensions.get("xschem", {})` overrides for `symbol`, `format`, and extra attributes while keeping default PDK resolution intact)
  - `tests/test_frontends_xschem.py` (new)
- **Interface & Protocol Contracts:**
  - `class XschemFrontend` satisfies `cktir.frontend.FrontendPlugin`:
    - `name = "xschem"`
    - `extensions: tuple[str, ...] = (".sch",)`
    - `can_import(path: Path) -> bool`: returns `True` for `.sch` files (verifying Xschem header `v {xschem ` when file exists) or a directory containing `xschemrc` + at least one `.sch`.
    - `import_project(path: Path, out_dir: Path, *, pdk: str | None = None, **kwargs) -> list[Path]`: calls `_extract_xschem_sch_design()`, writes canonical formatted `<module>.ckt.json` files (top + submodules) via `cktir.fmt`, and returns `[top_path, *sub_paths]`.
- **Non-Goals & Compatibility Guardrails:**
  - Zero third-party runtime dependencies; keep every module `<= 600` LOC.
  - Existing `verify_xschem_extraction()` and all `16` v0.2.0 tests stay 100% green.
- **Verification Commands & Definition of Done:**
  ```bash
  ruff check src tests
  PYTHONPATH=../cktir/src:src pytest -q tests/test_frontends_xschem.py tests/test_xschem_pdk_and_serdes.py
  ```
  - `XschemBackend.materialize()` -> `XschemFrontend.import_project()` -> `check_svs()` returns `equivalent=True` on both flat (`5T OTA`) and hierarchical (`SAR_ADC` / `serdes_sky130`) designs, and `extensions["xschem"]` survives a full roundtrip losslessly.

### F2 (`v0.3.0` prep): `KiCadFrontend` & `extensions["kicad"]` Roundtrip
- **Fixes Gap:** `G2`, `G4` (KiCad side)
- **Target Files:**
  - `src/cktir_eda/frontend_kicad.py` (new, `<= 260` LOC)
  - `src/cktir_eda/backends_eda.py` (`KiCadBackend`: read `dev.extensions.get("kicad", {})` for custom `lib_id` / `footprint` in `.kicad_sch` and `.net` emission)
  - `tests/test_frontends_kicad.py` (new)
- **Interface & Protocol Contracts:**
  - `class KiCadFrontend` satisfies `cktir.frontend.FrontendPlugin`:
    - `name = "kicad"`
    - `extensions: tuple[str, ...] = (".kicad_sch", ".net")`
    - `can_import(path: Path) -> bool`: returns `True` for `.kicad_sch`; for `.net`, returns `True` **only** when the file begins with KiCad S-expression `(export ` (never matching raw SPICE `.net` files).
    - `import_project(path: Path, out_dir: Path, *, pdk: str | None = None, **kwargs) -> list[Path]`:
      - `.kicad_sch`: parses balanced S-expressions (`symbol`, `wire`, `label`, `global_label`, `sheet`), resolves connectivity via coordinate union-find using `_PIN_OFFSETS_MM` + orientation, maps `lib_id` back to CktIR `kind`, and preserves `{"lib_id": ..., "footprint": ...}` under `extensions["kicad"]`.
      - `.net`: parses `(components ...)` and `(nets ...)` directly into a canonical `Module` + `.ckt.json`.
- **Risk & Mitigation:**
  - **Risk:** `cktir.frontend.SpiceFrontend.extensions` currently includes `.net`, so `detect_frontend(Path("foo.net"))` would raise an ambiguity error if both `SpiceFrontend` and `KiCadFrontend` return `True` for a KiCad `.net` file.
  - **Mitigation:** Document `.kicad_sch` as the unambiguous primary entry point for auto-detection (`cktir import-project top.kicad_sch`), support explicit `--frontend kicad` for `.net` files, and verify both paths in `tests/test_frontends_kicad.py`.
- **Verification Commands & Definition of Done:**
  ```bash
  ruff check src tests
  PYTHONPATH=../cktir/src:src pytest -q tests/test_frontends_kicad.py tests/test_eda_backends.py
  ```
  - `KiCadBackend.materialize()` -> `KiCadFrontend.import_project()` (both `.kicad_sch` and `.net`) passes `1-WL SVS` (`equivalent=True`) and preserves `extensions["kicad"]["footprint"]`.

### F3 (`v0.3.0` prep): `LTspiceFrontend` & `extensions["ltspice"]` Roundtrip
- **Fixes Gap:** `G3`, `G4` (LTspice side)
- **Target Files:**
  - `src/cktir_eda/frontend_ltspice.py` (new, `<= 240` LOC)
  - `src/cktir_eda/backends_eda.py` (`LTspiceBackend`: read `dev.extensions.get("ltspice", {})` for custom `symbol` / `spice_model` overrides)
  - `tests/test_frontends_ltspice.py` (new)
- **Interface & Protocol Contracts:**
  - `class LTspiceFrontend` satisfies `cktir.frontend.FrontendPlugin`:
    - `name = "ltspice"`
    - `extensions: tuple[str, ...] = (".asc",)`
    - `can_import(path: Path) -> bool`: returns `True` for `.asc` files (checking `Version 4` header when file exists).
    - `import_project(path: Path, out_dir: Path, *, pdk: str | None = None, **kwargs) -> list[Path]`: parses `WIRE x1 y1 x2 y2`, `FLAG x y net`, `SYMBOL sym x y orient`, `SYMATTR InstName/Value/Value2`, and `TEXT ... !...` SPICE directives; runs union-find over wire endpoints + symbol pin coordinates (`R0/R90/R180/R270/M0/M90/M180/M270`) to build canonical `Device`s and `extensions["ltspice"]`.
- **Verification Commands & Definition of Done:**
  ```bash
  ruff check src tests
  PYTHONPATH=../cktir/src:src pytest -q tests/test_frontends_ltspice.py tests/test_eda_backends.py
  ```
  - `LTspiceBackend.materialize()` -> `LTspiceFrontend.import_project()` passes `1-WL SVS` (`equivalent=True`) and preserves `extensions["ltspice"]` across roundtrips.

### F4 (`v0.3.0` release): Entry-Point Registration, 4×4 Compatibility Matrix & Release Packaging
- **Fixes Gap:** `G4`
- **Target Files:**
  - `pyproject.toml` (bump `version = "0.3.0"`, `dependencies = ["cktir>=5.2.0"]`, add `[project.entry-points."cktir.frontends"]` for `xschem`, `kicad`, `ltspice`)
  - `src/cktir_eda/__init__.py` (re-export `XschemFrontend`, `KiCadFrontend`, `LTspiceFrontend`, `__version__ = "0.3.0"`)
  - `tests/test_bidirectional_4x4_matrix.py` (new: all `16` `(source_eda -> cktir -> target_eda -> reimport)` pairs across `{spice, xschem, kicad, ltspice}` + `extensions` preservation + `ngspice` `L2` DC parity on SPICE-simulatable pairs + `cktir.frontend.discover_frontends()` integration)
  - `README.md`, `CHANGELOG.md` (embed the verified 4×4 Compatibility Matrix and bidirectional CLI examples)
- **Verification Commands & Definition of Done:**
  ```bash
  ruff check src tests
  PYTHONPATH=../cktir/src:src pytest -q
  python -m cktir info
  ```
  - `cktir info` lists all `4` frontends (`kicad`, `ltspice`, `spice`, `xschem`) and all `8` backends (`gf180mcu`, `ihp_sg13g2`, `kicad`, `ltspice`, `rnl`, `sky130`, `spice`, `xschem`).
  - All `16` pairs in the 4×4 matrix pass `L1` (`1-WL SVS` `equivalent=True`); SPICE-backed testbenches achieve `L2` (`l2_reason="match"`) when `ngspice` is installed.
  - Every module in `src/cktir_eda/` remains `<= 600` LOC with `0` third-party dependencies beyond `cktir>=5.2.0`.

## 4. Quantitative Acceptance Dashboard

| Metric / Gate | Current Baseline (`main@edb835e`, `v0.2.0`) | Target After Plan (`v0.3.0`) |
|---|---|---|
| Registered `cktir.frontends` in `cktir-eda` | `0` | `3` (`xschem`, `kicad`, `ltspice`) |
| Verified `(frontend -> cktir -> backend)` matrix pairs | `4 / 16` (`spice -> *` only) | **`16 / 16` (`L1` 1-WL SVS pass)** |
| Lossless `extensions` roundtrip (`xschem`/`kicad`/`ltspice`) | `0 / 3` | **`3 / 3`** |
| `src/cktir_eda/` max module LOC | `326 / 600` | `<= 600` |
| Third-party runtime dependencies (besides `cktir`) | `0` | `0` |
| Automated pytest suite | `16 passed` | `>= 45 passed` (`0` failures) |
