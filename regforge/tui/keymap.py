"""키 표. TUI 사양 12.2, 12.3. 도움말도 이 표에서 만든다."""

from typing import NamedTuple


class Key(NamedTuple):
    keys: str  # 공백으로 나눈 같은 뜻의 키들
    action: str  # RegForgeApp.do_<action>
    help: str
    modes: str = "nv"  # n 일반, v 선택
    group: str = "이동"


KEYS = [
    Key("j <down>", "down", "아래 행"),
    Key("k <up>", "up", "위 행"),
    Key("h <left>", "left", "왼쪽 열 (문자 단위: 한 글자)"),
    Key("l <right>", "right", "오른쪽 열 (문자 단위: 한 글자)"),
    Key("0 <home>", "first", "첫 열 (문자 단위: 칸의 첫 글자)"),
    Key("$ <end>", "last", "마지막 열 (문자 단위: 칸의 마지막 글자)"),
    Key("w", "word_next", "문자 단위: 다음 칸"),
    Key("b", "word_back", "문자 단위: 이전 칸"),
    Key("<tab>", "unit", "셀 단위와 문자 단위 바꾸기. 속성 패널이 열려 있으면 패널로"),
    Key("gg", "top", "맨 위 행"),
    Key("G", "goto", "맨 아래 행. NG는 N번째 행"),
    Key("<c-d> <pgdn>", "page_down", "반 화면 아래"),
    Key("<c-u> <pgup>", "page_up", "반 화면 위"),
    Key("]e", "issue_next", "다음 문제"),
    Key("[e", "issue_back", "이전 문제"),
    Key("<enter>", "fold_toggle", "접기/펼치기", "n", "접기와 열"),
    Key("za", "fold_toggle", "접기/펼치기", "nv", "접기와 열"),
    Key("zo", "fold_open", "펼치기", "nv", "접기와 열"),
    Key("zc", "fold_close", "접기. 필드 행에서는 부모 레지스터를", "nv", "접기와 열"),
    Key("zM", "fold_all", "모두 접기", "nv", "접기와 열"),
    Key("zR", "open_all", "모두 펼치기", "nv", "접기와 열"),
    Key("zh", "col_hide", "현재 열 숨기기", "n", "접기와 열"),
    Key("zs", "col_show", "숨긴 열 다시 보이기", "n", "접기와 열"),
    Key("]v", "view_next", "다음 뷰", "n", "접기와 열"),
    Key("[v", "view_back", "이전 뷰", "n", "접기와 열"),
    Key("gc", "col_popup", "열 설정 팝업", "n", "접기와 열"),
    Key("K", "panel", "속성 패널 켜기/끄기", "n", "접기와 열"),
    Key("i", "edit", "그 자리 편집", "n", "편집"),
    Key("E", "edit_long", "창을 띄워 긴 내용 편집. Shift-Enter나 Ctrl-J로 줄바꿈", "n", "편집"),
    Key("a", "append", "문자 단위: 커서 글자 뒤에서 편집", "n", "편집"),
    Key("c", "change", "현재 칸 바꾸기. 선택 중이면 선택한 칸 전부", "nv", "편집"),
    Key("x", "clear", "칸 비우기 (문자 단위: 글자 지우기)", "n", "편집"),
    Key("r", "replace", "문자 단위: 커서 글자 바꾸기", "n", "편집"),
    Key("o", "add", "레지스터나 필드 추가", "n", "편집"),
    Key("dd", "delete", "현재 행 삭제", "n", "편집"),
    Key("yy", "yank", "현재 행 복사", "n", "편집"),
    Key("p", "paste", "붙여넣기", "n", "편집"),
    Key(">", "shift_up", "밀기 (N 단위)", "nv", "편집"),
    Key("<", "shift_down", "당기기 (N 단위)", "nv", "편집"),
    Key("u", "undo", "실행 취소", "n", "편집"),
    Key("<c-r>", "redo", "다시 실행", "n", "편집"),
    Key(".", "repeat", "마지막 변경 반복", "nv", "편집"),
    Key("V", "select_lines", "행 선택", "nv", "선택"),
    Key("v <c-v> <c-q>", "select_block", "블록 선택", "nv", "선택"),
    Key("d x", "delete", "행 선택: 행 삭제. 블록: 칸 비우기, 글자 지우기", "v", "선택"),
    Key("I", "insert_front", "선택한 칸 앞에 붙이기", "v", "선택"),
    Key("A", "insert_back", "선택한 칸 뒤에 붙이기", "v", "선택"),
    Key("y", "yank", "선택한 것 복사", "v", "선택"),
    Key(":", "command", "명령 입력. 위아래 화살표로 전에 쓴 명령을 다시 부름", "nv", "명령과 찾기"),
    Key("/", "find", "찾기", "n", "명령과 찾기"),
    Key("n", "find_next", "다음 일치", "n", "명령과 찾기"),
    Key("N", "find_back", "이전 일치", "n", "명령과 찾기"),
    Key("*", "find_cell", "현재 칸과 값이 같은 칸 찾기", "n", "명령과 찾기"),
    Key("\\", "filter", "필터", "n", "명령과 찾기"),
    Key("?", "help", "이 도움말", "n", "명령과 찾기"),
    Key("<esc>", "escape", "선택과 대기 중인 키, 메시지 지우기", "nv", "명령과 찾기"),
]

NORMAL = {k: key.action for key in KEYS if "n" in key.modes for k in key.keys.split()}
VISUAL = {k: key.action for key in KEYS if "v" in key.modes for k in key.keys.split()}


def is_prefix(table: dict[str, str], text: str) -> bool:
    return any(k.startswith(text) and k != text for k in table if not k.startswith("<") or k == "<")


COMMANDS = [
    ("w [이름]", "IP 파일 저장. 이름은 처음 저장할 때. :w! 는 외부 변경을 무시"),
    ("w?", "저장될 YAML 미리보기"),
    ("e 파일.reg.yaml", "다른 IP 파일 열기. Tab 으로 고르기. :e! 파일 은 변경을 버리고 열기"),
    ("e!", "저장하지 않은 변경을 버리고 다시 읽기"),
    ("q", "종료. :q! 는 버리고 종료, :wq [이름] 은 저장 후 종료"),
    ("N", "N번째 행으로"),
    ("set COL=VALUE", "선택(없으면 현재 행)에 값 설정"),
    ("shift ±AMOUNT", "주소나 비트 이동"),
    ("seq START [STEP]", "오프셋 순번 할당"),
    ("inst MAP NAME [@auto|@ADDR] [dim=N stride=X]", "인스턴스 추가"),
    ("newmap NAME SIZE", "빈 맵 정의 만들기"),
    ("renmap NAME", "현재 맵의 이름 바꾸기. 쓰는 인스턴스도 함께 바뀜"),
    ("dropkeys", "선택(없으면 현재 행)에서 쓸 수 없는 키 지우기"),
    ("view NAME", "뷰 전환"),
    ("check", "검사를 다시 하고 요약"),
    ("problems", "문제 목록"),
    ("diff", "저장 이후 변경 보기"),
    ("gen", "현재 맵의 C 헤더 미리보기. :gen! 은 outputs 전체 생성"),
    ("csv", "내보낼 CSV 미리보기"),
    ("export 파일.csv", "레지스터 맵 시트로 내보내기. :export! 는 덮어쓰기"),
    ("export 파일.csv cols=NAME,BITS flat", "고른 열만, 대괄호는 밑줄로 바꿔 내보내기"),
    ("export 파일.csv maps", "인스턴스로 펼치지 않고 맵마다 한 번만 내보내기"),
    ("export 파일.html", "펌웨어용 HTML 문서로 내보내기"),
    ("import 파일.csv [이름] [base=주소]", "CSV로 새 IP 파일을 만들어 열기"),
    ("s/찾을말/바꿀말/[gin] [열,열]", "선택 범위에서 찾아 바꾸기. :%s 는 전체"),
    ("filter 조건", "필터 (:f 도 같음). 조건이 없으면 해제"),
    ("nofilter", "필터 해제"),
    ("noh", "찾기 강조 끄기"),
    ("help", "도움말"),
]
