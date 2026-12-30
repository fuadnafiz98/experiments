/** What search engines and link previews show for each scene. */
export type Page = { title: string; description: string; picture: string }

export const SITE = "https://viz.fuadnafiz98.com"

/** The scene that the plain address opens. */
export const HOME = "lab"

export const PAGES: Record<string, Page> = {
  lab: {
    title: "Break metal in 3D: an interactive materials test lab",
    description: "Pull, crush, bend, twist and hit aluminium, magnesium and glass until they fail. Then stir ink, light flames and melt crystals in 21 more live scenes.",
    picture: "A yellow hammer with warning stripes tearing a bent aluminium bar, next to the words Break metal in 3D.",
  },
  solver: {
    title: "Stress solver: see where a metal part breaks first",
    description: "Load and heat a plate with a hole, slot or notch, or bend a beam. Live finite elements show the weakest spot, yielding and Mohr's circle in your browser.",
    picture: "An aluminium plate coloured by stress, brightest beside its round hole.",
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
