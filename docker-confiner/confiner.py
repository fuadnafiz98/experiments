"""Manage an explicitly selected WSL distribution's systemd Docker Engine."""
import argparse
import re
import subprocess
import sys

DOCKER = ["docker", "--host", "unix:///var/run/docker.sock"]
ACTIONS = {
    "status": ["systemctl", "is-active", "docker.service", "docker.socket"],
    "start": ["sudo", "systemctl", "start", "docker.service"],
    "stop": ["sudo", "systemctl", "stop", "docker.socket", "docker.service"],
    "ps": DOCKER + ["ps"],
    "stats": DOCKER + ["stats", "--no-stream"],
    "version": DOCKER + ["version"],
}

def command(distro, action):
    if (not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", distro)
            or distro.lower().startswith(("docker-desktop", "rancher-desktop", "podman-machine"))):
        raise ValueError("Select your own dedicated Linux distribution")
    return ["wsl.exe", "--distribution", distro, "--exec", *ACTIONS[action]]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("distro")
    parser.add_argument("action", choices=ACTIONS)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--confirm-stop", action="store_true",
                        help="Allow interruption of all containers on this engine")
    args = parser.parse_args()
    try:
        cmd = command(args.distro, args.action)
    except ValueError as error:
        parser.error(str(error))
    if args.dry_run:
        print(subprocess.list2cmdline(cmd))
        return 0
    if args.action == "stop" and not args.confirm_stop:
        parser.error("Review running containers first. Stopping requires --confirm-stop")
    if sys.platform != "win32":
        parser.error("Run from Windows or use --dry-run")
    try:
        return subprocess.run(cmd).returncode
    except FileNotFoundError:
        parser.error("wsl.exe is missing")

if __name__ == "__main__":
    sys.exit(main())
