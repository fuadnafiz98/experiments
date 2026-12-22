# Single-copy layer storage in Docker Engine (containerd image store) versus push, save, build, commit, load and digests

Research date: 22 Dec 2026. Evidence tags: **[code]** read in a fresh clone, **[doc]** official documentation or release notes, **[issue]** GitHub issue/PR or commit message, **[snippet]** search-result excerpt only, **[measured]** run by me in the sandbox (no dockerd or containerd was started).

Source revisions cloned and grepped (all `--depth 1`, moby deepened to Oct 2025):

| Repo | Commit | Date | Version marker |
|---|---|---|---|
| moby/moby | `18a6432` | 2026-12-21 | master; latest release tag `docker-v29.10.2`; BuildKit vendored at `v0.35.0-rc1` |
| containerd/containerd | `8f7d548` | 2026-12-20 | `version.go` says `2.4.0+unknown` |
| moby/buildkit | `6cb726f` | 2026-12-22 | master |
| vbatts/tar-split | `742c0d9` | 2026-12-07 | v0.12.5 |
| erofs/erofs-utils | `0538bc0` | 2026-12-13 | ChangeLog top entry 1.9.4 (19 Aug 2026) |
| containerd/stargz-snapshotter | `5f997da` | 2026-12-16 | |
| awslabs/soci-snapshotter | `f70647b` | 2026-12-17 | |

Line numbers below refer to those commits; links point at the default branch.

---

## 1. Ground truth in code: what happens when layer blobs are missing from the content store

### Takeaway
Stock dockerd never discards layer blobs on its own and has no option to do so (as of master, 21 Dec 2026). When blobs are missing anyway, everything that only needs the manifest, config and snapshots keeps working (run, create, tag, inspect, history, rmi, commit); `docker push` still succeeds to the same repository or the same registry (existence check and cross-repo mount happen before any local read) and fails with a not-found error for any other registry; `docker save` silently writes an archive without the layers. dockerd does not re-fetch missing blobs for push or save.

### Cited Findings

**Pull always keeps blobs; no discard knob in dockerd**
- [code] `PullImage` passes `containerd.WithPullUnpack` and, unless the snapshotter is lazy, `containerd.WithUnpackFetchAllContent()` with the comment "Fetch missing layer content even when snapshots already exist, so the pulled image can also be saved or pushed." — [moby `daemon/containerd/image_pull.go` L224-L237](https://github.com/moby/moby/blob/master/daemon/containerd/image_pull.go)
- [code] `grep -i "discard|lazy.?unpack|snapshot.?gc|ChildGCLabelsFilterLayers|WithDiscardUnpackedLayers"` over `daemon/containerd`, `daemon/config`, `daemon/command` returns nothing relevant. dockerd has no equivalent of CRI's `discard_unpacked_layers`. — [moby `daemon/containerd/`](https://github.com/moby/moby/tree/master/daemon/containerd)
- [code] The only related switch is the daemon feature `"lazy-pull"`: default true only for snapshotters named `nydus`, `overlaybd`, `soci`, `stargz`; it skips the fetch-all step, so a layer blob is left out only when its snapshot already exists or the snapshotter can mount it remotely. It never deletes a blob that was downloaded. — [moby `image_pull.go` L309-L348](https://github.com/moby/moby/blob/master/daemon/containerd/image_pull.go)
- [doc] Same behaviour documented; `lazy-pull` shipped in Engine 29.9.0. "`docker save` can fail or produce an incomplete archive without reporting an error. `docker push` cannot upload missing layers, but can reuse them if the target registry supports mounting them from the source repository." — [Docker docs: containerd image store](https://docs.docker.com/engine/storage/containerd/), [Engine 29 release notes, 29.9.0](https://docs.docker.com/engine/release-notes/29/)
- [issue] Commit `b82902615` (18 Sep 2026, PR #53615) lists how blobs go missing today even on overlayfs: "Image content is deleted while a container keeps the unpacked snapshots alive"; "Two images share the same uncompressed layers but reference differently compressed blobs"; "An image is loaded from a graphdriver archive containing uncompressed layers, then pulled from a registry that serves compressed layers." — [moby PR #53615](https://github.com/moby/moby/pull/53615)

**containerd's discard mechanism (what a dockerd patch would reuse)**
- [code] CRI implements `discard_unpacked_layers` by adding one pull option: `containerd.WithChildLabelMap(containerdimages.ChildGCLabelsFilterLayers)`. `ChildGCLabelsFilterLayers` returns no GC reference label for layer media types, so the manifest stops holding the layer blobs and the garbage collector deletes them once the pull lease ends. — [containerd `internal/cri/server/images/image_pull.go` L320-L323](https://github.com/containerd/containerd/blob/main/internal/cri/server/images/image_pull.go), [containerd `core/images/mediatypes.go` L237-L244](https://github.com/containerd/containerd/blob/main/core/images/mediatypes.go)
- [code] The CRI transfer-service path still carries "TODO: Add support for DisableSnapshotAnnotations, DiscardUnpackedLayers and unpackDuplicationSuppressor". — [containerd `internal/cri/server/images/image_pull.go` L186](https://github.com/containerd/containerd/blob/main/internal/cri/server/images/image_pull.go)
- [code] The same option exists for import: `containerd.WithDiscardUnpackedLayers()` (`client/import.go` L119-L121, L244), used by `ctr images import`. dockerd's load path does not call it. — [containerd `client/import.go`](https://github.com/containerd/containerd/blob/main/client/import.go)

**`docker push` with missing layer blobs**
- [code] containerd's push handler asks the registry first and reads local content only afterwards: `cw, err = pusher.Push(ctx, desc)`; `if errdefs.IsAlreadyExists(err) { return nil }`; only then `provider.ReaderAt(ctx, desc)`. — [containerd `core/remotes/handlers.go` L202-L234](https://github.com/containerd/containerd/blob/main/core/remotes/handlers.go)
- [code] `dockerPusher.push` does `HEAD /v2/<repo>/blobs/<digest>`; on 200 it returns `ErrAlreadyExists` ("content … on remote"). Otherwise it issues `POST /blobs/uploads/?mount=<digest>&from=<repo>` when a `containerd.io/distribution.source.<registry>` annotation is present; on 201 it also returns `ErrAlreadyExists`. — [containerd `core/remotes/docker/pusher.go` L118-L258](https://github.com/containerd/containerd/blob/main/core/remotes/docker/pusher.go)
- [code] moby prepares for exactly this case. `findMissingMountable` walks the image, and for each blob whose `store.Info` is NotFound records a mount source if the source registry equals the target registry (`canBeMounted`, manifests and indexes excluded). `wrapWithFakeMountableBlobs` then fakes `Info()` for those digests ("Create a store which fakes the local existence of possibly mountable blobs. Otherwise they can't be pushed at all."). — [moby `daemon/containerd/image_push.go` L147-L156, L337-L460](https://github.com/moby/moby/blob/master/daemon/containerd/image_push.go), [moby `daemon/containerd/store.go` L23-L57](https://github.com/moby/moby/blob/master/daemon/containerd/store.go)
- [code] If the blob is neither present remotely nor mountable, `ReaderAt` returns NotFound; moby retries once with a single-platform manifest if the target was an index, then emits `auxprogress.ContentMissing` and returns `errdefs.NotFound`. There is no fetch-from-source step anywhere in `pushRef`. — [moby `image_push.go` L187-L225](https://github.com/moby/moby/blob/master/daemon/containerd/image_push.go)
- [code] The doc comment on `PushImage`: "Image manifest (or index) is pushed as is, which will probably fail if you don't have all content referenced by the index. Cross-repo mounts will be attempted for non-existing blobs." — [moby `image_push.go` L33-L42](https://github.com/moby/moby/blob/master/daemon/containerd/image_push.go)
- [issue] Maintainer description of the lazy case: "`docker save` fails. `docker push` also fails unless the missing layers can be cross-repo mounted on the target registry." Issue open since 7 Oct 2026. — [moby #53878](https://github.com/moby/moby/issues/53878)

**`docker save` with missing layer blobs**
- [code] `ExportImage` calls containerd's archive exporter with `archive.WithSkipMissing(i.content)`. That handler, for a manifest with any missing child: "If any child is missing, only export the manifest, but don't export its descendants" and returns no error. — [moby `daemon/containerd/image_exporter.go` L36-L58](https://github.com/moby/moby/blob/master/daemon/containerd/image_exporter.go), [containerd `core/images/archive/exporter.go` L161-L195](https://github.com/containerd/containerd/blob/main/core/images/archive/exporter.go)
- [code] With exactly one `--platform`, save goes through `getPushDescriptor`, which only counts manifests whose `CheckContentAvailable` is true and otherwise returns `errPlatformNotFound` ("no suitable export target found"). — [moby `image_exporter.go` L73-L86](https://github.com/moby/moby/blob/master/daemon/containerd/image_exporter.go), [moby `image_push.go` L234-L318](https://github.com/moby/moby/blob/master/daemon/containerd/image_push.go)
- [doc] A side fact that matters for backward compatibility: with the containerd store `docker save` writes the compressed registry blobs (OCI layout), whereas the graph-driver store wrote uncompressed `layer.tar` files. A user reported `docker save | xz` growing from 1.7 GB to 2.3 GB for that reason. — [Docker forum thread, Jul 2026](https://forums.docker.com/t/docker-save-compressed-output-is-much-larger-with-29-6-0/151998)

**Operations that do not read layer blobs**
- [code] Container create/run: `getImageSnapshot` reads the manifest and config, calls `IsUnpacked`, and only calls `Unpack` (which needs blobs) when the snapshot is absent. — [moby `daemon/containerd/image_snapshot.go` L50-L140](https://github.com/moby/moby/blob/master/daemon/containerd/image_snapshot.go)
- [code] `CheckContentAvailable` (wrapping `c8dimages.Check`) is called from three places only: image list (sets the per-manifest `Available` flag), `getPushDescriptor`, and pull progress. Image resolution, inspect, history, tag and delete tolerate NotFound. — [moby `daemon/containerd/image_manifest.go` L190-L204](https://github.com/moby/moby/blob/master/daemon/containerd/image_manifest.go), [moby `daemon/containerd/image_list.go` L278-L303](https://github.com/moby/moby/blob/master/daemon/containerd/image_list.go)
- [doc] `docker image inspect` was fixed in 29.1.2 to "return available image data in case where not all distributable blobs are available locally". — [Engine 29 release notes, 29.1.2](https://docs.docker.com/engine/release-notes/29/)
- [code] `docker commit` reads only the parent manifest and config from the content store (`content.ReadBlob` at L46 and L55), copies `parentManifest.Layers` descriptors, and writes one new blob for the container diff. — [moby `daemon/containerd/image_commit.go` L46-L81, L146-L228](https://github.com/moby/moby/blob/master/daemon/containerd/image_commit.go)

**Summary matrix (derived from the code above; not executed, because the sandbox daemon was reserved for another agent)**

| Command, image whose layer blobs are gone but snapshots exist | Result | Basis |
|---|---|---|
| `docker run`, `create`, `start`, Compose up | works | `image_snapshot.go`: `IsUnpacked` true, no blob read |
| `docker images`, `inspect`, `history`, `tag`, `rmi` | works; content size reported smaller, manifest `Available=false` | `image_list.go`, 29.1.2 note |
| `docker commit` | works; new image is itself incomplete (parent layers still missing) | `image_commit.go` |
| `docker push` to the repo it was pulled from | works (HEAD 200) | `pusher.go`, `handlers.go` |
| `docker push` to another repo on the same registry | works if the registry supports cross-repo mount and credentials cover the source repo | `findMissingMountable`, `pusher.go` |
| `docker push` to a different registry | fails, NotFound + `ContentMissing` aux message | `image_push.go` L215-L223 |
| `docker save` | exits 0, archive lacks layers; with one `--platform` it errors | `WithSkipMissing`, docs |
| `docker pull` of the same image again | re-downloads the missing blobs (fetch-all) | `image_pull.go` L233-L237 |
| Unpack into a second snapshotter, or re-unpack after snapshot GC | fails without network; blobs are the only source | `Unpack` needs content |

### Inferences
- A two-line patch to `image_pull.go` (add `WithChildLabelMap(ChildGCLabelsFilterLayers)`, drop `WithUnpackFetchAllContent`) would give dockerd CRI-style discard. The downstream behaviour is then exactly the matrix above, because moby already handles incomplete images everywhere. The same commit that added fetch-all (#53615) would have to be bypassed, otherwise the next `docker pull` of any image sharing those layers downloads them again and GC removes them again.
- "Push to the same registry still works without blobs" holds for registries that answer the blob HEAD or accept `mount=`. A push to a new repository on a registry that refuses cross-repo mounts (or where the token lacks pull scope on the source repo) fails.
- The silent `docker save` result is the worst failure mode for backward compatibility: scripts get exit code 0 and a tar that `docker load` cannot run.

### Gaps
- The matrix was not run end to end. The other agent holding the daemon should verify at least: discard blobs via a `ctr content rm`, then `run`, `commit`, `push` (same repo, other repo, other registry), `save`, `build FROM`.
- Exact CLI wording for the `ContentMissing` aux message (docker/cli) was not read.

---

## 2. Status of upstream fixes (December 2026)

### Takeaway
Nothing has shipped. The RFC moby#51581 is still open with milestone 30.0.0, has no linked PR, and one community comment; the latest Engine release is 29.10.2. The only shipped changes go the other way (29.9.0 makes pulls fetch all blobs). EROFS support in dockerd landed on master on 27 Nov 2026 and is not in any 29.x tag.

### Cited Findings
- [issue] moby#51581 "RFC: containerd image store: Smarter image storage management": open, opened 24 Nov 2025 by vvoland, milestone 30.0.0, labels `kind/epic`, no linked branches or PRs. Proposal: keep distributable blobs as the source of truth; lazy unpack; GC unused snapshots after a grace period; option to discard compressed blobs "on hosts that only run images". Knobs (names TBD): `lazy-unpack`, `snapshot-gc-time`, `discard-compressed-blobs`. Suggested defaults: developer `lazy-unpack=true discard-compressed-blobs=false snapshot-gc-time=72h`; Docker host `lazy-unpack=false discard-compressed-blobs=true snapshot-gc-time=-1`. — [moby #51581](https://github.com/moby/moby/issues/51581)
- [issue] The single comment (mike-sul, 18 Dec 2026) asks that `discard-compressed-blobs` also apply to `docker load`, noting "containerd.WithDiscardUnpackedLayers() already exists for Import". — [moby #51581](https://github.com/moby/moby/issues/51581)
- [issue] Predecessor moby#50103 (29 May 2025) was closed as duplicate of #51581. It proposed `keepDistributable` (default true); "When `false`, compressed blobs aren't stored, and push and save won't work for those images." — [moby #50103](https://github.com/moby/moby/issues/50103)
- [doc] Docker's docs still describe double storage as inherent and offer only pruning: "containerd stores images in both compressed and uncompressed formats, while the legacy drivers stored only the uncompressed layers." — [Docker docs: containerd image store](https://docs.docker.com/engine/storage/containerd/)
- [code] Release tags on the moby remote end at `docker-v29.10.2`; there is a `docker-29.x` branch and no 30.x tag. — `git ls-remote --tags https://github.com/moby/moby` (22 Dec 2026)
- [issue] Commit `37bad751c` (27 Nov 2026) "daemon/snapshotter: Activate mounts through Mount Manager": "Since containerd 2.2 the erofs snapshotter returns mounts that only containerd's Mount Manager can perform, so dockerd fails to mount them." Co-authored by Gao Xiang (EROFS maintainer) and Paweł Gronowski (Docker). — [moby commit 37bad751c](https://github.com/moby/moby/commit/37bad751c)
- [code] That change is absent from the latest release: `daemon/snapshotter/mount.go` at tag `docker-v29.10.2` has 0 matches for "activat", master has 35. — [mount.go at docker-v29.10.2](https://github.com/moby/moby/blob/docker-v29.10.2/daemon/snapshotter/mount.go), [mount.go at master](https://github.com/moby/moby/blob/master/daemon/snapshotter/mount.go)
- [doc] containerd 2.3.0 highlights: "Add dmverity support to the erofs snapshotter", "Use fsmount API to avoid PAGE_SIZE limit for erofs", "Add EROFS layer media type", "Add os.features support for EROFS native container images", "Support zstd-wrapped EROFS layers". — [containerd v2.3.0 release](https://github.com/containerd/containerd/releases/tag/v2.3.0)
- [doc] containerd master documents tar-index mode, the mount-manager requirement for layers with data devices, and `layer_content_caches`. — [containerd `docs/snapshotters/erofs.md`](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)
- [doc] erofs-utils 1.9 (18 Feb 2026) added image creation from OCI registries and "mounting EROFS-native layers in OCI registries"; 1.9.2 (2 Jul 2026) added Fanotify and UBLK mount backends; `mkfs.erofs --gzinfo` generates "AWS SOCI-compatible zinfo to support random gzip access". — [erofs-utils ChangeLog](https://github.com/erofs/erofs-utils/blob/dev/ChangeLog), [mkfs.erofs man page](https://github.com/erofs/erofs-utils/blob/dev/man/mkfs.erofs.1)
- [snippet] No Docker Desktop setting that removes the double storage was found; the only toggle is "Use containerd for pulling and storing images". — [Docker Desktop settings docs](https://docs.docker.com/desktop/settings/), [Docker Desktop containerd docs](https://docs.docker.com/desktop/features/containerd/)

### Inferences
- With milestone 30.0.0, no PR, and a design that explicitly accepts "push and save won't work", upstream's own fix will not be backward compatible in the sense this project needs. A compatible design has to add something upstream does not plan (regeneration or re-fetch).
- dockerd with `"storage-driver": "erofs"` should become usable in the first release cut from master after 27 Nov 2026 (29.11 or 30.0). That is a prediction from the commit, not a release-note fact.

### Gaps
- containerd 2.2.0 and 2.4.0 release pages were not read; the 2.3.0 page shows no year.
- The Docker roadmap file in the repo (`ROADMAP.md`) is stale and says nothing about image-store disk use.

---

## 3. Option A: keep only the unpacked form, regenerate the blob on demand

### Takeaway
Byte-exact regeneration needs two separately reproducible steps. The tar step is solved: tar-split metadata costs about 0.1% of layer size and reassembles the original tar bit for bit (measured). The gzip step is not generally solvable: output depends on the compressor implementation and version, and Go itself changed its DEFLATE output in Go 1.27, which forced BuildKit to vendor the Go 1.26 encoder to keep layer digests stable. So regeneration is exact only for layers whose compressor can be identified and replayed, and that must be proven per layer, not assumed.

### Cited Findings

**How the classic overlay2 graph driver did it**
- [code] The classic layer store saves `tar-split.json.gz` per layer at registration (`TarSplitWriter`, `layer_store.go` L219) and reassembles the tar stream from it plus the on-disk files for push and save (`TarSplitReader`, L699; `asm`/`storage` imports). — [moby `daemon/internal/layer/filestore.go` L105-L112, L221](https://github.com/moby/moby/blob/master/daemon/internal/layer/filestore.go), [moby `daemon/internal/layer/layer_store.go`](https://github.com/moby/moby/blob/master/daemon/internal/layer/layer_store.go)
- [code] Classic push recompresses with Go's stdlib at default level: `compressor := gzip.NewWriter(bufWriter)`. — [moby `daemon/internal/distribution/push.go` L106-L131](https://github.com/moby/moby/blob/master/daemon/internal/distribution/push.go)
- [code] Classic push avoids recompression when it can: it keeps a DiffID → (blob digest, source repository, HMAC of credentials) map (`V2MetadataService`), and `layerAlreadyExists` checks those known digests on the target before uploading; a cross-repo mount is attempted for candidates from the same registry. Only when no known digest exists remotely does it re-tar and gzip. — [moby `daemon/internal/distribution/push_v2.go` L269-L300, L375-L394, L487-L545](https://github.com/moby/moby/blob/master/daemon/internal/distribution/push_v2.go)
- [code] Classic push never re-sends the pulled manifest; it builds a new one: `schema2.NewManifestBuilder(p.repo.Blobs(ctx), p.config.ConfigMediaType, imgConfig)`. — [moby `push_v2.go` L174](https://github.com/moby/moby/blob/master/daemon/internal/distribution/push_v2.go)
- [snippet] Maintainer wording on the old behaviour: "With the pre-containerd image store ('graphdrivers'), images are stored uncompressed, and image-layers as pulled from the registry are discarded after they've been pulled." — [search excerpt of a moby issue comment; original URL not captured](https://docs.docker.com/engine/storage/containerd/)

**tar reproducibility**
- [measured] Test layer: `tar -cf` of `/usr/share`, `/usr/bin`, `/usr/lib/x86_64-linux-gnu` = 1,961,267,200 bytes, 34,722 entries. `tar-split disasm` produced a 2,037,473-byte `json.gz` (0.104% of the tar; about 59 bytes per entry; 37.1 MB before gzip) in 2.3 s. After extracting the tar to a directory, `tar-split asm` rebuilt a tar with the identical SHA-256 (`893d724a7b6382dd…`). — tool built from [vbatts/tar-split v0.12.5](https://github.com/vbatts/tar-split)
- [code] containerd and BuildKit create layer tars by walking and diffing snapshots (`walking.NewWalkingDiff(...).Compare`); there is no stored original-tar metadata in the containerd store. — [buildkit `cache/blobs.go` L237-L256](https://github.com/moby/buildkit/blob/master/cache/blobs.go)

**gzip and zstd reproducibility**
- [code] BuildKit: "Go 1.27 changed compress/flate output in CL 707355 for golang/go#75532. Keep Go 1.26 encoding so existing compatibility versions continue to produce the same compressed layer digests." It ships a vendored `go126flate` package and a test pinning SHA-256 values "produced by compress/gzip from Go 1.26.5". — [buildkit `util/compression/gzip.go` L57-L68](https://github.com/moby/buildkit/blob/master/util/compression/gzip.go), [buildkit `util/compression/go126gzip_test.go`](https://github.com/moby/buildkit/blob/master/util/compression/go126gzip_test.go)
- [code] containerd's own compressor is plain `gzip.NewWriter(dest)` from the Go standard library with no such pin, and containerd's `go.mod` says `go 1.27.0`; moby and BuildKit say `go 1.26.8`. — [containerd `pkg/archive/compression/compression.go` L244-L256](https://github.com/containerd/containerd/blob/main/pkg/archive/compression/compression.go)
- [measured] Same 1.96 GB tar, five compressors:

| Compressor | Output bytes | SHA-256 prefix | Wall time |
|---|---|---|---|
| Go 1.27.5 `compress/gzip` default, run 1 | 686,900,131 | `b3cbb0fd82799fe5` | 23.1 s |
| Go 1.27.5 `compress/gzip` default, run 2 | 686,900,131 | `b3cbb0fd82799fe5` | 21.8 s |
| GNU `gzip -n -6` | 657,674,741 | `068d047316001ce9` | 67.3 s |
| GNU `gzip -n -9` | 653,432,725 | `8d19f0496cab6c58` | 235.1 s |
| `pigz -n -6` (default threads) | 656,558,196 | `22807c65e738b8de` | 43.0 s |
| `pigz -n -6 -p 1` | 656,558,196 | `22807c65e738b8de` | 60.2 s |
| `zstd -3 -T1` (twice) and `-T4` | 629,968,587 | `ca6e899226216f68` | 4.5 to 7.7 s |

  So each implementation is deterministic with itself (pigz and zstd also across thread counts in this test), and no two implementations agree.

**Digest consequences in OCI terms**
- [doc] "A layer DiffID is the digest over the layer's uncompressed tar archive"; "Do not confuse DiffIDs with layer digests, often referenced in the manifest, which are digests over compressed or uncompressed content." — [OCI image-spec `config.md`](https://github.com/opencontainers/image-spec/blob/main/config.md)
- [doc] The spec defines three layer encodings for the same tar: `application/vnd.oci.image.layer.v1.tar`, `+gzip`, `+zstd`. — [OCI image-spec `layer.md`](https://github.com/opencontainers/image-spec/blob/main/layer.md)

### Inferences
- "Same DiffIDs and config, different blob digests" is a valid OCI image with the same image config digest (the classic-store image ID) but a different manifest digest. With the containerd store the image ID shown by Docker is the manifest or index digest, so the ID changes too. Anything keyed on the manifest digest stops matching: `image@sha256:` pins, cosign/Notation signatures, attestations attached by digest, and admission policies. Consumers that pull by tag and compare nothing are unaffected.
- Classic Docker did change digests on push-after-pull in two ways, both visible in code: the manifest was always rebuilt as Docker schema 2 (so an OCI manifest or a multi-platform index was never reproduced), and layers were re-gzipped when the target registry did not already hold a known digest. "Classic overlay2 was fully digest-preserving" is therefore false; it was digest-preserving for layers only when pushing back to a registry that already had them.
- Without tar-split-style metadata, a tar regenerated by containerd's walking differ will generally differ from the original tar (entry order, header format, PAX records), which changes the DiffID and therefore the config. Option A without tar metadata cannot even preserve image identity at the config level. Not tested here.
- A sound way to make Option A safe is **verify-then-discard**: at pull time, after unpacking, recompress the regenerated tar with each candidate encoder (Go ≤1.26 flate at default level, Go ≥1.27 flate, klauspost zstd at BuildKit's level, and so on) and delete the blob only if one candidate reproduces the registry digest; store the winning recipe (a few bytes) plus tar-split metadata. Layers that fail verification keep their blob. Cost is one compression pass per layer at pull (about 12 s per uncompressed GB single-threaded with Go gzip on this sandbox, from the table). The recipe stays valid only while the daemon ships that exact encoder, which is the lesson of the Go 1.27 change.
- Layers built by Docker/BuildKit with default settings are the best candidates (Go flate, default level, pinned to the 1.26 encoding). Layers built by Kaniko, Jib, Bazel rules_oci, ko, Buildah, or `docker build` on older Go toolchains use other encoders or versions.

### Gaps
- No data on what share of popular registry layers reproduce under the Go 1.26 encoder. This is measurable (pull N images, recompress, compare) and is the number that decides how much Option A saves in practice.
- Whether Go's flate output changed between other Go releases before 1.27 was not checked.
- `pristine-tar`/`pristine-gz` style delta storage (keep a small binary delta that turns a re-gzipped stream back into the original) was not researched; no source read.
- zstd determinism across klauspost/compress versions (what BuildKit and containerd use) versus the C `zstd` binary was not tested.

---

## 4. Option B: keep only the compressed blob and run from it

### Takeaway
Formats that run directly from the compressed blob exist (eStargz, SOCI index over unmodified gzip, Nydus, OverlayBD, and now erofs-utils zinfo over gzip), and dockerd knows four such snapshotters by name. None gives single-copy storage with stock dockerd today: these snapshotters are built for lazy remote fetch, keep fetched data in their own caches rather than the content store, and Docker's docs say push and save break for images pulled that way.

### Cited Findings
- [code] dockerd hard-codes `knownRemoteSnapshotters = {"nydus", "overlaybd", "soci", "stargz"}` and explains it cannot detect remote snapshotters any other way. — [moby `daemon/containerd/image_pull.go` L309-L334](https://github.com/moby/moby/blob/master/daemon/containerd/image_pull.go)
- [doc] "Running the image is not guaranteed to fill in the missing content in the containerd content store. For example, the stargz snapshotter keeps the data it fetches in its own cache." — [Docker docs: containerd image store, Lazy pulling](https://docs.docker.com/engine/storage/containerd/)
- [doc] stargz-snapshotter documents a Moby install path ("Install Stargz Snapshotter for Docker(Moby) with Systemd") and states "Docker Desktop 4.12.0 'Containerd Image Store (Beta)' uses stargz-snapshotter." — [stargz-snapshotter `docs/INSTALL.md`](https://github.com/containerd/stargz-snapshotter/blob/main/docs/INSTALL.md), [stargz-snapshotter `docs/integration.md`](https://github.com/containerd/stargz-snapshotter/blob/main/docs/integration.md)
- [doc] eStargz is a different gzip stream from the original layer (it is a re-encoding); the README says it stays a valid OCI/Docker gzip layer that standard registries accept. — [stargz-snapshotter README](https://github.com/containerd/stargz-snapshotter/blob/main/README.md)
- [doc] SOCI leaves the image untouched and "builds a separate index artifact"; defaults are a 4 MiB span size and a 10 MiB minimum layer size, below which a layer is pulled whole rather than lazily. — [soci-snapshotter README](https://github.com/awslabs/soci-snapshotter/blob/main/README.md), [soci-snapshotter `docs/cli-usage.md`](https://github.com/awslabs/soci-snapshotter/blob/main/docs/cli-usage.md)
- [doc] The SOCI docs contain no dockerd or Docker Desktop integration instructions (grep for "dockerd", "docker engine", "moby", "docker desktop" in README and `docs/` returns only a note that `docker save` tarballs are not valid `soci` CLI input). — [soci-snapshotter docs](https://github.com/awslabs/soci-snapshotter/tree/main/docs)
- [doc] erofs-utils: `mkfs.erofs --tar=i` builds "a meta-only EROFS image from a regular tarball"; `--gzinfo[=file]` "(used together with --tar) Generate AWS SOCI-compatible zinfo to support random gzip access. Source file must be a gzip-compressed tarball." `mount.erofs` takes `oci.tarindex=` and `oci.zinfo=` ("Path to a gzip zinfo file for random access to gzip-compressed tar layers") and serves remote sources through an NBD backend with a background daemon. — [mkfs.erofs man page](https://github.com/erofs/erofs-utils/blob/dev/man/mkfs.erofs.1), [mount.erofs man page](https://github.com/erofs/erofs-utils/blob/dev/man/mount.erofs.8)
- [code] containerd's EROFS differ and snapshotter contain no reference to zinfo or gzran (grep over `*.go` and `*.md` outside vendor is empty). The gzip-indexed path exists only in erofs-utils' userspace mount helper. — [containerd repo](https://github.com/containerd/containerd)

### Inferences
- Disk cost for Option B is the compressed blob plus an index, but every read of a cold file decompresses from the previous checkpoint, and the decompressed pages live in page cache or in the snapshotter's own on-disk cache. With stargz and SOCI as shipped, that cache plus the content-store blob can again amount to two copies of the hot data. True single copy needs the cache directed at memory only or disabled, which trades disk for CPU and latency.
- zran-style checkpoints each carry up to a 32 KiB DEFLATE window. At SOCI's default 4 MiB span that bounds the index near 0.8% of the compressed size before any compression of the windows. This is arithmetic from the defaults, not a measured or documented figure.
- For this project the interesting variant is local, not remote: keep the original `.tar.gz` blob in the content store, add an EROFS tar index plus zinfo, and serve it through `mount.erofs` (NBD/ublk/fanotify). Push and save would then work unchanged and byte-exact because the original blob is the only copy. The pieces exist in erofs-utils 1.9.x, but nothing wires them into containerd or dockerd, and every file read pays gzip inflate in userspace.
- "Officially supported with dockerd" cannot be claimed for any Option B snapshotter. What the sources support is: dockerd recognises the four names for lazy-pull defaults; stargz has a documented Moby install path; SOCI, Nydus and OverlayBD integration with dockerd is undocumented in the sources read.

### Gaps
- Nydus (zran mode over original gzip), OverlayBD/turboOCI and containers/storage zstd:chunked primary docs were not read in this round.
- No runtime cost measurements (CPU per read, cold-start latency) for any gzip-indexed mount.
- Whether `mount.erofs` with `oci.zinfo` can serve a local file rather than a registry URL was not confirmed from code.

---

## 5. Option C: uncompressed tar stored once plus an EROFS tar index

### Takeaway
An EROFS metadata-only index over an uncompressed tar is tiny (measured 0.17% of the tar) and makes the tar itself the mountable layer, so disk is about the uncompressed size. As implemented in containerd it does not remove the compressed blob from the content store, so on dockerd it has the same push/save question as Option A, with one advantage: the original tar bytes are kept, so the DiffID is exact without tar-split.

### Cited Findings
- [measured] `mkfs.erofs --tar=i -T0` (erofs-utils 1.7.1 from Ubuntu) on the 1,961,267,200-byte, 34,722-entry tar produced a 3,321,856-byte index (0.169% of the tar, about 96 bytes per entry) in 0.12 s. A full conversion (`--tar=f`, uncompressed) was 1,940,533,248 bytes.
- [doc] Tar-index mode writes `layer.erofs` ("EROFS metadata image: superblock, inodes, and a chunk index for each regular file") and `device-0.blob` ("data device: the file contents, each starting on a 512-byte boundary"); "Regular mode uses 4096-byte blocks …, while tar-index mode uses 512-byte blocks". — [containerd `docs/snapshotters/erofs.md`, Tar Index Mode](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)
- [doc] "With mkfs.erofs selected and `enable_tar_index`, mkfs.erofs writes a single layer file with the tar index followed by the original tar, rather than a separate data device." — [containerd `docs/snapshotters/erofs.md`](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)
- [doc] "A layer with data devices has to be mounted through the mount manager's EROFS mount handler. It uses a file-backed mount where the kernel supports one (Linux 6.12 and later) and otherwise attaches loop devices". — [containerd `docs/snapshotters/erofs.md`](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)
- [doc] "When pulling a regular OCI image, every layer is converted on the node into either a native EROFS blob or an indexed tar"; with `layer_content_caches`, pre-built blobs keyed by diffID can be supplied. — [containerd `docs/snapshotters/erofs.md`, Layer Content Cache](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)
- [issue] dockerd could not mount such layers until commit `37bad751c` (27 Nov 2026, master only). — [moby commit 37bad751c](https://github.com/moby/moby/commit/37bad751c)

### Inferences
- For a 1 GB uncompressed layer the index is about 1.7 MB, so Option C costs about 1.002 GB if the compressed blob is discarded and about 1.402 GB if it is kept (default).
- Because the stored payload is the original uncompressed tar, `docker save` could emit a valid image with uncompressed layers (`application/vnd.oci.image.layer.v1.tar`) at zero CPU cost, with the config and DiffIDs untouched. That changes the manifest digest but is the same content the classic store's `docker save` produced (uncompressed `layer.tar`).
- Push from Option C still needs gzip regeneration (Section 3) or a manifest rewritten to uncompressed or zstd layers. Uncompressed push is byte-exact with respect to DiffIDs and needs no reproducible compressor, but uploads 2.5 times more bytes and yields a new manifest digest.

### Gaps
- Whether `device-0.blob` in the built-in differ mode is byte-identical to the original tar (so that it hashes to the DiffID) or a re-laid-out payload is not stated in the doc; only the `mkfs.erofs` variant says "the original tar".
- Index size was measured with erofs-utils 1.7.1, not the 1.9.x that containerd targets.

---

## 6. Option D: make two copies share bytes at the filesystem level

### Takeaway
No project was found that reflinks unpacked files to an uncompressed tar blob. The working form of this idea is the EROFS tar index (a filesystem view over the tar, Option C). The remaining duplication in that design is between the content store's blob and the snapshotter's data file, which upstream does not share.

### Cited Findings
- [doc] EROFS tar-index mode uses 512-byte blocks so that file data can be addressed in place inside a tar. — [containerd `docs/snapshotters/erofs.md`](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)
- [snippet] containers/storage with composefs: "composefs currently requires zstd:chunked images"; `convert_images = "true"` converts other images at pull time by compressing the tarball with zstd:chunked and immediately decompressing it into the content-addressed store. — [containers-storage-composefs man page](https://man.archlinux.org/man/containers-storage-composefs.1.en), [Red Hat tracker RUN-3056](https://issues.redhat.com/browse/RUN-3056)
- [snippet] zstd:chunked keeps the uncompressed-content digest stable while the compressed digest changes; `podman push --compression-format zstd:chunked` recompresses on push. — [Red Hat blog: faster container image pulls](https://www.redhat.com/en/blog/faster-container-image-pulls)

### Inferences
- Per-file reflink from a tar into an unpacked tree is blocked by alignment: tar places file data at 512-byte offsets, while XFS/btrfs/APFS clone ranges must be aligned to the filesystem block size (normally 4 KiB). This is general filesystem knowledge, not something read in a source this round.
- A whole-file hardlink or reflink between an uncompressed tar blob in the content store and the EROFS snapshotter's data device would give one physical copy that serves both "content" (hashes to the DiffID, pushable as an uncompressed layer) and "snapshot". It only works if the content store holds the uncompressed tar, which is not what registries serve, so the manifest would have to be rewritten locally or the blob stored under its DiffID as a side object.
- The Podman stack (containers/storage) is single-copy by design and accepts the trade Docker users notice: it never keeps the compressed blob and recompresses on push. It is evidence that the ecosystem tolerates digest changes on push, not a way to avoid them.

### Gaps
- puzzlefs, the kernel `tarfs` proposal, ostree-style stores and containerd's blockfile snapshotter were not researched.
- containers/storage and containers/image source was not cloned; the findings above are search excerpts.

---

## 7. Option E: lazy re-pull of blobs on push or save

### Takeaway
Not implemented in dockerd. The registry-side shortcuts (HEAD existence check, cross-repo mount) already cover pushes within the source registry without any local blob; everything else needs a new fetch-on-demand step, which is a small patch because containerd already records where each image came from.

### Cited Findings
- [code] `pushRef` reads from `i.content` only; on NotFound it reports `ContentMissing` and stops. `ExportImage` skips missing content. Neither consults a resolver for the source. — [moby `daemon/containerd/image_push.go`](https://github.com/moby/moby/blob/master/daemon/containerd/image_push.go), [moby `daemon/containerd/image_exporter.go`](https://github.com/moby/moby/blob/master/daemon/containerd/image_exporter.go)
- [code] After a pull or push, content carries `containerd.io/distribution.source.<registry>=<repo,…>` labels, and children inherit them from the parent manifest during push ("Parent sources may apply to all children since most registries enforce that children exist before the manifests"). — [containerd `core/remotes/handlers.go` L368-L412](https://github.com/containerd/containerd/blob/main/core/remotes/handlers.go), [moby `image_push.go` L320-L335](https://github.com/moby/moby/blob/master/daemon/containerd/image_push.go)
- [doc] Documented workaround today: "For images you already pulled lazily, pull them again to download the missing content." — [Docker docs: containerd image store](https://docs.docker.com/engine/storage/containerd/)
- [issue] The RFC does not propose re-fetch; its `discard-compressed-blobs` mode simply targets hosts that never push. — [moby #51581](https://github.com/moby/moby/issues/51581)

### Inferences
- Failure modes of re-pull are the obvious ones and none is recoverable locally: offline host; source tag or blob deleted or garbage-collected at the registry; credentials for the source expired or never stored for the daemon; pull rate limits; images that arrived by `docker load` or `docker build` and have no source registry.
- Re-pull is always byte-exact when it works, so it composes well with Option A as the fallback for layers that failed verify-then-discard.

### Gaps
- No upstream discussion of fetch-on-push was found; absence of evidence only.

---

## 8. BuildKit specifics: copies created by `docker build`

### Takeaway
With the containerd image store a locally built layer can exist three times: the BuildKit cache snapshot that produced it, the compressed blob created at export, and a second snapshot created by unpacking that blob for the image. Base-image layers are shared with pulled images. The exporter defaults in dockerd force `unpack=true`.

### Cited Findings
- [code] dockerd wraps BuildKit's image exporter and sets `unpack=true` unless the client passed a value, plus `dangling-name-prefix=moby-dangling`. — [moby `daemon/internal/builder-next/exporter/wrapper.go` L46-L62](https://github.com/moby/moby/blob/master/daemon/internal/builder-next/exporter/wrapper.go)
- [code] dockerd runs BuildKit's containerd worker against the same containerd namespace, content store and snapshotter, and sets `wo.UseCommonSnapshotIDs = true`. — [moby `daemon/internal/builder-next/controller.go` L104-L147](https://github.com/moby/moby/blob/master/daemon/internal/builder-next/controller.go)
- [code] In BuildKit, blob-backed layers get snapshot ID `buildkit-layer-snapshot-v1-<chainID>` unless `useCommonSnapshotIDs` is set, in which case the ID is the plain chain ID (the name dockerd and containerd use). — [buildkit `cache/manager.go` L296-L299](https://github.com/moby/buildkit/blob/master/cache/manager.go), [buildkit `snapshot/snapshotid.go`](https://github.com/moby/buildkit/blob/master/snapshot/snapshotid.go)
- [code] At export, a layer with no blob gets one by diffing its snapshot against its parent and compressing (`computeBlobChain` → `walking.NewWalkingDiff(...).Compare` with the chosen compressor); layers that already have a blob return early. — [buildkit `cache/blobs.go` L77-L135, L237-L256](https://github.com/moby/buildkit/blob/master/cache/blobs.go)
- [code] `unpackImage` first makes lazy layers local ("ensure the content for each layer exists locally in case any are lazy", `unlazier.Unlazy`), then calls `rootfs.ApplyLayers` to create chain-ID snapshots from the blobs and labels the config with `containerd.io/gc.ref.snapshot.<snapshotter>`. — [buildkit `exporter/containerimage/export.go` L439-L534](https://github.com/moby/buildkit/blob/master/exporter/containerimage/export.go)
- [code] BuildKit's default gzip is the pinned Go 1.26 encoder at default level; `compression-level` set by the user makes BuildKit compute the diff itself. — [buildkit `util/compression/gzip.go`](https://github.com/moby/buildkit/blob/master/util/compression/gzip.go)
- [doc] The image exporter accepts `compression=uncompressed|gzip|estargz|zstd`, `compression-level`, `force-compression`, `oci-mediatypes`, `unpack`. — [Docker docs: build exporters](https://docs.docker.com/build/exporters/)
- [doc] 29.8.2 fixed CVE-2026-93317: "With the containerd image store, a client using the low-level LLB API could poison the build cache with container blob contents that did not match their claimed digest." — [Engine 29 release notes, 29.8.2](https://docs.docker.com/engine/release-notes/29/)

### Inferences
- For a layer produced by a `RUN` or `COPY` step, the BuildKit cache snapshot has a BuildKit-generated ID, not a chain ID, so `ApplyLayers` finds no existing chain-ID snapshot and unpacks the fresh blob into a new one. Result: cache snapshot (uncompressed) + blob (compressed) + image snapshot (uncompressed), about 2.4 times the layer's uncompressed size until the build cache is pruned. This follows from the code path but was not measured; `docker system df` (images versus build cache) on a fresh build would confirm it.
- Base layers pulled by BuildKit land under chain-ID snapshot names and in the shared content store, so they are not duplicated against `docker pull` copies.
- If a base image's blobs have been discarded, building `FROM` it still executes (snapshots exist), but exporting the result with `unpack=true` calls `Unlazy`, which will try to download the missing base blobs from the registry. Offline, that export is expected to fail. Untested.
- Minimum-copies configuration available today without patches: `--output type=image,unpack=false` avoids the third copy but leaves an image dockerd must unpack on first run; `compression=uncompressed` makes the blob as large as the snapshot (worse). There is no exporter mode that registers the existing cache snapshot as the image snapshot without a blob. Aggressive build-cache GC (`builder.gc` in `daemon.json`) is the only stock lever against the cache copy.
- Locally built layers are the easy case for Option A: their blobs were produced by the daemon's own pinned encoder and nobody else has seen their digests, so deferring compression to push time loses nothing. It requires exporter changes.

### Gaps
- No measurement of the three-copy claim.
- BuildKit GC policy defaults in dockerd were not re-read this round.

---

## 9. Multi-platform images and attestations

### Takeaway
Not a meaningful part of the footprint, on the evidence available; this was only lightly checked.

### Cited Findings
- [code] Pull passes a platform matcher to containerd and checks availability per platform manifest; image listing reports each manifest with an `Available` flag and sizes only for present content (`walkPresentChildren`). — [moby `daemon/containerd/image_pull.go` L209-L218](https://github.com/moby/moby/blob/master/daemon/containerd/image_pull.go), [moby `daemon/containerd/image_list.go` L278-L303](https://github.com/moby/moby/blob/master/daemon/containerd/image_list.go)
- [code] Push falls back from index to the single available platform manifest when other platforms' content is missing, and signals `ManifestPushedInsteadOfIndex`. — [moby `daemon/containerd/image_push.go` L187-L213](https://github.com/moby/moby/blob/master/daemon/containerd/image_push.go)
- [doc] Engine 29.6.0 added `GET /images/{name}/attestations` for provenance and SBOM statements stored with the image. — [Engine 29 release notes, 29.6.0](https://docs.docker.com/engine/release-notes/29/)

### Inferences
- A pulled multi-platform image stores the index, the host-platform manifest and config, and that platform's layers; other platforms' manifests are referenced but absent. Pushing such an image therefore already changes the top-level digest (manifest instead of index) in stock Docker, independent of any blob-discard scheme.

### Gaps
- Typical byte sizes of provenance/SBOM attestation blobs were not measured or sourced.
- Whether attestation manifests are always fetched for the host platform was not traced through `referrersForPull`.

---

## 10. Verdict

### Takeaway
There is no configuration of stock dockerd 29.x that stores each layer once and keeps `docker push` and `docker save` working unchanged for every image. Single-copy storage that is strictly backward compatible, offline, for arbitrary pulled images, to arbitrary registries, has a hard floor: you must keep the original compressed bytes, so either you run from them (compressed size plus index, with decompression on every cold read) or you keep them next to an unpacked copy (about 1.4x). Everything cheaper works by proving, per layer, that the compressed bytes can be recreated, and falling back when they cannot.

### Cited Findings
Disk figures assume one image of 1 GB uncompressed and 400 MB compressed, single platform, no sharing. Index and metadata percentages come from the measurements in Sections 3 and 5; rows marked (inferred) rest on reasoning stated in the sections above.

| Option | Disk for the image | run / Compose | push, same registry | push, other registry | save | build FROM / commit | Layer + manifest digests on push | Works with stock dockerd 29.10 | Maturity |
|---|---|---|---|---|---|---|---|---|---|
| Baseline: containerd store, overlayfs | ~1.4 GB | yes | yes | yes | yes (compressed layers) | yes | preserved | yes (default) | production |
| Classic graph driver (overlay2 + tar-split) | ~1.0 GB + ~1 MB | yes | yes, known digest reused | yes, re-gzipped | yes (uncompressed layers) | yes | manifest always rebuilt; layer digest may change | yes, but upgrade-only legacy; no multi-platform or attestations | legacy |
| A0: CRI-style discard, no regeneration | ~1.0 GB | yes | yes (HEAD or mount) | **fails** NotFound | **exit 0, layers missing** | commit yes; build export needs network (inferred) | preserved when it works | patch (2 lines in `image_pull.go`) | mechanism is production in CRI |
| A1: discard + tar-split + verify-then-discard recipe | ~1.0 GB + ~1 MB for verified layers; ~1.4 GB for unverified | yes | yes | yes, byte-exact for verified layers | yes | yes | preserved | new code (content-store shim) | does not exist |
| A2: discard + always recompress | ~1.0 GB | yes | yes | yes | yes | yes | **new blob and manifest digests** | new code | classic-store and Podman behaviour |
| B: run from the original gzip blob via index (SOCI / erofs zinfo) | ~0.4 GB + index (inferred under 1%) + any read cache | yes, slower cold reads | yes | yes | yes | yes | preserved | no: needs snapshotter plugin and integration that does not exist for local blobs | SOCI production on AWS for lazy pull; local single-copy use unproven |
| B′: eStargz / Nydus / OverlayBD converted images | compressed size of the converted image + cache | yes | lazy images: only if mountable | fails for lazily pulled layers | fails or incomplete | partial | converted image has its own digests | plugin; dockerd knows the names | stargz documented for Moby; others undocumented |
| C: EROFS tar index over uncompressed tar, compressed blob discarded | ~1.0 GB + ~1.7 MB | yes | yes (HEAD or mount) | needs A1/A2/E, or push uncompressed layers | uncompressed layers at no CPU cost (inferred) | as A | DiffIDs exact; blob digest as A | no: needs master (post-27 Nov 2026) for EROFS mounts, plus discard patch | containerd 2.2+ feature; dockerd support unreleased |
| D: reflink/hardlink sharing between blob and snapshot | ~1.0 GB (inferred) | n/a | n/a | n/a | n/a | n/a | n/a | no implementation found | idea only |
| E: discard + re-pull on demand | ~1.0 GB | yes | yes | yes when online and source still exists | yes when online | yes | preserved | new code (small) | does not exist |

Supporting sources for the table rows: baseline and A0 from [moby `image_pull.go`](https://github.com/moby/moby/blob/master/daemon/containerd/image_pull.go), [moby `image_push.go`](https://github.com/moby/moby/blob/master/daemon/containerd/image_push.go), [containerd `exporter.go`](https://github.com/containerd/containerd/blob/main/core/images/archive/exporter.go); classic row from [moby `push_v2.go`](https://github.com/moby/moby/blob/master/daemon/internal/distribution/push_v2.go) and [moby `layer_store.go`](https://github.com/moby/moby/blob/master/daemon/internal/layer/layer_store.go); B rows from [Docker docs](https://docs.docker.com/engine/storage/containerd/) and [mkfs.erofs man page](https://github.com/erofs/erofs-utils/blob/dev/man/mkfs.erofs.1); C row from [containerd `erofs.md`](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md) and [moby commit 37bad751c](https://github.com/moby/moby/commit/37bad751c).

### Inferences

**Recommended combination (lowest disk with strict compatibility)**

1. Snapshot format: EROFS tar index over the uncompressed tar (Option C). It keeps the exact tar, so DiffIDs and `docker save` never depend on a reproducible tar writer, and the layer is one host file, which suits the macOS/Windows host-file goal from the first round.
2. Pulled layers: verify-then-discard (A1). After unpack, recompress with the candidate encoders; if the registry digest is reproduced, drop the blob and store the recipe; otherwise keep the blob. Disk lands between 1.0x and 1.4x per layer depending on the verified share, which is the unmeasured number that matters most.
3. Push and save path, in order: registry HEAD and cross-repo mount (already in stock code); regenerate from recipe and check the digest before sending; re-pull from the recorded distribution source (E); if all fail, return an explicit error instead of today's silent incomplete `save`. An opt-in "allow new digests" mode (A2, or pushing uncompressed layers) covers users who do not care.
4. Built layers: defer blob creation to first push or save, and register the build snapshot as the image snapshot, to avoid the three-copy pattern in Section 8.
5. Present all of this to dockerd as a content-store shim (a `content.Store` proxy that synthesises `ReaderAt` for discarded digests). dockerd, BuildKit, Compose, buildx and Testcontainers then see a complete image and need no changes; `CheckContentAvailable` stays true.

**The honest minimum**
- If byte-exact push of pulled images must work offline for every image: Option B's ~0.4 GB + index (run from the compressed blob, paying CPU on cold reads), or 1.4 GB (blob plus unpacked). There is no 1.0 GB answer that is exact for layers produced by an unknown compressor.
- If "exact when provable, otherwise keep the blob" is acceptable: between 1.0 and 1.4 GB, converging on 1.0 GB as the share of Go-gzip-built layers rises.
- If new digests on push are acceptable (classic Docker and Podman semantics): ~1.0 GB with everything working.

**Platform note**
- When layer files live on a macOS or Windows host filesystem, Options B and C are the ones that survive: one opaque file per layer, no dependence on host xattrs, case sensitivity or hardlinks. Option D's reflink idea would be APFS-specific and does not carry to NTFS.

### Gaps
- The verified-share number for A1 (how many real-world layers reproduce under the Go 1.26 flate encoder) is unknown and decides the practical saving.
- Runtime cost of Option B on a local blob is unmeasured.
- None of the "new code" rows has a prototype; feasibility is argued from interfaces (`content.Store`, `ChildGCLabelsFilterLayers`, distribution-source labels), not demonstrated.
- The discard matrix in Section 1 should be executed once on a real daemon before the report states it as fact.

---

## Blocked hosts

- `api.github.com` for repositories outside the session (moby/moby): HTTP 403, "GitHub access to this repository is not enabled for this session". Worked around with `git clone` and the WebFetch tool.
- `github.com` issue HTML pages via `curl`: HTTP 403. The WebFetch tool could read the same pages.
- Not attempted (not on the allowed list): `man.archlinux.org`, `issues.redhat.com`, `www.redhat.com`; facts from those are marked [snippet].
