#!/usr/bin/env bash
# Shared settings for all measurement scripts. Source this file.
# SCRATCH holds all bulk data (images, tars, trees, EROFS files). Nothing large is written to the repo.
export SCRATCH="${SCRATCH:-/tmp/claude-0/s/373064268658/scratchpad/measure}"
export MDIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"   # this folder: scripts + CSV results
export RES="$MDIR/results"                                     # CSV output
export TOOLS="$SCRATCH/tools"                                  # erofs-utils built from source lands here
export PATH="$TOOLS/bin:$PATH"
export OCI="$SCRATCH/oci"          # skopeo OCI layouts, one dir per image
export TARS="$SCRATCH/tars"        # uncompressed layer tars, by layer digest
export TREES="$SCRATCH/trees"      # unpacked per-layer trees, by layer digest
export FLAT="$SCRATCH/flat"        # flattened rootfs per image
export OUT="$SCRATCH/out"          # built filesystem images (deleted after sizing)
mkdir -p "$RES" "$OCI" "$TARS" "$TREES" "$FLAT" "$OUT"

# name|reference   (all linux/amd64). Docker Hub; public.ecr.aws blob CDN (cloudfront) is refused by this sandbox proxy.
IMAGES='alpine|docker.io/library/alpine:3.21
debian-slim|docker.io/library/debian:bookworm-slim
ubuntu|docker.io/library/ubuntu:24.04
nginx|docker.io/library/nginx:1.27
postgres|docker.io/library/postgres:17
python-slim|docker.io/library/python:3.12-slim
python|docker.io/library/python:3.12
node-slim|docker.io/library/node:22-slim
node|docker.io/library/node:22
golang|docker.io/library/golang:1.23
temurin-jdk|docker.io/library/eclipse-temurin:21-jdk
tensorflow|docker.io/tensorflow/tensorflow:2.17.0'
export IMAGES
image_names() { echo "$IMAGES" | cut -d'|' -f1; }

# apparent bytes and allocated bytes of a file or tree (hard links counted once by du)
apparent() { du -s --apparent-size --block-size=1 "$@" | tail -n1 | cut -f1; }
allocated() { du -s --block-size=1 "$@" | tail -n1 | cut -f1; }
# layer digests (hex, in order) of an image in $OCI/<name>
layers_of() {
  local d="$OCI/$1"; local m
  m=$(jq -r '.manifests[0].digest' "$d/index.json" | cut -d: -f2)
  jq -r '.layers[].digest' "$d/blobs/sha256/$m" | cut -d: -f2
}
