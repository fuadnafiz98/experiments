# Sourced inside the guest (". /ctl/lib.sh").
L=/lp/layers
# attach IMAGE at DIR using MODE: file | file-dio | loop | loop-dio
att() { # att MODE IMAGE DIR
  mkdir -p "$3"
  case "$1" in
    file)     mnt "$2" "$3" erofs ro ;;
    file-dio) mnt "$2" "$3" erofs ro directio ;;
    loop)     dev=$(losetup -r -f --show "$2") && mnt "$dev" "$3" erofs ro ;;
    loop-dio) dev=$(losetup -r --direct-io=on -f --show "$2") && mnt "$dev" "$3" erofs ro ;;
  esac
}
det() { # det DIR : unmount and free the loop device, if any
  src=$(awk -v d="$1" '$2==d{print $1}' /proc/mounts | tail -1); umount "$1" || return 1
  case "$src" in /dev/loop*) losetup -d "$src" ;; esac
}
# dump a raw manifest of DIR into OUTDIR (three files; merged and compared on the host)
manifest() { # manifest DIR OUTDIR
  mkdir -p "$2"
  ( cd "$1" && find . -mindepth 1 -printf '%P\t%y\t%m\t%U\t%G\t%s\t%l\t%i\t%n\n' > "$2/find.txt" 2> "$2/find.err"
    find . -type f -print0 | xargs -0 -r sha256sum > "$2/sha.txt" 2> "$2/sha.err"
    find . \( -type c -o -type b \) -exec stat -c '%n	%t,%T' {} + > "$2/dev.txt" 2>/dev/null
    getfattr -R -h -d -m - -e hex . > "$2/xattr.txt" 2> "$2/xattr.err" )
  echo "manifest $1: $(wc -l < "$2/find.txt") entries, $(wc -l < "$2/sha.txt") files hashed, errors: $(cat "$2"/*.err | wc -l)"
}
drop() { sync; echo 3 > /proc/sys/vm/drop_caches; }
mem() { awk '/^(MemFree|MemAvailable|Cached|Buffers|Active\(file\)|Inactive\(file\)|Mapped|Shmem):/{printf "%s%s ", $1, $2} END{print "kB"}' /proc/meminfo; }
now() { awk '{print $1}' /proc/uptime; }
# timeit LABEL cmd... : prints elapsed seconds
timeit() { l="$1"; shift; a=$(now); "$@"; rc=$?; b=$(now); echo "TIME $l $(awk -v a=$a -v b=$b 'BEGIN{printf "%.2f", b-a}') s rc=$rc"; }
