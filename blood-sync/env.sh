export PATH=/workspace/toolchain:/workspace/toolchain/usr/bin:$PATH
export LD_LIBRARY_PATH=/workspace/toolchain/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-/usr/lib}
export LIBRARY_PATH=/workspace/toolchain/usr/lib/x86_64-linux-gnu
export CPATH=/workspace/toolchain/usr/include
export BLOOD_CC=/workspace/toolchain/cc
export BLOOD_CALLS=off
export XDG_CACHE_HOME=/workspace/.cache
