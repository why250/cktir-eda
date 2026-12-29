"""Formula `.param` hoisting & round-trip expansion for clean native Xschem canvas labels."""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace

from cktir.model import Device, Instance, Module

__all__ = [
    "DEFAULT_MAX_INLINE_PARAM_LEN",
    "HOISTED_PARAM_PREFIX",
    "HoistedParamTable",
    "expand_hoisted_param_ref",
    "format_hoisted_param_block",
    "hoist_module_formula_params",
    "is_hoistable_formula",
    "parse_spice_param_bindings",
]

DEFAULT_MAX_INLINE_PARAM_LEN = 12
HOISTED_PARAM_PREFIX = "p_"

_HOISTED_NAME_RE = re.compile(r"^p_[a-z0-9]+_\d+$")
_SIMPLE_IDENT_REF_RE = re.compile(r"^\{\s*[A-Za-z_][A-Za-z0-9_]*\s*\}$")
_SIMPLE_NUM_RE = re.compile(
    r"^\{?\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\s*[A-Za-z\u00b5]*\s*\}?$"
)
_FUNC_CALL_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\s*\(")
_ARITH_OP_RE = re.compile(r"[+\-*/^?:()]")
_SPICE_WAVEFORM_PREFIXES: tuple[str, ...] = (
    "pulse(",
    "sin(",
    "pwl(",
    "exp(",
    "sffm(",
    "am(",
    "dc ",
    "ac ",
    "v=",
    "i=",
)

_HOISTABLE_DEVICE_PARAM_KEYS: frozenset[str] = frozenset({
    "w", "W", "l", "L", "nf", "m", "mult", "mf", "MF", "vm", "VM",
    "area", "pj", "ad", "as", "pd", "ps", "nrd", "nrs", "sa", "sb", "sd",
    "ic", "tc1", "tc2",
})
_NON_HOISTABLE_VALUE_KINDS: frozenset[str] = frozenset({"bsrc", "vsrc", "isrc", "vswitch"})
_SHORT_KEY_MAP: dict[str, str] = {
    "value": "val",
    "mult": "m",
    "area": "ar",
}

_PARAM_ASSIGN_RE = re.compile(
    r"([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?:'([^']*)'|\{([^}]*)\}|([^\s]+))"
)


@dataclass(frozen=True)
class HoistedParamTable:
    """Deterministic mapping of hoisted SPICE `.param` names to their canonical expressions."""

    params: dict[str, str]
    expr_to_name: dict[str, str]
    hoisted_count: int = 0
    dedup_count: int = 0

    def is_empty(self) -> bool:
        return not self.params


def _strip_outer_braces(val: str) -> str:
    s = val.strip()
    if len(s) >= 2 and s[0] == "{" and s[-1] == "}":
        return s[1:-1].strip()
    return s


def is_hoistable_formula(val: str, *, max_inline_len: int = DEFAULT_MAX_INLINE_PARAM_LEN) -> bool:
    """Return True if *val* is a derived SPICE formula that should be hoisted to `.param`."""
    s = val.strip()
    if not s:
        return False
    low = s.lower()
    if low.startswith(_SPICE_WAVEFORM_PREFIXES):
        return False
    if _SIMPLE_IDENT_REF_RE.fullmatch(s) or _SIMPLE_NUM_RE.fullmatch(s):
        return False
    is_braced = s.startswith("{") and s.endswith("}")
    inner = _strip_outer_braces(s)
    if not inner:
        return False
    if _FUNC_CALL_RE.search(inner):
        return True
    if is_braced and _ARITH_OP_RE.search(inner) and len(s) > max_inline_len:
        return True
    return False


def _short_param_tag(key: str) -> str:
    kl = re.sub(r"[^a-z0-9]+", "", key.lower())
    return _SHORT_KEY_MAP.get(kl, kl or "p")


def hoist_module_formula_params(
    mod: Module,
    *,
    max_inline_len: int = DEFAULT_MAX_INLINE_PARAM_LEN,
) -> tuple[Module, HoistedParamTable]:
    """Hoist long derived SPICE formulas on devices/instances into deduplicated `.param` refs.

    Returns a new ``Module`` whose device/instance formula attributes are replaced by concise
    ``{p_<tag>_<n>}`` references, paired with the ``HoistedParamTable`` for ``CKTIR_MOD_PARAMS``.
    Existing ``mod.params`` are preserved unchanged and never collided with.
    """
    used_lower: set[str] = {k.lower() for k in mod.params}
    tag_counters: dict[str, int] = {}
    params_out: dict[str, str] = {}
    expr_to_name: dict[str, str] = {}
    hoisted_count = 0
    dedup_count = 0

    def _hoist(key: str, raw_val: str) -> str:
        nonlocal hoisted_count, dedup_count
        if not is_hoistable_formula(raw_val, max_inline_len=max_inline_len):
            return raw_val
        inner = _strip_outer_braces(raw_val)
        if inner in expr_to_name:
            dedup_count += 1
            hoisted_count += 1
            return f"{{{expr_to_name[inner]}}}"
        tag = _short_param_tag(key)
        idx = tag_counters.get(tag, 0) + 1
        while True:
            cand = f"{HOISTED_PARAM_PREFIX}{tag}_{idx}"
            if cand.lower() not in used_lower:
                break
            idx += 1
        tag_counters[tag] = idx
        used_lower.add(cand.lower())
        params_out[cand] = inner
        expr_to_name[inner] = cand
        hoisted_count += 1
        return f"{{{cand}}}"

    new_devices: dict[str, Device] = {}
    for ref in sorted(mod.devices):
        dev = mod.devices[ref]
        new_val = dev.value
        if new_val is not None and dev.kind.lower() not in _NON_HOISTABLE_VALUE_KINDS:
            new_val = _hoist("value", new_val)
        new_dp = dict(dev.params)
        changed = new_val != dev.value
        for pk in sorted(dev.params):
            if pk in _HOISTABLE_DEVICE_PARAM_KEYS:
                hv = _hoist(pk, dev.params[pk])
                if hv != dev.params[pk]:
                    new_dp[pk] = hv
                    changed = True
        new_devices[ref] = replace(dev, value=new_val, params=new_dp) if changed else dev

    new_instances: dict[str, Instance] = {}
    for iname in sorted(mod.instances):
        inst = mod.instances[iname]
        new_pb = dict(inst.param_bindings)
        changed = False
        for pk in sorted(inst.param_bindings):
            hv = _hoist(pk, inst.param_bindings[pk])
            if hv != inst.param_bindings[pk]:
                new_pb[pk] = hv
                changed = True
        new_instances[iname] = replace(inst, param_bindings=new_pb) if changed else inst

    table = HoistedParamTable(
        params=params_out,
        expr_to_name=expr_to_name,
        hoisted_count=hoisted_count,
        dedup_count=dedup_count,
    )
    if table.is_empty():
        return mod, table
    # Preserve original dict insertion order while replacing updated entries
    ordered_devs = {k: new_devices[k] for k in mod.devices}
    ordered_insts = {k: new_instances[k] for k in mod.instances}
    return replace(mod, devices=ordered_devs, instances=ordered_insts), table


def format_hoisted_param_block(
    hoisted: Mapping[str, str],
    *,
    existing_mod_params: Mapping[str, str] | None = None,
    x: int = 0,
    y: int = 0,
    name: str = "CKTIR_MOD_PARAMS",
) -> str | None:
    """Format a compact ``devices/code.sym`` `.param` block for module & hoisted parameters."""
    spice_lines: list[str] = []
    if existing_mod_params:
        base_str = " ".join(f"{pk}={pv}" for pk, pv in sorted(existing_mod_params.items()))
        spice_lines.append(f".param {base_str}")
    for pk, expr in sorted(hoisted.items()):
        if "'" in expr:
            spice_lines.append(f".param {pk}={{{expr}}}")
        else:
            spice_lines.append(f".param {pk}='{expr}'")
    if not spice_lines:
        return None
    body = "\\n".join(spice_lines)
    esc = body.replace('"', '\\"').replace("{", "\\{").replace("}", "\\}")
    return f'C {{devices/code.sym}} {x} {y} 0 0 {{name={name} value="{esc}"}}'


def parse_spice_param_bindings(value_text: str, *, hoisted_only: bool = True) -> dict[str, str]:
    """Parse `.param` assignments from an Xschem code block value string."""
    out: dict[str, str] = {}
    for raw_line in re.split(r"(?:\\n|\r?\n)", value_text):
        line = raw_line.strip()
        if not line.lower().startswith(".param"):
            continue
        body = line[len(".param"):].strip()
        for m in _PARAM_ASSIGN_RE.finditer(body):
            key = m.group(1)
            val = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else m.group(4))
            if hoisted_only and not _HOISTED_NAME_RE.fullmatch(key):
                continue
            out[key] = val.strip()
    return out


def expand_hoisted_param_ref(val: str, hoisted_map: Mapping[str, str]) -> str:
    """Expand a hoisted ``{p_<tag>_<n>}`` reference back to ``{<original_expr>}``."""
    if not hoisted_map:
        return val
    s = val.strip()
    if len(s) >= 3 and s[0] == "{" and s[-1] == "}":
        key = s[1:-1].strip()
        if key in hoisted_map:
            return f"{{{hoisted_map[key]}}}"
    return val
