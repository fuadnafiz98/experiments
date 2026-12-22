#!/bin/sh
# PID 1 of the diskless test guest. Loads modules, mounts the control share, then runs command files
# that the host drops into /ctl/in, writing output to /ctl/out. "poweroff" in a command file ends the VM.
export PATH=/bin:/sbin:/usr/bin:/usr/sbin
mount -t proc proc /proc; mount -t sysfs sys /sys; mount -t devtmpfs dev /dev 2>/dev/null
mkdir -p /tmp /run /ctl /lp /m /dev/shm; mount -t tmpfs tmpfs /tmp; mount -t tmpfs tmpfs /run
for m in virtiofs erofs overlay; do insmod /modules/$m.ko || echo "insmod $m failed"; done
mount -t virtiofs lp /lp || echo "lp mount failed"
echo "guest: $(uname -r) mem: $(grep MemTotal /proc/meminfo)"
mount -t virtiofs ctl /ctl || { echo "ctl mount failed"; sleep 5; poweroff -f; }
echo ready > /ctl/out/ready
n=1
while :; do
  f=/ctl/in/$n.sh
  if [ -f "$f" ] && [ -f /ctl/in/$n.go ]; then
    echo "guest: running $n"
    /bin/bash "$f" > /ctl/out/$n.log 2>&1; echo $? > /ctl/out/$n.rc
    n=$((n+1))
  else
    sleep 0.2
  fi
done
