"""Commented sample YAML for the import page, made from the calendar's own settings, so it always imports as it is."""
from __future__ import annotations

import datetime as dt

import yaml

from .layout import weekend_of
from .model import EUROPEAN, CalendarSpec


def sample_yaml(spec: CalendarSpec, kinds: dict, year: int) -> str:
    """kinds: {key: label}. One example per type the calendar shows, plus a tentative and a several-day event."""
    levels = spec.has_levels()
    shown = {k: r for k, r in spec.kind_rules.items() if r.visible and k in kinds} or {k: None for k in list(kinds)[:1]}
    cats = list(dict.fromkeys(c for col in spec.columns for c in col.cats))
    tags = [t.tag for t in spec.tag_styles]
    first = weekend_of(dt.date(year, 1, 12))

    def rec(week: int, name: str, kind: str, tags_=(), friday: bool = False) -> str:
        rule = shown[kind]
        level = rule.level if rule else None
        own = [c for col in spec.columns if col.level in (None, level) for c in col.cats if c != "ost"] or cats
        pick = list(dict.fromkeys(own))[(week // 4) % max(1, len(set(own)) - 1):][:2]
        day = first + dt.timedelta(weeks=week, days=-1 if friday else 0)
        row = [day.isoformat(), name, pick, kind] + (["EJU" if level == EUROPEAN else "CSJU"] if levels else []) + [list(tags_)]
        return "    - " + yaml.safe_dump(row, default_flow_style=True, allow_unicode=True, width=10 ** 6).strip()

    keys = list(shown)
    fri = first + dt.timedelta(weeks=6, days=-1)
    end = fri + dt.timedelta(days=2)
    span = f"({fri.day}. {fri.month}. - {end.day}. {end.month}.)"
    fields = "[datum, název, [kategorie], druh, " + ("EJU nebo CSJU, " if levels else "") + "[štítky]]"
    lines = [
        f"# Ukázka importu: {spec.title}, sezóna {year}",
        "# Soubor jde rovnou naimportovat. Příklady přepište svými soutěžemi a uložte v kódování UTF-8.",
        "#",
        f"# Jedna soutěž = jeden řádek:  - {fields}",
        "#   datum      RRRR-MM-DD, rok musí odpovídat importované sezóně",
        "#   název      v apostrofech; <br/> v názvu = nový řádek v buňce",
        f"#   kategorie  {', '.join(cats)}",
        "#   druh       " + "\n#              ".join(f"{k} = {kinds[k]}" for k in keys),
    ]
    if levels:
        lines.append("#   EJU/CSJU   do kterého sloupce soutěž patří (IJF/EJU, nebo domácí ČSJU)")
    lines += [
        "#   štítky     " + (", ".join(tags) + ", " if tags else "") + "'?' = nepotvrzený termín (šedě); žádný štítek = []",
        "#",
        "# Vícedenní akce: napište rozsah do názvu, např. 'Soustředění (6. - 8. 2.)'. Import z něj udělá datum od-do.",
        "# Oddíly (ukazka_...) slouží jen vám pro přehled, jejich jména si zvolte libovolně.",
        "", "competitions:", "  ukazka_druhy:"]
    lines += [rec(i, f"Ukázka: {kinds[k]}", k, tags[:1] if i == 0 else ()) for i, k in enumerate(keys)]
    lines += ["", "  ukazka_nepotvrzeny_termin:", rec(len(keys) + 1, "Ukázka: termín se ještě potvrdí", keys[0], ["?"]),
              "", "  ukazka_vicedenni_akce:", rec(6, f"Ukázka: soustředění {span}", keys[0], friday=True), ""]
    return "\n".join(lines)
