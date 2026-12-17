"""
통합 스케줄러 & CLI 엔트리포인트.

CLI:
    python main.py run-now [site_a|site_b|site_c|all]
    python main.py preview [site_a|site_b|site_c]   # 어디에도 등록/발행하지 않고 로컬 미리보기만 생성
    python main.py refresh-check
    python main.py send-newsletter
    python main.py daemon          # 스케줄러+텔레그램봇+Flask 구독서버 상시 구동

스케줄:
    매일 11:00 UTC(KST 20:00) -> 사이트별 콘텐츠 생성 + 텔레그램 승인 요청 파이프라인
    매주 월요일 08:00  -> 주간 뉴스레터 발송
    매주 일요일 23:00  -> 서치콘솔 순위 방어 점검
    30분마다          -> 자동발행 점검 (AUTO_PUBLISH_TIMEOUT_HOURS 초과 대기건 자동 발행)

영상(쇼츠/롱폼) 렌더링은 지원하지 않는다 - 워드프레스 발행 + 색인핑/스레드/
핀터레스트 배포만 수행한다(유튜브/인스타그램 릴스는 영상이 필요해 제외).
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import webbrowser
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import schedule

import telegram_bot
from config import BASE_DIR, OUTPUT_DIR, settings, validate_config
from constants import SITE_BADGES, SITE_CLI_ALIASES, SITE_KEYS
from content_updater import run_rank_check
from generator import GeneratorNotConfiguredError, generate_post
from topic_planner import NoFreshTopic
from layout_variants import VARIANTS
from llm_usage import format_summary
from image_hybrid_engine import process_image_slots
from newsletter_system import build_and_send_weekly_newsletter, run_flask_server
from calculator_library import inject_calculator
from smart_affiliate_matcher import inject_affiliate_slots
from utils.http import safe_get
from utils.logger import get_logger
from utils.telegram_notify import send_message_sync
from wp_client import WordPressClient

logger = get_logger(__name__)


def _resolve_sites(site_arg: str) -> List[str]:
    site_arg = site_arg.lower()
    if site_arg == "all":
        return list(SITE_KEYS)
    if site_arg in SITE_CLI_ALIASES:
        return [SITE_CLI_ALIASES[site_arg]]
    if site_arg.upper() in SITE_KEYS:
        return [site_arg.upper()]
    raise ValueError(f"알 수 없는 site 인자: {site_arg!r} (site_a/site_b/site_c/all 중 하나)")


def _is_api_limit_error(exc: Exception) -> bool:
    """Anthropic 콘솔에서 정한 월 사용 한도에 걸린 오류인지(한도가 풀리기 전에는 재시도해도 소용없다)."""
    return "reached your specified API usage limits" in str(exc)


def _notify_api_limit_once(exc: Exception) -> None:
    """같은 날 사이트 3개가 똑같은 오류를 3번 보내지 않도록 하루 한 번만 한도 안내를 보낸다(한도를 올리면 다음 실행부터 자동 재개)."""
    import json
    import re
    from datetime import datetime, timedelta, timezone
    from pathlib import Path

    marker = Path(__file__).resolve().parent / "data" / "output" / "limit_notice.json"
    today = datetime.now().strftime("%Y-%m-%d")
    try:
        if json.loads(marker.read_text(encoding="utf-8")).get("date") == today:
            return
    except Exception:  # noqa: BLE001
        pass
    when = ""
    m = re.search(r"regain access on (\d{4})-(\d{2})-(\d{2}) at (\d{2}):(\d{2}) UTC", str(exc))
    if m:
        dt = datetime(*[int(x) for x in m.groups()], tzinfo=timezone.utc) + timedelta(hours=9)
        when = f"{dt.month}/{dt.day} {dt.hour:02d}:{dt.minute:02d}(한국시간)부터 자동으로 다시 됩니다. "
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"date": today}), encoding="utf-8")
    except OSError:
        pass
    send_message_sync(
        "⏸️ Claude API 월 사용 한도에 도달해 오늘 글 생성을 건너뜁니다. " + when
        + "지금 바로 쓰려면 Anthropic 콘솔 → Settings → Limits 에서 한도를 올리세요(올리면 다음 실행부터 자동 재개)."
    )


def _run_site_pipeline(
    site: str,
    keyword: Optional[str] = None,
    layout: Optional[str] = None,
    persona: Optional[str] = None,
    use_batch: bool = False,
) -> None:
    logger.info("[Site %s] 콘텐츠 생성 파이프라인 시작", site)
    try:
        draft = generate_post(
            site, base_keyword=keyword, layout=layout, persona=persona, use_batch=use_batch
        )
    except GeneratorNotConfiguredError as exc:
        logger.warning("[Site %s] 콘텐츠 생성 불가: %s", site, exc)
        send_message_sync(f"⚠️ [Site {site}] ANTHROPIC_API_KEY 미설정으로 콘텐츠 생성을 건너뜁니다.")
        return
    except NoFreshTopic as exc:
        logger.info("%s", exc)
        return  # 쉬는 날이 보통이라 매일 알리지 않는다(주간 점검 보고에 새 글·고친 글 수가 나온다)
    except Exception as exc:  # noqa: BLE001
        if _is_api_limit_error(exc):
            logger.warning("[Site %s] Claude API 사용 한도 도달: %s", site, exc)
            _notify_api_limit_once(exc)
            return
        logger.exception("[Site %s] 콘텐츠 생성 중 예기치 못한 오류: %s", site, exc)
        send_message_sync(f"❌ [Site {site}] 콘텐츠 생성 중 오류: {exc}")
        return

    logger.info("[Site %s] 콘텐츠 생성 완료: %s", site, draft.get("title"))

    approval_id = telegram_bot.send_approval_request_sync(site, draft)
    if approval_id is None:
        logger.warning("[Site %s] 텔레그램 승인 요청을 보내지 못했습니다 (설정을 확인하세요).", site)
    else:
        logger.info(
            "[Site %s] 텔레그램 승인 요청 발송 완료 (approval_id=%s). 승인 버튼 클릭은 "
            "데몬(daemon)이 폴링 중이어야 처리됩니다.",
            site,
            approval_id,
        )


def cmd_run_now(
    site_arg: str,
    keyword: Optional[str] = None,
    layout: Optional[str] = None,
    persona: Optional[str] = None,
    use_batch: bool = False,
) -> None:
    for site in _resolve_sites(site_arg):
        _run_site_pipeline(site, keyword, layout, persona, use_batch)


def _build_preview_document(site: str, draft: Dict[str, Any], rendered_html: str) -> str:
    """워드프레스/SNS 어디에도 발행하지 않는 순수 로컬 미리보기 HTML 문서를 만든다."""
    badge = SITE_BADGES.get(site, site)

    def esc(text: str) -> str:
        return (text or "").replace("<", "&lt;").replace(">", "&gt;")

    return f"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8">
<title>[미리보기] {esc(draft.get('title',''))}</title>
<style>
  body{{font-family:'Malgun Gothic',sans-serif;max-width:820px;margin:0 auto;padding:24px;
       background:#f4f6fb;color:#1b2036;}}
  .banner{{background:#fff3cd;border:1px solid #ffe08a;color:#7a5b00;padding:12px 16px;
       border-radius:8px;margin-bottom:20px;font-size:14px;line-height:1.6;}}
  .post{{background:#fff;border-radius:12px;padding:28px;box-shadow:0 1px 3px rgba(0,0,0,.08);}}
  .badge{{display:inline-block;background:#24406b;color:#fff;font-size:12px;font-weight:700;
       padding:4px 10px;border-radius:999px;margin-bottom:10px;}}
  details{{margin-top:22px;background:#fff;border-radius:12px;padding:16px 20px;
       box-shadow:0 1px 3px rgba(0,0,0,.08);}}
  summary{{font-weight:700;cursor:pointer;}}
  .field{{margin:14px 0;}}
  .field b{{display:block;color:#555;font-size:12px;margin-bottom:4px;}}
  .field div, .field ul{{background:#f7f8fc;border-radius:8px;padding:10px 12px;font-size:14px;
       white-space:pre-wrap;}}
</style></head>
<body>
  <div class="banner">⚠️ 이 페이지는 로컬 미리보기입니다. 워드프레스·스레드·핀터레스트
  어디에도 등록/발행되지 않았습니다. 실제로 발행하려면 GUI/텔레그램에서 승인 절차를 거쳐야 합니다.</div>
  <div class="post">
    <span class="badge">{badge}</span>
    {rendered_html}
  </div>
  <details>
    <summary>다른 채널용 콘텐츠 (스레드 / 핀터레스트)</summary>
    <div class="field"><b>스레드 본문 (threads_post)</b><div>{esc(draft.get('threads_post',''))}</div></div>
    <div class="field"><b>스레드 첫 댓글 (threads_comment)</b><div>{esc(draft.get('threads_comment',''))}</div></div>
    <div class="field"><b>핀터레스트 설명 (pinterest_desc)</b><div>{esc(draft.get('pinterest_desc',''))}</div></div>
  </details>
</body></html>"""


def _preview_site(
    site: str, keyword: Optional[str] = None, layout: Optional[str] = None, persona: Optional[str] = None
) -> None:
    """콘텐츠를 생성하되 워드프레스/SNS 어디에도 등록하지 않고 로컬 파일로만 저장한다."""
    logger.info("[Site %s] 미리보기 전용 콘텐츠 생성 시작 (발행하지 않음)", site)
    try:
        draft = generate_post(site, base_keyword=keyword, layout=layout, persona=persona)
    except GeneratorNotConfiguredError as exc:
        logger.warning("[Site %s] 미리보기 생성 불가: %s", site, exc)
        return
    except Exception as exc:  # noqa: BLE001
        logger.exception("[Site %s] 미리보기 생성 중 예기치 못한 오류: %s", site, exc)
        return

    # 이미지/제휴 슬롯도 실제 로직 그대로 처리한다 - 단, WordPressClient는
    # 미디어 업로드에만 쓰이고 create_draft_post/publish_post는 절대 호출하지
    # 않으므로 워드프레스에는 아무것도 등록되지 않는다.
    wp = WordPressClient(site)
    html = draft.get("html_content", "")
    html = process_image_slots(html, draft.get("image_prompts", {}), wp, post_id=0)
    html = inject_calculator(html, draft.get("calculator_type"))
    html = inject_affiliate_slots(html, post_id=0, site=site, keyword=draft.get("keyword", ""))

    preview_dir = OUTPUT_DIR / "previews"
    preview_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = preview_dir / f"{site}_{ts}.json"
    html_path = preview_dir / f"{site}_{ts}.html"

    json_path.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
    html_path.write_text(_build_preview_document(site, draft, html), encoding="utf-8")

    logger.info("[Site %s] 미리보기 저장 완료 (미발행): %s", site, html_path)
    try:
        webbrowser.open(html_path.as_uri())
    except Exception as exc:  # noqa: BLE001
        logger.info("브라우저 자동 열기 실패 - 파일을 직접 열어주세요: %s (%s)", html_path, exc)


def cmd_preview(
    site_arg: str, keyword: Optional[str] = None, layout: Optional[str] = None, persona: Optional[str] = None
) -> None:
    for site in _resolve_sites(site_arg):
        _preview_site(site, keyword, layout, persona)


def cmd_test_approval(site_arg: str) -> None:
    """Claude를 호출하지 않고, 더미 내용으로 텔레그램 승인 카드+쇼츠 영상만 테스트 발송한다."""
    for site in _resolve_sites(site_arg):
        ok = telegram_bot.send_test_approval_card(site)
        if ok:
            logger.info("[Site %s] 테스트 승인 카드 발송 완료 - 텔레그램을 확인하세요.", site)
        else:
            logger.warning("[Site %s] 테스트 승인 카드 발송 실패 (TELEGRAM_BOT_TOKEN/ADMIN_CHAT_ID 확인).", site)


def cmd_publish(approval_id: str) -> None:
    """실제 발행(WP + 나머지 채널 배포). 승인/자동발행 시 자동으로 호출된다."""
    telegram_bot.run_publish_stage_sync(approval_id)


def cmd_refresh_check() -> None:
    for site in SITE_KEYS:
        try:
            run_rank_check(site)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[Site %s] 순위 방어 점검 중 오류: %s", site, exc)


def cmd_send_newsletter() -> None:
    result = build_and_send_weekly_newsletter()
    logger.info("뉴스레터 발송 결과: %s", result)


def _skip_flag_matches_today() -> bool:
    """data/output/.skip_run_date에 오늘(UTC) 날짜가 적혀 있으면 오늘 스케줄 실행만 건너뛴다."""
    try:
        flagged = (OUTPUT_DIR / ".skip_run_date").read_text().strip()
    except OSError:
        return False
    return flagged == datetime.now(timezone.utc).date().isoformat()


def _run_sites_parallel(sites: List[str]) -> None:
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=len(sites)) as pool:
        futures = {site: pool.submit(_run_site_pipeline, site, None, None, None, True) for site in sites}
        for site, future in futures.items():
            try:
                future.result()
            except Exception as exc:  # noqa: BLE001
                logger.exception("[Site %s] 병렬 생성 중 예기치 못한 오류: %s", site, exc)


# B사이트 식비 글 5편을 아침·저녁 예약으로 내보내는 동안은 자동 글을 쉰다(하루 2편 유지). 이 날짜(한국시간)부터 다시 쓴다.
AUTO_POST_RESUME = {"B": "2026-11-07"}


def _daily_sites() -> List[str]:
    today = (datetime.now(timezone.utc) + timedelta(hours=9)).date().isoformat()
    return [site for site in SITE_KEYS if today >= AUTO_POST_RESUME.get(site, "")]


def daily_pipeline_job() -> None:
    """매일 확인하지만 매일 쓰지는 않는다: 새로운 주제가 있거나 정책 기준이 바뀐 글이 있을 때만 쓴다(topic_gate.py)."""
    if _skip_flag_matches_today():
        logger.info("=== 오늘 날짜가 .skip_run_date와 같아 일일 포스팅을 건너뜁니다 ===")
        return
    logger.info("=== 일일 포스팅 파이프라인 시작 (스케줄) ===")
    # 스케줄 실행은 급하지 않으니 배치(50% 할인)로 생성한다. 실패/시간초과 시 자동으로 일반 호출.
    # 배치는 건당 몇 분~수십 분 걸릴 수 있어서 3개 사이트를 동시에 제출해 대기 시간이 합이 아니라 최댓값이 되게 한다.
    sites = _daily_sites()
    if settings.llm_use_batch:
        _run_sites_parallel(sites)
    else:
        for site in sites:
            _run_site_pipeline(site)


def weekly_newsletter_job() -> None:
    logger.info("=== 주간 뉴스레터 발송 시작 (스케줄) ===")
    cmd_send_newsletter()


def sunday_rankcheck_job() -> None:
    logger.info("=== 일요일 순위 방어 점검 시작 (스케줄) ===")
    cmd_refresh_check()


def auto_publish_check_job() -> None:
    telegram_bot.check_expired_approvals_and_auto_publish_sync()


def threads_queue_job() -> None:
    """예약된 스레드 게시 중 때가 된 것을 한 건 올린다(시간대/간격/한도/차단기는 threads_guard가 판단)."""
    try:
        import threads_guard

        threads_guard.process_due()
    except Exception as exc:  # noqa: BLE001 - 스레드 문제가 다른 스케줄 작업을 막으면 안 된다
        logger.warning("스레드 예약 처리 중 오류(무시): %s", exc)


def threads_casual_job() -> None:
    """링크 없는 일상 글을 가끔 예약한다(계정이 홍보용 자동 게시로만 보이지 않게)."""
    try:
        import threads_casual

        threads_casual.maybe_schedule_casual()
    except Exception as exc:  # noqa: BLE001
        logger.warning("스레드 일상 글 예약 중 오류(무시): %s", exc)


def policy_watch_job() -> None:
    """정책 변화 감시: 고정 날짜 알림 + 월 1회 신규/수정 제도 점검 + 팩트 시트 기준 연도 점검(토큰 0)."""
    try:
        import policy_watch

        policy_watch.run_daily_checks()
    except Exception as exc:  # noqa: BLE001
        logger.warning("정책 변화 감시 중 오류(무시): %s", exc)


def standards_update_job() -> None:
    """기준 연도 자동 갱신: 12/20~3/31(매일)과 월요일(재시도)에, 낡은 팩트 시트를 공식 사이트 기준으로 조사·검증해 갱신."""
    try:
        import standards_updater

        standards_updater.run_daily()
    except Exception as exc:  # noqa: BLE001
        logger.warning("기준 자동 갱신 중 오류(무시): %s", exc)


def search_demand_job() -> None:
    """검색 수요 갱신: 시드 키워드 자동완성(7일마다)·서치콘솔 검색어(매일)·네이버 검색량(키가 있을 때). 토큰 0."""
    try:
        import search_demand

        search_demand.run_daily()
    except Exception as exc:  # noqa: BLE001
        logger.warning("검색 수요 갱신 중 오류(무시): %s", exc)


def hub_build_job() -> None:
    """허브 홈 페이지를 최신 글·제도 기준으로 다시 만든다(data/output/hub/index.html). 실제 허브에 올리는 것은 HUB_PUBLISH_PATH를 설정했을 때만."""
    # 데몬이 오래 켜져 있으면 예전에 불러온 hub_builder 코드로 계속 만들어(새 템플릿 + 옛 코드) 계산기 페이지 같은 새 파일이 빠졌다.
    # 그래서 매번 새 프로세스로 실행해 git pull 한 최신 코드가 바로 쓰이게 한다.
    import subprocess

    try:
        res = subprocess.run([sys.executable, str(BASE_DIR / "hub_builder.py"), "--publish"],
                             capture_output=True, text=True, encoding="utf-8", timeout=900, cwd=str(BASE_DIR))
        if res.returncode != 0:
            logger.warning("허브 생성 실패(무시): %s", (res.stderr or res.stdout)[-300:])
        else:
            logger.info("허브 생성: %s", (res.stdout or "").strip()[-300:])
    except Exception as exc:  # noqa: BLE001
        logger.warning("허브 생성 중 오류(무시): %s", exc)


def threads_token_job() -> None:
    """스레드 토큰(60일짜리)을 7일마다 연장하고, 만료됐으면 텔레그램으로 알린다."""
    try:
        import threads_token

        threads_token.daily_check()
    except Exception as exc:  # noqa: BLE001
        logger.warning("스레드 토큰 점검 중 오류(무시): %s", exc)


def wp_cron_ping_job() -> None:
    """방문이 적으면 워드프레스 예약 글이 제시간에 안 나갈 수 있어서 예약 실행을 직접 깨운다."""
    for site in SITE_KEYS:
        if settings.sites[site].wp_url:
            safe_get(settings.sites[site].wp_url.rstrip("/") + "/wp-cron.php", timeout=10)


def _register_schedule_jobs() -> None:
    schedule.every().day.at(settings.schedule_time).do(daily_pipeline_job)
    schedule.every().day.at("13:30").do(hub_build_job)  # 서버 UTC 13:30 = 한국 22:30 (글 발행이 끝난 뒤)
    schedule.every().day.at("00:20").do(policy_watch_job)  # 서버 UTC 00:20 = 한국 09:20
    schedule.every().day.at("00:40").do(standards_update_job)  # 서버 UTC 00:40 = 한국 09:40
    schedule.every().day.at("00:50").do(search_demand_job)  # 서버 UTC 00:50 = 한국 09:50
    schedule.every(30).minutes.do(auto_publish_check_job)
    schedule.every(10).minutes.do(wp_cron_ping_job)
    schedule.every(5).minutes.do(threads_queue_job)
    schedule.every(3).hours.do(threads_casual_job)
    schedule.every().day.at("01:10").do(threads_token_job)  # 서버 UTC 01:10 = 한국 10:10, 스레드 토큰 7일마다 자동 연장·만료 알림

    # NEWSLETTER_SCHEDULE_TIME 예: "Monday 08:00"
    try:
        day_str, time_str = settings.newsletter_schedule_time.split(" ", 1)
        getattr(schedule.every(), day_str.lower()).at(time_str).do(weekly_newsletter_job)
    except (ValueError, AttributeError):
        logger.warning(
            "NEWSLETTER_SCHEDULE_TIME(%s) 형식이 올바르지 않아 기본값(월 08:00)을 사용합니다.",
            settings.newsletter_schedule_time,
        )
        schedule.every().monday.at("08:00").do(weekly_newsletter_job)

    schedule.every().sunday.at("23:00").do(sunday_rankcheck_job)


def start_scheduler_loop() -> None:
    _register_schedule_jobs()
    logger.info(
        "스케줄러 시작 - 매일 %s 포스팅 / %s 뉴스레터 / 매주 일요일 23:00 순위점검 / "
        "30분마다 자동발행 점검(%s시간 초과 대기건)",
        settings.schedule_time,
        settings.newsletter_schedule_time,
        settings.auto_publish_timeout_hours,
    )
    while True:
        schedule.run_pending()
        time.sleep(30)


_LEGACY_AFFILIATE_FILES = (
    "data/cache/adpick_offers.json",
    "data/output/coupang_bank_cache.json",
    "data/output/coupang_probes.json",
    "data/output/coupang_api_guard.json",
    "data/output/coupang_link_check.log",
)


def _remove_legacy_affiliate_files() -> None:
    """제휴 명의 변경으로 안 쓰는 옛 계정 캐시를 지운다(데몬 계정 소유 파일은 SSH 계정이 못 지우므로 데몬이 직접)."""
    for rel in _LEGACY_AFFILIATE_FILES:
        try:
            (BASE_DIR / rel).unlink()
            logger.info("옛 제휴 캐시 삭제: %s", rel)
        except FileNotFoundError:
            pass
        except OSError as exc:
            logger.info("옛 제휴 캐시 삭제 실패(무시): %s %s", rel, exc)


def cmd_daemon() -> None:
    _remove_legacy_affiliate_files()
    try:
        from generator import _get_client
        from llm_usage import reap_orphan_batches

        client = _get_client()
        if client is not None:
            reap_orphan_batches(client)
    except Exception as exc:  # noqa: BLE001 - 정리 실패가 데몬 기동을 막으면 안 된다
        logger.info("고아 배치 정리 건너뜀: %s", exc)

    threading.Thread(target=run_flask_server, name="flask-subscribe", daemon=True).start()
    logger.info("Flask 구독 서버 스레드 시작 (포트 5000)")

    bot_thread = telegram_bot.start_bot_in_thread()
    if bot_thread is None:
        logger.warning("텔레그램 봇이 시작되지 않았습니다 (토큰 미설정). 승인 알림 없이 계속 진행합니다.")

    try:
        start_scheduler_loop()
    except KeyboardInterrupt:
        logger.info("종료 신호 수신 - 데몬을 종료합니다.")
        telegram_bot.stop_bot()


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="3사이트 통합 패시브 미디어 파이프라인 CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_now = subparsers.add_parser("run-now", help="즉시 콘텐츠 생성 파이프라인 실행")
    run_now.add_argument("site", choices=["site_a", "site_b", "site_c", "all"])
    run_now.add_argument("--keyword", help="오늘의 메인 키워드를 직접 지정 (사이트 하나만 지정할 때)")
    run_now.add_argument("--layout", choices=sorted(VARIANTS), help="글 구조를 직접 지정")
    run_now.add_argument("--persona", help="타깃 상황을 직접 지정 (사이트 하나만 지정할 때)")
    run_now.add_argument("--batch", action="store_true", help="배치 API(50%% 할인)로 생성 - 몇 분 더 걸림")

    preview = subparsers.add_parser(
        "preview", help="어디에도 등록/발행하지 않고 로컬 미리보기 파일만 생성"
    )
    preview.add_argument("site", choices=["site_a", "site_b", "site_c", "all"])
    preview.add_argument("--keyword", help="메인 키워드를 직접 지정 (사이트 하나만 지정할 때)")
    preview.add_argument("--layout", choices=sorted(VARIANTS), help="글 구조를 직접 지정")
    preview.add_argument("--persona", help="타깃 상황을 직접 지정 (사이트 하나만 지정할 때)")

    test_approval = subparsers.add_parser(
        "test-approval", help="Claude 호출 없이 더미 내용으로 텔레그램 승인 카드만 테스트 발송"
    )
    test_approval.add_argument("site", choices=["site_a", "site_b", "site_c", "all"])

    usage = subparsers.add_parser("usage", help="최근 LLM 호출 비용/횟수 요약 (api_usage.jsonl)")
    usage.add_argument("--days", type=int, default=7)

    subparsers.add_parser("refresh-check", help="서치콘솔 순위 방어 점검 즉시 실행")
    subparsers.add_parser("send-newsletter", help="주간 뉴스레터 즉시 발송")
    subparsers.add_parser("daemon", help="스케줄러+텔레그램봇+구독서버 상시 구동")

    # telegram_bot.py가 승인 콜백/자동발행 시점에 별도 프로세스로 띄울 때
    # 내부적으로 사용하는 커맨드다 - 직접 실행할 일은 거의 없다.
    publish = subparsers.add_parser(
        "publish", help="[내부용] 워드프레스 발행 + 나머지 채널(색인핑/스레드/핀터레스트) 배포"
    )
    publish.add_argument("approval_id")

    return parser


def main() -> None:
    report = validate_config()
    if report["missing_required"]:
        logger.warning(
            "필수 설정이 누락되었습니다: %s (콘텐츠 생성 등 관련 기능은 호출 시 실패합니다)",
            report["missing_required"],
        )

    parser = build_arg_parser()
    args = parser.parse_args()

    if args.command in ("run-now", "preview") and args.keyword and args.site == "all":
        parser.error("--keyword는 site_a/site_b/site_c 중 하나와 함께 써야 합니다.")

    if args.command == "run-now":
        cmd_run_now(args.site, args.keyword, args.layout, args.persona, use_batch=args.batch)
    elif args.command == "preview":
        cmd_preview(args.site, args.keyword, args.layout, args.persona)
    elif args.command == "usage":
        print(format_summary(args.days))
    elif args.command == "test-approval":
        cmd_test_approval(args.site)
    elif args.command == "refresh-check":
        cmd_refresh_check()
    elif args.command == "send-newsletter":
        cmd_send_newsletter()
    elif args.command == "daemon":
        cmd_daemon()
    elif args.command == "publish":
        cmd_publish(args.approval_id)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
