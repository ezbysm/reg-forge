# 레지스터 맵 스프레드시트: 컬럼과 데이터 타입 레퍼런스

레지스터 맵을 적는 스프레드시트의 열과 셀 값 문법을 정한 **우리 포맷의 사양**이다.

- **[해석]** 따로 정한 세부 규칙. 필요하면 바꿀 수 있다.

## 목차

1. [행과 열의 기본 규칙](#1-행과-열의-기본-규칙)
2. [컬럼 사전](#2-컬럼-사전)
3. [데이터 타입](#3-데이터-타입)
4. [Access 값 전체](#4-access-값-전체)
5. [같은 정보를 담는 열](#5-같은-정보를-담는-열)
6. [참조 파서](#6-참조-파서)

---

## 1. 행과 열의 기본 규칙

첫 행은 컬럼 라벨이고, 열의 순서는 자유다. `Identifier`와 `Type` 열은 필수이며, 한 행은 `Type` 값이 가리키는 객체 하나를 정의한다.

**부모-자식 관계**는 행 순서로 정한다: register 행은 바로 앞의 addressmap에, field 행은 바로 앞의 register에 속한다. **[해석]**

---

## 2. 컬럼 사전

이 포맷이 정의하는 열은 14개다. 그 밖의 라벨은 사용자 속성(attribute) 열로 쓸 수 있고, 값은 문자열이다. 값이 있는 셀마다 해당 객체에 속성이 하나 붙는다. 그중 형식과 동작이 정해진 사용자 속성 3개는 [2.8](#28-사용자-속성)에 있다.

- **타입**은 [3장](#3-데이터-타입)으로 연결된다.
- **입력 예**는 타입을 보여 주려고 만든 값이다.
- **적용 객체**에 `*`가 있으면 열 설명에서 추론한 것이다.

### 2.1 객체 정의

| 라벨 | 타입 | 입력 예 | 의미 | 적용 객체 |
|---|---|---|---|---|
| `Identifier` | [Identifier](#identifier) | `ctrl`, `key[127:96]`, `test[3][4]` | 객체 식별자. field에는 배열 번호와 비트 구간을 붙일 수 있다 | 모든 객체 |
| `Type` | [Type](#38-type) | `register` | 이 행이 정의하는 객체의 종류 | 모든 객체 |

### 2.2 주소와 배치

| 라벨 | 타입 | 입력 예 | 의미 | 적용 객체 |
|---|---|---|---|---|
| `Offset` | [Hexadecimal](#hexadecimal) | `0x3c` | 객체 offset. 바이트 단위 | addressmap, register |

### 2.3 폭과 비트 위치

| 라벨 | 타입 | 입력 예 | 의미 | 적용 객체 |
|---|---|---|---|---|
| `Position` | [Position](#position) | `[7:0]` | field의 비트 범위 | field |

register 크기와 word 크기는 시트에 적지 않는다. 둘은 같은 값이며, [전역 설정](#29-전역-설정)으로 정한다.

### 2.4 소프트웨어 접근

| 라벨 | 타입 | 입력 예 | 의미 | 적용 객체 |
|---|---|---|---|---|
| `Access` | [Access](#access) | `RW`, `W1C` | 소프트웨어의 읽기·쓰기 권한과 부수효과 | addressmap, register, field* |
| `Hardware Volatile` | [Volatile](#volatile) | `true` | 소프트웨어가 접근하는 사이에 값이 바뀔 수 있는지 | register, field* |

### 2.5 리셋

| 라벨 | 타입 | 입력 예 | 의미 | 적용 객체 |
|---|---|---|---|---|
| `Reset Value` | [Binary 또는 Hexadecimal](#binary-또는-hexadecimal) | `0x3c` | 리셋 값 | register, field |
| `Return To Zero` | [Boolean](#boolean) | `true` | field 값이 0으로 되돌아가는지 | field |

### 2.6 field와 하드웨어의 연결

| 라벨 | 타입 | 입력 예 | 의미 | 적용 객체 |
|---|---|---|---|---|
| `Input Value` | [Net](#36-port-계열) | `port:` | 하드웨어가 field에 넣는 값 | field |
| `Output Port` | [Port](#36-port-계열) | `port: enable_o`, `port: ctrl[7:4]` | field 값을 내보내는 포트 | field |
| `Load Enable` | [NetWithActive](#36-port-계열) | `port activelow:` | 하드웨어 입력을 field에 싣는 enable | field |
| `Clock Domain` | [Port](#36-port-계열) | `port: clk_core` | field의 클럭 도메인 | field |

`Clock Domain`이 비어 있으면 버스 클럭을 쓴다.

같은 클럭에 소프트웨어 쓰기와 하드웨어 입력이 겹치면 **하드웨어 입력이 저장된다.** 모든 field에 적용하는 규칙이다. 읽을 때 clear나 set되는 부수효과와 겹칠 때도 같다. **[해석]**

`Access`가 쓰기 가능한 값인데 `Input Value`만 있고 `Load Enable`이 없으면 **오류**다. 하드웨어 입력이 매 클럭 들어와 소프트웨어가 쓴 값이 저장되지 않기 때문이다.

### 2.7 설명과 메타데이터

| 라벨 | 타입 | 입력 예 | 의미 | 적용 객체 |
|---|---|---|---|---|
| `Title` | [String](#string) | `제어 레지스터` | 문서용 제목 | 모든 객체 |
| `Description` | [String](#string) | `동작을 제어한다.` | 문서용 설명 | 모든 객체 |

### 2.8 사용자 속성

이 포맷에서 추가한 속성이다.

| 라벨 | 타입 | 입력 예 | 의미 | 적용 객체 |
|---|---|---|---|---|
| `Mux Selection` | [Mux Selection](#mux-selection) | `port: tx_sel[1:0]`, `port: tx_sel1[1:0], port: tx_sel0[2:0]` | 배열로 나열한 field 중 하나를 골라 출력 포트로 내보내는 선택 신호 | field |
| `Override Enable` | [Override Enable](#override-enable) | `port: ovr_en`, `field: dbg.ovr_en` | 1이면 field 값 대신 `Override Value`를 출력한다 | field |
| `Override Value` | [Override Value](#override-value) | `port: ovr_val`, `field: dbg.ovr_val` | 대신 출력할 값 | field |

### 2.9 전역 설정

아래 값은 시트에 적지 않고 프로그램의 전역 설정으로 정한다.

| 설정 | 정하는 것 |
|---|---|
| register 크기 | register의 비트 폭. word 크기도 같은 값이다 |
| 버스 | 버스 프로토콜과 버스 포트의 이름 |
| 버스 클럭 | 클럭 포트의 이름. `Clock Domain`이 비어 있는 field가 쓰는 클럭이다 |
| 리셋 | 리셋 신호의 이름, active 레벨, 동기 또는 비동기 |
| 포트 이름 규칙 | 상위 객체의 이름을 넣을지, 입력·출력 포트의 접두사와 접미사 |
| 동기화 방식 | `Clock Domain`이 버스 클럭과 다른 field에 쓰는 동기화 회로 |

---

## 3. 데이터 타입

라벨과 정해진 값(`Type`, `Access`, `true`/`false`, `port`, `field` 등)은 대소문자를 구분하지 않는다. 식별자는 구분한다.

셀 값은 앞뒤 공백을 없앤 뒤 해석한다. 값을 감싼 큰따옴표는 CSV의 인용 부호이며 값의 일부가 아니다. **[해석]**

### 3.1 타입 요약

| 타입 | 받는 값 | 파싱 결과 | 빈 셀 |
|---|---|---|---|
| [Integer](#integer) | `12`, `0x1F`, `0b101`, `8'hFF` | 0 이상의 정수 | 미지정 |
| [Hexadecimal](#hexadecimal) | `0x3c` | 0 이상의 정수 | 미지정 |
| [Binary 또는 Hexadecimal](#binary-또는-hexadecimal) | `0x3c`, `0b111100` | 0 이상의 정수 | 미지정 (0이 아니다) |
| [Position](#position) | `[7:0]`, `7:0`, `[0]` | (msb, lsb) | 미지정 |
| [Boolean](#boolean) | `true`, `false` | 참/거짓 | `false` |
| [Volatile](#volatile) | `0`, `1`, `true`, `false`, `calculate` | 참/거짓/계산 | 미지정 |
| [Access](#access) | `RW`, `RO`, `W1C` … | 읽기·쓰기 요소 5개 | 미지정 |
| [Port 계열](#36-port-계열) 3종 | `port: x`, `port: x[7:4]`, `port: x[0][7:0]`, `field: r.f`, `number: 3` … | (종류, 수식어, 인자, 포트의 (배열 번호들, 비트 구간)) | 연결 없음 |
| [Identifier](#identifier) | `control_register`, `key[127:96]`, `test[3][4]` | 이름, 배열 번호들, 비트 구간 | 미지정 |
| [String](#string) | 자유 텍스트 | 문자열 | 미지정 |
| [Type](#38-type) | `addressmap`, `register`, `configuration`, `status`, `constant` | 객체 종류 | 오류 |
| [Mux Selection](#mux-selection) | `port: a[1:0], port: b[0][2:0]` | (이름, 배열 번호들, 비트 구간)의 목록 | 선택 없음 |
| [Override Enable](#override-enable) | `port: x`, `field: r.f` | (종류, 이름 또는 경로, (배열 번호들, 비트 구간)) | override 없음 |
| [Override Value](#override-value) | `port: x`, `field: r.f` | (종류, 이름 또는 경로, (배열 번호들, 비트 구간)) | override 없음 |

빈 셀이 "미지정"이면 0이나 빈 문자열로 바꾸지 말고 "값 없음"으로 남긴다. **[해석]**

### 3.2 숫자

#### Integer

| 형식 | 쓰는 법 | 예 | 값 |
|---|---|---|---|
| 10진수 | 숫자만 | `12` | 12 |
| 16진수 | `0x` + 16진 숫자 | `0x1F` | 31 |
| 2진수 | `0b` + 0과 1 | `0b101` | 5 |
| Verilog 리터럴 | 비트 폭 + `'` + 진법(`b` `d` `h` `o`, 대문자 가능) + 숫자 | `8'hFF` | 255 |

- 음수와 소수는 없다.
- 16진수에는 A–F를 쓸 수 있다. `number: 0`처럼 0이 필요한 곳이 있으므로 10진수 `0`도 허용한다. **[해석]**
- Verilog 리터럴은 숫자가 진법에 맞고 값이 비트 폭 안에 들어가야 한다. `4'hFF`는 오류다. **[해석]**
- 이 타입을 직접 쓰는 열은 없고, [Port 계열](#36-port-계열)의 `number:` 인자에 쓰인다.

#### Hexadecimal

`0x`로 시작하는 16진수만 받는다. 예: `0x3c`. 접두사 없는 `3c`나 10진수 `60`은 받지 않는다.

- 대문자 숫자(`0x3C`)와 앞자리 0(`0x003c`)을 허용한다. **[해석]**
- 사용 열: `Offset`.

#### Binary 또는 Hexadecimal

`0x` 16진수 또는 `0b` 2진수를 받는다. 예: `0x3c`, `0b111100`. Integer와 달리 10진수와 Verilog 리터럴은 받지 않는다.

- 값은 field 폭이나 register 크기 안에 들어가야 한다. **[해석]**
- 빈 셀은 "리셋 값이 정해지지 않음"이며 `0x0`과 다르다. **[해석]**
- 사용 열: `Reset Value`.

### 3.3 위치

#### Position

field가 차지하는 비트 범위. `MSB:LSB`를 콜론으로 구분하고, 대괄호는 생략할 수 있다.

| 입력 | msb | lsb | 폭 |
|---|---|---|---|
| `[7:0]` | 7 | 0 | 8 |
| `7:0` | 7 | 0 | 8 |
| `[0]` | 0 | 0 | 1 |

- 단일 비트는 `[0]`처럼 콜론 없이 받는다. **[해석]**
- 최하위 비트가 0번이다. 따라서 msb ≥ lsb여야 한다. **[해석]**
- 전역 설정으로 정한 register 크기를 넘을 수 없다. 더 넓은 field는 [나눠 적는다](#register보다-넓은-field).
- 사용 열: `Position`.

### 3.4 참/거짓 계열

두 타입은 비슷해 보이지만 받는 값과 빈 셀의 의미가 다르다.

#### Boolean

`true` 또는 `false`. **빈 셀은 `false`**다. `0`과 `1`은 받지 않는다. 사용 열: `Return To Zero`.

#### Volatile

`0`, `1`, `true`, `false`, `calculate`. `0`은 `false`, `1`은 `true`와 같다. **[해석]** `calculate`는 `Input Value`가 적혀 있으면 참, 아니면 거짓이다. register 행에서는 그 안의 field 중 하나라도 `Input Value`가 있으면 참이다. **[해석]** 사용 열: `Hardware Volatile`.

### 3.5 접근 권한 계열

#### Access

소프트웨어 접근을 문자열 하나로 나타낸다. 값 하나에 다섯 가지 정보가 들어 있으므로 나눠서 저장하는 것이 좋다. **[해석]**

| 요소 | 가능한 값 |
|---|---|
| 읽기 가능 | 예 / 아니요 |
| 읽기 부수효과 | 없음 / clear / set |
| 쓰기 가능 | 예 / 아니요 |
| 쓰기 기능 | 일반 / clear / set / 1-clear / 1-set / 1-toggle / 0-clear / 0-set / 0-toggle |
| 한 번만 쓰기 | 예 / 아니요 |

- **UVM의 접근 이름 25개**를 쓴다. 전체 값은 [4장](#4-access-값-전체)에 있다.
- 예를 들어 `W1SRC`는 "읽으면 clear되고, 1을 쓴 비트가 set된다"는 뜻이다.
- "1-clear"는 1을 쓴 비트가 clear되는 것이고, "clear"는 쓰는 값과 상관없이 clear되는 것이다. **[해석]**
- `W1C`, `W1S`처럼 `W`로 시작하는 값도 대부분 읽을 수 있다. 읽을 수 없는 값은 `WO`, `WOC`, `WOS`, `WO1`뿐이다.

### 3.6 Port 계열

신호 연결을 나타내는 세 타입이다. 모두 `종류 수식어: 인자` 꼴이고, 받는 조합만 다르다. **빈 셀은 연결 없음**이다. 단, `Clock Domain`은 비어 있으면 버스 클럭을 쓴다.

| 입력 | 의미 | Port | Net | NetWithActive |
|---|---|:-:|:-:|:-:|
| `port:` | 포트를 만든다. 이름은 자동 | ○ | ○ | ○ |
| `port: name` | basename이 `name`인 포트를 만든다 | ○ | ○ | ○ |
| `port: name[7:4]` | 포트 `name`의 비트 7:4에 연결. `Clock Domain`에는 쓸 수 없다 | ○ | ○ | ○ |
| `port: name[0]` | 1비트 신호면 포트 `name`의 0번 비트, 여러 비트 신호면 [배열 포트](#배열-포트)의 0번 원소에 연결 | ○ | ○ | ○ |
| `port activelow:` | active low 포트 | | | ○ |
| `port activelow: name` | 이름을 지정한 active low 포트. 비트 구간도 붙일 수 있다 | | | ○ |
| `field: reg1.field1` | 다른 field의 값에 연결 | | ○ | ○ |
| `field: field1` | 같은 register 안의 다른 field에 연결. [Override Enable](#override-enable)과 [Override Value](#override-value)에서는 같은 addressmap 안의 field | | ○ | ○ |
| `field: key` | [나눠 적은 field](#register보다-넓은-field) 전체에 연결 | | ○ | ○ |
| `field activelow: reg1.field1` | 다른 field에 active low로 연결 | | ○ | ○ |
| `number: 3` | 정수 상수에 연결 | | ○ | ○ |

세부 규칙:

- `port:`에서 이름은 최종 포트 이름이 아니라 **basename**이다. 최종 이름은 [전역 설정](#29-전역-설정)의 이름 규칙을 적용해 만든다.
- `port:`만 적으면 active high로 본다. **[해석]**
- `number:`의 인자는 [Integer](#integer)와 같은 네 형식을 받는다.
- **같은 register 안의 field를 가리킬 때는 register 이름을 생략할 수 있다.** 다른 register의 field는 `register.field`로 적는다. `Override Enable`과 `Override Value`에서는 다른 register의 field도 이름만 적을 수 있다. 규칙은 [Override Enable](#override-enable)에 있다.
- 이름만 적은 것이 같은 register의 field이면서 나눠 적은 field의 이름이기도 하면 어느 쪽인지 알 수 없으므로 오류다. `register.field`로 적는다.
- 여러 register에 나눠 적은 field에 `field: 이름`을 적으면 register마다 다른 field를 가리킬 수 있다. 같은 값이어야 하는 열(`Override Enable`, `Override Value`)에서는 가리키는 field가 같아야 한다.
- 교차 참조는 아직 나오지 않은 행을 가리킬 수 있다. 시트를 모두 읽은 뒤에 연결한다. **[해석]**
- 콜론 뒤의 공백은 있어도 되고 없어도 된다. **[해석]**

포트의 비트 구간:

`port: 이름[msb:lsb]`는 포트의 한 부분에 연결한다. 한 비트는 `이름[3]`으로 적는다. **이름이 같은 구간들은 RTL에서 포트 하나로 합친다.**

| Identifier | Position | Output Port |
|---|---|---|
| `mode` | `[3:0]` | `port: ctrl[3:0]` |
| `speed` | `[7:4]` | `port: ctrl[7:4]` |

위의 두 field는 출력 포트 `ctrl[7:0]` 하나로 나간다. `Input Value`, `Load Enable`, `Override Enable`, `Override Value`도 같다. 이 네 열은 모두 입력 포트이므로 서로 한 포트를 나눠 쓸 수 있다.

- 구간의 폭은 연결하는 신호의 폭과 같아야 한다. `Load Enable`과 `Override Enable`은 1비트다. [나눠 적은 field](#register보다-넓은-field)와 배열은 조각마다 자기 폭의 구간을 적거나, 모든 조각에 전체 폭의 구간을 똑같이 적는다.
- 0번 비트부터 가장 큰 비트까지 같은 addressmap 안에 빠짐없이 적혀 있어야 한다.
- 출력 포트의 비트는 겹칠 수 없다. 입력 포트는 같은 비트를 여러 field가 받아도 된다.
- 한 포트를 구간을 적은 것과 적지 않은 것으로 섞어 쓸 수 없다.

사용 열:

| 타입 | 열 |
|---|---|
| Port | `Clock Domain`, `Output Port` |
| Net | `Input Value` |
| NetWithActive | `Load Enable` |

#### 배열 포트

`Input Value`, `Output Port`, `Override Value`에서 **여러 비트 신호에 번호만 붙이면 배열 번호**다. 이름이 같은 원소들은 RTL에서 배열 포트 하나로 합친다. field 이름에서 [구간을 생략한 배열](#구간을-생략한-배열)과 같은 규칙이다.

| Identifier | Position | Input Value | 같은 뜻 |
|---|---|---|---|
| `coef_a` | `[7:0]` | `port: i_store[0]` | `port: i_store[0][7:0]` |
| `coef_b` | `[15:8]` | `port: i_store[1]` | `port: i_store[1][7:0]` |

위의 두 field는 입력 포트 `i_store[1:0][7:0]` 하나에서 값을 받는다.

- 구간까지 적으면 마지막 대괄호가 비트 구간이고, 그 앞은 모두 배열 번호다. 번호는 `i_store[1][0]`처럼 몇 개든 붙일 수 있다.
- 1비트 신호에서는 마지막 번호가 비트 위치다. `port: en[3]`은 포트 `en`의 3번 비트이고, `port: en[1][3]`은 1번 원소의 3번 비트다. `Load Enable`과 `Override Enable`은 항상 1비트다.
- 배열의 모든 원소가 같은 addressmap 안에 적혀 있어야 한다. 번호는 0부터 가장 큰 번호까지다.
- 모든 원소는 번호의 개수와 폭이 같아야 한다. 원소 하나를 `[0][3:0]`, `[0][7:4]`처럼 나눠 적을 수도 있으며, 비트의 규칙은 원소마다 위와 같다.
- [나눠 적은 field](#register보다-넓은-field)와 배열의 모든 조각에 같은 번호를 적으면, 이어 붙인 전체가 원소 하나다. 조각이 모두 1비트면 저마다 그 비트에 연결한다. **[해석]**

### 3.7 문자열 계열

#### Identifier

"유효한 식별자"라고만 정의되어 있고 문법은 없다. 예: `control_register`. HDL과 C에서 모두 쓸 수 있도록 영문자나 `_`로 시작하고 영문자, 숫자, `_`만 쓰는 것으로 정한다. **[해석]**

한 register 안에서 같은 `Identifier`를 두 번 쓰면 오류다. 단, 예약 영역을 나타내는 `reserved`는 여러 번 써도 된다.

#### register보다 넓은 field

register 크기를 넘는 field는 여러 register에 나눠 적는다. 각 조각의 `Identifier`에 **전체 field에서 차지하는 비트 구간**을 붙인다. 이 포맷에서 추가한 표기다.

32비트 register에 128비트 field `key`를 적으면 다음과 같다.

| Identifier | Type | Offset | Position |
|---|---|---|---|
| `key_0` | `register` | `0x10` | |
| `key[31:0]` | `configuration` | | `[31:0]` |
| `key_1` | `register` | `0x14` | |
| `key[63:32]` | `configuration` | | `[31:0]` |
| `key_2` | `register` | `0x18` | |
| `key[95:64]` | `configuration` | | `[31:0]` |
| `key_3` | `register` | `0x1c` | |
| `key[127:96]` | `configuration` | | `[31:0]` |

- `Identifier`의 구간은 전체 field에서의 위치이고, `Position`은 그 조각이 놓이는 register 안에서의 위치다. 두 폭은 같아야 한다.
- 이름이 같은 조각들은 하나의 field다. 0번 비트부터 최상위 비트까지 빈 구간 없이 채워야 하며, 구간이 비거나 겹치면 오류다. 배열 번호가 붙은 field는 [Mux Selection](#mux-selection)의 검사 규칙을 따른다.
- 모든 조각에 같은 `Input Value`나 `Output Port`를 적으면, RTL 포트는 조각마다 만들지 않고 전체 폭으로 하나만 만든다. 위의 예에서는 `key[127:0]`이다.
- **`Input Value`, `Load Enable`, `Output Port`는 조각마다 다르게 적을 수 있다.** 이때는 조각마다 따로 연결하며, 포트의 폭은 그 조각의 폭과 같아야 한다. 포트에서의 위치는 이름의 구간과 달라도 된다.

  | Identifier | Position | Input Value |
  |---|---|---|
  | `test[31:0]` | `[31:0]` | `port: in[31:0]` |
  | `test[47:32]` | `[15:0]` | `port: in[47:32]` |

  위의 예는 입력 포트 `in[47:0]` 하나가 된다. `Input Value`와 `Output Port`를 일부 조각에만 적으면 오류다.
- `Clock Domain`, `Override Enable`, `Override Value`는 모든 조각에서 같아야 한다. `Override Value`의 폭은 전체 field의 폭에 맞춘다. **[해석]**
- 다른 field에서 전체를 가리킬 때는 register 이름 없이 `field: key`로 적는다.
- 구간은 field 행에만 붙일 수 있다.
- 한 비트짜리 조각은 `Position`과 마찬가지로 `key[32]`처럼 적는다.

#### 배열 field

`Identifier`에 대괄호를 여러 개 붙이면 배열이 된다. **마지막 대괄호는 비트 구간**이고, 그 앞의 대괄호는 모두 배열 번호다. 배열 번호는 몇 개든 붙일 수 있다. 이것도 이 포맷에서 추가한 표기다.

| 입력 | 이름 | 배열 번호 | 비트 구간 |
|---|---|---|---|
| `key[127:96]` | `key` | 없음 | 127:96 |
| `test[3][4]` | `test` | 3 | 4 |
| `test[3][4:0]` | `test` | 3 | 4:0 |
| `gain[1][2][7:0]` | `gain` | 1, 2 | 7:0 |

- `test[3][4]`부터 `test[3][0]`까지 1비트 field 5개로 적는 것과, `test[3][4:0]` 하나로 적는 것은 같은 뜻이다. **[해석]**
- 배열 번호에는 숫자 하나만 쓴다. `test[3:0][4:0]`처럼 구간을 쓸 수 없다. **[해석]**
- 비트 구간의 폭은 `Position`의 폭과 같아야 한다. 아래의 [구간을 생략한 배열](#구간을-생략한-배열)은 예외다.
- [Mux Selection](#mux-selection)의 선택 신호는 **뒤쪽 배열 번호**를 고른다. 고르지 않은 앞 번호는 출력 포트의 차원이 된다. `Mux Selection`이 없으면 모든 번호가 차원이다.
- 한 배열의 모든 field는 대괄호 수가 같아야 한다.

`gain[1][2][7:0]`처럼 적은 배열에서 두 번호가 모두 0–2일 때의 출력 포트다.

| Mux Selection | 고르는 것 | 출력 포트 |
|---|---|---|
| 없음 | 없음 | `gain[2:0][2:0][7:0]` |
| `port: a[1:0]` | `a`가 두 번째 번호 | `gain[2:0][7:0]` |
| `port: a[1:0], port: b[1:0]` | `a`가 첫 번째, `b`가 두 번째 번호 | `gain[7:0]` |

`Mux Selection`이 없는 배열:

- 모든 field에 같은 `Input Value`를 적으면 그 포트도 출력 포트와 같은 모양이다. field마다 다르게 적으면 따로 연결한다.
- 번호는 0부터 빠짐없이 한 번씩 있어야 하고, 번호마다 비트가 모두 있어야 한다.
- 같은 값을 적어야 하는 열과 다르게 적을 수 있는 열은 [나눠 적은 field](#register보다-넓은-field)와 같다. `field: 이름`은 전체를 이어 붙인 값이고 번호가 모두 0인 field가 가장 아래 비트다. `Override Value`와 `number:`의 폭도 전체 폭에 맞춘다.

#### 구간을 생략한 배열

`Position`이 2비트 이상인 field는 비트 구간을 생략하고 번호만 붙일 수 있다. 이때는 **대괄호가 모두 배열 번호**이고, field 전체가 배열의 한 칸이다. `Mux Selection`이 있어도 같다.

| Identifier | Position | 같은 뜻 | Mux Selection이 없을 때의 출력 포트 |
|---|---|---|---|
| `tx_gear[0]`, `tx_gear[1]` | 3비트씩 | 없음 | `tx_gear[1:0][2:0]` |
| `t[0][0]` … `t[1][1]` | 3비트씩 | `t[0][0][2:0]` … `t[1][1][2:0]` | `t[1:0][1:0][2:0]` |

- 모든 field의 폭이 같아야 한다.
- 1비트 field의 마지막 번호는 비트 위치다. `key[0]`과 `key[1]`의 포트는 `key[1:0]`이고, `t[0][0]`부터 `t[1][1]`까지의 포트는 `t[1:0][1:0]`이다.
- 같은 이름의 field 중 하나라도 `[7:0]`처럼 구간을 적었으면 마지막 대괄호는 모두 비트 구간이다.

#### String

공백을 포함한 자유 텍스트다. `Description`에는 줄바꿈을 쓸 수 있고, 줄바꿈은 문단 구분이다.

`Title`과 `Description` 열에는 US-ASCII 밖의 문자(한글 등)를 쓸 수 있고, 나머지 대부분의 열은 US-ASCII로 제한된다. 한글을 쓰려면 UTF-8이어야 한다.

### 3.8 Type

행이 정의하는 객체의 종류다.

| 값 | 객체 |
|---|---|
| `addressmap` | addressmap |
| `register` | register |
| `configuration` | field. 소프트웨어가 설정하는 값 |
| `status` | field. 하드웨어가 알려 주는 상태 |
| `constant` | field. 바뀌지 않는 값 |

이 문서에서 "field 행"은 `configuration`, `status`, `constant` 행을 말한다.

### 3.9 사용자 속성의 타입

#### Mux Selection

`port:` 뒤에 선택 신호를 적는다. 둘 이상이면 신호마다 `port:`를 붙이고 쉼표로 구분한다. `port: a[1:0], b[1:0]`처럼 뒤쪽 신호의 `port:`를 생략하면 오류다.

- **모든 선택 신호에 비트 폭을 `[msb:lsb]`로 적어야 한다.** 다른 열의 `port:`와 다른 특별한 규칙이다. 1비트 신호도 `sel[0:0]`으로 적는다.
- 선택 신호에도 배열 번호를 붙일 수 있다. `i_tx_gear[0][2:0]`은 포트 `i_tx_gear`의 0번 원소다. 마지막 대괄호가 비트 폭이고, 그 앞은 모두 배열 번호다. 자세한 규칙은 [배열로 적은 선택 신호](#배열로-적은-선택-신호)에 있다.
- 선택 신호는 **뒤쪽 배열 번호**를 신호의 개수만큼 고른다. 신호가 둘 이상이면 적은 순서대로 앞의 번호부터 맡는다.
- 어느 것이 마지막 배열 번호인지는 field의 폭에 따라 다르다.
  - **여러 비트 field:** 비트 구간을 뺀 마지막 대괄호다. 8비트 field `test[0][7]`이나 `test[0][7][7:0]`에서는 `[7]`을 고른다.
  - **1비트 field:** 마지막 대괄호가 비트 위치이므로 그 앞의 대괄호다. `test[3][4]`에서는 `[3]`을 고른다. 배열 번호보다 신호가 하나 더 많으면 비트까지 고른다.
- 고르고 남은 대괄호가 출력 포트의 차원과 폭이 된다. 남은 것이 없으면 1비트 `[0:0]`이다.
- **고르지 않은 앞 번호마다 mux가 하나씩 있다.** 저마다 다른 선택 신호를 쓸 수 있다.

`test[3][4]`부터 `test[0][0]`까지 있을 때:

| Mux Selection | 고르는 것 | 출력 포트 |
|---|---|---|
| `port: tx_sel[1:0]` | `tx_sel`이 첫 번째 번호(3–0)를 고른다 | `test[4:0]` |
| `port: tx_sel1[1:0], port: tx_sel0[2:0]` | `tx_sel1`이 첫 번째 번호(3–0), `tx_sel0`이 두 번째 번호(4–0)를 고른다 | `test[0:0]` |

8비트 field `test[0][0]`부터 `test[1][7]`까지 있을 때:

| Identifier | Mux Selection | 고르는 것 |
|---|---|---|
| `test[0][0]` … `test[0][7]` | `port: tx[0][2:0]` | `test[0]`의 0–7번 중 하나 |
| `test[1][0]` … `test[1][7]` | `port: tx[1][2:0]` | `test[1]`의 0–7번 중 하나 |

출력 포트는 `test[1:0][7:0]`, 입력 포트는 `tx[1:0][2:0]`이다. 선택 신호의 배열 번호는 포트를 합칠 때만 뜻이 있고, field의 번호와는 관계없다.

출력 동작:

- 이 속성이 있는 field의 출력 포트는 **F/F 출력**이다. 클럭마다 선택된 field의 값을 F/F에 싣는다.
- F/F의 클럭은 field의 `Clock Domain`을 따른다. 비어 있으면 버스 클럭이다.
- F/F의 리셋 값은 mux마다 **선택 값이 가장 작은 field**의 `Reset Value`다. 번호가 1, 3, 4인 field만 있으면 1번의 값이다. 선택 신호가 둘 이상이면 먼저 적은 신호의 번호부터 비교한다. `[0][2]`는 `[1][0]`보다 작다.
- 선택 값에 해당하는 field가 없으면 F/F은 **이전 값을 유지**한다. 위의 두 번째 예에서 `tx_sel0`이 5, 6, 7이면 해당하는 field가 없으므로 출력이 바뀌지 않는다.

검사 규칙 (어기면 오류):

- 고르지 않은 앞 번호가 같은 field에는 모두 같은 `Mux Selection`을 적는다. 일부에만 적거나 서로 다르게 적을 수 없다. 앞 번호가 다르면 다른 신호를 적어도 되지만, 신호의 개수는 배열 전체에서 같아야 한다.
- 선택 신호의 폭은 가장 큰 번호를 고를 수 있어야 한다. 번호가 0–2이면 2비트 이상이다.
- 한 `Mux Selection`에 같은 선택 신호를 두 번 적을 수 없다. 배열 번호가 다르면 다른 신호다.
- 출력 포트에 나가는 번호와 비트는 선택되는 번호마다 빠짐없이 있어야 한다. 선택 신호가 고르는 번호는 0번을 포함해 비어 있어도 되며, 그때는 이전 값을 유지한다. 예를 들어 `test[3][4]`만 없다면 첫 번째 예에서는 오류이고, 두 번째 예에서는 `tx_sel1`이 3이고 `tx_sel0`이 4일 때 이전 값을 유지한다.
- 출력 포트는 배열 전체에 하나이므로, `Clock Domain`, `Output Port`, `Override Enable`, `Override Value`도 같은 배열의 모든 field에서 같아야 한다.

#### 배열로 적은 선택 신호

이름이 같은 선택 신호는 RTL에서 **입력 포트 하나**로 합친다. 예를 들어 레인마다 다른 원소로 고른다.

| Identifier | Mux Selection |
|---|---|
| `tx_eq0[0]` … `tx_eq0[4]` | `port: i_tx_gear[0][2:0]` |
| `tx_eq1[0]` … `tx_eq1[4]` | `port: i_tx_gear[1][2:0]` |

입력 포트는 `i_tx_gear[1:0][2:0]` 하나다. 원소를 적는 순서는 상관없고, 같은 원소를 여러 배열에서 함께 써도 된다.

- **배열의 모든 원소가 같은 addressmap 안에 적혀 있어야 한다.** 번호는 0부터 가장 큰 번호까지다. `i_tx_gear[0]`과 `i_tx_gear[2]`만 있으면 오류다.
- 이름이 같은 선택 신호는 배열 번호의 개수와 비트 구간이 모두 같아야 한다. 배열이 아닌 신호도 같다.

#### Override Enable

`port: 이름` 또는 `field: register.field`로 적는다. 같은 addressmap 안의 field는 register 이름 없이 `field: 이름`으로 적어도 된다. **1비트 신호여야 한다.** 이 신호가 1이면 출력 포트에 field 값 대신 [Override Value](#override-value)가 나간다.

- `field: 이름`은 같은 register에서 먼저 찾고, 없으면 addressmap 전체에서 찾는다. **다른 register에서 찾을 때는 그 이름의 field가 addressmap 안에 하나뿐이어야 한다.** 둘 이상이면 오류이므로 `register.field`로 적는다. `Override Value`도 같다.
- 나눠 적은 field의 이름이면 다른 register에 같은 이름의 field가 있어도 나눠 적은 field 전체를 가리킨다. **[해석]**
- `Override Value`와 항상 함께 적는다. 하나만 있으면 오류다. **[해석]**
- `Mux Selection`과 함께 쓰면 F/F **뒤에서** 바꾼다. 따라서 이 신호가 1이 되면 클럭을 기다리지 않고 바로 출력이 바뀐다.
- 바뀌는 것은 출력 포트의 값뿐이다. field에 저장된 값과 소프트웨어가 읽는 값은 그대로다. **[해석]**
- `port activelow:`, `field activelow:`, `number:`는 쓸 수 없다. **[해석]**

#### Override Value

`port: 이름` 또는 `field: register.field`로 적는다. 나눠 적은 field는 `field: 이름`으로 적고, 같은 addressmap 안의 field도 [Override Enable](#override-enable)과 같은 규칙으로 이름만 적을 수 있다. **폭이 이 속성을 적은 field의 폭과 같아야 한다.** `Mux Selection`과 함께 쓰면 개별 field가 아니라 출력 포트의 폭과 같아야 한다.

- `port:`에 `port: ovr_val[4:0]`처럼 비트 구간을 적을 수 있다. 규칙은 [Port 계열](#36-port-계열)의 비트 구간과 같다. 적지 않으면 맞춰야 하는 폭을 그대로 따른다. **[해석]**
- 쓸 수 없는 표기는 `Override Enable`과 같다. **[해석]**

---

## 4. Access 값 전체

UVM의 접근 이름 25개다.

| 값 | 읽기 | 읽기 부수효과 | 쓰기 | 쓰기 기능 |
|---|:-:|---|:-:|---|
| `RO` | ○ | | | |
| `RW` | ○ | | ○ | 일반 |
| `RC` | ○ | clear | | |
| `RS` | ○ | set | | |
| `WRC` | ○ | clear | ○ | 일반 |
| `WRS` | ○ | set | ○ | 일반 |
| `WC` | ○ | | ○ | clear |
| `WS` | ○ | | ○ | set |
| `WSRC` | ○ | clear | ○ | set |
| `WCRS` | ○ | set | ○ | clear |
| `W1C` | ○ | | ○ | 1-clear |
| `W1S` | ○ | | ○ | 1-set |
| `W1T` | ○ | | ○ | 1-toggle |
| `W0C` | ○ | | ○ | 0-clear |
| `W0S` | ○ | | ○ | 0-set |
| `W0T` | ○ | | ○ | 0-toggle |
| `W1SRC` | ○ | clear | ○ | 1-set |
| `W1CRS` | ○ | set | ○ | 1-clear |
| `W0SRC` | ○ | clear | ○ | 0-set |
| `W0CRS` | ○ | set | ○ | 0-clear |
| `WO` | | | ○ | 일반 |
| `WOC` | | | ○ | clear |
| `WOS` | | | ○ | set |
| `W1` | ○ | | ○ | 일반, 한 번만 |
| `WO1` | | | ○ | 일반, 한 번만 |

---

## 5. 같은 정보를 담는 열

하나의 값을 여러 열로 적을 수 있다. 둘 이상 채워져 있으면 서로 비교해 다르면 오류로 처리한다. **[해석]**

| 정보 | 적을 수 있는 열 | 관계 |
|---|---|---|
| register 리셋 값 | `Reset Value`(register 행), field들의 `Reset Value` | field 값을 비트 위치대로 합친 값과 같아야 한다 |

---

## 6. 참조 파서

2장의 컬럼과 3장의 타입 규칙을 그대로 옮긴 Python 코드다. `parse_cell(라벨, 셀 값, 행의 Type)`이 파싱 결과를 돌려주고, 규칙에 맞지 않으면 `ValueError`를 낸다. 셀 하나의 형식만 검사하며, 5장의 열 사이 비교와 교차 참조 연결은 하지 않는다. 2장에 없는 라벨은 문자열을 그대로 돌려준다.

```python
import re

# ---- 숫자 -------------------------------------------------------------
_VERILOG = {"b": (2, "01"), "o": (8, "0-7"), "d": (10, "0-9"), "h": (16, "0-9a-f")}

def integer(s):
    t = s.lower()
    if re.fullmatch(r"[0-9]+", t):
        return int(t)
    if re.fullmatch(r"0x[0-9a-f]+", t):
        return int(t[2:], 16)
    if re.fullmatch(r"0b[01]+", t):
        return int(t[2:], 2)
    m = re.fullmatch(r"([0-9]+)'([bodh])([0-9a-f]+)", t)
    if m:
        width, (base, digits) = int(m[1]), _VERILOG[m[2]]
        if re.fullmatch(f"[{digits}]+", m[3]) and int(m[3], base) < 2 ** width:
            return int(m[3], base)
    raise ValueError(f"Integer가 아님: {s!r}")

def hexadecimal(s):
    if not re.fullmatch(r"0[xX][0-9a-fA-F]+", s):
        raise ValueError(f"0x 16진수가 아님: {s!r}")
    return int(s, 16)

def bin_or_hex(s):
    if re.fullmatch(r"0[bB][01]+", s):
        return int(s, 2)
    return hexadecimal(s)

# ---- 위치 -------------------------------------------------------------
def position(s):                              # (msb, lsb)
    body = s[1:-1] if s.startswith("[") and s.endswith("]") else s
    m = re.fullmatch(r"\s*([0-9]+)\s*(?::\s*([0-9]+)\s*)?", body)
    if not m:
        raise ValueError(f"Position이 아님: {s!r}")
    msb, lsb = int(m[1]), int(m[2] if m[2] is not None else m[1])
    if msb < lsb:
        raise ValueError(f"msb가 lsb보다 작음: {s!r}")
    return msb, lsb

# ---- 단어 -------------------------------------------------------------
def enum(*words):
    def parse(s):
        if s.lower() not in words:
            raise ValueError(f"{words} 중 하나가 아님: {s!r}")
        return s.lower()
    return parse

def boolean(s):
    return enum("true", "false")(s) == "true"

def volatile(s):
    v = enum("0", "1", "true", "false", "calculate")(s)
    return {"0": False, "1": True, "true": True, "false": False}.get(v, v)

def identifier(s):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", s):
        raise ValueError(f"Identifier가 아님: {s!r}")
    return s

def object_identifier(s):                     # (이름, 배열 번호들, 비트 구간 또는 None)
    m = re.fullmatch(r"([^\[\]]+)((?:\[[^\[\]]*\])*)", s)
    if not m:
        raise ValueError(f"Identifier가 아님: {s!r}")
    *indices, bits = re.findall(r"\[[^\[\]]*\]", m[2]) or [None]
    if not all(re.fullmatch(r"\[[0-9]+\]", i) for i in indices):
        raise ValueError(f"배열 번호는 숫자 하나여야 함: {s!r}")
    return identifier(m[1]), tuple(int(i[1:-1]) for i in indices), bits and position(bits)

# ---- 접근 권한 --------------------------------------------------------
def _acc(read, read_effect, write, write_function, once=False):
    return dict(read=read, read_effect=read_effect, write=write,
                write_function=write_function, write_once=once)

ACCESS = {
    "RO": _acc(True, None, False, None),        "RW": _acc(True, None, True, "normal"),
    "RC": _acc(True, "clear", False, None),     "RS": _acc(True, "set", False, None),
    "WRC": _acc(True, "clear", True, "normal"), "WRS": _acc(True, "set", True, "normal"),
    "WC": _acc(True, None, True, "clear"),      "WS": _acc(True, None, True, "set"),
    "WSRC": _acc(True, "clear", True, "set"),   "WCRS": _acc(True, "set", True, "clear"),
    "W1C": _acc(True, None, True, "one_clear"), "W0C": _acc(True, None, True, "zero_clear"),
    "W1S": _acc(True, None, True, "one_set"),   "W0S": _acc(True, None, True, "zero_set"),
    "W1T": _acc(True, None, True, "one_toggle"),
    "W0T": _acc(True, None, True, "zero_toggle"),
    "W1SRC": _acc(True, "clear", True, "one_set"),
    "W1CRS": _acc(True, "set", True, "one_clear"),
    "W0SRC": _acc(True, "clear", True, "zero_set"),
    "W0CRS": _acc(True, "set", True, "zero_clear"),
    "WO": _acc(False, None, True, "normal"),    "WOC": _acc(False, None, True, "clear"),
    "WOS": _acc(False, None, True, "set"),
    "W1": _acc(True, None, True, "normal", True),
    "WO1": _acc(False, None, True, "normal", True),
}

def access(s):
    if s.upper() not in ACCESS:
        raise ValueError(f"Access 값이 아님: {s!r}")
    return ACCESS[s.upper()]

# ---- Port 계열 --------------------------------------------------------
_PORT = {("port", None)}
_LOW = {("port", "activelow")}
_REF = {("field", None), ("field", "activelow")}
_NUM = {("number", None)}

def port_name(s):                            # (이름, (배열 번호들, 비트 구간) 또는 None)
    name, numbers, bits = object_identifier(s)
    return name, bits and (numbers, bits)

def connection(allowed, ranged=True):         # (종류, 수식어, 인자, 포트의 자리 또는 None)
    def parse(s):
        m = re.fullmatch(r"([a-z]+)(?:\s+([a-z]+))?\s*:\s*(.*)", s, re.I)
        key = (m[1].lower(), m[2].lower() if m[2] else None) if m else None
        if key not in allowed:
            raise ValueError(f"허용되지 않는 연결: {s!r}")
        kind, modifier = key
        arg, place = m[3].strip(), None
        if kind == "port" and ranged and arg:
            arg, place = port_name(arg)
        elif kind == "port":
            arg = identifier(arg) if arg else None
        elif kind == "number":
            arg = integer(arg)
        else:                                 # reg.field, 나눠 적은 field는 이름만
            arg = tuple(identifier(p) for p in arg.split("."))
            if len(arg) > 2:
                raise ValueError(f"reg.field 꼴이 아님: {s!r}")
        return kind, modifier, arg, place
    return parse

port = connection(_PORT)
clock = connection(_PORT, ranged=False)
net = connection(_PORT | _REF | _NUM)
net_with_active = connection(_PORT | _LOW | _REF | _NUM)

# ---- 사용자 속성 ------------------------------------------------------
def mux_selection(s):                         # ((이름, 배열 번호들, (msb, lsb)), ...)
    signals = []
    for part in s.split(","):
        m = re.fullmatch(r"port\s*:\s*([^\[\]\s]+)((?:\[[0-9]+\])*)(\[\s*[0-9]+\s*:\s*[0-9]+\s*\])",
                         part.strip(), re.I)
        if not m:
            raise ValueError(f"신호마다 port: 이름[msb:lsb] 꼴이어야 함: {s!r}")
        numbers = tuple(int(i) for i in re.findall(r"[0-9]+", m[2]))
        signals.append((identifier(m[1]), numbers, position(m[3])))
    return tuple(signals)

def override_value(s):                        # (종류, 이름 또는 경로, 포트의 자리 또는 None)
    m = re.fullmatch(r"port\s*:\s*(\S.*)", s, re.I)
    if m:
        return "port", *port_name(m[1])
    kind, _, path, _ = connection({("field", None)})(s)
    return kind, path, None

def override_enable(s):
    signal = override_value(s)
    if signal[2] and signal[2][1][0] != signal[2][1][1]:
        raise ValueError(f"1비트가 아님: {s!r}")
    return signal

# ---- Type -------------------------------------------------------------
_FIELDS = {"configuration", "status", "constant"}
object_type = enum("addressmap", "register", *_FIELDS)

# ---- 컬럼 -> 타입 -----------------------------------------------------
_BY_TYPE = [
    (object_identifier, "Identifier"),
    (object_type, "Type"),
    (hexadecimal, "Offset"),
    (bin_or_hex, "Reset Value"),
    (position, "Position"),
    (boolean, "Return To Zero"),
    (volatile, "Hardware Volatile"),
    (access, "Access"),
    (clock, "Clock Domain"),
    (port, "Output Port"),
    (net, "Input Value"),
    (net_with_active, "Load Enable"),
    (str, "Title, Description"),
    # 사용자 속성
    (mux_selection, "Mux Selection"),
    (override_enable, "Override Enable"),
    (override_value, "Override Value"),
]
COLUMNS = {label: parser for parser, labels in _BY_TYPE for label in labels.split(", ")}
_LABELS = {label.lower(): label for label in COLUMNS}

# 빈 셀에 값이 정의된 열. 나머지는 None(미지정, 연결 없음)
BLANK = {"Return To Zero": False}

def parse_cell(label, value, row_type=None):
    label = _LABELS.get(label.strip().lower(), label)
    text = "" if value is None else str(value).strip()
    if not text:
        if label == "Type":
            raise ValueError("Type은 비울 수 없음")
        return BLANK.get(label)
    if label == "Identifier" and row_type and "[" in text:
        if object_type(row_type) not in _FIELDS:
            raise ValueError(f"대괄호는 field에만 붙일 수 있음: {text!r}")
    return COLUMNS.get(label, str)(text)      # 모르는 라벨은 문자열로 보존
```
