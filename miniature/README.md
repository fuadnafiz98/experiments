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
python -m mini.render film --quality final
python -m mini.closeup vehicles.tram
```

`film` joins the shots in `reel.json`. The still background of a shot is rendered once and kept with its frames, so a stopped render resumes. Delete `output/frames` after changing a scene.

A draft takes under a minute on four processor cores. A final 1080 x 1920 still takes about ten.

## Make a scene

Write a sheet in `scenes/NAME.json`, then run `python -m mini.render still NAME`. Copy `scenes/railcar.json` to start.

| Key | Contents |
| --- | --- |
| `lens` | Eye, angle, field of view and how much each part of the picture blurs |
| `sky`, `sun` | The light |
| `finish` | Exposure, contrast and colour of the picture |
| `materials`, `plants`, `lines`, `groups` | Named things to use below |
| `add` | The pieces, such as `ground`, `track`, `train`, `home`, `canopy` and `scatter`. `mini/compose.py` describes each one |
| `like`, `also` | Start from another sheet and add pieces to it |

Set `"traced": true` to copy a photograph. A position is then a pixel in a 1080 x 1920 picture, and the lens finds the place on the ground behind it. Write `{"m": [x, y]}` for metres.

A scene with its own movement can be a Python file instead: `mini/scenes/night.py` has a `build(stage)` function.

## Make a train

Write a sheet in `trains/NAME.json`. It works for any country, since it holds only sizes, drawings and parts.

| Key | Contents |
| --- | --- |
| `train` | The order of the cars |
| `body` | Length, width, heights, roof curve and the shape of the nose |
| `livery` | Bands, windows, doors, seams, words and lit displays, drawn on the side, front and roof |
| `fittings` | Coolers, inverters, pantographs, lamps, wipers, couplers and pipes |

Look at it up close with `python -m mini.closetrain NAME --studio`.

## Render with Bloodshot

`python -m mini.plate write SCENE FOLDER` saves a scene for [Bloodshot](https://github.com/anomalyco/bloodshot). Build `bloodshot/miniature.blood` in a Bloodshot checkout and set `MINIATURE_JOB` to the folder. `python -m mini.plate finish SCENE LIGHT.exr OUT.png` then applies the colours. The approach follows [glass-pc-render-bench](https://github.com/ankushKun/glass-pc-render-bench).

## Parts

| File | Contents |
| --- | --- |
| `rolling.py`, `livery.py` | Trains and trams from their sheets |
| `compose.py` | Scenes from their sheets |
| `kit/vehicles.py` | Simple trams and railcars, cars, fire engines, lorries, excavator, crane |
| `kit/rail.py` | Track, platforms, station roofs, monorail beam, bridge |
| `kit/buildings.py` | Houses, sheds, blocks, lit towers, stone wall |
| `kit/homes.py`, `kit/street.py` | Detailed houses, lit shops, signs and street furniture |
| `kit/nature.py` | Trees, bushes, grass, rocks |
| `kit/people.py` | People |
| `kit/site.py` | Poles, wires, fences, cones, cabins |
| `materials.py` | `photo` for photographed surfaces, `enamel` for vehicle paint, `glass`, `light`, `matte` |
| `lamps.py` | Small lights drawn as clean blur discs, added with `stage.lamp` |
| `lens.osl` | The tilt-shift lens |
