# KW | Feishu Mail → Notion

## 담당자별 GitHub Environment 설정

비공개 개인 저장소는 소유자의 GitHub Pro가 필요합니다. 소유자가 Settings → Environments에서 KW를 만들고 배포 브랜치를 main으로 제한하세요. 환경 이름은 영문자로 시작하는 영문 대문자·숫자·밑줄 1~32자로 지정합니다.

| Environment secrets | KW | 추가 담당자 예시 AB |
|---|---|---|
| Feishu Mail 전체 이메일 | KW_FEISHU_MAIL_ADDRESS | AB_FEISHU_MAIL_ADDRESS |
| IMAP 클라이언트 전용 비밀번호 | KW_FEISHU_MAIL_APP_PASSWORD | AB_FEISHU_MAIL_APP_PASSWORD |
| 담당자 페이지에 읽기·추가·수정 권한이 있는 Notion 토큰 | KW_NOTION_TOKEN | AB_NOTION_TOKEN |

위 이름은 각 Environment에만 등록하세요. GitHub는 같은 이름의 저장소 또는 조직 Secret을 대신 사용할 수 있습니다. 기존 접두사 없는 Repository Secret은 이 워크플로에서 참조하지 않습니다. 다른 용도를 확인한 후 불필요한 값은 정리하세요.

KW는 지정된 KW Project 페이지를 사용하므로 페이지 변수 설정이 필요 없습니다. 추가 담당자는 각 Environment의 Variables에 NOTION_PARENT_PAGE_ID를 서로 다른 전용 페이지 ID로 지정하세요. KW 페이지를 다른 담당자에게 지정할 수 없습니다. 새 페이지에는 담당자 전용 연결만 허용하고 같은 페이지를 공유하지 마세요. 환경별 DB 이름은 담당자 코드로 시작합니다. 같은 코드로 다른 사람을 재등록하면 과거 기록이 섞일 수 있습니다.

환경 선택은 직원 본인 인증이 아닙니다. 워크플로 실행 및 코드 변경 권한은 신뢰하는 운영자로 제한하세요. 외부 직원에게 저장소 쓰기 권한을 부여할 필요는 없습니다.

## GitHub Actions 수동 실행

메일 주소 도메인은 내부로 처리합니다. 추가 도메인은 선택적 Actions 변수 INTERNAL_DOMAINS에 쉼표로 구분해 넣으세요. 조직에서 외부 클라이언트와 GitHub Actions 처리 및 해당 Notion으로의 업무 데이터 전송을 허용하는 경우에만 사용하세요.

1. Actions → KW Feishu Mail → Run workflow → main → profile에서 담당자 선택 → check. 받은편지함과 보낸편지함에서 약 60일의 헤더를 읽고 대상 페이지와 기존 DB 스키마를 조회합니다. 집계만 출력하며 쓰기 권한은 검증하지 않습니다.
2. 건수와 대상 페이지를 확인한 후 apply를 수동 선택하면 없는 DB 세 개를 만들고 기존 키는 갱신합니다. 제목, 보낸 사람과 받는 사람 주소, 프로젝트 번호, 받은 시각, 대기 일수, 메일 식별용 해시, 미회신 메일 본문의 앞 200자가 저장됩니다. 기존 동명 DB를 재사용하므로 사전에 확인하세요. apply는 미회신 메일의 앞부분(최대 200KB)만 읽음 표시 없이 내려받아 미리보기를 만들고 나머지는 저장하지 않습니다. check는 본문을 읽지 않습니다.
3. 두 방향 중 하나가 비었거나 보낸편지함 식별에 실패하면 쓰기를 중단합니다. 보관함과 사용자 폴더는 조회하지 않습니다. 미회신 목록에서 빠진 메일(답장함, 새 메일이 옴, 60일 지남)은 Notion 휴지통으로 옮깁니다. 부분 실패 후에는 반영된 행을 먼저 확인하세요.

메일 발송은 없습니다.

## 정기 실행

KW는 매일 07:23, 12:23, 17:23(한국 시간)에 apply로 자동 실행됩니다. GitHub 사정으로 늦게 시작할 수 있습니다. 다른 담당자는 수동으로만 실행합니다. 중지하려면 Actions → KW Feishu Mail → Disable workflow를 선택하세요.

- KW 미회신 메일은 Customer Target의 '5. 미회신 메일'과 같은 열을 씁니다. 본문 미리보기에는 목록에 있는 메일 본문의 앞 200자를 저장합니다. 원문 시트가 없어 원문 위치 열은 없습니다. 답장 스킵과 회신 예정은 사람이 체크하며 동기화가 바꾸지 않습니다.
- KW 진행 중 프로젝트는 Customer Target의 '1. On-going Projects'와 같은 상태값을 씁니다. 이 메일함이 받은 CSS 알림(최근 60일)의 견적명과 단계로 채우며, 진행 상태는 앞으로만 움직입니다. Hold 등 목록 밖 상태와 사람이 입력한 값은 바꾸지 않습니다. 시작은 Contract Ready 알림 날짜이고, 없으면 AMEA 번호의 날짜입니다. USD, PO, Sample Pickup, Forecast, 진행 상황은 사람이 입력합니다.
- 자동 메일(CSS 알림, 대시보드 갱신, 계정·경비 승인, 반송, 부재중)은 미회신 목록에서 제외합니다. 규칙은 kw.py의 AUTO_SUBJECT와 AUTO_SENDERS에 있습니다. 알림을 인용한 고객 회신(RE:)은 유지합니다.
- 한 번에 절반 넘게 빠지면 잘못 읽은 것으로 보고 휴지통으로 옮기지 않고 중단합니다.
- KW Projects의 LastMail은 한국 시간 날짜 열, Status는 선택 열입니다. 이전 텍스트 열은 apply 때 한 번 변환합니다. Owner, Status, Notes는 사람이 입력합니다.

기존 Base 경로와 같은 DB를 혼용하지 마세요.

## 기존 Feishu Base 경로 (선택 사항)

Python 3.11 이상, 표준 라이브러리만 사용합니다. Feishu Base에 이미 적재된 QQ Mail Intake 한 계정의 받은메일과 보낸메일을 읽습니다. 직접 메일을 수집하거나 발송하지 않습니다.

## 시작하기

1. python masteros_mail_core.py 와 python -m unittest -v 를 실행합니다. CI도 가상 데이터로만 실행합니다.
2. 사내 데이터 반출이 허용된 테스트 환경에서 Feishu 앱에 해당 Base 읽기 권한만 부여합니다. 환경변수 FEISHU_APP_ID, FEISHU_APP_SECRET, FEISHU_BASE_TOKEN, FEISHU_TABLE_ID, OWN_ADDRESS, INTERNAL_DOMAINS(쉼표로 구분한 사내 도메인, @ 제외)를 설정합니다. 비밀값은 채팅, 저장소, 로그에 남기지 마세요.
3. kw.py의 FIELDS에 명시된 9개 열을 확인하고 python kw.py 로 건수를 확인합니다. 제목에서 단일 AMEA 또는 H 번호가 확인된 경우만 프로젝트로 집계합니다.
4. Notion에 아래 두 개의 전용 데이터 소스를 만들고 연결에 읽기·추가·수정 권한을 부여합니다. Key와 제목은 제목 유형, LastMail과 받은 시각은 날짜, 대기(일)은 숫자, 나머지는 텍스트입니다. 담당자, 우선순위, 상태, 다음 확인일, 메모 등 별도 수동 속성은 갱신하지 않습니다.

| 환경변수 | 열 이름 |
|---|---|
| PROJECT_SOURCE_ID | Key, Subject, LastMail |
| REVIEW_SOURCE_ID | 제목, 보낸 사람, 받은 시각, 대기(일), 프로젝트, 받는 사람, 키 |

5. NOTION_TOKEN 및 위 두 데이터 소스 ID를 설정합니다. python kw.py --apply 로만 추가 및 갱신합니다. 제목과 메일 키가 전송됩니다. 한 번에 한 프로세스만 실행합니다. 오류 시 일부 기록만 반영될 수 있으므로 재실행 전에 결과를 확인하세요.

## 판정 범위

최근 60일 고객 메일과 보낸메일을 비교합니다. In Reply To와 수신자 일치를 확인하며 제목만 일치하면 검토 대상으로 유지합니다. 전체 수집 범위를 보증할 수 없습니다. 두 방향 중 하나라도 없으면 중지합니다. 이 경로의 검토 DB는 후보 이력입니다. 다음 실행에서 사라진 행은 자동 종료하거나 삭제하지 않습니다. 발송, AI 초안, 이 경로의 예약 동기화는 비활성 상태이며 별도 구현이 필요합니다.

## GPT에 전달할 메시지

이 저장소 README와 코드를 읽고 가상 테스트부터 실행해 주세요. 선택한 담당자의 Feishu Mail과 Notion 전용 페이지를 연결할 수 있는지 확인하고 필요한 설정만 안내해 주세요. 인증정보는 내가 직접 환경변수에 입력합니다. 먼저 쓰기 없이 집계한 뒤 내 확인을 받고 테스트 DB에만 반영하세요. 두 번 실행해 중복 및 수동 메모 보존을 확인하고 실제 검증 결과와 미확인 항목을 구분해 주세요.

## 연결 진단

check는 Notion 페이지·하위 DB와 Feishu Mail을 독립적으로 확인합니다. 한쪽이 실패해도 다른 쪽 결과를 출력하고 최종 실행은 실패로 표시합니다. 실패 직전 STAGE에서 중단 위치를 확인하세요. IMAP_CONNECT_TLS는 서버 연결과 TLS, IMAP_GREETING_CAPABILITY는 로그인 전 서버 응답, IMAP_LOGIN은 로그인, IMAP_FOLDER_LIST는 편지함 탐색입니다. INBOUND와 OUTBOUND는 각각 받은편지함과 보낸편지함입니다. 원본 서버 응답과 메일 내용은 출력하지 않습니다. NOTION 통과는 읽기 검증만 의미합니다.
