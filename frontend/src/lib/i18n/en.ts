// English UI strings, keyed by the Korean source string (see ../i18n.ts).
export const en: Record<string, string> = {
  // sidebar, tabs
  보관함: "Library",
  "최근 본 책": "Recently read",
  휴지통: "Trash",
  설정: "Settings",
  "사이드바 펼치기": "Show sidebar",
  "사이드바 접기": "Hide sidebar",
  "사이드바 너비 조절": "Resize sidebar",
  "드래그해서 너비 조절 · 클릭해서 접기/펼치기":
    "Drag to resize · Click to show or hide",
  탭: "Tabs",
  홈: "Home",
  "탭 닫기": "Close tab",

  // reader dock
  "보기 도구": "View tools",
  "이전 장": "Previous chapter",
  "다음 장": "Next chapter",
  "보기 방식": "View mode",
  양면: "Two pages",
  "한 면": "Single page",
  축소: "Zoom out",
  "화면에 맞춤": "Fit to window",
  맞춤: "Fit",
  확대: "Zoom in",
  스타일: "Style",
  "PDF 내보내기": "Export PDF",

  // rename dialog
  "이름을 바꾸지 못했습니다": "Couldn’t rename",
  "이름 변경": "Rename",
  "저장하면 머리글과 PDF에 반영되도록 다시 조판합니다.":
    "Saving re-typesets the book so the running heads and PDF reflect the change.",
  제목: "Title",
  저자: "Author",
  취소: "Cancel",
  저장: "Save",

  // style panel
  "판형과 여백": "Page size and margins",
  "본문 글자 크기": "Body text size",
  "제목 색": "Heading color",
  "미리보기를 만들지 못했습니다": "Couldn’t create preview",
  "적용하지 못했습니다": "Couldn’t apply",
  닫기: "Close",
  테마: "Theme",
  "테마 목록을 불러오지 못했습니다": "Couldn’t load themes",
  "사용자 CSS": "Custom CSS",
  "저장 안 됨": "Unsaved",
  "예시 넣기": "Insert example",
  "쓸 수 있는 선택자": "Available selectors",
  "누르면 지금 값이 들어간 규칙을 사용자 CSS에 넣습니다. 이미 있으면 그 규칙으로 갑니다.":
    "Click to add a rule with the current values to your custom CSS. If the rule already exists, jumps to it.",
  추가됨: "Added",
  "조판 대기": "Waiting to typeset",
  되돌리기: "Revert",
  미리보기: "Preview",
  적용: "Apply",

  // theme switch
  라이트: "Light",
  다크: "Dark",
  시스템: "System",

  // translation menu
  "폴더 열기": "Open folder",
  "Finder에서 열기": "Open in Finder",
  "폴더를 열지 못했습니다": "Couldn’t open folder",
  "내보내지 못했습니다": "Couldn’t export",
  "가져오지 못했습니다": "Couldn’t import",
  "번역 메뉴": "Translation menu",
  번역: "Translation",
  "번역용으로 내보내기": "Export for translation",
  "번역본 가져오기": "Import translation",
  "번역용으로 내보냈습니다": "Exported for translation",
  "이 폴더에서 Claude Code를 엽니다.": "Open Claude Code in this folder.",
  "“CLAUDE.md대로 번역해줘”라고 요청합니다. 번역 규칙은 폴더의 CLAUDE.md에 들어 있습니다.":
    "Ask it to “translate following CLAUDE.md”. The translation rules are in the folder’s CLAUDE.md.",
  "번역이 끝나면(일부 장만 끝나도 됩니다) 이 메뉴의 ‘번역본 가져오기’를 누릅니다.":
    "When the translation is done (even for just some chapters), choose “Import translation” in this menu.",
  확인: "OK",
  "{n}개 장을 가져왔습니다": "Imported {n} chapters",
  "가져온 장이 없습니다": "No chapters imported",
  "번역본을 조판하고 있습니다. 끝나면 번역본 PDF도 받을 수 있습니다.":
    "Typesetting the translation. When it’s done, you can also download the translated PDF.",
  "translated 폴더에 번역된 파일이 있는지 확인하세요.":
    "Make sure the translated folder contains translated files.",
  "형식이 깨져 가져오지 않은 장 {n}개":
    "{n} chapters not imported due to broken formatting",
  "Claude Code에 이 장을 CLAUDE.md 규칙대로 다시 번역해 달라고 한 뒤 다시 가져오세요.":
    "Ask Claude Code to retranslate these chapters following the CLAUDE.md rules, then import again.",
  "원문 그대로인 장: {list}": "Chapters still in the original: {list}",
  "아직 번역 파일이 없는 장 {n}개 (원문으로 보여 줍니다)":
    "{n} chapters have no translation yet (shown in the original)",

  // update settings
  "업데이트를 확인하지 못했습니다": "Couldn’t check for updates",
  "배포처 미설정": "No update source set",
  "최신 버전": "Up to date",
  "{version} 건너뜀": "Skipped {version}",
  버전: "Version",
  건너뛰기: "Skip",
  "다운로드를 열지 못했습니다": "Couldn’t open download",
  "{version} 받기": "Download {version}",
  "업데이트 확인": "Check for updates",
  "시작할 때 업데이트 확인": "Check for updates at launch",
  "새 버전이 있으면 알려 줍니다. 설치는 직접 고릅니다":
    "Notifies you when a new version is available. You choose when to install",

  // css-probe selectors
  "왼쪽 쪽 여백": "Left page margins",
  "오른쪽 쪽 여백": "Right page margins",
  "글꼴 변수": "Font variables",
  "본문 글자 크기, 줄 간격": "Body text size, line height",
  "파트 종류별 (front, index 등)": "By part type (front, index, etc.)",
  "장 표지 번호": "Chapter opener number",
  "장 표지 제목": "Chapter opener title",
  "장이 아닌 파트의 첫 제목": "First heading of non-chapter parts",
  머리글: "Running head",
  "쪽 번호": "Page number",
  "절 제목": "Section heading",
  "소절 제목": "Subsection heading",
  "절 번호": "Section number",
  문단: "Paragraph",
  인용: "Quote",
  "인용 출처": "Quote source",
  사이드바: "Sidebar",
  "참고 상자": "Note box",
  "그림 캡션": "Figure caption",
  "캡션 번호": "Caption number",
  표: "Table",
  코드: "Code",
  "목차 장": "Table of contents chapter",
  "목차 절": "Table of contents section",
  "참고문헌, 각주": "Bibliography, footnotes",

  // desktop app
  "폴더에서 보기": "Show in folder",
  "Finder에서 보기": "Show in Finder",
  "PDF를 저장했습니다": "PDF saved",
  "다운로드 폴더": "Downloads folder",
  "Rebind {version} 업데이트가 있습니다": "Rebind {version} is available",
  자세히: "Details",

  // library
  대기: "Queued",
  "분석 중": "Analyzing",
  "조판 중": "Typesetting",
  준비됨: "Ready",
  오류: "Error",
  "최근 열람": "Last opened",
  "최근 편집": "Last edited",
  "추가한 날짜": "Date added",
  "서버에 연결하지 못했습니다": "Couldn’t connect to the server",
  "아직 올린 책이 없습니다. 오른쪽 위 ‘책 추가’로 올려 보세요":
    "No books yet. Use “Add book” in the top right to add one",
  "제목, 저자 검색": "Search title or author",
  "책 검색": "Search books",
  정렬: "Sort",
  "‘{query}’에 맞는 책이 없습니다": "No books match “{query}”",
  "올리지 못했습니다": "Couldn’t upload",
  "책 추가": "Add book",
  "파일 올리기": "Upload file",
  "올리는 중": "Uploading",
  "끌어다 놓거나 눌러서 고르세요": "Drag and drop, or click to choose",
  "{key}로 붙여넣어도 됩니다": "You can also paste with {key}",
  "휴지통으로 옮기지 못했습니다": "Couldn’t move to Trash",
  "더 보기": "More",
  "PDF 다운로드": "Download PDF",
  "휴지통으로 이동": "Move to Trash",
  "휴지통으로 옮길까요?": "Move to Trash?",
  "‘{title}’을 휴지통으로 옮깁니다. 휴지통에서 되돌릴 수 있습니다.":
    "“{title}” will be moved to the Trash. You can restore it from there.",

  // reader
  "조판하지 못했습니다": "Couldn’t typeset",
  "새 스타일을 적용했습니다": "New style applied",
  "책을 열지 못했습니다": "Couldn’t open book",
  "목차 닫기": "Hide table of contents",
  목차: "Contents",
  "원문/번역": "Original/Translation",
  원문: "Original",
  "새 스타일로 조판 중입니다": "Typesetting with the new style",
  "전체 조판 중입니다": "Typesetting the whole book",
  "쪽 번호와 PDF는 끝나면 확정됩니다":
    "Page numbers and the PDF will be final when it’s done",
  "목차 열기": "Show table of contents",

  // settings
  언어: "Language",
  "메뉴와 안내 문구를 표시할 언어입니다":
    "The language used for menus and messages",
  "화면을 밝게, 어둡게, 또는 시스템 설정에 맞춰 표시합니다":
    "Show the app in light, dark, or to match your system settings",

  // trash
  "휴지통 비우기": "Empty Trash",
  "휴지통이 비어 있습니다": "Trash is empty",
  "모두 선택": "Select all",
  "{n}권 선택됨": "{n} selected",
  "영구 삭제": "Delete permanently",
  "{date}에 삭제": "Deleted {date}",
  "휴지통을 비울까요?": "Empty Trash?",
  "{n}권을 영구 삭제할까요?": "Permanently delete {n} books?",
  "삭제한 책은 되돌릴 수 없습니다.": "Deleted books can’t be restored.",
  "{n}권을 되돌렸습니다": "Restored {n} books",
  "{n}권을 되돌리지 못했습니다": "Couldn’t restore {n} books",
  "{n}권을 영구 삭제했습니다": "Permanently deleted {n} books",
  "{n}권을 삭제하지 못했습니다": "Couldn’t delete {n} books",

  // server: status messages (rebind/server.py, extract*.py, layout.py)
  "대기 중": "Queued",
  "문서 분석 시작": "Starting analysis",
  "링크 연결 중": "Linking references",
  "HTML 만드는 중": "Building HTML",
  "추출 완료": "Extraction complete",
  "조판 시작": "Starting typesetting",
  "PDF 합치는 중": "Merging PDF",
  완료: "Done",
  "번역본 조판 대기 중": "Waiting to typeset translation",
  "다시 조판 대기 중": "Waiting to re-typeset",
  "페이지 분석 중 {page}/{total}": "Analyzing page {page}/{total}",
  "구조 정리 중: {title}": "Organizing structure: {title}",
  "문서 읽는 중": "Reading document",
  "문서 정리 중": "Cleaning up document",
  "본문 변환 중": "Converting text",
  "본문 변환 중: {title}": "Converting text: {title}",
  "변환 완료": "Conversion complete",
  "페이지 조판 중: {title}": "Typesetting: {title}",
  "번역본 페이지 조판 중: {title}": "Typesetting translation: {title}",
  "번역본 PDF 합치는 중": "Merging translated PDF",
  "번역본 완료": "Translation done",

  // server: error details
  "PDF, EPUB, HTML, Markdown, DOCX 파일만 올릴 수 있습니다":
    "Only PDF, EPUB, HTML, Markdown, and DOCX files can be uploaded",
  "먼저 업데이트를 확인하세요": "Check for updates first",
  "내보낸 번역 폴더가 없습니다": "No exported translation folder found",
  "먼저 번역용으로 내보내세요": "Export for translation first",
  "없는 테마입니다": "Theme not found",
  "제목을 입력하세요": "Enter a title",
  "아직 PDF가 만들어지지 않았습니다": "The PDF hasn’t been created yet",
  "PDF를 만들려면 Chrome이나 Edge 같은 Chromium 계열 브라우저가 필요합니다":
    "Making PDFs requires a Chromium-based browser such as Chrome or Edge",
  "{key}: 렌더 페이지를 열 수 없습니다 (HTTP {status})":
    "{key}: couldn’t open the render page (HTTP {status})",
  "{key}: 조판이 끝나지 않았습니다 {errors}":
    "{key}: typesetting didn’t finish {errors}",
  "{key}: 조판 오류 — {error}": "{key}: typesetting error — {error}",
  "스캔 PDF는 지원하지 않습니다 (글자 정보가 없는 PDF)":
    "Scanned PDFs aren’t supported (the PDF has no text)",
  "스캔 PDF는 아직 지원하지 않습니다 (OCR 글자 층이 있는 스캔본)":
    "Scanned PDFs aren’t supported yet (scans with an OCR text layer)",
  "{key}: 조판 중 브라우저가 종료되었습니다 (책이 너무 크거나 메모리가 부족할 수 있습니다)":
    "{key}: the browser closed during typesetting (the book may be too large, or memory may have run out)",
  "지원하지 않는 형식입니다: {ext}": "Unsupported format: {ext}",
  "업데이트 정보를 받지 못했습니다: {error}":
    "Couldn’t get update information: {error}",
  "지원하지 않는 언어입니다: {lang}": "Unsupported language: {lang}",

  // built-in themes (web/themes/themes.json)
  기본: "Default",
  "세리프 본문과 산세리프 제목. 한국어 기술서 판형":
    "Serif body with sans-serif headings. Korean technical book trim size",
  모던: "Modern",
  "산세리프 본문과 남색 포인트": "Sans-serif body with navy accents",
  "큰 글씨": "Large print",
  "A5 판형에 큰 본문. 태블릿에서 읽기 좋음":
    "A5 page with large body text. Good for reading on tablets",
  "A4 인쇄": "A4 print",
  "A4 용지에 넓은 여백. 집에서 인쇄하기 좋음":
    "A4 paper with wide margins. Good for printing at home",
  "Claude Code로 번역하기": "Translate with Claude Code",
  "번역할 장과 번역 지침을 폴더로 만들어 드립니다. 그 폴더에서 Claude Code로 번역한 뒤 가져오면, 그림·표·코드는 원본 그대로 두고 글만 바꿔 조판합니다.":
    "We'll put the chapters and translation instructions in a folder. Translate them there with Claude Code, then import: figures, tables and code stay exactly as they are, only the text changes.",
  "번역할 언어를 고르고 폴더를 만듭니다":
    "Choose a language and create the folder",
  "번역할 언어": "Target language",
  "폴더 만들기": "Create folder",
  "폴더 다시 만들기": "Recreate folder",
  "번역 폴더를 만들지 못했습니다": "Couldn't create the translation folder",
  "다른 언어로 가져오면 지금 있는 {lang} 번역본을 대신합니다":
    "Importing another language replaces the current {lang} translation",
  "그 폴더에서 Claude Code에 요청합니다": "In that folder, ask Claude Code",
  "CLAUDE.md대로 번역해줘": "Translate as described in CLAUDE.md",
  "Claude Code는 파일마다 check.py로 그림·표·코드·숫자가 그대로인지 검사하며 번역합니다. 일부 장만 끝나도 가져올 수 있습니다.":
    "Claude Code runs check.py on each file to make sure figures, tables, code and numbers are unchanged. You can import as soon as some chapters are done.",
  "번역이 끝나면 가져옵니다": "Import when it's done",
  "{n}개 장을 가져왔습니다. 번역본을 조판하고 있습니다.":
    "Imported {n} chapters. Typesetting the translation.",
  "가져오지 않음: {title}": "Not imported: {title}",
  "Claude Code에 이 장을 check.py 오류가 없도록 고쳐 달라고 한 뒤 다시 가져오세요.":
    "Ask Claude Code to fix these chapters until check.py reports no errors, then import again.",
  "확인 필요: {title} (경고 {n}개)": "Check: {title} ({n} warnings)",
  "이 폴더에서 Claude Code에 “CLAUDE.md대로 번역해줘”라고 하세요.":
    "In this folder, ask Claude Code to “translate as described in CLAUDE.md”.",
  "번역할 파일과 지침이 담긴 폴더를 만듭니다.":
    "Creates a folder with the files to translate and the instructions.",
  "이 폴더에서 Claude Code에 “CLAUDE.md대로 번역해줘”라고 하세요. 끝나면 자동으로 가져옵니다.":
    "In this folder, ask Claude Code to “translate as CLAUDE.md says”. The result is imported automatically when it finishes.",
  "지금 가져오기": "Import now",
  "번역본 {n}개 장을 가져왔습니다": "Imported {n} translated chapters",
  "번역본 글꼴": "Translation font",
  "어두운 페이지": "Dark pages",
  "테마 기본": "Theme default",
  "폴더에서 다시 가져오기": "Re-import from folder",
  "글꼴 검색": "Search fonts",
  "맞는 글꼴이 없습니다": "No matching fonts",
  글꼴: "Font",
  번역본: "Translation",
  "원문 글꼴": "Original font",
  "새 스타일로 조판하는 중입니다": "Typesetting with the new style",
  "적용하지 않은 스타일은 PDF에 들어가지 않습니다":
    "Styles that aren't applied are not in the PDF",
  미니멀: "Minimal",
  "산세리프 본문, 장식을 덜어낸 넓은 여백":
    "Sans-serif body, wide margins, little ornament",
  학술: "Academic",
  "세리프 제목과 들여쓴 문단. 고전적인 조판":
    "Serif headings and indented paragraphs. Classic typesetting",
  "B5 교재": "B5 textbook",
  "B5 판형, 넉넉한 본문과 띠 제목":
    "B5 page, roomy body text and banded headings",
  문고판: "Pocket",
  "128×188mm 작은 판형. 들고 다니며 읽기 좋음":
    "Small 128×188mm page. Good for reading on the go",
  세피아: "Sepia",
  "따뜻한 종이색. 화면에서 오래 읽기 좋음":
    "Warm paper tone. Easy on the eyes on screen",
}
