- 대화 시작하면 진행.md부터 읽어라.
- 무언가를 정하면 진행.md의 "정한 것"에 한 줄 보태라.
- 작업이 일단락되면 "지금 상태"와 "다음 할 일"을 고쳐라.

## 이 프로젝트는
- 휴대폰에서 여는 "음양오행 달력" 한 쪽짜리 웹페이지. 날짜마다 일진(60갑자)·오행·방향·색·장기를 보여 준다.
- 음력·24절기·달 모양도 함께 보여 주고, 오늘의 장기를 3D 인체 모형으로, 오늘의 방향을 나침반으로 보여 준다.
- 서버 없음. `index.html` 파일 하나가 전부이고 GitHub Pages(`https://lsc2016.github.io/calendar/`)로 연다.

## 폴더 지도
- `index.html` — 전부(약 2.6MB). 화면·스타일·코드 + 남의 라이브러리 + 3D 모형 데이터가 한 파일에 들어 있다.
- `tests/test_page.py` — 화면·계산 보존·브라우저 동작 시험.
- `tools/make_study_pack.py` — 개인 마크다운 폴더를 JSON 또는 gzip 자료팩으로 만드는 도구.
- `docs/자료팩형식.md` — 자료팩 형식·구역 분류·기기에서 불러오는 법.
- `tests/test_make_study_pack.py`, `tests/fixtures/study_pack/`, `tests/fixtures/study_pack_images/` — 자료팩 도구 시험과 가짜 문서·그림.
- `진행.md` — 진행 기록(위 세 줄 규칙대로).
- `.gitignore` — 비밀 파일과 개인 자료팩 결과물 무늬.

## 시작점
- 실행: 브라우저로 `index.html` 을 열면 끝. 빌드 없음.
- 시험: `python3 -m unittest discover tests` (브라우저 동작 시험에는 Python Playwright와 Chromium 필요).
- 읽기 시작: `index.html` 1458줄부터(우리 코드). 맨 끝 `loadPlans(); initTabs(); initPack(); renderKey(); render(); initB3();` 가 출발점.

## 고치는 규칙
- 있는 것을 지우고 새로 만들지 말고, 더하고 보완하기.
- 사람이 승인하기 전에 데이터 파일·설정 파일을 지우거나 덮어쓰지 않기.
- 삭제 명령(rm -rf 등)은 쓰지 않기.
- 어느 화면에서든 첫 화면으로 돌아갈 길을 없애지 않기. (탭 2·3에는 뒤로 단추가 있고 앱 이름을 누르면 첫 화면으로 간다. 다른 날짜를 보다가 "오늘로" 단추로 오늘로 돌아온다 — 이 단추를 없애지 않기.)

## 읽는 양 줄이기
`index.html` 은 아주 긴 줄이 있어 통째로 열면 안 된다. `sed -n '시작,끝p' index.html | cut -c1-200` 처럼 줄 범위로 읽어라.

| 이런 일이면 | 이 부분만 읽어라 |
|---|---|
| 모양·색 바꾸기 | 23–282줄 (`<style>`) |
| 화면 뼈대(구역 순서) | 284–400줄 |
| 일진·연월 간지 계산 | 1458–1487줄 (`dayIdx`, `yearIdx`, `monthGZ`) |
| 음력·절기·달 모양 | 1488–1541줄 (`lunar`, `termOn`, `moonPhase`) |
| 수련 계획 · 공법 목록 | 1542–1755줄 (`renderPlan`, `renderMethods`) |
| 개인 자료팩 · 읽기 화면 | 1756–2171줄 (`initPack`, `renderPack`, `packMarkdown`) |
| 탭 · 모드 · 주소 | 2172–2240줄 (`initTabs`, `showTab`, `goTab`) |
| 큰 화면 넓게 보기 | 15–22줄, 2205–2216줄 (`initWideView`) |
| 오늘 카드 | 2241–2288줄 (`renderDay`) |
| 나침반 | 2289–2334줄 |
| 달력 칸 · 오행표 | 2335–2369줄 (`renderCal`, `renderKey`) |
| 3D 장기 모형 | 2370–2492줄 (`initB3`) |

열지 말 것:
- ⛔ 407줄 — three.js 라이브러리(남의 코드, 한 줄 60만 글자).
- ⛔ 409–1454줄 — OrbitControls(남의 코드, 3D 돌리기).
- ⛔ 1455줄 — 3D 인체 모형 데이터(압축해서 글자로 바꾼 것, 한 줄 200만 글자).
- ⛔ 1456줄 — 모형 목록 `MODEL_META`(한 줄로 김, 필요하면 `cut` 으로 앞부분만).

## 용어
| 우리말 | 코드 안 이름 |
|---|---|
| 천간 / 지지 | `STEM` / `BR` |
| 일진(그날의 간지) | `dayIdx` |
| 오행(목화토금수) | `EL`, `EKEY` (wood, fire, earth, metal, water) |
| 24절기 | `TERMS`, `termOn` |
| 오늘의 장기 3D | `B3`, `initB3`, `MODEL_META` |
| 나침반 | `CP`, `startCompass`, `drawCompass` |
| 탭 | `initTabs`, `showTab`, `goTab` |
| 수련 계획 | `renderPlan`, `loadPlans`, `savePlans`, `yyhcal.plans.v1` |
| 탭·수련 계획 모드 | `tabsMode`, `yyhcal.tabsMode` |
| 큰 화면 넓게 보기 | `initWideView`, `yyhcal.wideView` |
| 자료팩 | `packRecord`, IndexedDB `yyhcal/packs/current` |
| 자료팩 보기·읽기 설정 | `yyhcal.packView.v1`, `yyhcal.packRead.v1` |
| 자료팩 그림 보기 | `yyhcal.packImages.v1` |

## 다른 프로젝트와의 연결
- `dashboard/apps.json` 의 `calendar` 항목이 이 페이지 주소(`https://lsc2016.github.io/calendar/`)를 가리킨다. `dashboard/test_addr.js` 가 그 주소를 시험한다. 주소를 바꾸면 그쪽도 같이.
- 이 저장소는 다른 저장소의 파일을 읽거나 쓰지 않는다.

## 저장소 밖
- Google Fonts(인터넷). 없으면 기기 글꼴로 대신 보인다.
- 그 밖에 없음.

## 모르는 것
- 3D 모형 데이터(1455줄)를 처음에 어떻게 만들었는지(만든 스크립트가 저장소에 없음) — 확인 필요.
