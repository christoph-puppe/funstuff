---
name: codefun.stderr.de
description: "The stderr.de document layer, inherited: dark terminal ground, mono wayfinding, cyan headings, amber links, and the 1996 homepage's badges as the one retro wink."

# Portable export of the colour roles. Source of truth: the :root tokens in index.html,
# which copy https://stderr.de/assets/stderr.css. Every reading pair is measured.
colors:
  ground: "#0b0d10"      # --bg
  surface-1: "#12161c"   # --bg-alt: masthead, TOC, tool entries
  surface-2: "#161b23"   # --panel: table head, row groups, hover
  ink: "#e9eff5"         # --head: headings, tool names
  ink-soft: "#c3ccd6"    # --text: body
  ink-faint: "#8a95a2"   # --dim: meta lines, notes
  accent: "#ffd84d"      # --amber: links, the open action, focus ring
  support: "#4fd6d6"     # --cyan: h3, paths, row groups
  rule: "#2a323d"        # --line
  error: "#ff8f7a"       # --red
  success: "#7ee081"     # --green: "no key needed"
typography:
  display: "system sans (-apple-system, Segoe UI, Roboto), as stderr.css"
  text: "system sans, 17px / 1.65"
  mono: "Courier New, ui-monospace, SFMono-Regular, Menlo, Consolas"
---

# Design System: codefun.stderr.de

## World

No painter. This site is a subdomain of stderr.de and inherits its look on purpose (decision of
2026-12-11: "design should match stderr.de, as it becomes codefun.stderr.de"). The source of
truth is the stderr.de **document layer**, `assets/stderr.css` in the stderr.de project, the
style of `/publication/` and `/vulnerability_assessment/`. The 1996 homepage is the other
layer; from it this site borrows only the badge row in the footer.

The tokens are copied into the page rather than linked from stderr.de, so the Pages site has
no cross-host dependency. When stderr.css changes, copy the change here.

**GROUND:** `#0b0d10`, flat, no texture. Raised surfaces step up in tone (`#12161c`,
`#161b23`) with a 1px `#2a323d` rule. No shadows, no radius, no blur.

**PALETTE:** Restrained. Measured contrast (WCAG): body `#c3ccd6` on ground 12.0:1, on
surface-1 11.2:1; meta `#8a95a2` on ground 6.4:1, on surface-2 5.7:1; amber on ground 14.1:1;
cyan on surface-1 10.3:1; green on surface-1 11.1:1; visited `#e0b0ff` on ground 11.0:1.
Selection is ground ink on cyan, 11.0:1.

**TYPE:** system sans for headings and text, as stderr.de, which loads no web fonts.
Mono only for paths, versions, file names, the "needs" line, the table and wayfinding.

**COMPOSITION:** stderr's document grid: masthead breadcrumb, 1180px page, sticky TOC
(250px) beside a 74ch column from 1000px up. Below that the TOC collapses into one wrapped
line of section links (tool sub-links hidden; the overview table carries them). Tool
entries reuse the scanner-card pattern from `/vulnerability_assessment/`: name, mono meta,
a needs bar, two or three sentences, the open action.

**SIGNATURE MOVE:** the needs line. Before its link, every tool says what it will ask of
you: which model service, whether you need your own key, where your data stays. It is set
in stderr's mono score bar. In the overview table the key column is coloured by
consequence: green for none, cyan for optional, amber for your own key. Someone who opens
nothing still learns which tools run with no account at all.

## Rules carried over from stderr.de

- Static HTML, zero JavaScript, no cookies on this page. The tools are programs and use
  JavaScript; the index is not.
- schema.org author linked by `@id` to `https://stderr.de/#christoph-puppe`.
- Employer is not named. Role and credentials only.
- No kicker above the h1 here: the masthead breadcrumb already says where you are.

## Surfaces

- `/index.html`: Persuade at the top (h1, standfirst, overview table), Read below (tool
  entries in the calm column).
- The tools (`*.html`): Operate, in their own house style (Glassmorphic Deep). Not
  restyled by this file.

## Credit

None needed: the look is the author's own site.
