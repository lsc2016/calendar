"""Calendar page structure, unchanged calculations, and browser flows."""
import os
import base64
import gzip
import json
import sys
import tempfile
import re
import subprocess
import unittest
from html.parser import HTMLParser
from pathlib import Path

PAGE = Path(__file__).resolve().parents[1] / "index.html"
SOURCE = PAGE.read_text(encoding="utf-8")

try:
    from playwright.sync_api import sync_playwright, expect
except ImportError:
    sync_playwright = None


class Structure(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.parents = {}
        self.tabs = []
        self.tab_labels = []
        self.in_tab = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        name = attrs.get("id") or attrs.get("class")
        if name:
            self.parents[name] = [entry[1] for entry in self.stack]
        if attrs.get("role") == "tab":
            self.tabs.append(name)
            self.in_tab = True
        if tag not in {"area", "base", "br", "col", "embed", "hr", "img", "input",
                       "link", "meta", "param", "source", "track", "wbr"}:
            self.stack.append((tag, name))

    def handle_data(self, data):
        if self.in_tab:
            self.tab_labels.append(data)

    def handle_endtag(self, tag):
        if tag == "button":
            self.in_tab = False
        for index in range(len(self.stack)-1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break


class StaticTests(unittest.TestCase):
    def test_structure(self):
        parser = Structure()
        parser.feed(SOURCE)
        self.assertEqual(parser.tabs, ["tab-cal", "tab-organs", "tab-methods"])
        self.assertEqual(parser.tab_labels, ["달력 · 수련", "장기 · 오행표", "수련방법"])
        for panel, nodes in {
            "panel-cal": ["day", "cal", "grid", "terms", "plan"],
            "panel-organs": ["b3", "stage", "keytbl"],
            "panel-methods": ["methodsList"],
        }.items():
            self.assertIn(panel, parser.parents)
            for node in nodes:
                self.assertIn(panel, parser.parents[node])
        for label in ["음양오행 달력", "← 뒤로", "탭·수련 계획", "오늘로",
                      "yyhcal.plans.v1", "yyhcal.tabsMode"]:
            self.assertIn(label, SOURCE)

    def test_repository_has_no_private_packs(self):
        files = subprocess.check_output(["git", "ls-files", "-z"], cwd=PAGE.parent).decode().split("\0")
        for name in files:
            if not name.startswith("tests/fixtures/"):
                self.assertFalse(name.endswith(".json.gz") or "studypack" in name.lower(), name)
                self.assertNotIn(Path(name).suffix.lower(), {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"}, name)
            if name.endswith(".md"):
                self.assertTrue(name in ("CLAUDE.md", "진행.md") or
                                name.startswith(("docs/", "tests/fixtures/study_pack/", "tests/fixtures/study_pack_images/")), name)

    def test_preserved_calculations_and_assets(self):
        old = subprocess.check_output(
            ["git", "show", "72035f3:index.html"], cwd=PAGE.parent
        ).decode("utf-8")
        for name in ["dayIdx", "yearIdx", "monthGZ", "lunar", "sunLon",
                     "moonLon", "moonPhase", "termOn"]:
            pattern = r"^function " + name + r"\([^\n]*?\{(?:[^\n]*\}[^\S\n]*$|.*?^\})"
            with self.subTest(function=name):
                before = re.search(pattern, old, re.M | re.S)
                after = re.search(pattern, SOURCE, re.M | re.S)
                self.assertIsNotNone(before)
                self.assertIsNotNone(after)
                self.assertEqual(before.group(), after.group())
        # Compare the entire bundled library and model block without printing it.
        block = lambda source: source[source.index("<script>/**"):source.index("const STEM")]
        self.assertEqual(block(old) == block(SOURCE), True)


@unittest.skipUnless(sync_playwright, "Python Playwright가 설치되지 않아 브라우저 동작 시험 못 함")
class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.addClassCleanup(cls.playwright.stop)
        options = {"args": ["--enable-unsafe-swiftshader"]}
        if os.environ.get("CALENDAR_CHROMIUM"):
            options["executable_path"] = os.environ["CALENDAR_CHROMIUM"]
        cls.browser = cls.playwright.chromium.launch(**options)
        cls.addClassCleanup(cls.browser.close)

    def flow(self, width, height):
        context = self.browser.new_context(viewport={"width": width, "height": height})
        self.addCleanup(context.close)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("https://fonts.googleapis.com/**", lambda route: route.abort())
        url = PAGE.as_uri()
        page.goto(url)
        home = page.locator("#appHome")
        cal = page.locator("#panel-cal")
        organs = page.locator("#panel-organs")
        methods = page.locator("#panel-methods")
        self.assert_home_visible(page)
        expect(cal).to_be_visible()
        expect(cal.locator(".gz")).to_be_visible()
        expect(cal.locator(".moon")).to_be_visible()
        expect(cal.locator("#terms")).not_to_be_empty()
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        self.assert_calendar_layout(page, wide=width >= 768)
        if width >= 768:
            expect(page.locator("#wideView")).to_be_checked()
        else:
            expect(page.locator("#wideView")).to_be_hidden()
        page.locator("#tab-organs").click()
        expect(page).to_have_url(url+"#organs")
        expect(organs).to_be_visible()
        self.assert_home_visible(page)
        page.wait_for_function("""() => {
            const msg=document.getElementById('b3msg');
            return msg ? msg.textContent.includes('열 수 없어요') :
                document.getElementById('cv').width > 0 &&
                document.getElementById('cv').getBoundingClientRect().width > 0;
        }""")
        expect(organs.locator("summary")).to_have_text("천간 오행표")
        organs.locator("summary").click()
        expect(organs.locator("#keytbl")).to_be_visible()
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        page.locator("#tab-methods").click()
        expect(page).to_have_url(url+"#methods")
        expect(methods).to_be_visible()
        self.assert_home_visible(page)
        expect(methods.locator("#methodsList")).not_to_be_empty()
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        page.go_back()
        expect(organs).to_be_visible()
        organs.get_by_text("← 뒤로").click()
        expect(cal).to_be_visible()
        cell = page.locator(".cell[data-d='1']")
        page.locator(".cell[data-d]:not(.today)").first.click()
        page.get_by_role("button", name="오늘로").click()
        expect(page.locator(".cell.today")).to_have_class(re.compile(r"\bsel\b"))
        cell.click()
        expect(page.locator("#planTitle")).to_contain_text("1일 수련 계획")
        add = page.locator("#planAdd")
        add.get_by_label("제목").fill("시험")
        add.get_by_label("시간").fill("06:00")
        add.get_by_label("메모").fill("메모")
        add.get_by_text("더하기").click()
        expect(cell.locator(".plan-marker")).to_have_text("●")
        row = page.locator(".plan-item")
        row.get_by_role("checkbox").check()
        expect(cell.locator(".plan-marker")).to_have_text("✓")
        row.locator(".plan-text").click()
        row.get_by_label("제목").fill("수정한 시험")
        row.get_by_text("저장", exact=True).click()
        page.reload()
        cell.click()
        expect(row.locator(".plan-text")).to_contain_text("수정한 시험")
        expect(row.get_by_role("checkbox")).to_be_checked()
        expect(cell.locator(".plan-marker")).to_have_text("✓")
        mode = page.locator("#tabsMode")
        mode.uncheck()
        expect(page.locator("#tabs")).to_be_hidden()
        expect(page.locator("#plan")).to_be_hidden()
        expect(cell.locator(".plan-marker")).to_have_count(0)
        for node in ["#day", "#b3", ".cal", "details.key"]:
            expect(page.locator(node)).to_be_visible()
        self.assertEqual(cal.evaluate(
            "el => Array.from(el.children).filter(x=>!x.hidden).map(x=>x.id||x.className)"
        ), ["day", "b3", "cal", "key"])
        page.reload()
        expect(mode).not_to_be_checked()
        page.goto(url+"#organs")
        expect(cal).to_be_visible()
        expect(page.locator("#tabs")).to_be_hidden()
        mode.check()
        page.locator("#tab-cal").click()
        cell.click()
        expect(row.locator(".plan-text")).to_contain_text("수정한 시험")
        page.once("dialog", lambda dialog: dialog.accept())
        row.get_by_text("지우기").click()
        expect(cell.locator(".plan-marker")).to_have_count(0)
        page.reload()
        cell.click()
        expect(row).to_have_count(0)
        self.methods_flow(page, cell)
        page.locator("#tab-methods").click()
        home.click()
        expect(cal).to_be_visible()
        expect(page).to_have_url(url)
        expect(page.locator(".cell.today")).to_have_class(re.compile(r"\bsel\b"))
        self.assertEqual(errors, [])
        # A fresh direct link has no previous in-app tab.
        direct = context.new_page()
        direct.goto(url+"#methods")
        expect(direct.locator("#panel-methods")).to_be_visible()
        direct.locator("#panel-methods .tab-back").click()
        expect(direct.locator("#panel-cal")).to_be_visible()
        expect(direct).to_have_url(url)
        direct.close()
        direct = context.new_page()
        direct.goto(url+"#organs")
        expect(direct.locator("#panel-organs")).to_be_visible()
        direct.wait_for_function("""() => {
            const msg=document.getElementById('b3msg');
            return msg ? msg.textContent.includes('열 수 없어요') :
                document.getElementById('cv').width > 0;
        }""")
        direct.locator("#appHome").click()
        expect(direct.locator("#panel-cal")).to_be_visible()
        expect(direct).to_have_url(url)
        direct.close()

    def assert_home_visible(self, page):
        home = page.locator("#appHome")
        expect(home).to_be_visible()
        box = home.bounding_box()
        self.assertGreaterEqual(box["y"], 0)
        self.assertLess(box["y"], 50)
        self.assertLess(box["x"] + box["width"], page.viewport_size["width"])
        self.assertEqual(box["x"], page.locator(".app-head").bounding_box()["x"])

    def assert_calendar_layout(self, page, wide):
        wrap = page.locator(".wrap").bounding_box()
        day = page.locator("#day").bounding_box()
        cal = page.locator(".cal").bounding_box()
        plan = page.locator("#plan").bounding_box()
        self.assertGreaterEqual(cal["y"], day["y"] + day["height"])
        if wide:
            self.assertGreater(wrap["width"], 520)
            self.assertGreaterEqual(plan["x"], cal["x"] + cal["width"] - 0.1)
            self.assertLess(max(plan["y"], cal["y"]),
                            min(plan["y"] + plan["height"], cal["y"] + cal["height"]))
        else:
            self.assertLessEqual(wrap["width"], 520)
            self.assertGreaterEqual(plan["y"], cal["y"] + cal["height"])
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        self.assertTrue(page.locator("#grid").evaluate(
            "el => getComputedStyle(el).gridTemplateColumns.split(' ').length === 7 && el.scrollWidth <= el.clientWidth"))
        self.assertTrue(page.locator("#plan").evaluate("""el =>
            Array.from(el.querySelectorAll('input, select, textarea')).every(field => {
                const a = field.getBoundingClientRect(), b = el.getBoundingClientRect();
                return a.left >= b.left && a.right <= b.right;
            })"""))

    def assert_canvas(self, page):
        page.wait_for_function("""() => {
            const stage = document.getElementById('stage'), cv = document.getElementById('cv');
            return B3.ready && stage.clientWidth > 0 &&
                Math.abs(cv.width / cv.height - stage.clientWidth / stage.clientHeight) < 0.01 &&
                Math.abs(B3.C.aspect - stage.clientWidth / stage.clientHeight) < 0.001 &&
                cv.clientWidth === stage.clientWidth && cv.clientHeight === stage.clientHeight;
        }""")

    def test_wide_toggle_and_combined(self):
        context = self.browser.new_context(viewport={"width": 1024, "height": 768})
        self.addCleanup(context.close)
        page = context.new_page()
        page.route("https://fonts.googleapis.com/**", lambda route: route.abort())
        page.goto(PAGE.as_uri())
        toggle = page.locator("#wideView")
        self.assertGreaterEqual(page.locator(".wrap").bounding_box()["width"], 900)
        self.assert_calendar_layout(page, True)
        toggle.uncheck()
        self.assert_calendar_layout(page, False)
        self.assertEqual(page.evaluate("localStorage.getItem('yyhcal.wideView')"), "off")
        page.reload()
        expect(toggle).not_to_be_checked()
        self.assert_calendar_layout(page, False)
        toggle.check()
        self.assert_calendar_layout(page, True)
        page.locator("#tab-organs").click()
        self.assert_canvas(page)
        page.locator("details.key summary").click()
        self.assertTrue(page.locator(".tbl").evaluate("el => el.scrollWidth <= el.clientWidth"))
        toggle.uncheck()
        self.assert_canvas(page)
        toggle.check()
        self.assert_canvas(page)
        page.set_viewport_size({"width": 768, "height": 1024})
        self.assert_canvas(page)
        page.set_viewport_size({"width": 1024, "height": 768})
        self.assert_canvas(page)
        page.locator("#tabsMode").uncheck()
        for selector in ["#day", ".cal", "#b3", "details.key"]:
            expect(page.locator(selector)).to_be_visible()
        boxes = [page.locator(selector).bounding_box()
                 for selector in ["#day", ".cal", "#b3", "details.key"]]
        for i, a in enumerate(boxes):
            for b in boxes[i+1:]:
                self.assertTrue(a["x"] + a["width"] <= b["x"] + 0.1 or
                                b["x"] + b["width"] <= a["x"] + 0.1 or
                                a["y"] + a["height"] <= b["y"] + 0.1 or
                                b["y"] + b["height"] <= a["y"] + 0.1)
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        self.assert_canvas(page)
        page.set_viewport_size({"width": 768, "height": 1024})
        self.assert_canvas(page)
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        self.assertTrue(page.locator(".tbl").evaluate("el => el.scrollWidth <= el.clientWidth"))
        toggle.uncheck()
        self.assertLessEqual(page.locator(".wrap").bounding_box()["width"], 520)
        self.assert_canvas(page)

    def methods_flow(self, page, cell):
        page.locator("#tab-methods").click()
        methods = page.locator("#panel-methods")
        page.locator("#planPickerEnabled").uncheck()
        cards = methods.locator(".method-card")
        first = methods.locator(".method-part[data-part='1']")
        second = methods.locator(".method-part[data-part='2']")
        expect(first.locator("h3")).to_have_text("① 기초 · 실전 공법")
        expect(second.locator("h3")).to_contain_text("② 본수련")
        self.assertEqual(
            [int(text.split("장")[0]) for text in first.locator("h4").all_text_contents()],
            [2, 3, 4, 5, 6, 7, 8, 9, 11],
        )
        self.assertEqual(
            [int(text.split("단계")[0]) for text in second.locator("h4").all_text_contents()],
            [1, 2, 3, 4, 5],
        )
        expect(cards).to_have_count(35)
        self.assertEqual(
            second.locator("[data-method-id*='-m'] h5").all_text_contents(),
            ["1법 필배음양", "2법 취산수화", "3법 교구용호", "4법 소련단약",
             "5법 주후비금정", "6법 옥액환단", "7법 금액환단", "8법 조원연기",
             "9법 내관교환", "10법 초탈분형"],
        )
        search = methods.locator("#methodSearch")
        search.fill("금액")
        expect(cards).to_have_count(1)
        expect(cards.locator("h5")).to_have_text("7법 금액환단")
        search.fill("金液")
        expect(cards).to_have_count(1)
        search.fill("천강보")
        expect(cards.locator("h5")).to_have_text("천강칠성보")
        search.fill("없는 공법")
        expect(methods.locator("#methodsList")).to_have_text("찾는 공법이 없어요")
        search.fill("")
        methods.get_by_role("button", name="② 본수련").click()
        expect(first).to_have_count(0)
        expect(cards).to_have_count(15)
        methods.get_by_role("button", name="전체").click()
        methods.get_by_label("여단신공 보이기").uncheck()
        expect(first.locator("h4").filter(has_text="11장")).to_have_count(0)
        expect(cards).to_have_count(33)
        methods.get_by_label("기본 목록 보이기").uncheck()
        expect(cards).to_have_count(0)
        methods.get_by_label("여단신공 보이기").check()
        expect(cards).to_have_count(2)
        methods.get_by_label("기본 목록 보이기").check()
        card = cards.locator("h5").filter(has_text="필배음양").locator("..")
        expect(card.locator(".method-date")).to_contain_text("1일 계획에 넣어요")
        card.get_by_label("개인 메모").fill("시험")
        card.get_by_role("button", name="달력 계획에 추가").click()
        expect(card.locator(".method-feedback")).to_contain_text("1일 계획에 넣었어요")
        methods.locator(".tab-back").click()
        expect(page.locator("#panel-cal")).to_be_visible()
        expect(cell.locator(".plan-marker")).to_have_text("●")
        expect(page.locator(".plan-item")).to_contain_text("필배음양")
        page.reload()
        cell.click()
        expect(cell.locator(".plan-marker")).to_have_text("●")
        expect(page.locator(".plan-item")).to_contain_text("필배음양")
        add = page.locator("#planAdd")
        add.get_by_label("공법에서 고르기").select_option(label="천강칠성보")
        expect(add.get_by_label("제목")).to_have_value("천강칠성보")
        add.get_by_text("더하기").click()
        expect(page.locator(".plan-item")).to_have_count(2)
        expect(page.locator(".plan-item").nth(1)).to_contain_text("천강칠성보")
        stored = page.evaluate("""() => JSON.parse(localStorage.getItem('yyhcal.plans.v1'))""")
        self.assertEqual(
            [item["methodId"] for items in stored.values() for item in items],
            ["p2-s2-m1", "p1-ch3-seven-stars"],
        )
        row = page.locator(".plan-item").nth(1)
        row.locator(".plan-text").click()
        row.get_by_label("메모").fill("시험")
        row.get_by_text("저장", exact=True).click()
        stored = page.evaluate("""() => JSON.parse(localStorage.getItem('yyhcal.plans.v1'))""")
        self.assertEqual(next(iter(stored.values()))[1]["methodId"], "p1-ch3-seven-stars")
        page.locator("#tab-methods").click()
        expect(card.get_by_label("개인 메모")).to_have_value("시험")
        page.reload()
        expect(card.get_by_label("개인 메모")).to_have_value("시험")
        methods.locator(".tab-back").click()
        expect(page.locator("#panel-cal")).to_be_visible()

    def test_storage_unavailable(self):
        context = self.browser.new_context()
        self.addCleanup(context.close)
        page = context.new_page()
        page.add_init_script("""Object.defineProperty(window, 'localStorage', {
            get() { throw new Error('storage disabled'); }
        });""")
        page.goto(PAGE.as_uri())
        expect(page.locator("#planWarning")).to_be_visible()
        expect(page.locator("#modeWarning")).to_be_visible()
        page.set_viewport_size({"width": 1024, "height": 768})
        expect(page.locator("#wideWarning")).to_contain_text("저장되지 않아요")
        page.locator("#wideView").uncheck()
        self.assert_calendar_layout(page, False)
        page.locator("#wideView").check()
        self.assert_calendar_layout(page, True)
        page.locator("#planAdd").get_by_label("제목").fill("시험")
        page.locator("#planAdd").get_by_text("더하기").click()
        expect(page.locator(".plan-item")).to_contain_text("시험")
        expect(page.locator("#planWarning")).to_be_visible()
        page.locator("#tab-methods").click()
        expect(page.locator("#methodWarning")).to_be_visible()
        page.locator("#planPickerEnabled").uncheck()
        expect(page.locator("#planPickerWarning")).to_be_visible()
        card = page.locator(".method-card").first
        card.get_by_label("개인 메모").fill("시험")
        expect(page.locator("#methodWarning")).to_be_visible()
        card.get_by_role("button", name="달력 계획에 추가").click()
        expect(card.locator(".method-feedback")).to_contain_text("저장되지 않아요")
        expect(page.locator("#packImport")).to_be_enabled()
        page.locator("#packFile").set_input_files({
            "name": "fake.json", "mimeType": "application/json", "buffer": self.make_pack(),
        })
        expect(page.locator("#packToc")).to_be_visible()
        page.locator("#packLegacy").check()
        expect(page.locator("#packSettingsWarning")).to_contain_text("저장되지 않아요")
        page.locator("#packLegacy").uncheck()
        star = page.locator(".pack-entry").filter(has=page.get_by_role("button", name="별 관찰", exact=True))
        star.locator(".pack-expand").click()
        star.get_by_role("button", name="별 관찰 · 반짝모래 관찰 달력 계획에 추가").click()
        expect(star.locator(".pack-subheading [role=status]").first).to_contain_text("저장되지 않아요")

    def make_pack(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "fake.json"
            subprocess.run([sys.executable, str(PAGE.parent / "tools/make_study_pack.py"),
                            str(PAGE.parent / "tests/fixtures/study_pack"),
                            "-o", str(output), "--title", "가짜 자료팩"], check=True, capture_output=True)
            return output.read_bytes()

    def study_pack_flow(self, width, height):
        context = self.browser.new_context(viewport={"width": width, "height": height})
        self.addCleanup(context.close)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("https://fonts.googleapis.com/**", lambda route: route.abort())
        url = PAGE.as_uri()
        page.goto(url)
        page.locator("#tab-methods").click()
        expect(page.locator("#packImport")).to_be_enabled()
        page.locator("#planPickerEnabled").uncheck()
        expect(page.locator("#packLegacy")).to_be_hidden()
        expect(page.locator(".method-card:visible")).to_have_count(35)
        data = self.make_pack()
        picker = page.locator("#packFile")
        def upload(name, buffer):
            picker.set_input_files({"name": name, "mimeType": "application/octet-stream", "buffer": buffer})
        upload("fake.json", data)
        info = page.locator("#packInfo")
        expect(info).to_contain_text("가짜 자료팩 · 문서 5개")
        expect(info).to_contain_text("바이트 · 불러온 시각")
        expect(page).to_have_url(url+"#methods/pack")
        expect(page.locator("#packToc")).to_be_visible()
        expect(page.locator("#methodSection")).to_be_hidden()
        legacy = page.locator("#packLegacy")
        expect(legacy).not_to_be_checked()
        legacy.check()
        expect(page.locator(".method-card:visible")).to_have_count(35)
        page.reload()
        expect(legacy).to_be_checked()
        expect(page.locator(".method-card:visible")).to_have_count(35)
        self.assertEqual(page.evaluate("localStorage.getItem('yyhcal.packLegacy.v1')"), "on")
        legacy.uncheck()
        expect(page.locator("#methodSection")).to_be_hidden()
        self.assertEqual(page.evaluate("localStorage.getItem('yyhcal.packLegacy.v1')"), "off")
        page.reload()
        expect(info).to_contain_text("가짜 자료팩 · 문서 5개")
        expect(page.locator("#packList h3")).to_have_text(["안내", "상편", "하편"])
        upload("invalid.json", b'{"format":"wrong"}')
        expect(page.locator("#packError")).to_contain_text("형식 이름")
        expect(info).to_contain_text("가짜 자료팩")
        replacement = json.loads(data)
        replacement["title"] = "가짜 압축 자료팩"
        compressed = gzip.compress(json.dumps(replacement, ensure_ascii=False).encode())
        page.once("dialog", lambda dialog: dialog.dismiss())
        upload("renamed", compressed)
        expect(page.locator("#packImport")).to_be_enabled()
        expect(info).to_contain_text("가짜 자료팩 · 문서 5개")
        page.once("dialog", lambda dialog: dialog.accept())
        upload("renamed", compressed)
        expect(info).to_contain_text("가짜 압축 자료팩 · 문서 5개")
        expect(info).to_contain_text(f"{len(compressed):,} 바이트")
        expect(page.locator("#packImport")).to_be_enabled()
        page.reload()
        expect(info).to_contain_text("가짜 압축 자료팩")
        search = page.locator("#packSearch")
        search.fill("구름 관찰")
        expect(page.locator("#packList .pack-link")).to_have_count(1)
        search.fill("별빛검색어")
        expect(page.locator(".pack-snippet")).to_contain_text("별빛검색어")
        search.fill("없는 문장")
        expect(page.locator("#packList")).to_have_text("찾는 내용이 없어요")
        search.fill("")
        star = page.locator(".pack-entry").filter(has=page.get_by_role("button", name="별 관찰", exact=True))
        expand = star.locator(".pack-expand")
        headings = star.locator(".pack-heading-link")
        expect(headings.first).to_be_hidden()
        expand.click()
        expect(headings).to_have_text(["반짝모래 관찰", "보랏빛솜별 기록", "종이은하 산책"])
        expect(headings.nth(1)).to_be_visible()
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        self.assert_home_visible(page)
        expand.click()
        expect(headings.first).to_be_hidden()
        expand.click()
        headings.nth(1).click()
        expect(page).to_have_url(re.compile(r"#methods/pack/part1%2F10-"))
        target = page.locator("#pack-heading-1")
        expect(target).to_contain_text("보랏빛솜별 기록")
        page.wait_for_function("""() => {
            const rect = document.querySelector('#pack-heading-1').getBoundingClientRect();
            return rect.top >= document.querySelector('.app-head').getBoundingClientRect().bottom
                   && rect.bottom <= innerHeight;
        }""")
        self.assert_home_visible(page)
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        expect(page.locator("#packBody h2 .pack-heading-add, #packBody h3 .pack-heading-add")).to_have_count(3)
        target.locator(".pack-heading-add").click()
        expect(target.locator("[role=status]")).to_contain_text("계획에 넣었어요")
        page.locator("#panel-methods .tab-back").click()
        expect(page).to_have_url(url+"#methods/pack")
        expand.click()
        headings.first.click()
        expect(page).to_have_url(re.compile(r"#methods/pack/part1%2F10-"))
        page.go_back()
        expect(page).to_have_url(url+"#methods/pack")
        star.get_by_role("button", name="별 관찰 달력 계획에 추가", exact=True).click()
        expect(star.locator(":scope > [role=status]")).to_contain_text("계획에 넣었어요")
        expand.click()
        star.get_by_role("button", name="별 관찰 · 반짝모래 관찰 달력 계획에 추가").click()
        page.locator("#appHome").click()
        expect(page).to_have_url(url)
        expect(page.locator("#planList .plan-text")).to_have_text([
            "별 관찰 · 보랏빛솜별 기록", "별 관찰", "별 관찰 · 반짝모래 관찰"])
        marker = page.locator(".cell.sel .plan-marker")
        expect(marker).to_have_text("●")
        page.locator("#planList .plan-text").last.click()
        page.locator("#planList form").get_by_label("메모").fill("가짜 계획 메모")
        page.locator("#planList form").get_by_text("저장", exact=True).click()
        stored = page.evaluate("JSON.parse(localStorage.getItem('yyhcal.plans.v1'))")
        items = next(iter(stored.values()))
        self.assertEqual([item["packDocId"] for item in items], ["part1/10-별"]*3)
        self.assertEqual([item.get("packHeading") for item in items], ["보랏빛솜별 기록", None, "반짝모래 관찰"])
        self.assertEqual(items[2]["memo"], "가짜 계획 메모")
        page.reload()
        expect(page.locator("#planList .plan-item")).to_have_count(3)
        for checkbox in page.locator("#planList input[type=checkbox]").all():
            checkbox.check()
        expect(marker).to_have_text("✓")
        page.locator("#tab-methods").click()
        page.locator("#packList").get_by_role("button", name="구름 관찰", exact=True).click()
        expect(page).to_have_url(re.compile(r"#methods/pack/part1%2F"))
        reader = page.locator("#packReader")
        expect(reader).to_be_visible()
        self.assert_home_visible(page)
        expect(reader.locator("table")).to_have_count(5)
        expect(reader.locator("script, img")).to_have_count(0)
        expect(reader.locator("#packBody")).to_contain_text("<script>")
        expect(reader.locator("#packBody")).to_contain_text("<img src=x onerror=")
        self.assertFalse(page.evaluate("Boolean(window.packAttack)"))
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        tables = reader.locator(".pack-table").evaluate_all("""wrappers => wrappers.map(wrapper => {
            const table = wrapper.querySelector('table');
            const headers = Array.from(table.querySelectorAll('th'), th => th.getBoundingClientRect());
            const original = table.querySelector('td');
            const style = getComputedStyle(original);
            return {kind: table.dataset.kind, cols: Number(table.dataset.cols),
                width: table.getBoundingClientRect().width, available: wrapper.clientWidth,
                overflow: wrapper.scrollWidth > wrapper.clientWidth,
                widths: headers.map(rect => rect.width), lefts: headers.map(rect => rect.left),
                height: original.getBoundingClientRect().height, lineHeight: parseFloat(style.lineHeight),
                fontSize: parseFloat(style.fontSize), layout: getComputedStyle(table).tableLayout,
                align: style.verticalAlign, wordBreak: style.wordBreak, wrap: style.overflowWrap};
        })""")
        self.assertEqual([(t['kind'], t['cols']) for t in tables],
                         [('study', 5), ('study', 4), ('study', 4), ('vocab', 5), ('plain', 2)])
        numbered, short, long, vocab, plain = tables
        for table in tables:
            self.assertEqual((table['layout'], table['align'], table['wordBreak'], table['wrap']),
                             ('fixed', 'top', 'keep-all', 'anywhere'))
        self.assertLessEqual(short['height'], 2 * short['lineHeight'])
        for table in (short, long):
            self.assertGreaterEqual(table['widths'][0], .20 * table['width'])
            for actual, ratio in zip(table['widths'], (.22, .24, .22, .32)):
                self.assertAlmostEqual(actual / table['width'], ratio, delta=.01)
            self.assertEqual(table['overflow'], width < 768)
            if width >= 768:
                self.assertAlmostEqual(table['width'], table['available'], delta=1)
        for a, b in zip(short['lefts'], long['lefts']):
            self.assertAlmostEqual(a, b, delta=1)
        self.assertAlmostEqual(numbered['widths'][0], 4 * numbered['fontSize'], delta=1)
        remaining = sum(numbered['widths'][1:])
        for actual, ratio in zip(numbered['widths'][1:], (.22, .24, .22, .32)):
            self.assertAlmostEqual(actual / remaining, ratio, delta=.01)
        self.assertEqual(vocab['widths'][-1], max(vocab['widths']))
        self.assertGreater(vocab['widths'][-1], max(vocab['widths'][:4]))
        self.assertAlmostEqual(*plain['widths'], delta=1)
        for actual in plain['widths']:
            self.assertGreaterEqual(actual, 9 * plain['fontSize'] - 1)
        if width < 768:
            wrapper = reader.locator('.pack-table').nth(1)
            self.assertGreater(wrapper.evaluate('el => {el.scrollLeft = 100; return el.scrollLeft}'), 0)
            wrapper.evaluate('el => el.scrollLeft = 0')
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        size = reader.locator("#packBody").evaluate("el => parseFloat(getComputedStyle(el).fontSize)")
        page.locator("#packLarger").click()
        self.assertEqual(reader.locator("#packBody").evaluate("el => parseFloat(getComputedStyle(el).fontSize)"), size+1)
        page.evaluate("window.scrollTo(0, 800)")
        page.wait_for_function("JSON.parse(localStorage.getItem('yyhcal.packRead.v1')).positions['part1/02-표'] >= 790")
        address = page.url
        page.reload()
        expect(page).to_have_url(address)
        expect(reader).to_be_visible()
        page.wait_for_function("scrollY >= 790")
        self.assert_home_visible(page)
        self.assertEqual(reader.locator("#packBody").evaluate("el => parseFloat(getComputedStyle(el).fontSize)"), size+1)
        page.locator("#panel-methods .tab-back").click()
        expect(page).to_have_url(url+"#methods/pack")
        page.locator("#packResume").click()
        expect(page).to_have_url(address)
        page.go_back()
        expect(page).to_have_url(url+"#methods/pack")
        page.locator("#packResume").click()
        page.locator("#packNext").click()
        expect(page.locator("#packTitle")).to_have_text("별 관찰")
        page.locator("#packPrev").click()
        expect(page.locator("#packTitle")).to_have_text("구름 관찰")
        page.locator("#packAdd").click()
        expect(page.locator("#packFeedback")).to_contain_text("계획에 넣었어요")
        page.locator("#appHome").click()
        expect(page).to_have_url(url)
        expect(page.locator("#planList")).to_contain_text("구름 관찰")
        stored = page.evaluate("JSON.parse(localStorage.getItem('yyhcal.plans.v1'))")
        self.assertEqual(next(iter(stored.values()))[-1]["packDocId"], "part1/02-표")
        page.reload()
        expect(page.locator("#planList")).to_contain_text("구름 관찰")
        page.locator("#tab-methods").click()
        expect(page).to_have_url(url+"#methods/pack")
        page.locator("#appHome").click()
        expect(page).to_have_url(url)
        page.locator("#tab-methods").click()
        page.locator("#panel-methods .tab-back").click()
        expect(page).to_have_url(url)
        page.locator("#tab-methods").click()
        page.go_back()
        expect(page).to_have_url(url)
        other_day = page.locator(".cell[data-d]:not(.today)").first
        other_day.click()
        selected_key = page.evaluate("dateKey(sel)")
        page.locator("#tab-methods").click()
        star.get_by_role("button", name="별 관찰 달력 계획에 추가", exact=True).click()
        expect(star.locator(":scope > [role=status]")).to_contain_text("계획에 넣었어요")
        page.locator("#tab-cal").click()
        expect(other_day.locator(".plan-marker")).to_have_text("●")
        expect(page.locator("#planList .plan-text")).to_have_text(["별 관찰"])
        self.assertEqual(page.evaluate("JSON.parse(localStorage.getItem('yyhcal.plans.v1'))")[selected_key][0]["packDocId"], "part1/10-별")
        page.locator("#appHome").click()
        page.locator("#tab-methods").click()
        page.locator("#packEnabled").uncheck()
        expect(page.locator("#packToc")).to_be_hidden()
        expect(legacy).to_be_hidden()
        expect(page.locator("#methodSection")).to_be_visible()
        expect(page.locator(".method-card")).to_have_count(35)
        page.reload()
        expect(page.locator("#packEnabled")).not_to_be_checked()
        page.locator(".method-card").first.get_by_label("개인 메모").fill("가짜 메모")
        page.locator("#packEnabled").check()
        page.once("dialog", lambda dialog: dialog.dismiss())
        page.locator("#packClear").click()
        expect(info).to_contain_text("가짜 압축 자료팩")
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("#packClear").click()
        expect(info).to_contain_text("불러온 자료팩이 없어요")
        expect(legacy).to_be_hidden()
        expect(page.locator("#methodSection")).to_be_visible()
        page.reload()
        expect(info).to_contain_text("불러온 자료팩이 없어요")
        expect(page.locator(".method-card")).to_have_count(35)
        expect(page.locator(".method-card").first.get_by_label("개인 메모")).to_have_value("가짜 메모")
        page.locator("#appHome").click()
        expect(page.locator("#planList")).to_contain_text("구름 관찰")
        expect(page.locator("#planList .plan-body-link")).to_have_count(0)
        page.locator("#tabsMode").uncheck()
        page.goto(url+"#methods/pack/part1%2F02-%ED%91%9C")
        expect(page.locator("#panel-cal")).to_be_visible()
        expect(page.locator("#panel-methods")).to_be_hidden()
        self.assertEqual(errors, [])

    def test_pack_images(self):
        for width, height in ((390, 844), (768, 1024), (1024, 768)):
            with self.subTest(width=width), self.browser.new_context(viewport={"width": width, "height": height}) as context:
                page = context.new_page()
                requests = []
                page.on("request", lambda request: requests.append(request.url))
                page.route("https://fonts.googleapis.com/**", lambda route: route.abort())
                page.route("https://example.invalid/**", lambda route: route.abort())
                url = PAGE.as_uri()
                page.goto(url)
                page.locator("#tab-methods").click()
                expect(page.locator("#packImport")).to_be_enabled()
                with tempfile.TemporaryDirectory() as directory:
                    output = Path(directory) / "images.json"
                    subprocess.run([sys.executable, str(PAGE.parent / "tools/make_study_pack.py"),
                                    str(PAGE.parent / "tests/fixtures/study_pack_images"),
                                    "-o", str(output)], check=True, capture_output=True)
                    pack = json.loads(output.read_bytes())
                svg = pack["assets"]["images/circle.svg"]
                png = pack["assets"]["images/dot.png"]
                pack["assets"]["part1/images/circle.svg"] = svg
                pack["assets"]["part1/images/dot.png"] = png
                doc = pack["documents"][0]
                doc["id"] = "part1/01-원"
                doc["markdown"] = ('# 가짜 원 그리기\n\n' + '가짜 문장\n\n' * 30 +
                    '![원 <설명> & "인용"](./images/circle.svg)\n'
                    '![](images/dot.png)\n'
                    '![누락](images/missing.png)\n![바깥](https://example.invalid/x.png)\n'
                    '![상위](../images/dot.png)\n![절대](/images/dot.png)\n'
                    '문장 중간 ![그림](./images/circle.svg) 그대로\n\n' + '가짜 문장\n\n' * 60)
                picker = page.locator("#packFile")
                def upload(value):
                    picker.set_input_files({"name": "images.json", "mimeType": "application/json", "buffer": json.dumps(value).encode()})
                upload(pack)
                info = page.locator("#packInfo")
                expect(info).to_contain_text("문서 2개")
                original_info = info.inner_text()
                for invalid in ("javascript:alert(1)", "data:text/html;base64,abc", "https://example.invalid/x.png", [], None):
                    bad = dict(pack, assets={"x": invalid} if isinstance(invalid, str) else invalid)
                    upload(bad)
                    expect(page.locator("#packError")).to_contain_text("원인: 그림 자료가 틀려요")
                    expect(info).to_have_text(original_info)
                    expect(page.locator("#packImport")).to_be_enabled()
                page.get_by_role("button", name="가짜 원 그리기", exact=True).click()
                reader = page.locator("#packReader")
                images = reader.locator("figure img")
                expect(images).to_have_count(2)
                image = images.first
                expect(image).to_have_attribute("src", svg)
                expect(images.nth(1)).to_have_attribute("src", png)
                expect(reader.locator("figure").nth(1).locator("figcaption")).to_have_count(0)
                expect(reader.locator("figcaption")).to_have_text('원 <설명> & "인용"')
                expect(reader.locator(".pack-image-missing")).to_have_count(4)
                expect(reader.locator(".pack-image-missing").nth(1)).to_have_text("그림 없음: 바깥")
                expect(reader).to_contain_text("문장 중간 ![그림](./images/circle.svg) 그대로")
                self.assertFalse(any("example.invalid" in request for request in requests))
                image.scroll_into_view_if_needed()
                page.wait_for_function("document.querySelector('#packBody img').naturalWidth > 0")
                address = page.url
                dialog = page.locator("#packImageDialog")
                close = page.locator("#packImageClose")
                for action, dismiss in (("click", "button"), ("Enter", "Escape"), ("Space", "outside")):
                    image.focus()
                    position = page.evaluate("scrollY")
                    if action == "click":
                        image.click()
                    else:
                        image.press(action)
                    expect(dialog).to_be_visible()
                    expect(dialog.locator("img")).to_have_attribute("src", svg)
                    expect(dialog.locator("figcaption")).to_have_text('원 <설명> & "인용"')
                    expect(close).to_be_in_viewport()
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                    self.assertTrue(dialog.locator("img").evaluate("el => el.getBoundingClientRect().right <= innerWidth"))
                    page.mouse.wheel(0, 500)
                    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
                    self.assertEqual(page.evaluate("scrollY"), position)
                    if dismiss == "button":
                        close.click()
                    elif dismiss == "Escape":
                        page.keyboard.press("Escape")
                    else:
                        page.mouse.click(2, 2)
                    expect(dialog).to_be_hidden()
                    expect(image).to_be_focused()
                    expect(page).to_have_url(address)
                    self.assertEqual(page.evaluate("scrollY"), position)
                toggle = page.locator("#packImages")
                expect(toggle).to_be_checked()
                toggle.uncheck()
                expect(reader.locator("figure:visible")).to_have_count(0)
                expect(reader.locator(".pack-image-missing:visible")).to_have_count(0)
                page.reload()
                expect(toggle).not_to_be_checked()
                expect(image).to_be_hidden()
                toggle.check()
                expect(image).to_be_visible()
                expect(images.nth(1)).to_be_visible()
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                self.assert_home_visible(page)
                page.locator("#panel-methods .tab-back").click()
                expect(page).to_have_url(url+"#methods/pack")
                page.get_by_role("button", name="가짜 원 그리기", exact=True).click()
                page.go_back()
                expect(page).to_have_url(url+"#methods/pack")
                page.get_by_role("button", name="가짜 원 그리기", exact=True).click()
                page.locator("#appHome").click()
                expect(page).to_have_url(url)

    def test_pack_unsupported_gzip_and_invalid_version(self):
        context = self.browser.new_context()
        self.addCleanup(context.close)
        page = context.new_page()
        page.add_init_script("window.DecompressionStream = undefined")
        page.goto(PAGE.as_uri()+"#methods")
        data = self.make_pack()
        picker = page.locator("#packFile")
        expect(page.locator("#packImport")).to_be_enabled()
        picker.set_input_files({"name": "fake.json", "mimeType": "application/json", "buffer": data})
        expect(page.locator("#packInfo")).to_contain_text("가짜 자료팩")
        picker.set_input_files({"name": "renamed.json", "mimeType": "application/json", "buffer": gzip.compress(data)})
        expect(page.locator("#packError")).to_contain_text("이 기기는 .gz 를 풀 수 없어요")
        invalid = json.loads(data)
        invalid["version"] = 2
        picker.set_input_files({"name": "bad.json", "mimeType": "application/json", "buffer": json.dumps(invalid).encode()})
        expect(page.locator("#packError")).to_contain_text("판 번호")
        page.reload()
        expect(page.locator("#packInfo")).to_contain_text("가짜 자료팩")
        expect(page.locator("#packList .pack-link")).to_have_count(5)

    def test_pack_storage_unavailable(self):
        context = self.browser.new_context()
        self.addCleanup(context.close)
        page = context.new_page()
        page.add_init_script("""Object.defineProperty(window, 'indexedDB', {
            get() { throw new Error('storage disabled'); }
        });""")
        page.goto(PAGE.as_uri()+"#methods/pack")
        expect(page.locator("#packWarning")).to_contain_text("저장되지 않아요")
        expect(page.locator("#packImport")).to_be_enabled()
        page.locator("#packFile").set_input_files({
            "name": "test.json", "mimeType": "application/json", "buffer": self.make_pack(),
        })
        expect(page.locator("#packList .pack-link")).to_have_count(5)
        expect(page.locator("#packWarning")).to_contain_text("대체됨")
        page.reload()
        expect(page.locator("#packInfo")).to_have_text("불러온 자료팩이 없어요")

    def test_large_and_unusual_packs(self):
        with self.browser.new_context() as context:
            page = context.new_page()
            page.route("https://fonts.googleapis.com/**", lambda route: route.abort())
            page.goto(PAGE.as_uri()+"#methods")
            page.on("dialog", lambda dialog: dialog.accept())
            info = page.locator("#packInfo")
            picker = page.locator("#packFile")
            for size in (2_500_000, 5_000_000, 3_000_000):
                pack = json.loads(self.make_pack())
                pack["title"] = f"가짜 큰 자료팩 {size}"
                if size == 3_000_000:
                    svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><rect width="8" height="8"/><!--' + b"x" * (size * 3 // 4) + b'--></svg>'
                    doc = pack["documents"][0]
                    directory = doc["id"].rpartition("/")[0]
                    asset = (directory + "/" if directory else "") + "image.svg"
                    pack["assets"] = {asset: "data:image/svg+xml;base64," + base64.b64encode(svg).decode()}
                    doc["markdown"] += "\n![그림](image.svg)"
                else:
                    pack["documents"][0]["markdown"] += "\n" + ("가" * (size // 3))
                data = json.dumps(pack, ensure_ascii=False).encode()
                for name, buffer in (("large.json", data), ("large.json.gz", gzip.compress(data))):
                    with self.subTest(size=size, name=name):
                        expect(page.locator("#packImport")).to_be_enabled()
                        picker.set_input_files({"name": name, "mimeType": "application/octet-stream", "buffer": buffer})
                        expect(info).to_contain_text(f"{pack['title']} · 문서 5개 · {len(buffer):,} 바이트")
                        expect(page.locator("#packError")).to_be_hidden()
                        page.reload()
                        expect(info).to_contain_text(f"{pack['title']} · 문서 5개 · {len(buffer):,} 바이트")
                        if size == 3_000_000:
                            page.locator("#packList .pack-link").first.click()
                            expect(page.locator("#packBody figure img")).to_be_visible()
                            page.wait_for_function("document.querySelector('#packBody figure img').naturalWidth === 8")
                            page.locator("#panel-methods .tab-back").click()
            for name, buffer in (("renamed.json", gzip.compress(self.make_pack())),
                                 ("plain.json.gz", self.make_pack()),
                                 ("bom.json", b"\xef\xbb\xbf  " + self.make_pack() + b"  ")):
                expect(page.locator("#packImport")).to_be_enabled()
                picker.set_input_files({"name": name, "mimeType": "application/octet-stream", "buffer": buffer})
                expect(info).to_contain_text(f"가짜 자료팩 · 문서 5개 · {len(buffer):,} 바이트")
                expect(page.locator("#packError")).to_be_hidden()

    def test_import_diagnostics(self):
        with self.browser.new_context() as context:
            page = context.new_page()
            page.route("https://fonts.googleapis.com/**", lambda route: route.abort())
            page.goto(PAGE.as_uri()+"#methods")
            page.on("dialog", lambda dialog: dialog.accept())
            picker = page.locator("#packFile")
            error = page.locator("#packError")
            info = page.locator("#packInfo")
            def upload(name, data):
                expect(page.locator("#packImport")).to_be_enabled()
                picker.set_input_files({"name": name, "mimeType": "application/octet-stream", "buffer": data})
            upload("good.json", self.make_pack())
            expect(info).to_contain_text("가짜 자료팩")
            original = info.inner_text()
            for name, data, stage, prefix, cause in (
                ("empty.json", b"", "파일 읽기", "0바이트", "빈 파일이에요"),
                ("html.json", b"<!DOCTYPE html><html>secret body</html>", "JSON 해석", "HTML 문서", "원인:"),
                ("broken.json", b'{"title":', "JSON 해석", "JSON처럼 보임", "원인:"),
                ("broken.gz", b"\x1f\x8bgarbage", "압축 해제", "gzip 압축", "원인:"),
                ("invalid-utf8.json", b'{"title":"\xff"}', "JSON 해석", "JSON처럼 보임", "원인:"),
                ("too-large.gz", gzip.compress(b"x" * (30*1024*1024+1)), "압축 해제", "gzip 압축", "30MB 이하여야 해요"),
                ("bad.json", b'{"format":"wrong"}', "자료팩 형식 검사", "JSON처럼 보임", "자료팩 형식 이름이 틀려요"),
            ):
                with self.subTest(name=name):
                    upload(name, data)
                    expect(error).to_contain_text("불러오기 실패 — "+stage)
                    expect(error).to_contain_text(f"파일: {name} · {len(data):,} 바이트")
                    expect(error).to_contain_text("앞부분: "+prefix)
                    expect(error).to_contain_text(cause)
                    self.assertNotIn("secret body", error.inner_text())
                    expect(info).to_have_text(original)
            page.evaluate("""() => {
                const original=File.prototype.arrayBuffer;
                File.prototype.arrayBuffer=async function(){return (await original.call(this)).slice(0,3)};
            }""")
            upload("short.json", self.make_pack())
            expect(error).to_contain_text("파일이 덜 읽혔어요")
            expect(error).to_contain_text("불러오기 실패 — 파일 읽기")
            page.reload()
            expect(info).to_have_text(original)
            warnings = []
            page.on("console", lambda message: warnings.append(message.text) if message.type == "warning" else None)
            page.evaluate("""() => {
                File.prototype.arrayBuffer=async function(){throw new Error('arrayBuffer unavailable')};
                FileReader.prototype.readAsArrayBuffer=function(){throw new Error('FileReader unavailable')};
            }""")
            upload("fallback-error.json", self.make_pack())
            expect(error).to_contain_text("파일 읽기(대체 읽기)")
            expect(error).to_contain_text("FileReader unavailable")
            self.assertTrue(any("대체됨: FileReader" in warning for warning in warnings))
            expect(info).to_have_text(original)
            page.reload()
            expect(info).to_have_text(original)
            warnings.clear()
            page.evaluate("""() => {
                File.prototype.arrayBuffer=async function(){throw new Error('arrayBuffer unavailable')};
            }""")
            fallback_pack = json.loads(self.make_pack())
            fallback_pack["title"] = "대체 읽기 시험 자료팩"
            upload("fallback.json", json.dumps(fallback_pack).encode())
            expect(info).to_contain_text("대체 읽기 시험 자료팩")
            expect(error).to_be_hidden()
            self.assertTrue(any("대체됨: FileReader" in warning for warning in warnings))
            page.reload()
            expect(info).to_contain_text("대체 읽기 시험 자료팩")
            original = info.inner_text()
            page.evaluate("""() => {
                IDBObjectStore.prototype.put=function(){throw new DOMException('disk full','QuotaExceededError')};
            }""")
            upload("replacement.json", self.make_pack())
            expect(error).to_contain_text("불러오기 실패 — 브라우저 저장")
            expect(error).to_contain_text("QuotaExceededError")
            expect(error).to_contain_text("기존 자료팩을 유지합니다")
            expect(info).to_have_text(original)
            page.reload()
            expect(info).to_have_text(original)

    def test_plan_picker(self):
        with self.browser.new_context(viewport={"width":360,"height":640}) as context:
            page = context.new_page()
            page.route("https://fonts.googleapis.com/**", lambda route: route.abort())
            url = PAGE.as_uri()
            page.goto(url+"#methods")
            expect(page.locator("#packImport")).to_be_enabled()
            picker = page.locator("#planPicker")
            toggle = page.locator("#planPickerEnabled")
            expect(toggle).to_be_checked()
            legacy = page.locator(".method-add").first
            legacy.click()
            expect(picker).to_be_visible()
            add = page.locator("#planPickerAdd")
            grid = page.locator("#planPickGrid")
            month = page.evaluate("dateKey({...today(),d:1}).slice(0,7)")
            next_month = page.evaluate("dateKey(daysAfter({y:today().y,m:today().m+1,d:1},0)).slice(0,7)")

            def day(key):
                return grid.locator(f'button[data-date="{key}"]')

            def assert_empty_picker():
                expect(picker).to_be_visible()
                expect(picker.locator("#planQuickDates,#planStart,#planEnd,#planMemo")).to_have_count(0)
                expect(picker.locator(".plan-picker-grid span")).to_have_text(list("일월화수목금토"))
                expect(page.locator("#planPickMonth")).to_have_text(page.evaluate("`${sel.y}년 ${sel.m}월`"))
                expect(grid.locator("button").first).to_be_visible()
                expect(add).to_have_text("선택한 0일 추가")
                expect(add).to_be_disabled()
                expect(page.locator("#planPickerStatus")).to_be_empty()
                expect(page.locator("#planViewDay")).to_be_hidden()
                self.assertEqual(page.evaluate("dateKey(sel).slice(0,7)"),
                                 grid.locator("button").first.get_attribute("data-date")[:7])

            assert_empty_picker()
            expect(day(page.evaluate("dateKey(today())"))).to_have_class(re.compile(r"\btoday\b"))
            page.locator("#planPickPrev").click()
            grid.locator("button").first.click()
            expect(add).to_have_text("선택한 1일 추가")
            grid.locator("button").first.click()
            page.locator("#planPickNext").click()
            assert_empty_picker()
            address = page.url
            for width,height in ((360,640),(768,1024),(1024,768),(1280,800)):
                page.set_viewport_size({"width":width,"height":height})
                for locator in (picker, grid, add, page.locator("#planPickerClose")):
                    box = locator.bounding_box()
                    self.assertGreaterEqual(box["x"],0)
                    self.assertGreaterEqual(box["y"],0)
                    self.assertLessEqual(box["x"]+box["width"],width)
                    self.assertLessEqual(box["y"]+box["height"],height)
                self.assertEqual(grid.evaluate("el => getComputedStyle(el).gridTemplateColumns.split(' ').length"),7)
                self.assertTrue(grid.evaluate("el => el.scrollWidth <= el.clientWidth"))
                for button in grid.locator("button").all():
                    box = button.bounding_box()
                    self.assertGreaterEqual(box["width"],40)
                    self.assertGreaterEqual(box["height"],40)
                    expect(button).to_be_in_viewport(ratio=1)
            for action in ("close","cancel","escape","outside"):
                day(month+"-01").click()
                if action == "close":
                    page.locator("#planPickerClose").click()
                elif action == "cancel":
                    page.locator("#planPickerCancel").click()
                elif action == "escape":
                    page.keyboard.press("Escape")
                else:
                    page.mouse.click(2,2)
                expect(picker).to_be_hidden()
                expect(legacy).to_be_focused()
                expect(page).to_have_url(address)
                legacy.click()
                assert_empty_picker()
            first_day = month+"-01"
            day(first_day).click()
            add.click()
            expect(page.locator("#planPickerStatus")).to_contain_text(first_day+"에")
            page.locator("#planViewDay").click()
            expect(page).to_have_url(url)
            expect(page.locator("#planList")).to_contain_text("고정보법")
            self.assertEqual(page.evaluate("dateKey(sel)"),first_day)
            page.locator("#tab-methods").click()
            page.locator("#packFile").set_input_files({"name":"fake.json","mimeType":"application/json","buffer":self.make_pack()})
            expect(page.locator("#packInfo")).to_contain_text("가짜 자료팩")
            star = page.locator(".pack-entry").filter(has=page.get_by_role("button",name="별 관찰",exact=True))
            chapter = star.get_by_role("button",name="별 관찰 달력 계획에 추가",exact=True)
            chapter.click()
            assert_empty_picker()
            expect(page.locator("#planPickerTitle")).to_have_text("별 관찰")
            chapter_day = month+"-03"
            day(chapter_day).click()
            add.click()
            expect(page.locator("#planPickerStatus")).to_have_text(chapter_day+'에 "별 관찰" 추가됨')
            page.locator("#planViewDay").click()
            expect(page.locator("#planList")).to_contain_text("별 관찰")
            expect(page.locator(".cell.sel .plan-marker")).to_have_text("●")
            page.locator("#planList .plan-body-link").click()
            expect(page).to_have_url(re.compile(r"#methods/pack/part1%2F10-"))
            expect(page.locator("#packTitle")).to_have_text("별 관찰")
            page.locator("#packAdd").click()
            assert_empty_picker()
            expect(day(chapter_day)).to_be_disabled()
            body_day = month+"-04"
            day(body_day).click()
            add.click()
            expect(page.locator("#planPickerStatus")).to_have_text(body_day+'에 "별 관찰" 추가됨')
            page.locator("#planPickerCancel").click()
            page.locator("#panel-methods .tab-back").click()
            expect(page).to_have_url(url)
            page.locator("#tab-methods").click()
            star.locator(".pack-expand").click()
            heading = star.get_by_role("button",name="별 관찰 · 보랏빛솜별 기록 달력 계획에 추가")
            heading.click()
            assert_empty_picker()
            expect(page.locator("#planPickerTitle")).to_contain_text("보랏빛솜별 기록")
            dates = [month+"-02", month+"-10", next_month+"-05"]
            for key in dates[:2]:
                day(key).click()
            page.locator("#planPickNext").click()
            expect(grid.locator("button").first).to_have_attribute("data-date",next_month+"-01")
            day(dates[2]).click()
            page.locator("#planPickPrev").click()
            for key in dates[:2]:
                expect(day(key)).to_have_attribute("aria-pressed","true")
            expect(add).to_have_text("선택한 3일 추가")
            day(dates[0]).click()
            expect(day(dates[0])).to_have_attribute("aria-pressed","false")
            expect(add).to_have_text("선택한 2일 추가")
            day(dates[0]).click()
            add.click()
            expect(page.locator("#planPickerStatus")).to_have_text("3일치 추가됨")
            expect(add).to_be_disabled()
            expected_keys = sorted([first_day, chapter_day, body_day, *dates])

            def assert_stored():
                stored = page.evaluate("JSON.parse(localStorage.getItem('yyhcal.plans.v1'))")
                self.assertEqual(sorted(stored),expected_keys)
                for key in dates:
                    self.assertEqual(len(stored[key]),1)
                    self.assertEqual(stored[key][0]["memo"],"")
                    self.assertEqual(stored[key][0]["packHeading"],"보랏빛솜별 기록")
                for key in (first_day,chapter_day,body_day):
                    self.assertEqual(len(stored[key]),1)

            assert_stored()
            for key in dates[:2]:
                expect(day(key)).to_be_disabled()
            page.locator("#planViewDay").click()
            self.assertEqual(page.evaluate("dateKey(sel)"),dates[0])
            expect(page.locator("#planList")).to_contain_text("보랏빛솜별 기록")
            page.reload()
            assert_stored()
            expect(toggle).to_be_checked()
            for key in dates[:2]:
                expect(page.locator(f".cell[data-d='{int(key[-2:])}'] .plan-marker")).to_have_text("●")
            page.locator("#next").click()
            expect(page.locator(".cell[data-d='5'] .plan-marker")).to_have_text("●")
            page.locator("#prev").click()
            page.locator(".cell[data-d='2']").click()
            page.locator("#planList .plan-body-link").click()
            expect(page.locator("#packTitle")).to_have_text("별 관찰")
            page.wait_for_function("""() => {
                const r=document.querySelector('#pack-heading-1').getBoundingClientRect();
                return r.top>=document.querySelector('.app-head').getBoundingClientRect().bottom && r.bottom<=innerHeight;
            }""")
            self.assert_home_visible(page)
            page.go_back()
            expect(page).to_have_url(url)
            page.locator("#planList .plan-body-link").click()
            page.locator("#appHome").click()
            expect(page).to_have_url(url)
            page.locator("#tab-methods").click()
            if not heading.is_visible():
                star.locator(".pack-expand").click()
            heading.click()
            assert_empty_picker()
            for key in dates:
                if key == dates[2]:
                    page.locator("#planPickNext").click()
                expect(day(key)).to_have_class(re.compile(r"\balready\b"))
                expect(day(key)).to_have_attribute("aria-label",key+" · 이미 있음")
                expect(day(key)).to_be_disabled()
                day(key).evaluate("button => button.click()")
                expect(day(key)).to_have_attribute("aria-pressed","false")
                expect(add).to_be_disabled()
            add.evaluate("button => button.click()")
            assert_stored()
            page.locator("#planPickerCancel").click()
            page.locator("#tab-cal").click()
            page.locator(".cell[data-d='6']").click()
            page.locator("#tab-methods").click()
            toggle.uncheck()
            direct_day = page.evaluate("dateKey(sel)")
            chapter.click()
            expect(picker).to_be_hidden()
            expect(star.locator(":scope > [role=status]")).to_contain_text("계획에 넣었어요")
            self.assertTrue(page.evaluate("key => plans[key].some(item => item.title === '별 관찰')",direct_day))
            page.reload()
            expect(toggle).not_to_be_checked()

    def test_mobile(self):
        self.flow(390, 844)

    def test_desktop(self):
        self.flow(1280, 800)

    def test_tablet_portrait(self):
        self.flow(768, 1024)

    def test_tablet_landscape(self):
        self.flow(1024, 768)

    def test_study_pack(self):
        self.study_pack_flow(390, 844)

    def test_study_pack_tablet_portrait(self):
        self.study_pack_flow(768, 1024)

    def test_study_pack_tablet_landscape(self):
        self.study_pack_flow(1024, 768)
