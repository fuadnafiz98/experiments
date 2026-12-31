/** What search engines and link previews show for each scene. */
export type Page = { title: string; description: string; picture: string }

export const SITE = "https://viz.fuadnafiz98.com"

/** The scene that the plain address opens. */
export const HOME = "lab"

/** The page that shows all scenes. */
export const EXPLORE = {
  id: "explore",
  name: "Explore",
  title: "Explore 35 live 3D scenes: metal, fluids, atoms and light",
  description: "Watch short previews of every scene, then open one to pull metal, stir ink, fly a wing or play with light. Everything runs live in your browser.",
  picture: "A grid of pictures from the scenes, next to the words Explore 35 live scenes.",
}

export const PAGES: Record<string, Page> = {
  lab: {
    title: "Break metal in 3D: an interactive materials test lab",
    description: "Pull, crush, bend, twist and hit aluminium, magnesium and glass until they fail. Then stir ink, light flames and melt crystals in 32 more live scenes.",
    picture: "A yellow hammer with warning stripes tearing a bent aluminium bar, next to the words Break metal in 3D.",
  },
  solver: {
    title: "Stress solver: see where a metal part breaks first",
    description: "Load and heat a plate with a hole, slot or notch, or bend a beam. Live finite elements show the weakest spot, yielding and Mohr's circle in your browser.",
    picture: "An aluminium plate coloured by stress, brightest beside its round hole.",
  },
  shape: {
    title: "Shape finder: watch a part lose the metal it can spare",
    description: "Live topology optimization in your browser. A full plate is carved into the lightest shape that carries the load. Turn a force and it grows into a new one.",
    picture: "A metal bridge part with slender struts between its holes, coloured by stress.",
  },
  press: {
    title: "Sheet press: stretch sheet metal in 3D until it tears",
    description: "A steel ball presses a clamped metal sheet into a dome. Watch printed circles turn into ovals, see where the sheet thins, and find its forming limit in live 3D.",
    picture: "A steel ball presses a sheet with printed circles into a low, wide dome in a yellow and black press.",
  },
  stop: {
    title: "Crash stop: a 3D impact, a thousandth of a second long",
    description: "A parcel hits a steel stop. See the stress run through the rods in slow motion, and compare a steel bumper with urethane in live 3D finite elements.",
    picture: "A steel stop on two rods, red where they bend, as a parcel hits it.",
  },
  tester: {
    title: "Part tester: bend a wrench, I-beam or wheel in live 3D",
    description: "Push on real 3D parts and see how they bend, where they break and how they ring. Quadratic finite elements, solved live in your browser.",
    picture: "An I-beam between two striped columns, coloured by its stress.",
  },
  slip: {
    title: "Why aluminium 6061 is strong: dislocations in 3D",
    description: "Bake an aluminium, magnesium and silicon alloy and watch tiny needles grow inside it. They hold back the slipping lines that let metal bend.",
    picture: "A crystal of aluminium atoms with needles that hold back bowed dislocation lines.",
  },
  chimes: {
    title: "Play the elements: metal bars that ring true",
    description: "Tap ten bars of the same size, from lead to iron. Each rings at the pitch set by the stiffness and density of its element, and bends in slow motion.",
    picture: "A row of metal bars, each a different element, bending as they ring.",
  },
  maker: {
    title: "Part maker: watch a machine turn a bar into a shaft",
    description: "A turn-mill machine shapes, threads, drills and mills a metal bar in 3D, then passes it to a second spindle. Change speed and metal, or cut it by hand.",
    picture: "A steel chuck holds a bright shaft with a thread while a cutter mills flat sides on it.",
  },
  milling: {
    title: "Milling: cut a turbine from a metal block in 3D",
    description: "Watch a milling machine carve a part from aluminium, brass, steel or titanium, with real cutting speeds and power, or cut the block by hand.",
    picture: "A milling tool cuts curved blades into a shiny metal block held in a vise.",
  },
  wing: {
    title: "Wing: watch a shape search for the perfect airflow",
    description: "Glowing streamlines tear off a badly set aircraft wing, then calm down as it searches for the most lift with the least drag. Change the angle, flap and speed.",
    picture: "A cut open aircraft wing with silver ribs and gold tubes, with glowing orange lines of air that curl behind it.",
  },
  rotor: {
    title: "Rotor: find the critical speed of a spinning shaft",
    description: "Speed up a turbine shaft and see it bend and shake at its critical speeds. Add weights to its discs, change the bearings and balance it.",
    picture: "Two bladed discs on a steel shaft between bearings, driven by a yellow motor.",
  },
  atoms: {
    title: "Melt a metal crystal atom by atom",
    description: "Heat, strike and rebuild crystals of aluminium and magnesium in 3D. Every atom moves by the forces of its neighbours, live in your browser.",
    picture: "Shiny metal spheres stacked in the crystal pattern of aluminium.",
  },
  dendrites: {
    title: "Grow metal crystals: live dendrite simulation",
    description: "Watch branching crystals grow through a freezing melt. Plant seeds with a tap, change the cooling and switch to thermal or neon colours.",
    picture: "Branching dendrite crystals growing through a melt.",
  },
  gyroid: {
    title: "Gyroid lattice: explore porous metal in 3D",
    description: "Shape gyroid, diamond and primitive lattices like those of 3D printed metal. Change the cells, walls and grading, or send a wave through them.",
    picture: "A sphere made of a smooth, porous metal gyroid lattice.",
  },
  orbitals: {
    title: "Electron orbitals of hydrogen in glowing 3D",
    description: "Turn and cut open the electron clouds of the hydrogen atom, from 2p to 6g. Colour shows the phase of the wave as it changes in time.",
    picture: "A glowing electron cloud with lobes around the centre of a hydrogen atom.",
  },
  flow: {
    title: "Strange attractors: half a million flowing particles",
    description: "Watch up to 524,288 particles draw the Aizawa, Thomas, Halvorsen, Lorenz and Dadras attractors in 3D. Tap to blast them apart.",
    picture: "Glowing particle trails that draw a chaotic attractor.",
  },
  liquid: {
    title: "Liquid metal: poke a floating drop",
    description: "Poke a drop of molten aluminium, copper, iron, gallium or mercury. It swings at the real rate set by its surface tension, in slow motion.",
    picture: "A floating drop of liquid metal with bright reflections.",
  },
  ink: {
    title: "Glowing ink: stir a live fluid in your browser",
    description: "Drag to stir glowing ink through a swirling fluid and tap to drop in more. A live fluid simulation that runs on your phone or computer.",
    picture: "Glowing pink and blue ink swirling through a dark fluid.",
  },
  soap: {
    title: "Soap film: stir the colours of a bubble",
    description: "Stir a film of soapy water and watch its rainbow drain and swirl. The colours are worked out from light waves and the thickness of the film.",
    picture: "Swirling bands of green, pink and gold on a thin soap film.",
  },
  flames: {
    title: "Flame test: the colours of burning metals",
    description: "Lithium burns crimson, sodium yellow, copper green and potassium violet. Blow on live flames, turn up the gas and throw fireballs.",
    picture: "Six burners in a row with crimson, yellow, violet, green, red and lime flames.",
  },
  convection: {
    title: "Convection: stir a glowing melt",
    description: "Heat a pan of melt from below and watch hot plumes rise, cool and sink. Drag to stir it or tap to drop in a hot spot, live in your browser.",
    picture: "Bright orange plumes rising through a dark red melt.",
  },
  patterns: {
    title: "Living patterns: grow corals and animal skins",
    description: "Two chemicals that feed on each other draw corals, mazes and spots. Paint with your finger and let a slow flow stretch what grows.",
    picture: "A colourful maze of raised, branching ridges like a coral.",
  },
  smoke: {
    title: "Coloured smoke: wave it, puff it, watch it curl",
    description: "Wave your hand through rising coloured smoke. It curls, mixes and throws its own shadows, as a live fluid simulation in your browser.",
    picture: "Coloured smoke rising and curling in the light of a lamp.",
  },
  gold: {
    title: "Liquid gold: stir a pool of molten metal",
    description: "Stir liquid gold, silver, copper or black metal and watch it fold under studio lights. A live fluid simulation, made for touch.",
    picture: "Folds of liquid gold with bright studio reflections.",
  },
  marbling: {
    title: "Paper marbling: drop, comb and swirl paint",
    description: "Make Ebru paper marbling on your screen. Drop paint on water, pull a needle through it and comb it into feathers, waves and swirls.",
    picture: "Marbled paper with combed feathers of blue, red, cream and orange paint.",
  },
  giant: {
    title: "Gas giant: stir the storms of Jupiter",
    description: "Watch opposite winds tear the clouds of Jupiter, Saturn or Neptune into streaks. Tap the planet to start a storm of your own.",
    picture: "A banded gas planet with a great red storm, lit from the left.",
  },
  tunnel: {
    title: "Wind tunnel: see air flow around a wing",
    description: "Move a cylinder, wing, plate or square through the wind. Threads of smoke show the eddies that break off behind it, live in your browser.",
    picture: "Coloured threads of smoke rolling into eddies behind a cylinder.",
  },
  bay: {
    title: "Glowing bay: light up the sea with your cursor",
    description: "Move your cursor or finger through a bay at night. Plankton flash blue along its path, ripples spread and the light falls on stones and rocks.",
    picture: "A dark bay at dusk with a bright blue trail of glowing plankton in the water.",
  },
  ribbed: {
    title: "Ribbed glass: bend soft colours with your finger",
    description: "Soft colours drift behind a pane of ribbed glass that bends them into stripes. Drag to pull the colour, tap for a ripple, and turn the ribs.",
    picture: "Violet and cream colours seen through diagonal ribbed glass.",
  },
  rings: {
    title: "Linked rings: spin chrome that never touches",
    description: "Tap to spin linked chrome rings under bands of blue, white and orange light. Turn them, add more links and watch the reflections flow.",
    picture: "Two linked chrome rings with blue and orange reflections inside a dial.",
  },
  interference: {
    title: "Interference: place waves and watch them cancel",
    description: "Tap to add sources of waves and drag them around. See where the waves add up and where they cancel out, live in glowing blue light.",
    picture: "Glowing blue beams where waves from two sources add up.",
  },
  lathe: {
    title: "Grooved ball: turned metal that opens and closes",
    description: "Turn a grooved metal ball in dark blue light. Its grooves open and close as it tumbles, and a tap sends a wave through all of them.",
    picture: "A grooved metal ball with blue and violet reflections inside a dial.",
  },
  galaxy: {
    title: "Collide two galaxies in your browser",
    description: "Watch up to 262,144 stars pull into long tails as two spinning galaxies pass and merge. Tap to drop a black hole among them.",
    picture: "Two spiral galaxies pulling tails of stars out of each other.",
  },
  hole: {
    title: "Black hole: watch gravity bend light",
    description: "Fly around a black hole whose gravity bends the light of its glowing disk. Tap to drop in a hot clump and watch it spiral in.",
    picture: "A black hole ringed by a fiery disk that gravity bends over its top.",
  },
}

export const pathOf = (id: string) => (id === HOME ? "/" : "/" + id)
