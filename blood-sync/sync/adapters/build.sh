#!/bin/bash
set -eu
cd "$(dirname "$0")/../.."
blood check
blood build worker.main -o sync/adapters/build/worker
