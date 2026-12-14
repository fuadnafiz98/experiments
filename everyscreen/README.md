# everyscreen

Run a single Next.js app at one viewport and inspect its DOM at up to 99 other CSS viewport sizes. No Next.js patch or client package needed.

## Run against your own development server

Keep your usual Next.js dev command and bundler. Use Node 22+ and an installed
Chrome or Chromium. Set `CHROME` to the browser executable if needed. In a
separate terminal from the folder containing the downloaded package, run

```sh
npx --yes --package=./everyscreen-1.1.0.tgz everyscreen http://localhost:3000/
```

From the source folder you can instead run `npm ci` once and use
`node everyscreen.mjs http://localhost:3000/`. The URL can include any start
path, query or hash. The default opens 100 CSS viewports in Eco mode. Select
50 or 100 sizes, scale and rendering mode in the toolbar. Use the green live
frame for typing. Changing the live size immediately resizes the existing app and swaps the two viewport dimensions. Pressing Open reloads the session. Clicking a link inside a card forwards it to the running app.

The launcher starts an isolated Chromium window and supplies only the viewer
document at a random URL in that browser. The app, cookies, data, assets and
Fast Refresh use your original dev server. No source copy, server plugin,
Next upgrade or proxy is required. Close the window to end the session.
The address works only in the launched browser. Use a trusted local app with
test data. Browser sign-in state is separate from your usual browser.

### Prepare routes before clicking

Eco starts with the live app and eight mirrors, then mounts the remaining frames in short batches. The CLI prepares extra routes alongside launch. Use --prepare-only to finish them separately. Dev compilation on a first visit can dominate latency. To prepare only the
read-only pages you want, pass concrete paths, with the base path if needed.

```sh
node everyscreen.mjs http://localhost:3000/shop --warm /shop --warm /shop/product/42 --warm /shop/cart
node everyscreen.mjs --list --project ../my-app
node everyscreen.mjs http://localhost:3000/ --project ../my-app --warm-static --prepare-only
```

The optional scanner reads app, pages, src/app and src/pages file names.
It handles route groups, indexes, dynamic parameters and catch-alls. Use
`--base-path /prefix` when listing or warming a mounted project. API handlers,
private folders, parallel slots and intercepting routes are skipped. Custom
extensions, rewrites and locales may need explicit paths. The scanner never
executes next.config. Inspect the list before choosing `--warm-static`, which
sends a GET per discovered non-parameterized page. Use only on trusted apps
with safe GETs. No browser cookies are sent or redirects followed by this
preparation step. For dynamic routes, give a valid example with `--warm`.
The compiler can reuse its route bundle for other IDs. Their data still loads
on demand. A server restart, source edit or cache eviction can require another
compile. For webpack, the source example's next.config.mjs illustrates tuning
onDemandEntries at a cost in server memory.

### Check the three-second target

Use the CLI package's `everyscreen-check my-flow.json` or run
`node verify.mjs my-flow.json` in the source folder. The JSON shape is

```json
{
  "url": "http://localhost:3000/",
  "warm": ["/", "/about"],
  "steps": [
    {"path": "/", "expect": "h1", "text": "Home"},
    {"card": 1, "click": "a[href='/about']", "path": "/about", "expect": "h1", "text": "About"}
  ]
}
```

Use a trusted flow file only. Steps can trigger real actions. Card 0 is the
live app. The other 99 are mirrors. The checker verifies the live pathname
and the exact trimmed text of the first matching CSS element in every view.
For each click it measures from Playwright's click call through the checks
and two animation frames. It exits nonzero for a mismatch or any interaction
at or above 3,000 ms. It reports preparation and initial opening separately.
Screenshots and measurements are saved under timing/ in your current folder,
replacing prior runs of the same name. Keep these out of version control.
A measurement is specific to the tested routes, machine, cache and workload.
Slow API calls, server rendering and compiler work can exceed the target.

### Included demos (source archive)

Run `npm ci` and `npm run dev`, wait for the **Everyscreen ready** line and
open the local URL it prints. Next.js first reports its own readiness, then
the demo prepares 10 known local GET endpoints. For a direct dev server
without this preparation use `npm run dev:raw`. On Linux `npm run eco` launches
the demo server and Chromium together on one logical CPU. For comparison,
the older production-only benchmark uses `npm run build && npm start`.

## How it works

The live document runs React, routing, subscriptions and network actions once.
Sync all keeps every sandboxed mirror mounted. Visible only uses
IntersectionObserver to remove offscreen mirrors and rebuild them from current
state on entry. The live app stays mounted. Each mirror has real CSS layout.
MutationObserver forwards changes immediately in batches. The viewer prepares
one inert snapshot per changed subtree and imports it across views. Text edits
are patched directly. Child indexes map clicks and changes in both directions.
Mirrors pause CSS animation and transitions. Offscreen cards use content-visibility.
Mirror clicks forward to corresponding standard controls in the live DOM.
A purchase or delete can still execute once. Images, fonts and styles may
load per viewport. DOM, layout, paint and surfaces still cost memory and CPU.

## Fidelity limits

- Use local HTTP or trusted HTTPS on localhost, 127.0.0.1 or [::1]. The app must permit same-origin framing. Cross-origin redirects, frame restrictions and browser-only authentication can prevent mirroring. The CLI does not change those policies.

- These are 50 or 100 representative CSS sizes. They do not emulate device hardware, DPR, touch, browser engines or user agents.
- JS breakpoints, matchMedia, ResizeObserver and virtualized lists follow the live size. Select another live size to verify those layouts. For several simultaneous JS layouts, group by actual app breakpoints and use one live instance per group.
- Scroll and hover are local. Synthetic clicks lack trusted input and accurate pointer coordinates. Use the live frame for drag, forms, custom handlers and focus. A control hidden or absent in the live layout may not work.
- Canvas, shadow DOM, embedded media, nested frames, CSSOM-only rules and some form state aren't reproduced. Frequent mutations of large containers can still be expensive. Highly dynamic pages may benefit from periodically refreshed screenshots for offscreen views.
- For independent sessions or true device validation, run a small queue of real browser tests at each size. Sharing one app cannot produce independent JS state.

## Historical production benchmark (source archive)

With the production demo running, run `npm test` on Linux with Chromium installed
(set CHROME to the executable if needed). The harness substitutes 50 live
iframes for the comparison using the same grid and scale. It checks all 50
counters after each of five rounds, clicking each live app or forwarding one
mirror click. It also checks sample viewport widths. Startup includes a one
second settling interval and garbage collection. CPU seconds sum reported
Chromium processes. Memory sums readable Linux proportional set sizes (MiB)
for reported processes after GC. Heap is a separate CDP metric. These are
single-run samples, subject to caching, process churn and machine load.
The benchmark excludes server costs and does not measure GPU utilization,
peak load, continuous animation, or scrolling through every card.

Playwright routing disables HTTP caching in these tests. Initial DOM time
ends when the counters are present, before the settling interval. Click time
ends when the last counter change is observed, before any outstanding paint.
Visible only checks mounted frames and does less work than Sync all 50.

Run `npm run flow` to exercise real pointer clicks from a mirror and the live
frame, scroll to the last desktop card, open Details there, and return via
a phone card. The test checks the DOM in all mounted views at each step.

One headless Chromium run of the production demo, after scrolling to the
bottom for the memory and interaction measurements:

| Mode | Mounted | Initial DOM ms | Startup CPU s | Five rounds ms | Click CPU s | PSS MiB | Heap MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Independent | 50 | 6772 | 11.71 | 626 | 1.10 | 431 | 42 |
| Sync all 50 | 50 | 1379 | 3.56 | 74 | 0.09 | 370 | 21 |
| Visible only | 5 | 1915 | 4.13 | 56 | 0.07 | 318 | 5 |

## 100-view development stress test

Run `npm run dev` in a dedicated terminal (port 3111). On Linux with system
Chromium, run `node stress.mjs sync visible independent` in a second terminal.
Use a single local Next webpack dev server so the process sampler can identify
it. Open http://127.0.0.1:3111/everyscreen.html?path=/load&count=100&zoom=40%25
to try the synchronized version. The extra 50 sizes add 8 px in width and
16 px in height to each original size for boundary testing.

The independent test uses separate React roots and Next.js clients in 100
same-origin iframes, sharing one dev server and browser. After an all-at-once
trial timed out at 180 seconds, this benchmark admits groups of ten, retaining
earlier clients. Synced mode runs one client plus 99 script-disabled mirrors.
Visible mode mounts mirrors on demand. All use the same presentation scale.
The synthetic dashboard initializes 300,000 numeric samples per app, aggregates
them into 60 SVG plots and changes a theme, title and counter on each click.
This stresses initialization and repaint. It doesn't simulate continual
ingestion, active HMR edits, canvas, or recomputing the data on every click.
The viewer now patches attributes in place, avoiding subtree copies on theme
changes. Use the live size to test JS-driven responsive behavior.

Readiness checks the step, text and 60 SVG polylines in every mounted frame.
Six rounds use programmatic button clicks, one per independent app or one on
a mirror. The test verifies all mounted views after each round, then scrolls
to the end and verifies again. Times include automation and capture overhead.
The recording is a sequence of real browser screenshots with irregular capture
intervals. The elapsed clock is actual wall time. Frames are sampled for replay.
Readiness and click verification measure DOM completion, not final paint.

Linux /proc supplies CPU seconds (user + system, one core = 100%) and PSS
(proportional RAM) for readable processes under Chromium and the dev server.
Short-lived children can be missed. CPU deltas include the effects of capturing
screenshots. GPU-process CPU is a subset of browser CPU and cannot tell you
hardware GPU utilization. The server is warmed once and reused across modes.
The test harness and video encoder are outside the measured process trees.
Run `python3 film.py` with Pillow, FFmpeg and DejaVu Sans installed after
capturing all three modes. The MP4 goes into the parent directory.

Recorded development run (order was Sync all, Visible only, Independent):

| Mode | Ready | Startup CPU | Six rounds CPU | Browser PSS before clicks | Server PSS before clicks |
| --- | ---: | ---: | ---: | ---: | ---: |
| 100 independent | 161.15 s | 262.71 s | 31.19 s | 2485 MiB | 935 MiB |
| 100 synced | 6.57 s | 11.04 s | 3.73 s | 634 MiB | 943 MiB |
| Visible only | 4.01 s | 6.78 s | 2.06 s | 495 MiB | 941 MiB |

The six-round CPU windows include 900 ms pauses between checks, screenshots
and other browser work. Logs in capture/ preserve the original measurements.

## Eco mode and a shared CPU budget

On a Linux desktop, install dependencies with `npm ci`, then use `npm run eco`
with port 3111 free. This starts the demo dev server and a separate Chromium
profile on the same logical CPU. Closing the window ends the demo. Requires
Python 3 and Chromium (or set CHROME). Automated tests use headless Chromium.
An existing browser window won't inherit the launcher's CPU affinity.
For another project, copy public/everyscreen.html into it, start both your
server command and a fresh browser profile through separate invocations of
`python3 one-core.py COMMAND ...` with the same allowed CPUs. Select Eco in
the viewer. The HTML alone has no OS scheduling privileges.

Eco keeps all mirrors mounted and patches their DOM immediately. Offscreen
mirror frames use display:none until they intersect the viewport. This defers
paint and layout. Offscreen layout queries can be inaccurate and scrolling
may expose a brief redraw. Use Sync all if offscreen layout is needed.

For the measured headless setup, start `python3 one-core.py npm run dev` and
run the following in a second terminal. These commands overwrite matching logs.

```sh
RECORD=0 RESULTS=measure/plain python3 one-core.py node stress.mjs sync eco
RESULTS=measure/recorded python3 one-core.py node stress.mjs eco sync
RECORD=changes RESULTS=measure/changes python3 one-core.py node stress.mjs eco
BASE=http://127.0.0.1:3111 python3 one-core.py node flow.mjs
python3 eco-film.py
```

Measured on a two-core CPU quota. Process CPU seconds divided by elapsed
seconds and by two gives the fraction of total capacity used by Chromium
and Next.js. The previous video displayed one-core percentages. One logical
CPU corresponds to half of this environment's allocation. Process accounting
is approximate (tick rounding, non-atomic sampling, short-lived processes).
In the change-capture run the largest roughly half-second sample was 50.94%.
The 100-view stress check includes the final desktop width after scrolling.
The separate pointer and Next navigation tests use 50 sizes.

| One-core test | Startup s | Startup CPU share | Six changes CPU s | Interaction CPU share |
| --- | ---: | ---: | ---: | ---: |
| Sync all without recording | 9.01 | 46.0% | 1.67 | 12.4% |
| Eco without recording | 8.62 | 45.7% | 1.22 | 9.7% |
| Sync all periodic capture | 9.72 | 45.6% | 2.92 | 22.3% |
| Eco periodic capture | 9.27 | 45.5% | 2.72 | 21.7% |
| Eco capture on changes | 9.25 | 45.2% | 1.02 | 8.2% |

Change capture records discrete states, skipping intermediate motion. Differences
between individual runs include noise. The low change-capture number does
not imply recording makes the app faster. All tests are single trials, include
pauses between clicks and exclude the offline video encoder.

## Multi-page tests

Run `python3 one-core.py npm run dev`, then `npm run journeys` in another
terminal. Use `python3 journeys-film.py` to replay the recorded states as an
MP4. The bundled flows are two synthetic apps in this single Next project.
Try them by entering /store or /ops in the viewer on port 3111. Select Eco,
100 and 60% zoom. Both use a shared live React session across all sizes.

- Forma has 24 prints, dynamic product pages, cart state in a shared layout,
  removal, checkout and local confirmation. It makes no payment or purchase.
- Relay loads a 90-ticket JSON feed, filters urgent requests, opens dynamic
  ticket URLs and displays a report. Assignment is local to the ticket view.

The test scrolls to the chosen card and issues Playwright pointer clicks.
It checks the live URL and the heading, expected text and computed header
display in every frame. This tests style presence, not pixel parity. The
recording shows each checked state, with browser PSS and CPU seconds from
Chromium and Next.js during each click through verification. Click timings
include automation, Next routing, DOM checks and style checks. Cold dev
compilation and HMR can substantially increase these times.

For stylesheets that are readable and have no imports or URL references,
the viewer now copies loaded CSS rules into mirror snapshots during route
transitions. Other stylesheets still load via their links.
