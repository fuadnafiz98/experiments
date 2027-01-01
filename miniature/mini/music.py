"""Compose the music of the leaf tunnel film: koto, shakuhachi and singing bowl over birds and rustling leaves.

Run python -m mini.music after changing the length of reels/leaves.json. Everything is made here from
plucked string and breath models, so there is no recording to license.
"""

from __future__ import annotations

import json
import subprocess

import numpy as np

from .sound import RATE, ROOT, _band, add, chirps

NOTES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
BEAT = 0.82
KOTO = [
    (0.0, "D3", 0.7), (0.0, "A3", 0.5), (1.0, "D4", 0.75), (1.5, "E4", 0.6), (2.0, "G4", 0.8), (3.0, "A4", 0.85), (3.5, "G4", 0.45),
    (4.0, "B2", 0.65), (4.0, "E4", 0.7), (5.0, "D4", 0.6), (5.5, "B3", 0.55), (6.0, "G3", 0.6), (6.0, "D4", 0.7), (6.75, "E4", 0.5),
    (7.0, "G4", 0.75), (8.0, "A2", 0.6), (8.0, "B4", 0.8), (8.5, "A4", 0.55), (9.0, "G4", 0.6), (9.5, "E4", 0.5), (10.0, "D3", 0.7), (10.03, "A3", 0.55), (10.07, "D4", 0.65), (10.12, "A4", 0.6),
]
FLUTE = [(2.6, "A4", 2.2), (4.9, "B4", 1.0), (5.9, "A4", 0.8), (6.7, "G4", 1.5), (8.3, "E4", 0.8), (9.1, "D4", 2.6)]


def pitch(name):
    """Return the frequency of a note such as A4."""
    return 440.0 * 2 ** ((NOTES[name[0]] - 9) / 12 + int(name[1:]) - 4)


def koto(frequency, rng, long=4.0):
    """Pluck a silk string. High partials fade first and every partial is a little sharp."""
    t = np.arange(int(long * RATE)) / RATE
    out = np.zeros(len(t))
    for k in range(1, 26):
        f = frequency * k * np.sqrt(1 + 0.00009 * k * k)
        if f > 11000:
            break
        level = abs(np.sin(np.pi * k * 0.13)) / k**1.15
        fall = 0.75 + 0.0011 * f + 0.05 * k
        bend = 1 + 0.004 * np.exp(-t * 30)
        out += level * np.sin(2 * np.pi * f * np.cumsum(bend) / RATE + rng.uniform(0, 0.4)) * (0.75 * np.exp(-fall * t) + 0.25 * np.exp(-fall * 0.35 * t))
    nail = _band(rng.normal(0, 1, len(t)), 1500, 5200) * np.exp(-t * 190)
    out = out / np.abs(out).max() + 0.12 * nail / np.abs(nail).max()
    return out * np.minimum(t / 0.0015, 1) * np.minimum((long - t) / 0.4, 1)


def shakuhachi(frequency, long, rng):
    """Blow a bamboo flute: a soft start from below, late vibrato and breath around the tone."""
    n = int((long + 0.5) * RATE)
    t = np.arange(n) / RATE
    late = np.clip((t - 0.45) / 0.8, 0, 1)
    slide = 1 - 0.028 * np.exp(-t * 9)
    wave = 1 + 0.0065 * late * np.sin(2 * np.pi * 4.7 * t)
    phase = 2 * np.pi * np.cumsum(frequency * slide * wave) / RATE
    tone = np.sin(phase) + 0.22 * np.sin(2 * phase + 0.4) + 0.1 * np.sin(3 * phase) + 0.02 * np.sin(4 * phase)
    breath = _band(rng.normal(0, 1, n), frequency * 0.8, frequency * 3.2)
    breath /= np.abs(breath).max()
    swell = np.minimum(t / 0.22, 1) ** 1.4 * np.clip((long + 0.5 - t) / 0.6, 0, 1) ** 1.3
    return (tone * (1 + 0.1 * late * np.sin(2 * np.pi * 4.7 * t + 1)) + 0.3 * breath * (1 + np.exp(-t * 7))) * swell


def bowl(frequency, long=8.0):
    """Strike a singing bowl."""
    t = np.arange(int(long * RATE)) / RATE
    parts = ((1.0, 1.0, 0.35), (1.0035, 0.7, 0.35), (2.71, 0.4, 0.8), (5.15, 0.13, 1.7))
    return sum(level * np.sin(2 * np.pi * frequency * k * t) * np.exp(-fall * t) for k, level, fall in parts) * np.minimum(t / 0.03, 1)


def room(sound, rng, long=2.6, share=0.33):
    """Add the echo of a wooden hall."""
    n = int(long * RATE)
    t = np.arange(n) / RATE
    out = sound.copy()
    size = len(sound) + n
    for k in (0, 1):
        tail = _band(rng.normal(0, 1, n), 180, 4200) * np.exp(-t * 2.6) * np.minimum(t / 0.02, 1)
        tail /= np.sqrt((tail**2).sum())
        wet = np.fft.irfft(np.fft.rfft(sound.mean(1), size) * np.fft.rfft(tail, size), size)[: len(sound)]
        out[:, k] += share * wet
    return out


def compose(total):
    """Return the music for a film of that many seconds."""
    rng = np.random.default_rng(11)
    n = round(total * RATE)
    tune = np.zeros((n, 2))
    for k, (beat, name, level) in enumerate(KOTO):
        at = 0.25 + beat * BEAT + rng.normal(0, 0.008) * (k > 1)
        if at < total:
            add(tune, koto(pitch(name), rng), at, 0.3 * level, 0.35 * np.sin(pitch(name) / 90))
    for beat, name, beats in FLUTE:
        at = 0.25 + beat * BEAT
        if at < total:
            add(tune, shakuhachi(pitch(name), beats * BEAT, rng), at, 0.115, -0.12)
    add(tune, bowl(146.8), 0.1, 0.09, 0.1)
    add(tune, bowl(110.0), 0.25 + 8 * BEAT, 0.06, -0.1)
    out = room(tune, rng)
    t = np.arange(n) / RATE
    for k, phase in ((0, 0.0), (1, 1.1)):
        gust = 0.55 + 0.45 * np.sin(2 * np.pi * t / 5.2 + phase)
        out[:, k] += 0.05 * _band(rng.normal(0, 1, n), 900, 6500) * gust * 0.35
        out[:, k] += 0.05 * _band(rng.normal(0, 1, n), 40, 170) * 0.9
    for when in (0.9, 2.3, 3.6, 5.6, 6.9, 8.4):
        add(out, chirps(rng), when, rng.uniform(0.012, 0.024), rng.uniform(-0.9, 0.9))
    for when in np.arange(0.7, total - 0.4, 1.9):
        for step in (0.0, 0.21):
            t = np.arange(int(0.16 * RATE)) / RATE
            add(out, _band(rng.normal(0, 1, len(t)), 70, 420) * np.exp(-t * 32), when + step, 0.028, 0.0)
    fade = int(1.3 * RATE)
    out[-fade:] *= np.cos(np.linspace(0, np.pi / 2, fade))[:, None] ** 1.5
    out[: RATE // 20] *= np.linspace(0, 1, RATE // 20)[:, None]
    return out * 0.8 / np.abs(out).max()


def main():
    """Write the music named in reels/leaves.json."""
    plan = json.loads((ROOT / "reels" / "leaves.json").read_text(encoding="utf-8"))
    total = sum(s["seconds"] for s in plan["shots"]) - plan.get("dissolve", 0) * (len(plan["shots"]) - 1)
    path = ROOT / plan["sound"]
    sound = compose(total).astype(np.float32).tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ac", "2", "-ar", str(RATE), "-i", "-", "-c:a", "aac", "-b:a", "256k", str(path)], input=sound, check=True)
    print(path)


if __name__ == "__main__":
    main()
