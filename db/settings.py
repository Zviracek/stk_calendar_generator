"""Changing calendars and competition types. Every change is logged, so it can be undone on the Změny page."""
from __future__ import annotations

import copy
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.model import CalendarSpec
from core.presets import ACCENTS, CALENDAR_NAMES, KINDS, load_calendar
from core.spec_edit import color, slug
from core.spec_io import spec_from_dict, spec_to_dict
from . import ops, repo
from .models import CalendarRow, EventRow, KindRow, PlacementRow, SeriesRow, VersionRow


def _calendar(s: Session, key: str) -> CalendarRow:
    r = s.get(CalendarRow, key)
    if r is None:
        raise ops.Conflict("Takový kalendář neexistuje.")
    return r


def _log_calendar(s: Session, user: str, r_key: str, before, after, summary: str, batch=None) -> None:
    if ops.canon(before) != ops.canon(after):
        ops.log(s, user, "settings", "calendar", 0, before, after, summary, batch, object_key=r_key)


def used_styles(s: Session, key: str) -> dict:
    """{style key: number of competitions with their own setting in that colour}"""
    q = select(PlacementRow.style, func.count(func.distinct(PlacementRow.event_id))).where(PlacementRow.calendar_key == key, PlacementRow.style.is_not(None))
    return dict(s.execute(q.group_by(PlacementRow.style)).tuples().all())


def save_calendar(s: Session, user: str, key: str, spec: CalendarSpec, short_name: str, accent: str) -> None:
    r = _calendar(s, key)
    short_name = (short_name or "").strip()[:40]
    if not short_name:
        raise ops.Conflict("Zkratka kalendáře je povinná.")
    if s.query(CalendarRow.key).filter(CalendarRow.short_name == short_name, CalendarRow.key != key).first():
        raise ops.Conflict(f"Zkratku „{short_name}“ už má jiný kalendář.")
    have = {st.key for st in spec.styles}
    for st, n in used_styles(s, key).items():
        if st not in have and any(x["key"] == st for x in r.config["styles"]):
            label = next(x["label"] for x in r.config["styles"] if x["key"] == st)
            raise ops.Conflict(f"Barvu „{label}“ nelze odebrat: používá ji vlastní nastavení {n} soutěží.")
    before = ops.calendar_state(r)
    r.title, r.short_name, r.accent, r.config = spec.title, short_name, color(accent, "Barva kalendáře", r.accent), spec_to_dict(spec)
    s.flush()
    _log_calendar(s, user, key, before, ops.calendar_state(r), f"Nastavení kalendáře {r.short_name}")


def reset_calendar(s: Session, user: str, key: str) -> None:
    """Back to what the app ships. Rules for the user's own types stay (the shipped settings know nothing about them)."""
    r = _calendar(s, key)
    if not r.builtin:
        raise ops.Conflict("Vlastní kalendář nemá výchozí nastavení.")
    old, spec = spec_from_dict(key, r.title, r.config), load_calendar(key)
    lost = {st for st in used_styles(s, key) if spec.style(st) is None}
    spec.styles += [st for st in old.styles if spec.style(st.key) is None
                    and (st.key in lost or any(k not in spec.kind_rules and v.style == st.key for k, v in old.kind_rules.items()))]
    spec.kind_rules |= {k: v for k, v in old.kind_rules.items() if k not in spec.kind_rules}
    before = ops.calendar_state(r)
    r.title, r.short_name, r.accent, r.config = spec.title, CALENDAR_NAMES[key], ACCENTS[key], spec_to_dict(spec)
    s.flush()
    _log_calendar(s, user, key, before, ops.calendar_state(r), f"Kalendář {r.short_name}: obnoveno výchozí nastavení")


def copy_calendar(s: Session, user: str, source: str, title: str, short_name: str, reserved: set = frozenset()) -> CalendarRow:
    src = _calendar(s, source)
    title, short_name = (title or "").strip()[:200], (short_name or "").strip()[:40]
    if not title or not short_name:
        raise ops.Conflict("Vyplňte název i zkratku nového kalendáře.")
    keys = {k for k, in s.execute(select(CalendarRow.key))}
    if s.query(CalendarRow.key).filter(CalendarRow.short_name == short_name).first():
        raise ops.Conflict(f"Zkratku „{short_name}“ už má jiný kalendář.")
    pos = s.execute(select(func.max(CalendarRow.position))).scalar() or 0
    r = CalendarRow(key=slug(short_name, keys | reserved), title=title, short_name=short_name, position=pos + 1, config=copy.deepcopy(src.config),
                    accent=src.accent, builtin=False)
    s.add(r)
    s.flush()
    _log_calendar(s, user, r.key, None, ops.calendar_state(r), f"Vytvořen kalendář {r.short_name} (podle {src.short_name})")
    return r


def delete_calendar(s: Session, user: str, key: str) -> None:
    r = _calendar(s, key)
    if r.builtin:
        raise ops.Conflict("Původní kalendáře smazat nelze.")
    if s.query(VersionRow.id).filter_by(calendar_key=key).first():
        raise ops.Conflict("Kalendář má uložené verze. Nejdřív je smažte na stránce Verze.")
    batch = str(uuid.uuid4())
    for eid, in s.execute(select(PlacementRow.event_id).where(PlacementRow.calendar_key == key).distinct()).all():
        ops._edit(s, user, eid, lambda e: ops._set_placements(s, e, {key: None}), "settings", batch)
    before = ops.calendar_state(r)
    s.delete(r)
    s.flush()
    _log_calendar(s, user, key, before, None, f"Smazán kalendář {before['short_name']}", batch)


# ------------------------------------------------------------------ competition types
def save_kind(s: Session, user: str, key: str | None, label: str, col: str, rules: dict) -> KindRow:
    """key None = a new type. rules: {calendar key: {'style': '' (hidden) | style key | 'new' (own colour), 'level': ...}}"""
    label = (label or "").strip()[:80]
    if not label:
        raise ops.Conflict("Název druhu je povinný.")
    if s.query(KindRow.key).filter(KindRow.label == label, KindRow.key != (key or "")).first():
        raise ops.Conflict(f"Druh „{label}“ už existuje.")
    kinds, batch = repo.load_kinds(s), str(uuid.uuid4())
    if key is None:
        r = KindRow(key=slug(label, set(kinds), upper=True), label=label, color=color(col, label), position=len(kinds), builtin=False)
        before = None
        s.add(r)
    else:
        r = s.get(KindRow, key)
        if r is None:
            raise ops.Conflict("Druh soutěže neexistuje.")
        before = ops.kind_state(r)
        r.label, r.color = label, color(col, label, r.color)
    s.flush()
    if ops.canon(before) != ops.canon(ops.kind_state(r)):
        ops.log(s, user, "settings", "kind", 0, before, ops.kind_state(r), f"Druh soutěže „{r.label}“ " + ("upraven" if before else "vytvořen"), batch, object_key=r.key)
    for cal, rule in rules.items():
        row = _calendar(s, cal)
        cfg = copy.deepcopy(row.config)
        style, levels = rule.get("style") or "", any(c["level"] for c in cfg["columns"])
        old = cfg["kind_rules"].get(r.key) or {"visible": False, "style": None, "level": None}
        if style == "new":
            style = slug(label, {x["key"] for x in cfg["styles"]}, upper=True)
            cfg["styles"].append({"key": style, "bg": r.color, "label": label, "fg": "#000000"})
        if style and not any(x["key"] == style for x in cfg["styles"]):
            raise ops.Conflict(f"Kalendář {row.short_name} takovou barvu nemá.")
        level = rule.get("level") if rule.get("level") in ("domestic", "european") else "domestic"
        cfg["kind_rules"][r.key] = ({"visible": True, "style": style, "level": level if levels else None} if style else old | {"visible": False})
        before_cal = ops.calendar_state(row)
        row.config = cfg
        s.flush()
        _log_calendar(s, user, cal, before_cal, ops.calendar_state(row), f"Kalendář {row.short_name}: zobrazení druhu „{r.label}“", batch)
    return r


def delete_kind(s: Session, user: str, key: str) -> None:
    r = s.get(KindRow, key)
    if r is None:
        raise ops.Conflict("Druh soutěže neexistuje.")
    if r.builtin or key in KINDS:
        raise ops.Conflict("Původní druhy smazat nelze. Můžete je skrýt ve všech kalendářích.")
    n = s.query(EventRow).filter_by(kind=key).count()
    if n:
        raise ops.Conflict(f"Druh „{r.label}“ má {n} soutěží. Nejdřív jim ho změňte.")
    if s.query(SeriesRow).filter_by(kind=key).first():
        raise ops.Conflict(f"Druh „{r.label}“ má některá série. Nejdřív ji slučte nebo smažte.")
    batch = str(uuid.uuid4())
    for row in s.execute(select(CalendarRow)).scalars().all():
        if key in row.config["kind_rules"]:
            before = ops.calendar_state(row)
            cfg = copy.deepcopy(row.config)
            del cfg["kind_rules"][key]
            row.config = cfg
            s.flush()
            _log_calendar(s, user, row.key, before, ops.calendar_state(row), f"Kalendář {row.short_name}: druh „{r.label}“ odebrán", batch)
    before = ops.kind_state(r)
    s.delete(r)
    s.flush()
    ops.log(s, user, "settings", "kind", 0, before, None, f"Smazán druh soutěže „{before['label']}“", batch, object_key=key)
