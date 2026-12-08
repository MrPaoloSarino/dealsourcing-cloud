---
name: deal-screen-design
description: Use before designing, restyling or adding any UI to the Deal Screen (docs/app.html) — new panels, tabs, buttons, dialogs, tables, cards, filters, empty states or copy. Keeps every change inside the "Private Equity Origination Desk" look.
---

# Deal Screen design

The Deal Screen already has a finished identity: the **Private Equity Origination Desk**. Your job is
to **extend it, not reinvent it**. A new part is good when the user can't tell it was added later.
The exact tokens and reusable pieces are in `AGENTS.md` (section 2). Read that first. This skill is
*how* to design with them.

## Who it's for and what it's for

- **User:** one M&A / PE analyst sourcing small and lower-middle-market businesses for several buy-side
  clients. Expert, busy, works on a laptop and sometimes a phone.
- **Job of the screen:** scan thousands of listings fast, judge each against a client's buy-box and SBA
  numbers, and record a decision (Accept / Axe / pipeline stage).
- **Feel:** a private bank's deal desk. Calm, precise, dense, trustworthy. Ivory paper, racing green,
  a touch of gold, serif for headings and big numbers. Never playful, never "startup SaaS".

## Process: plan, check, build, look, cut

1. **Plan in a few lines before coding.** What the user needs to do here; what data appears; where it
   sits on the existing layout (masthead / mandates ribbon / filter bar / table / side panel / tabs);
   which existing pieces from `AGENTS.md` 2.4 you'll reuse. Sketch it in ASCII if the layout is new.
2. **Check the plan against the screen.** For every visual choice ask: "Does something on the screen
   already do this?" If yes, use that exact class. Only design something new when nothing fits, and
   then build it from the CSS variables and sizes in `AGENTS.md`.
3. **Build** inside `docs/app.html` (CSS in the `<style>` block next to related rules, JS in the script).
   Keep selector specificity low and local, so you don't override existing rules by accident.
4. **Look at it.** Serve `docs/`, open `app.html`, take screenshots at full width, ~1000px and ~390px.
   Compare side by side with the neighbouring parts of the screen. Fix anything that looks louder,
   rounder, bigger, more colourful or more spaced-out than its neighbours.
5. **Cut one thing.** Before finishing, remove one decoration, label, border or line of copy that isn't
   doing a job.

## Design rules of thumb for this screen

- **Density is a feature.** Analysts compare rows; keep controls 28–32px high, text 12–13px,
  tight but even spacing. Don't add big hero areas, large cards or roomy padding.
- **Colour carries meaning only.** Green = good / selected / go, gold = caution / locked,
  rust = risk / axed / delete. Everything else is ink, muted grey-green and lines. If a new colour
  seems needed, the meaning is probably already covered by one of these.
- **Numbers are the hero.** Big figures in the serif, right-aligned columns, tabular digits, clear
  units ($350K, 2.7×). Missing values show as a faint em dash, never 0.
- **Structure must mean something.** Borders, dividers and small uppercase labels are already used for
  table headers and side-panel box titles. Don't add extra eyebrow labels, numbered markers or
  dividers where there's no real grouping or sequence.
- **Boldness in one place.** If a new feature has a memorable element (for example a gauge or a KPI),
  make that one thing stand out and keep everything around it quiet.
- **Avoid generic AI-UI habits:** no gradients, no soft drop shadows under cards, no rounded "SaaS card
  grid" for everything, no emoji icons, no "→" on buttons, no bright accent colours, no new fonts.
- **Motion only answers an action** (open a panel, confirm a save). Short (.12–.16s), and off under
  `prefers-reduced-motion`. No entrance animations.
- **Quality floor, always:** works at desktop, 1120px and 820px breakpoints and on a phone; keyboard
  focus visible; existing shortcuts (/, J/K, A/S, X, O, Esc, 1/2/3) still work; colour contrast readable.

## Words on the screen

- Write for the analyst, in their vocabulary: listing, asking, cash flow, multiple, buy-box, client,
  inquiry, NDA, LOI, pipeline. Not system words (JSON, sync job, key, row ID).
- Buttons say exactly what happens: "Export CSV", "Save buy-box", "Accept for Client A". The toast after it
  uses the same verb: "Saved buy-box", not "Success!".
- Sentence case, plain verbs, no exclamation marks, no filler, no marketing tone.
- Errors say what went wrong and what to do: "Couldn't reach the cloud. Your change is saved on this
  browser and will sync when you sign in again." Empty states invite the next action:
  "No listings match these filters. Clear a filter to see more."

## Done means

- Uses only the CSS variables and existing pieces from `AGENTS.md`, or new CSS built strictly from them.
- No console errors; screenshots at three widths look like they belong to the same product.
- Nothing that already worked broke (sorting, filters, buy-boxes, Accept/Axe, side panel, Pipeline tab).
- No client names, buy-box details or private data added to this public repo.
