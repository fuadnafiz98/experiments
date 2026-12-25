# Mono design system

The visual explainer's mono theme (Scandinavian: neutral ink, fills not outlines, squircle corners) as shadcn
components, at Linear's density. Every token lives in `src/styles/globals.css`; components only use tokens.

## Type

- **Allo** (variable, "Friendly" cut) sets everything at weight **550**; `font-medium` is 550 too, so labels match
  running text. Headings are **600** in `text-title`, the darkest ink. Bold is 600. No tracking at UI sizes;
  display sizes (24px and up) use `tracking-tight`. Tables and badges use tabular figures.
- **Maple Mono** sets code only (`code`, `kbd`, `pre`, `font-mono`). Inline code gets a faint chip automatically.
- Scale: `text-xs` 12px (labels, metadata) · `text-sm` **13px** (UI, the default for components) ·
  `text-base` 16px (body on phones) · `text-lg` 18px (section headings) · `text-2xl` (page title, `tracking-tight`).
- On phones, paragraphs step up to 16px (`text-base sm:text-sm`); inputs are already 16px below `md`.

## Colour

Neutral only. Text is solid grey, measured on every surface it sits on: `title` #0a0a0a, `foreground` #1a1a1a,
`muted-foreground` #5a5a5a (5.5:1 or more), `faint` #6b6b6b (4.5:1 or more). Dark: #fafafa, #ededed, #a3a3a3, #8a8a8a.
Surfaces: `background` → `panel` (wells, cards) → `chip` (secondary fills) → `chip-hover`.
Hue is reserved for meaning: `success`, `warning`, `destructive` and their `-muted` fills.
Dark mode keeps the same contrast; the sidebar sits a step darker than the inset panel.
Behind the sidebar, `html` and `body` take its grey, because Safari 26 tints its tab bar from the background of `body`. `SidebarProvider` marks `html`
with `data-sidebar-shell` for that; a `:has()` on `html` made Chrome restyle the whole page on every toggle, 8 to 9 ms.

## Shape

- Small controls `rounded-lg` = `--radius` (12px); panels and cards `rounded-xl` = `--radius-panel` (20px).
- Every `rounded-*` element is a squircle (`corner-shape: squircle`), except `rounded-full` and `.corner-round`.
- Browsers with `corner-shape` (Chromium, WebKit 27.2+) render it natively. Others get plain rounded corners at
  `--corner-scale: 0.6` (the closest round match). There is no JavaScript fallback: clipping to a path cut off
  rings, shadows and gradient edges.
- `squirclePath()` draws the same curve in SVG.

## Elevation

Only floating surfaces cast a shadow: `shadow-float` (menus, popovers, tooltips, sheets, toasts), always with a
`ring-1 ring-foreground/10` edge. Everything else separates by fill. Menus are solid, not translucent.

## Motion

| Token / pattern | Value | Used for |
| --- | --- | --- |
| `ease-out` | `cubic-bezier(0.23, 1, 0.32, 1)` | entering, leaving, press feedback |
| `ease-in-out` | `cubic-bezier(0.77, 0, 0.175, 1)` | moving on screen |
| `ease-(--ease-drawer)` | `cubic-bezier(0.32, 0.72, 0, 1)` | sheets, drawers, sidebar |
| Press | 150ms, `scale(0.97)` | buttons |
| Menus, popovers, tooltips | 150ms in / 100ms out, from `scale(0.95)` at `--transform-origin` | context menus open instantly and fade out |
| Command palette | none | opened from the keyboard |
| Sidebar | 300ms on `--ease-drawer` from a click; instant from ⌘B | |
| Dialogs | 200ms in / 150ms out, from `scale(0.97)` at the centre | large surfaces scale less than menus |
| Sheets | 300ms in / 200ms out, 2.5rem slide + fade | |
| Toasts | 400ms in / 250ms out, same edge in and out | |
| Drawers | 400ms on `--ease-drawer` | a swipe release scales the exit by its strength |
| Accordion | 200ms height transition | (height is the one layout property allowed) |

Rules: name the properties (never `transition-all`); animate `transform`/`opacity` (plus `scale`/`translate`);
transitions, not keyframes, for anything that can be re-triggered (popups and dialogs use Base UI's
`data-starting-style` / `data-ending-style`); tooltips wait 400ms, then open instantly between
triggers; nothing animates on load or on hover. Under `prefers-reduced-motion`, popups fade without scaling or
sliding, sheets fade in place, the sidebar, toasts, drawers and presses stop moving.
Only sidebar buttons with a tooltip read whether the sidebar is open: if all did, each toggle would render the whole menu before the first frame of the slide.

## Interaction

- Pointer cursor on everything pressable, including Base UI's role-based items (menu items, options, tabs,
  checkboxes, radios, switches); never on disabled ones.
- Focus: a 1px `ring`-coloured border plus a 2px halo at 25%, never a heavy ring.

## Icons

`@workspace/ui/components/icons`: Nucleo **Micro Bold** (`nucleo-micro-bold-essential`), exported under lucide's
names so shadcn components work unchanged. Nothing is hand-drawn. Missing glyphs fall back to other free Nucleo
sets; the list, and the one stand-in (no free Nucleo set has a "more" / three-dots icon), is at the top of
`icons.tsx`. After `shadcn add`, change the new component's `lucide-react` import to the icons module.
