/*
  Interaction classes for the few hand-written buttons and link cards, matching the design system's
  Button: 150ms ease-out (the system's strong curve), its focus ring, and a press scale only when the
  person allows motion. Rows get 0.98; whole cards get 0.99 so a large surface does not lurch.
*/
const base =
  "outline-none transition-[color,background-color,scale] duration-150 ease-out focus-visible:ring-2 focus-visible:ring-ring/25"
export const pressable = `${base} motion-safe:active:scale-[0.98]`
export const pressableCard = `${base} motion-safe:active:scale-[0.99]`

/*
  Entrance for content that arrives when an answer finishes (sources, the "cannot read" notice):
  200ms ease-out from 4px below. With reduced motion it only fades.
*/
export const enter =
  "transition-[opacity,translate] duration-200 ease-out starting:opacity-0 motion-safe:starting:translate-y-1"
