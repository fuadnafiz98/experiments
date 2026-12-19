// Record demo/build/index.html to demo/reef-demo.mp4 with the pre-installed Playwright and ffmpeg.
// Usage (from reef/): node demo/record.js            optional: SPEED=4 for a quick preview
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const DEMO = __dirname;
const PAGE = path.join(DEMO, 'build', 'index.html');
const SHOTS = path.join(DEMO, 'screenshots');
const VIDEO_DIR = path.join(DEMO, 'build', 'video');
const MP4 = path.join(DEMO, 'reef-demo.mp4');
const CRF = process.env.CRF || '30';
const SPEED = process.env.SPEED || '1';
// Scenes to screenshot (by id) once their output is fully shown.
const SHOT_IDS = (process.env.SHOT_IDS || 'b,d,i2,k1').split(',');

(async () => {
  if (!fs.existsSync(PAGE)) throw new Error('run python demo/build.py first');
  fs.mkdirSync(SHOTS, { recursive: true });
  fs.rmSync(VIDEO_DIR, { recursive: true, force: true });
  const browser = await chromium.launch();
  const context = await browser.newContext({
    viewport: { width: 1280, height: 720 },
    recordVideo: { dir: VIDEO_DIR, size: { width: 1280, height: 720 } },
  });
  const page = await context.newPage();
  const started = Date.now();
  await page.goto('file://' + PAGE + '?speed=' + SPEED);
  const taken = new Set();
  let shotNo = 0;
  while (!(await page.evaluate(() => window.__demoDone === true))) {
    const state = await page.evaluate(() => window.__demoState);
    if (state && state.phase === 'hold' && SHOT_IDS.includes(state.id) && !taken.has(state.id)) {
      taken.add(state.id);
      await page.waitForTimeout(500);
      shotNo += 1;
      const file = path.join(SHOTS, `${String(shotNo).padStart(2, '0')}-scene-${state.id}.png`);
      await page.screenshot({ path: file });
      console.log('screenshot', path.relative(DEMO, file));
    }
    await page.waitForTimeout(250);
  }
  const error = await page.evaluate(() => window.__demoError || null);
  if (error) throw new Error(error);
  const video = page.video();
  await context.close();
  await browser.close();
  const webm = await video.path();
  console.log(`played in ${((Date.now() - started) / 1000).toFixed(1)}s, webm ${webm}`);
  execFileSync('/usr/bin/ffmpeg', ['-y', '-loglevel', 'error', '-i', webm,
    '-c:v', 'libx264', '-preset', 'slow', '-crf', CRF, '-pix_fmt', 'yuv420p',
    '-vf', 'scale=1280:720', '-r', '25', '-movflags', '+faststart', '-an', MP4], { stdio: 'inherit' });
  fs.rmSync(VIDEO_DIR, { recursive: true, force: true });  // keep only the mp4
  const mb = fs.statSync(MP4).size / 1e6;
  console.log(`wrote ${MP4} (${mb.toFixed(2)} MB)`);
})().catch((e) => { console.error(e); process.exit(1); });
