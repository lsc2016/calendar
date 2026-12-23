import gzip
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/study_pack"
TOOL = ROOT / "tools/make_study_pack.py"


class PackToolTests(unittest.TestCase):
    def run_tool(self, folder, output, *args):
        return subprocess.run(
            [sys.executable, str(TOOL), str(folder), "-o", str(output), *args],
            capture_output=True, text=True,
        )

    def test_json_and_gzip(self):
        with tempfile.TemporaryDirectory() as directory:
            plain = Path(directory) / "pack.studypack.json"
            compressed = Path(directory) / "pack.studypack.json.gz"
            for output in (plain, compressed):
                result = self.run_tool(FIXTURE, output, "--title", "가짜 자료")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("문서 5개", result.stdout)
            first = json.loads(plain.read_bytes())
            second = json.loads(gzip.decompress(compressed.read_bytes()))
            self.assertTrue(first.pop("createdAt"))
            self.assertTrue(second.pop("createdAt"))
            self.assertEqual(first, second)
            self.assertEqual(first["format"], "yyhcal.studypack")
            self.assertEqual(first["version"], 1)
            self.assertEqual(first["title"], "가짜 자료")
            docs = first["documents"]
            self.assertEqual([d["id"] for d in docs], [
                "guide/01-안내", "part1/02-표", "part2/03-나무",
                "part1/10-별", "part2/11-돌",
            ])
            self.assertEqual([d["section"] for d in docs], ["안내", "상편", "하편", "상편", "하편"])
            self.assertEqual([d["order"] for d in docs], list(range(1, 6)))
            self.assertIn("<script>", docs[1]["markdown"])
            result = self.run_tool(FIXTURE, plain, "--gzip", "--section", "part1/*=안내")
            self.assertEqual(result.returncode, 0, result.stderr)
            override = json.loads(gzip.decompress(plain.read_bytes()))
            self.assertEqual(override["documents"][1]["section"], "안내")

    def test_invalid_folders_and_encoding(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            output = folder / "output.json"
            for source in (folder, folder / "missing"):
                result = self.run_tool(source, output)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("오류", result.stderr)
                self.assertFalse(output.exists())
            (folder / "01-bad.md").write_bytes(b"\xff")
            result = self.run_tool(folder, output)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(output.exists())
