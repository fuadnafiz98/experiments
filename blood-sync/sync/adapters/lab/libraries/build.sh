#!/bin/bash
set -eu
out=$(realpath -m "${1:-$HOME/.cache/blood-async/libraries}")
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$out"/{npm,yjs,centrifugo,y-sweet}
cp "$here"/{plan,uws,socketio,hocus}.mjs "$out/npm/"
echo '{"private":true,"type":"module"}' > "$out/npm/package.json"
echo '{"private":true}' > "$out/yjs/package.json"
(cd "$out/npm" && npm install --ignore-scripts --no-audit --no-fund @hocuspocus/server@4.11.0 socket.io@4.8.4 ws@8 yjs@13.6.33 lib0@0.2 y-protocols@1 'uWebSockets.js@github:uNetworking/uWebSockets.js#v20.72.0')
(cd "$out/yjs" && npm install --ignore-scripts --no-audit --no-fund y-websocket@2.1.0 yjs@13.6.33)
file=centrifugo_6.10.6_linux_amd64.tar.gz
from=https://github.com/centrifugal/centrifugo/releases/download/v6.10.6
curl -fsSL "$from/$file" -o "$out/$file"
curl -fsSL "$from/centrifugo_6.10.6_checksums.txt" | grep " $file\$" | (cd "$out" && sha256sum -c --quiet)
tar -xzf "$out/$file" -C "$out/centrifugo" centrifugo
curl -fsSL https://github.com/jamsocket/y-sweet/releases/download/v0.9.1/y-sweet-linux-x64.gz | gunzip > "$out/y-sweet/y-sweet"
chmod +x "$out/y-sweet/y-sweet"
g++ -O3 -std=c++20 -pthread "$here/crowd.cpp" -o "$out/crowd" -lssl -lcrypto
g++ -O3 -std=c++20 -pthread "$here/../edge/fanout.cpp" -o "$out/fanout" -lssl -lcrypto -lz
echo "ready in $out"
