# Blood Graphics

Seven real-time 3D scenes for the web. The simulations are written in [Blood](https://github.com/anomalyco/blood), compiled to WebAssembly with SIMD, and drawn with WebGL 2 shaders in a worker.

| Scene | Blood computes | Shaders draw |
| --- | --- | --- |
| Atoms | Al, Mg and Mg17Al12 lattices, vibration, melting and bonds | Dotted atoms, bond pulses, depth blur and measurements |
| Dendrites | A phase-field model of a freezing melt | Crystal, thermal and neon views |
| Gyroid | Nothing: this scene runs on the GPU only | A ray-marched porous lattice |
| Orbitals | Hydrogen wave functions | A volume coloured by phase |
| Flow | Up to 524,288 particles in five chaotic flows | Trails and depth blur |
| Liquid metal | Drop motion and the surface mesh | Reflections and an oxide film |
| Black hole | A table of bent light paths | The disk and the star field |

Drag to turn, scroll or pinch to zoom. The arrow keys, `+` and `-` do the same when the picture has focus. A scene opens directly from its address, such as `#dendrites`.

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

- The first frame needs four files, about 45 kB compressed. The controls and fonts load separately.
- Simulation and drawing run in a worker. A browser without `OffscreenCanvas` draws on the main thread.
- The simulations stay in vector registers. Lane-by-lane functions of the standard library, such as `f32x4.sqrt` and `f32x4.to_u32`, are replaced in `kernels/vector.blood`.
- When frames take too long, the resolution drops. When the simulation takes too long, the number of particles, dots and time steps drops. Both rise again when there is room, and each scene keeps its own level.
- Touch devices start at 75% resolution and 60% detail.
- With reduced motion set, scenes start paused in a settled state.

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
- Orbitals mix the +m and −m states.

## Sources

Aluminium and magnesium cells come from the public-domain [OpenChemistry crystals](https://github.com/OpenChemistry/crystals). The visual ideas follow [Echoes Shader Lab](https://shader.echoes.art/), [SOLIDIFY](https://github.com/fronkt/solidify), [Flow Field Particles](https://flowfield.niccolofanton.dev/), [Graded Gyroid](https://smirnov-artur.github.io/webgl/lattice/) and [Particle Specimen Atlas](https://github.com/vikramlingam/particle-specimen-atlas). No code was copied from them.
