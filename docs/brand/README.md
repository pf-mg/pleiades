# Pleiades visual identity

This document describes the official Pleiades visual identity and how to apply it. The full guide, with examples, is in `pleiades-brand-guide.html`.

## Approval decision

The **Faithful Constellation** was definitively approved as the official Pleiades symbol. The other concepts that were studied (Stellar Monogram and Technical Glyph) were discarded and removed from the guide. The official files are in `docs/brand/assets/`.

The official brand lives in `docs/brand/assets/`. The old icon was removed. New materials must use the new identity.

## Concept

The name comes from the Pleiades (the Seven Sisters), a star cluster in the constellation Taurus. The symbol draws the seven stars at the real positions of the cluster, joined by thin lines. **Alcyone**, the brightest star, stands out: a lighter gold, a larger size and a soft halo.

All stars are gold. There is no cyan or blue in the brand. The brand is recognizable without letters, and the same geometry serves the symbol, the favicon and the logo.

## Files in `assets/`

| File | When to use |
|---|---|
| `symbol-dark.svg` | Symbol alone on a dark background. Use it when the name already appears nearby or when space is small. |
| `symbol-light.svg` | Symbol alone on a light background. |
| `favicon-dark.svg` | Browser tab and small icons (16, 32 and 48 px) in a dark context. Simplified version: thicker lines and larger stars. |
| `favicon-light.svg` | Favicon in a light context. |
| `logo-dark.svg` | Horizontal logo (symbol + "Pleiades") on a dark background. Headers, documents, presentations. |
| `logo-light.svg` | Horizontal logo on a light background. |
| `logo-vertical-dark.svg` | Vertical logo on a dark background. Covers and spaces that are taller than wide. |
| `logo-vertical-light.svg` | Vertical logo on a light background. |
| `pleiades-tokens.css` | CSS variables for colors, radii, spacing and fonts. Import it in the website and in the app to stay consistent. |

Dark mode is the primary mode. Use the `light` versions only on a light background.

## Palette

Values as in `assets/pleiades-tokens.css`.

### Dark mode

| Name | Token | HEX | Role |
|---|---|---|---|
| Background black | `--color-black-bg` | `#0B0C0E` | Main background |
| Primary gold | `--color-gold-primary` | `#D4AF37` | Brand color, actions and highlights |
| Accent cyan | `--color-cyan-accent` | `#3FD0E0` | Interface only: focus, links and data |
| Warm white | `--color-warm-white` | `#F5F1E8` | Body text |
| Neutral gray 1 | `--color-gray-neutral-1` | `#8A8D93` | Secondary text and captions |
| Neutral gray 2 | `--color-gray-neutral-2` | `#45484E` | Borders and dividers. Never text |

### Semantic

| Name | Token | HEX | Role |
|---|---|---|---|
| Success | `--color-success` | `#3FAE6A` | Confirmation and completed state |
| Warning | `--color-warning` | `#E0A83F` | Attention |
| Error | `--color-error` | `#D1453B` | Icon, border and fill. Do not use as text |
| Error (text) | `--color-error-text` | `#E5584D` | Error message as text on a dark background |
| Info | `--color-info` | `#3F8FD0` | Informational notices |

### Gradient

`--gradient-stellar`: from `#0B0C0E` to `#2A2410`, at 160°.

### Light mode

| Name | Token | HEX | Role |
|---|---|---|---|
| Light background | `--color-light-bg` | `#F7F5F0` | Main background |
| Ink | `--color-ink-on-light` | `#1A1B1E` | Body text |
| Gray on light | `--color-gray-on-light` | `#5B5E64` | Secondary text |
| Gold on light | `--color-gold-on-light` | `#856A1A` | Gold with a 4.73:1 contrast on the light background |
| Cyan on light | `--color-cyan-on-light` | `#0E7480` | Interface accent, 5.03:1 on the light background |

All body text has a minimum contrast of 4.5:1 (WCAG 2.1).

## Typography

Fonts are loaded from `docs/brand/assets/fonts/` (local files, OFL-1.1 license, see `LICENSES.md` in that folder).

| Role | Font | Token |
|---|---|---|
| Headings | Fraunces | `--font-display` |
| Body text | Hanken Grotesk | `--font-body` |
| Code, HEX and data | JetBrains Mono | `--font-mono` |

If a font fails to load, the CSS falls back to Georgia (serif), Segoe UI (sans-serif) or Consolas (monospace).

Type scale:

| Level | Font | Size | Weight |
|---|---|---|---|
| Display | Fraunces | 56 px | 600 |
| H1 | Fraunces | 40 px | 600 |
| H2 | Fraunces | 28 px | 560 |
| Body | Hanken Grotesk | 17 px | 400 |
| Caption | Hanken Grotesk | 13 px | 500 |
| Code | JetBrains Mono | 14 px | 400 |

## Usage rules

- **Clear space:** `x = ½A`, where `A` is the height of the constellation, from the tip of the highest star to the tip of the lowest. Keep this margin free of text, borders and other images on all four sides.
- **Minimum width:** 200 px for the horizontal logo and 120 px for the vertical one. Below that, use the symbol alone or the favicon.
- **Favicon:** use it at 16, 32 and 48 px. Do not use the full symbol at 16 px.
- **Cyan:** it is an interface accent only (keyboard focus, links, data). It never appears in the symbol, the logo or the favicon.
- **Official insignia:** the identity uses black and gold only as a color inspiration. No insignia or institutional marks of third parties: do not use or imitate coats of arms, emblems or logos of other organizations.
- **Text:** the symbol, the logo and the favicon contain no text with names of third-party institutions.

## Neutral brand

No insignia or institutional marks of third parties. The scanner and the local terms list are described in [../neutrality.md](../security.md#neutrality).

## How to open the guide

The guide is a static HTML file. It needs no server and no build. Double-click `docs/brand/pleiades-brand-guide.html` or, in PowerShell, at the repository root:

```powershell
Start-Process docs\brand\pleiades-brand-guide.html
```

## How to run the tests

The tests use only Node.js (`node:test`), with no dependencies. At the repository root:

```powershell
node --test "docs/brand/tests/*.test.mjs"
```
