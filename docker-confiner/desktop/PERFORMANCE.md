# Confiner 0.2 measurements

## Real Docker workloads on Linux

The Linux runner exposes two CPU equivalents and 8 GiB. Workloads used a pinned Alpine image with no external networking. LoadTest.py wrote zero-filled files to each container's shared memory, checked readiness and concurrently SHA-256 hashed the files. Hashes agreed for equal sizes. Each scale ran once. Listing times are medians of five paired samples after hashing while the containers still held their data.

| Containers | Data each | Ready (s) | Hash (s) | Aggregate MiB/s | One list (ms) | Separate requests (ms) |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 GiB | 2.825 | 4.126 | 248.2 | 13.69 | 14.67 |
| 4 | 256 MiB | 0.570 | 2.493 | 410.8 | 13.44 | 74.89 |
| 8 | 256 MiB | 2.209 | 4.946 | 414.1 | 14.79 | 109.28 |
| 16 | 128 MiB | 1.484 | 5.402 | 379.1 | 14.51 | 198.67 |

The dashboard already uses one Docker list command. At 16 containers the comparison against one filtered call per container was 13.7x. This measures CLI round trips only. It is neither an improvement over the previous release nor a comparison with another desktop app. The 16-worker hash rate fell about 8% from eight. Work sizes also changed, so these results cannot determine an optimal worker count. Ready time includes launch and sequential readiness checks. These synthetic tests do not model database durability, filesystem sync or network traffic.

## Compose startup

ComposeTest.py created eight isolated sleep services per project using cached images. It checked the running count and removed each project. Nine trials completed and cleanup was verified. Timing covers up -d through CLI exit, excluding health checks and teardown.

| Parallel jobs | Trials (seconds) | Median |
|---:|---|---:|
| 1 | 1.647, 0.649, 0.852 | 0.852 |
| 4 | 0.610, 0.599, 0.621 | 0.610 |
| 8 | 0.634, 0.618, 0.651 | 0.634 |

Four jobs had the lowest median. The small gap to eight and the slow first serial run warrant more trials. Confiner defaults to a maximum of four. Before Up it samples Windows available physical memory and logical CPU count, allowing one job per GiB above a 2 GiB margin and at most processor count minus one, with a minimum of one. This heuristic limits simultaneous Compose operations. It cannot reserve RAM, throttle builds internally, or control running container memory. Uncheck the option to use Compose defaults.

## Desktop checks

25 desktop tests passed in the reviewed build under Mono on a virtual Linux display, including 3,000 synthetic rows, selection reset, command validation, failure recovery and adaptive limits. Two additional checks verified embedded installer files. Provisioning shell syntax passed. The UI now creates list items on demand. A simulated 3,000-row render took 8 ms in the review run. This excludes Docker, WSL and Windows rendering costs.

## Windows Server 2022

The [initial Windows CI run](https://github.com/fuadnafiz98/experiments/actions/runs/49132854853) passed 26 desktop checks, two installer payload checks and four Python controller tests. Rendering 3,000 synthetic rows took 57 ms. Three real launches reached process input idle in 88, 64 and 62 ms. Working sets were 30.98, 30.83 and 30.78 MiB. CPU time during the first 15 seconds after input idle was 0.303%, 0.313% and 0.416% of one logical CPU. These measurements include startup activity. Input idle can precede a visible window, so the revised script separately records the first responsive window and lets initialization settle before measuring idle CPU.

The hosted runner did not exercise WSL provisioning, an engine or real containers on Windows. Windows 11 testing is still needed. Run Measure-Confiner.ps1 and Measure-Stack.ps1 as described in README.md. Compare matched workloads using the original baseline plan. Record OS, engine, storage, hardware, repeated trials, foreground responsiveness, failures and cold versus warm starts. Reconsider the default if it worsens either foreground responsiveness or workload time. Raw data is in load-linux.csv and compose-linux.csv.
