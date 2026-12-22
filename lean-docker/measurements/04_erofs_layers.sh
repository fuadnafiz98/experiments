#!/usr/bin/env bash
# One EROFS file per layer, built straight from the uncompressed OCI layer tar
# (mkfs.erofs --tar=f --aufs converts .wh. whiteouts to overlayfs whiteouts), in every variant,
# plus the tar-index mode (--tar=i: metadata-only image that references the tar for file data).
# The "plain" image of each layer is kept in $SCRATCH/erofs_plain for mounting; others are deleted after sizing.
set -euo pipefail
. "$(dirname "$0")/00_env.sh"; . "$MDIR/variants.sh"
KEEP="$SCRATCH/erofs_plain"; mkdir -p "$KEEP"
csv="$RES/erofs_layers.csv"
[ -f "$csv" ] || echo "layer_digest,variant,options,apparent_bytes,allocated_bytes,build_seconds" > "$csv"
for d in $(tail -n +2 "$RES/layers.csv" | cut -d, -f1); do
  { echo "$EROFS_VARIANTS"; echo "tarindex|"; } | while IFS='|' read -r v opts; do
    grep -q "^$d,$v," "$csv" && continue
    mode="--tar=f"; [ "$v" = tarindex ] && mode="--tar=i"
    o="$OUT/$d.$v.erofs"; rm -f "$o"
    s=$(date +%s.%N)
    # shellcheck disable=SC2086
    mkfs.erofs --quiet $mode --aufs $opts "$o" "$TARS/$d.tar" > "$OUT/mkfs.log" 2>&1 || { echo "FAILED $d $v: $(tail -1 "$OUT/mkfs.log")" >&2; continue; }
    e=$(date +%s.%N)
    echo "$d,$v,\"$mode --aufs $opts\",$(stat -c %s "$o"),$(allocated "$o"),$(echo "$e - $s" | bc)" >> "$csv"
    if [ "$v" = plain ]; then mv "$o" "$KEEP/$d.erofs"; elif [ "$v" = tarindex ]; then mv "$o" "$KEEP/$d.tarindex.erofs"; else rm -f "$o"; fi
  done
done
echo done
