"""Check the P1 operator entry points without running any example commands."""
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[3]
GUIDES = sorted((ROOT / "docs").glob("OIDC-*.md"))


class Guides(unittest.TestCase):
    def test_revision_checkout(self):
        play = (ROOT / "ansible/ops/p1-controller.yml").read_text()
        self.assertIn('version: "{{ p1_revision }}"', play)
        self.assertNotIn('refs/heads/feat/', play)
        self.assertIn('force: false', play)

    def test_bash(self):
        self.assertTrue(GUIDES)
        for page in GUIDES:
            for block in re.findall(r"^```(?:bash|sh)\n(.*?)^```", page.read_text(), re.M | re.S):
                with self.subTest(page=page.name):
                    subprocess.run(["bash", "--noprofile", "--norc", "-n"], input=block, text=True, check=True)
                    lines = block.splitlines()
                    for i, line in enumerate(lines):
                        self.assertFalse(line.rstrip().endswith("\\\\"), line)
                        if line.lstrip().startswith(("-e ", "--extra-vars ")):
                            self.assertTrue(i and lines[i-1].endswith("\\"), line)
                    for path in re.findall(r"\bplaybooks/(identity-oidc[\w-]*\.yml)", block):
                        self.assertTrue((ROOT / "ansible/playbooks" / path).is_file(), path)

    def test_local_links(self):
        for page in GUIDES + [ROOT / p for p in ("README.md", "QUICKSTART.md", "ansible/README.md",
                                                  "docs/NATIVE.md", "docs/POST-INSTALL.md")]:
            for link in re.findall(r"\]\(([^):#]*OIDC-[\w-]+\.md)(?:#[^)]*)?\)", page.read_text()):
                self.assertTrue((page.parent / link).is_file(), (page, link))


if __name__ == "__main__":
    unittest.main()
