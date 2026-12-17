#!/bin/bash
# [서버에서 실행] 최신 코드를 받고, 검색 설정 플러그인을 안내소 3곳에 넣고, 자동 글 프로그램을 다시 시작한다.
# 사용: cd ~/autopost-pipeline && git pull origin main && bash scripts/deploy_server.sh
# 플러그인은 문법 검사를 통과해야 복사하고, 복사한 뒤 사이트가 열리지 않으면 바로 이전 파일로 되돌린다.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT" || exit 1
SRC="wp-extras/dailyfix-seo.php"
STAMP="$(date +%Y%m%d_%H%M%S)"
BK="$HOME/mu_plugin_backup/$STAMP"
mkdir -p "$BK"

echo "[1] 자동 글 프로그램 다시 시작 요청"
touch deploy/.restart_requested && echo "    요청함(5분 안에 새 규칙으로 다시 켜집니다)"

echo "[2] 검색 설정 플러그인"
if ! php -l "$SRC"; then
  echo "    문법 오류가 있어 플러그인은 복사하지 않았습니다. 이 화면을 알려 주세요."
  exit 1
fi
for pair in rpjwsuascf:gov tskcbcqrzh:life xrrwwxkuet:tax; do
  app="${pair%%:*}"; name="${pair##*:}"
  dir="$HOME/applications/$app/public_html/wp-content/mu-plugins"
  dst="$dir/dailyfix-seo.php"
  if [ ! -d "$dir" ]; then echo "    $name: 폴더가 없어 건너뜀($dir)"; continue; fi
  [ -f "$dst" ] && cp -f "$dst" "$BK/$name.php"
  if ! cp -f "$SRC" "$dst"; then echo "    $name: 복사 실패(권한)"; continue; fi
  sleep 3
  code="$(curl -s -m 30 -o /dev/null -w '%{http_code}' "https://$name.dailyfixpoint.com/?check=$STAMP")"
  if [ "$code" = "200" ]; then
    echo "    $name: 정상"
  elif [ -f "$BK/$name.php" ]; then
    cp -f "$BK/$name.php" "$dst"; echo "    $name: 응답 $code 이라 이전 파일로 되돌림"
  else
    rm -f "$dst"; echo "    $name: 응답 $code 이라 새 파일을 뺌"
  fi
done
echo "끝났습니다."
