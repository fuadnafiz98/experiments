#!/usr/bin/env bash
# Download each image (linux/amd64 only) into an OCI layout without a daemon, record digests and layer sizes.
set -euo pipefail
. "$(dirname "$0")/00_env.sh"
echo "image,reference,manifest_digest,n_layers,compressed_layer_bytes,config_bytes,manifest_bytes" > "$RES/images.csv"
echo "image,layer_index,layer_digest,media_type,compressed_bytes" > "$RES/layers_compressed.csv"
echo "$IMAGES" | while IFS='|' read -r name ref; do
  if [ ! -f "$OCI/$name/index.json" ]; then
    skopeo copy --override-os linux --override-arch amd64 "docker://$ref" "oci:$OCI/$name:latest" >&2
  fi
  m=$(jq -r '.manifests[0].digest' "$OCI/$name/index.json")
  mf="$OCI/$name/blobs/sha256/${m#sha256:}"
  # digest of the platform manifest in the source registry (skopeo keeps manifest bytes when no conversion is needed)
  n=$(jq '.layers|length' "$mf"); c=$(jq '[.layers[].size]|add' "$mf"); cfg=$(jq '.config.size' "$mf")
  echo "$name,$ref,$m,$n,$c,$cfg,$(stat -c %s "$mf")" >> "$RES/images.csv"
  jq -r --arg n "$name" '.layers|to_entries[]|[$n,.key,.value.digest,.value.mediaType,.value.size]|@csv' "$mf" | tr -d '"' >> "$RES/layers_compressed.csv"
done
cat "$RES/images.csv"
