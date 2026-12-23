# KW Feishu 채팅 → 비공개 Google Drive

메일 워크플로와 독립적으로 실행합니다. Notion 접근·발송·예약·첨부파일 다운로드는 없습니다. KW가 승인한 계정의 업무 대화 중 회사가 해당 Drive로 내보내기를 허용한 범위에서만 실행하세요. 접근 가능한 그룹 전체가 대상이므로 일부 그룹만 허용된다면 실행하지 마세요.

## 1회 실행

1. Feishu 사내 앱에서 Bot 기능, 그룹 목록 조회 및 사용자 기준 im:message:readonly, im:message.group_msg:get_as_user, im:message.p2p_msg:get_as_user 권한을 확인합니다. KW 본인이 승인한 user_access_token을 사용합니다. IMAP 비밀번호 및 앱 토큰과 다릅니다.
2. 사용자 그룹 목록을 자동으로 읽습니다. 1:1 채팅은 알려진 oc_ 형식 chat_id를 추가하세요. 누락된 1:1, 참여 제한 그룹, 별도 스레드 답글은 수집이 보장되지 않습니다.
3. Colab에서 전용 노트북을 열고 폴더 소유자 Google 계정으로 인증하세요. 실행 중 보호된 입력란에만 KW 사용자 토큰을 입력합니다. check는 집계만 수행합니다. save는 Drive에 기록합니다. 동시 실행하지 마세요. 완료 후 런타임을 삭제하세요.
4. 선택 사항으로 GitHub Actions의 KW Chat to Drive에서 main을 선택할 수 있습니다. KW Environment 전용 단기 Secret KW_FEISHU_USER_ACCESS_TOKEN, KW_GOOGLE_DRIVE_ACCESS_TOKEN과 선택 항목 KW_EXTRA_CHAT_IDS를 설정합니다. Google 토큰은 기존 두 폴더를 조회하고 파일을 만들 수 있어야 합니다. 사용 후 임시 토큰을 제거하세요. Colab으로 실행하면 GitHub Secret을 추가할 필요가 없습니다.

## 저장 및 한계

최근 7일 일반 텍스트와 메시지·대화·발신자 식별자, 시간, 부모 메시지·스레드 식별자를 JSONL.gz로 저장합니다. 삭제 표시 및 비텍스트 메시지는 제외합니다. 생성 전에 소유자·공유 여부·상위 폴더를 검사합니다. 업로드 뒤 SHA-256을 확인합니다. 동일 스냅샷은 재생성하지 않지만 다른 기간 스냅샷은 겹칠 수 있습니다. message_id와 chat_id로 구분하세요. 원본 삭제는 과거 파일에 전파되지 않습니다. 접근 불가 대화가 있으면 부분 저장 여부를 확인하고 전체 수집으로 간주하지 마세요. API 제한은 자동 재시도하지 않습니다.
