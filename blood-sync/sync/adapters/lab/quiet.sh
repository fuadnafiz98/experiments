#!/bin/bash
calm=0
while [ $calm -lt 2 ]; do
  before=($(head -1 /proc/stat)); sleep 2; after=($(head -1 /proc/stat))
  idle=$((after[4] + after[5] - before[4] - before[5])); all=0
  for i in 1 2 3 4 5 6 7 8; do all=$((all + after[i] - before[i])); done
  power=$(cat /sys/class/power_supply/AC*/online 2>/dev/null || echo 1)
  if [ $((100 * idle / all)) -ge 90 ] && [ "$power" = 1 ]; then calm=$((calm + 1)); else calm=0; fi
done
