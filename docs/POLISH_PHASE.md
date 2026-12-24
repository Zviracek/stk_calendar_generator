# Notes for the polish phase (decide later)

## 1. ČSJU calendar layout  (user: "it should be a replacement for something existing - keep our ways for now")
Status: **kept as the prototype**: every category has a `CSJU` and an `IJF/EJU` sub-column (18 columns), `level` stays
in the model (domestic/european) and in the kind rules.
My earlier suggestion, parked for later: drop the sub-columns and use colour alone for the level
(EJU / EJUCZ / KATB / KATC / SPOL already have their own colours). Arguments: half the width, mostly empty EJU
columns, wider cells = fewer overflows, and the U14/U16 shared column (which causes the stacked duplicate chip, see 2).
What is needed to decide: **a sample of the existing document the ČSJU calendar is meant to replace**
(layout, which columns, how nominations from abroad are shown). Switching is cheap: the columns are data
(`core/presets.py`), no renderer code depends on the sub-columns.

## 2. Duplicate chip in shared columns (Appendix A item 5)  - kept as legacy
An event listing both MU14 and MU16 prints twice in the shared ČSJU column (see ČP Ostrava in the ČSJU preview).
Plan: side-by-side before/after preview, then decide (de-duplicate = one chip).

## 3. Real date ranges instead of dates in names - DONE in Phase 1a
Importer moves date text out of names (11 names, `import_report_2026.md`); events carry `date` + `end`; the full range is printed in the cell corner on every weekend the event touches, in every calendar.

## 4. Smaller items
- Legend: all styles (legacy) vs only styles used on the page (option).
- Notes/footer on the first page (legacy: pages 2+ only, Appendix A item 10).
- Corner date is 4.6 pt (3.8 in stacked cells), placed collision-free (nudges a 2-line name up by <=2.7 pt, else hides it + warning `corner_hidden`): check on paper. Same for the overflow heuristic (`layout.py`).
- Order inside a stacked cell is the file order per calendar (stored as `order_by_cal`); optional: by date.
- `many_in_cell` is a per-cell warning now (legacy warned per weekend, too broad).
- Read-only share link for calendar versions (requested; Phase 4 in the plan).

## 5. Known limits of Phase 2 (decide later)
- Rollover: dates typed in the wizard are authoritative. A follower series (EXL "same as" I. L) is computed from the anchor's
  *proposed* date; if you then change the anchor's date by hand, the follower is not recomputed until the anchor exists in the new season
  (then "Převzít další soutěže" proposes it from the real date).
- Rollover default: every offered row is ticked. Federation series come as "bez termínu" placeholders (empty date).
- "Už se nekoná" deactivates the whole series (all its yearly occurrences); reactivate on the Série page.
- Series cannot be merged / split in the UI yet (renames across seasons are matched automatically; `EC Prague` -> `EO Prague` was).
- Event form edits whole-event settings and a simple per-calendar choice (default / hide / show in style). Per-calendar custom parts
  (own categories, several parts, own label) are kept untouched ("vlastní nastavení") and edited in the Phase 3 grid editor.
- Undo works while the object is unchanged since; later edits must be undone first (the message says which).
- Import with "replace" deletes the season's events; their change-log entries can then no longer be undone.

## 6. Known limits of the Phase 3 editor (decide later)
- Touch: dragging uses pointer events (should work on tablets) but is untested on touch hardware; the chip x / + buttons appear on mouse hover only,
  so on a tablet use the side panel (category chips, date, level selects) instead.
- Per-calendar custom parts: the panel can switch ČSJU/IJF-EJU level and reset a calendar to its default; a custom label or several custom parts per
  calendar are shown ("vlastní") and preserved but edited only on the full event form / import.
- Chip x and + act on the categories of the column under the chip; in a shared column (e.g. U10/U8, MU16/MU14 in ČSJU) both are affected.
- Undo/redo is one stack for the whole app (the change log): Ctrl+Z also undoes an edit made on the full form or the planning page.
- The browser tests (`e2e/`) are not part of `pytest`/Docker; they need Node and a Chromium.
- The grid `zoom` setting uses the CSS `zoom` property (Chrome, Edge, Safari, Firefox 126+).
