# Miniature

Build small worlds in 3D and photograph them through a tilt-shift lens, so they look like model railways.

## Set up

```sh
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r requirements.txt
source .venv/bin/activate
```

It is made for Linux, Windows and Macs with Apple silicon, and uses an NVIDIA
card or the Mac's graphics chip when there is one. On a Mac, `brew install uv
ffmpeg` installs the tools. [HANDOFF.md](HANDOFF.md) has the steps for a PC with
an NVIDIA card, which has not been tested yet.

Blender comes with the `bpy` package. The first render downloads CC0 textures, skies and plants from [Poly Haven](https://polyhaven.com/license) into `assets/`.

## Render

```sh
python -m mini.render still tram --quality draft
python -m mini.render still tram --quality final
python -m mini.render shot tram --seconds 2 --quality preview
python -m mini.render film --quality draft --together
python -m mini.render film --quality final --together
python -m mini.closeup vehicles.tram
```

`film` joins the shots in `reel.json` with their sound and writes `output/film.mp4`. It renders on the graphics card or chip, and on the processor when there is none. `--together` renders the shots at the same time, which only helps on the processor and needs about 8 GB of memory. The still background of a shot is rendered once and kept with its frames, so a stopped render resumes. Delete `output/frames` after changing a scene.

On an M1 Pro a final film frame takes 10 to 35 seconds on the graphics chip, and about ten times as long on the processor. Blender prints `No module named 'oslquery'` when it renders on the processor, which is harmless.

The sound is mixed from CC0 recordings on Freesound: [163431](https://freesound.org/s/163431/), [254778](https://freesound.org/s/254778/), [729433](https://freesound.org/s/729433/), [417658](https://freesound.org/s/417658/), [833749](https://freesound.org/s/833749/) and [842032](https://freesound.org/s/842032/).

## Make a scene

Write a sheet in `scenes/NAME.json`, then run `python -m mini.render still NAME`. Copy `scenes/railcar.json` to start.

| Key | Contents |
| --- | --- |
| `lens` | Eye, angle, field of view and how much each part of the picture blurs |
| `sky`, `sun` | The light. The sun inside a sky photo is cut off at `brightest`, so only `sun` casts shadows |
| `air` | Haze that fades far things: `color`, `strength`, `start` and `reach` in metres |
| `finish` | Exposure, contrast and colour of the picture |
| `materials`, `plants`, `lines`, `groups` | Named things to use below |
| `add` | The pieces, such as `ground`, `track`, `train`, `home`, `canopy` and `scatter`. `mini/compose.py` describes each one |
| `like`, `also`, `without` | Start from another sheet, add pieces to it and leave out kinds of pieces |
| `mirror` | Set to `true` when a wet or shiny floor reflects the moving things |

Set `"traced": true` to copy a photograph. A position is then a pixel in a 1080 x 1920 picture, and the lens finds the place on the ground behind it. Write `{"m": [x, y]}` for metres.

A scene with its own movement can be a Python file instead: `mini/scenes/night.py` has a `build(stage)` function.

### Make it lively

| Piece | What moves |
| --- | --- |
| `train`, `traffic` | Trains and cars along a line |
| `kit` with `speed` | A single vehicle driving forwards |
| `crowd` | People who walk up and down, or stand and talk |
| `walk` | People walking from one place towards another |
| `flock` | Egrets or pigeons with beating wings |
| `scatter` and `plant` with `wind` | Plants that lean in gusts, by that many degrees |

In a Python scene, `stage.move` moves an object, `stage.act` also changes its shape, and `stage.lamp(..., flash=0.0)` adds an indicator.

Each shot in `reel.json` can have a `zoom`, which slowly closes in on a point. After changing the shot lengths, run `python -m mini.sound` to mix the sound again.

## Make another film

Put a shot list in `reels/NAME.json` and render it with `python -m mini.render film --reel NAME --quality final`. The result is `output/NAME.mp4`. `dissolve` melts each shot into the next over that many seconds, and `samples` sets how much light is gathered for each moving frame. `soft` sets a lower amount for the blurred surroundings of a stage with a sharp part.

`reels/leaves.json` is a 10-second film of two trains in green tunnels. After changing its length, run `python -m mini.music` to compose the music again.

`reels/journey.json` is a 28-second film of the ivory railcar on its way to Mount
Fuji. After changing its length, run `python -m mini.lullaby`. The first scene
with the mountain spends about 40 seconds wearing its slopes with simulated rain
and keeps the result in `assets/fuji.npz`. Delete that file after changing
`shape` in `kit/fuji.py`.

`reels/greens.json` is a 24-second film of the ivory railcar in a deep green wood,
seen from the trackside, from behind the driver, from a window seat and from
along the train. After changing its length, run `python -m mini.verdant`. For a
shot from inside the train, `greencab.board` puts the cabin on a line and fixes
the lens inside it.

`stage.whole` draws every frame completely, for scenes in which everything moves.
`stage.sharp` names the part to draw at full size and halves the size of the
blurred rest, which saves about a quarter of the time in the leaf tunnel. A lens
without tilt or swing uses Blender's own camera, which is faster than the
tilt-shift lens.

`stage.travel` moves the lens: it takes a function of the time that returns how far
the lens has come. The function can also return a heading, for a lens that turns with
a train. `scenes/clearing.py` uses it to follow the train out of the
leaves. It ends where `plumcurve` begins, with the same mountain in the same
place, so that one shot melts into the other. A shot can have its own `dissolve`.

`stage.calm` gives some objects a broad, gentle sun of their own. Without it, leaves
that pass in front of the sun make the inside of a moving train flash.

A shot can also have a `match`, which names one landmark in the shot before it and
in itself, such as the summit. Both pictures then drift until the landmark lines
up while they melt.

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
| `kit/leaves.py` | Leafy branches for close views, leaf tunnels, drifting leaves |
| `kit/blossom.py` | Plum trees in flower, milk vetch, rapeseed and white umbels, built petal by petal |
| `kit/fuji.py` | Mount Fuji, wooded hills, drifting cloud belts, cloud shadows and blowing snow |
| `kit/greenwood.py` | The wood of the `greens` film: moss, weeds, branches, trunks and trees along a line |
| `kit/cabin.py` | The inside of the railcar with its driver, seats, straps and display |
| `kit/journey.py` | The railcar of the `journey` film and how it drives |
| `kit/people.py`, `kit/birds.py` | Walking and standing people, flying birds |
| `kit/citizens.py` | The shapes of the people, from the [Microsoft Rocketbox](https://github.com/microsoft/Microsoft-Rocketbox) library (MIT licence). The first scene that needs them downloads about 800 MB |
| `kit/site.py` | Poles, wires, fences, cones, cabins |
| `materials.py` | `photo` for photographed surfaces, `enamel` for vehicle paint, `glass`, `light`, `matte` |
| `lamps.py` | Small lights drawn as clean blur discs, added with `stage.lamp`. Wet and shiny surfaces reflect them |
| `sound.py` | The soundtrack, mixed from the recordings, passing cars, bird calls and tram bells |
| `music.py` | The koto and shakuhachi music of the `leaves` film |
| `verdant.py` | The piano and flute music of the `greens` film |
| `lullaby.py` | The felt piano music of the `journey` film |
| `lens.osl` | The tilt-shift lens for the processor. `Stage._portal` is the same lens for graphics cards, so change both together |
