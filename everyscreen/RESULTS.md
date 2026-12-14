# Dev navigation measurements

Next.js 16.5.1, React 19.3.1, Linux, headless system Chromium and one logical CPU shared by the dev server, the runner and the browser. The browser has one live session and 99 synchronized DOM mirrors. Each checkpoint checks all 100 frame documents. A successful click means the route and selected DOM content matched. It doesn't establish visual parity or 100 independent JS runs.

## Webpack dev runs after the final mirror changes

| App | Route changes | Median | Slowest | Initial opening |
| --- | ---: | ---: | ---: | ---: |
| Forma storefront | 7 | 457 ms | 1,602 ms | 7.93 s |
| Relay support | 5 | 686 ms | 733 ms | 7.83 s |
| Vercel Redux | 4 | 308 ms | 333 ms | 8.56 s |
| Vercel TypeScript | 6 | 256 ms | 481 ms | 5.59 s |

All 22 route changes finished below 3,000 ms. The combined median was 383 ms. The original checkout click went from 8,536 to 410 ms. Next's earlier trace recorded 7,740,690 microseconds compiling checkout. The final request had headers in 56 ms, the runner observed the live state by 302 ms, and all checks finished by 410 ms. The stages overlap because mutation observers run before some browser reads. See timing/baseline/checkout-trace.json and journeys/store/log.json.

A repeat using the locally installed npm package in a separate directory passed another 10 external transitions, with a slowest time of 2,313 ms. The samples show real variation. This is a regression test for measured scenarios, not a latency guarantee.

## How to read the numbers

The clock begins before the Playwright click and ends after the expected page and text appear in all 100 views and two animation frames elapse. The bundled flows also check the computed header display. Scrolling to choose a card, screenshots between steps, the initial app open, and server preparation are separate. The runner exits unsuccessfully if any click takes at least three seconds or fails its assertions. DOM timing is not a measurement of every final image pixel.

The bundled server prepared ten GET endpoints in 19.58 seconds at startup. The example runs also prepare their listed read-only routes. The first preparation on a fresh server took 18.38 s for Redux and 13.40 s for TypeScript. The recorded Webpack runs in the table used running servers with previously compiled routes. Initial app opening can still take several seconds. HMR, slow data, large pages, CPU contention and cold compiles can exceed three seconds. No production builds were used for these numbers.

## Reproduction

The bundled apps are in app/store and app/ops. Run the server and journeys as described in README.md. For the other applications use the upstream examples from [Vercel's Next.js repository](https://github.com/vercel/next.js/tree/canary/examples). Their source files are not redistributed here.

- [with-redux](https://github.com/vercel/next.js/tree/canary/examples/with-redux) uses the App Router, CSS modules, next/image, Redux Toolkit and a client store. Open on localhost port 3000. The flow checks counter state on return from Verify. Quotes and external services were not tested.
- [with-typescript](https://github.com/vercel/next.js/tree/canary/examples/with-typescript) uses the Pages Router, getStaticProps, getStaticPaths and dynamic user pages. Open on 127.0.0.1 port 3113. Only Alice's detail URL was prepared. The clicks opened Bob and Caroline.

For the tests, the relevant example files were fetched from canary and run in separate directories outside Everyscreen with shared dependencies (TypeScript 5.9.3, Redux Toolkit 2.16.0 and React Redux 9.3.1). Next.js updated its own TypeScript settings. The viewer was not installed into either app. To reproduce, start each from its project folder with next dev --webpack on its respective port, then from the source archive run

```sh
python3 one-core.py node verify.mjs cases/redux.json cases/pages.json
```

See timing/redux and timing/pages for screenshots and logs, timing/installed for the repeat and timing/before for the earlier version with redundant mirror work. The original Turbopack test on the bundled apps is in timing/first. It exceeded three seconds before the final fixes. Use python3 dev-film.py to reproduce the Webpack video from the bundled evidence.

## Default Turbopack on the two external examples

After the Webpack test, both independent examples were restarted with
`next dev` and the installed package ran the same checks. See timing/turbo.

| App | Route changes | Slowest transition | Server preparation | Initial opening |
| --- | ---: | ---: | ---: | ---: |
| Redux | 4 | 834 ms | 11.79 s | 21.04 s |
| TypeScript | 6 | 425 ms | 4.96 s | 12.88 s |

In total, the final viewer passed 42 timed route transitions across the
four-app run (22), installed Webpack repeat (10) and installed Turbopack
repeat (10). These include repeated paths. The two independent projects
used no Everyscreen files or changes to their Next configs. The demo dev
launcher and memory retention setting belong only to the bundled project.

The largest measured latency across those 42 transitions was 2,313 ms.
The original Redux run had two returns above three seconds before the
incremental updates. The viewer now preserves unchanged body siblings,
skips head updates for non-rendered metadata and leaves the resource base
alone on navigation within the same directory. Results vary across runs.

## Cold startup follow-up

A later uncached Webpack run of the Redux example on one logical CPU spent
26.00 seconds compiling the entry route. The run did not return a complete
click timing. No sub-three-second cold start is claimed. The measurements
above precede the change to progressive mirror mounting. Run
`node tests/resize.mjs` to check that a click and JavaScript breakpoint
changes propagate to all 100 views while preserving live state.
