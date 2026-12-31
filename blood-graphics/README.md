# Blood Graphics

Thirty-five real-time scenes for the web. The simulations are written in [Blood](https://github.com/anomalyco/blood), compiled to WebAssembly with SIMD, and drawn with WebGL 2 shaders in a worker.

| Scene | Blood computes | Shaders draw |
| --- | --- | --- |
| Atoms | The forces between up to 2,500 aluminium and magnesium atoms and their motion | Metal spheres or dots coloured by element and speed, with measurements |
| Test lab | Pull, crush, bend, twist, dent, impact and fatigue tests on a specimen of up to 5,000 points and 38,000 bonds | A smooth metal surface bent by cross-sections of the points, with torn faces, glass splinters and tools. It can be shown as machined metal, chrome, stress, damage, a thermal image or an X-ray |
| Stress solver | Finite elements with yielding and hardening on a plate with a hole, slot or notch, or on a beam: up to 1,845 nodes, solved again at every step | The bent part with its elements, coloured by stress, pull or push, or plastic stretch |
| Shape finder | The forces on 21,504 plate elements with a multigrid solver, and which of them can lose their metal, round after round | The carved plate with bright edges, coloured by stress or movement |
| Sheet press | A sheet of up to 2,592 triangles that stretches, hardens, thins and tears over a ball, with friction | The press and the sheet with printed circles, coloured by lost thickness or by how close it is to tearing |
| Crash stop | The 24 main ways in which a steel stop swings, from 3D finite elements, and the force between it and a parcel every 0.4 millionths of a second | The bending stop, enlarged and about 1,300 times slower, with a see-through parcel |
| Part tester | A beam, wrench, bracket and wheel of up to 6,364 nodes in curved 3D elements | The bent part with its elements, coloured by stress or movement, over the outline of its first shape |
| Part maker | The path of every axis with limited speed, acceleration and jerk, and the metal that each tool takes from a bar of 4,096 radii | The machine, the part with its thread, flats and holes, and the chips |
| Milling | The planned path of a flat and a round tool, and the metal that they take from 57,600 heights | The block, the tools and the chips |
| Wing | The pressure, friction, lift and drag of a wing with a flap, the lines of its wind, and a search for its best shape | The cut open wing with its joints, and glowing lines that change from orange to cyan as the air calms |
| Rotor | How a shaft of 16 beam elements with discs and springy bearings shakes at any speed | The bending shaft, slowed down and enlarged |
| Al-Mg-Si | Dislocation lines that bow out between needles | A slipping crystal with Mg5Si6 needles |
| Chimes | The ring of ten bars, each a pure element | Bars that bend in their three lowest modes, 400 times slower than real |
| Dendrites | A phase-field model of a freezing melt | Crystal, thermal and neon views |
| Gyroid | Nothing: this scene runs on the GPU only | A ray-marched porous lattice |
| Orbitals | Hydrogen wave functions | A volume coloured by phase |
| Flow | Up to 524,288 particles in five chaotic flows | Trails and depth blur |
| Liquid metal | 117 swinging shapes of a floating drop | Reflections in the colour of each metal, its glow and an oxide film |
| Ink | A swirling fluid | Ink carried by the flow |
| Soap film | The same fluid, with thick parts that sink | The film's thickness, coloured by the interference of light |
| Flame test | The same fluid, lifted by heat | Flames in the colours of six metal salts, and their burners |
| Convection | The same fluid, heated below and cooled above | The temperature of a glowing melt |
| Smoke | The same fluid, lifted by warmth | Coloured smoke that shades itself |
| Liquid gold | The same fluid | Folds of metal that reflect a studio |
| Marbling | The same fluid, very thick | Drops of paint and the pull of combs |
| Glowing bay | Waves on the water, the flow that carries the plankton, and the sounds of the sea and of bubbles | The sky, the lamps, stones under the water and everything the plankton light up |
| Ribbed glass, Linked rings, Interference, Grooved ball | Nothing: these are shader studies | Refraction, traced reflections and waves |
| Gas giant | The same fluid, driven by belts of wind | Clouds on a lit planet, with storms |
| Wind tunnel | The same fluid, around a solid body | Threads of smoke, the spin or the speed of the air |
| Living patterns | A slow flow | Two reacting chemicals that grow corals, mazes and spots |
| Galaxies | Up to 262,144 stars around heavy cores | Stars coloured by speed |
| Black hole | A table of bent light paths | The disk and the star field |

Tap or click a scene to act on it: strike a crystal, place a needle, play a bar or drop a black hole. In the fluid scenes and the bay, dragging stirs or paints. Elsewhere, drag to turn, scroll or pinch to zoom. The arrow keys, `+` and `-` do the same when the picture has focus. Every scene has its own page, such as `/dendrites`. Older links such as `/#dendrites` still work.

The name at the top opens a gallery of the scenes. The buttons at the bottom show the main settings and their values: press one to open its choices above, and tap the scene to close them. The Test lab, the Stress solver and the three scenes of solid parts arrange them around the specimen instead: heat on the left, load on the right, the material at the top right, pictures at the bottom, and the result at the top left. The smaller panels are see-through until you touch them. The button at the top right explains the scene and holds the other settings.

## Stress solver

`kernels/solid.blood` solves plane stress with four-node elements and four integration points each. Metal yields by von Mises and hardens in a straight line to its strength. Every load step is balanced with Newton's method and a banded Cholesky factorisation. `src/scenes/solid.ts` sets up the parts and compares the results with handbook tables.

- **At a glance:** a few words say whether the part is safe, gives way or stays bent. A ring marks the weakest spot, yellow means the limit, and a hint says what to try next.
- **In depth:** the result opens into three graphs. "Where" shows the stress along the cut beside theory, "Force" shows force against movement, and "Point" shows Mohr's circle for the weakest spot or a point that was tapped.
- **Load:** the slider moves the machine. When a stretched part is unloaded, the machine lets go at zero force, so the lasting stretch and the stress left inside can be seen.
- **Accuracy:** the stress at the edge of a hole, slot or notch is within 3% of Roark's tables, and the deflection of a beam within 3% of beam theory. `tests/solid.test.mjs` checks both.
- **Heat:** the clamps hold both ends of a plate, so a plate that cannot grow is squeezed, yields when it is hot enough, and is pulled when it cools again. A beam is free to grow, so its growth is left out and it only gets weaker.
- **Limits:** the shape is assumed to change little, the plate is thin, the hardening is a straight line, and metal does not crack. Glass stays elastic and stops at the load where its highest pull reaches its strength.
- Movement is drawn 8 times larger, or 2 times for the beam. The setting changes this.

The Test lab keeps the curves of up to two earlier materials for comparison. Its "True stress" graph uses the thinner bar and ends where a neck forms. "All metals" ranks the materials by strength for their weight at the present temperature.

## Temperature, force and inputs

Both scenes share one model in `src/scenes/alloys.ts`, so every input acts on every other one:

- The slider for heat sets the oven. The specimen follows in seconds, where a real one needs minutes, and an automatic test waits until it is hot.
- Every material has its own handbook curve of strength against temperature. The stiffness of the metals follows Eurocode 9, which is written for aluminium; magnesium uses the same shares. The values for soft 6061 and for magnesium are approximate.
- Aged alloys that were hotter than about 200 °C stay weaker after they cool, with an approximate curve. How long they were hot is left out.
- The labels above the sliders show the measured temperature and force. The handle is only the goal.
- The Thermal view shows degrees: about 90% of the work of yielding turns into heat. It does not flow away, as in a fast test, so a slow pull is shown warmer than it would be.
- The upper grip of the Test lab follows the growth of a hot specimen, as in a hot tensile test, so heat alone puts no load on it.
- The slider ends at 450 °C, because 7075 starts to melt near 477 °C.

## Fluids

`src/scenes/fluid.ts` holds the flow that the ten fluid scenes and Glowing bay share. `kernels/ink.blood` solves it on 192 × 192 cells. The picture that it carries is finer, 1280 × 1280 or 768 × 768 on phones, and is read with smooth curves, so the cells do not show.

## Pages

`src/scenes/pages.ts` holds the title, description and picture text of every scene. The build writes one HTML page for each, with its own preview tags and address, and also `sitemap.xml` and `robots.txt`. The share pictures are in `public/share`, 1200 × 630, taken from the running scenes. A new scene needs an entry there, a share picture and a gallery picture; `tests/pages.test.mjs` checks this.

## Explore page

`/explore` shows every scene in groups (`src/scenes/groups.ts`). It is a page of its own (`explore.html`, `src/explore`), so it loads no simulation. A card plays a clip of three seconds while someone points at it or reaches it with the keyboard. On touch screens the card nearest to the middle plays. A clip only loads when it is needed, and none play when less motion or less data is preferred. The clips and pictures are in `public/clips`, 640 × 480, recorded from the scenes at 30 pictures a second.

## Wing

- **Section:** `kernels/wing.blood` solves the flow around the wing and its flap with 104 panels (Hess and Smith). Friction, the point where the air turns rough and where it tears off follow Thwaites, Michel and Head.
- **Whole wing:** a lifting line over 24 places gives the lift and the drag of the tip. The drawn wing bends with its lift, but the bending does not change the air. Korn's rule adds the drag of shock waves.
- **Search:** each round tries small changes of the angle, the flap and the twist, and keeps those with more lift for the drag.
- **Checks:** `tests/wing.test.mjs` compares thin sections and an elliptical wing with theory, and lift and drag of a section with NeuralFoil.
- **Limits:** the panel method is not a full solution of the flow on a grid. The curls in torn air are noise whose size follows the calculated tearing, and the spiral behind the tip is drawn wider than it is. Values after the air tears off are rough.

## Light and colour

- Atoms, Test lab, Stress solver, Shape finder, Sheet press, Crash stop, Part tester, Part maker, Milling, Rotor, Al-Mg-Si and Chimes stand in a room with one broad key light, a shadow map whose edges are sharp near the contact and soft further away, a reflecting floor, contact shadows and faint light rays. `src/engine/light.ts` holds all of it. The set-up follows the lighting notes of [Bloodshot](https://github.com/anomalyco/bloodshot). No code was copied from it.
- On a slow device the rays, contact shadows and shadow edges use fewer samples, and the reflection is left out. The image on the floor never has soft shadows or brushed streaks.
- The rooms are a studio and a workshop with lamps, windows and a concrete floor. Each one has its own floor, background and reflections.
- The machines of the test lab are modelled in `src/scenes/parts.ts` from rounded outlines that are turned or cut, with screws, knurling, threads, yellow paint and black and yellow warning stripes. A striped safety line is painted on the floor around them. `src/scenes/specimen.ts` draws the specimen.
- Metal only reflects its room and has no paint-like shading.
- Dendrites and Gyroid trace their own shadows.
- The last pass smooths jagged edges and sharpens the rest. The picture uses up to three pixels per point, or fewer when a device is slow.
- Every scene has its own colours, called Natural, in `src/engine/tints.ts`. The other colours apply to all scenes.
- The picture goes through an AgX film curve.
- The pictures of the gallery are in `src/previews`.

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

- The first frame needs four files, about 190 kB compressed. The controls and fonts load separately.
- Simulation and drawing run in a worker. A browser without `OffscreenCanvas` draws on the main thread.
- The simulations stay in vector registers. Lane-by-lane functions of the standard library, such as `f32x4.sqrt` and `f32x4.to_u32`, are replaced in `kernels/vector.blood`.
- The canvas always has every pixel of the screen. The picture inside it starts smaller, and only grows when the graphics card has room. `src/engine/clock.ts` measures the time of the card with `EXT_disjoint_timer_query_webgl2`, or with fences where that is missing, and `src/engine/pace.ts` keeps it near half of a frame.
- When a frame costs too much, the light effects are reduced first, then the pixels, down to 1.5 for each point on computers and 2 on touch devices. The picture only gets coarser than that when the device cannot reach 60 frames otherwise. A device that still cannot do it shows an even 30.
- A scene with a slow simulation lowers its detail instead of its pixels.
- At most two frames wait for the graphics card, and scenes move on by whole refreshes of the screen, so that the motion stays even.
- Only the scenes before and after the open one are compiled ahead, one program at a time while nothing else happens. The open scene stays on screen until the next one is ready.
- Faster screens still show about 60 pictures a second, evenly spaced. While the gallery is open or a paused scene is left alone, only every sixth picture is drawn.
- Touch devices start at 60% detail.
- The Test lab and Chimes take two or four samples per pixel at the edges of surfaces. Phones only do so on the "Highest" setting, because their pixels are small.
- "Highest" under Picture quality fixes the full resolution and all light effects. It draws more pixels than the screen has, up to 3840 × 2160 on computers and 6 million on touch devices, and it can be slow.
- With reduced motion set, scenes start paused in a settled state.

A picture smaller than the screen gets its colours, glow and smooth edges at its own size and is enlarged last. Shadow maps are drawn before the scene, so that graphics cards that work in tiles never store and reload an unfinished picture. Clouds without fine detail, such as those of Orbitals, are drawn at half size.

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

## Solid parts in 3D

`tools/meshes.py` builds the parts with [Gmsh](https://gmsh.info) and stores them in `src/meshes`. `kernels/tetra.blood` solves them with ten-node tetrahedra and a sparse Cholesky factorisation when a scene opens. `src/scenes/tetra.ts` then finds 24 shapes for each part. Every steady load is an exact sum of them, so the sliders need no new solution, and `src/scenes/crash.ts` lets the same shapes swing after a blow.

`kernels/carve.blood` carves the plates of the Shape finder. It keeps the stiffest use of a given amount of metal, with a smallest width for the bars. The scene is inspired by [Flux](https://github.com/gokayfem/flux-topology-optimization) by Gökay Aydoğan, and shares no code with it.

## Accuracy

- Movement of the 3D parts is within 1% of [scikit-fem](https://github.com/kinnala/scikit-fem) on the same meshes of a beam, a wrench and a bracket. A test compares a beam with beam theory within 2%. The parts stay elastic: above the yield strength the scene only warns. Stress close to a clamp or at a sharp corner depends on the mesh and is left out of the weakest spot. All metals share one ratio of side strain, 0.33.
- The Sheet press repeats the dome test of the [Abaqus AI Skills](https://github.com/Ohmframe/abaqus-ai-skills) by OhmFrame (MIT licence), and shares no code with them. With the same mild steel, a full disc and 80% grease, tearing starts at a height of 50.4 mm, against 53.7 mm in their Abaqus 2023 run, with a strain of 0.39 by 0.35 against 0.44 by 0.40. The highest force is 54 kN, against 62 kN for the whole disc (15.6 kN for their quarter). A test checks these values. The sheet has no resistance to bending, one spot is 4% weaker so that the tear starts there, and the ring next to the clamp cannot tear. Narrow sheets have a waist, as in real tests, so they differ from the straight strips of the example. The punch is slow compared with the waves in the sheet, but faster than in a real press. The limit of mild steel is the illustrative one of the example, and the other metals use typical values.
- In Crash stop the parcel is a stiff block that touches one pad. The stiffness of the steel contact and the small losses are estimates. A test checks the momentum. The rods stay elastic.
- The Shape finder works in two dimensions and looks for stiffness only, not for the lowest stress. Bars could buckle, which it does not check.
- Atoms move by the tight-binding forces of Cleri and Rosato, *Tight-binding potentials for transition metals and alloys* (1993), cut off after the second neighbours. The bond lengths are set so that the crystals keep their measured cells. Values for aluminium next to magnesium are averages of the two metals, so Mg17Al12 is approximate and its surface loosens. One second shows about half a picosecond. Tests check that the forces are the slope of the energy, that the energy stays constant, and that each crystal holds when cold and flows when hot.
- Crystals this small melt sooner than large ones, and the shortened forces lower it further. The temperature is scaled so that melting starts near the real melting point.
- The floating drop swings at the rates of Rayleigh (1879) and fades by the viscosity rates of Lamb, from handbook surface tension, density and viscosity. This holds for small swings. A poked drop here swings a little further than that, and its speed is slowed down as shown.
- The dendrite model follows Kobayashi, *Modeling and numerical simulations of dendritic crystal growth* (1993), with a smooth curve in place of the arctangent. Its shapes are qualitative, and its temperatures have no unit.
- The test lab uses handbook strength and stretch for six metals. Three values for each metal are set so that a simulated pull test breaks near them, and tests allow 15% on strength and 35% on stretch. Yielding keeps the volume, so a pulled bar thins and necks and a crushed cylinder widens. The other tests follow from the same bonds and are qualitative. Crushing gets extra hardening, because a regular grid of points weakens as it flattens. Elastic stretch is about ten times larger than in real metal, so that it can be seen. One unit stands for one millimetre.
- The picture of a specimen is smoother than its simulation. `kernels/body.blood` fits 128 cross-sections to the points, and a finely divided surface follows them. Crushed and dented specimens use a formula for their outline, driven by the position of the tool. In the impact test the points give way too much under the hammer, so the picture folds a straight bar around the hammer instead. Tests check the fit, the volume of a pulled bar and the contact with the hammer.
- The simulation decides when a specimen fails. The shape of the break is designed for each test and metal, not calculated: a cup and cone for ductile bars, a slant for 7075 and AZ31, a flat face for twisting, a smooth zone with beach marks for fatigue, and a fibrous tear from the notch for impact. The break follows photographs and videos of real specimens.
- A bent metal bar cracks on its stretched side and stays in one piece. In the other tests both halves become rigid bodies (`kernels/pieces.blood`) that fall, bounce, slide and come to rest. They do not collide with each other. Gravity is about 160 times weaker than real, to suit the slow motion.
- The thermal image shows where the metal has yielded, because that work turns into heat. It is not a calculated temperature. The X-ray shows the thickness of metal behind each pixel.
- Dislocation lines have line tension and push each other apart. The width of a line and the bump over it are enlarged.
- The wave in the gyroid is a drawn pulse that moves the metal and fades with distance. It is not a solution of the equations of elasticity.
- The effect of temperature follows handbook values for aged 6061 and is applied to every metal except glass.
- The strength of an Al-Mg-Si alloy after ageing is an estimate, scaled so that 6061 reaches 276 MPa after 8 hours at 175 °C. It is not a substitute for a measured ageing curve.
- Sounds are worked out, not recorded. A struck bar rings in the bending modes of Euler and Bernoulli, with the pitch from its stiffness, density and size. How long it rings uses approximate losses, which change with purity. The sounds of cracks are shaped noise. Magnesium clicks as it bends because its crystals twin.
- The water in Glowing bay sounds from air bubbles, which ring at the pitch that Minnaert found for their size. How many there are and how loud they are is an estimate, and the surf is shaped noise.
- Stars in Galaxies feel the heavy cores but not each other. The cores lose speed to each other by an added friction that keeps the total momentum.
- The colour of an orbital is the phase of its wave, which turns at a rate set by its energy, 1/n². A change of orbital passes through a real mixture of both states.
- Gas in the disk of the black hole orbits at the rate of Kepler. The inward drift of a hot clump is much faster than in a real disk.
- The colours of the soap film come from its thickness, the refractive index of water and the CIE response of the eye, for light that falls straight on it. They are shown a little paler than calculated. The black film of real soap, thinner than about 30 nm, appears at the top when gravity is strong. How fast the film drains is chosen, not calculated.
- The flame colours are close to those of real salts, but chosen by eye. The burners show heat and flow, not combustion.
- The wind tunnel is two-dimensional and has no units. The eddies behind a body break off by themselves after one small nudge, and a test checks this. The thickness of the air comes from the size of the cells, so lift and drag are not given.
- In Marbling, a drop pushes the paint around it outward by the exact rule that keeps every area, and a comb pulls it along straight or waved lines.
- The winds of the gas giant are set for each belt. Motion towards the poles is slowed, which stands in for the effect of the planet's turning. Its great storm is kept alive on purpose.
- Convection has no unit of temperature or time. The flow is two-dimensional, as in a thin slot.
- Part maker finds force and power with the Kienzle formula and handbook values for each metal, and surface roughness from the feed and the round nose of the tool. The temperature of a chip is an estimate. Steps are shown up to about 25 times faster than real, and the spindles are drawn at 4.4 turns a second at most. The tools do not bend or wear, and no cooling water is shown. Tests check that nothing but a cutting edge touches the part, that no axis goes beyond its limits, the sizes of the finished part and the removed volume.
- Milling uses typical handbook cutting speeds and cutting energies, so its spindle speed, feed and power are realistic. Speed and Feed are shares of these typical values, and the power follows both. The block is a grid of heights half a millimetre apart. Every tool and wall leans by five degrees, so that an edge can lie between two cells; a test keeps the finished rim of the turbine within 0.1 mm of a circle. Chips, tool wear and bending are not calculated. The machine speeds up and slows down at one chosen rate, which suits the faster time of the picture and is not that of a real machine. Tests check the removed volume, and that no path cuts deeper than its shape within 1 mm of a wall.
- Rotor solves the steady motion of a shaft of Euler-Bernoulli beam elements, with the gyroscopic effect of its discs and equal bearings in all directions. Tests check the critical speed of a plain shaft against beam theory within 1%, and that a disc turns around its centre of mass above the critical speed. The motion settles faster than in a real machine when the speed changes.
- The ripples in Glowing bay follow the wave equation. How fast the plankton flash and fade is chosen by eye.
- Living patterns follow the Gray-Scott model with the values of Pearson, *Complex Patterns in a Simple System* (1993).
- Orbitals mix the +m and −m states.

## Sources

Aluminium and magnesium cells come from the public-domain [OpenChemistry crystals](https://github.com/OpenChemistry/crystals). The visual ideas follow [Echoes Shader Lab](https://shader.echoes.art/), [SOLIDIFY](https://github.com/fronkt/solidify), [Flow Field Particles](https://flowfield.niccolofanton.dev/), [Graded Gyroid](https://smirnov-artur.github.io/webgl/lattice/) and [Particle Specimen Atlas](https://github.com/vikramlingam/particle-specimen-atlas). No code was copied from them.

Wing follows an animation about open aerodynamics programs. No code of theirs was copied. The search for a shape follows the idea of AeroSandbox and SU2, the wing built from numbers that of OpenVSP and CadQuery, the wing that bends with its lift that of preCICE, and the lines of the wind those of ParaView and PyVista.

Ribbed glass, Linked rings, Interference and Grooved ball follow motion posters by Joshua Guo. Milling and Rotor were chosen from [Awesome AI for Manufacturing](https://github.com/boltbird-ai/awesome-ai-for-manufacturing), whose list includes OpenCAMLib and ROSS. Their code was not used. The idea of Part maker came from [multitask-sim](https://github.com/jitaku-kobo/multitask-sim). Its machine, part, plan and code are not used.
