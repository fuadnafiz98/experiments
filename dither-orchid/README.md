# Dither Garden

From this directory, run `npm ci --install-links` with Node 24, then `npm run dev`. Use the Vite URL printed in the terminal. The design system comes from the adjacent WAG project. Run `npm run build` for static output in `dist/`.

Select a study, scrub to pause at a particular frame, or adjust the speed and dither strength. Save frame exports the current canvas as a PNG. Download film saves the [prerendered 18-second MP4](public/garden.mp4) at 1600 × 900, 30 fps. Reduced motion starts paused. Without WebGL 2 the film replaces the interactive canvas.

The butterfly and jellyfish use Canvas 2D. All three studies share an ordered dither pass in `studies.js`.

## Orchid credits

The renderer, petal poses, lighting data and mesh come from the [Market Moves reference](https://t-03hegqifh17bhu4boamdxrqyz-p23504.onamp.dev/). This version isolates the canvas, fits it to the viewport and changes the reduced-motion pose.

The flower lip uses [Orchid by vinish.dev](https://vinish.dev/free-3d-models/flowers), licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The reference extracted, quantized, reshaped, recolored and animated the lip.
