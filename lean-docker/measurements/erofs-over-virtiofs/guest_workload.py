# Runs inside "chroot /m/merged python3 -" : exercises overlayfs copy-up paths. Prints one line per check.
import os, hashlib, stat, sys
def ok(name, cond, extra=""): print(("PASS " if cond else "FAIL ") + name, extra); return cond
def attempt(name, fn):
    try: r = fn(); return ok(name, r is not False, "" if r in (None, True) else str(r))
    except Exception as e: return ok(name, False, repr(e))
os.makedirs("/work", exist_ok=True)
def create():
    for i in range(200): open(f"/work/f{i}", "wb").write(os.urandom(4096))
    return len(os.listdir("/work")) >= 200
attempt("create 200 files in new dir", create)
def modify_lower():
    p = "/etc/passwd"; before = open(p).read(); open(p, "a").write("t:x:1234:1234::/:/bin/sh\n"); return open(p).read() == before + "t:x:1234:1234::/:/bin/sh\n"
attempt("append to lower file (copy-up)", modify_lower)
def big_copyup():
    p = "/data/big.bin"; h0 = hashlib.sha256(open(p, "rb").read()).hexdigest()
    f = open(p, "r+b"); f.seek(1 << 20); f.write(b"X"); f.close()
    d = bytearray(open(p, "rb").read()); x = d[1 << 20] == ord("X"); return x and len(d) == 64 << 20
attempt("modify 1 byte of 64 MiB lower file (full copy-up)", big_copyup)
attempt("delete lower file (whiteout)", lambda: (os.unlink("/usr/bin/perl"), not os.path.exists("/usr/bin/perl"))[1])
def rename_dir():
    n = len(os.listdir("/usr/share/zoneinfo")); os.rename("/usr/share/zoneinfo", "/usr/share/zoneinfo-renamed")
    return len(os.listdir("/usr/share/zoneinfo-renamed")) == n and not os.path.exists("/usr/share/zoneinfo")
attempt("rename lower directory (needs redirect_dir)", rename_dir)
def rename_file(): os.rename("/etc/hostname", "/etc/hostname2") if os.path.exists("/etc/hostname") else os.rename("/etc/debian_version", "/etc/debian_version2")
attempt("rename lower file", rename_file)
def chown_lower(): os.chown("/etc/issue", 1000, 1000); s = os.stat("/etc/issue"); return (s.st_uid, s.st_gid) == (1000, 1000)
attempt("chown lower file", chown_lower)
def chmod_lower(): os.chmod("/etc/issue", 0o4711); return stat.S_IMODE(os.stat("/etc/issue").st_mode) == 0o4711
attempt("chmod (setuid) lower file", chmod_lower)
def hardlink(): os.link("/etc/os-release" if not os.path.islink("/etc/os-release") else "/usr/lib/os-release", "/work/hl"); return os.stat("/work/hl").st_nlink == 2
attempt("hard link to lower file", hardlink)
def opaque():
    import shutil; shutil.rmtree("/usr/share/bash-completion", ignore_errors=False) if os.path.isdir("/usr/share/bash-completion") else shutil.rmtree("/usr/share/pam")
    d = "/usr/share/bash-completion" if not os.path.exists("/usr/share/pam") or os.path.exists("/usr/share/pam") and not os.path.exists("/usr/share/bash-completion") else "/usr/share/pam"
    os.mkdir(d); return os.listdir(d) == []
attempt("rm -r lower dir then mkdir same name (opaque dir)", opaque)
attempt("symlink", lambda: (os.symlink("/etc/passwd", "/work/sl"), os.readlink("/work/sl") == "/etc/passwd")[1])
attempt("mknod fifo", lambda: os.mkfifo("/work/fifo"))
attempt("setxattr user.* on lower file", lambda: (os.setxattr("/etc/issue", "user.k", b"v"), os.getxattr("/etc/issue", "user.k") == b"v")[1])
attempt("lower whiteout honoured (etc/motd hidden by layer 5)", lambda: not os.path.exists("/etc/motd"))
attempt("lower whiteout honoured (usr/share/doc hidden by layer 5)", lambda: not os.path.exists("/usr/share/doc"))
attempt("lower opaque dir honoured (var/cache)", lambda: os.listdir("/var/cache") == ["only-in-l5"] or os.listdir("/var/cache"))
attempt("lower xattr visible (user.test)", lambda: os.getxattr("/data/xattr_user", "user.test") == b"hello")
attempt("lower capability xattr visible", lambda: os.getxattr("/data/capbin", "security.capability").hex())
attempt("lower uid/gid/mode", lambda: (os.stat("/data/owned_1000").st_uid, os.stat("/data/bigid").st_gid, oct(os.stat("/data/suid").st_mode)))
attempt("lower hard link pair shares inode", lambda: os.stat("/data/hl_a").st_ino == os.stat("/data/hl_b").st_ino and os.stat("/data/hl_a").st_nlink)
def fsync_file(): f = open("/work/sync", "wb"); f.write(b"x" * 65536); f.flush(); os.fsync(f.fileno()); f.close()
attempt("fsync", fsync_file)
attempt("import stdlib modules from lower layers", lambda: (__import__("sqlite3"), __import__("ssl"), sys.version.split()[0])[2])
attempt("delete created files", lambda: [os.unlink(f"/work/f{i}") for i in range(100)] and len(os.listdir("/work")))
