"""Legacy YAML -> unified events + placements + import report.

Idea: the same real-world competition may live in up to three legacy files.  We cluster those
records into ONE Event (global facts), then for every calendar compare what its file showed with
what the calendar's default rule would show.  Only where they differ do we store a Placement
override.  So the import is lossless by construction and the overrides ARE the conflict report.

Nothing here touches a database; the result is plain objects (committed in one transaction later).
"""
from __future__ import annotations

import datetime as dt
import difflib
import itertools
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

import yaml

from .model import (CONFIRMED, DOMESTIC, EUROPEAN, TENTATIVE, CalendarSpec, Event, Part,
                    ResolvedPart, default_part)
from .layout import weekend_of

ORDER_STEP = 10000             # room for one calendar's records in the common order


@dataclass
class Raw:
    cal: str
    seq: int
    section: str
    date: dt.date
    name: str
    cats: tuple
    origin: str
    source: Optional[str]
    tags: tuple
    end: Optional[dt.date] = None
    legacy_name: str = ""
    show_date: bool = False

    @property
    def level(self):
        return EUROPEAN if self.source == "EJU" else DOMESTIC

    def short(self):
        return f"{self.date} {self.name} {list(self.cats)} [{self.origin}]"


def norm(name: str) -> str:
    s = name.replace("<br/>", " ")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip().casefold()


def parse_file(cal: str, path) -> list:
    """path: file path OR any object with .read() (uploaded text)."""
    if hasattr(path, "read"):
        raw = path.read()
        label = getattr(path, "name", cal)
    else:
        with open(path, encoding="utf-8") as f:
            raw, label = f.read(), path
    try:
        data = yaml.safe_load(raw)["competitions"]
    except Exception as e:
        raise ValueError(f"{label}: soubor není ve formátu 'competitions: ...' ({e.__class__.__name__})") from e
    path = label
    out, seq = [], 0
    if not isinstance(data, dict):
        raise ValueError(f"{path}: pod 'competitions:' chybí oddíly se soutěžemi.")
    for section, items in data.items():
        if not isinstance(items or [], list):
            raise ValueError(f"{path}: oddíl {section} není seznam soutěží (řádky musí začínat pomlčkou).")
        for rec in items or []:
            if not isinstance(rec, list) or len(rec) not in (5, 6):
                raise ValueError(f"{path}: záznam v oddílu {section} musí mít 5 nebo 6 polí: {rec}")
            date, name, cats, origin, tags = rec[:4] + rec[-1:]
            source = rec[4] if len(rec) == 6 else None
            try:
                date = dt.date.fromisoformat(str(date))
            except ValueError:
                raise ValueError(f"{path}: „{name}“ má neplatné datum {date} (správně RRRR-MM-DD).") from None
            if not isinstance(name, str) or not name.strip() or not isinstance(cats or [], list) or not isinstance(tags or [], list):
                raise ValueError(f"{path}: záznam {rec} potřebuje název a seznamy kategorií a štítků v hranatých závorkách.")
            out.append(Raw(cal, seq, section, date, name, tuple(cats or ()),
                           str(origin), None if source is None else str(source), tuple(tags or ())))
            seq += 1
    return out


def _jacc(a, b) -> float:
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else 1.0


@dataclass
class Cluster:
    key: tuple
    recs: dict = field(default_factory=dict)      # cal -> [Raw], in the order of the calendars (the first one decides name and kind)

    def all(self):
        return [r for rs in self.recs.values() for r in rs]

    def cats(self):
        out = []
        for r in self.all():
            for c in r.cats:
                if c not in out:
                    out.append(c)
        return out


# ---------------------------------------------------------------- multi-day name detection
_RANGE = re.compile(r"\(\s*(\d+)\.\s*(?:(\d+)\.\s*)?-\s*(\d+)\.\s*(\d+)\.\s*\)")
_OPEN_START = re.compile(r"\(\s*(\d+)\.\s*(\d+)\.\s*-\s*\)")
_OPEN_END = re.compile(r"\(\s*-\s*(\d+)\.\s*(\d+)\.\s*\)")
_SINGLE = re.compile(r"\(\s*(\d+)\.\s*(\d+)\.\s*\)")


def suggest_ranges(events: list) -> list:
    """Find date text hidden in names. Suggestions only; nothing is changed."""
    out, used = [], set()
    starts = {}
    for ev in events:
        m = _OPEN_START.search(ev.name)
        if m:
            base = norm(ev.name[:m.start()])
            starts[base] = (ev, dt.date(ev.date.year, int(m.group(2)), int(m.group(1))))
    for ev in events:
        n = ev.name
        m = _RANGE.search(n)
        if m:
            d1, m1, d2, m2 = int(m.group(1)), m.group(2), int(m.group(3)), int(m.group(4))
            s = dt.date(ev.date.year, int(m1) if m1 else m2, d1)
            e = dt.date(ev.date.year, m2, d2)
            out.append(dict(event_id=ev.id, name=n, base=n[:m.start()].strip(), start=s, end=e, kind="range", date_field=ev.date))
            continue
        m = _OPEN_END.search(n)
        if m:
            base = norm(n[:m.start()])
            e = dt.date(ev.date.year, int(m.group(2)), int(m.group(1)))
            if base in starts:
                sev, s = starts[base]
                out.append(dict(event_id=sev.id, also_event_id=ev.id, name=f"{sev.name}  +  {n}", base=n[:m.start()].strip(),
                                start=s, end=e, kind="split-pair", date_field=sev.date))
                used.add(base)
            continue
        m = _OPEN_START.search(n)
        if m:
            continue                      # handled via pair above (or orphan)
        m = _SINGLE.search(n)
        if m:
            s = dt.date(ev.date.year, int(m.group(2)), int(m.group(1)))
            out.append(dict(event_id=ev.id, name=n, base=n[:m.start()].strip(), start=s, end=None, kind="single", date_field=ev.date))
    return out



def _clean(base: str) -> str:
    return re.sub(r"\s+", " ", base.replace("<br/>", " ")).strip()


def convert_dates_in_names(recs: list) -> tuple:
    """'LT Plasy (25. 7. -)' + 'LT Plasy ( - 1. 8.)' -> ONE record 'LT Plasy' 25.7.-1.8.;
    'CTS teplice (6. - 8. 2.)' -> 'CTS teplice', 6.-8.2.; 'Minitrunaj (19. 6.)' -> date 19.6.
    Returns (records, conversions, conflicts). The date text moves out of the name into real dates
    (printed in the cell corner by the renderers)."""
    out, conv, conf, starts = [], [], [], {}
    for r in recs:
        n, y = r.name, r.date.year
        m = _RANGE.search(n)
        if m:
            d1, m1, d2, m2 = int(m.group(1)), m.group(2), int(m.group(3)), int(m.group(4))
            s_, e_ = dt.date(y, int(m1) if m1 else m2, d1), dt.date(y, m2, d2)
            if e_ < s_:
                e_ = dt.date(y + 1, m2, d2)
            r.legacy_name, r.name, r.date, r.end = n, _clean(n[:m.start()] + n[m.end():]), s_, e_
            conv.append(dict(cal=r.cal, was=n, name=r.name, start=s_.isoformat(), end=e_.isoformat(), kind="range"))
            out.append(r); continue
        m = _OPEN_START.search(n)
        if m:
            base = (r.cal, norm(n[:m.start()]))
            r._open = (m, dt.date(y, int(m.group(2)), int(m.group(1))))
            starts[base] = r; out.append(r); continue
        m = _OPEN_END.search(n)
        if m:
            base = (r.cal, norm(n[:m.start()]))
            e_ = dt.date(y, int(m.group(2)), int(m.group(1)))
            st = starts.get(base)
            if st is not None:
                s_ = st._open[1]
                st.legacy_name = st.name + "  +  " + n
                st.name, st.date, st.end = _clean(n[:m.start()]), s_, e_
                conv.append(dict(cal=r.cal, was=st.legacy_name, name=st.name, start=s_.isoformat(), end=e_.isoformat(), kind="two records -> one"))
                continue                                   # the closing record is absorbed
            out.append(r); continue
        m = _SINGLE.search(n)
        if m:
            d_ = dt.date(y, int(m.group(2)), int(m.group(1)))
            if d_ != r.date:
                conf.append(dict(cal=r.cal, name=n, date_in_name=d_.isoformat(), date_field=r.date.isoformat()))
            r.legacy_name, r.name, r.date, r.show_date = n, _clean(n[:m.start()] + n[m.end():]), d_, True
            conv.append(dict(cal=r.cal, was=n, name=r.name, start=d_.isoformat(), end=None, kind="single"))
        out.append(r)
    return out, conv, conf

# ---------------------------------------------------------------- import
@dataclass
class ImportResult:
    year: int
    events: list
    report: dict


def import_season(year: int, sources: dict, specs: dict, first_id: int = 1, aliases: Optional[dict] = None, convert_dates: bool = True) -> ImportResult:
    """sources: {calendar key: path or open file} (any subset); specs: calendar specs, their order is the priority.
    aliases: confirmed same-event names, e.g. {"PO nadějí Prostějov": "Pohár nadějí Olomouc"} (applied before clustering)."""
    alias = {norm(k): norm(v) for k, v in (aliases or {}).items()}
    cals = [c for c in specs if c in sources]
    known_kinds = {k for sp in specs.values() for k in sp.kind_rules}
    unknown: dict = {}
    raws = {c: parse_file(c, sources[c]) for c in cals}
    report: dict = {"year": year, "files": {c: (v if isinstance(v, str) else getattr(v, "name", c)) for c, v in sources.items()}, "counts": {c: len(raws[c]) for c in cals}}
    converted, name_conf = [], []
    if convert_dates:
        for c in cals:
            raws[c], cv, cf = convert_dates_in_names(raws[c])
            converted += cv; name_conf += cf

    # 1. stale (wrong year) records are excluded and reported --------------------------------------
    stale, live = [], {c: [] for c in cals}
    for c in cals:
        for r in raws[c]:
            (live[c] if r.date.year == year else stale).append(r)

    # 2. cluster ---------------------------------------------------------------------------------
    clusters: list = []
    for c in cals:
        for r in live[c]:
            nn = norm(r.name); key = (alias.get(nn, nn), weekend_of(r.date))
            cands = [cl for cl in clusters if cl.key == key and (c not in cl.recs or any(k != c for k in cl.recs))]
            if cands:
                best = max(cands, key=lambda cl: _jacc(cl.cats(), r.cats))
                best.recs.setdefault(c, []).append(r)
            else:
                clusters.append(Cluster(key, {c: [r]}))

    # 3. events ------------------------------------------------------------------------------------
    events, report_over, day_conf, cat_diff, kind_conf = [], [], [], [], []
    ids = itertools.count(first_id)
    for cl in clusters:
        recs = cl.all()
        prim = recs[0]
        kinds = {}
        for r in recs:
            kinds[r.cal] = "PK" if r.origin == "NEP" else _kind_of(r.origin, specs[r.cal], known_kinds)
        kind = next(iter(kinds.values()))
        if "EJUCZ" in kinds.values() and kind == "EJU":
            kind = "EJUCZ"                               # more specific wins (EJU event held in CZ)
        if kind not in known_kinds and kind not in unknown:
            st = specs[prim.cal].style(kind)
            unknown[kind] = dict(key=kind[:20], label=st.label if st else kind, color=st.bg.lower() if st else "#cccccc", example=prim.short())
        tags = []
        for r in recs:
            for t in r.tags:
                if t != "?" and t not in tags:
                    tags.append(t)
        tentative = any(r.origin == "NEP" or "?" in r.tags for r in recs)
        ev = Event(id=next(ids), name=prim.name, date=prim.date, cats=tuple(cl.cats()), kind=kind,
                   tags=tuple(tags), status=TENTATIVE if tentative else CONFIRMED,
                   order=cals.index(prim.cal) * ORDER_STEP + prim.seq, group=prim.section,
                   end=max((r.end for r in recs if r.end), default=None), legacy_name=prim.legacy_name,
                   show_date=any(r.show_date for r in recs))
        for c_, rs_ in cl.recs.items():
            ev.order_by_cal[c_] = min(r.seq for r in rs_)
        events.append(ev)
        # report: day / category differences between calendars
        dates = {r.cal: r.date for r in recs}
        if len(set(dates.values())) > 1:
            day_conf.append(dict(event=ev.name, dates={k: v.isoformat() for k, v in dates.items()},
                                 same_weekend=len({weekend_of(d) for d in dates.values()}) == 1))
        per_cal_cats = {c: sorted({x for r in cl.recs[c] for x in r.cats}) for c in cl.recs}
        if len(cl.recs) > 1 and len({tuple(v) for v in per_cal_cats.values()}) > 1:
            cat_diff.append(dict(event=ev.name, date=ev.date.isoformat(), cats=per_cal_cats))
        origins = {c: sorted({r.origin for r in cl.recs[c]}) for c in cl.recs}
        # 4. placements = diff against the calendar's default ----------------------------------
        for c in cals:
            spec: CalendarSpec = specs[c]
            rule = spec.kind_rules.get(ev.kind)
            rel = spec.relevant_tags()
            desired = []
            for r in cl.recs.get(c, []):
                style = (rule.style if rule else None) if r.origin == "NEP" else r.origin
                if spec.style(style) is None and style in spec.kind_rules:       # the file names the type, the calendar colours it by another key
                    style = spec.kind_rules[style].style
                level = r.level if spec.has_levels() else None
                desired.append(ResolvedPart(r.cats, style, level, tuple(t for t in r.tags if t in rel), r.name))
            dflt = default_part(ev, spec)
            dflt_cmp = None if dflt is None else ResolvedPart(dflt.cats, dflt.style, dflt.level,
                                                              tuple(t for t in dflt.tags if t in rel), dflt.name)
            if _same(desired, dflt_cmp):
                continue
            if not desired:
                ev.placements[c] = [Part(visible=False)]
                report_over.append(dict(event=ev.name, date=ev.date.isoformat(), cal=c, what="hidden",
                                        detail=f"kind {ev.kind} would be shown by default, but the {c} file did not contain it"))
                continue
            parts, why = [], []
            for d in desired:
                p = Part()
                if tuple(d.cats) != tuple(ev.cats): p.cats = tuple(d.cats); why.append("cats")
                if d.style != (rule.style if rule else None): p.style = d.style; why.append(f"style {d.style}")
                if d.level != (rule.level if rule else None): p.level = d.level; why.append("level")
                if tuple(d.tags) != tuple(t for t in ev.tags if t in rel): p.tags = tuple(d.tags); why.append("tags")
                if d.name != ev.name: p.name = d.name; why.append("name")
                parts.append(p)
            if dflt is None:
                why.insert(0, f"kind {ev.kind} is hidden in {c} by default")
            if len(parts) > 1:
                why.append(f"{len(parts)} parts")
            ev.placements[c] = parts
            report_over.append(dict(event=ev.name, date=ev.date.isoformat(), cal=c, what="override", detail=", ".join(dict.fromkeys(why))))
        if len(set(sum(origins.values(), []))) > 1:
            kind_conf.append(dict(event=ev.name, date=ev.date.isoformat(), origins=origins, chosen_kind=ev.kind))

    # 5. suggestions / sanity -----------------------------------------------------------------------
    by_cal_only = lambda cl: set(cl.recs)
    possible = []
    for a, b in itertools.combinations(clusters, 2):
        if by_cal_only(a) & by_cal_only(b):
            continue
        if abs((a.key[1] - b.key[1]).days) > 7:
            continue
        j = _jacc(a.cats(), b.cats())
        sim = difflib.SequenceMatcher(None, a.key[0], b.key[0]).ratio()
        if j >= 0.5 and sim >= 0.5:
            ra, rb = a.all()[0], b.all()[0]
            keep, drop = (ra, rb) if cals.index(ra.cal) <= cals.index(rb.cal) else (rb, ra)
            possible.append(dict(a=ra.short() + f" ({ra.cal})", b=rb.short() + f" ({rb.cal})",
                                 name_similarity=round(sim, 2), cat_overlap=round(j, 2),
                                 alias={"from": drop.name, "to": keep.name}))

    stale_rep = []
    allnorm = [(r, norm(r.name)) for c in cals for r in live[c]]
    for r in stale:
        cands = []
        for o, on in allnorm:
            score = (3 if on == norm(r.name) else 0) + (2 if set(o.cats) == set(r.cats) else 0) \
                + (1 if difflib.SequenceMatcher(None, on, norm(r.name)).ratio() > 0.6 else 0)
            if score >= 3:
                cands.append((score, o))
        cands.sort(key=lambda t: -t[0])
        stale_rep.append(dict(cal=r.cal, record=r.short(), candidates=[o.short() + f" ({o.cal})" for _, o in cands[:3]]))

    missing_cal = {}
    for o in report_over:
        if o["what"] == "hidden":
            missing_cal.setdefault(o["cal"], []).append(f'{o["date"]} {o["event"]}')

    report.update(
        events=len(events), stale=stale_rep, merged_across_calendars=sum(1 for cl in clusters if len(cl.recs) > 1),
        day_conflicts=day_conf, category_differences=cat_diff, kind_conflicts=kind_conf,
        overrides=report_over, missing_in_calendar=missing_cal, possible_same=possible,
        dates_converted=converted, date_name_conflicts=name_conf, unknown_kinds=list(unknown.values()))
    return ImportResult(year, events, report)


def _kind_of(origin: str, spec: CalendarSpec, known: set) -> str:
    """A file's origin is a type, or a colour of its calendar that stands for one."""
    if origin in known:
        return origin
    return next((k for k, r in spec.kind_rules.items() if r.visible and r.style == origin), origin)


def _same(desired: list, dflt: Optional[ResolvedPart]) -> bool:
    if dflt is None:
        return not desired
    if len(desired) != 1:
        return False
    d = desired[0]
    return (sorted(d.cats), d.style, d.level, sorted(d.tags), d.name) == \
           (sorted(dflt.cats), dflt.style, dflt.level, sorted(dflt.tags), dflt.name)


def report_markdown(rep: dict) -> str:
    L = [f"# Import report - season {rep['year']}", ""]
    L.append("Records read: " + ", ".join(f"{c}: {n}" for c, n in rep["counts"].items()) +
             f". Events created: {rep['events']} ({rep['merged_across_calendars']} found in more than one calendar).")
    def sec(title, items, fmt):
        L.extend(["", f"## {title} ({len(items)})", ""])
        L.extend(fmt(i) for i in items) if items else L.append("_none_")
    sec("Stale records (wrong year, NOT imported)", rep["stale"],
        lambda s: f"- [{s['cal']}] {s['record']}" + (f"  -> maybe: {'; '.join(s['candidates'])}" if s["candidates"] else ""))
    sec("Unknown competition types (created with the import)", rep.get("unknown_kinds") or [], lambda u: f"- {u['key']}: {u['example']}")
    sec("Date differs between calendars", rep["day_conflicts"],
        lambda d: f"- {d['event']}: {d['dates']}" + ("  (same weekend, same row)" if d["same_weekend"] else "  (DIFFERENT weekend!)"))
    sec("Categories differ between calendars", rep["category_differences"], lambda d: f"- {d['date']} {d['event']}: {d['cats']}")
    sec("Origin/colour differs between calendars", rep["kind_conflicts"], lambda d: f"- {d['date']} {d['event']}: {d['origins']} -> kind {d['chosen_kind']}")
    L.extend(["", "## Present in another calendar's file but missing here (hidden by placement)", ""])
    if rep["missing_in_calendar"]:
        for cal, lst in rep["missing_in_calendar"].items():
            L.append(f"**{cal}** ({len(lst)}):")
            L.extend(f"- {x}" for x in lst)
            L.append("")
    else:
        L.append("_none_")
    sec("Possibly the same event under different names (NOT merged)", rep["possible_same"],
        lambda p: f"- {p['a']}  <->  {p['b']}  (names {p['name_similarity']}, categories {p['cat_overlap']})")
    sec("Date text moved from names into real dates", rep["dates_converted"],
        lambda s: f"- [{s['cal']}] {s['was']}  ->  \"{s['name']}\" {s['start']}" + (f" .. {s['end']}" if s["end"] else ""))
    sec("Name date differs from the date field (name wins)", rep["date_name_conflicts"],
        lambda s: f"- [{s['cal']}] {s['name']}: name says {s['date_in_name']}, date field says {s['date_field']}")
    sec("Placement overrides created", rep["overrides"], lambda o: f"- {o['cal']}: {o['date']} {o['event']} - {o['what']}: {o['detail']}")
    return "\n".join(L) + "\n"
