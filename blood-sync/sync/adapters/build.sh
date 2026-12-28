#!/bin/bash
set -eu
cd "$(dirname "$0")"
mkdir -p build
cp ../*.blood ../sqlite_bridge.c build/
cp worker.blood.in build/main.blood
cd build
blood build sync.main -o worker
