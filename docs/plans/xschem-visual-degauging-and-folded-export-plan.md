# Xschem Visual De-gauging (Touchstone 1) & Folded Array Export Plan

- **Status:** `Draft` (Milestone Plan Gate — runs in parallel with `why250/cktir` and `why250/cktir-flow` Wave 1)
- **Baseline:** `why250/cktir-eda` `origin/main@7181c9f` (`v0.5.0`, `17` modules in `src/cktir_eda/`: `frontend_xschem.py` `42` nb LOC, `xschem_extract.py` `407` nb LOC, `backend_xschem.py` `338` nb LOC; `0` open PRs; host `why250/cktir@409b83b` with PR `#145` merged).
- **Objective:** Close the bidirectional **Pipeline A** reverse path (**Touchstone 1**): visually de-gauge human-drawn open-PDK Xschem `.sch` files into `<module>.ckt.json` (`E (+) M`) plus relative topological sidecar `<module>.plan.json` (`T`), and prepare **Wave 2C** folded-array Xschem export once `cktir-flow` Wave 2A lands.
- **Companion Parallel Plans:** `why250/cktir` (`docs/plans/pr-semantic-diff-and-serdes-level1-plan.md`), `why250/cktir-flow` (`docs/plans/tier3-routing-and-folded-arrays-plan.md`).

---

## 1. Code-Audited Gaps

| ID | Gap Area | Current Code Evidence (`file:symbol`, `origin/main@7181c9f`) | Target Production Standard |
|---|---|---|---|
| **G1** | `XschemFrontend` extracts only `E` and discards human canvas intent (`M`) and layout skeleton (`T`) | `src/cktir_eda/frontend_xschem.py:XschemFrontend` (`42` nb LOC) delegates to `src/cktir_eda/xschem_extract.py:_extract_xschem_sch_design` (`407` nb LOC), which extracts devices/nets and proves `1-WL SVS` via `verify_xschem_extraction` while ignoring `T {...}` canvas text notes and `(x, y, rot, flip)` relative placement geometry. | Add `src/cktir_eda/xschem_degauge.py` lifting canvas annotations into `semantics.intent_notes` (`M`) and clustering discretized `(x, y, orient)` anchors into `columns`, `symmetry_pairs` (`R0`/`MY` at equal `y`), and `stage_order` emitted to sidecar `<module>.plan.json` (`T`) with zero raw pixel coordinates. |
| **G2** | `XschemBackend` does not yet emit compact folded-array symbols from folded `ModuleGeometryPlan` (Wave 2C) | `src/cktir_eda/backend_xschem.py:_place_with_d4_anchors` (`338` nb LOC) iterates scalar placements only. | After `cktir-flow` Wave 2A emits folded array placements, materialize bused Xschem instances (`C_P<0:7>`) while preserving `verify_xschem_extraction()` `1-WL SVS` parity. |

---

## 2. Wave DAG & Execution Matrix

| Wave | PR | Repo & Branch | Fixes | Depends On | Parallel With | Allowed Write-Set | +LOC Quota | Risk |
|---|---|---|---|---|---|---|---|---|
| **Wave 1C** | **PR-E1** | `cktir-eda` `feat/xschem-visual-degauging` | G1 | `origin/main@7181c9f` | `cktir` Wave 1A/1D, `cktir-flow` Wave 1B | `src/cktir_eda/xschem_degauge.py` (new), `src/cktir_eda/frontend_xschem.py` (thin opt-in hook), `tests/test_xschem_degauging.py` | `<= +320` nb LOC | Medium |
| **Wave 2C** | **PR-E2** | `cktir-eda` `feat/xschem-folded-array-export` | G2 | PR-E1 + `cktir-flow` Wave 2A | `cktir` Wave 2B | `src/cktir_eda/backend_xschem.py`, `src/cktir_eda/xschem_sym.py`, `tests/test_xschem_folded_export.py` | `<= +180` nb LOC | Low |

---

## 3. Track PR-E1 (`Wave 1C`) Exact Specification

- **Branch & Base:** `feat/xschem-visual-degauging` from `origin/main@7181c9f`
- **Allowed Write-Set:** `src/cktir_eda/xschem_degauge.py`, `src/cktir_eda/frontend_xschem.py`, `tests/test_xschem_degauging.py`
- **Forbidden Shared Files:** Do NOT edit `backend_xschem.py`, `xschem_sym.py`, `docs/pages` scripts, or `why250/cktir` / `why250/cktir-flow`.
- **Interface Contracts (`src/cktir_eda/xschem_degauge.py`):**
  - `DegaugedSchematic` dataclass (`intent_notes: list[str]`, `mid_rails: list[str]`, `plan: dict` conforming to `semantic-layout-plan-v3` with `columns`, `symmetry_pairs`, `stage_order`, and zero raw `(x, y)` coordinates).
  - `degauge_xschem_sch(sch_path: Path, module: Module) -> DegaugedSchematic`
  - Opt-in parameter on `XschemFrontend` (`emit_plan: bool = False`, `lift_notes: bool = True`) so existing `1-WL SVS` extraction behavior stays 100% backward-compatible.
- **Clustering Rules (Deterministic, Tolerance-Banded):**
  1. **Canvas Notes (`M`):** Lift Xschem `T {...}` text annotations (excluding title-block boilerplate) into `semantics.intent_notes`.
  2. **Current Columns (`T.columns`):** Cluster active devices sharing an `x`-band tolerance (proportional to symbol pitch) and connected in series along a vertical DC path, ordered top-to-bottom by `y`.
  3. **Reflection Symmetry Pairs (`T.symmetry_pairs`):** Detect same-`(kind, variant)` device pairs at equal `y` (within tolerance) with complementary dihedral flip (`flip=0` vs `flip=1` / `R0` vs `MY`) sharing a differential tail or mirror gate net.
  4. **Stage Partial Order (`T.stage_order`):** Quantize column centroids left-to-right into discrete stage ranks.
- **Verification Commands & DoD:**
  ```bash
  ruff check src tests
  PYTHONPATH=src pytest -q tests/test_xschem_degauging.py tests/test_frontends_xschem.py tests/test_xschem_pdk_and_serdes.py
  ```
  - Roundtrip on classic single-page analog IP (folded-cascode OTA, bandgap reference, StrongARM comparator) preserves `1-WL SVS` equivalence, extracts non-empty `columns` and `symmetry_pairs`, and emits zero raw `(x, y)` pixel coordinates in `.plan.json`.

---

## 4. Quantitative Acceptance Dashboard

| Metric | Baseline (`origin/main@7181c9f`) | Target After Plan |
|---|---|---|
| Touchstone 1 (`.sch` -> `.ckt.json` + `.plan.json`) | Extracts `E` only (`0%` `M`/`T` recovery) | Recovers `intent_notes`, DC `columns`, `symmetry_pairs`, and `stage_order` with `0` raw coordinates + `1-WL SVS` proof |
| Existing `12/12` SKY130 SerDes + `4x4` matrix tests | Pass | Zero regressions |

---

## 5. Per-Track Handoff Packet (Copy-Paste for Parallel Session)

```text
Track / Wave: cktir-eda Wave 1C (PR-E1 Xschem visual de-gauging — parallel with cktir Wave 1A/1D & cktir-flow Wave 1B)
Repository & branch: why250/cktir-eda, feat/xschem-visual-degauging, base origin/main@7181c9f
Plan path: docs/plans/xschem-visual-degauging-and-folded-export-plan.md
Allowed write-set: src/cktir_eda/xschem_degauge.py, src/cktir_eda/frontend_xschem.py, tests/test_xschem_degauging.py
Forbidden shared files: src/cktir_eda/backend_xschem.py, xschem_sym.py, why250/cktir, why250/cktir-flow
+LOC quota & stop conditions: <= +320 nb LOC; stop if any existing test_frontends_xschem or test_serdes_4x4_roundtrip test regresses
Verification commands: ruff check src tests && PYTHONPATH=src pytest -q tests/test_xschem_degauging.py tests/test_frontends_xschem.py tests/test_xschem_pdk_and_serdes.py
```
