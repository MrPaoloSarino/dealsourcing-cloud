# Rules for AI agents working on this repo (Antigravity, Claude, Cursor, etc.)

Read this whole file before you change anything. `MASTERFILE.md` has the full project context.

## 0. Before you start

- Run `git pull` first. Bots push data to `main` every few hours, and other agents push code.
  Editing an old copy causes conflicts and can undo newer work.
- This repository is **PUBLIC**. Never add client names, buy-box criteria, inquiry data, emails,
  passwords, API secrets or anything from the user's private database.
- Never edit `docs/data/*.json` by hand. The scrapers' bot writes those files.

## 1. Where things live

- **The whole deal screen is one file: `docs/app.html`** (HTML + CSS + JavaScript, no build step).
  Add new styles to the existing `<style>` block and new code to the existing `<script>`.
- **Do not** add frameworks or libraries (no React, Vue, Tailwind, Bootstrap, jQuery, chart libraries,
  icon packs), new CSS/JS files, or a build step.
- `docs/index.html` is only a loader. Don't put features in it.
- Sources are listed once, in the `SOURCES` array in `app.html`. Don't rename existing `key` values
  (`bfs`, `tupelo`, `baton`, `fcbb`, `sunbelt`, `bizben`, `link`, `vaid`, `ibex`, `synergy`, `viking`, `dealledger`): saved decisions and inquiries depend on them.
- Don't rename existing `localStorage` keys (`dealscreen-*`, `bfs-filters`): users would lose their data.

## 2. The theme: "Private Equity Origination Desk"

The look is a calm, serious finance terminal: ivory paper, racing-green and gold accents, a serif
for headings and big numbers, and small, dense, tidy controls. **Every new piece of UI must look like
it was always there.**

### 2.1 Colours: use the CSS variables only

Never type a new hex/rgb colour. Use `var(--name)` from `:root`:

| Variable | Use it for |
|---|---|
| `--pe` `#0B3D2E` | Brand racing green: masthead, primary buttons, active/selected states, links, "good" numbers |
| `--pe-2` `#135641` | Hover on green things |
| `--pe-3` `#082B20` | Darkest green (toast background) |
| `--pe-soft` `#E2EFE8` / `--pe-tint` `#F2F7F4` | Light green fills: accepted tags, table header, hover rows |
| `--gold` `#A87A14` | "Caution / middle" numbers, locked items |
| `--gold-bright` `#E4C162` | Masthead underline and the one gold call-to-action in the masthead |
| `--gold-soft` `#F8EED6` | Light gold fills |
| `--rust` `#9E372F` / `--rust-soft` `#F9E8E6` | Bad / risk / axed / delete |
| `--paper` `#F5F6F2` | Page background |
| `--panel` `#FFFFFF` | Cards, tables, inputs |
| `--wash` `#F7F9F7` | Quiet buttons and toggles |
| `--ink` `#111B16` | Main text |
| `--ink-2` `#31423A` | Secondary text, labels |
| `--muted` `#5C6F65` | Hints, small captions |
| `--faint` `#93A39B` | Very quiet text (footer, empty values) |
| `--line` `#D8E0DB` / `--line-2` `#E8EEEA` | Borders and dividers |

Meaning is fixed: **green = good / go, gold = caution, rust = bad / risk**. Never use other colours
(no blue, purple, bright red, bright green) and no gradients.

### 2.2 Type

- Fonts: `var(--serif)` (Newsreader) for headings, card titles and big KPI numbers;
  `var(--body)` (Public Sans) for everything else. Don't add fonts.
- Sizes are small and dense: body 12.5–13px; labels 12px; captions 11–11.5px;
  table headers 10.5px, bold, UPPERCASE, letter-spacing .07em, colour `--muted`;
  section headings 18px serif bold; KPI numbers 26px serif bold.
- Numbers in tables and figures use tabular digits (`font-variant-numeric: tabular-nums`).
- Text is sentence case ("New buy-box", not "NEW BUY-BOX"), except table headers and small eyebrow labels.

### 2.3 Shape and spacing

- Corner radius: `var(--r-s)` (5px) for buttons, inputs, small boxes; `var(--r-m)` (8px) for cards,
  tables and panels; 10px for dialogs; `99px` only for chips, pills and the toast.
- Control height: 32px (30px in compact bars, 28px in the masthead, 24px for tiny icon buttons).
- Borders are 1px `var(--line)`. Shadows only on dialogs and the toast (copy theirs). No shadows on cards.
- Page side padding is 24px. Spacing steps: 4, 6, 8, 10, 12, 14, 16, 24px.

### 2.4 Reuse these existing pieces (copy the class, don't invent a new look)

| Need | Use |
|---|---|
| Normal button | plain `<button>` (white, 1px line border, 32px) |
| Main action | `<button class="primary">` (green) |
| Masthead buttons | `mast-ghost` (see-through) and `mast-gold` (the one gold CTA) |
| Toggle / filter button | `.box` with `aria-pressed="true"` when on |
| Segmented choice | `.seg` |
| Checkbox with label | `.check-pill` |
| Removable filter | `.chip` (pill with × button) |
| Status label | `.tag` (`.tag.acc` green, `.tag.axed` rust) |
| Card | `.bb-card` (white, 8px radius, 3px green top border; gold top border when locked) |
| Info box in a side panel | `.ic-box` with `.ic-box-h` header and `.lbl` eyebrow label |
| Label / value rows | `.srow` (label `--muted` left, value `--ink` bold right) |
| Good / middle / bad number | `.kv.good`, `.kv.mid`, `.kv.bad` |
| Form field | `.field` > `label` + input; help text in `.hint` |
| Dialog | `<dialog>` with a green `.dlg-head` header and `.dlg-body` |
| Table | inside `.tablewrap`; headers as in 2.2 |
| Tabs | `.view-tabs` / `.view-tab` (3px green underline when active) |
| Message after an action | `showToast("Saved")`; use `showToast(msg, true)` for a warning |
| Nothing to show | `.empty` (serif h2 + muted p) |

If something new really needs its own CSS, build it from the variables and sizes above and put it
next to related CSS in the `<style>` block. No inline `style="..."` attributes for colours or fonts.

### 2.5 Behaviour that must keep working

- Two breakpoints: `max-width: 1120px` (side panel becomes a slide-over) and `max-width: 820px`
  (phone: rows become cards, header not sticky). Every new piece must work at both and on desktop.
- Keyboard focus stays visible (`outline: 2px solid var(--pe)`). Keyboard shortcuts:
  `/` search, J/K move, A (or S) accept, X axe, O open, Esc close, 1/2/3 tabs. Don't steal these keys.
- Respect `prefers-reduced-motion`. Transitions are short (.12–.16s); no bouncy animations.
- Money shows as `$350K`, `$1.2M` in tables and as full dollars (`$1,238,373`) in the side panel.
  Missing values show as an em dash `—` in `--faint`, never `0`, `null` or `NaN`.

### 2.6 Words on screen

Plain, short, specific. Say what happened or what the button does ("Saved to Client A's pipeline",
"Export CSV"). No exclamation marks, no emoji in new UI, no marketing tone.

## 3. Before you say you're done

0. Changed `bfs/`? Run `python bfs/test_bfs.py`. Changed the matching rules in `app.html`? The private
   `api_client/ds_api.py` has a copy: change both and run its parity test.

1. Open `docs/app.html` in a browser (serve the `docs/` folder, e.g. `python -m http.server` inside `docs`).
2. Check the browser console: **no errors**.
3. Check the screen at full width, at about 1000px and at phone width (about 390px).
4. Check that the new part uses only the variables and pieces above, and that nothing that already
   worked (sorting, filters, buy-boxes, Accept/Axe, the side panel, Pipeline tab) broke.
5. Commit with a clear message. Don't commit `docs/data/*.json`.
