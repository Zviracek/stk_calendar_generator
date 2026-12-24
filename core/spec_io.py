"""CalendarSpec <-> plain dict (stored as JSON in the database)."""
from __future__ import annotations
from dataclasses import asdict
from .model import CalendarSpec, Column, KindRule, Style, TagStyle


def spec_to_dict(spec: CalendarSpec) -> dict:
    return {
        "columns": [asdict(c) | {"cats": list(c.cats)} for c in spec.columns],
        "month_names": {str(k): v for k, v in spec.month_names.items()},
        "styles": [asdict(s) for s in spec.styles],
        "tentative_key": spec.tentative_key,
        "kind_rules": {k: asdict(v) for k, v in spec.kind_rules.items()},
        "tag_styles": [asdict(t) | {"scope_cats": list(t.scope_cats)} for t in spec.tag_styles],
        "notes": list(spec.notes),
        "column_width": spec.column_width,
        "corner_date": spec.corner_date,
        "merge_adjacent": spec.merge_adjacent,
        "legend_per_row": spec.legend_per_row,
    }


def spec_from_dict(key: str, title: str, d: dict) -> CalendarSpec:
    return CalendarSpec(
        key=key, title=title,
        columns=[Column(**(c | {"cats": tuple(c["cats"])})) for c in d["columns"]],
        month_names={int(k): v for k, v in d["month_names"].items()},
        styles=[Style(**s) for s in d["styles"]],
        tentative_key=d["tentative_key"],
        kind_rules={k: KindRule(**v) for k, v in d["kind_rules"].items()},
        tag_styles=[TagStyle(**(t | {"scope_cats": tuple(t["scope_cats"])})) for t in d["tag_styles"]],
        notes=list(d.get("notes", [])), column_width=d.get("column_width", 54),
        corner_date=d.get("corner_date", "auto"), merge_adjacent=d.get("merge_adjacent", False),
        legend_per_row=d.get("legend_per_row", 6))
