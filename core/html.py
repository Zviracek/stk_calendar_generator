"""render_html(grid) - the on-screen twin of the PDF. Draws the same Grid structure.

Styling is namespaced under `.calwrap` and driven by tokens (--g-*) so it is readable in light AND dark mode:
the grid is never styled by the surrounding page (that is what made it invisible in dark mode before).
Every row / cell / chip carries data-* attributes: that is the contract the in-browser editor relies on.
"""
from __future__ import annotations

import html as _h
from .layout import Grid

PT = 1.3333   # pt -> css px


def _name(t: str) -> str:
    return _h.escape(t).replace("&lt;br/&gt;", "<br>")


def render_table(grid: Grid, editable: bool = False) -> str:
    spec, hr = grid.spec, grid.spec.header_rows
    o = [f'<table class="cal{" editable" if editable else ""}" data-cal="{spec.key}" data-year="{grid.year}">',
         "<colgroup><col style='width:%.1fpx'><col style='width:%.1fpx'><col style='width:%.1fpx'>" % (15 * PT, 15 * PT, 15 * PT)]
    o += ["<col style='width:%.1fpx'>" % (spec.column_width * PT)] * (spec.ncols - 3)
    o.append("</colgroup><thead>")
    for r in range(hr):
        o.append("<tr>")
        if r == 0:
            o.append(f'<th class="date" colspan="3" rowspan="{hr}">Datum</th>')
        for c in spec.columns:
            if c.covered and r == 0:
                continue
            sep = " sep" if c.sep_before else ""
            tint = f" {c.tint}" if c.tint else ""
            if r == 0:
                txt = _h.escape(grid.header[0][c.pos]).replace("\n", "<br>")
                o.append(f'<th class="h{sep}{tint}" colspan="{c.colspan}" rowspan="{c.rowspan}">{txt}</th>')
            elif c.rowspan == 1:
                o.append(f'<th class="sub{sep}">{_h.escape(c.subheader)}</th>')
        o.append("</tr>")
    o.append("</thead><tbody>")
    blocks = {a: (b - a + 1, m) for a, b, m in grid.month_blocks()}
    ends = {b for a, b, m in grid.month_blocks()}
    for i, row in enumerate(grid.rows):
        o.append(f'<tr data-sat="{row.sat.isoformat()}" class="{"mend" if i in ends else ""}">')
        if i in blocks:
            n, m = blocks[i]
            o.append(f'<td class="month" rowspan="{n}"><span>{_h.escape(spec.month_names[m])}</span></td>')
        o.append(f'<td class="d">{row.sat.day}</td><td class="d sun">{row.sun.day}</td>')
        for c in spec.columns:
            if c.pos in row.covered:
                continue
            chips = row.cells.get(c.pos)
            sep = " sep" if c.sep_before else ""
            attrs = f'data-pos="{c.pos}" data-cat="{c.cats[0]}" data-cats="{",".join(c.cats)}"' + (f' data-level="{c.level}"' if c.level else "")
            if not chips:
                o.append(f'<td class="e{sep}" {attrs}></td>')
                continue
            span = chips[0].colspan
            covered = [x for x in spec.columns if c.pos <= x.pos < c.pos + span]
            colcats = ",".join(dict.fromkeys(k for x in covered for k in x.cats))
            inner = []
            for ch in chips:
                ctl = ""
                if editable:
                    ctl = ('<button type="button" class="x" data-act="rm" tabindex="-1" aria-label="Odebrat kategorii" title="Odebrat kategorii">×</button>'
                           '<button type="button" class="pl" data-act="addl" tabindex="-1" aria-label="Přidat kategorii vlevo" title="Přidat sousední kategorii vlevo">+</button>'
                           '<button type="button" class="pr" data-act="addr" tabindex="-1" aria-label="Přidat kategorii vpravo" title="Přidat sousední kategorii vpravo">+</button>')
                corner = (f'<i class="corner {ch.corner_pos}" style="font-size:{(4.6 if len(chips) == 1 else 3.8) * PT:.1f}px">{_h.escape(ch.corner)}</i>'
                          if ch.corner else "")
                shift = f' style="transform:translateY({-ch.shift * PT:.1f}px)"' if ch.shift else ""
                inner.append(
                    f'<div class="ev{" tent" if ch.tentative else ""}" data-ev="{ch.event_id}" data-part="{ch.key[1]}" data-colcats="{colcats}" '
                    f'style="background:{ch.bg};color:{ch.fg};font-size:{ch.size * PT:.1f}px;{"font-weight:700;" if ch.bold else ""}height:{100 / len(chips):.1f}%">'
                    f'<span class="t"{shift}>{_name(ch.text)}</span>{corner}{ctl}</div>')
            o.append(f'<td class="c{sep}" colspan="{span}" {attrs}><div class="stack">{"".join(inner)}</div></td>')
        o.append("</tr>")
    o.append("</tbody></table>")
    return "".join(o)


def render_pending(grid: Grid) -> str:
    if not grid.pending:
        return ""
    return '<div class="pending">Termín bude upřesněn: ' + ", ".join(_h.escape(n) for n in grid.pending) + ".</div>"


def render_legend(grid: Grid) -> str:
    spec = grid.spec
    items = [s for s in spec.styles if not (s.key == spec.tentative_key and not grid.uses_tentative)]
    return '<div class="legend">' + "".join(
        f'<span><b style="background:{s.bg}"></b>{_h.escape(s.label)}</span>' for s in items) + "</div>"


# --------------------------------------------------------------------------- stylesheet
_LIGHT = ("--g-ink:#111;--g-cell:#fff;--g-line:#8a8a8a;--g-thick:#6c6c6c;--g-blue:#f0f8ff;--g-pink:#ffe4e1;--g-sun:#f3f3f3;"
          "--g-head:#fff;--g-hover:rgba(30,80,200,.14);--g-sel:#1a56db;color-scheme:light")
_DARK = ("--g-ink:#eceff8;--g-cell:#161c32;--g-line:#5d6890;--g-thick:#98a3cc;--g-blue:#24395f;--g-pink:#4d3150;--g-sun:#1c2440;"
         "--g-head:#161c32;--g-hover:rgba(120,160,255,.22);--g-sel:#7aa2ff;color-scheme:dark")

CSS = f"""
.calwrap{{{_LIGHT}}}
@media (prefers-color-scheme:dark){{:root:not([data-theme=light]) .calwrap{{{_DARK}}}}}
:root[data-theme=dark] .calwrap{{{_DARK}}}
:root .calwrap.force-light.force-light{{{_LIGHT}}}
:root .calwrap.force-dark.force-dark{{{_DARK}}}
@media print{{.calwrap{{{_LIGHT}}}}}
.calwrap{{color:var(--g-ink);font-family:'Roboto Condensed','Arial Narrow',Arial,sans-serif}}
.calwrap h1{{font-size:14px;font-weight:600;margin:0 0 8px}}
table.cal{{border-collapse:collapse;table-layout:fixed;border:2px solid var(--g-thick);font-size:8px;background:var(--g-cell);color:var(--g-ink);margin:0 auto}}
.cal th,.cal td{{border:.5px solid var(--g-line);padding:0;text-align:center;color:var(--g-ink)}}
.cal th{{background:var(--g-head)}}
.cal th.h{{font-size:9px;font-weight:700;line-height:1.15;padding:3px 2px}}
.cal th.h.blue{{background:var(--g-blue)}}.cal th.h.pink{{background:var(--g-pink)}}
.cal th.sub{{font-size:8px;font-weight:400;height:20px}}
.cal th.date{{font-size:9px}}
.cal .sep{{border-left:1.5px solid var(--g-thick)}}
.cal tr.mend td,.cal tr.mend th{{border-bottom:1.5px solid var(--g-thick)}}
.cal td.d{{height:24.6px;font-size:8px;width:20px;background:var(--g-cell)}}
.cal td.sun{{background:var(--g-sun)}}
.cal td.month{{background:var(--g-cell);width:20px}}
.cal td.month span{{display:block;writing-mode:vertical-rl;transform:rotate(180deg);font-weight:700;font-size:8px;margin:auto}}
.cal td.c,.cal td.e{{height:24.6px;background:var(--g-cell);position:relative}}
.cal .stack{{display:flex;flex-direction:column;height:24.6px}}
.cal .ev{{display:flex;align-items:center;justify-content:center;line-height:1;overflow:hidden;position:relative;border-top:.5px solid #888;box-sizing:border-box;padding:0 2px;color:#000}}
.cal .ev:first-child{{border-top:0}}
.cal .ev .t{{pointer-events:none}}
.cal .ev .corner{{position:absolute;right:2px;font-style:normal;opacity:.8;line-height:1;white-space:nowrap;pointer-events:none}}
.cal .ev .corner.bottom{{bottom:1px}}.cal .ev .corner.top{{top:1px}}
.calwrap .legend{{display:flex;flex-wrap:wrap;gap:6px 18px;margin-top:10px;font-size:11px;color:var(--g-ink)}}
.calwrap .legend b{{display:inline-block;width:10px;height:10px;border:.5px solid var(--g-ink);margin-right:5px;vertical-align:-1px}}
.calwrap .notes{{margin-top:8px;font-size:10px}}
.calwrap .pending{{margin-top:8px;font-size:11px;color:var(--g-ink)}}

/* editor affordances (only while .calwrap has .editing) */
.calwrap.editing .cal td.e{{cursor:cell}}
.calwrap.editing .cal td.e:hover,.calwrap.editing .cal td.e.sel{{background:var(--g-hover)}}
.calwrap.editing .cal .ev{{cursor:grab;touch-action:none;user-select:none;-webkit-user-select:none}}
.calwrap.editing .cal .ev.selected{{outline:2px solid var(--g-sel);outline-offset:-2px;z-index:2}}
.calwrap.editing .cal .ev.dragging{{opacity:.35}}
.calwrap.editing .cal tr.droprow td{{box-shadow:inset 0 -3px 0 var(--g-sel)}}
.calwrap.editing .cal td.dropcell{{background:var(--g-hover)}}
.cal .ev .x,.cal .ev .pl,.cal .ev .pr{{display:none;position:absolute;height:12px;min-width:12px;padding:0 2px;border:0;border-radius:2px;
  background:rgba(0,0,0,.72);color:#fff;font:700 10px/12px sans-serif;cursor:pointer;z-index:3}}
.cal .ev .x{{right:1px;top:1px}}.cal .ev .pl{{left:1px;bottom:1px}}.cal .ev .pr{{right:1px;bottom:1px}}
.calwrap.editing .cal .ev:hover .x,.calwrap.editing .cal .ev:hover .pl,.calwrap.editing .cal .ev:hover .pr{{display:block}}
@media print{{.wrap{{padding:0}}}}
"""


def render_html(grid: Grid, version: str = "", date_str: str = "", full_page: bool = True,
                extra_css: str = "", header_extra: str = "", noindex: bool = False) -> str:
    notes = "".join(f'<div style="color:{n.get("color","#000")}">{_h.escape(n.get("text",""))}</div>' for n in grid.spec.notes)
    body = (f'<div class="wrap calwrap"><h1>{_h.escape(grid.spec.title)} {_h.escape(version)} <span style="float:right;font-weight:400">{_h.escape(date_str)}{header_extra}</span></h1>'
            f'{render_table(grid)}{render_pending(grid)}{render_legend(grid)}<div class="notes">{notes}</div></div>')
    if not full_page:
        return f"<style>{CSS}</style>{body}"
    robots = '<meta name="robots" content="noindex">' if noindex else ""
    return (f'<!doctype html><html lang="cs"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'{robots}<title>{_h.escape(grid.spec.title)} {grid.year}</title>'
            f'<style>{extra_css}body{{margin:0;background:#fff}}@media (prefers-color-scheme:dark){{body{{background:#10142a}}}}.wrap{{padding:12px;overflow-x:auto}}{CSS}</style></head><body>{body}</body></html>')
