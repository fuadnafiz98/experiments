"""Compose the music of the greens film: slow felt piano, long strings and a far flute over birds and rails.

Run python -m mini.verdant after changing the length of reels/greens.json. Every sound is made here, so
there is no recording to license.
"""

from __future__ import annotations

import json
import subprocess

import numpy as np

from .lullaby import felt, strings
from .music import pitch, room, shakuhachi
from .render import melts
from .sound import RATE, ROOT, _band, add, chirps

BAR = 4.8
CHORDS = [
    ("F2", ("C3", "A3", "E4", "G4")),
    ("C2", ("G2", "E3", "D4", "G4")),
    ("D2", ("A2", "F3", "C4", "E4")),
    ("G2", ("D3", "A3", "C4", "E4")),
    ("F2", ("C3", "A3", "E4", "G4")),
    ("C2", ("G2", "E3", "G3", "D4")),
]
MELODY = [
    (2.4, "C5", 0.55), (3.6, "A4", 0.5),
    (5.4, "G4", 0.55), (7.2, "E4", 0.5), (8.4, "D4", 0.42),
    (10.2, "F4", 0.52), (11.4, "A4", 0.56), (12.6, "C5", 0.6),
    (15.0, "D5", 0.62), (16.8, "C5", 0.5), (18.0, "A4", 0.48),
    (19.8, "G4", 0.55), (21.6, "E4", 0.46),
]


def rails(count, inside, rng):
    """Return the soft rumble and slow double beat of wheels. inside(t) is 1 in the train and 0 far away."""
    t = np.arange(count) / RATE
    near = inside(t)
    out = np.zeros((count, 2))
    for side in (0, 1):
        low = _band(rng.normal(0, 1, count), 35, 170)
        air = _band(rng.normal(0, 1, count), 170, 620)
        out[:, side] = low / np.abs(low).max() * (0.25 + 0.75 * near) + 0.25 * air / np.abs(air).max() * near
    long = int(0.22 * RATE)
    u = np.arange(long) / RATE
    thud = np.sin(2 * np.pi * 62 * u) * np.exp(-u * 24)
    for start in np.arange(0.6, count / RATE - 0.6, 2.3):
        for late, level in ((0.0, 0.5), (0.27, 0.38)):
            k = int((start + late) * RATE)
            out[k : k + long] += (thud * level * (0.12 + 0.88 * near[k]))[: count - k, None]
    return out


def compose(total, spans):
    """Return the music. spans are the seconds between which the lens is inside the train."""
    rng = np.random.default_rng(17)
    n = round(total * RATE)
    dry = np.zeros((n, 2))

    def lay(sound, at, level):
        first = round(at * RATE)
        if first < n:
            part = sound[: n - first]
            dry[first : first + len(part)] += (part if part.ndim == 2 else part[:, None]) * level

    for k, (low, notes) in enumerate(CHORDS):
        at = 0.2 + k * BAR
        lay(felt(pitch(low), rng, 7.0), at, 0.26)
        for step, note in enumerate(notes):
            lay(felt(pitch(note), rng, 7.0), at + 0.6 + step * 0.6 + rng.normal(0, 0.015), 0.14 + 0.02 * rng.random())
        for note in (low[0] + "3", *notes[:3]):
            lay(strings(pitch(note), BAR + 3.0, rng), at - 0.2, 0.034)
    for at, note, level in MELODY:
        lay(felt(pitch(note), rng, 7.0), 0.2 + at + rng.normal(0, 0.015), 0.36 * level)
    for at, note, long in ((9.8, "A4", 3.4), (19.4, "C5", 3.6)):
        lay(shakuhachi(pitch(note), long, rng), at, 0.035)
    out = room(dry, rng, 4.0, 0.46)

    def inside(t):
        first, last = spans
        x = np.clip(np.minimum((t - first) / 1.25, (last - t) / 1.25) + 0.5, 0, 1)
        return x * x * (3 - 2 * x)

    out += rails(n, inside, rng) * 0.03
    leaves = np.stack([_band(rng.normal(0, 1, n), 1800, 6500) for _ in range(2)], 1)
    t = np.arange(n) / RATE
    breeze = 0.6 + 0.4 * np.sin(2 * np.pi * 0.13 * t + 1)
    out += leaves / np.abs(leaves).max() * (breeze * (1 - 0.8 * inside(t)))[:, None] * 0.012
    for at in (0.8, 2.9, 4.6, 17.6, 19.9, 22.0):
        if at < total - 1:
            add(out, chirps(rng), at, 0.007, rng.uniform(-0.8, 0.8))
    fade = int(2.4 * RATE)
    out[-fade:] *= np.cos(np.linspace(0, np.pi / 2, fade))[:, None] ** 1.4
    out[: RATE // 3] *= np.linspace(0, 1, RATE // 3)[:, None]
    return out * 0.7 / np.abs(out).max()


def main():
    """Write the music named in reels/greens.json."""
    plan = json.loads((ROOT / "reels" / "greens.json").read_text(encoding="utf-8"))
    shared = [k / plan["rate"] for k in melts(plan)]
    starts = np.cumsum([0] + [s["seconds"] for s in plan["shots"]])[:-1] - np.cumsum(shared)
    total = float(starts[-1] + plan["shots"][-1]["seconds"])
    within = [k for k, s in enumerate(plan["shots"]) if s["scene"] in ("greencab", "greenseat")]
    spans = starts[within[0]] + shared[within[0]] / 2, starts[within[-1] + 1] + shared[within[-1] + 1] / 2
    path = ROOT / plan["sound"]
    sound = compose(total, spans).astype(np.float32).tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ac", "2", "-ar", str(RATE), "-i", "-", "-c:a", "aac", "-b:a", "256k", str(path)], input=sound, check=True)
    print(path, round(total, 2), "inside", [round(float(v), 2) for v in spans])


if __name__ == "__main__":
    main()
