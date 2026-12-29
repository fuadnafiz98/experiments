# Blood Graphics

Twelve real-time 3D scenes for the web. The simulations are written in [Blood](https://github.com/anomalyco/blood), compiled to WebAssembly with SIMD, and drawn with WebGL 2 shaders in a worker.

| Scene | Blood computes | Shaders draw |
| --- | --- | --- |
| Atoms | Al, Mg and Mg17Al12 lattices, vibration, melting and bonds | Dotted atoms, bond pulses, depth blur and measurements |
| Test lab | Pull, crush, bend, twist, dent, impact and fatigue tests on a specimen of up to 5,000 points and 38,000 bonds | Polished points coloured by stress or damage, and the tools |
| Al-Mg-Si | Dislocation lines that bow out between needles | A slipping crystal with Mg5Si6 needles |
| Chimes | The ring of ten bars, each a pure element | Bars that bend, slowed down and enlarged |
| Dendrites | A phase-field model of a freezing melt | Crystal, thermal and neon views |
| Gyroid | Nothing: this scene runs on the GPU only | A ray-marched porous lattice |
| Orbitals | Hydrogen wave functions | A volume coloured by phase |
| Flow | Up to 524,288 particles in five chaotic flows | Trails and depth blur |
| Liquid metal | Drop motion and the surface mesh | Reflections and an oxide film |
| Ink | A swirling fluid | Ink carried by the flow |
| Galaxies | Up to 262,144 stars around heavy cores | Stars coloured by speed |
| Black hole | A table of bent light paths | The disk and the star field |

Tap or click a scene to act on it: strike a crystal, place a needle, play a bar or drop a black hole. In Ink, dragging stirs the fluid. Elsewhere, drag to turn, scroll or pinch to zoom. The arrow keys, `+` and `-` do the same when the picture has focus. A scene opens directly from its address, such as `#dendrites`.

## Run

```sh
npm install
npm run dev
```

The compiled `src/engine/kernels.wasm` is checked in, so Blood is needed only to change the simulations:

```sh
npm run wasm
npm test
npm run typecheck
npm run speed
```

`npm run speed` times every kernel at a heavy setting. It accepts the path of another build to compare.

The kernels were built with Blood 0.0.26. Run `blood check .` and `blood lint .` from `kernels/`.

## Speed

- The first frame needs four files, about 78 kB compressed. The controls and fonts load separately.
- Simulation and drawing run in a worker. A browser without `OffscreenCanvas` draws on the main thread.
- The simulations stay in vector registers. Lane-by-lane functions of the standard library, such as `f32x4.sqrt` and `f32x4.to_u32`, are replaced in `kernels/vector.blood`.
- When frames take too long, the resolution drops. When the simulation takes too long, the number of particles, dots and time steps drops. Both rise again when there is room, and each scene keeps its own level.
- Touch devices start at 75% resolution and 60% detail.
- With reduced motion set, scenes start paused in a settled state.

## Sound and vibration

Blood fills each sound in the worker and `src/feedback.ts` plays it. Browsers allow sound only after the first tap. Vibration uses [web-haptics](https://github.com/lochie/web-haptics), which needs the [Vibration API](https://developer.mozilla.org/en-US/docs/Web/API/Vibration_API) for patterns. A switch in the controls turns both off.

## Publish on Cloudflare

`wrangler.jsonc` describes a Worker named `blood-graphics` that serves `dist` as static assets.

From a computer:

```sh
npx wrangler login
npm run deploy
```

From GitHub: create a Worker in the Cloudflare dashboard, connect this repository, and set the root directory to `blood-graphics`, the build command to `npm run build` and the deploy command to `npx wrangler deploy`. Every push to the chosen branch then publishes.

The controls show when the site was last built, in the time zone of the visitor. `wrangler.jsonc` also sets the address `viz.fuadnafiz98.com`.

## Accuracy

- The lattices use measured cell sizes. Tests check the shortest bond of each. Melting and the change between structures are visual effects, and atoms change element during a change.
- The dendrite model follows Kobayashi, *Modeling and numerical simulations of dendritic crystal growth* (1993), with a smooth curve in place of the arctangent. Its shapes are qualitative, and its temperatures have no unit.
- The test lab uses handbook strength and stretch for six metals. Three values for each metal are set so that a simulated pull test breaks near them, and tests allow 15% on strength and 35% on stretch. The other tests follow from the same bonds and are qualitative. Elastic stretch is about ten times larger than in real metal, so that it can be seen. One unit stands for one millimetre.
- The effect of temperature follows handbook values for aged 6061 and is applied to every metal except glass.
- The strength of an Al-Mg-Si alloy after ageing is an estimate, scaled so that 6061 reaches 276 MPa after 8 hours at 175 °C. It is not a substitute for a measured ageing curve.
- Sounds are worked out, not recorded. A struck bar rings in the bending modes of Euler and Bernoulli, with the pitch from its stiffness, density and size. How long it rings uses approximate losses, which change with purity. The sounds of cracks are shaped noise. Magnesium clicks as it bends because its crystals twin.
- Stars in Galaxies feel the heavy cores but not each other.
- Orbitals mix the +m and −m states.

## Sources

Aluminium and magnesium cells come from the public-domain [OpenChemistry crystals](https://github.com/OpenChemistry/crystals). The visual ideas follow [Echoes Shader Lab](https://shader.echoes.art/), [SOLIDIFY](https://github.com/fronkt/solidify), [Flow Field Particles](https://flowfield.niccolofanton.dev/), [Graded Gyroid](https://smirnov-artur.github.io/webgl/lattice/) and [Particle Specimen Atlas](https://github.com/vikramlingam/particle-specimen-atlas). No code was copied from them.
