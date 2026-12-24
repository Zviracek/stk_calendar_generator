"""Calendar definitions.

Styles / legend / notes / tag styles / category->column maps are READ from the legacy
config YAMLs (not retyped).  What lived in code before (header texts, titles, which kinds
a calendar shows) is data here, so a later settings screen can edit it.
"""
from __future__ import annotations

import os
import yaml

from .model import (CalendarSpec, Column, KindRule, Style, TagStyle, DOMESTIC, EUROPEAN)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(ROOT, "legacy_data", "config")

CONFIG_FILES = {"ksju": "config.yaml", "csju": "config_csju.yaml", "jcpl": "config_jcpl.yaml"}
CALENDAR_ORDER = ("ksju", "csju", "jcpl")
CALENDAR_NAMES = {"ksju": "KSJu PK", "csju": "ČSJU", "jcpl": "JCPL"}

TENTATIVE_GREY = "#AAAAAA"

# Header templates by absolute column position.  {Y-21} = calendar year - 21.
_STD = {  # 14-column layout shared by KSJu PK and JCPL
    3: ("Muži\n{Y-21} a starší", "blue", True),
    4: ("Ženy\n{Y-21} a starší", "pink", False),
    5: ("Junioři MU21\n{Y-20} až {Y-18}", "blue", True),
    6: ("Juniorky WU21\n{Y-20} až {Y-18}", "pink", False),
    7: ("Dorostenci MU18\n{Y-17} až {Y-16}", "blue", True),
    8: ("Dorostenky WU18\n{Y-17} až {Y-16}", "pink", False),
    9: ("Dorostenci MU16\n{Y-15} až {Y-14}", "blue", True),
    10: ("Dorostenky WU16\n{Y-15} až {Y-14}", "pink", False),      # legacy bug: said "MU16"
    11: ("Žáci MU14\n{Y-13} až {Y-12}", "blue", True),
    12: ("Žačky WU14\n{Y-13} až {Y-12}", "pink", False),          # legacy bug: said "Žáci MU14"
    13: ("Žáci MU12\n{Y-11} až {Y-10}", "blue", True),
    14: ("Žačky WU12\n{Y-11} až {Y-10}", "pink", False),          # legacy bug: said "Žáci MU12"
    15: ("U10, U8\n{Y-9} a mladší", None, True),
}
_LAST = {"ksju": "VT, školení", "jcpl": "ostatní"}

# ČSJU prototype layout (kept as is for now, see "polish phase" note): every category has a
# domestic (ČSJU) and a european (IJF/EJU) sub-column.
_CSJU_PAIRS = {  # first column of the pair -> header, tint
    3: ("Muži\n{Y-21} a starší", "blue"),
    5: ("Ženy\n{Y-21} a starší", "pink"),
    7: ("Junioři MU21\n{Y-20} až {Y-18}", "blue"),
    9: ("Juniorky WU21\n{Y-20} až {Y-18}", "pink"),
    11: ("Dorostenci MU18\n{Y-17} až {Y-16}", "blue"),
    13: ("Dorostenky WU18\n{Y-17} až {Y-16}", "pink"),
}
_CSJU_SINGLE = {
    15: ("Mladší Dorostenci\nMU16\nStarší žáci MU14\n{Y-15} až {Y-14}\n{Y-13} až {Y-12}", "blue", True),
    16: ("Mladší Dorostenky\nWU16\nStarší žačky WU14\n{Y-15} až {Y-14}\n{Y-13} až {Y-12}", "pink", False),
    17: ("VT, školení", None, True),
}

TITLES = {
    "ksju": "Kalendář soutěží KSJu PK",
    "csju": "Kalendář soutěží ČSJU",
    "jcpl": "Klubový kalendář Judoclubu Plzeň",
}

# Which event kinds a calendar shows by default and in which style.
# (kind = global classification of an event; a placement row overrides this per event.)
_V = lambda style, level=None: KindRule(True, style, level)
_H = KindRule(False)
KIND_RULES = {
    "ksju": {"EJU": _V("EJU"), "EJUCZ": _V("EJU"), "MCR": _V("MCR"), "CSJU": _V("CSJU"), "DL": _V("DL"),
             "PK": _V("PK"), "JC": _V("JC"), "KK": _V("KK"),
             "KV": _H, "TUR": _H, "JCPL": _H},
    "csju": {"EJU": _V("EJU", EUROPEAN), "EJUCZ": _V("EJUCZ", EUROPEAN), "MCR": _V("MCR", DOMESTIC),
             "CSJU": _V("CSJU", DOMESTIC), "DL": _V("DL", DOMESTIC),
             "PK": _H, "JC": _H, "KK": _H, "KV": _H, "TUR": _H, "JCPL": _H},
    "jcpl": {"JCPL": _V("JCPL"), "TUR": _V("TUR"), "CSJU": _V("CSJU"), "KV": _V("KV"), "MCR": _V("MCR"),
             "DL": _V("DL"),
             "PK": _H, "JC": _H, "KK": _H, "EJU": _H, "EJUCZ": _H},
}

# Competition types the app starts with: key -> (label, colour in the lists). Editable afterwards in Nastavení.
# Colours come from the PDF legends; KV, TUR and JCPL got their own because there they repeat PK, KK and CSJU.
KINDS = {
    "PK": ("KSJu PK", "#ffc000"), "JC": ("KSJu JČ", "#ffff00"), "KK": ("KSJu KK", "#ffccff"),
    "EJU": ("EJU", "#00b0f0"), "EJUCZ": ("EJU v ČR", "#0070c0"),
    "MCR": ("MČR / přebory", "#e46c0a"), "CSJU": ("Český pohár / ČSJU", "#92d050"), "DL": ("DL, I. L, EXL", "#c6d9f1"),
    "KV": ("Krajský výběr", "#16a085"), "TUR": ("Ostatní turnaje", "#9b6dd6"), "JCPL": ("Klubové akce", "#c0392b"),
}
ACCENTS = {"ksju": "#e46c0a", "csju": "#92d050", "jcpl": "#ffc000"}

CAT_LAYOUT = [("Muži / chlapci", ["M", "MU21", "MU18", "MU16", "MU14", "MU12", "U10", "U8"]),
              ("Ženy / dívky", ["W", "WU21", "WU18", "WU16", "WU14", "WU12"]), ("Ostatní", ["ost"])]
ALL_CATS = tuple(c for _, cats in CAT_LAYOUT for c in cats)


def _load_yaml(key: str) -> dict:
    with open(os.path.join(CONFIG_DIR, CONFIG_FILES[key]), encoding="utf-8") as f:
        return yaml.safe_load(f)["config"]


def _split_key(k: str):
    """'MU18-EJU' -> ('MU18', 'european'); 'MU14' -> ('MU14', None)."""
    if k.endswith("-CSJU"):
        return k[:-5], DOMESTIC
    if k.endswith("-EJU"):
        return k[:-4], EUROPEAN
    return k, None


def _columns_from_config(cfg: dict, key: str) -> list:
    by_pos: dict = {}
    c2c = dict(cfg["cat_to_col_dict"])
    if key == "csju":
        c2c["ost"] = 17           # Appendix A item 7: 'ost' belonged in the "VT, školení" column
    for k, pos in c2c.items():
        cat, level = _split_key(k)
        by_pos.setdefault(pos, {"cats": [], "level": level})
        by_pos[pos]["cats"].append(cat)
    cols = []
    for pos in sorted(by_pos):
        cats = tuple(by_pos[pos]["cats"])
        cols.append(Column(pos=pos, cats=cats, level=by_pos[pos]["level"]))
    return cols


def _decorate(cols: list, key: str) -> None:
    by = {c.pos: c for c in cols}
    if key in ("ksju", "jcpl"):
        for pos, (hdr, tint, sep) in _STD.items():
            c = by[pos]; c.header, c.tint, c.sep_before = hdr, tint, sep
        last = by[16]; last.header, last.sep_before = _LAST[key], True
    else:
        for pos, (hdr, tint) in _CSJU_PAIRS.items():
            a, b = by[pos], by[pos + 1]
            a.header, a.colspan, a.tint, a.sep_before = hdr, 2, tint, True
            b.covered, b.tint = True, tint
            a.subheader, b.subheader = "CSJU", "IJF/EJU"
        for pos, (hdr, tint, sep) in _CSJU_SINGLE.items():
            c = by[pos]; c.header, c.tint, c.sep_before, c.rowspan = hdr, tint, sep, 2


def load_calendar(key: str) -> CalendarSpec:
    cfg = _load_yaml(key)
    styles = []
    for k, v in cfg["origin_dict"].items():
        styles.append(Style(k, v[0], v[1], v[2] if len(v) > 2 else "#000000"))
    tentative_key = "NEP"
    if not any(s.key == tentative_key for s in styles):
        # decided: tentative = grey in every calendar, with a legend entry
        styles.append(Style("NEP", TENTATIVE_GREY, "Zatím nepotvrzené termíny"))
    tag_styles = [TagStyle("Body", bold=True, scope_cats=("MU14", "WU14"))]
    for tag, prop, val in cfg.get("additional_styling", []) or []:
        if prop == "COLOR":
            tag_styles.append(TagStyle(tag, color=val))
    cols = _columns_from_config(cfg, key)
    _decorate(cols, key)
    spec = CalendarSpec(
        key=key, title=TITLES[key], columns=cols,
        month_names={int(k): v for k, v in cfg["month_dict"].items()},
        styles=styles, tentative_key=tentative_key, kind_rules=dict(KIND_RULES[key]),
        tag_styles=tag_styles, notes=list(cfg.get("notes") or []),
        column_width=50 if key == "csju" else 54,
        merge_adjacent=(key == "jcpl"),
    )
    return spec


def load_all() -> dict:
    return {k: load_calendar(k) for k in CALENDAR_ORDER}
