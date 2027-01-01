"""Compose the music of the Mount Fuji film: a soft felt piano over warm strings, a stream and a wind chime.

Run python -m mini.lullaby after changing the length of reels/journey.json. Every sound is made here, so
there is no recording to license.
"""

from __future__ import annotations

import json
import subprocess

import numpy as np

from .music import pitch, room
from .render import melts
from .sound import RATE, ROOT, _band, add, chirps

BAR = 4.0
CHORDS = [
    ("G2", ("D3", "B3", "F4", "A3")),
    ("D2", ("A2", "F3", "C4", "E3")),
    ("E2", ("B2", "G3", "D4", "F3")),
    ("A2", ("E3", "G3", "D4", "B3")),
    ("B2", ("F3", "A3", "D4", "F4")),
    ("G2", ("D3", "B3", "F4", "D4")),
    ("D2", ("A2", "F3", "E4", "A3")),
]
SHARP = {"F", "C"}
MELODY = [
    (1.0, "A4", 0.62), (2.0, "B4", 0.6), (3.0, "D5", 0.72),
    (4.5, "C5", 0.6), (5.5, "A4", 0.55), (7.0, "F4", 0.5),
    (8.5, "G4", 0.55), (9.5, "B4", 0.6), (10.5, "E5", 0.74), (11.5, "D5", 0.58),
    (13.0, "B4", 0.58), (14.0, "A4", 0.55), (15.0, "E4", 0.5),
    (16.5, "G4", 0.55), (17.5, "B4", 0.58), (18.5, "D5", 0.66), (19.5, "B4", 0.5),
    (20.0, "C5", 0.6), (21.0, "A4", 0.52), (22.0, "F4", 0.5), (23.0, "G4", 0.48),
    (24.0, "F4", 0.6), (25.0, "A4", 0.5), (26.0, "D5", 0.42),
]


def tone(name):
    """Return the frequency of a note in D major, where F and C are sharp."""
    return pitch(name) * (2 ** (1 / 12) if name[0] in SHARP else 1)


def felt(frequency, rng, long=6.0):
    """Press a piano key gently. Felt between hammer and strings leaves only the low, round partials."""
    t = np.arange(int(long * RATE)) / RATE
    out = np.zeros((len(t), 2))
    for k in range(1, 11):
        f = frequency * k * np.sqrt(1 + 0.00035 * k * k)
        if f > 5000:
            break
        level = np.exp(-0.62 * (k - 1)) * np.exp(-((f / 2600) ** 2))
        fall = (0.42 + frequency / 900) * (1 + 0.32 * (k - 1))
        shape = 0.65 * np.exp(-fall * 1.9 * t) + 0.35 * np.exp(-fall * 0.55 * t)
        for side in (0, 1):
            drift = 1 + rng.normal(0, 0.00035)
            out[:, side] += level * shape * np.sin(2 * np.pi * f * drift * t + rng.uniform(0, 0.5))
    knock = _band(rng.normal(0, 1, len(t)), 90, 420) * np.exp(-t * 42)
    out += (0.05 * knock / np.abs(knock).max())[:, None]
    rise = 1 - np.exp(-t / 0.006)
    return out / np.abs(out).max() * (rise * np.minimum((long - t) / 0.8, 1))[:, None]


def strings(frequency, long, rng):
    """Hold a quiet, warm note that swells in and fades away."""
    t = np.arange(int(long * RATE)) / RATE
    out = np.zeros((len(t), 2))
    for voice in range(6):
        wander = 1 + 0.0018 * np.sin(2 * np.pi * rng.uniform(0.12, 0.35) * t + rng.uniform(0, 6)) + rng.normal(0, 0.0014)
        phase = 2 * np.pi * np.cumsum(frequency * wander) / RATE + rng.uniform(0, 6)
        sound = sum(np.sin(k * phase) * np.exp(-0.75 * (k - 1)) for k in range(1, 6))
        pan = voice / 5
        out += sound[:, None] * np.array([np.cos(pan * np.pi / 2), np.sin(pan * np.pi / 2)])
    swell = np.sin(np.clip(t / 1.9, 0, 1) * np.pi / 2) ** 2 * np.sin(np.clip((long - t) / 2.2, 0, 1) * np.pi / 2) ** 2
    return out / 6 * swell[:, None]


def chime(frequency, long=3.5):
    """Touch a small glass wind chime."""
    t = np.arange(int(long * RATE)) / RATE
    parts = ((1.0, 1.0, 1.7), (2.32, 0.35, 3.0), (4.25, 0.1, 5.5))
    return sum(level * np.sin(2 * np.pi * frequency * k * t) * np.exp(-fall * t) for k, level, fall in parts) * np.minimum(t / 0.004, 1)


def stream(count, rng):
    """Let a small brook run in the distance."""
    out = np.zeros((count, 2))
    t = np.arange(count) / RATE
    for side in (0, 1):
        wash = _band(rng.normal(0, 1, count), 350, 1900)
        wave = 1 + 0.25 * np.sin(2 * np.pi * 0.17 * t + side) + 0.15 * np.sin(2 * np.pi * 0.41 * t + 2 * side)
        out[:, side] = wash / np.abs(wash).max() * wave
    return out


def compose(total):
    """Return the music for a film of that many seconds."""
    rng = np.random.default_rng(8)
    n = round(total * RATE)
    dry = np.zeros((n, 2))

    def lay(sound, at, level):
        first = round(at * RATE)
        if first < n:
            part = sound[: n - first]
            dry[first : first + len(part)] += part * level

    for k, (low, notes) in enumerate(CHORDS):
        at = 0.15 + k * BAR
        lay(felt(tone(low), rng), at, 0.3)
        for step, note in enumerate(notes):
            lay(felt(tone(note), rng), at + 0.5 + step * 0.75 + rng.normal(0, 0.012), 0.17 + 0.02 * rng.random())
        for note in (low[0] + "3", *notes[:3]):
            lay(strings(tone(note), BAR + 2.4, rng), at - 0.15, 0.03)
    for at, note, level in MELODY:
        lay(felt(tone(note), rng), 0.15 + at + rng.normal(0, 0.012), 0.4 * level)
    out = room(dry, rng, 3.4, 0.42)
    for at, note, side in ((3.4, "A6", 0.5), (3.75, "D7", 0.6), (11.9, "E7", -0.5), (12.3, "B6", -0.4), (19.4, "D7", 0.4)):
        add(out, chime(tone(note)), at, 0.012, side)
    out += stream(n, rng) * 0.011
    for at in (1.4, 4.4, 8.2):
        add(out, chirps(rng), at, 0.006, rng.uniform(-0.8, 0.8))
    fade = int(1.8 * RATE)
    out[-fade:] *= np.cos(np.linspace(0, np.pi / 2, fade))[:, None] ** 1.4
    out[: RATE // 5] *= np.linspace(0, 1, RATE // 5)[:, None]
    return out * 0.72 / np.abs(out).max()


def main():
    """Write the music named in reels/journey.json."""
    plan = json.loads((ROOT / "reels" / "journey.json").read_text(encoding="utf-8"))
    total = sum(s["seconds"] for s in plan["shots"]) - sum(melts(plan)) / plan["rate"]
    path = ROOT / plan["sound"]
    sound = compose(total).astype(np.float32).tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ac", "2", "-ar", str(RATE), "-i", "-", "-c:a", "aac", "-b:a", "256k", str(path)], input=sound, check=True)
    print(path)


if __name__ == "__main__":
    main()
