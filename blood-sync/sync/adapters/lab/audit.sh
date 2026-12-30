#!/bin/bash
set -u
out=$(realpath -m "${1:?output directory}")
shift
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$out"
again() { for try in $(seq 8); do "$here/quiet.sh"; (cd "$1" && shift && timeout 170 "$@"); [ $? = 3 ] || break; done; }
system() { again "$here/systems" env "OUT=$out/systems.jsonl" WARM=10 "$@" 100 10 50 30; }
row() {
  case $1 in
    sdk-parallel) system LABEL=$1 EARLY=1 node run.mjs blood-sdk ;;
    sdk-first) system LABEL=$1 EARLY=0 node run.mjs blood-sdk ;;
    shipped-parallel) system LABEL=$1 STOCK=1 EARLY=1 node run.mjs blood-sdk ;;
    shipped-first) system LABEL=$1 STOCK=1 EARLY=0 node run.mjs blood-sdk ;;
    bare-parallel) system LABEL=$1 EARLY=1 node run.mjs blood ;;
    bare-first) system LABEL=$1 EARLY=0 node run.mjs blood ;;
    *) system node run.mjs "$1" ;;
  esac
}
load() {
  local file=$1
  shift
  again "$here/libraries" bash -c 'out=$1; shift; STRICT=1 WARM=3 env "$@" 2>> "$out"' - "$out/$file.jsonl" "$@"
}
crowd() {
  local file=$1 name=$2 people=$3 rate=$4
  shift 4
  load "$file" "$@" node run.mjs "$name" "$people" "$rate" 15
}
for stage in "$@"; do
  case $stage in
    systems)
      for pass in 1 2 3 4 5; do
        names="sdk-parallel sdk-first shipped-parallel shipped-first bare-parallel bare-first yjs tinybase rxdb loro"
        [ $pass -le 3 ] && names="$names automerge convex couchbase couchdb electric evolu instantdb jazz livestore powersync triplit zero"
        for name in $(shuf -e $names); do row "$name"; done
      done ;;
    sdk)
      for pass in 1 2 3 4 5; do for name in $(shuf -e sdk-parallel sdk-first shipped-parallel shipped-first yjs); do row "$name"; done; done ;;
    crowd)
      for pass in 1 2 3 4 5; do for rate in 500 2000; do for name in $(shuf -e parallel first relay uwebsockets hocuspocus y-websocket y-sweet centrifugo socket.io); do
        case $name in
          parallel) crowd crowd blood 10000 $rate TLS= EARLY=1 LABEL=$name ;;
          first) crowd crowd blood 10000 $rate TLS= EARLY=0 LABEL=$name ;;
          relay) crowd crowd blood-live 10000 $rate TLS= LABEL=$name ;;
          *) crowd crowd $name 10000 $rate TLS= ;;
        esac
      done; done; done ;;
    race)
      for pass in 1 2 3 4 5; do for load in "2000 500" "2000 2000" "2000 4000" "10000 500" "10000 2000"; do for name in $(shuf -e blood-live uwebsockets); do
        crowd race $name $load TLS=1
      done; done; done ;;
    change)
      for pass in 1 2 3 4 5; do for name in $(shuf -e old new); do
        python3 -I -c 'import os,sys,time,json
f=open(sys.argv[1]+"/flush","wb");t=[]
for i in range(100):
  f.write(b"x"*4096);f.flush();a=time.perf_counter();os.fsync(f.fileno());t.append((time.perf_counter()-a)*1000)
t.sort();print(json.dumps({"flush50":round(t[50],2),"flush95":round(t[95],2)}))' "$out" >> "$out/change.jsonl"
        if [ $name = old ]; then crowd change blood 10000 500 TLS= LABEL=old "LAB=$OLD/lab/" "FANOUT=$OLD_FANOUT"; else crowd change blood 10000 500 TLS= EARLY=0 LABEL=new; fi
      done; done; rm -f "$out/flush" ;;
    languages)
      for pass in 1 2 3 4 5; do for name in $(shuf -e blood-tasks rust-tasks rust-tuned go go-epoll blood-ring rust-ring); do for load in "10000 50000 6 256 0" "1000 0 6 256 0" "10000 20000 6 256 100"; do
        again "$here/async" bash -c 'out=$1; shift; STRICT=1 "$@" 2>> "$out"' - "$out/languages.jsonl" node run.mjs $name $load
      done; done; done ;;
    crashes)
      export TMPDIR=$HOME/.cache/blood-async
      crash() { node "$here/edge/early-crash.mjs" "$FANOUT" "$1" "$2" 2>/dev/null | tail -1 >> "$out/crashes.jsonl"; }
      crash 100 1 & crash 100 1 & crash 100 0 & WORKERS=1 crash 50 1 & WORKERS=1 crash 30 0 & wait ;;
  esac
  echo "finished $stage"
done
