#!/bin/bash
set -euo pipefail
kind=${VM:?qemu, uml or gvisor}
image=$(realpath "${IMAGE:?image directory}")
tools=${TOOLS:-}
memory=${GUEST_MEM:-1G}
work=$(mktemp -d "${TMPDIR:-/tmp}/vm-XXXX")
pids=()
finish() {
  for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
  wait
  umount "$work/state/null-netns" 2>/dev/null || true
  rm -rf "$work"
}
trap finish EXIT
trap 'exit 1' TERM INT
settings="ROOMS=${ROOMS:-100} READERS=${READERS:-99} WINDOW=${WINDOW:-1} LANES=${LANES:-1} HOST=10.9.0.1 GATHER=${GATHER:-1} LINGER=${LINGER:-0}"
if [[ $kind == gvisor ]]; then
  mkdir -p "$work/bundle" "$work/data"
  node -e '
    const [root,data,settings,env,args]=process.argv.slice(1)
    const all=["CAP_NET_RAW","CAP_NET_ADMIN","CAP_NET_BIND_SERVICE","CAP_DAC_OVERRIDE","CAP_SYS_RESOURCE"]
    console.log(JSON.stringify({ociVersion:"1.0.0",hostname:"blood",root:{path:root,readonly:true},
      process:{cwd:"/app",user:{uid:0,gid:0},args:["/serve"],env:["PATH=/bin:/usr/bin","HOME=/tmp","TMPDIR=/data","MALLOC_ARENA_MAX=2",...settings.split(" ")],
        capabilities:{bounding:all,effective:all,permitted:all},rlimits:[{type:"RLIMIT_NOFILE",hard:65536,soft:65536}]},
      mounts:[{destination:"/proc",type:"proc",source:"proc"},{destination:"/tmp",type:"tmpfs",source:"tmpfs"},
        {destination:"/data",type:"bind",source:data,options:["rbind","rw"]}],
      linux:{namespaces:[{type:"pid"},{type:"ipc"},{type:"uts"},{type:"mount"},{type:"network",path:"/proc/self/ns/net"}]}}))
  ' "$image/root" "$work/data" "$settings" > "$work/bundle/config.json"
  "$tools/gvisor/runsc" --root "$work/state" --ignore-cgroups --platform="${PLATFORM:-systrap}" --network="${GVISOR_NET:-sandbox}" \
    ${RUNSC_FLAGS:-} run --bundle "$work/bundle" blood
  exit
fi
address=$(ip -o -4 addr show dev s0 | awk '{print $4}')
ip addr del "$address" dev s0
ip link add br0 type bridge
ip link set br0 type bridge stp_state 0 mcast_snooping 0
ip link set s0 master br0
if [[ $kind == uml ]]; then
  ip link add tap0 type veth peer name guest0
  ip link set guest0 txqueuelen 100000 up
else
  ip tuntap add tap0 mode tap ${TAP_FLAGS:-}
fi
ip link set tap0 txqueuelen 100000 master br0
ip addr add 10.9.0.2/16 dev br0
for device in tap0 br0; do ip link set "$device" up; done
truncate -s 1G "$work/data.img"
mke2fs -q -F -t ext4 ${MKFS:-} -E lazy_itable_init=1 "$work/data.img"
mkdir "$work/data"
disk=/dev/ubdb
[[ ${SHARE:-0} == 1 ]] && disk="$work/data"
console="${CONSOLE:-$work/console}"
if [[ $kind == uml ]]; then
  "$tools/uml/linux" mem="$memory" ncpus="${GUEST_CPUS:-1}" ubd0r="$image/root.img" ubd1="$work/data.img" root=/dev/ubda ro init=/init \
    seccomp=${SECCOMP:-on} vec0:transport=raw,ifname=guest0,depth=${DEPTH:-64},gro=1 con=null con0=null,fd:1 quiet DISK="$disk" MOUNT="${MOUNT:-noatime}" $settings ${GUEST_FLAGS:-} > "$console" 2>&1 < /dev/null &
else
  LD_LIBRARY_PATH="$tools/tools/usr/lib" "$tools/tools/usr/bin/qemu-system-x86_64" -L "$tools/tools/usr/share/qemu" \
    -M q35 -accel "tcg,thread=multi,tb-size=256" -cpu max -smp "${GUEST_CPUS:-1}" -m "$memory" -nodefaults -no-reboot -display none -serial stdio \
    -kernel "/usr/lib/modules/$(uname -r)/vmlinuz" -append "console=ttyS0 quiet root=/dev/vda ro init=/init mitigations=off DISK=/dev/vdb MOUNT=${MOUNT:-noatime} $settings" \
    -drive "file=$image/root.img,if=virtio,format=raw,readonly=on" -drive "file=$work/data.img,if=virtio,format=raw,cache=writeback" \
    -netdev tap,id=n,ifname=tap0,script=no,downscript=no,vhost=off -device virtio-net-pci,netdev=n ${GUEST_FLAGS:-} > "$console" 2>&1 < /dev/null &
fi
pids+=($!)
exec 3<&0
for ((i = 0; i < 600; i++)); do
  if ! kill -0 "${pids[0]}" 2>/dev/null; then tail -40 "$console" >&2; exit 1; fi
  "$image/root/bin/busybox" nc 10.9.0.1 9000 2>/dev/null <&3 &
  pids[1]=$!
  if wait "${pids[1]}"; then wait "${pids[0]}" || true; exit 0; fi
  sleep 0.2
done
tail -40 "$console" >&2
exit 1
