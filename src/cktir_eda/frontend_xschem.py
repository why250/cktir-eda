"""Xschem (.sch / xschemrc project) frontend plugin for CktIR (cktir.frontends)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ._frontend_io import write_design_to_ckt_json
from .xschem_degauge import degauge_xschem_sch
from .xschem_extract import _extract_xschem_sch_design


def _is_xschem_sch(path: Path) -> bool:
    if path.suffix.lower() != ".sch":
        return False
    if not path.exists():
        return True
    if not path.is_file():
        return False
    head = path.read_text(encoding="utf-8", errors="ignore")[:256]
    return "v {xschem " in head


def _pick_top_sch(project_dir: Path) -> Path:
    sch_files = sorted(project_dir.glob("*.sch"))
    if not sch_files:
        raise FileNotFoundError(f"No .sch files found in Xschem project directory '{project_dir}'.")
    sym_stems = {p.stem for p in project_dir.glob("*.sym")}
    top_candidates = [p for p in sch_files if p.stem not in sym_stems]
    return top_candidates[0] if top_candidates else sch_files[0]


class XschemFrontend:
    """Import Xschem .sch schematics (or xschemrc project directories) into canonical .ckt.json."""

    name = "xschem"
    extensions: tuple[str, ...] = (".sch",)

    def can_import(self, path: Path) -> bool:
        p = Path(path)
        if p.is_dir():
            return (p / "xschemrc").is_file() and any(p.glob("*.sch"))
        return _is_xschem_sch(p)

    def import_project(
        self,
        path: Path,
        out_dir: Path,
        *,
        pdk: str | None = None,
        emit_plan: bool = False,
        lift_notes: bool = True,
        **kwargs: Any,
    ) -> list[Path]:
        p = Path(path)
        sch_path = _pick_top_sch(p) if p.is_dir() else p
        if not sch_path.is_file():
            raise FileNotFoundError(f"Xschem schematic not found: '{sch_path}'.")
        mod_name = str(kwargs.get("module_name") or sch_path.stem)
        design = _extract_xschem_sch_design(sch_path, mod_name)
        out = Path(out_dir)
        written = write_design_to_ckt_json(design, out)
        if (emit_plan or lift_notes) and written:
            degauged = degauge_xschem_sch(sch_path, design.root)
            top_path = written[0]
            doc = json.loads(top_path.read_text(encoding="utf-8"))
            sem = dict(doc.get("semantics") or {"schema": "cktir-semantics/v0.2"})
            sem_dirty = False
            if lift_notes and degauged.intent_notes:
                sem["intent_notes"] = list(degauged.intent_notes)
                sem_dirty = True
            if emit_plan and degauged.semantics_blocks and "blocks" not in sem:
                sem["blocks"] = list(degauged.semantics_blocks)
                sem_dirty = True
            if emit_plan and degauged.mid_rails:
                rails = dict(sem.get("rails") or {})
                rails.setdefault("mid", list(degauged.mid_rails))
                sem["rails"] = rails
                sem_dirty = True
            if sem_dirty:
                doc["semantics"] = sem
                top_path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            if emit_plan:
                plan_path = out / f"{design.root.name.lower()}.plan.json"
                plan_path.write_text(
                    json.dumps(degauged.plan, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
        return written


__all__ = ["XschemFrontend"]
