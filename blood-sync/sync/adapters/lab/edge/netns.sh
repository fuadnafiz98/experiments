#!/bin/bash
export NETNS=clean
exec unshare --user --map-root-user --net sh -c 'ip link set lo up && exec unshare --user --map-user='"$(id -u)"' --map-group='"$(id -g)"' "$@"' sh "$@"
