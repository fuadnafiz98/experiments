# Repository instructions

## Design system

Use [Nafiz Design System](https://github.com/fuadnafiz98/nafiz-design-system) for every web interface in this repository. Read its README and `packages/ui/DESIGN.md` before making UI changes.

- Use the existing components and documented compositions from `@workspace/ui`. Use the system theme, semantic tokens, Allo and Maple Mono fonts, and Nucleo icon exports.
- Use application styles for layout and responsive placement. Use design system variants and tokens for visual styling. Avoid local component copies, alternate UI or icon libraries, and custom colors, typography, radii, and shadows.
- When a component, variant, or pattern is missing, tell the user which part is missing and where it is needed. Use a documented composition when available. Ask before adding an undocumented component or adopting a new library to fill the gap.
- Keep vendored design system files aligned with their upstream revision. Update the recorded revision when syncing them. Put shared component changes in the design system repository.
- Use plain, descriptive names and interface copy.

## Comments

Do not write comments. Only these may stay:

- a comment that contains an `http://` or `https://` URL
- a comment that begins with `Upstream fix:` and describes a workaround for a defect in a dependency, with the URL of the upstream issue if there is one
- a directive that a tool reads, such as a shebang, `noqa`, `type: ignore`, `@ts-expect-error`, `eslint-disable`, a JSDoc type or a Dockerfile `syntax=` line

Put documentation in docstrings and READMEs. This includes the settings of `.env.example` and Compose files. Reef and Shoal enforce the rule by tests.

## Repository README

Keep the root README current with one short description, a link, and one or two screenshots per project. Capture screenshots from the running app.
