# RegForge

레지스터 맵을 vim 방식의 터미널 화면으로 편집하고 검사하며, RTL·C 헤더·UVM 모델을 생성하는 프로그램입니다.

```
31   28 27   24 23    20 19   16 15    12 11    8 7      4 3     0
├─────┤ ├─────┤ ├──────┤ ├─────┤ ├──────┤ ├─────┤ ├──────┤ ├─────┤
██████╗ ███████╗ ██████╗ ███████╗ ██████╗ ██████╗  ██████╗ ███████╗
██╔══██╗██╔════╝██╔════╝ ██╔════╝██╔═══██╗██╔══██╗██╔════╝ ██╔════╝
██████╔╝█████╗  ██║  ███╗█████╗  ██║   ██║██████╔╝██║  ███╗█████╗
██╔══██╗██╔══╝  ██║   ██║██╔══╝  ██║   ██║██╔══██╗██║   ██║██╔══╝
██║  ██║███████╗╚██████╔╝██║     ╚██████╔╝██║  ██║╚██████╔╝███████╗
╚═╝  ╚═╝╚══════╝ ╚═════╝ ╚═╝      ╚═════╝ ╚═╝  ╚═╝ ╚═════╝ ╚══════╝
```

- IP 하나를 YAML 파일 하나(`이름.reg.yaml`)로 관리합니다. 같은 데이터는 항상 같은 텍스트로 저장되어 git으로 비교하기 쉽습니다.
- 주소 중복, 비트 겹침, 리셋 값 폭 초과 같은 문제를 편집하는 동안 바로 알려 줍니다.
- 엑셀과 CSV를 가져오고 내보냅니다.
- 펌웨어 작성자를 위한 HTML 레지스터 문서를 만듭니다.

## 설치

Python 3.11 이상이 필요합니다. `python3 --version`으로 확인하세요. macOS에 기본으로 들어 있는 `python3`는 버전이 낮을 수 있습니다. 아래 명령은 macOS와 Linux 기준입니다.

이미 쓰는 가상환경이 있으면 그 환경을 켜고 2번의 명령을 `pip install ...`로 실행하면 끝입니다. 1번과 3번은 건너뜁니다.

### 1. 전용 환경 만들기

```bash
python3 -m venv ~/.local/share/regforge
```

### 2. 설치하기

세 방법 중 하나만 고릅니다. 필요한 패키지를 함께 받으므로 모두 인터넷 연결이 필요합니다.

**git으로 설치**

```bash
~/.local/share/regforge/bin/pip install git+https://github.com/ezbysm/reg-forge.git
```

**git 없이 주소로 설치**

```bash
~/.local/share/regforge/bin/pip install https://github.com/ezbysm/reg-forge/archive/refs/heads/main.zip
```

**직접 내려받아 설치**

1. [ZIP 파일](https://github.com/ezbysm/reg-forge/archive/refs/heads/main.zip)을 내려받습니다. 저장소 화면의 **Code → Download ZIP**과 같습니다.
2. 압축을 풉니다. `reg-forge-main` 폴더가 생깁니다.
3. 그 폴더로 설치합니다. 다른 곳에 풀었으면 경로를 바꾸세요.

```bash
~/.local/share/regforge/bin/pip install ~/Downloads/reg-forge-main
```

설치가 끝나면 ZIP 파일과 폴더는 지워도 됩니다.

### 3. 명령 등록하기

```bash
mkdir -p ~/.local/bin
ln -s ~/.local/share/regforge/bin/regforge ~/.local/bin/regforge
```

이제 어느 폴더에서든 `regforge`를 쓸 수 있습니다. 명령을 찾지 못한다고 나오면 `~/.zshrc`나 `~/.bashrc`에 다음 줄을 넣고 터미널을 새로 여세요.

```bash
export PATH="$HOME/.local/bin:$PATH"
```

### 업데이트와 삭제

업데이트할 때는 2번에서 쓴 명령에 `--force-reinstall`을 붙여 다시 실행합니다. 직접 내려받았다면 ZIP 파일을 새로 받아 풀고 나서 실행하세요. `--upgrade`로는 새 코드가 들어오지 않을 수 있습니다.

```bash
~/.local/share/regforge/bin/pip install --force-reinstall git+https://github.com/ezbysm/reg-forge.git
```

삭제할 때는 명령과 전용 환경을 지웁니다. 만든 레지스터 맵 파일은 그대로 남습니다.

```bash
rm ~/.local/bin/regforge
rm -r ~/.local/share/regforge
```

## 시작하기

파일 없이 실행하면 로고가 있는 빈 화면이 열립니다.

```bash
regforge
```

UART 맵 하나를 만들어 저장해 보겠습니다. `:`로 시작하는 것은 명령이며, 입력한 뒤 Enter를 누릅니다.

1. `:newmap uart 0x1000` — 크기가 `0x1000`인 맵 `uart`를 만듭니다.
2. `:inst uart uart0 @0x1000` — 그 맵을 오프셋 `0x1000`에 `uart0`이라는 이름으로 놓습니다.
3. `o` — 레지스터를 추가합니다. `c`를 누르고 `CTRL`을 입력한 뒤 Enter를 누르면 이름이 바뀝니다.
4. `Enter` — 레지스터를 펼쳐 필드를 봅니다. `j`로 필드로 내려갑니다.
5. `l`로 `BITS` 열까지 가서 `c`를 누르고 `7:0`을 입력합니다. 빈 비트가 생기면 `o`로 필드를 더 추가할 수 있습니다.
6. `:w my_ip` — `my_ip.reg.yaml`로 저장합니다. 다음부터는 `:w`만 입력하면 됩니다.
7. `:q` — 종료합니다.

실수했으면 `u`로 되돌립니다. 이미 있는 파일은 이렇게 엽니다.

```bash
regforge my_ip.reg.yaml
```

큰 예제가 필요하면 저장소에 있는 임의의 CSV를 받아 IP 파일을 만들어 볼 수 있습니다.

```bash
curl -LO https://raw.githubusercontent.com/ezbysm/reg-forge/main/samples/random_10000.csv
regforge import random_10000.csv --out random.reg.yaml --base 0x40000000
regforge random.reg.yaml
```

## 화면 구성

표는 최상위 → 인스턴스 → 레지스터 → 필드 순서로 펼쳐집니다.

- **맵**은 레지스터들의 정의이고, **인스턴스**는 그 맵을 주소에 놓은 것입니다. 한 맵을 여러 인스턴스가 함께 쓰면, 한 곳을 고칠 때 모두 바뀝니다.
- 인스턴스가 없는 맵은 `(배치 안 됨)`으로 보입니다. `:inst 맵 이름`으로 주소에 놓습니다. CSV에서 `addressmap`의 `Offset`을 비워 두면 이렇게 불러옵니다.
- 절대 주소는 최상위의 `base` 하나뿐이고, 나머지는 모두 상대 오프셋입니다. `base`는 최상위 행의 `OFF` 열에서 고칩니다.
- `CHK` 열에 문제가 표시됩니다. `:problems`로 전체 목록을 봅니다.

값이 틀린 파일도 열립니다. 읽을 수 없는 값은 적힌 그대로 빨갛게 보이고, 그 칸을 고치면 오류가 사라집니다. 고치다 말고 저장해도 남은 값은 그대로입니다. 오류가 있는 동안에는 코드를 생성하지 않습니다.

## 자주 쓰는 키

전체 목록은 프로그램에서 `?`를 누르면 나옵니다.

| 키 | 동작 |
|---|---|
| `h` `j` `k` `l` | 이동 |
| `gg` / `G` | 맨 위 / 맨 아래 |
| `Enter`, `zR` / `zM` | 접기·펼치기, 모두 펼치기 / 모두 접기 |
| `]e` / `[e` | 다음 / 이전 문제로 이동 |
| `]v` / `[v` | 다음 / 이전 뷰(주소, RTL, FW, 검증 등) |
| `gc` | 보일 열 고르기 |
| `K` | 현재 행의 모든 속성 보기 |
| `i` / `c` | 칸 편집 / 칸의 값을 새로 입력 |
| `E` | 창을 띄워 긴 설명 편집. `Enter` 확정, `Shift-Enter`(안 되면 `Ctrl-J`) 줄바꿈 |
| `o` | 레지스터나 필드 추가 |
| `dd` / `yy` / `p` | 행 삭제 / 복사 / 붙여넣기 |
| `V` / `v` | 행 선택 / 블록 선택. 선택한 뒤 `c`를 누르면 한꺼번에 바꿉니다 |
| `Tab` | 셀 단위와 문자 단위 바꾸기 |
| `u` / `Ctrl-r` | 실행 취소 / 다시 실행 |
| `.` | 마지막 변경 반복 |
| `/`, `n` / `N` | 찾기, 다음 / 이전 결과 |
| `:` 다음 `↑` / `↓` | 전에 쓴 명령 다시 부르기 |

## 자주 쓰는 명령

| 명령 | 동작 |
|---|---|
| `:w`, `:w 이름` | 저장, 이름을 정해 처음 저장 |
| `:e 파일.reg.yaml` | 다른 IP 파일 열기 |
| `:q`, `:q!`, `:wq` | 종료, 버리고 종료, 저장하고 종료 |
| `:newmap 이름 크기` | 빈 맵 만들기 |
| `:renmap 새이름` | 현재 맵의 이름 바꾸기 |
| `:dropkeys` | 파일에 잘못 들어간 키 지우기 |
| `:inst 맵 이름 [@주소] [dim=N stride=X]` | 인스턴스 추가. `dim`을 주면 배열이 됩니다 |
| `:set 열=값` | 선택한 행의 값을 한꺼번에 바꾸기. 예: `:set SW=RO` |
| `:shift ±크기`, `:seq 시작 [간격]` | 주소 밀기, 오프셋을 차례로 매기기 |
| `:%s/찾을말/바꿀말/g` | 전체에서 찾아 바꾸기 |
| `:filter 조건` | 조건에 맞는 행만 보기. `:nofilter`로 해제합니다 |
| `:check`, `:problems` | 다시 검사, 문제 목록 |
| `:diff` | 저장한 뒤 바뀐 내용 보기 |
| `:export 파일.csv`, `:import 파일.csv` | CSV로 내보내기, CSV로 새 IP 만들기 |
| `:export 파일.html` | 펌웨어용 HTML 문서로 내보내기 |
| `:gen`, `:gen!` | 현재 맵의 C 헤더 미리보기, 설정한 파일 모두 생성 |

`:e`, `:import`, `:export` 뒤에서 `Tab`을 누르면 파일 이름을 고를 수 있습니다. 상대 경로는 열려 있는 IP 파일이 있는 폴더를 기준으로 합니다.

필터 조건의 예는 다음과 같습니다. 공백으로 여러 개를 적으면 모두 만족하는 행만 보입니다.

| 조건 | 보이는 행 |
|---|---|
| `CTRL` | 이름에 `CTRL`이 들어간 것 |
| `acc:W1C` | 접근 권한이 `W1C`인 필드 |
| `in:uart*` | `uart`로 시작하는 인스턴스 안 |
| `err:` | 문제가 있는 것 |
| `chg:` | 저장한 뒤 바뀐 것 |

## CSV와 엑셀

첫 행에는 `Identifier`, `Type`, `Offset`, `Position`, `Access` 같은 정해진 열 이름을 씁니다. 순서는 자유입니다.

```csv
Identifier,Type,Offset,Position,Access,Reset Value,Description
uart,addressmap,0x1000,,,,직렬 통신
CTRL,register,0x0,,,,제어 레지스터
EN,configuration,,[0],RW,0x1,블록 활성
MODE,configuration,,[2:1],RW,0x0,동작 모드
```

열의 뜻과 값을 적는 법은 [spreadsheet-column-reference.md](spreadsheet-column-reference.md)에 있습니다. CSV는 UTF-8로 저장해야 합니다.

```bash
regforge import uart.csv --out peri.reg.yaml --base 0x40000000
regforge export csv peri.reg.yaml out.csv
regforge export sheet peri.reg.yaml out.xlsx
```

- `import`는 `.csv`와 `.xlsx`를 모두 읽습니다. 읽을 수 없는 칸은 적힌 그대로 가져오므로 연 뒤에 고치면 됩니다. 오프셋과 리셋 값은 `0x10`처럼 `0x`를 붙여야 합니다.
- `--dedupe`를 붙이면 내용이 같은 맵을 하나로 합칩니다.
- `--cols NAME,BITS,OUT`을 붙이면 고른 열만 적은 순서대로 내보냅니다. 화면의 열 이름이나 시트의 라벨(`"Output Port"`)로 적습니다.
- `--flat`을 붙이면 `Identifier`, `Input Value`, `Output Port`, `Load Enable`의 대괄호를 밑줄로 바꿉니다. `test[0][2][4:0]`은 `test_0_2_4_0`이 됩니다. 이렇게 만든 파일은 다른 도구에 넘기는 용도이며, 다시 가져오면 배열이 살아나지 않습니다.
- `--maps`를 붙이면 인스턴스로 펼치지 않고 맵마다 한 번만 내보냅니다. `Identifier`는 맵 이름이고, 맵에는 주소가 없으므로 `Offset`은 비어 있습니다.
- 편집 화면에서는 `:export out.csv cols=NAME,BITS,OUT flat maps`처럼 적습니다.
- `--maps` 없이 내보내면 배열은 인스턴스 여러 개로 풀립니다. 원본은 항상 YAML 파일로 관리하세요.

## 펌웨어용 HTML 문서

```bash
regforge export html peri.reg.yaml peri.html
```

파일 하나로 되어 있어 그대로 건네면 되고, 인터넷 없이 브라우저에서 열립니다.

- 이름, 설명, 주소(`0x40010004`)로 레지스터를 찾습니다. 인스턴스 목차와 접근 방식으로 좁힐 수 있고, 레지스터마다 링크가 있습니다.
- 필드에 값을 넣으면 쓸 주소와 레지스터 전체 값이 나옵니다. 누르면 복사됩니다.
- 읽은 값을 넣으면 필드별로 풀어 주고, 넣지 않은 필드는 그 값을 유지하도록 계산합니다. `W1C`처럼 쓰는 방식이 다른 필드도 건드리지 않습니다.
- 자동으로 유지할 수 없는 필드(쓰기 전용, 리셋 값 미지정 등)는 이유와 함께 알려 줍니다.

검사 오류가 있으면 만들지 않습니다.

## 코드 생성

IP 파일과 같은 폴더나 그 위 폴더에 공용 설정 `regforge.yaml`을 두고, 만들 파일을 `outputs`에 적습니다.

```yaml
version: 1

rtl:                       # RTL을 생성할 때만 필요합니다. 값은 프로젝트에 맞게 바꾸세요
  bus: { protocol: apb }
  clock: { port: pclk }
  reset: { port: rst_n, active: low, timing: async }
  port_name: "{reg_lower}_{name_lower}"
  input_affix: { prefix: "", suffix: _i }
  output_affix: { prefix: "", suffix: _o }
  sync: two_stage

outputs:
  - { kind: c_header, out: "out/{ip}_{map}_regs.h", per: map }
  - { kind: c_header, out: "out/{ip}_base.h", per: ip }
  - { kind: sv_regblock, out: "out/{map}_regs.sv", per: map }
  - { kind: uvm_ral, out: "out/{ip}_ral.sv" }
  - { kind: csv, out: "out/{ip}.csv" }
  - { kind: html, out: "out/{ip}.html" }
```

```bash
regforge check peri.reg.yaml
regforge gen peri.reg.yaml
```

| `kind` | 만드는 것 |
|---|---|
| `c_header` | C 헤더. `per: map`은 맵별 레지스터 정의, `per: ip`는 인스턴스 주소 |
| `sv_regblock` | SystemVerilog 레지스터 블록 |
| `uvm_ral` | UVM 레지스터 모델 |
| `csv` | 레지스터 맵 시트 |
| `html` | 펌웨어용 HTML 문서 |

- 검사 오류가 하나라도 있으면 아무 파일도 만들지 않습니다.
- `--only c_header`처럼 한 종류만 만들 수 있습니다.
- `regforge check`는 오류가 있으면 종료 코드 1을 돌려주므로 CI에서 쓸 수 있습니다.
- UVM 모델은 아직 UVM 시뮬레이터에서 컴파일해 보지 않았습니다. 생성된 RTL도 쓰기 전에 검토하세요.

## 명령줄 요약

| 명령 | 동작 |
|---|---|
| `regforge [파일]` | 화면으로 열기. 파일이 없으면 빈 화면 |
| `regforge new 이름.reg.yaml` | 빈 IP 파일 만들기 |
| `regforge check 파일...` | 검사만 하기. `--json`도 됩니다 |
| `regforge import 원본 --out 이름.reg.yaml` | 엑셀이나 CSV 가져오기 |
| `regforge export sheet\|csv\|html 파일 출력` | 내보내기. `sheet`와 `csv`는 `--cols`로 열을 고르고 `--flat`으로 대괄호를 밑줄로 바꾸며 `--maps`로 맵마다 한 번만 내보냄 |
| `regforge gen 파일` | 코드 생성 |

자세한 옵션은 `regforge import --help`처럼 확인합니다.

## 개발

고친 코드가 바로 반영되도록 저장소를 받아 `-e`로 설치합니다.

```bash
git clone https://github.com/ezbysm/reg-forge.git
cd reg-forge
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
pytest -q -n 4
ruff check regforge tests
```

- [regforge-tui-spec.html](regforge-tui-spec.html): 화면, 파일 형식, 검사 규칙, 생성기의 사양
- [spreadsheet-column-reference.md](spreadsheet-column-reference.md): 레지스터 맵 포맷의 사양
- [docs/decisions.md](docs/decisions.md): 사양에 없어서 따로 정한 것
