#!/bin/bash
set -euo pipefail
cd /
. /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 ]] || { echo "Ubuntu 24.04 required"; exit 1; }
[[ $(uname -r) == *WSL2* && -d /run/systemd/system ]] || { echo "WSL 2 with systemd required"; exit 1; }
[[ $(id -u "$1") -ge 1000 ]] || exit 1
export DEBIAN_FRONTEND=noninteractive
apt-get update </dev/null
apt-get -y --no-install-recommends install docker.io docker-compose-v2 </dev/null
usermod -aG docker "$1"
systemctl disable docker.service docker.socket
systemctl start docker.service
runuser -u "$1" -- docker --host unix:///var/run/docker.sock version
runuser -u "$1" -- docker compose version
