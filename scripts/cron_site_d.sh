#!/bin/bash
# [서버 예약 작업, 매일 18:10 한국시간] 깃에서 최신 내용을 받아 냉장고 파먹기(사이트 D)를 다시 만들어 올린다.
# 예전 예약 줄(git pull && publish_site_d.sh)은 git pull 이 실패하면 기록도 알림도 없이 멈췄다(11/20 이후 사이트가 그대로였음).
# 이 파일은 단계마다 시간과 결과를 ~/site_d_publish.log 에 남기고, 실패하면 텔레그램으로 알린다.
# 예약 등록(한 번만):
#   (crontab -l 2>/dev/null | grep -v publish_site_d | grep -v cron_site_d; echo '10 9 * * * bash $HOME/autopost-pipeline/scripts/cron_site_d.sh') | crontab -
APP="${1:-rnwufbzemy}"
ROOT="$HOME/autopost-pipeline"
LOG="$HOME/site_d_publish.log"
cd "$ROOT" || exit 1

notify() {  # 텔레그램 알림(실패해도 무시)
  "$ROOT/venv/bin/python" -X utf8 -c 'import sys; from utils.telegram_notify import send_message_sync as s; s(sys.argv[1], parse_mode=None)' "$1" >/dev/null 2>&1 || true
}

# 로그가 너무 커지지 않게 최근 3000줄만 남긴다
[ -f "$LOG" ] && tail -n 3000 "$LOG" > "$LOG.tmp" && mv -f "$LOG.tmp" "$LOG"
echo "=== $(TZ=Asia/Seoul date '+%Y-%m-%d %H:%M:%S') 냉장고 파먹기 반영 시작" >> "$LOG"

# 서버 저장 공간 점검: 90% 이상이면 수요일마다, 97% 이상이면 매일 알린다(가득 차면 글 발행과 사이트 반영이 모두 멈춘다)
USED="$(df -P "$HOME" 2>/dev/null | awk 'NR==2 {gsub("%","",$5); print $5}')"
if [[ "$USED" =~ ^[0-9]+$ ]]; then
  echo "[저장 공간] ${USED}% 사용 중" >> "$LOG"
  if [ "$USED" -ge 97 ] || { [ "$USED" -ge 90 ] && [ "$(TZ=Asia/Seoul date +%u)" = 3 ]; }; then
    notify "⚠️ 서버 저장 공간이 ${USED}% 찼습니다. 가득 차면 자동 글과 사이트 반영이 멈춥니다. 오래된 기록과 백업을 정리해야 합니다."
  fi
fi

BEFORE="$(git rev-parse HEAD 2>/dev/null)"
if ! out=$(git pull --ff-only -q origin main 2>&1); then
  echo "[git pull 실패] $out" >> "$LOG"
  echo "[서버에서 바뀐 파일] $(git status --short | head -20 | tr '\n' ' ')" >> "$LOG"
  notify "⚠️ 냉장고 파먹기 서버 반영 실패 (git pull)
$(echo "$out" | tail -4)
서버에서 바뀐 파일: $(git status --short | head -5 | tr '\n' ' ')"
  exit 1
fi
echo "[git] $(git log --oneline -1)" >> "$LOG"
# 자동 글 프로그램의 코드가 바뀌었으면 새 코드로 다시 시작하게 한다(그대로 두면 옛 규칙으로 계속 돈다)
if [ -n "$BEFORE" ] && git diff --name-only "$BEFORE" HEAD 2>/dev/null | grep -v '^site_d/' | grep -v '^scripts/' | grep -q '\.py$'; then
  touch deploy/.restart_requested && echo "[자동 글] 코드가 바뀌어 다시 시작을 요청함" >> "$LOG"
fi

if ! bash scripts/publish_site_d.sh "$APP" >> "$LOG" 2>&1; then
  echo "[빌드·복사 실패]" >> "$LOG"
  notify "⚠️ 냉장고 파먹기 서버 반영 실패 (빌드·복사)
$(tail -n 4 "$LOG")"
  exit 1
fi
echo "=== $(TZ=Asia/Seoul date '+%H:%M:%S') 완료" >> "$LOG"
