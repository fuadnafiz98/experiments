# Repository instructions

## Design system

Use [Nafiz Design System](https://github.com/fuadnafiz98/nafiz-design-system) for every web interface in this repository. Read its README and `packages/ui/DESIGN.md` before making UI changes.

- Use the existing components and documented compositions from `@workspace/ui`. Use the system theme, semantic tokens, Allo and Maple Mono fonts, and Nucleo icon exports.
- Use application styles for layout and responsive placement. Use design system variants and tokens for visual styling. Avoid local component copies, alternate UI or icon libraries, and custom colors, typography, radii, and shadows.
- When a component, variant, or pattern is missing, tell the user which part is missing and where it is needed. Use a documented composition when available. Ask before adding an undocumented component or adopting a new library to fill the gap.
- Keep vendored design system files aligned with their upstream revision. Update the recorded revision when syncing them. Put shared component changes in the design system repository.
- Use plain, descriptive names and interface copy.

## Repository README

Keep the root README current with one short description, a link, and one or two screenshots per project. Capture screenshots from the running app.
