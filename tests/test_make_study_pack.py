import base64
import gzip
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/study_pack"
IMAGE_FIXTURE = ROOT / "tests/fixtures/study_pack_images"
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
            self.assertNotIn("assets", first)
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

    def test_image_assets(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output.json"
            result = self.run_tool(IMAGE_FIXTURE, output)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("그림 2개", result.stdout)
            pack = json.loads(output.read_bytes())
            self.assertEqual(set(pack["assets"]), {"images/circle.svg", "images/dot.png"})
            for key, mime in [("images/circle.svg", "svg+xml"), ("images/dot.png", "png")]:
                prefix, data = pack["assets"][key].split(",", 1)
                self.assertEqual(prefix, f"data:image/{mime};base64")
                self.assertEqual(base64.b64decode(data, validate=True), (IMAGE_FIXTURE / key).read_bytes())
            for doc in pack["documents"]:
                self.assertEqual(doc["markdown"], (IMAGE_FIXTURE / (doc["id"] + ".md")).read_text())
            self.assertEqual(sum("circle.svg" in doc["markdown"] for doc in pack["documents"]), 2)

    def test_image_paths_and_external_links(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "pack"
            folder.mkdir()
            nested = folder / "part1"
            nested.mkdir()
            png = (IMAGE_FIXTURE / "images/dot.png").read_bytes()
            outside = root / "밖.png"
            outside.write_bytes(png)
            (nested / "outside.png").symlink_to(outside)
            (nested / "bad.png").write_bytes(b"not PNG")
            (nested / "bad.bmp").write_bytes(png)
            (nested / "dot.png").write_bytes(png)
            doc = nested / "01.md"
            output = root / "output.json"
            root_doc = folder / "01.md"
            root_doc.write_text("![그림](../밖.png)", encoding="utf-8")
            result = self.run_tool(folder, output)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("오류:", result.stderr)
            self.assertFalse(output.exists())
            root_doc.unlink()
            for link in ("../../밖.png", str(outside), "outside.png", "missing.png", "bad.bmp", "bad.png"):
                with self.subTest(link=link):
                    doc.write_text(f"![그림]({link})", encoding="utf-8")
                    result = self.run_tool(folder, output)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn("오류:", result.stderr)
                    self.assertFalse(output.exists())
            for link in ("https://example.invalid/x.png", "http://example.invalid/x.png", "//example.invalid/x.png", "data:image/png;base64,abc"):
                with self.subTest(link=link):
                    doc.write_text(f"![그림](./dot.png)\n![바깥]({link})", encoding="utf-8")
                    result = self.run_tool(folder, output)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("묶지 않은 바깥 그림 1개", result.stdout)
                    self.assertEqual(set(json.loads(output.read_bytes())["assets"]), {"part1/dot.png"})
            doc.write_text("![바깥](https://example.invalid/x.png)", encoding="utf-8")
            result = self.run_tool(folder, output)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("묶지 않은 바깥 그림 1개", result.stdout)
            self.assertNotIn("assets", json.loads(output.read_bytes()))
