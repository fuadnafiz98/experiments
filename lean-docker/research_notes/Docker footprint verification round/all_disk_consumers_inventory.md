# Complete inventory of Docker-ecosystem disk consumers beyond the VM disk and layer store (macOS + Windows hosts, state as of 22 December 2026)

Scope note. Round 1 (`reports/Docker minimal disk footprint.md`) covered the VM disk file (Docker.raw / VHDX slack and reclaim) and the layer store (containerd double storage, EROFS-per-layer design). These notes do NOT repeat that; they enumerate every *other* consumer and give each an optimization answer.

Evidence tags: **[doc]** official documentation, **[code]** source code, **[issue]** issue tracker / forum thread, **[paper]** peer-reviewed, **[snippet]** only seen through a search-result summary (page not opened; treat as lower confidence), **[anecdote]** one user's report, **[estimate]** my own estimate, not a measurement.

Method limits. Nothing here was measured on a real Mac or Windows machine. `github.com` issue/PR HTML and the GitHub API were not reachable with curl from this sandbox (only `raw.githubusercontent.com` worked), so issue content comes from one WebFetch (moby#52539) or from search snippets, as tagged. See "Blocked hosts" under the last question's Gaps.

"Where the bytes live" uses three locations: **VM** = inside the Linux VM's data disk (Docker.raw / docker_data.vhdx; every byte here is additionally subject to the round-1 slack problem), **HOST** = ordinary files on APFS/NTFS, **PROJECT** = in the user's source tree on the host.

---

## 1. BuildKit build cache (record types, GC defaults, duplication, extra builders, cache exports, QEMU)

### Takeaway
Build cache is the largest consumer after images and the one with the weakest default bound: Docker Desktop caps the default builder at 20 GB, but plain Engine keeps cache until it hits a percentage of the disk, every extra `docker-container` builder has its own uncapped-by-Desktop state volume that `docker system df` does not show, and `--cache-to type=local` directories on the host are never pruned by any Docker command. All of it is regenerable, so aggressive LRU GC is a pure performance trade and never a compatibility break.

### Cited Findings
- **Record types.** The prune filter accepts `type` values including `internal`, `frontend`, `source.local`, `source.git.checkout`, `exec.cachemount` and `regular`; `--all` is needed to include "internal helper images and frontend images". [doc] — [buildx prune reference](https://github.com/docker/buildx/blob/master/docs/reference/buildx_prune.md); the `regular` type appears in the `du --format=pretty` example ("Type: regular") [doc] — [buildx du reference](https://github.com/docker/buildx/blob/master/docs/reference/buildx_du.md)
- **Default GC policy, in words.** Four ordered rules: (1) drop regenerable cache (local build contexts, Git checkouts, cache mounts) unused for 48 h; (2) drop cache unused for 60 days; (3) drop unshared cache above the size limit; (4) drop any cache above the size limit. [doc] — [Build garbage collection](https://docs.docker.com/build/cache/garbage-collection/)
- **Docker Desktop default.** `"builder": {"gc": {"defaultKeepStorage": "20GB", "enabled": true}}`; rule 1 triggers when ephemeral cache exceeds 13.8% of that (2.764 GB), with a 512 MB minimum. [doc] — [Build garbage collection](https://docs.docker.com/build/cache/garbage-collection/)
- **Docker Engine default when nothing is configured (moby master).** `reservedSpace` = 10% of the disk, `maxUsedSpace` = 80% of the disk, `minFreeSpace` = 20% of the disk (2 GB reserved if the disk cannot be read). So on a bare Engine the build cache may legally grow to 80% of the data disk. [code] — [moby `daemon/internal/builder-next/worker/gc.go`](https://github.com/moby/moby/blob/master/daemon/internal/builder-next/worker/gc.go)
- **`defaultKeepStorage` is deprecated**: "Deprecated option is now equivalent to DefaultReservedSpace"; the current keys are `DefaultReservedSpace`, `DefaultMaxUsedSpace`, `DefaultMinFreeSpace`. [code] — [moby `daemon/config/builder.go`](https://github.com/moby/moby/blob/master/daemon/config/builder.go)
- **Standalone BuildKit (non-`docker` drivers) defaults**: `reservedSpace` 10% of disk or 10 GB (lower), `maxUsedSpace` 60% of disk or 100 GB (lower), `minFreeSpace` 20 GB; rule 1 kicks in above 512 MB. `reservedSpace` is a floor GC never goes below. [doc] — [Build garbage collection](https://docs.docker.com/build/cache/garbage-collection/)
- **The default policy was broken for part of Engine 29**: release notes list "Fix default BuildKit GC policy to prune reproducible cache types as intended" (moby#52814). I could not open the PR to see which versions were affected. [doc] — [Engine 29 release notes](https://docs.docker.com/engine/release-notes/29/)
- **Scale in Docker's own documentation example**: a `docker buildx du` sample shows "Shared: 35.57GB, Private: 97.94GB, Reclaimable: 131.5GB, Total: 133.5GB", with a single `COPY . .` record of 1.653 GB last used "2 months ago". [doc] — [buildx du reference](https://github.com/docker/buildx/blob/master/docs/reference/buildx_du.md)
- **Shared vs private records.** A size marked with `*` "is shared … typically [with] an image. If you prune such a record then you will lose build cache but only metadata will be deleted as the image still needs to actual storage layers." So cache that is also an image layer is not a second copy at snapshot level. [doc] — [buildx du reference](https://github.com/docker/buildx/blob/master/docs/reference/buildx_du.md)
- **Cache mounts** (`RUN --mount=type=cache`) are "a persistent cache location to be used during builds", not part of any image. [doc] — [Optimize cache usage in builds](https://docs.docker.com/build/cache/optimize/). They are a separate record type (`exec.cachemount`), are covered by `docker system prune` ("Build cache is always eligible for pruning with this command (including BuildKit cache mounts created with `RUN --mount=type=cache`)") [doc] — [docker system prune reference](https://github.com/docker/cli/blob/master/docs/reference/commandline/system_prune.md)
- **Each builder has its own cache.** "If you use multiple builders, each builder maintains its own cache — use the `--builder` flag to target a specific builder instance." [doc] — [Prune unused Docker objects](https://docs.docker.com/engine/manage-resources/pruning/)
- **`docker-container` driver.** "stores all the BuildKit state and related cache into a dedicated Docker volume" named `buildx_buildkit_<name>0_state`; `docker buildx rm --keep-state` leaves that volume behind; it also pulls its own `moby/buildkit:buildx-stable-1` image; and without `--load`/`--push` "Build result will only remain in the build cache". [doc] — [Docker container driver](https://docs.docker.com/build/builders/drivers/docker-container/)
- **Non-default-builder cache is missed by `docker system df`** — a buildx issue reports `/var/lib/docker/overlay2` at ~100 GB while `docker ps -a` and `docker volume ls` showed nothing and "the cache files are also not counted in system df". [snippet][anecdote] — [docker/buildx#2061](https://github.com/docker/buildx/issues/2061)
- **`--cache-to type=local`**: "By default, updating a tag doesn't delete the blobs used by its previous manifest … so the local cache directory grows over time." Buildx ≥ 0.35.0 adds `reset=true` to delete unreferenced blobs. [doc] — [Local cache backend](https://docs.docker.com/build/cache/backends/local/)
- **Cache export modes**: `mode=min` (default) exports only layers in the final image; `mode=max` exports all layers; `inline` embeds cache metadata in the image. Besides these, the "local BuildKit cache … is always enabled". The default `docker` driver supports these backends "only if you have enabled the containerd image store". [doc] — [Cache storage backends](https://docs.docker.com/build/cache/backends/)
- **Multi-platform / QEMU**: emulators are "bundled within the Docker Desktop VM"; multi-platform images need the containerd image store or a `docker-container` builder, and builds with the latter "aren't automatically loaded" into the engine store. [doc] — [Multi-platform builds](https://docs.docker.com/build/building/multi-platform/)
- **Build history records** are bounded: BuildKit's `[history]` defaults are `maxAge = 172800` s (48 h) and `maxEntries = 50`. [doc] — [buildkitd.toml](https://github.com/moby/buildkit/blob/master/docs/buildkitd.toml.md). They are listed/removed with `docker buildx history ls|rm` and can be exported as `.dockerbuild` bundles to the host. [doc] — [buildx history reference](https://github.com/docker/buildx/blob/master/docs/reference/buildx_history.md)
- **Leaked cache that no command can see**: Engine 29.4.2 with containerd store and `defaultKeepStorage: 40GB`; after `docker system prune -af --volumes`, `docker system df` showed 265.5 GB of images with zero images listed and `/var/lib/containerd` held ~195 GB (164 G snapshots + 31 G blobs). Another host showed 28.82 GB build cache, 0 reclaimable, 606 "active" entries; after a daemon restart 0 were active. Maintainers suspect a BuildKit reference leak ("Cancelling a build mid-RUN leaks the step's cache refs until the daemon restarts", buildkit#7206). Open, milestone 30.0.0, no fix PR linked as of October 2026. [issue] — [moby/moby#52539](https://github.com/moby/moby/issues/52539)
- **Anecdotal sizes**: one macOS developer's `docker system df` showed Build Cache 14.2 GB (100% reclaimable) next to 18.72 GB images; the author's rule of thumb is "5-20GB is common … can exceed 30GB". [anecdote] — [dev.to "Docker Ate Your Disk"](https://dev.to/nixeton/docker-ate-your-disk-reclaiming-20-50gb-on-macos-4k86)

### Inferences
- On Docker Desktop the *default* builder is effectively bounded at ~20 GB plus whatever is shared with images; the unbounded cases are (a) plain Engine (80% of disk), (b) extra `docker-container` builders (60% of the *VM* disk or 100 GB each, and Desktop's VM disk limit defaults to the physical disk size since 4.42 per round 1), (c) host-side `type=local` cache directories, (d) leaked refs (moby#52539).
- Cache mounts are not "unbounded" under default GC (48 h idle + 512 MB/2.76 GB threshold) but a mount used daily is never idle, and BuildKit has no per-mount size cap; an npm/pip/apt/go cache that is touched every day only shrinks when total cache crosses the global limit. [estimate of mechanism from the documented policy]
- Multi-platform builds multiply cache roughly by the number of target platforms because each platform is a separate build graph; QEMU binaries themselves are a few tens of MB inside the VM image. [estimate — no source found with numbers]
- New-runtime answer: one content-addressed store shared by image layers, build cache and cache mounts; a single global disk budget with LRU eviction across all builders (treat every BuildKit instance as a tenant of the same store); refuse to let a `docker-container` builder own a private opaque volume by backing `buildx_buildkit_*_state` volumes with the shared store transparently. Compatibility cost: none visible (cache is advisory); the only observable change is slower rebuilds after eviction.

### Gaps
- No published per-record-type breakdown (how many GB are typically `exec.cachemount` vs `regular` vs `source.local`) was found.
- Whether Docker Desktop 4.103 still writes `defaultKeepStorage: 20GB` into new installs' daemon.json (vs the newer `defaultReservedSpace`) was not verified on a real install; the docs still show the old key.
- moby#52814 and buildkit#7206 could not be opened (GitHub HTML blocked), so affected version ranges are unknown.
- No source quantifies how much build cache duplicates image content under the containerd store beyond the "shared" accounting; round 1's ~1.3× compressed+uncompressed figure applies to anything exported as an image.

---

## 2. Images (dangling, old tags, multi-arch, attestations, real duplication, slimming, compression)

### Takeaway
Layer-level sharing captures only a minority of the real redundancy: the only large study found ~97% of files in Docker Hub layers are duplicates and file-level dedup would give a 6.9× capacity reduction on the registry, versus 1.8× from layer sharing. No comparable study exists for a single developer machine, so the achievable local saving is unproven and has to be measured.

### Cited Findings
- **Dangling/unused semantics.** `docker image prune` removes only dangling (untagged, unreferenced) images; `-a` removes "all images without at least one container associated to them"; `--filter until=24h` is supported. "These objects are generally not removed unless you explicitly ask Docker to do so." [doc] — [Prune unused Docker objects](https://docs.docker.com/engine/manage-resources/pruning/)
- **Multi-platform and attestations** are stored locally only with the containerd image store ("Building and storing multi-platform images locally", "images that include attestations (provenance, SBOM)"). [doc] — [containerd image store](https://docs.docker.com/engine/storage/containerd/)
- **kind imports all architectures**: since kind v0.17.0, `kind load` tells containerd to import all architectures of an image. [snippet] — [kind v0.17.0 release notes](https://github.com/kubernetes-sigs/kind/releases/tag/v0.17.0)
- **Registry-scale redundancy.** Analysis of Docker Hub (≈47 TB compressed): 97% of files are duplicates; file-level dedup "can eliminate 96.8% of the files resulting in a capacity-wise deduplication ratio of 6.9×"; layer sharing alone gives 1.8× (85 TB → 47 TB). Dataset is from 2017. [paper][snippet — numbers taken from search summaries of the papers, PDFs not opened] — [IBM Research: Large-scale analysis of Docker images](https://www.research.ibm.com/publications/large-scale-analysis-of-docker-images-and-performance-implications-for-container-storage-systems); restated in [DupHunter, USENIX ATC 2020](https://www.usenix.org/conference/atc20/presentation/zhao)
- **Why layers dedup badly**: "layers are rarely fully identical … many layers only differ in a small number of files"; reorganising layers gave "storage savings of 2:3x" (sic, as rendered on the abstract page — read as 2–3×) on a sample. [paper] — [Carving Perfect Layers out of Docker Images, HotCloud 2019](https://www.usenix.org/conference/hotcloud19/presentation/skourtis)
- **Chunk dedup is not automatically a win**: Nydus's own numbers (round 1): Redis 419 MB chunk-deduped without dictionary vs 342 MB plain OCI; with a dictionary 10–55% saved. [doc] — [Nydus chunk dedup docs](https://github.com/dragonflyoss/nydus/blob/master/docs/chunk-deduplication.md)
- **composefs / zstd:chunked granularity**: containers-storage reuses existing files "via hardlink or reflink when a matching full sha256 is found" (whole-file dedup); composefs currently requires zstd:chunked images or on-pull conversion. No measured saving was found. [snippet] — [containers-storage-zstd-chunked(1)](https://man.archlinux.org/man/containers-storage-zstd-chunked.1.en)
- **EROFS compression/dedup ratios** (EROFS project's own comparison, Wikipedia-snapshot and kernel-source datasets): uncompressed-tar baseline → EROFS 4k default 1201 MiB (36.4% saved), EROFS 64k 988 MiB (47.7%), SquashFS 128k 1110 MiB (41.2%); with fragments+dedupe EROFS 4k 379 MiB and 64k 310 MiB vs SquashFS 312–409 MiB. Column semantics not verified against the full page. [snippet] — [EROFS docs: dedupe comparison](https://erofs.docs.kernel.org/en/latest/comparison/dedupe.html)
- **LZMA in read-only images** gave "almost 60% reduction in space" at a decompression-speed cost in an independent SquashFS/EROFS comparison. [snippet] — [sigma-star: SquashFS vs EROFS](https://sigma-star.at/blog/2022/07/squashfs-erofs/)
- **Double storage** (compressed blob + unpacked snapshot) remains the documented behaviour of the containerd image store. [doc] — [containerd image store](https://docs.docker.com/engine/storage/containerd/)
- **`docker system df` image accounting was wrong in several Engine 29 releases**: fixes for "image size reporting to count only snapshots directly used by images" (moby#52901), "incorrect SHARED SIZE and UNIQUE SIZE … by including shared content blobs" (moby#52482), and `system prune` not counting unpacked data in reclaimed space (moby#52905). [doc] — [Engine 29 release notes](https://docs.docker.com/engine/release-notes/29/)
- **Anecdotal size**: 47 images, 18.72 GB, 88% reclaimable on one Mac; "5-25GB easily". [anecdote] — [dev.to](https://dev.to/nixeton/docker-ate-your-disk-reclaiming-20-50gb-on-macos-4k86)

### Inferences
- Old tags after rebuilds are the developer-machine version of the registry problem: each `docker build -t app:latest` after a source change leaves the previous image dangling; consecutive builds differ in a few files but share no layer below the first changed instruction. File-level dedup across versions of the *same* image should therefore save more locally than the cross-repository 6.9× suggests for popular bases, but this is unmeasured. [estimate]
- A from-scratch runtime can add file-level dedup invisibly if images stay addressable by their original digests: store each unique file once (content-addressed), build per-layer EROFS metadata that points at shared data blobs (EROFS chunk/blob-index or composefs-style). Compatibility cost is the same as round 1's "single-copy storage vs push": `docker push`/`docker save` must reproduce the original compressed layer bytes or re-fetch them.
- Slimming tools (multi-stage builds, distroless/Chainguard bases, `slim`, `dive`) change the image and therefore are user-side choices, not something a runtime may apply transparently; a runtime can only *report* (e.g. show per-layer waste).
- Pulling only the host platform is the default for `docker pull`; the all-platform cases are local multi-platform builds, `--platform` pulls for emulated images, and kind's import. [estimate from documented behaviour; no doc sentence quoted]

### Gaps
- No file- or chunk-level dedup measurement on a real developer image set (as opposed to a whole registry) was found. This is the single most valuable experiment for the project.
- I could not open the Zhao et al. PDFs (files.usenix.org and par.nsf.gov blocked/untried), so 97% / 96.8% / 6.9× / 1.8× are from search summaries of those papers.
- No published sizes for attestation manifests; they are JSON blobs and believed negligible (kB–low MB). [estimate]
- No zstd-in-EROFS ratio table found; `--squash` and experimental-squash status in Engine 29/30 not checked.

---

## 3. Containers (writable layers, logs, docker cp, checkpoints, core dumps, tmpfs)

### Takeaway
Stopped containers and logs are small on a typical developer machine (hundreds of MB to ~2 GB) but logs are the classic unbounded case: Docker Engine still defaults to `json-file` with no rotation, while Docker Desktop switched new containers to the rotating `local` driver in 4.94 — and logs are not counted by `docker system df`.

### Cited Findings
- **Stopped containers keep their writable layer**: "A stopped container's writable layers still take up disk space"; containers are not removed unless started with `--rm`. [doc] — [Prune unused Docker objects](https://docs.docker.com/engine/manage-resources/pruning/)
- **Engine default log driver is still `json-file` without rotation**: "By default, no log-rotation is performed. As a result, log-files stored by the default json-file logging driver can cause a significant amount of disk space to be used for containers that generate much output"; Docker keeps it "as a default to remain backwards compatible". [doc] — [Configure logging drivers](https://docs.docker.com/engine/logging/configure/)
- **Docker Desktop changed its default**: 4.94.0 "Changed the default logging driver for new Linux containers to `local` to enable automatic log rotation and reduce disk usage." Applies to *new* containers. [doc] — [Docker Desktop release notes](https://docs.docker.com/desktop/release-notes/)
- **`local` driver bound**: "preserves 100MB of log messages per container" (5 files × 20 MB) with compression of rotated files on by default. [doc] — [local logging driver](https://docs.docker.com/engine/logging/drivers/local/)
- **Logs are invisible to `docker system df`**: the command "does not include the disk space used by the log files". [snippet] — [code-maven: Docker uses a lot more disk-space than docker system df reports](https://code-maven.com/docker-uses-a-lot-of-diskspace)
- **Anecdotal size**: 12 containers, 1.24 GB, 95% reclaimable; "Usually 100MB-2GB total". [anecdote] — [dev.to](https://dev.to/nixeton/docker-ate-your-disk-reclaiming-20-50gb-on-macos-4k86)
- **Files written inside running containers are not returned to macOS automatically**: "Space is not freed automatically when files are deleted inside running containers" (round 1). [doc] — [Docker Mac FAQ](https://github.com/docker/docs/blob/main/content/manuals/desktop/troubleshoot-and-support/faqs/macfaqs.md)

### Inferences
- With Desktop ≥ 4.94 the per-container log bound is 100 MB, so 50 long-lived containers can still hold 5 GB of logs; containers created before the upgrade keep `json-file` until recreated.
- Core dumps, `docker cp` targets inside a container, and anything else a process writes land in the writable layer or a volume and are accounted as such; `docker checkpoint` (CRIU, experimental) writes memory images under the engine's container directory, sized like the container's RSS. No Docker-specific numbers were found for either. [estimate]
- New-runtime answer: per-container sparse upper file (round 1) makes "delete container = unlink"; apply a default log cap and count logs in the per-object accounting; offer transparent compression of the upper (see section 8). A tmpfs upper would cost zero disk but breaks `docker stop`/`start` persistence (round 1), so it can only be opt-in (it already is: `--tmpfs`, `--read-only`).

### Gaps
- No source found for checkpoint sizes, core-dump behaviour in Docker Desktop's VM (core_pattern), or `docker cp` temporary files.
- Whether Engine 30 changes the Engine-side default log driver was not found (no Engine 30 release-notes page existed at the docs path tried).

---

## 4. Volumes (anonymous, named, drivers, bind mounts, prune semantics)

### Takeaway
Volumes are the one category that is user data, not cache, so no runtime may delete them automatically; the waste is orphaned anonymous volumes and forgotten database volumes, and the default prune commands deliberately skip named volumes since Engine 23.

### Cited Findings
- "Volumes are never removed automatically, because to do so could destroy data." `docker volume prune` by default removes only **anonymous** unused volumes; "Named volumes that aren't attached to a container are left alone unless you pass `--all` / `-a`". [doc] — [Prune unused Docker objects](https://docs.docker.com/engine/manage-resources/pruning/); [docker volume prune reference](https://github.com/docker/cli/blob/master/docs/reference/commandline/volume_prune.md)
- `docker system prune` does not touch volumes; `--volumes` adds only anonymous ones; even `docker system prune -a --volumes` leaves unused named volumes. [doc] — [docker system prune reference](https://github.com/docker/cli/blob/master/docs/reference/commandline/system_prune.md)
- **Anecdotal size**: 23 local volumes, 8.31 GB, 95% reclaimable; "2-15GB. Database volumes (Postgres, MySQL, MongoDB) can individually be several GB." [anecdote] — [dev.to](https://dev.to/nixeton/docker-ate-your-disk-reclaiming-20-50gb-on-macos-4k86)
- **Larger anecdote** (Unraid, Linux host): docker.img 82% full, 159 GB used, attributed largely to dangling anonymous volumes. [snippet][anecdote] — [Unraid forum thread](https://forums.unraid.net/topic/200483-solved-dockerimg-was-82-full-159gb-used-dangling-anonymous-volumes-prometheus-mapping-error-and-a-strange-btrfs-space-recovery/)
- **Dev Containers push data into volumes on purpose** on macOS/Windows: "Clone Repository in Container Volume" uses "an isolated, local Docker named volume"; the recommended performance trick is a named volume for `node_modules`; another documented pattern is a volume at `/root/.vscode-server`. [doc] — [VS Code: Improve container performance](https://github.com/microsoft/vscode-docs/blob/main/remote/advancedcontainers/improve-performance.md); [VS Code Dev Containers tips](https://github.com/microsoft/vscode-docs/blob/main/docs/devcontainers/tips-and-tricks.md)

### Inferences
- Bind-mount targets (`node_modules`, build outputs) are host files in the project tree, outside Docker's accounting and outside this runtime's control; the Dev Containers advice above moves exactly those bytes *into* Docker volumes, i.e. into the VM disk.
- New-runtime answer: one sparse file (or host directory-backed block file) per volume so deletion is exact; transparent compression and reflink-based dedup for volumes (section 8); surface "volumes not attached for N days" with sizes. Never auto-delete. Compatibility cost: none if POSIX semantics inside the guest are unchanged.
- Third-party volume drivers/plugins store data wherever the plugin decides; on desktop machines they are rare. [estimate]

### Gaps
- `docker compose down` leaving named and anonymous volumes unless `-v` is passed is long-standing behaviour but I did not fetch a doc page quoting it this round.
- No survey of typical volume totals on developer machines beyond the anecdotes above.

---

## 5. Networks, plugins, extensions and miscellaneous engine/Desktop state (Scout, Kubernetes, Model Runner, app bundle, swap, update residue)

### Takeaway
Most of this category is negligible, with three exceptions that can each reach GB to tens of GB and are invisible to `docker system df`: Model Runner model files, Desktop Kubernetes images, and host-side residue (app bundle, old ISOs, swap, leftover disk images).

### Cited Findings
- **Networks**: "Network information isn't shown, because it doesn't consume disk space." [doc] — [docker system df reference](https://github.com/docker/cli/blob/master/docs/reference/commandline/system_df.md)
- **Docker Scout cache (HOST)**: temporary SBOM-generation directory under the OS temp dir (`DOCKER_SCOUT_CACHE_DIR` overrides) plus cached SBOMs at `~/.docker/scout/sbom`; the doc example totals 4 MB for 9 SBOMs (42 kB–1.0 MB each); `docker scout cache prune` deletes only temporary data unless `--sboms` is given. [doc] — [docker scout cache df](https://github.com/docker/scout-cli/blob/main/docs/scout_cache_df.md); [docker scout cache prune](https://github.com/docker/scout-cli/blob/main/docs/scout_cache_prune.md)
- **Docker Model Runner**: models are "pulled from Docker Hub … stored locally" and "cached locally"; removing the runner keeps models unless `uninstall-runner --models` is used. [doc] — [Get started with DMR](https://docs.docker.com/ai/model-runner/get-started/). Tensor files "are stored differently (and separately) from images because (1) they're high-entropy and not particularly compressible and (2) the inference engine needs direct access to the files" for `mmap()`. [doc] — [Docker blog: how we designed Model Runner](https://www.docker.com/blog/how-we-designed-model-runner-and-whats-next/). On Docker Engine (Linux) they live in a named volume `docker-model-runner-models` mounted at `/models`. [issue] — [Docker forum thread 152814](https://forums.docker.com/t/docker-model-runner-permission-problems-cant-install-new-models-cant-delete-old-ones/152814). On Docker Desktop a forum user reports `~/.docker/models` in the user profile (host side, not in the VM). [snippet][anecdote] — [Docker forum thread 151970](https://forums.docker.com/t/pulling-a-model-stores-it-only-in-the-temp-files-and-never-get-transferred/151970). Own accounting commands exist: `docker model df`, `docker model rm`, `docker model purge`. [snippet] — [docker model df reference](https://docs.docker.com/reference/cli/docker/model/df)
- **Desktop Kubernetes**: runs "within Docker containers"; `kind` mode pulls `kindest/node`, `envoy`, `desktop-cloud-provider-kind`, `desktop-containerd-registry-mirror`; `kubeadm` mode pulls the control-plane images plus `desktop-storage-provisioner` etc.; `docker desktop kubernetes images list` shows them; clusters are not upgraded automatically (old images stay until reset). [doc] — [Docker Desktop Kubernetes](https://docs.docker.com/desktop/use-desktop/kubernetes/). `kindest/node` is ~340–430 MB compressed per tag on amd64. [snippet] — [Docker Hub kindest/node tags](https://hub.docker.com/r/kindest/node/tags)
- **kubeadm mode shares the engine image store; kind mode does not** — user report that locally built images are immediately usable in kubeadm mode but must be loaded into kind-mode clusters, with a community answer that each kind node has its own image cache. [issue] — [Docker forum thread 147992](https://forums.docker.com/t/docker-desktop-kubernetes-provisioned-by-kind-doest-share-the-same-registry-cache-as-docker-engine/147992)
- **System containers are hidden from accounting views by default**: "Show system containers (advanced)" for Kubernetes and "Show Docker Extensions system containers" are off by default; Extensions themselves are "Turned off by default". [doc] — [Docker Desktop settings](https://docs.docker.com/desktop/settings-and-maintenance/settings/)
- **VM swap file**: "1 GB default" on Mac, Linux, Windows Hyper-V; in WSL 2 mode swap is configured through `.wslconfig`. [doc] — [Docker Desktop settings](https://docs.docker.com/desktop/settings-and-maintenance/settings/)
- **Windows update residue**: "Fixed unbounded growth of the WSL2 ISO cache. Old `docker-desktop.iso` and `docker-wsl-cli.iso` entries are now removed when a new version is installed" — listed under Desktop 4.76.0. [doc] — [Docker Desktop release notes](https://docs.docker.com/desktop/release-notes/). Round 1 cited ~1.5 GB of stale ISOs per update before the fix ([desktop-feedback #412](https://github.com/docker/desktop-feedback/issues/412)).
- **Residual host directories after uninstall** — Windows: `C:\ProgramData\Docker`, `C:\ProgramData\DockerDesktop`, `%LOCALAPPDATA%\Docker`, `%APPDATA%\Docker`, `%APPDATA%\Docker Desktop`, `%USERPROFILE%\.docker`; macOS: `~/Library/Group Containers/group.com.docker`, `~/Library/Containers/com.docker.docker`, `~/.docker`. [doc] — [Uninstall Docker Desktop](https://docs.docker.com/desktop/uninstall/)
- **App bundle**: a third-party cleanup guide lists `/Applications/Docker.app` at roughly 1.5 GB. [snippet][anecdote] — [cleardisk guide](https://bysiber.github.io/cleardisk/blog/docker-disk-space-cleanup-mac.html)
- **VM disk space leak fixed in 2026**: "repeatedly replacing files on a shared folder leaked VM disk space until Docker Desktop was restarted" (fixes desktop-feedback#619). [doc] — [Docker Desktop release notes](https://docs.docker.com/desktop/release-notes/)
- **Resource Saver is not a disk feature**: it "reduces Docker Desktop's CPU and memory utilization on the host by 2 GBs or more, by automatically stopping the Docker Desktop Linux VM" after 5 idle minutes; it does no pruning. [doc] — [Resource Saver](https://docs.docker.com/desktop/use-desktop/resource-saver/)
- **Reclaim display bugs**: the Images view's reclaimable value "staying at 0" was fixed in three separate 2026 releases. [doc] — [Docker Desktop release notes](https://docs.docker.com/desktop/release-notes/)

### Inferences
- Model Runner is potentially the largest single consumer on machines that use it: GGUF models are typically 1–40+ GB each and, being high-entropy, gain nothing from compression; only dedup of identical blobs across tags helps. On Desktop the files appear to sit on the host filesystem, which means they are exactly reclaimable on delete but are not shown by `docker system df` or the Desktop disk meter. [estimate for sizes; location is a single forum report]
- Desktop Kubernetes costs roughly 1–3 GB of images inside the VM (node image uncompressed + control-plane/add-on images), more per extra kind node because each node container unpacks its own images. [estimate]
- Swarm raft logs, plugin rootfs, CLI plugin binaries (`~/.docker/cli-plugins` — usually symlinks into the app bundle, as the DMR docs' `ln -s /Applications/Docker.app/Contents/Resources/cli-plugins/docker-model` instruction suggests), contexts and config in `~/.docker` are MBs at most. [estimate]
- New-runtime answer: ship a smaller bundle (round-1 estimate 0.1–0.3 GB for kernel+init+engine), no swap file by default (or a sparse one), no per-update ISO cache, and one accounting command that covers host-side stores (models, scout, local cache dirs) as well as the engine.

### Gaps
- No authoritative size for Docker.app, the Windows install directory, OrbStack.app or Podman Desktop was found (desktop.docker.com blocked; vendor docs do not publish it).
- Model Runner's exact storage path on Docker Desktop for macOS and Windows is not documented; the `~/.docker/models` claim is one forum user's statement. A forum participant in November 2026 also implied DMR might be being superseded/deprecated; I found no official statement and treat that as unverified.
- Nothing found on: Docker Debug toolbox image size, Docker Offload/Build Cloud local leftovers, diagnostic-bundle and crash-dump sizes, Desktop log directory size, memory-hibernation files. These remain unquantified.
- WSL2 `swap.vhdx` (25% of RAM default) and leftover old-VMM disk images were covered in round 1 and not re-verified.

---

## 6. Adjacent tools (kind, k3d, minikube, Dev Containers, Testcontainers, DinD, local registries, Compose)

### Takeaway
Every nested-engine tool (kind, k3d, minikube, DinD) keeps a private image store inside a container or volume, so an image the host engine already has is stored again once per cluster and, for kind/k3d, once per node — a clean multiplication that only a shared content-addressed store or a store-backed registry mirror can remove.

### Cited Findings
- **kind**: `kind load docker-image` copies host-engine images into the cluster; node contents are inspected with `docker exec <node> crictl images`, i.e. each node runs its own containerd. [doc] — [kind quick start](https://kind.sigs.k8s.io/docs/user/quick-start/). "kind load docker-image loads an image to all nodes" unless `--nodes` is given. [snippet] — [kind#3465](https://github.com/kubernetes-sigs/kind/issues/3465). kind's own troubleshooting for disk-full failures is `docker system prune` / `docker image prune`. [doc] — [kind known issues](https://kind.sigs.k8s.io/docs/user/known-issues/)
- **k3d**: image import saves images from the host daemon to a tarball and runs `ctr image import` in each node. [snippet] — [k3d PR #91](https://github.com/k3d-io/k3d/pull/91)
- **minikube (docker driver)** "stores its images within a Docker volume". [snippet, low-quality source] — [minikube disk space cleanup article](https://adhdecode.com/articles/minikube/minikube-disk-space-cleanup/)
- **Docker-in-Docker**: the official `dind` image declares a volume at `/var/lib/docker`; each run creates a new anonymous volume that "Docker does not delete", producing volume sprawl. [snippet][issue] — [Docker forum: DinD share storage layers with host](https://forums.docker.com/t/docker-in-docker-share-storage-layers-with-host/22041)
- **Docker Desktop already ships a store-backed mirror for its own kind mode**: the kind provisioner pulls `docker/desktop-containerd-registry-mirror`. [doc] — [Docker Desktop Kubernetes](https://docs.docker.com/desktop/use-desktop/kubernetes/)
- **Testcontainers**: always pulls helper images (`testcontainers/ryuk`, a tiny `alpine`, optionally `sshd`, `vnc-recorder`, `socat`); Ryuk "is responsible for container removal and automatic cleanup". [doc] — [Testcontainers configuration](https://github.com/testcontainers/testcontainers-java/blob/main/docs/features/configuration.md). With the experimental reuse feature "containers won't stop after all tests are finished" and resource cleanup is not fully working. [doc] — [Testcontainers reusable containers](https://github.com/testcontainers/testcontainers-java/blob/main/docs/features/reuse.md)
- **Dev Containers**: VS Code's own guidance for "out of disk space" is manual `docker image prune` / `docker system prune --all`; removing a dev container "does not clean up any images you may have downloaded". [doc] — [VS Code Dev Containers tips](https://github.com/microsoft/vscode-docs/blob/main/docs/devcontainers/tips-and-tricks.md)
- **Compose with Resource Saver** rebuilt locally built images on every wake until fixed in 2026 (desktop-feedback#507) — an example of adjacent behaviour multiplying build cache. [doc] — [Docker Desktop release notes](https://docs.docker.com/desktop/release-notes/)

### Inferences
- Duplication factor for kind/k3d ≈ 1 (host engine copy, compressed + unpacked under the containerd store) + N nodes × unpacked copy (+ compressed blob in each node's containerd unless discarded). A 1 GB app image loaded into a 3-node kind cluster therefore plausibly costs 4–5 GB in the VM. [estimate — no measurement found]
- A local `registry:2` used to feed clusters adds one more compressed copy in its volume; dev-container "features" produce an extra derived image per configuration and per rebuild, mostly sharing base layers. [estimate]
- How a new runtime can dedup this without the nested tools changing:
  1. **Block/extent-level sharing under the nested store**: because the nested engine's `/var/lib/containerd` is a volume the runtime provides, a reflink-capable or dedup-capable guest filesystem under all volumes lets identical unpacked files share extents regardless of which engine wrote them. Fully transparent; cost is CPU for hashing or reliance on copy paths that reflink.
  2. **Transparent pull-through mirror**: configure node containerd (kind/k3d accept registry mirror config) to pull from a mirror that serves blobs straight from the host engine's content store, as Docker Desktop's `desktop-containerd-registry-mirror` does. Saves the *download* and the tarball round-trip, but each node still unpacks its own snapshot unless combined with (1).
  3. **Shared snapshotter** exposed into nested containerd is not transparent (requires changing node images) — flag as a compatibility break.
- Testcontainers' cost is helper images (tens of MB) plus whatever reusable containers and their anonymous volumes leave behind; LocalStack/Supabase-style stacks are ordinary multi-GB image sets plus named database volumes. [estimate]

### Gaps
- No published measurement of per-node duplication for kind/k3d/minikube; no uncompressed size for `kindest/node` (Docker Hub not reachable from this sandbox).
- Nothing authoritative found on dev-container volume naming/accumulation (`vscode` extension volumes), `act` runner image sizes (commonly cited as multi-GB to tens of GB for the "full" image, unverified), or Supabase/LocalStack footprints.
- Whether a kind node's `/var` is an anonymous volume vs the container writable layer (affects which `docker system df` row it lands in) was not verified from source this round.

---

## 7. Pruning semantics, automation, and why `docker system df` under-reports

### Takeaway
Docker's stated policy is that nothing except build cache is ever collected automatically, and `docker system df` reports only what the default engine's metadata knows about — so a machine can hold tens to hundreds of GB that neither any prune command reaches nor any Docker command displays.

### Cited Findings
- **Policy**: "Docker takes a conservative approach to cleaning up unused objects … These objects are generally not removed unless you explicitly ask Docker to do so." [doc] — [Prune unused Docker objects](https://docs.docker.com/engine/manage-resources/pruning/)
- **Exact scopes** [doc] — [Prune unused Docker objects](https://docs.docker.com/engine/manage-resources/pruning/), [system prune reference](https://github.com/docker/cli/blob/master/docs/reference/commandline/system_prune.md):
  - `docker system prune`: all stopped containers, all unused networks, dangling images, unused build cache (incl. cache mounts). Not volumes, not tagged images.
  - `-a`: also all images not used by a container, and "all build cache".
  - `--volumes`: also unused **anonymous** volumes only.
  - `docker volume prune -a`: the only command that removes unused named volumes.
  - `docker buildx prune`: only the currently selected builder; `--all` to include internal/frontend records; supports `--reserved-space`, `--max-used-space`, `--min-free-space`, `--filter until=…` (LRU by last use). [doc] — [buildx prune reference](https://github.com/docker/buildx/blob/master/docs/reference/buildx_prune.md)
  - `--filter until=24h` works for system, image, container, network prune.
- **`docker system df` rows** are Images, Containers, Local Volumes (plus Build Cache in current output, as in the dev.to sample); the command "traverses the filesystem of every image, container, and volume" and is expensive. [doc] — [system df reference](https://github.com/docker/cli/blob/master/docs/reference/commandline/system_df.md)
- **It reads metadata, not the disk**: per a Docker maintainer, disk usage "comes from the containerd metadata database, not the filesystem"; in the same issue 265.5 GB was reported with no image listed, and elsewhere 195 GB sat in `/var/lib/containerd` with nothing prunable. [issue] — [moby/moby#52539](https://github.com/moby/moby/issues/52539)
- **Concurrency bugs** between df/prune fixed during Engine 29 ("`docker system df` failing when run concurrently with `docker system prune`", "rw layer snapshot not found"). [doc] — [Engine 29 release notes](https://docs.docker.com/engine/release-notes/29/)
- **Real-world gap**: Docker.raw "40-60GB even when docker system df reports only 15-20GB"; the author's quarterly `docker system prune -a --volumes` "typically frees 15-30GB"; total before cleanup 67 GB. [anecdote] — [dev.to](https://dev.to/nixeton/docker-ate-your-disk-reclaiming-20-50gb-on-macos-4k86)
- **OrbStack**: documented contract is automatic shrink of the data image on delete (round 1, [OrbStack FAQ](https://docs.orbstack.dev/faq)); I found no documented auto-prune of images/cache in OrbStack's FAQ or settings pages (text search of both pages for "prune" returned nothing). [doc — negative finding]

### Inferences
- What `docker system df` omits, compiled from the sections above: (1) container logs; (2) caches of every non-default builder; (3) leaked/orphaned containerd snapshots and blobs; (4) the inactive image store after a store switch (round 1); (5) images inside nested engines (seen only as an opaque volume/container size); (6) Model Runner models (`docker model df`); (7) Scout caches (`docker scout cache df`); (8) host-side `type=local` cache directories and exported `.dockerbuild`/`docker save` tarballs; (9) everything host-side from section 5 (bundle, ISOs, swap, old disk images); (10) VM-disk slack (round 1). Four separate `df`-style commands exist (`system df`, `buildx du`, `model df`, `scout cache df`) and none covers the host file.
- A new runtime's accounting requirement follows directly: one command/API that reports host bytes per object for all ten classes; `docker system df` output must keep its format (compat) but can be made truthful, with an extended view for the rest.
- Automation that is safe without behaviour change: LRU eviction of build cache (already allowed), dangling images older than N days (they are unreachable by tag; `docker run <id>` by digest would break, so make it opt-in or long-TTL), stopped-container logs truncation — **not** safe: tagged images, stopped containers, any volume.

### Gaps
- containerd's own GC timing knobs (scheduler `pause_threshold`, `deletion_threshold`, `schedule_delay`) and whether snapshot removal is synchronous in Engine 29/30 were not researched this round; moby#52539 is about leaked references rather than GC delay, so the brief's "snapshot GC delay" framing is not confirmed by that issue.
- No evidence found either way for scheduled prune in Docker Desktop (no such setting appears in the settings doc).

---

## 8. Cross-cutting techniques for a from-scratch runtime, and the ranked table

### Takeaway
The complete answer is four mechanisms applied to every consumer rather than only image layers — one content-addressed store, transparent compression, a single LRU disk budget, and truthful host-byte accounting — plus sharing that store with nested engines; published evidence supports large savings at registry scale (up to 6.9×) and ~36–60% from read-only compression, but none of it has been measured on a developer machine and dedup can backfire without care.

### Cited Findings
- File-level dedup potential: 6.9× capacity reduction vs 1.8× from layer sharing on Docker Hub. [paper][snippet] — [IBM Research summary](https://www.research.ibm.com/publications/large-scale-analysis-of-docker-images-and-performance-implications-for-container-storage-systems)
- Dedup has a restore cost: "existing deduplication techniques largely degrade the performance of registry because of layer restore overhead" — relevant to `docker push`/`save` which must rebuild original layers. [paper] — [DupHunter, USENIX ATC 2020](https://www.usenix.org/conference/atc20/presentation/zhao)
- Chunk dedup can increase size without a shared dictionary (419 MB vs 342 MB), and saves 10–55% with one. [doc] — [Nydus chunk dedup docs](https://github.com/dragonflyoss/nydus/blob/master/docs/chunk-deduplication.md)
- Read-only compression: EROFS 36–48% saved without dedupe on the project's dataset, more with fragments+dedupe; LZMA ~60%. [snippet] — [EROFS dedupe comparison](https://erofs.docs.kernel.org/en/latest/comparison/dedupe.html), [sigma-star](https://sigma-star.at/blog/2022/07/squashfs-erofs/)
- Model files are "high-entropy and not particularly compressible". [doc] — [Docker blog on Model Runner design](https://www.docker.com/blog/how-we-designed-model-runner-and-whats-next/)
- LRU with a budget already exists for one consumer (BuildKit `reservedSpace`/`maxUsedSpace`/`minFreeSpace`). [doc] — [Build garbage collection](https://docs.docker.com/build/cache/garbage-collection/)
- Host reflink constraints (round 1): APFS clones are available on macOS; Windows block cloning is ReFS-only with limits such as 8,175 references per region. [doc] — [Microsoft: ReFS block cloning](https://learn.microsoft.com/en-us/windows-server/storage/refs/block-cloning)
- Sparse-VHDX on NTFS caused fragmentation failure and data loss in one December 2026 report (round 1) — a correctness risk for any design relying on hole-punching large NTFS files. [issue] — [WSL #42581](https://github.com/microsoft/WSL/issues/42581)

### Inferences

**Technique → consumer matrix (design reasoning, not measured):**

| Technique | Applies to | Transparent? | Risk / compatibility cost |
|---|---|---|---|
| Content-addressed file store shared by layers, build cache, nested engines | images, old tags, build cache records, kind/k3d/dind copies, registry volumes | Yes for reads | Must regenerate exact compressed layer bytes for push/save (round 1); hash CPU; hardlink-style sharing must never be writable (use reflink/CoW or read-only lower) |
| Reflink/extent dedup under writable data | volumes, container uppers, cache mounts, nested `/var/lib/*` | Yes | Needs a CoW guest filesystem (btrfs/XFS reflink) or offline dedup; fragmentation; on plain NTFS host no reflink, so sharing must happen inside guest-visible block files |
| Transparent compression | immutable layers (EROFS lz4hc/zstd/lzma), writable uppers/volumes (btrfs zstd / f2fs), logs | Yes | CPU; `docker system df`/`du` sizes vs host bytes diverge (already true today); database volumes with O_DIRECT gain little; models gain nothing |
| Global LRU budget | build cache, cache mounts, dangling images, pulled-but-unused blobs | Yes for cache; **No** for images/containers/volumes | Auto-removing dangling images changes observable `docker images -a` output → opt-in |
| Drop compressed blobs after unpack; re-fetch/re-compress on push | image store | Mostly | Round 1's central trade (digest fidelity, offline push) |
| One store for nested engines via mirror + extent sharing | kind/k3d/minikube/dind | Yes if done below the volume; mirror needs node registry config (kind/k3d expose it) | None observable; fallback is today's behaviour |
| Truthful per-object host-byte accounting | everything | Additive | Keep `docker system df` format; add extended view |

**Final ranked table — typical GB on a real developer machine.** All "typical" ranges are my estimates assembled from the tagged sources; they are not survey data (no survey exists that I could find).

| # | Consumer | Location | Typical wasted GB (source) | Seen by `docker system df`? | Best mitigation today (stock tools) | New-runtime answer | Compat cost |
|---|---|---|---|---|---|---|---|
| 1 | VM-disk slack (freed blocks not returned) | HOST | 1.3×–6× of content; tens to 200+ GB [issue, round 1] | No | Mac: prune, then wait for or trigger reclaim (round 1); Win: manual offline VHDX compaction | No shared disk image; per-object host files | None |
| 2 | Model Runner models (only if used) | HOST on Desktop (unverified) / volume on Engine [issue] | 1–40+ GB per model [estimate] | No (`docker model df`) | `docker model rm` / `purge` | Blob-level dedup across tags; include in accounting; no compression | None |
| 3 | Build cache, default builder | VM | 5–20 GB common, >30 GB possible [anecdote]; capped ~20 GB on Desktop [doc]; up to 80% of disk on Engine [code] | Yes (row "Build Cache") | Lower `defaultKeepStorage`/`defaultReservedSpace`; `docker builder prune --filter until=…` | Shared store + global LRU; dedup against image layers | None (slower cold rebuilds) |
| 4 | Unused/old-tag/dangling images | VM | 5–25 GB [anecdote]; 88% reclaimable in sample | Yes | `docker image prune -a --filter until=…` on a schedule | File-level dedup (unmeasured locally; 6.9× at registry scale [paper]); compression 36–60% [snippet] | Push/save fidelity |
| 5 | Leaked/orphaned snapshots & cache refs | VM | 0 normally; 28–265 GB when it happens [issue] | Wrong or no | Restart daemon, prune; last resort wipe data dir | Store whose accounting is derived from the files; refcount audit at startup | None |
| 6 | Compressed+uncompressed double storage | VM | ~+30% of images [issue, round 1] | Partly | None (RFC for Engine 30) | Single copy | Push/save fidelity |
| 7 | Extra builders (`docker-container`) | VM volume `buildx_buildkit_*_state` + own image | 0 or 10–100 GB (cap 60%/100 GB each) [doc]; ~100 GB case [snippet] | No (opaque volume at best) | `docker buildx du/prune --builder X`; `docker buildx rm` without `--keep-state` | Back all builders with the shared store and one budget | None |
| 8 | Nested engines (kind/k3d/minikube/dind, Desktop K8s) | VM, inside node containers/volumes | 1–3 GB base per cluster + N× every loaded image [estimate] | Only as opaque size | Delete clusters; `--nodes` on load; local registry instead of load | Extent sharing under volumes + store-backed mirror | None |
| 9 | Volumes (orphaned anonymous, forgotten DBs, dev-container volumes) | VM | 2–15 GB [anecdote]; 8.31 GB sample | Yes | `docker volume prune` (anonymous), `-a` after review; `compose down -v` | Per-volume file, compression, idle report; never auto-delete | None |
| 10 | Host-side cache exports and archives (`--cache-to type=local`, `docker save` tars, `.dockerbuild`) | HOST / PROJECT | Unbounded growth per doc; size unmeasured | No | `reset=true` (Buildx ≥ 0.35) or delete directory | Out of runtime's control; can only report known paths | None |
| 11 | App bundle, old ISOs, swap, stale disk images | HOST | ~1.5 GB bundle [snippet]; 1 GB swap [doc]; ISOs ~1.5 GB/update before 4.76 [doc/issue]; WSL swap 25% RAM [round 1] | No | Update to ≥ 4.76; reduce swap; delete old VMM data | Small bundle, sparse/no swap, no residue | None |
| 12 | Container logs | VM | Unbounded on Engine default [doc]; ≤100 MB/container on Desktop ≥ 4.94 [doc] | No [snippet] | `log-driver: local` or `max-size` | Default cap + compression + accounting | Rotation discards old lines (already Desktop behaviour) |
| 13 | Stopped containers' writable layers | VM | 0.1–2 GB [anecdote] | Yes | `docker container prune`, `--rm` | Per-container upper file; unlink on rm | None |
| 14 | Scout/SBOM cache, build history, attestations, networks, plugins, `~/.docker` | HOST / VM | MBs (4 MB doc example; history capped at 50 entries/48 h) [doc] | No | `docker scout cache prune --sboms` | Nothing needed | None |

Rows 2, 5, 7, 8 and 10 are the ones round 1 did not cover and that neither `docker system df` nor `docker system prune` addresses.

### Gaps
- **Certainty caveat for the report writer**: this inventory is as complete as documentation, source and issue trackers allow, but "100% sure" is not supportable — several consumers have no published size (Docker Debug images, Offload leftovers, diagnostics/crash dumps, hibernation files, dev-container volumes, act images), and no dedup/compression saving has been measured on a developer workload. The honest claim is: every consumer found has a mitigation that does not break compatibility except the two flagged trade-offs (push/save byte fidelity when blobs are dropped or deduped; opt-in for auto-removal of anything other than build cache).
- No data on correctness incidents from transparent compression/dedup under container workloads (btrfs/f2fs) was gathered this round.
- No survey of developer machines exists in the sources reached; the ranking order between rows 3, 4 and 9 rests on one blog author's sample and Docker's own doc examples.
- **Blocked hosts** (refused by the sandbox proxy, not retried): `desktop.docker.com`, `code.visualstudio.com`, `files.usenix.org`, `d2glxqk2uabbnd.cloudfront.net` (asset host hit while fetching a docs page). `github.com` issue/PR pages and `api.github.com` returned HTTP 403 "GitHub access to this repository is not enabled for this session" for moby/moby, docker/buildx (only `raw.githubusercontent.com` file fetches worked; one WebFetch of moby#52539 succeeded). `erofs.docs.kernel.org`, `hub.docker.com`, `par.nsf.gov`, `sigma-star.at`, `kind.sigs.k8s.io` were not fetched directly (content taken from search snippets or from the equivalent raw GitHub file).
