"""Mix the soundtrack of the film from the recorded ambience and a few made sounds.

Run python -m mini.sound after changing the shot lengths in reel.json.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
RATE = 48000
SOURCE = ROOT / "sound" / "railway.m4a"
PARTS = {"railcar": (0.0, 3.3), "tram": (3.36, 6.6), "night": (6.7, 9.6), "arrival": (6.7, 9.6)}


def _read(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "2", "-ar", str(RATE), "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2).astype(float)


def _ease(count):
    return np.sin(np.linspace(0, np.pi / 2, count))[:, None]


def stretch(part, count, overlap=0.9):
    """Lengthen a recording by overlapping copies of it. Every second copy starts later in the recording."""
    fade = int(overlap * RATE)
    out = part.copy()
    skip = len(part) // 4
    while len(out) < count:
        more = part[skip:]
        joined = out[-fade:] * _ease(fade)[::-1] + more[:fade] * _ease(fade)
        out = np.concatenate([out[:-fade], joined, more[fade:]])
        skip = 0 if skip else len(part) // 4
    return out[:count]


def _band(noise, low, high):
    spectrum = np.fft.rfft(noise)
    at = np.fft.rfftfreq(len(noise), 1 / RATE)
    shape = 1 / (1 + (low / np.maximum(at, 1)) ** 4) / (1 + (at / high) ** 4)
    return np.fft.irfft(spectrum * shape, len(noise))


def bell(tones, long=1.2, fall=3.5):
    """Return a struck bell. tones is a list of (frequency, strength)."""
    t = np.arange(int(long * RATE)) / RATE
    ring = sum(level * np.sin(2 * np.pi * f * t) * np.exp(-fall * (1 + k * 0.6) * t) for k, (f, level) in enumerate(tones))
    return ring * np.minimum(t / 0.002, 1)


def chirps(rng, long=0.5):
    """Return a short run of small bird calls."""
    out = np.zeros(int(long * RATE))
    for _ in range(rng.integers(2, 5)):
        n = int(rng.uniform(0.04, 0.09) * RATE)
        t = np.linspace(0, 1, n)
        pitch = rng.uniform(3200, 4600) * (1 + 0.18 * np.sin(np.pi * t) * rng.choice((-1, 1)))
        at = rng.integers(0, len(out) - n)
        out[at : at + n] += np.sin(2 * np.pi * np.cumsum(pitch) / RATE) * np.sin(np.pi * t) ** 2
    return out


def passing(rng, long, low, high, peak=0.5):
    """Return the rush of something driving past."""
    n = int(long * RATE)
    t = np.linspace(0, 1, n)
    swell = np.exp(-(((t - peak) / 0.2) ** 2)) * np.sin(np.pi * t) ** 0.5
    return _band(rng.normal(0, 1, n), low, high) * swell


def add(out, sound, at, level, side=0.0):
    """Mix a sound in at a time in seconds. side is -1 for left and 1 for right."""
    sound = sound / (np.abs(sound).max() + 1e-9) * level
    start = int(at * RATE)
    end = min(len(out), start + len(sound))
    for k, gain in enumerate((np.sqrt((1 - side) / 2), np.sqrt((1 + side) / 2))):
        out[start:end, k] += sound[: end - start] * gain * 1.414


def mix(plan):
    """Return the whole soundtrack."""
    rng = np.random.default_rng(4)
    source = _read(SOURCE)
    total = sum(s["seconds"] for s in plan["shots"])
    out = np.zeros((round(total * RATE), 2))
    cross = int(0.12 * RATE)
    at = 0.0
    for shot in plan["shots"]:
        name, long = shot["scene"], shot["seconds"]
        first, last = PARTS[name]
        n = min(round(long * RATE) + cross, len(out) - round(at * RATE))
        bed = stretch(source[int(first * RATE) : int(last * RATE)], n)
        bed[:cross] *= _ease(cross)
        bed[-cross:] *= _ease(cross)[::-1]
        start = round(at * RATE)
        out[start : start + n] += bed * (1.25 if name in ("night", "arrival") else 1.0)
        if name == "railcar":
            for when in (0.4, 1.3, 2.7, 3.6, 4.7):
                add(out, chirps(rng), at + when, rng.uniform(0.02, 0.04), rng.uniform(-0.8, 0.8))
        if name == "tram":
            chime = bell([(1180, 1.0), (2360, 0.35), (3190, 0.2)])
            for when in (0.35, 0.7):
                add(out, chime, at + when, 0.07, -0.3)
            add(out, passing(rng, 2.2, 150, 1400), at + 2.2, 0.09, 0.7)
        if name == "night":
            for when, side in ((0.0, -0.5), (1.5, 0.2), (3.0, -0.3)):
                add(out, passing(rng, 2.0, 200, 2600), at + when, 0.08, side)
        if name == "arrival":
            add(out, passing(rng, 2.2, 400, 5200, 0.35), at + 0.3, 0.12, 0.6)
            add(out, passing(rng, 2.2, 400, 5200, 0.4), at + 2.1, 0.09, 0.7)
            add(out, passing(rng, 3.8, 60, 420, 0.4), at, 0.16, -0.2)
            chime = bell([(1180, 1.0), (2360, 0.35), (3190, 0.2)], 1.6, 2.6)
            for when in (3.1, 3.45):
                add(out, chime, at + when, 0.09, -0.1)
        at += long
    fade = int(0.7 * RATE)
    out[-fade:] *= np.linspace(1, 0, fade)[:, None] ** 1.5
    out[: RATE // 10] *= np.linspace(0, 1, RATE // 10)[:, None]
    peak = np.abs(out).max()
    return out * min(1.0, 0.84 / peak)


def main():
    """Write the soundtrack named in reel.json."""
    plan = json.loads((ROOT / "reel.json").read_text(encoding="utf-8"))
    path = ROOT / plan["sound"]
    sound = mix(plan).astype(np.float32).tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ac", "2", "-ar", str(RATE), "-i", "-", "-c:a", "aac", "-b:a", "192k", str(path)], input=sound, check=True)
    print(path)


if __name__ == "__main__":
    main()
