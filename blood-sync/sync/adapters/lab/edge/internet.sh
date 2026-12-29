#!/bin/bash
set -euo pipefail
if [[ -z "${INTERNET:-}" ]]; then
  export INTERNET=1
  exec unshare --user --map-root-user --net --mount "$0" "$@"
fi
regions=${REGIONS:-"20,1,0 20,1,0 20,1,0 20,1,0"}
ip link set lo up
unshare --net sleep infinity &
holder=$!
trap 'kill $holder' EXIT
until [[ "$(readlink /proc/$holder/ns/net)" != "$(readlink /proc/self/ns/net)" ]]; do sleep 0.01; done
offload() {
  python3 -c 'import array,fcntl,socket,struct,sys
value=array.array("B",struct.pack("II",int(sys.argv[2],16),int(sys.argv[3])))
request=struct.pack("16sP",sys.argv[1].encode(),value.buffer_info()[0])+bytes(16)
fcntl.ioctl(socket.socket(),0x8946,request)' "$@"
}
export -f offload
inside() { nsenter -t "$holder" -n "$@"; }
ip link add c0 numtxqueues 1 numrxqueues 1 type veth peer name s0 numtxqueues 1 numrxqueues 1 netns "$holder"
ip link add ifb0 type ifb
for device in c0 ifb0; do ip link set "$device" up; done
inside ip link set lo up
inside ip addr add 10.9.0.1/16 dev s0
inside ip link set s0 up
offload c0 2c 1
inside bash -c "offload s0 2c 1; offload s0 1f 0"
sys=$(mktemp -d)
trap 'kill $holder; umount "$sys" && rmdir "$sys"' EXIT
mount -t sysfs none "$sys"
echo 1 > "$sys/class/net/c0/threaded"
inside unshare --mount sh -c "mount -t sysfs none $sys && echo ${ACK_THREAD:-0} > $sys/class/net/s0/threaded"
inside tc qdisc replace dev s0 root pfifo limit 200000
for device in c0 ifb0; do
  tc qdisc add dev "$device" root handle 1: prio bands 8 priomap 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0
done
tc qdisc add dev c0 handle ffff: ingress
tc filter add dev c0 parent ffff: protocol ip u32 match u32 0 0 action mirred egress redirect dev ifb0
band=0
for region in $regions; do
  band=$((band + 1))
  IFS=, read -r rtt jitter loss <<< "$region"
  ip addr add "10.9.$band.1/16" dev c0
  delay=$(awk "BEGIN{print $rtt/2}")ms
  spread=$(awk "BEGIN{print $jitter/2}")ms
  for side in "c0 src" "ifb0 dst"; do
    read -r device field <<< "$side"
    tc filter add dev "$device" parent 1: protocol ip prio 1 u32 match ip "$field" "10.9.$band.0/24" flowid "1:$band"
    tc qdisc add dev "$device" parent "1:$band" netem limit 400000 delay "$delay" "$spread" distribution normal loss "$loss%"
  done
done
if [[ -n "${RTO_MIN_US:-}" ]]; then inside sysctl -qw "net.ipv4.tcp_rto_min_us=$RTO_MIN_US"; fi
export SERVER_NET=/proc/$holder/ns/net HOST=10.9.0.1 NETNS=internet
"$@"
if [[ -n "${NETEM_STATS:-}" ]]; then
  tc -s qdisc show dev ifb0 | grep -A1 netem >&2
  inside nstat -az 2>/dev/null | grep -E 'RetransSegs|TCPTimeouts|LossProbes|OutSegs|TCPBacklogDrop' >&2
  inside tc -s qdisc show dev s0 >&2
fi
