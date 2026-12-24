"""What changed between two saved versions of a calendar (pure functions)."""
from __future__ import annotations

import datetime as dt

from .layout import Grid
from .series import jacc, series_name


def snapshot(grid: Grid, events: list, options: dict) -> dict:
    """The competitions this version shows, as plain data. Stored with the version."""
    from .model import effective_parts
    shown = {c.event_id for r in grid.rows for chips in r.cells.values() for c in chips}
    iso = lambda d: d.isoformat() if d else None
    out = []
    for e in events:
        pending = e.date is None and e.name in grid.pending
        if e.id not in shown and not pending:
            continue
        cats = sorted({c for p in effective_parts(e, grid.spec) for c in p.cats})
        out.append({"id": e.id, "name": e.name, "date": iso(e.date), "end": iso(e.end), "status": e.status, "cats": cats})
    return {"options": {"tentative": bool(options.get("tentative", True)), "pending": bool(options.get("pending", True))}, "events": out}


def _day(iso) -> str:
    if not iso:
        return "bez termínu"
    d = dt.date.fromisoformat(iso)
    return f"{d.day}. {d.month}."


def _term(e: dict) -> str:
    return _day(e["date"]) + (f" – {_day(e['end'])}" if e["end"] and e["end"] != e["date"] else "")


def _pairs(old: list, new: list) -> list:
    """The same competition in both versions: by id; after a repeated import (new ids) by name and categories."""
    by_id = {e["id"]: e for e in old}
    out = [(by_id.pop(n["id"]), n) for n in new if n["id"] in by_id]
    done = {n["id"] for _, n in out}
    for n in new:
        if n["id"] in done:
            continue
        same = [o for o in by_id.values() if series_name(o["name"]) == series_name(n["name"]) and jacc(o["cats"], n["cats"]) >= 0.5]
        if same:
            gap = lambda o: abs((dt.date.fromisoformat(o["date"]) - dt.date.fromisoformat(n["date"])).days) if o["date"] and n["date"] else 400
            o = min(same, key=gap)
            del by_id[o["id"]]
            out.append((o, n))
    return out


def compare(old: dict, new: dict, against: str) -> dict:
    """{'against': label, 'lines': [text], 'moved': n, 'added': n, 'removed': n, 'changed': n}"""
    pairs = _pairs(old["events"], new["events"])
    kept_old, kept_new = {o["id"] for o, _ in pairs}, {n["id"] for _, n in pairs}
    order = lambda e: (e["date"] or "9999", e["name"])
    moved, changed = [], []
    for o, n in sorted(pairs, key=lambda p: order(p[1])):
        bits = []
        if o["name"] != n["name"]:
            bits.append(f"dříve „{o['name']}“")
        if o["cats"] != n["cats"]:
            plus, minus = [c for c in n["cats"] if c not in o["cats"]], [c for c in o["cats"] if c not in n["cats"]]
            bits.append("kategorie " + " ".join([f"+{c}" for c in plus] + [f"−{c}" for c in minus]))
        if (o["date"], o["end"]) != (n["date"], n["end"]):
            moved.append(f"{n['name']}: {_term(o)} → {_term(n)}" + (f" ({', '.join(bits)})" if bits else ""))
        else:
            if o["status"] != n["status"]:
                bits.append({"confirmed": "potvrzeno", "tentative": "nově nepotvrzeno"}.get(n["status"], "změna stavu"))
            if bits:
                changed.append(f"{n['name']} ({_term(n)}): {', '.join(bits)}")
    added = [f"Přidáno: {e['name']} ({_term(e)})" for e in sorted(new["events"], key=order) if e["id"] not in kept_new]
    removed = [f"Odebráno: {e['name']} ({_term(e)})" for e in sorted(old["events"], key=order) if e["id"] not in kept_old]
    note = []
    if old["options"]["tentative"] != new["options"]["tentative"]:
        note = ["Tato verze nepotvrzené soutěže " + ("obsahuje, předchozí ne." if new["options"]["tentative"] else "neobsahuje, předchozí ano.")]
    return {"against": against, "lines": note + moved + added + removed + changed,
            "moved": len(moved), "added": len(added), "removed": len(removed), "changed": len(changed)}
