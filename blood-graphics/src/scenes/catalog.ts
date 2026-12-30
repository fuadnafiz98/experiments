import { STOCKS } from "./toolpath"
import { METALS, RECIPES } from "./alloys"
import { TESTS } from "./rig"
import { PARTS } from "./solid"

/** Where a setting stands around the picture. Settings without a place share the panel at the bottom. */
type Place = "left" | "right" | "top" | "pictures" | "chart"

export type Setting =
  | { kind: "range"; key: string; label: string; min: number; max: number; step: number; value: number; unit?: string; extra?: boolean; place?: Place }
  | { kind: "choice"; key: string; label: string; options: string[]; value: number; extra?: boolean; place?: Place }
  | { kind: "toggle"; key: string; label: string; value: number; extra?: boolean }
  | { kind: "action"; key: string; label: string }

export type SceneInfo = { id: string; name: string; about: string; tap: string; settings: Setting[] }

export const PALETTES = ["Natural", "Prism", "Neon", "Ember", "Aurora", "Acid"]

/** The surroundings of a lit scene. */
const room = (extra: boolean): Setting => ({ kind: "choice", key: "room", label: "Room", options: ["Studio", "Workshop"], value: 0, extra })

export const SCENES: SceneInfo[] = [
  {
    id: "lab",
    name: "Test lab",
    about: "Break metal the way a quality lab does. The metal stretches, yields and tears, and the pieces fall and bounce.",
    tap: "Tap the specimen to strike it. Drag Load to pull by hand.",
    settings: [
      { kind: "choice", key: "test", label: "Test", options: TESTS, value: 0, place: "pictures" },
      { kind: "choice", key: "metal", label: "Material", options: METALS.map((metal) => metal.name), value: 1, place: "top" },
      { kind: "range", key: "load", label: "Load", min: 0, max: 100, step: 1, value: 0, unit: "%", place: "right" },
      { kind: "range", key: "temperature", label: "Heat", min: 20, max: 450, step: 10, value: 20, unit: " °C", place: "left" },
      { kind: "choice", key: "view", label: "Show", options: ["Metal", "Chrome", "Stress", "Damage", "Thermal", "X-ray"], value: 0, place: "pictures" },
      { kind: "choice", key: "graph", label: "Graph", options: ["Curve", "True stress", "Metals"], value: 0, place: "chart" },
      room(true),
      { kind: "action", key: "again", label: "New specimen" },
      { kind: "toggle", key: "repeat", label: "Repeat", value: 1, extra: true },
    ],
  },
  {
    id: "solver",
    name: "Stress solver",
    about: "See where a part breaks before you build it. Yellow metal is at its limit. The part is split into small elements and the forces on all of them are balanced, which engineers call finite elements. The clamps hold the plate, so heat that cannot make it longer squeezes it.",
    tap: "Raise Load until the marked spot turns yellow.",
    settings: [
      { kind: "choice", key: "part", label: "Part", options: PARTS, value: 0, place: "pictures" },
      { kind: "choice", key: "view", label: "Show", options: ["Stress", "Pull or push", "Damage"], value: 0, place: "pictures" },
      { kind: "range", key: "temperature", label: "Heat", min: 20, max: 450, step: 10, value: 20, unit: " °C", place: "left" },
      { kind: "range", key: "load", label: "Load", min: 0, max: 100, step: 1, value: 8, unit: "%", place: "right" },
      { kind: "choice", key: "metal", label: "Material", options: METALS.map((metal) => metal.name), value: 1, place: "top" },
      { kind: "range", key: "size", label: "Size of the hole, cut or beam", min: 10, max: 60, step: 5, value: 40, unit: "%", extra: true },
      { kind: "choice", key: "graph", label: "Graph", options: ["Where", "Force", "Point"], value: 0, place: "chart" },
      { kind: "toggle", key: "mesh", label: "Elements", value: 1, extra: true },
      { kind: "range", key: "grow", label: "Movement", min: 1, max: 20, step: 1, value: 8, unit: "×", extra: true },
      room(true),
      { kind: "action", key: "again", label: "New part" },
    ],
  },
  {
    id: "milling",
    name: "Milling",
    about: "A machine cuts a part from a metal block. A flat tool clears the metal in layers, then a round tool finishes the surface along a path that never cuts too deep.",
    tap: "Tap the block to drill a hole. Choose By hand to cut with your pointer.",
    settings: [
      { kind: "choice", key: "part", label: "Part", options: ["Turbine", "Ripples", "Bracket", "By hand"], value: 0 },
      { kind: "choice", key: "metal", label: "Metal", options: STOCKS.map((stock) => stock.name), value: 0 },
      { kind: "range", key: "speed", label: "Time", min: 1, max: 60, step: 1, value: 20, unit: "× faster" },
      { kind: "range", key: "depth", label: "Depth by hand", min: 1, max: 16, step: 1, value: 6, unit: " mm" },
      { kind: "choice", key: "tool", label: "Tool by hand", options: ["Flat", "Round"], value: 1, extra: true },
      room(true),
      { kind: "action", key: "reset", label: "New block" },
    ],
  },
  {
    id: "rotor",
    name: "Rotor",
    about: "A shaft with discs, like the one in a turbine. The smallest uneven weight shakes it, most of all at its critical speeds. The motion is shown 60 times slower and enlarged.",
    tap: "Tap a disc to add a small weight, then press Balance.",
    settings: [
      { kind: "range", key: "speed", label: "Speed", min: 0, max: 12000, step: 100, value: 3000, unit: " rpm" },
      { kind: "choice", key: "discs", label: "Discs", options: ["One", "Two", "Three"], value: 1 },
      { kind: "choice", key: "bearings", label: "Bearings", options: ["Soft", "Medium", "Stiff"], value: 1 },
      { kind: "range", key: "damping", label: "Damping", min: 5, max: 100, step: 5, value: 25, unit: "%" },
      { kind: "action", key: "balance", label: "Balance" },
      { kind: "range", key: "grow", label: "Movement", min: 10, max: 400, step: 10, value: 150, unit: "×", extra: true },
      room(true),
    ],
  },
  {
    id: "atoms",
    name: "Atoms",
    about: "Aluminium, magnesium and Mg17Al12 atoms that move by the forces between them, about two trillion times slower than in real metal.",
    tap: "Tap to shoot at the crystal. Heat it past its melting point to melt it.",
    settings: [
      { kind: "choice", key: "structure", label: "Structure", options: ["Al", "Mg", "Mg17Al12"], value: 0 },
      { kind: "range", key: "temperature", label: "Temperature", min: 20, max: 900, step: 10, value: 240, unit: " °C" },
      { kind: "range", key: "speed", label: "Speed", min: 10, max: 200, step: 10, value: 100, unit: "%" },
      { kind: "range", key: "focus", label: "Blur of far dots", min: 0, max: 100, step: 1, value: 40, unit: "%", extra: true },
      { kind: "choice", key: "look", label: "Look", options: ["Metal", "Dots"], value: 0 },
      { kind: "toggle", key: "bonds", label: "Bonds between dots", value: 1, extra: true },
      { kind: "toggle", key: "measure", label: "Measurements", value: 1, extra: true },
      { kind: "toggle", key: "cycle", label: "Cycle structures", value: 1, extra: true },
      { kind: "action", key: "again", label: "New crystal" },
      room(true),
    ],
  },
  {
    id: "slip",
    name: "Al-Mg-Si",
    about: "Metal bends when lines of slipped atoms move. Ageing grows Mg5Si6 needles that stop them.",
    tap: "Tap to place a needle. Push harder until the lines break through.",
    settings: [
      { kind: "choice", key: "recipe", label: "Alloy", options: RECIPES.map((recipe) => recipe.name), value: 1 },
      { kind: "range", key: "push", label: "Push", min: 0, max: 400, step: 5, value: 180, unit: " MPa" },
      { kind: "range", key: "hours", label: "Ageing", min: 0, max: 48, step: 0.5, value: 8, unit: " h" },
      { kind: "range", key: "mg", label: "Magnesium", min: 0, max: 1.5, step: 0.05, value: 1, unit: "%" },
      { kind: "range", key: "si", label: "Silicon", min: 0, max: 1.5, step: 0.05, value: 0.6, unit: "%" },
      { kind: "range", key: "celsius", label: "Oven", min: 120, max: 240, step: 5, value: 175, unit: " °C" },
      { kind: "action", key: "clear", label: "Remove my needles" },
      room(true),
    ],
  },
  {
    id: "chimes",
    name: "Chimes",
    about: "Ten bars of the same size, each a pure element. Stiffness and density set the pitch, and losses inside the metal set how long it rings.",
    tap: "Tap a bar to hear it. Tap its end or its middle for a different tone.",
    settings: [
      { kind: "range", key: "length", label: "Length", min: 100, max: 300, step: 10, value: 180, unit: " mm" },
      { kind: "range", key: "thick", label: "Thickness", min: 4, max: 20, step: 1, value: 10, unit: " mm" },
      { kind: "toggle", key: "tune", label: "Play by itself", value: 0 },
      room(true),
    ],
  },
  {
    id: "dendrites",
    name: "Dendrites",
    about: "Metal freezing from the melt.",
    tap: "Tap the melt to start a crystal.",
    settings: [
      { kind: "choice", key: "view", label: "View", options: ["Crystal", "Thermal", "Neon"], value: 0 },
      { kind: "choice", key: "metal", label: "Metal", options: ["Aluminium", "Magnesium"], value: 1 },
      { kind: "range", key: "crystals", label: "Crystals", min: 1, max: 24, step: 1, value: 5 },
      { kind: "range", key: "cooling", label: "Cooling", min: 0, max: 100, step: 1, value: 20, unit: "%" },
      { kind: "range", key: "speed", label: "Speed", min: 1, max: 8, step: 1, value: 4, unit: "×" },
      { kind: "action", key: "restart", label: "Melt again" },
    ],
  },
  {
    id: "gyroid",
    name: "Gyroid",
    about: "A porous metal lattice with walls that grow thicker towards the top.",
    tap: "Tap to send a pressure wave through the metal.",
    settings: [
      { kind: "choice", key: "kind", label: "Lattice", options: ["Gyroid", "Diamond", "Primitive"], value: 0 },
      { kind: "choice", key: "form", label: "Shape", options: ["Cube", "Sphere", "Cylinder"], value: 1 },
      { kind: "range", key: "cells", label: "Cells", min: 1, max: 5, step: 0.25, value: 2.5 },
      { kind: "range", key: "wall", label: "Wall thickness", min: 0, max: 100, step: 1, value: 22, unit: "%" },
      { kind: "range", key: "grade", label: "Grading", min: 0, max: 100, step: 1, value: 70, unit: "%" },
    ],
  },
  {
    id: "orbitals",
    name: "Orbitals",
    about: "Electron clouds of the hydrogen atom. Colour shows the phase of the wave.",
    tap: "Tap for the next orbital.",
    settings: [
      { kind: "choice", key: "state", label: "Orbital", options: ["2p", "3d", "4d", "4f", "5f", "6g"], value: 3 },
      { kind: "range", key: "density", label: "Density", min: 5, max: 100, step: 1, value: 50, unit: "%" },
      { kind: "toggle", key: "cut", label: "Cut open", value: 0 },
      { kind: "toggle", key: "cycle", label: "Cycle orbitals", value: 1, extra: true },
    ],
  },
  {
    id: "flow",
    name: "Flow",
    about: "Particles following chaotic flows. Every particle moves by the equations of the selected shape.",
    tap: "Tap to blast the particles apart.",
    settings: [
      { kind: "choice", key: "shape", label: "Shape", options: ["Aizawa", "Thomas", "Halvorsen", "Lorenz", "Dadras"], value: 0 },
      { kind: "range", key: "particles", label: "Particles", min: 32, max: 512, step: 16, value: 192, unit: "k" },
      { kind: "range", key: "speed", label: "Speed", min: 0, max: 200, step: 5, value: 80, unit: "%" },
      { kind: "range", key: "trails", label: "Trails", min: 0, max: 100, step: 1, value: 70, unit: "%" },
      { kind: "range", key: "focus", label: "Depth blur", min: 0, max: 100, step: 1, value: 45, unit: "%", extra: true },
      { kind: "toggle", key: "cycle", label: "Cycle shapes", value: 1, extra: true },
    ],
  },
  {
    id: "liquid",
    name: "Liquid metal",
    about: "A floating drop of molten metal, held round by its surface tension. Labs time this swing to measure the tension.",
    tap: "Tap to poke the drop. Hold to pull on it.",
    settings: [
      { kind: "choice", key: "metal", label: "Metal", options: ["Al", "Mg", "Cu", "Fe", "Ga", "Hg"], value: 0 },
      { kind: "range", key: "size", label: "Drop radius", min: 2, max: 15, step: 0.5, value: 5, unit: " mm" },
      { kind: "range", key: "slow", label: "Slow motion", min: 5, max: 100, step: 5, value: 25, unit: "×" },
      { kind: "toggle", key: "poke", label: "Poke by itself", value: 1, extra: true },
      { kind: "range", key: "film", label: "Oxide film", min: 0, max: 100, step: 1, value: 6, unit: "%" },
      { kind: "toggle", key: "points", label: "Show mesh points", value: 0, extra: true },
    ],
  },
  {
    id: "ink",
    name: "Ink",
    about: "Glowing ink in a swirling fluid.",
    tap: "Drag to stir. Tap to drop ink.",
    settings: [
      { kind: "range", key: "swirl", label: "Swirl", min: 0, max: 100, step: 1, value: 45, unit: "%" },
      { kind: "range", key: "last", label: "Ink lasts", min: 0, max: 100, step: 1, value: 60, unit: "%" },
      { kind: "toggle", key: "drift", label: "Stir by itself", value: 1, extra: true },
      { kind: "action", key: "clear", label: "Clear" },
    ],
  },
  {
    id: "soap",
    name: "Soap film",
    about: "A film of soapy water thinner than a hair. Its colours are not dye: light bounces off both faces, and each thickness cancels another colour. The film goes dark where it is thinnest.",
    tap: "Drag to stir the film. Tap to blow on it.",
    settings: [
      { kind: "range", key: "thickness", label: "Thickness", min: 100, max: 1000, step: 10, value: 420, unit: " nm" },
      { kind: "range", key: "swirl", label: "Swirl", min: 0, max: 100, step: 1, value: 35, unit: "%" },
      { kind: "range", key: "drain", label: "Gravity", min: 0, max: 100, step: 1, value: 45, unit: "%" },
      { kind: "toggle", key: "drift", label: "Stir by itself", value: 1, extra: true },
      { kind: "action", key: "fresh", label: "New film" },
    ],
  },
  {
    id: "flames",
    name: "Flame test",
    about: "Six burners, each with the salt of another metal. Labs tell metals apart by these colours. The flames are a fluid that rises because it is hot.",
    tap: "Drag to blow on the flames. Tap for a fireball.",
    settings: [
      { kind: "choice", key: "salt", label: "Metal", options: ["All", "Li", "Na", "K", "Cu", "Sr", "Ba"], value: 0 },
      { kind: "range", key: "gas", label: "Gas", min: 10, max: 100, step: 1, value: 55, unit: "%" },
      { kind: "range", key: "swirl", label: "Flicker", min: 0, max: 100, step: 1, value: 45, unit: "%" },
    ],
  },
  {
    id: "convection",
    name: "Convection",
    about: "A hot melt in a pan. Fluid warms at the bottom, rises, cools at the top and sinks again.",
    tap: "Drag to stir. Tap to drop in a hot spot.",
    settings: [
      { kind: "range", key: "heat", label: "Heat", min: 5, max: 100, step: 1, value: 50, unit: "%" },
      { kind: "range", key: "swirl", label: "Swirl", min: 0, max: 100, step: 1, value: 30, unit: "%" },
      { kind: "action", key: "again", label: "Start again" },
    ],
  },
  {
    id: "patterns",
    name: "Living patterns",
    about: "Two chemicals that feed on each other draw the patterns of corals and animal skins. A slow flow keeps them moving.",
    tap: "Drag to paint. Tap to plant a ring.",
    settings: [
      { kind: "choice", key: "kind", label: "Pattern", options: ["Coral", "Maze", "Spots", "Holes", "Worms"], value: 0 },
      { kind: "range", key: "stir", label: "Flow", min: 0, max: 100, step: 1, value: 30, unit: "%" },
      { kind: "range", key: "speed", label: "Growth", min: 1, max: 20, step: 1, value: 10, unit: "×" },
      { kind: "action", key: "again", label: "Start again" },
    ],
  },
  {
    id: "smoke",
    name: "Smoke",
    about: "Coloured smoke that rises, curls and shades itself from a lamp at the top left.",
    tap: "Drag to wave the smoke away. Tap for a puff.",
    settings: [
      { kind: "range", key: "amount", label: "Smoke", min: 10, max: 100, step: 1, value: 55, unit: "%" },
      { kind: "range", key: "swirl", label: "Swirl", min: 0, max: 100, step: 1, value: 40, unit: "%" },
      { kind: "range", key: "rise", label: "Rise", min: 0, max: 100, step: 1, value: 45, unit: "%" },
      { kind: "action", key: "clear", label: "Clear" },
    ],
  },
  {
    id: "gold",
    name: "Liquid gold",
    about: "A pool of molten metal folding over itself under studio lights.",
    tap: "Drag to stir the metal. Tap to make a splash.",
    settings: [
      { kind: "choice", key: "metal", label: "Metal", options: ["Gold", "Silver", "Copper", "Black"], value: 0 },
      { kind: "range", key: "folds", label: "Folds", min: 10, max: 100, step: 1, value: 45, unit: "%" },
      { kind: "range", key: "swirl", label: "Swirl", min: 0, max: 100, step: 1, value: 15, unit: "%" },
      { kind: "toggle", key: "drift", label: "Stir by itself", value: 1, extra: true },
    ],
  },
  {
    id: "marbling",
    name: "Marbling",
    about: "Paint floating on water, as in the Turkish art of Ebru. Every drop pushes the others aside without mixing, and combs pull them into feathers.",
    tap: "Tap to drop paint. Drag to pull a needle through it.",
    settings: [
      { kind: "choice", key: "comb", label: "Comb", options: ["None", "Feathers", "Waves", "Swirls"], value: 1 },
      { kind: "range", key: "size", label: "Drop size", min: 10, max: 100, step: 1, value: 50, unit: "%" },
      { kind: "toggle", key: "auto", label: "Paint by itself", value: 1, extra: true },
      { kind: "action", key: "fresh", label: "New sheet" },
    ],
  },
  {
    id: "giant",
    name: "Gas giant",
    about: "Winds blow in opposite directions on a planet of gas, tear its clouds into streaks and keep its great storm turning.",
    tap: "Tap to start a storm. Drag to stir the clouds.",
    settings: [
      { kind: "choice", key: "planet", label: "Planet", options: ["Jupiter", "Saturn", "Neptune"], value: 0 },
      { kind: "range", key: "wind", label: "Wind", min: 0, max: 100, step: 1, value: 50, unit: "%" },
      { kind: "range", key: "storms", label: "Storms", min: 0, max: 100, step: 1, value: 50, unit: "%" },
    ],
  },
  {
    id: "tunnel",
    name: "Wind tunnel",
    about: "Threads of smoke show how air flows around a body. Behind it, eddies break off on one side and then the other: a Kármán vortex street.",
    tap: "Drag to move the body through the wind.",
    settings: [
      { kind: "choice", key: "body", label: "Body", options: ["Cylinder", "Wing", "Plate", "Square"], value: 0 },
      { kind: "choice", key: "view", label: "Show", options: ["Smoke", "Spin", "Speed"], value: 0 },
      { kind: "range", key: "wind", label: "Wind", min: 10, max: 100, step: 1, value: 55, unit: "%" },
      { kind: "range", key: "angle", label: "Angle", min: -40, max: 40, step: 1, value: 12, unit: "°" },
    ],
  },
  {
    id: "bay",
    name: "Glowing bay",
    about: "A bay at night, full of plankton that flash when the water moves. Real ones do this to startle whatever wants to eat them.",
    tap: "Move through the water to make it glow. Tap to splash and turn the sound on.",
    settings: [
      { kind: "choice", key: "species", label: "Light", options: ["Blue", "Green", "Violet"], value: 0 },
      { kind: "range", key: "glow", label: "Glow", min: 10, max: 100, step: 1, value: 60, unit: "%" },
      { kind: "range", key: "fade", label: "Fades in", min: 1, max: 12, step: 1, value: 4, unit: " s" },
      { kind: "range", key: "waves", label: "Waves", min: 0, max: 100, step: 1, value: 50, unit: "%" },
      { kind: "toggle", key: "swim", label: "Fish swim by", value: 1, extra: true },
      { kind: "toggle", key: "follow", label: "Look around with the pointer", value: 1, extra: true },
    ],
  },
  {
    id: "ribbed",
    name: "Ribbed glass",
    about: "Soft colours drift behind a pane of ribbed glass. Every rib is a lens that bends them. After a motion poster by Joshua Guo.",
    tap: "Drag to pull colour behind the glass. Tap for a ripple.",
    settings: [
      { kind: "range", key: "ribs", label: "Ribs", min: 8, max: 80, step: 1, value: 40 },
      { kind: "range", key: "bend", label: "Bending", min: 0, max: 100, step: 1, value: 40, unit: "%" },
      { kind: "range", key: "angle", label: "Angle", min: -90, max: 90, step: 1, value: -27, unit: "°" },
      { kind: "range", key: "speed", label: "Speed", min: 0, max: 100, step: 1, value: 45, unit: "%" },
    ],
  },
  {
    id: "rings",
    name: "Linked rings",
    about: "Chrome rings that pass through each other and never touch, under bands of coloured light. After a motion poster by Joshua Guo.",
    tap: "Tap to spin the rings. Drag to turn the view.",
    settings: [
      { kind: "choice", key: "count", label: "Rings", options: ["Two", "Three", "Four"], value: 0 },
      { kind: "range", key: "thickness", label: "Thickness", min: 0, max: 80, step: 1, value: 60, unit: "%" },
      { kind: "range", key: "bands", label: "Light bands", min: 0, max: 100, step: 1, value: 45, unit: "%" },
      { kind: "range", key: "spin", label: "Speed", min: 0, max: 100, step: 1, value: 30, unit: "%" },
    ],
  },
  {
    id: "interference",
    name: "Interference",
    about: "Waves from every source add up in some places and cancel out in others. After a motion poster by Joshua Guo.",
    tap: "Tap to add a source. Drag to move the nearest one.",
    settings: [
      { kind: "range", key: "wavelength", label: "Wavelength", min: 5, max: 50, step: 1, value: 18, unit: "%" },
      { kind: "range", key: "ripple", label: "Ripple", min: 0, max: 100, step: 1, value: 60, unit: "%" },
      { kind: "range", key: "sweep", label: "Sweep", min: 0, max: 100, step: 1, value: 45, unit: "%" },
      { kind: "toggle", key: "marks", label: "Show sources", value: 1, extra: true },
      { kind: "action", key: "reset", label: "Start again" },
    ],
  },
  {
    id: "lathe",
    name: "Grooved ball",
    about: "A turned metal ball whose grooves open and close as it tumbles. After a motion poster by Joshua Guo.",
    tap: "Tap to send a wave through the grooves. Drag to turn the ball.",
    settings: [
      { kind: "range", key: "grooves", label: "Grooves", min: 4, max: 40, step: 1, value: 20 },
      { kind: "range", key: "depth", label: "Depth", min: 0, max: 100, step: 1, value: 45, unit: "%" },
      { kind: "range", key: "spin", label: "Speed", min: 0, max: 100, step: 1, value: 45, unit: "%" },
      { kind: "range", key: "bands", label: "Light bands", min: 0, max: 100, step: 1, value: 40, unit: "%", extra: true },
      { kind: "toggle", key: "breathe", label: "Open and close", value: 1, extra: true },
    ],
  },
  {
    id: "galaxy",
    name: "Galaxies",
    about: "Two spinning galaxies that collide and pull tails out of each other.",
    tap: "Tap to drop a black hole that pulls the stars.",
    settings: [
      { kind: "range", key: "stars", label: "Stars", min: 32, max: 256, step: 16, value: 128, unit: "k" },
      { kind: "range", key: "speed", label: "Speed", min: 0, max: 200, step: 5, value: 100, unit: "%" },
      { kind: "action", key: "again", label: "Collide again" },
    ],
  },
  {
    id: "hole",
    name: "Black hole",
    about: "Light bent by gravity, from a table of light paths. Scroll to move closer.",
    tap: "Tap to drop a hot clump into the disk and watch it spiral in.",
    settings: [
      { kind: "range", key: "disk", label: "Disk size", min: 5, max: 16, step: 0.5, value: 11 },
      { kind: "range", key: "glow", label: "Disk brightness", min: 0, max: 200, step: 5, value: 100, unit: "%" },
      { kind: "range", key: "speed", label: "Speed", min: 0, max: 300, step: 10, value: 100, unit: "%" },
    ],
  },
]
