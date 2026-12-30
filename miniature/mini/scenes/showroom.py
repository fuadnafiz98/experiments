"""Every vehicle and prop side by side, for checking parts."""

from ..geometry import place, terrain
from ..kit import buildings, nature, site, vehicles
from ..materials import ground
from ..stage import Lens


def build(stage):
    """Line up the kit."""
    stage.sky("#5a8fd6", "#e8eef0", 0.8)
    stage.sun(215, 42, 4.2)
    terrain("floor", -200, 200, -100, 300, 20, lambda x, y: x * 0, ground(("#b9b2a4", "#aaa395")))
    row = [
        (vehicles.railcar(), 24), (vehicles.railcar(12, 2.4, 3.6, body="#e8dfae", lower="#2f6b3c", windows=5, doors=2, units=2), 15),
        (vehicles.fire_engine("ladder"), 14), (vehicles.fire_engine("pumper"), 9), (vehicles.fire_engine("rescue"), 9), (vehicles.fire_engine("van"), 7),
        (vehicles.tipper(), 8), (vehicles.dump_truck(), 12), (vehicles.car(), 6),
    ]
    spots = [(-14, 0), (8, 0), (-16, 10), (-3, 10), (6, 10), (14, 10), (-16, 19), (-5, 19), (4, 19)]
    for (part, _), at in zip(row, spots):
        part.object((*at, 0), -28)
    for part in vehicles.excavator():
        part.object((12, 20, 0), -150)
    for part in vehicles.crawler_crane(62, 30):
        part.object((-10, 36, 0), -20)
    buildings.house().object((10, 36, 0), -20)
    site.concrete_ring(band="#4fa843", filled=True).object((0, 30, 0))
    for k, mesh in enumerate((nature.tree(1), nature.conifer(2), nature.bare_tree(3), nature.bush(4), nature.rock(5, 2))):
        place(mesh, (-17 + k * 6, 52, 0))
    for k in range(6):
        site.person(vest="#e87a1a", hat="#f4f4f0").object((-6 + k * 1.3, 5, 0), k * 50)
        site.cone().object((3 + k, 5, 0))
    stage.lens = Lens(eye=(0, -48, 34), target=(0, 17, 0), focus=(0, 12, 0), field=44, aperture=0.15)
