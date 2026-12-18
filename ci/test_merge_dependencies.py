"""Regression tests for the privileged workflow's update allowlist."""
import runpy
import unittest
from pathlib import Path

eligible = runpy.run_path(str(Path(__file__).with_name("merge-dependencies.py")))["eligible"]


def change(path, old, new):
    return {"filename": path, "status": "modified", "changes": 2,
            "patch": f"@@ -1 +1 @@\n-{old}\n+{new}"}


def alpine(version, digest="a"):
    return f"FROM alpine:{version}@sha256:{digest * 64}"


def action(version, name="actions/checkout"):
    return f"      - uses: {name}@{'a' * 40} # v{version}"


class Policy(unittest.TestCase):
    def test_alpine(self):
        for version in ["3.25.1", "3.25.2", "3.26.0"]:
            self.assertTrue(eligible([change("Dockerfile", alpine("3.25.1"), alpine(version, "b"))]))
        for version in ["4.0.0", "3.24.9", "3.25.0", "latest"]:
            self.assertFalse(eligible([change("Dockerfile", alpine("3.25.1"), alpine(version))]))

    def test_actions(self):
        path = ".github/workflows/ci.yml"
        minor = change(path, action("7.0.1"), action("7.1.0"))
        self.assertTrue(eligible([minor]))
        for new in [action("8.0.0"), action("7.0.2", "another/action"), "      - run: echo hello"]:
            self.assertFalse(eligible([minor, change(path, action("7.0.1"), new)]))
        self.assertFalse(eligible([minor, change("README.md", "old", "new")]))
        self.assertFalse(eligible([{**minor, "changes": 4}]))
        self.assertFalse(eligible([]))


if __name__ == "__main__":
    unittest.main()
