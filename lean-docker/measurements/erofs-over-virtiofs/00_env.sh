#!/usr/bin/env bash
# Shared settings. Bulk data lives in $W (scratch), never in the repo.
export W="${W:-/tmp/claude-0/s/373064268658/scratchpad/erofsvfs}"
export HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export KV=6.17.0-42-generic                    # Ubuntu noble HWE kernel used as guest
export KERN="$W/kern"                          # extracted linux-image-unsigned + linux-modules debs
export EROFS="$W/erofs/bin"                    # erofs-utils 1.8.10 built from source
export SHARE="$W/share"                        # directory under test, exported by virtiofsd (tag lp)
export CTL="$W/ctl"                            # control share (tag ctl): commands in, logs out
export TARS="${TARS:-/tmp/claude-0/s/373064268658/scratchpad/measure/tars}"  # python:3.12-slim layer tars (from ../01_pull.sh)
export RUN="$W/run"                            # sockets, pid files, serial log
export PATH="$EROFS:$PATH"
mkdir -p "$W" "$SHARE/layers" "$SHARE/rw" "$CTL/in" "$CTL/out" "$RUN"
# python:3.12-slim linux/amd64 layers, bottom to top
export PY_LAYERS="95e67d9a68c49a4851abf3fb57c4ce47e2062edebb16dd0a4bd711b40f37a13b a60f705b6f2be224b2b7e953f0ca53465e9738ff1e549a65b77864c3252bdfcd 00bfd61f23e6dc859d54b11457108667a7c8e9714bb6d694d7b09b95d9da4964 7e491ac8ab84d7386bdafa69ec97ad3503f4e0f958386f3b4174afb4d3ed9158"
