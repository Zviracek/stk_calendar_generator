# Judo calendar: remaining changes

Status: release **1.3.0**. Items marked **Done in 1.3.0** are finished; the rest is not started.
Nothing is a commitment: pick what you want and in what order.

---

## 1. Phase 4 from the plan (not built yet)

### 1.1 Settings screens: **Done in 1.3.0**
Tab Nastavení. The preview shows light and dark; only the PDF colours are editable (dark ones are derived). Also own calendars and own types.

Original note:
Today columns, styles, legends, notes, tag styles and kind rules come from the YAML files in `legacy_data/config/`.
They are copied into the database **once**, on the first start. Editing the YAML afterwards changes nothing.
So until this screen exists, a change to a colour, a column or a footer note means a code change and a new release.
- Edit per calendar: columns (order, labels, categories, ČSJU sub-columns), styles (colours, bold, red, shrink), legend entries, footer notes, tag styles (Body, Open, ?).
- Edit which event kinds each calendar shows and which column a kind lands in (kind rules).
- Preview before saving; saving should be undoable like other changes.
- Dark-mode colours for the on-screen grid are set separately from the PDF colours. The screen should show both.

### 1.2 Automatic change summary between saved versions: **Done in 1.3.0**

Original note:
A saved version stores the PDF, the HTML and counts, but **not a copy of the events**, so there is nothing to compare against yet.
- Add an event snapshot to each version, then write the summary on save ("ČP Praha moved 1. 2. to 8. 2.", "3 added, 2 removed").
- Versions saved before this change get no summary (only a note that there is nothing to compare).
- Show the summary on the version list and on the read-only share page.

### 1.3 Optional link to the RL generator
Nothing started. The plan wants one app, one database, one login, with the `Body` tag marking events that count for the RL.
Needs your decision first: do you still want this, and what should the RL generator take from the calendar?

---

## 2. Decisions I am waiting for

| # | Topic | What I need from you |
|---|---|---|
| 1 | ČSJU layout | A sample of the existing document it replaces. Until then it stays as the prototype (domestic and IJF/EJU sub-columns). The alternative is to drop sub-columns and use colour for the level. Switching is cheap because the columns are data. |
| 2 | Duplicate chip in shared columns (Appendix A item 5) | Say when you want the before/after preview. Example: an event listing both MU14 and MU16 prints twice in the shared ČSJU column. |
| 3 | JCPL | Review by someone else (parents and club wall are the audience). Collect their comments, then I apply them. |
| 4 | Rollover defaults | Should federation series start unticked? Show last year's weekday next to the proposed date? |
| 5 | Imported or typed dates | Can any new dates be imported (ČSJU PDF, association emails), or are they always typed? |
| 6 | School holidays | Region-specific. Keep as a manual yearly list in KSJu PK only? |
| 7 | Footer notes | Show on page 1 too? Today they are on later pages only (Appendix A item 10, which you chose to keep). |
| 8 | Legend | Show all styles (as now) or only the ones used on the page? |
| 9 | Language | Czech only, or Czech plus English? |
| 10 | Extra kinds | Do you need `SPOL`, `KATB`, `KATC`? They exist in the ČSJU config but no data uses them. |
| 11 | Import formats | CSV or Excel import? (A sample YAML for each calendar is on the import page since 1.3.0.) |

---

## 3. Not verified (needs a real test by you or on your server)

- **Docker.** I never built the image or ran `docker compose`. I ran the same startup steps in a virtualenv against a real Postgres. If you deployed it, your run is the better test. Please send me any error.
- **Printing.** The 4.6 pt corner date and the "text does not fit" warnings have not been checked on paper. Print one page of each calendar at 100 % and look at the corner dates.
- **Touch devices.** The editor was not tested on a tablet. The `×` and `+` chip buttons only appear on mouse hover; on a tablet use the side panel.
- **Real 2027 run.** I do not know how it went. Anything that got in your way belongs on this list.

---

## 4. Known small gaps

| Gap | Today | Possible fix |
|---|---|---|
| Users | Created from the command line only | A user page for admins (add, reset password, role) |
| Backups | A script you schedule yourself | Documented cron entry or a backup button |
| Series: **done in 1.3.0** | Cannot be merged or split in the app (renames across seasons are matched automatically) | Merge and split on the Série page |
| Rollover follower dates: **done in 1.3.0** | A follower series (EXL "same as" I. L) uses the anchor's proposed date. If you change the anchor by hand, the follower is not recomputed until the anchor exists in the new season | Recompute in the wizard |
| "Už se nekoná": **done in 1.3.0** | Deactivates the whole series, all years | Offer "only this season" |
| Per-calendar custom parts | Shown as "vlastní" and kept, but editable only on the full form or import | Edit in the side panel |
| Shared columns | `×` and `+` on a chip act on both categories of a shared column (U10/U8, MU16/MU14 in ČSJU) | Ask which one |
| Undo and redo | One stack for the whole app. Ctrl+Z also undoes an edit made on the full form | Per-user or per-page stack |
| Undo after import with "replace": **done in 1.3.0** | The season's events are deleted, so their log entries cannot be undone | Warn before replace, or keep a restore point |
| Browser tests | `e2e/` needs Node and Chromium and is not part of `pytest` or Docker | Add a CI step |
| Zoom | Uses the CSS `zoom` property (Chrome, Edge, Safari, Firefox 126+) | Fallback for older browsers |
| Stacking order in a cell | File order per calendar | Option: order by date |
| `many_in_cell` warning | Per cell (legacy warned per weekend) | None needed unless you want the old behaviour |

---

## 5. Suggested order

1. Print-check one page of each calendar and send back anything wrong (section 3). Cheap, and it can change the corner-date size.
2. Small gaps in the order you hit them in real use.
3. ČSJU layout, item 5 preview and JCPL review as soon as you have the sample document and a second opinion.
4. RL link (1.3) last, only if you still want it.

Detail on the polish items is in `docs/POLISH_PHASE.md` inside the zip, and the decision history in `Decisions_and_plan_amendments.md`.
