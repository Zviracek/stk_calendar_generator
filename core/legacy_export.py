"""Export one calendar/season back to the legacy YAML format (fallback: the old Tk tool keeps working)."""
from __future__ import annotations
import yaml
from .model import CalendarSpec, TENTATIVE, CANCELLED, EUROPEAN, effective_parts


def export_legacy_yaml(spec: CalendarSpec, events: list, year: int) -> str:
    sections: dict = {}
    for ev in sorted(events, key=lambda e: (e.order_by_cal.get(spec.key, 10**6 + e.order), e.id)):
        if ev.status == CANCELLED or ev.date is None or ev.date.year != year:
            continue
        for p in effective_parts(ev, spec):
            origin = "NEP" if (ev.status == TENTATIVE and spec.key == "ksju") else p.style
            name = p.name
            if ev.legacy_name and p.name == ev.name and not ev.end:
                name = ev.legacy_name
            elif ev.end and ev.end != ev.date and p.name == ev.name:
                a, b = ev.date, ev.end
                name = f"{p.name} ({a.day}. {a.month}. - {b.day}. {b.month}.)"
            rec = [ev.date.isoformat(), name, list(p.cats), origin]
            if spec.has_levels():
                rec.append("EJU" if p.level == EUROPEAN else "CSJU")
            rec.append(list(p.tags))
            sections.setdefault(ev.kind.lower() + "_comps", []).append(rec)
    lines = ["competitions:"]
    for sec, recs in sections.items():
        lines.append(f"  {sec}:")
        for rec in recs:
            lines.append("    - " + yaml.safe_dump(rec, default_flow_style=True, allow_unicode=True, width=10 ** 6).strip())
        lines.append("")
    return "\n".join(lines)
