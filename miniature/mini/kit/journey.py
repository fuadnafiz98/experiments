"""The ivory railcar that travels through the Mount Fuji film."""

from __future__ import annotations

import math

from .. import rolling
from ..geometry import place


def railcar(lamps="head", inside=2.0, power=1.0):
    """Return the two cars of the KiHa 47 and their length. lamps is head for white lights in front or tail for red ones."""
    sheet = rolling.spec("kiha_47_kyushu")
    for item in sheet["cars"]["head"]["fittings"]:
        if item["part"] != "lamp" or lamps == "tail":
            continue
        if item["at"][2] > 3 or item["at"][2] < 1.5:
            item.update(color="#fff0cf", power=22.0 * power)
        else:
            item.update(color="#8c1a10", power=0.0)
    cars = rolling.train(sheet, interior={"light": inside})
    return cars, 2 * sheet["cars"]["head"]["length"] + sheet["gap"]


def drive(stage, cars, path, front, lift=0.309, base=14.0, beams=0.0):
    """Run the cars along a path. front(t) is how far the nose has come, in metres along the path.

    beams is how bright the headlights look through the lens.
    """
    nose = None
    for offset, turned, body, extra in cars:

        def motion(t, offset=offset, turned=turned):
            at, heading = path.pose(front(t) + offset, base)
            return (at[0], at[1], at[2] + lift), (0.1 * math.sin(2.1 * t + offset), 0.0, heading + (180 if turned else 0))

        for mesh in (body, extra):
            if mesh is not None:
                obj = stage.move(place(mesh), motion)
                nose = nose or obj
    for side in (-1, 1) if beams else ():
        stage.lamp((10.42, side * 1.1, 1.44), "#fff0cf", beams, 0.15, nose)
        stage.lamp((10.33, side * 1.0, 3.17), "#fff0cf", beams, 0.17, nose)


def slow(start, speed, stop=None):
    """Return a travel function. The train brakes evenly and stands still after stop seconds."""

    def front(t):
        if stop is None:
            return start + speed * t
        u = min(t, stop)
        return start + speed * (u - u * u / (2 * stop))

    return front
