# Reef demo video

**The video was removed.** It was recorded from 484a94d and predates the new ANN defaults, background startup, metrics, disk maintenance and the admission corrections. [A newer one](../../shoal/demo/shoal-setup-and-walkthrough.mp4) shows Reef being set up, filled, queried and tested together with Shoal. Use the [current operations guide](../README.md) for deployments.

The files here can make the older kind of video again: `reef-demo.mp4` (1280x720) shows what Reef is, how it is used through the official
turbopuffer Python SDK, how it is operated and how it is tested. Every command and output
in it is captured live from the recorded revision; nothing is typed in by hand.

Regenerate from `reef/` with the virtual environment active:

```sh
python demo/capture.py     # real server on a free port -> demo/scenes.json (about 4 minutes, runs the test suite)
python demo/build.py       # inline scenes.json into player.html -> demo/build/index.html
node demo/record.js        # Playwright recording -> demo/reef-demo.mp4 and demo/screenshots/*.png
```

- `capture.py` starts `python -m uvicorn reef.api:create_app --factory` on 127.0.0.1 with a
  fresh `REEF_DB` in a temp dir and a random 32-hex `REEF_API_KEY` that is never written out
  (it appears as `$REEF_API_KEY`). Python scenes are executed exactly as shown with `exec`,
  shell scenes with `bash`. `--skip-tests` keeps the test scenes from the previous
  `scenes.json`. The Lean refinement scene needs Lean 4.8.0 on PATH, at the folder named in `capture.py`.
- `player.html` is self-contained (no network). Open `build/index.html?speed=4` for a quick preview.
  It sets `window.__demoDone = true` at the end.
- `record.js` needs Node's pre-installed `playwright` and `/usr/bin/ffmpeg`. `CRF=34` makes a smaller file.
