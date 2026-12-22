"""Calendar page structure, unchanged calculations, and browser flows."""
import os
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
        expect(home).to_be_visible()
        expect(cal).to_be_visible()
        expect(cal.locator(".gz")).to_be_visible()
        expect(cal.locator(".moon")).to_be_visible()
        expect(cal.locator("#terms")).not_to_be_empty()
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        page.locator("#tab-organs").click()
        expect(page).to_have_url(url+"#organs")
        expect(organs).to_be_visible()
        expect(home).to_be_visible()
        page.wait_for_function("""() => {
            const msg=document.getElementById('b3msg');
            return msg ? msg.textContent.includes('열 수 없어요') :
                document.getElementById('cv').width > 0 &&
                document.getElementById('cv').getBoundingClientRect().width > 0;
        }""")
        expect(organs.locator("summary")).to_have_text("천간 오행표")
        organs.locator("summary").click()
        expect(organs.locator("#keytbl")).to_be_visible()
        page.locator("#tab-methods").click()
        expect(page).to_have_url(url+"#methods")
        expect(methods).to_be_visible()
        expect(home).to_be_visible()
        expect(methods.locator("#methodsList")).not_to_be_empty()
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        page.go_back()
        expect(organs).to_be_visible()
        organs.get_by_text("← 뒤로").click()
        expect(cal).to_be_visible()
        cell = page.locator(".cell[data-d='1']")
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

    def methods_flow(self, page, cell):
        page.locator("#tab-methods").click()
        methods = page.locator("#panel-methods")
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
        page.locator("#planAdd").get_by_label("제목").fill("시험")
        page.locator("#planAdd").get_by_text("더하기").click()
        expect(page.locator(".plan-item")).to_contain_text("시험")
        expect(page.locator("#planWarning")).to_be_visible()
        page.locator("#tab-methods").click()
        expect(page.locator("#methodWarning")).to_be_visible()
        card = page.locator(".method-card").first
        card.get_by_label("개인 메모").fill("시험")
        expect(page.locator("#methodWarning")).to_be_visible()
        card.get_by_role("button", name="달력 계획에 추가").click()
        expect(card.locator(".method-feedback")).to_contain_text("저장되지 않아요")

    def test_mobile(self):
        self.flow(390, 844)

    def test_desktop(self):
        self.flow(1280, 800)
