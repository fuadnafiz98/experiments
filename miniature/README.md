# Miniature

Build small worlds in 3D and photograph them through a tilt-shift lens, so they look like model railways.

## Set up

```sh
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

Blender comes with the `bpy` package. The first render downloads CC0 textures, skies and plants from [Poly Haven](https://polyhaven.com/license) into `assets/`. FFmpeg is needed for video.

## Render

```sh
python -m mini.render still tram --quality draft
python -m mini.render still tram --quality final
python -m mini.render shot tram --seconds 2 --quality preview
python -m mini.closeup vehicles.tram
```

A draft takes under a minute on four processor cores. A final 1080 x 1920 still takes about ten.

## Make a scene

Add `mini/scenes/NAME.py` with a `build(stage)` function. It sets the lens, the light and the parts, and says what moves. Then run `python -m mini.render still NAME`.

To copy a photograph, give the lens a height, an angle and a field of view. `lens.ground(x, y, z)` returns the place behind a pixel, so you can trace the picture. Read a few blur sizes off the photograph and pass them to `lens.solve` or `lens.tune`, which find the focus and tilt.

## Parts

| File | Contents |
| --- | --- |
| `kit/vehicles.py` | Trams, railcars, cars, fire engines, lorries, excavator, crane |
| `kit/rail.py` | Track, platforms, station roofs, monorail beam, bridge |
| `kit/buildings.py` | Houses, sheds, blocks, lit towers, stone wall |
| `kit/nature.py` | Trees, bushes, grass, rocks |
| `kit/site.py` | People, poles, wires, fences, cones, cabins |
| `materials.py` | `photo` for photographed surfaces, `enamel` for vehicle paint, `glass`, `light`, `matte` |
| `lamps.py` | Small lights drawn as clean blur discs, added with `stage.lamp` |
| `lens.osl` | The tilt-shift lens |
