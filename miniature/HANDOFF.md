# Handoff: Miniature on an NVIDIA PC

Written on 1 January 2027. The work is on the branch
`claude/amazing-allen-7c1rd1`, in the folder `miniature/`.
[README.md](README.md) explains how scenes, trains and films are written. This
page covers moving to the new computer and what comes next.

## Where things stand

Four vertical films are finished (1080 x 1920, 24 frames a second, with sound):

| Film | Length | Shot list | Result on the Mac |
| --- | --- | --- | --- |
| Town: railcar, tram station, night street, arriving tram | 20 s | `reel.json` | `output/film.mp4` |
| Two trains in leaf tunnels | 10 s | `reels/leaves.json` | `output/leaves.mp4` |
| Journey to Mount Fuji | 28 s | `reels/journey.json` | `output/journey.mp4` |
| All green, outside and inside the train | 24 s | `reels/greens.json` | `output/greens.mp4` |

`greens` is the newest and the best starting point.

Git does not hold `output/` (videos and about 10 GB of frames) or `assets/` (1.1
GB of downloads).

- **Videos:** copy the `.mp4` files from the Mac by hand if you want them on the
  PC.
- **Assets:** they download by themselves the first time a scene needs them.
  Copying the `assets/` folder from the Mac saves that wait.
- **Frames:** do not copy `output/frames`. A film that mixes frames from two
  computers can show small jumps in noise.

## Set up the PC

You need a recent NVIDIA driver, `git`, `ffmpeg`, `curl` and
[uv](https://docs.astral.sh/uv/getting-started/installation/). The CUDA toolkit
is not needed.

### Linux, or Windows with WSL2

On Ubuntu or Debian, install the tools and the libraries that Blender loads:

```sh
sudo apt update
sudo apt install -y git curl ffmpeg libgl1 libegl1 libxi6 libxxf86vm1 libxfixes3 libxrender1 libxkbcommon0 libsm6 libice6
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Open a new terminal, then:

```sh
git clone -b claude/amazing-allen-7c1rd1 https://github.com/fuadnafiz98/experiments.git
cd experiments/miniature
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r requirements.txt
source .venv/bin/activate
```

### Windows without WSL

In PowerShell:

```powershell
winget install Git.Git Gyan.FFmpeg astral-sh.uv
```

Open a new PowerShell window, then:

```powershell
git clone -b claude/amazing-allen-7c1rd1 https://github.com/fuadnafiz98/experiments.git
cd experiments\miniature
uv venv --python 3.13 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
.venv\Scripts\Activate.ps1
```

Keep `bpy` at 5.2.6, the version in `requirements.txt`. The films were made and
checked with it.

## Check that the card is used

Do these in order. Each one takes longer than the one before.

1. See whether Blender finds the card:

   ```sh
   nvidia-smi
   python -c "from mini.render import graphics; print(graphics())"
   ```

   It should print `OPTIX`, or `CUDA` on an older card. `None` means that it
   would render on the processor, so update the driver first. On WSL2, install
   the driver in Windows and not inside Linux. If WSL2 only offers `CUDA`, that
   works too.

2. Render a small picture. It should say `Rendering on OPTIX`:

   ```sh
   python -m mini.render still greencab --quality draft
   ```

   The first run is slow, because it downloads assets and prepares the card.

3. Start one shot of the film to learn the speed:

   ```sh
   python -m mini.render film --reel greens --quality final --only greencab
   ```

   It prints the seconds a frame. Compare them with the Mac's times below, and
   stop with Ctrl+C after about ten frames. The film keeps those frames.

4. Render the film:

   ```sh
   python -m mini.render film --reel greens --quality final
   ```

Stop with Ctrl+C at any time. The same command continues from the finished
frames.

## Speed

Times on the M1 Pro at final quality, in the `greens` film:

| Shot | Samples | Seconds a frame |
| --- | --- | --- |
| Behind the driver, `greencab` | 14 | 18 to 19 |
| Window seat, `greenseat` | 14 | about 30 |
| Goodbye curve, `greenleave` | 12 | about 23 |

Most of that is tracing light through leaves, which is the part that RTX cards
speed up. Nothing has been timed on an NVIDIA card yet.

- **Use the extra speed for quality first.** The `samples` and `soft` values in
  `reels/*.json` were lowered to save time on the Mac. Try `samples` 32 and
  `soft` 20 on one shot, and look for less shimmer in the leaves.
- **Do not start with `--together`.** It renders all shots at once, and each one
  needs its own memory on the card. Two at once was no faster on the Mac.
- **Watch the memory** with `nvidia-smi -l 1`. The leaf scenes have not been
  measured on a card with separate memory.

## What changed for NVIDIA, and what is untested

- `graphics()` in `mini/render.py` used to look only for a Mac's chip. It now
  tries OptiX, then CUDA, then Metal. Without this, the PC would have used its
  processor.
- Joining a film uses hard links instead of symbolic links, which need special
  rights on Windows. Text files are read as UTF-8, because Windows assumes
  another encoding and the train sheets hold Japanese.

On the Mac, a fresh clone builds every scene of all four films, the asset
download works, and joining `greens` gives exactly the same video picture as
before. **OptiX, CUDA, Linux and Windows have not been run with this version.**
Expect the first problem, if any, in steps 1 and 2 above.

On every graphics card the tilt-shift lens is a material on a small pane in
front of the camera (`Stage._portal` in `mini/stage.py`). The processor uses
`mini/lens.osl`. Change both together.

## Rules for the look

These come from feedback on the earlier films:

- No zooms and no sudden transitions. Let shots melt slowly into each other.
- No robotic people. Leave people out, or keep them seated and nearly still.
- Calm and realistic, with soothing music.
- No light flashing inside the train. `stage.calm` takes care of that.

`reel.json`, `leaves.json` and `journey.json` were made before some of this and
still have a slow `zoom`. Remove those keys before rendering them again.

## What is left to do

1. Run the checks above and write down the seconds a frame.
2. Render `greens` with more samples and compare it with the Mac's version.
   Delete `output/frames/final` first, so that no frames with fewer samples
   stay.
3. Listen to the music. It was composed in code and only checked for gaps and
   clipping. To change it, edit `mini/verdant.py` and run `python -m
   mini.verdant`. This needs no new frames: run the film command again to join
   it.
4. Optionally remove the zooms from `journey` and render it again.

Known limits:

- Passengers and drivers in the town film hold one pose.
- In `journey`, two trains overlap for a moment as the plum trees melt into the
  flower field.
- The flicker check can miss a very fine shimmer in leaves and grass, so watch
  the films at full size.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| `graphics()` prints `None` | Update the NVIDIA driver, restart, and check `nvidia-smi` |
| `ImportError` with a name like `libXi.so.6` | Install the missing library with `apt` |
| `No module named 'oslquery'` | Nothing. It is harmless and only appears on the processor |
| Out of memory on the card | Close other programs and leave out `--together` |
| A changed scene looks the same | Delete its folder in `output/frames/final`, since finished frames are kept |
| The mountain looks the same after changing `shape` | Delete `assets/fuji.npz` |
| A download stops halfway | Run the same command again |

## Continue with Claude Code

Open Claude Code in `experiments/` on the PC and start with:

> Read miniature/HANDOFF.md and miniature/README.md. Run the checks for the
> NVIDIA card, tell me the seconds a frame, then render the greens film.

Claude's saved notes stay on the Mac. The rules for the look above hold what
matters from them.
