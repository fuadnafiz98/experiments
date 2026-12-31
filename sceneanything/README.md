# SceneAnything

[SceneAnything](https://research.nvidia.com/labs/rtr/project/sceneanything/) from NVIDIA turns a video into an editable Blender scene with separate, labelled objects ([paper](https://arxiv.org/abs/2611.25340)).

The reconstruction pipeline is not public. The paper says it will be released and gives no date, as checked on 31 December 2026. The [finished scenes](https://huggingface.co/datasets/yley/SceneAnything) are public, so this folder downloads, inspects and renders those. It also has a hand-written reconstruction of a dining hall from a phone clip, which does not use NVIDIA's code.

## Run

You need [uv](https://docs.astral.sh/uv/). Blender is installed as a Python package and renders on the CPU.

```sh
uv sync
uv run scene.py list
uv run scene.py info mip360_kitchen --match 'LEGO*'
uv run scene.py render mip360_kitchen
uv run scene.py render mip360_kitchen --remove 'LEGO*' --output renders/removed.png
uv run scene.py render mip360_kitchen --position=-0.55,-0.5,0.4 --output renders/new_view.png
```

A scene downloads the first time it is used. Sizes run from 7 MB to 4.9 GB, so check `list` first. Some scenes, such as `metso_library`, have no camera and need `--position` and `--target`; `info` prints the extent of the scene. Files land in `scenes/` and `renders/`, which git ignores. Scripts embedded in the scene files are not run.

To edit a scene by hand, open its file from `scenes/` in the Blender desktop app. The released scenes were saved with Blender 4.5.

## Dining hall

```sh
uv run hall.py
uv run scene.py render hall --width 540
```

`hall.py` builds about 1,100 named objects. The source clip lasts half a second and its camera barely moves, so depth cannot be measured from it. The camera comes from the vanishing point of the room and an assumed eye height of 1.75 m, and positions are placed from one frame. Overall scale, everything outside the frame and the backs of objects are guesses. Text on signs, menus and number plates is left out.
