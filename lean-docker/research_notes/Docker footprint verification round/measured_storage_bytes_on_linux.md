# Measured storage bytes on Linux for twelve real images

All figures here were measured in a Linux sandbox (ext4 host, 4 KiB blocks, Docker 29.10.1, containerd 2.4.2, runc 1.5.3). Nothing was run on macOS or Windows. MB means 10^6 bytes. "Allocated" means blocks on disk (`du`), not apparent size. Full tables are in `lean-docker/measurements/results/summary.md`; raw data is in the CSV files beside it; scripts are in `lean-docker/measurements/`.

The measurement run was stopped before its author wrote this note. The note was written afterwards from the result files. The result files for sections 1 to 7 are complete; no kernel other than Ubuntu's was measured.

Images (linux/amd64, pulled from Docker Hub): alpine, debian-slim, ubuntu, nginx, postgres, python-slim, python, node-slim, node, golang, temurin-jdk, tensorflow. 72 layers, 70 unique.

## 1. What an image costs in each stock Docker storage mode

### Takeaway
Docker's current default (containerd image store) costs 1.40 times the uncompressed image size; the older overlay2 store costs 1.05 times.

### Findings
- Sum over the twelve images: compressed blobs 2,335 MB, uncompressed tar 6,731 MB, unpacked tree allocated on ext4 7,066 MB. Source: `summary.md` table A.
- Ratio of compressed to uncompressed is 1 : 2.88 overall, ranging from 2.18 (temurin-jdk) to 3.37 (tensorflow).
- Real engine, containerd image store: data root grew to 9,164 MB (2,277 MB blobs plus 6,886 MB snapshots) for 6,571 MB of unique uncompressed tar: 1.395 times. Source: table D, mode `ctd`.
- Real engine, overlay2 graph driver: 6,899 MB, no blobs kept: 1.050 times. Source: table D, mode `overlay2`.
- Real engine, containerd with the EROFS snapshotter (stock settings): 9,082 MB (2,277 MB blobs plus 6,804 MB snapshots): 1.382 times. Stock EROFS snapshots are larger than `mkfs.erofs` defaults because the snapshotter's conversion matches the `noinline` variant (1.035 times tar). Source: table D, mode `erofs`, and table B.
- The unpacked tree costs 5.0% more than the tar on ext4 because of 4 KiB block rounding of small files; for alpine it is 20%.
- `docker image inspect` Size matched the marginal data-root growth within 0.5 MB for images sharing no layers, in both containerd modes.

### Gaps
- No measurement on APFS or NTFS. Block rounding differs there (APFS 4 KiB, NTFS 4 KiB clusters by default, with small files resident in the MFT).

## 2. One EROFS file per layer

### Takeaway
A plain EROFS file per layer costs 0.98 times the uncompressed tar, so "1 GB image costs 1 GB" is met with no compression; LZ4HC halves it; zstd reaches 0.33 to 0.42 times.

### Findings (allocated bytes over uncompressed tar, 70 unique layers; build speed on 4 vCPUs)

| Variant | Ratio to tar | Ratio to compressed pull | Build speed, MB of tar per second |
|---|---:|---:|---:|
| plain | 0.983 | 2.84 | 97 |
| noinline (what the stock snapshotter produces) | 1.035 | 2.99 | 857 |
| chunk-based 4 KiB dedupe | 0.993 | 2.87 | 334 |
| lz4hc | 0.519 | 1.50 | 153 |
| zstd level 3 | 0.422 | 1.22 | 65 |
| zstd level 3, 64 KiB clusters | 0.386 | 1.12 | 54 |
| zstd level 3, fragments and dedupe | 0.370 | 1.07 | 16 |
| zstd level 19, 1 MiB clusters | 0.330 | 0.95 | 10 |
| lzma level 6 | 0.370 | 1.07 | 15 |
| lzma level 9, 1 MiB, all fragments, dedupe | 0.239 | 0.69 | 2 |
| tar index plus the original tar | 1.003 | 2.90 | 5,638 (index only) |

- The tar index alone is 22.6 MB for 6,571 MB of tar (0.34%).
- Content check: for all 70 layers, every regular file read through the mounted `plain` image and through the `tarindex` image matched the tar byte for byte (140 checks, 0 mismatches). Source: `verify.csv`.
- zstd level 19 with 1 MiB clusters is slightly smaller than the registry's gzip blobs (0.95 times the pull size), so a compressed layer store can cost less than the download.

### Gaps
- Compressed variants other than `plain` and `tarindex` were not content-verified across all layers; they were read in full for one layer (section 4).
- Build times had other jobs running at times.

## 3. One file per whole flattened image, and other formats

### Findings (sum of twelve images, ratio to uncompressed tar)
- EROFS plain 0.969; lz4hc 0.510; zstd level 3 0.415; zstd level 19 1 MiB 0.325; lzma level 6 0.364.
- SquashFS zstd level 15 128 KiB 0.295; SquashFS zstd level 19 1 MiB 0.266.
- ext4 image shrunk to minimum size: 1.040 without a journal, 1.100 with one. A small image suffers most: alpine is 3.16 times with a journal.
- Flattening saves only 1.4% over per-layer files (6,521 MB against 6,612 MB plain), because few files are overwritten or deleted by later layers in these images. It gives up layer sharing between images.

## 4. Read speed from a mounted layer (one 1.25 GB layer, cold cache, then warm)

| Source | Cold read, MB of file data per second |
|---|---:|
| raw tar on ext4 (reference) | 470 |
| tar index | 453 |
| lz4hc | 433 |
| zstd level 19, 1 MiB clusters | 385 |
| plain | 351 |
| zstd level 3, 64 KiB clusters | 339 |
| zstd level 3 | 235 |
| gunzip of the registry blob | 104 |
| lzma level 9 | 78 |
| lzma level 6 | 67 |

- Warm reads were 1.16 to 1.29 seconds for every variant, so compression costs nothing once data is cached.
- LZ4HC and high-level zstd read faster than uncompressed here because less data is read from disk. This is one run on a shared 4-vCPU sandbox; treat the ordering between the non-LZMA variants as approximate.

## 5. Sharing identical content across layers and images

### Findings (regular-file bytes, 70 unique layers, 6,435 MB)
- Unique whole files: 5,159 MB (0.80 of the total). 143,948 files reduce to 90,673.
- Unique 64 KiB chunks: 5,028 MB (0.78). Unique 4 KiB chunks: 4,891 MB (0.76).
- One combined EROFS image of all twelve flattened images with 4 KiB chunk dedupe: 5,072 MB against 6,521 MB plain (0.78).
- composefs-style object store (one file per unique content, plus a metadata image per image): 5,317 MB of objects allocated for all twelve images plus 40.5 MB of metadata images, 89,331 objects.

### Inferences
- Cross-layer sharing is worth about 20% on this set, which is biased toward sharing (python and python-slim, node and node-slim share bases). It is a smaller gain than LZ4 compression (48%) and it costs a store with tens of thousands of small host files or one large mutable file, both of which work against exact reclaim on the host.

## 6. Fixed costs

### Findings
- Engine binaries (dockerd with BuildKit built in, containerd, shim, runc, docker-proxy, ctr): 203.7 MB raw; 95.6 MB as EROFS lz4hc; 55.8 MB as EROFS zstd level 19; 49.3 MB as EROFS lzma level 9.
- Host-side CLI (docker, buildx, compose): 146.9 MB raw; 40.4 MB as EROFS zstd level 19.
- Ubuntu 6.8 kernel image: 15.1 MB. Full module tree: 31.8 MB for 1,013 modules, of which a microVM needs a handful.
- The engine total differs from the 149 MB in `memory_and_file_sharing_trade.md` because this count includes `ctr` and `docker-proxy` and a different engine build.

### Inferences
- A one-time fixed cost of about 75 MB (kernel plus compressed engine bundle) is achievable; the CLI adds 40 to 147 MB on the host and exists with any Docker product.

### Gaps
- Alpine and custom minimal kernels were not measured (the Alpine mirror was not reachable).

## 7. Empty sparse writable filesystem images

### Findings (allocated bytes of an image file on ext4 host)

| Filesystem and options | 1 GiB image | 64 GiB image | After writing 100 MB, deleting it and `fstrim` (64 GiB) |
|---|---:|---:|---:|
| ext4 defaults | 34.2 MB | 541.8 MB | 541.7 MB |
| ext4 lazy init, journal kept | 0.68 MB | 4.9 MB | 5.0 MB |
| ext4 no journal | 0.67 MB | 4.9 MB | 4.8 MB |
| ext4 no journal, one inode per MiB, no resize inode | 0.15 MB | 0.71 MB | 0.65 MB |
| XFS defaults | 67.5 MB | 67.5 MB | 67.3 MB |
| btrfs defaults | 4.8 MB | 4.8 MB | 1.4 MB |

- Every ext4 and btrfs variant returned to its empty size after delete and `fstrim`. XFS on the 1 GiB image did not (172 MB stayed allocated).
- f2fs could not be mounted in the sandbox kernel.

### Inferences
- A per-container writable layer costs under 1 MB when empty with the lean ext4 options, so thousands of stopped containers add little. The low-inode variant limits the file count (about 65,000 files per 64 GiB) and suits volumes of large files, not general writable layers.

## What these numbers mean for the 1 GB goal

For an image whose uncompressed size is 1,000 MB and whose download is about 350 MB:

| Storage design | Host bytes |
|---|---:|
| Docker Desktop default today, inside the VM disk, before VM slack | about 1,400 MB |
| overlay2 store, inside the VM disk, before VM slack | about 1,050 MB |
| Plain layer file per layer on the host, no compressed copy | about 980 MB |
| LZ4HC layer files, no compressed copy | about 520 MB |
| zstd level 19 layer files, no compressed copy | about 330 MB |
| Tar plus index, compressed copy dropped (byte-exact tar kept for push) | about 1,003 MB |
| Plain layer files plus the compressed copy kept for push and save | about 1,330 MB |

These are ratios from the twelve-image totals applied to a notional image, not a separate measurement.
