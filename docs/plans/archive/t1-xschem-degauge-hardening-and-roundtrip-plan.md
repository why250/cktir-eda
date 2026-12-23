# T1 Xschem De-gauging Hardening, Passive/Instance Support & Real Roundtrip Plan

- **Status:** `Completed` (Lightweight Hardening Plan Gate — runs in parallel with `why250/cktir` and `why250/cktir-flow` hardening PRs)
- **Baseline:** `why250/cktir-eda` `origin/main@2aa8c48` (`PR #29`, `#30` merged; `0` open PRs; `18` modules in `src/cktir_eda/`).
- **Objective:** Fix the 3 concrete code-level gaps found in the T1 health check (`xschem_degauge.py:76,112,123` and `backend_xschem.py:76`) and add an automated `.sch -> degauge -> .plan.json -> cktir-flow` roundtrip test proving that de-gauged plans are actually consumed end-to-end.
- **Companion Parallel Plans:** `why250/cktir` (`docs/plans/t4-pr-review-hardening-and-dogfooding-plan.md`), `why250/cktir-flow` (`docs/plans/t2-tier3-folded-synergy-and-visual-verification-plan.md`).

---

## 1. Code-Audited Gaps (From Live Health Check)

| ID | Gap / Bug | Exact Code Evidence (`file:line`) | Target Standard |
|---|---|---|---|
| **G1** | `xschem_degauge.py` drops passives (`res`/`cap`/`ind`) and hierarchical `instances` | `src/cktir_eda/xschem_degauge.py:76,112` filters strictly on `_ACTIVE_KINDS = {"nmos", "pmos", "npn", "pnp"}`, dropping RC loads, LC tank inductors, and top-level subcircuit `instances` from `columns` and `stage_order`. | Include series passives (`res`, `cap`, `ind`, `diode`) and hierarchical `instances` in column/stage clustering (keeping active-device symmetry checks clean while supporting passive symmetric pairs such as differential load resistors/inductors). |
| **G2** | De-gauged `plan-v3` not yet verified end-to-end against `cktir-flow` consumption | `src/cktir_eda/xschem_degauge.py:201–207` emits `columns`, `symmetry_pairs`, `stage_order` without an integration test feeding the output `.plan.json` into `cktir-flow` (and comparing against real human-drawn open-PDK `.sch` fixtures). | Align emitted `plan` keys with `cktir-flow`'s `semantic-layout-plan-v3` loader and add an end-to-end `.sch -> degauge -> cktir-flow` roundtrip test (plus a 3-circuit blind open-PDK fixture suite). |
| **G3** | Folded instance pin binding silently renames internal bus nets | `src/cktir_eda/backend_xschem.py:76` uses `net_to_bus.get(net, sbus.raw_name)`, overwriting non-port internal bus nets with the child module's port bus name `sbus.raw_name`. | Infer/preserve the parent's actual internal bus net name (deriving `<stem><start:end>` from the matched member nets when not in `port_buses`) and add a regression test with non-matching internal bus names. |

---

## 2. Wave DAG & Execution Matrix

| Wave | PR | Repo & Branch | Fixes | Depends On | Parallel With | Allowed Write-Set | +LOC Quota | Risk |
|---|---|---|---|---|---|---|---|---|
| **Wave 1C** | **PR-H3** | `cktir-eda` `fix/t1-xschem-degauge-and-bus-net-safety` | G1, G2, G3 | `origin/main@2aa8c48` | `cktir` PR-H1, `cktir-flow` PR-H2 | `src/cktir_eda/xschem_degauge.py`, `src/cktir_eda/backend_xschem.py`, `tests/test_xschem_degauging.py`, `tests/test_xschem_folded_export.py` | `<= +140` nb LOC | Medium |

---

## 3. Verification Commands & Definition of Done

```bash
ruff check src tests
PYTHONPATH=src pytest -q tests/test_xschem_degauging.py tests/test_xschem_folded_export.py tests/test_frontends_xschem.py tests/test_serdes_4x4_roundtrip.py
```

- RF/analog `.sch` fixtures containing passive loads (`res`/`cap`/`ind`) and hierarchical `instances` preserve them in `columns` and `stage_order` with zero raw `(x, y)` coordinates.
- Feeding de-gauged `.plan.json` into `cktir-flow` compiles cleanly with `0` opens/shorts/overlaps and `1-WL SVS` parity.
- Internal parent bus nets (e.g., `INT_CTRL<0:7>` connected to child port `B_P<0:7>`) are preserved verbatim without falling back to `B_P<0:7>`.

---

## 4. Per-Track Handoff Packet (Parallel Session)

```text
Track / Wave: cktir-eda Hardening Wave 1C (PR-H3 — parallel with cktir PR-H1 & cktir-flow PR-H2)
Repository & branch: why250/cktir-eda, fix/t1-xschem-degauge-and-bus-net-safety, base origin/main@2aa8c48
Plan path: docs/plans/t1-xschem-degauge-hardening-and-roundtrip-plan.md
Allowed write-set: src/cktir_eda/xschem_degauge.py, src/cktir_eda/backend_xschem.py, tests/test_xschem_degauging.py, tests/test_xschem_folded_export.py
Forbidden shared files: Do NOT modify why250/cktir or why250/cktir-flow; do NOT break 12/12 SerDes or 4x4 matrix tests
+LOC quota & stop conditions: <= +140 nb LOC; stop if any existing Xschem frontend/backend or 4x4 SVS test regresses
Verification commands: ruff check src tests && PYTHONPATH=src pytest -q tests/test_xschem_degauging.py tests/test_xschem_folded_export.py tests/test_frontends_xschem.py tests/test_serdes_4x4_roundtrip.py
```
