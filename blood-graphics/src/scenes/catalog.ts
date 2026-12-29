export type Setting =
  | { kind: "range"; key: string; label: string; min: number; max: number; step: number; value: number; unit?: string }
  | { kind: "choice"; key: string; label: string; options: string[]; value: number }
  | { kind: "toggle"; key: string; label: string; value: number }
  | { kind: "action"; key: string; label: string }

export type SceneInfo = { id: string; name: string; about: string; settings: Setting[] }

export const PALETTES = ["Prism", "Neon", "Ember", "Aurora", "Acid"]

export const SCENES: SceneInfo[] = [
  {
    id: "atoms",
    name: "Atoms",
    about: "Real aluminium, magnesium and Mg17Al12 lattices. Heat a crystal past its melting point to break it.",
    settings: [
      { kind: "choice", key: "structure", label: "Structure", options: ["Al", "Mg", "Mg17Al12"], value: 0 },
      { kind: "range", key: "temperature", label: "Temperature", min: 20, max: 900, step: 10, value: 240, unit: " °C" },
      { kind: "range", key: "focus", label: "Depth blur", min: 0, max: 100, step: 1, value: 40, unit: "%" },
      { kind: "toggle", key: "bonds", label: "Bonds", value: 1 },
      { kind: "toggle", key: "measure", label: "Measurements", value: 1 },
      { kind: "toggle", key: "cycle", label: "Cycle structures", value: 1 },
    ],
  },
  {
    id: "dendrites",
    name: "Dendrites",
    about: "Metal freezing from the melt. Click the surface to start a new crystal.",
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
    settings: [
      { kind: "choice", key: "state", label: "Orbital", options: ["2p", "3d", "4d", "4f", "5f", "6g"], value: 3 },
      { kind: "range", key: "density", label: "Density", min: 5, max: 100, step: 1, value: 50, unit: "%" },
      { kind: "toggle", key: "cut", label: "Cut open", value: 0 },
      { kind: "toggle", key: "cycle", label: "Cycle orbitals", value: 1 },
    ],
  },
  {
    id: "flow",
    name: "Flow",
    about: "Particles following chaotic flows. Every particle moves by the equations of the selected shape.",
    settings: [
      { kind: "choice", key: "shape", label: "Shape", options: ["Aizawa", "Thomas", "Halvorsen", "Lorenz", "Dadras"], value: 0 },
      { kind: "range", key: "particles", label: "Particles", min: 32, max: 512, step: 16, value: 192, unit: "k" },
      { kind: "range", key: "speed", label: "Speed", min: 0, max: 200, step: 5, value: 80, unit: "%" },
      { kind: "range", key: "trails", label: "Trails", min: 0, max: 100, step: 1, value: 70, unit: "%" },
      { kind: "range", key: "focus", label: "Depth blur", min: 0, max: 100, step: 1, value: 45, unit: "%" },
      { kind: "toggle", key: "cycle", label: "Cycle shapes", value: 1 },
    ],
  },
  {
    id: "liquid",
    name: "Liquid metal",
    about: "Drops of molten metal that merge and split. Move the pointer to pull them.",
    settings: [
      { kind: "range", key: "drops", label: "Drops", min: 4, max: 24, step: 1, value: 16 },
      { kind: "range", key: "film", label: "Oxide film", min: 0, max: 100, step: 1, value: 60, unit: "%" },
      { kind: "toggle", key: "points", label: "Show mesh points", value: 0 },
    ],
  },
  {
    id: "hole",
    name: "Black hole",
    about: "Light bent by gravity, from a table of light paths. Scroll to move closer.",
    settings: [
      { kind: "range", key: "disk", label: "Disk size", min: 5, max: 16, step: 0.5, value: 11 },
      { kind: "range", key: "glow", label: "Disk brightness", min: 0, max: 200, step: 5, value: 100, unit: "%" },
      { kind: "range", key: "speed", label: "Speed", min: 0, max: 300, step: 10, value: 100, unit: "%" },
    ],
  },
]
