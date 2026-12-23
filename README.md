# KW | Feishu 메일과 Notion 프로젝트 관리

Python 3.11 이상, 표준 라이브러리만 사용합니다. Feishu Base에 이미 적재된 QQ Mail Intake 한 계정의 받은메일과 보낸메일을 읽습니다. 직접 메일을 수집하거나 발송하지 않습니다.

## 시작하기

1. python masteros_mail_core.py 와 python -m unittest -v 를 실행합니다. CI도 가상 데이터로만 실행합니다.
2. 사내 데이터 반출이 허용된 테스트 환경에서 Feishu 앱에 해당 Base 읽기 권한만 부여합니다. 환경변수 FEISHU_APP_ID, FEISHU_APP_SECRET, FEISHU_BASE_TOKEN, FEISHU_TABLE_ID, OWN_ADDRESS, INTERNAL_DOMAINS(쉼표로 구분한 사내 도메인, @ 제외)를 설정합니다. 비밀값은 채팅, 저장소, 로그에 남기지 마세요.
3. kw.py의 FIELDS에 명시된 9개 열을 확인하고 python kw.py 로 건수를 확인합니다. 제목에서 단일 AMEA 또는 H 번호가 확인된 경우만 프로젝트로 집계합니다.
4. Notion에 아래 두 개의 전용 데이터 소스를 만들고 연결에 읽기·추가·수정 권한을 부여합니다. Key는 제목, 나머지는 텍스트입니다. 담당자, 우선순위, 상태, 다음 확인일, 메모 등 별도 수동 속성은 갱신하지 않습니다.

| 환경변수 | 열 이름 |
|---|---|
| PROJECT_SOURCE_ID | Key, Subject, LastMail |
| REVIEW_SOURCE_ID | Key, Subject, Evidence, Projects, Days |

5. NOTION_TOKEN 및 위 두 데이터 소스 ID를 설정합니다. python kw.py --apply 로만 추가 및 갱신합니다. 제목과 메일 키가 전송됩니다. 한 번에 한 프로세스만 실행합니다. 오류 시 일부 기록만 반영될 수 있으므로 재실행 전에 결과를 확인하세요.

## 판정 범위

최근 60일 고객 메일과 보낸메일을 비교합니다. In Reply To와 수신자 일치를 확인하며 제목만 일치하면 검토 대상으로 유지합니다. 전체 수집 범위를 보증할 수 없습니다. 두 방향 중 하나라도 없으면 중지합니다. 검토 DB는 후보 이력입니다. 다음 실행에서 사라진 행은 자동 종료하거나 삭제하지 않습니다. 발송, AI 초안, 예약 동기화는 비활성 상태이며 별도 구현이 필요합니다.

## GPT에 전달할 메시지

이 저장소 README와 코드를 읽고 가상 테스트부터 실행해 주세요. 내 Feishu Base의 QQ Mail Intake와 Notion 테스트 DB 두 개를 연결할 수 있는지 확인하고 필요한 설정만 안내해 주세요. 인증정보는 내가 직접 환경변수에 입력합니다. 먼저 쓰기 없이 집계한 뒤 내 확인을 받고 테스트 DB에만 반영하세요. 두 번 실행해 중복 및 수동 메모 보존을 확인하고 실제 검증 결과와 미확인 항목을 구분해 주세요.
