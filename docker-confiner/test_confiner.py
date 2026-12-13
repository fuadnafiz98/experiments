import unittest
from unittest.mock import patch
import confiner

class Commands(unittest.TestCase):
    def test_target(self):
        for action in confiner.ACTIONS:
            self.assertEqual(confiner.command("Lab", action)[:4],
                             ["wsl.exe", "--distribution", "Lab", "--exec"])

    def test_managed_or_invalid(self):
        for name in ["docker-desktop", "Rancher-Desktop", "podman-machine-default", "--all", "a;b"]:
            with self.assertRaises(ValueError):
                confiner.command(name, "start")

    def test_socket(self):
        for action in ["ps", "stats", "version"]:
            self.assertIn("unix:///var/run/docker.sock", confiner.command("Lab", action))

    @patch("sys.argv", ["confiner.py", "Lab", "stop"])
    @patch("sys.stderr")
    @patch("subprocess.run")
    def test_stop_guard(self, run, stderr):
        with self.assertRaises(SystemExit):
            confiner.main()
        run.assert_not_called()
