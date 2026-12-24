"""Settings form -> CalendarSpec. Validates everything; the messages (Czech) are shown to the user."""
from __future__ import annotations

import re
from dataclasses import replace

from .importer import norm
from .layout import CELL_PAD_X
from .model import DOMESTIC, EUROPEAN, CalendarSpec, Column, KindRule, Style, TagStyle
from .presets import ALL_CATS

COLOR = re.compile(r"#[0-9a-fA-F]{6}")
MAX_TABLE_PT = 830                   # A4 landscape is 842 pt wide
DATE_COLS_PT = 45
MIN_WIDTH = 2 * CELL_PAD_X


class SpecError(ValueError):
    pass


def color(value, what: str, old: str = "") -> str:
    v = (value or "").strip()
    if not COLOR.fullmatch(v):
        raise SpecError(f"{what}: neplatná barva „{v}“ (správně #RRGGBB).")
    return old if old and old.lower() == v.lower() else v


def slug(text: str, taken, limit: int = 20, upper: bool = False) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", norm(text)).strip("_")[:limit - 3] or "x"
    base = base.upper() if upper else base
    out, n = base, 2
    while out in taken:
        out, n = f"{base}_{n}", n + 1
    return out


def _cats(text: str, what: str) -> tuple:
    cats = tuple(dict.fromkeys(c for c in re.split(r"[\s,;]+", (text or "").strip()) if c))
    bad = [c for c in cats if c not in ALL_CATS]
    if bad:
        raise SpecError(f"{what}: neznámá kategorie {', '.join(bad)}. Použijte: {', '.join(ALL_CATS)}.")
    return cats


def _number(value, what: str, lo: float, hi: float):
    try:
        v = float(str(value).replace(",", "."))
    except ValueError:
        raise SpecError(f"{what}: zadejte číslo.") from None
    if not lo <= v <= hi:
        raise SpecError(f"{what}: zadejte číslo od {lo:g} do {hi:g}.")
    return int(v) if v == int(v) else v


def _columns(rows: list) -> list:
    """rows: [{header, subheader, cats, level, tint, sep, join}]. `join` = shares the header of the column before it."""
    if not rows:
        raise SpecError("Kalendář musí mít aspoň jeden sloupec.")
    cols, seen = [], {}
    for i, r in enumerate(rows):
        what = f"Sloupec {i + 1}"
        cats, level = _cats(r["cats"], what), r["level"] if r["level"] in (DOMESTIC, EUROPEAN) else None
        if not cats:
            raise SpecError(f"{what}: vyberte aspoň jednu kategorii.")
        covered = bool(r["join"])
        if covered and i == 0:
            raise SpecError("První sloupec se nemá s čím spojit.")
        header = "" if covered else (r["header"] or "").replace("\r\n", "\n").strip()
        if not header and not covered:
            raise SpecError(f"{what}: doplňte nadpis.")
        for c in cats:
            for other in seen.get(c, []):
                if None in (level, other) or level == other:
                    raise SpecError(f"{what}: kategorie {c} už je v jiném sloupci.")
            seen.setdefault(c, []).append(level)
        cols.append(Column(pos=3 + i, cats=cats, header=header, subheader=(r["subheader"] or "").strip(), level=level,
                           tint=r["tint"] if r["tint"] in ("blue", "pink") else None, sep_before=bool(r["sep"]), covered=covered))
    lead = None
    for c in cols:
        if c.covered:
            lead.colspan += 1
        else:
            lead = c
    if any(c.subheader for c in cols):
        for i, c in enumerate(cols):
            grouped = c.colspan > 1 or c.covered
            if grouped and not c.subheader:
                raise SpecError(f"Sloupec {i + 1}: spojené sloupce potřebují každý svůj podnadpis.")
            c.rowspan = 1 if c.subheader else 2
    elif any(c.covered for c in cols):
        raise SpecError("Spojené sloupce potřebují podnadpisy, jinak by je nešlo rozeznat.")
    return cols


def build_spec(base: CalendarSpec, data: dict, kinds: dict) -> CalendarSpec:
    """base: the calendar as stored (key, month names, style keys); data: the parsed form; kinds: {key: label}."""
    title = (data["title"] or "").strip()
    if not title:
        raise SpecError("Název kalendáře je povinný.")
    columns = _columns(data["columns"])
    width = _number(data["column_width"], "Šířka sloupce", MIN_WIDTH, 300)
    if DATE_COLS_PT + width * len(columns) > MAX_TABLE_PT:
        raise SpecError(f"Tabulka by se nevešla na A4: {len(columns)} sloupců může mít šířku nejvýš {int((MAX_TABLE_PT - DATE_COLS_PT) // len(columns))} bodů.")

    old_styles, styles = {s.key: s for s in base.styles}, []
    keep = {r["key"] for r in data["styles"]} & set(old_styles)
    for r in data["styles"]:
        label = (r["label"] or "").strip()
        if not label:
            raise SpecError("Legenda: každá barva potřebuje popis.")
        old = old_styles.get(r["key"])
        key = old.key if old else slug(label, {*keep, *(s.key for s in styles), *kinds}, upper=True)
        styles.append(Style(key, color(r["bg"], label, old.bg if old else ""), label, color(r["fg"], label, old.fg if old else "")))
    keys = [s.key for s in styles]
    if len(set(keys)) != len(keys):
        raise SpecError("Legenda: stejná barva je uvedená dvakrát.")
    if base.tentative_key not in keys:
        raise SpecError("Barvu pro nepotvrzené termíny nelze odebrat, jen změnit.")

    rules = {}
    for k in kinds:
        r, old = data["rules"].get(k, {}), base.kind_rules.get(k) or KindRule(visible=False)
        style = r.get("style") or ""
        if not style:
            rules[k] = KindRule(False, old.style if old.style in keys else None, old.level)
            continue
        if style not in keys:
            raise SpecError(f"Druh „{kinds[k]}“ používá barvu, která v legendě není. Vyberte mu jinou, nebo ho skryjte.")
        level = (r.get("level") if r.get("level") in (DOMESTIC, EUROPEAN) else DOMESTIC) if any(c.level for c in columns) else None
        rules[k] = KindRule(True, style, level)

    old_tags, tags = {t.tag: t for t in base.tag_styles}, []
    for r in data["tags"]:
        tag = (r["tag"] or "").strip()
        if not tag or "," in tag:
            raise SpecError("Štítky: každý potřebuje název bez čárky.")
        if tag in {t.tag for t in tags}:
            raise SpecError(f"Štítek {tag} je uvedený dvakrát.")
        old = old_tags.get(tag)
        tags.append(TagStyle(tag, color(r["color"], f"Štítek {tag}", (old.color or "") if old else "") if r["use_color"] else None,
                             bool(r["bold"]), _cats(r["cats"], f"Štítek {tag}")))

    old_notes, notes = {n.get("text"): n for n in base.notes}, []
    for r in data["notes"]:
        text = (r["text"] or "").strip()
        if not text:
            continue
        old = old_notes.get(text, {})
        c = color(r["color"], "Poznámka", old.get("color", ""))
        notes.append({"text": text} | ({"color": c} if c.lower() != "#000000" or "color" in old else {}))

    corner = data["corner_date"] if data["corner_date"] in ("off", "auto", "always") else "auto"
    return replace(base, title=title[:200], columns=columns, styles=styles, kind_rules=rules, tag_styles=tags, notes=notes,
                   column_width=width, corner_date=corner, merge_adjacent=bool(data["merge_adjacent"]),
                   legend_per_row=_number(data["legend_per_row"], "Položek legendy v řádku", 1, 20))
