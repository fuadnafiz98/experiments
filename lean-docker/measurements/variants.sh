# EROFS build variants: name|mkfs.erofs options. Used for per-layer builds (tar input) and flattened builds (directory input).
# erofs-utils 1.9.4. Kernel minimums per the mkfs.erofs man page: fragments/dedupe 6.1+, 48bit 6.15+.
EROFS_VARIANTS='plain|
noinline|-E^inline_data
chunk4k|--chunksize=4096
lz4hc|-zlz4hc
zstd3|-zzstd,level=3
zstd3_64k|-zzstd,level=3 -C65536
zstd3_frag_dedupe|-zzstd,level=3 -Efragments,dedupe
zstd19_1m_48bit|-zzstd,level=19 -C1048576 -E48bit
lzma6|-zlzma,level=6
lzma9_1m_allfrag_dedupe|-zlzma,level=9 -C1048576 -Eall-fragments,dedupe'
