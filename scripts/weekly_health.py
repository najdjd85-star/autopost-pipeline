"""[매주 수요일, 내 PC] 전체 자동화가 제대로 돌고 있는지 점검하고 결과를 텔레그램으로 보낸다(무료).

점검하는 것
  1. 냉장고 파먹기 실제 사이트가 매일 새로 반영되는지(날씨·인기 요리·가격) - 서버 예약 작업(18:10)이 멈추면 여기서 걸린다
  2. 내 PC의 매일 갱신(예약 작업 FridgeTrending, 날씨·가격·인기 요리 파일, 깃 올리기)
  3. 워드프레스 안내소 3곳의 자동 글 발행, 허브 매일 빌드(22:30)
  4. 허브 필수 페이지(가이드·계산기·ads.txt·https 이동)
  5. 스레드 토큰과 최근 게시, 주간 레시피 자동 추가, 깨진 쿠팡 링크
  6. 구글 색인 표본과 검색 노출(서치콘솔) - 지난주와 비교
결과는 data/output/health/주간점검_날짜.json 에도 남긴다(색인 추이 비교용).
실행: venv\\Scripts\\python.exe -X utf8 scripts\\weekly_health.py [--dry]   (--dry: 텔레그램 없이 화면에만)
"""
from __future__ import annotations

import datetime as dt
import html
import json
import random
import re
import subprocess
import sys
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT_DIR = ROOT / "data" / "output" / "health"
KST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime.now(KST)
UA = {"User-Agent": "Mozilla/5.0 (DailyfixHealthCheck)"}
COOK = "https://cook.dailyfixpoint.com"
HUB = "https://dailyfixpoint.com"
SITES = {"gov": "정부지원금", "life": "생활비", "tax": "세금"}

results: list = []   # (등급 'ok'|'warn'|'bad', 분야, 내용)


def add(level: str, area: str, text: str) -> None:
    results.append((level, area, text))


def hours_since(t: dt.datetime) -> float:
    if t.tzinfo is None:
        t = t.replace(tzinfo=KST)
    return (NOW - t).total_seconds() / 3600


def get(url: str, **kw) -> requests.Response:
    return requests.get(url, headers=UA, timeout=kw.pop("timeout", 30), **kw)


def guard(area: str):
    """점검 하나가 오류로 죽어도 나머지는 계속한다."""
    def deco(fn):
        def run(*args):
            try:
                return fn(*args)
            except Exception as exc:  # noqa: BLE001
                add("warn", area, f"점검 중 오류: {type(exc).__name__} {str(exc)[:80]}")
                return None
        return run
    return deco


@guard("냉장고 사이트")
def check_cook_live() -> None:
    w = get(COOK + "/weather.json")
    upd = dt.datetime.strptime(w.json()["updated"], "%Y-%m-%d %H:%M").replace(tzinfo=KST)
    h = hours_since(upd)
    lm = get(COOK + "/").headers.get("last-modified")
    lm_h = hours_since(parsedate_to_datetime(lm).astimezone(KST)) if lm else None
    if h > 36 or (lm_h is not None and lm_h > 36):
        days = int(max(h, lm_h or 0) // 24)
        add("bad", "냉장고 사이트", f"실제 사이트가 {days}일째 갱신 안 됨(마지막 {upd:%m/%d %H:%M}). 서버 예약 작업(18:10) 확인 필요: tail -30 ~/site_d_publish.log")
    else:
        add("ok", "냉장고 사이트", f"매일 반영됨(마지막 {upd:%m/%d %H:%M})")


@guard("PC 매일 갱신")
def check_pc_daily() -> None:
    ps = ("$i=Get-ScheduledTaskInfo -TaskName FridgeTrending; "
          "Write-Output ($i.LastRunTime.ToString('yyyy-MM-dd HH:mm') + '|' + $i.LastTaskResult)")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=60).stdout.strip()
    last, _, code = out.partition("|")
    if not last:
        add("bad", "PC 매일 갱신", "예약 작업 FridgeTrending 을 찾지 못함")
    else:
        lr = dt.datetime.strptime(last, "%Y-%m-%d %H:%M").replace(tzinfo=KST)
        if hours_since(lr) > 50 or code.strip() not in ("0", "267009"):
            add("bad", "PC 매일 갱신", f"FridgeTrending 마지막 실행 {last}, 결과 코드 {code} (PC가 꺼져 있었거나 실패)")
        else:
            add("ok", "PC 매일 갱신", f"FridgeTrending 정상(마지막 {last})")
    sd = ROOT / "site_d"
    w = json.loads((sd / "weather.json").read_text(encoding="utf-8"))
    t = json.loads((sd / "trending.json").read_text(encoding="utf-8"))
    p = json.loads((sd / "prices_live.json").read_text(encoding="utf-8"))
    probs = []
    if hours_since(dt.datetime.strptime(w["updated"], "%Y-%m-%d %H:%M")) > 50:
        probs.append(f"날씨 {w['updated']}")
    if (NOW.date() - dt.date.fromisoformat(t["date"])).days > 3:
        probs.append(f"인기 요리 {t['date']}")
    kd = p.get("kamis_date") or ""
    if not kd or (NOW.date() - dt.date.fromisoformat(kd)).days > 5:
        probs.append(f"신선식품 가격(KAMIS) {kd or '없음'}")
    od = p.get("online_date") or ""
    if od:
        od_date = dt.date(int(od[:4]), int(od[4:6]), int(od[6:8])) if od.isdigit() else dt.date.fromisoformat(od)
        lag = (NOW.date() - od_date).days
        if lag > 14:
            probs.append(f"마트 가격(통계청) {od_date} - 정부 자료가 {lag}일째 안 올라옴")
        elif lag > 7:
            add("warn", "PC 매일 갱신", f"마트 가격(통계청 온라인수집가격) 자료가 {od_date} 이후 안 올라옴(정부 쪽 지연, 우리 문제 아님)")
    if probs:
        add("bad", "PC 매일 갱신", "오래된 파일: " + ", ".join(probs))
    else:
        add("ok", "PC 매일 갱신", f"날씨·인기 요리·가격 파일 최신(가격 {kd})")
    st = subprocess.run(["git", "status", "-sb"], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8").stdout.splitlines()[:1]
    if st and "ahead" in st[0]:
        add("bad", "PC 매일 갱신", f"깃에 못 올린 커밋이 있음: {st[0]}")


@guard("자동 글")
def check_wordpress() -> None:
    for h, name in SITES.items():
        ps = get(f"https://{h}.dailyfixpoint.com/wp-json/wp/v2/posts", params={"per_page": 10, "_fields": "date_gmt"}).json()
        dates = [dt.datetime.fromisoformat(p["date_gmt"]).replace(tzinfo=dt.timezone.utc) for p in ps]
        week = sum(1 for d in dates if (NOW - d).days < 7)
        # 새 글은 새로운 내용이 있을 때만 쓴다(2026-12-17). 쉬는 것은 정상이고, 너무 자주 나가는 것이 문제다.
        # 자동 글 프로그램이 살아 있는지는 매일 22:30 허브 빌드 시각으로 확인한다(check_hub).
        if week > 2:
            add("bad", "자동 글", f"{name} 안내소: 최근 7일에 {week}편 나감(새 내용이 있을 때만 쓰는 규칙 확인 필요)")
        elif dates:
            add("ok", "자동 글", f"{name} 안내소: 최근 7일 {week}편(마지막 글 {(NOW - dates[0]).days}일 전, 새 내용이 없으면 쉼)")
        else:
            add("bad", "자동 글", f"{name} 안내소: 글 목록이 비어 있음")


@guard("허브")
def check_hub() -> None:
    r = get(HUB + "/")
    lm = r.headers.get("last-modified")
    if lm and hours_since(parsedate_to_datetime(lm).astimezone(KST)) > 36:
        add("bad", "허브", f"허브 홈이 {lm} 이후 다시 만들어지지 않음(서버 22:30 빌드 확인)")
    bad = []
    for path in ("/guide/", "/guide/year-end-tax-prep/", "/calc/", "/about/", "/privacy/", "/contact/"):
        c = get(HUB + path)
        if c.status_code != 200 or "ca-pub-5672149391967711" not in c.text:
            bad.append(f"{path}({c.status_code})")
    ads = get(HUB + "/ads.txt").text
    if "pub-5672149391967711" not in ads:
        bad.append("ads.txt 내용")
    red = requests.get("http://dailyfixpoint.com/", headers=UA, allow_redirects=False, timeout=20)
    if not (red.status_code in (301, 302, 308) and red.headers.get("location", "").startswith("https://")):
        bad.append("http→https 이동 꺼짐")
    if bad:
        add("bad", "허브", "문제 페이지: " + ", ".join(bad))
    else:
        add("ok", "허브", "가이드·계산기·필수 페이지·ads.txt·https 정상" + ("" if not lm else f"(빌드 {parsedate_to_datetime(lm).astimezone(KST):%m/%d %H:%M})"))


@guard("스레드")
def check_threads() -> None:
    import threads_token

    name = threads_token.check()
    if not name:
        add("warn", "스레드", "PC에 있는 토큰으로는 확인 불가(만료 또는 없음). 서버는 매일 자동 연장하므로, 스레드 앱에서 최근 게시만 눈으로 확인해 주세요")
        return
    r = get("https://graph.threads.net/v1.0/me/threads", params={"fields": "timestamp", "limit": 5, "access_token": threads_token.current()})
    ts = [dt.datetime.strptime(x["timestamp"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc) for x in r.json().get("data", [])]
    if not ts:
        add("warn", "스레드", f"@{name}: 게시 기록을 못 읽음")
    elif hours_since(ts[0]) > 72:
        add("bad", "스레드", f"@{name}: 마지막 게시가 {int(hours_since(ts[0]) // 24)}일 전")
    else:
        add("ok", "스레드", f"@{name}: 토큰 정상, 마지막 게시 {ts[0].astimezone(KST):%m/%d %H:%M}")


@guard("레시피·링크")
def check_recipes_links() -> None:
    st = json.loads((ROOT / "data" / "output" / "auto_recipes_state.json").read_text(encoding="utf-8"))
    last = st.get("last_run", "")
    if not last or (NOW.date() - dt.date.fromisoformat(last[:10])).days > 9:
        add("bad", "레시피·링크", f"주간 레시피 자동 추가가 {last or '한 번도'} 이후 안 돌았음")
    else:
        auto = json.loads((ROOT / "site_d" / "recipes_auto.json").read_text(encoding="utf-8"))
        add("ok", "레시피·링크", f"주간 레시피 자동 추가 정상(마지막 {last[:10]}, 자동 레시피 누적 {len(auto)}개)")
    try:
        lb = json.loads((ROOT / "site_d" / "links_broken.json").read_text(encoding="utf-8"))
        n = len(lb) if isinstance(lb, (list, dict)) else 0
        if n:
            add("warn", "레시피·링크", f"만료된 쿠팡 링크 {n}개(사이트에서는 자동으로 숨김)")
    except (OSError, ValueError):
        pass


@guard("구글 색인")
def check_index(history: dict) -> dict:
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    creds = service_account.Credentials.from_service_account_file(str(ROOT / "service_account.json"), scopes=["https://www.googleapis.com/auth/webmasters"])
    svc = build("searchconsole", "v1", credentials=creds, cache_discovery=False)
    props = {"hub": "sc-domain:dailyfixpoint.com", "gov": "sc-domain:gov.dailyfixpoint.com", "life": "sc-domain:life.dailyfixpoint.com",
             "tax": "sc-domain:tax.dailyfixpoint.com", "cook": "sc-domain:cook.dailyfixpoint.com"}
    label = {"hub": "허브", "cook": "냉장고", **SITES}
    rnd = random.Random(NOW.strftime("%Y%W"))
    urls = {"hub": re.findall(r"<loc>(.*?)</loc>", get(HUB + "/sitemap-hub.xml").text)}
    for h in SITES:
        links = [p["link"] for p in get(f"https://{h}.dailyfixpoint.com/wp-json/wp/v2/posts", params={"per_page": 100, "_fields": "link"}).json()]
        urls[h] = [f"https://{h}.dailyfixpoint.com/"] + links[:5] + rnd.sample(links[5:], min(9, max(0, len(links) - 5)))
    locs = [u for u in re.findall(r"<loc>(.*?)</loc>", get(COOK + "/sitemap.xml", timeout=60).text) if "/en/" not in u]
    urls["cook"] = [COOK + "/"] + rnd.sample([u for u in locs if "/recipes/" in u], 12)
    end = NOW.date() - dt.timedelta(days=3)
    start = end - dt.timedelta(days=27)
    now_stats: dict = {}
    parts = []
    for k, us in urls.items():
        ok = 0
        for u in us:
            try:
                x = svc.urlInspection().index().inspect(body={"inspectionUrl": u, "siteUrl": props[k]}).execute()
                if x["inspectionResult"]["indexStatusResult"].get("verdict") == "PASS":
                    ok += 1
            except Exception:  # noqa: BLE001
                pass
        try:
            rows = svc.searchanalytics().query(siteUrl=props[k], body={"startDate": str(start), "endDate": str(end), "dimensions": ["page"], "rowLimit": 1000}).execute().get("rows", [])
        except Exception:  # noqa: BLE001
            rows = []
        imp = int(sum(r["impressions"] for r in rows))
        clk = int(sum(r["clicks"] for r in rows))
        now_stats[k] = {"checked": len(us), "indexed": ok, "impressions": imp, "clicks": clk}
        prev = history.get(k, {})
        diff = f"(지난주 {prev['indexed']})" if prev else ""
        parts.append(f"{label[k]} {ok}/{len(us)}{diff} 노출 {imp}")
    total_idx = sum(v["indexed"] for v in now_stats.values())
    level = "ok" if total_idx >= 30 else "warn"
    add(level, "구글 색인", "표본 색인 · 28일 노출: " + " / ".join(parts)
        + ("" if level == "ok" else ". 애드센스 재신청은 색인이 수십 개 잡힌 뒤 권장"))
    return now_stats


def auto_fix() -> None:
    """PC에서 안전하게 고칠 수 있는 것은 바로 고친다(무료): 멈춘 매일 갱신 다시 돌리기, 못 올린 커밋 올리기."""
    fixed = []
    for lv, area, text in list(results):
        if lv != "bad":
            continue
        if area == "PC 매일 갱신" and ("FridgeTrending" in text or "오래된 파일" in text):
            r = subprocess.run(["powershell", "-NoProfile", "-Command", "Start-ScheduledTask -TaskName FridgeTrending"], capture_output=True, text=True, timeout=60)
            if r.returncode == 0:
                fixed.append((area, text, "매일 갱신(FridgeTrending)을 지금 다시 실행함"))
        elif area == "PC 매일 갱신" and "못 올린 커밋" in text:
            r = subprocess.run(["git", "push", "origin", "HEAD"], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=120)
            if r.returncode == 0:
                fixed.append((area, text, "깃에 다시 올림"))
    for area, text, how in fixed:
        results.remove(("bad", area, text))
        results.append(("fixed", area, f"{text} → 자동 조치: {how}"))


def render() -> str:
    order = {"bad": 0, "fixed": 1, "warn": 2, "ok": 3}
    results.sort(key=lambda x: order[x[0]])
    icon = {"bad": "⚠️", "fixed": "🔧", "warn": "🔸", "ok": "✅"}
    n_bad = sum(1 for r in results if r[0] == "bad")
    head = f"🩺 주간 자동 점검 ({NOW:%m/%d})  " + ("문제 없음" if not n_bad else f"직접 확인할 것 {n_bad}개")
    return head + "\n\n" + "\n".join(f"{icon[lv]} [{area}] {text}" for lv, area, text in results)


def send(msg: str) -> None:
    from utils.telegram_notify import send_message_sync

    for i in range(0, len(msg), 3800):   # 텔레그램 한 번에 4096자 제한
        send_message_sync(html.escape(msg[i:i + 3800]))


def main() -> int:
    """--dry: 화면만 / --auto: 점검+자동 조치+기록(텔레그램 없음, Claude 주간 점검이 이어서 처리) /
    --fallback: 최근 2일 안에 Claude 주간 점검이 끝난 표시가 없으면 직접 점검해 텔레그램으로 보냄 / 옵션 없음: 점검 후 텔레그램."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if "--fallback" in sys.argv:
        done = [f for f in OUT_DIR.glob("claude_done_*.txt") if (NOW.timestamp() - f.stat().st_mtime) < 2 * 86400]
        if done:
            print("Claude 주간 점검이 이미 끝남:", done[-1].name)
            return 0
    prev_files = sorted(OUT_DIR.glob("주간점검_*.json"))
    history = {}
    if prev_files:
        try:
            history = json.loads(prev_files[-1].read_text(encoding="utf-8")).get("index", {}) or {}
        except (OSError, ValueError):
            history = {}
    for fn in (check_cook_live, check_pc_daily, check_wordpress, check_hub, check_threads, check_recipes_links):
        fn()
    if "--dry" not in sys.argv:
        auto_fix()
    index_stats = check_index(history) if "--no-index" not in sys.argv else None
    msg = render()
    if "--fallback" in sys.argv:
        msg = msg.replace("🩺 주간 자동 점검", "🩺 주간 자동 점검(Claude 점검이 이번 주 안 돌아 기본 점검만)", 1)
    (OUT_DIR / f"주간점검_{NOW:%Y-%m-%d}.json").write_text(
        json.dumps({"time": NOW.isoformat(timespec="minutes"), "results": results, "index": index_stats or history}, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT_DIR / "latest.txt").write_text(msg, encoding="utf-8")
    print(msg)
    if "--dry" not in sys.argv and "--auto" not in sys.argv:
        send(msg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
