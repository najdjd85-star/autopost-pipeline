"""LLM 호출의 단일 관문: 비용 가드 + 호출별 사용량 로그 + 배치(50% 할인) + 폭주 방지.

모든 Claude 호출은 call_message()를 거친다. 호출 직전에 오늘 누적 사용량을 검사해서 일일 예산,
일일 호출 수, 사이트별 일일 생성 수 중 하나라도 넘으면 API를 부르지 않고 LLMGuardError를 던진다
(스케줄 중복 실행·재시도 루프·수집 데이터 폭주 같은 버그가 비용으로 번지는 것을 막는 안전장치).

사용량은 data/output/api_usage.jsonl에 한 줄 JSON으로 쌓이고, `python main.py usage`로 요약해 볼 수 있다.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from config import OUTPUT_DIR, settings
from utils.logger import get_logger

logger = get_logger(__name__)

USAGE_LOG = OUTPUT_DIR / "api_usage.jsonl"

# USD / 1M tokens (표준 단가). 캐시 읽기 0.1배, 캐시 쓰기(5분) 1.25배, 배치 0.5배.
PRICES: Dict[str, tuple] = {
    "claude-sonnet-5": (2.0, 10.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-haiku-4-5": (1.0, 5.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
}
# Haiku 5.5는 입력이 10만 토큰을 넘는 요청에 다른 단가가 붙는다(웹 검색 결과가 길면 넘을 수 있다).
LONG_PROMPT_PRICES: Dict[str, tuple] = {"claude-haiku-5-5": (0.50, 2.50)}
WEB_SEARCH_USD = 0.01  # 웹 검색 1회 요금($10 / 1,000회, 토큰 요금과 별도)
_UNKNOWN_MODEL_PRICE = (5.0, 25.0)  # 모르는 모델은 비싸게 잡아서 예산 가드가 더 일찍 걸리게 한다


class LLMGuardError(RuntimeError):
    """비용 가드(일일 예산/호출 수/생성 수/프롬프트 크기)에 걸려 API 호출을 하지 않았을 때."""


def estimate_cost(model: str, usage: Any, batch: bool = False) -> float:
    price_in, price_out = PRICES.get(model, _UNKNOWN_MODEL_PRICE)
    inp = getattr(usage, "input_tokens", 0) or 0
    out = getattr(usage, "output_tokens", 0) or 0
    cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
    cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    if model in LONG_PROMPT_PRICES and inp + cache_read + cache_write > 100_000:
        price_in, price_out = LONG_PROMPT_PRICES[model]  # 입력 10만 토큰 초과 요청은 단가가 5배
    cost = (
        inp * price_in
        + out * price_out
        + cache_read * price_in * 0.1
        + cache_write * price_in * 1.25
    ) / 1_000_000
    searches = getattr(getattr(usage, "server_tool_use", None), "web_search_requests", 0) or 0
    return cost * (0.5 if batch else 1.0) + searches * WEB_SEARCH_USD


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _read_records(date: Optional[str] = None, days: int = 1) -> List[Dict[str, Any]]:
    if not USAGE_LOG.exists():
        return []
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=days - 1)).isoformat()
    records: List[Dict[str, Any]] = []
    try:
        for line in USAGE_LOG.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            rec_date = rec.get("date", "")
            if (date and rec_date == date) or (not date and rec_date >= cutoff):
                records.append(rec)
    except OSError:
        return []
    return records


def _append(record: Dict[str, Any]) -> None:
    try:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        with USAGE_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as exc:
        logger.warning("사용량 로그 기록 실패(무시): %s", exc)


def record_usage(
    purpose: str,
    model: str,
    usage: Any,
    *,
    site: Optional[str] = None,
    batch: bool = False,
    stop_reason: Optional[str] = None,
    seconds: float = 0.0,
    request_id: str = "",
) -> float:
    cost = estimate_cost(model, usage, batch)
    _append(
        {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "date": _today(),
            "kind": "llm",
            "purpose": purpose,
            "site": site,
            "model": model,
            "batch": batch,
            "input_tokens": getattr(usage, "input_tokens", 0) or 0,
            "output_tokens": getattr(usage, "output_tokens", 0) or 0,
            "cache_read_tokens": getattr(usage, "cache_read_input_tokens", 0) or 0,
            "cache_write_tokens": getattr(usage, "cache_creation_input_tokens", 0) or 0,
            "cost_usd": round(cost, 5),
            "stop_reason": stop_reason,
            "seconds": round(seconds, 1),
            "request_id": request_id,
        }
    )
    logger.info(
        "[LLM] %s%s site=%s model=%s in=%s out=%s cost=$%.4f%s",
        purpose,
        " (batch)" if batch else "",
        site or "-",
        model,
        getattr(usage, "input_tokens", 0),
        getattr(usage, "output_tokens", 0),
        cost,
        f" stop={stop_reason}" if stop_reason and stop_reason != "end_turn" and stop_reason != "tool_use" else "",
    )
    _warn_if_near_limit()
    return cost


def record_gemini(purpose: str, model: str, input_tokens: int, output_tokens: int, *, site: Optional[str] = None,
                  finish: str = "", seconds: float = 0.0) -> None:
    """무료 Gemini 호출 기록. kind="gemini"라 Claude 예산·호출 수 계산에는 들어가지 않는다."""
    _append(
        {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "date": _today(),
            "kind": "gemini",
            "purpose": purpose,
            "site": site,
            "model": model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": 0.0,
            "stop_reason": finish,
            "seconds": round(seconds, 1),
        }
    )
    logger.info("[Gemini] %s site=%s model=%s in=%s out=%s (무료)", purpose, site or "-", model, input_tokens, output_tokens)


_PENDING_ESTIMATE_USD = {"generate": 0.06}  # 배치 제출 후 결과가 오기 전까지 가드가 잡아둘 예상 비용
_DEFAULT_PENDING_ESTIMATE_USD = 0.03


def record_batch_submit(batch_id: str, purpose: str, site: Optional[str]) -> None:
    """배치를 제출한 순간 기록한다 - 프로세스가 죽어 결과를 못 받아도 가드가 이 비용을 볼 수 있게."""
    key = "generate" if purpose.startswith("generate") else purpose
    _append(
        {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "date": _today(),
            "kind": "batch_submit",
            "batch_id": batch_id,
            "purpose": purpose,
            "site": site,
            "est_cost": _PENDING_ESTIMATE_USD.get(key, _DEFAULT_PENDING_ESTIMATE_USD),
        }
    )


def record_batch_end(batch_id: str, outcome: str) -> None:
    _append(
        {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "date": _today(),
            "kind": "batch_end",
            "batch_id": batch_id,
            "outcome": outcome,
        }
    )


def _pending_batches(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    ended = {r.get("batch_id") for r in records if r.get("kind") == "batch_end"}
    return [r for r in records if r.get("kind") == "batch_submit" and r.get("batch_id") not in ended]


# 연 1회 새해 기준 조사(policy_update)는 웹 검색이 붙어 한 번에 $0.3~0.7이 든다. 글 발행 예산과 섞이면
# 조사 하루치가 글 예산을 다 먹고(2026-12-14 실제 발생) 월 한도에 닿으면 글까지 멈추므로, 예산을 따로 센다.
POLICY_PURPOSES = ("policy_update",)


def _is_policy(rec: Dict[str, Any]) -> bool:
    return rec.get("purpose") in POLICY_PURPOSES


def policy_daily_budget() -> float:
    return float(os.environ.get("POLICY_DAILY_BUDGET_USD", "0.3"))


def policy_monthly_budget() -> float:
    return float(os.environ.get("POLICY_MONTHLY_BUDGET_USD", "2"))


def today_totals() -> Dict[str, Any]:
    """cost/calls는 글 발행 등 일반 용도만(기준 조사 제외). 기준 조사는 policy_cost로 따로 준다."""
    all_records = _read_records(_today())
    records = [r for r in all_records if r.get("kind") == "llm"]
    pending = _pending_batches(all_records)
    main = [r for r in records if not _is_policy(r)]
    return {
        "calls": len(records),
        "cost": sum(r.get("cost_usd", 0.0) for r in main) + sum(r.get("est_cost", 0.0) for r in pending),
        "policy_cost": sum(r.get("cost_usd", 0.0) for r in records if _is_policy(r)),
        "records": records,
        "pending": pending,
    }


def month_cost(policy: bool = False) -> float:
    """이번 달 비용. policy=False면 기준 조사를 뺀 일반 비용, True면 기준 조사 비용만."""
    prefix = _today()[:7]
    records = [r for r in _read_records(days=31) if r.get("date", "").startswith(prefix)]
    llm = [r for r in records if r.get("kind") == "llm" and _is_policy(r) == policy]
    total = sum(r.get("cost_usd", 0.0) for r in llm)
    if not policy:
        total += sum(r.get("est_cost", 0.0) for r in _pending_batches(records))
    return total


def _alert_once(tag: str, text: str) -> None:
    """같은 날 같은 사유로는 텔레그램 알림을 한 번만 보낸다."""
    flag = OUTPUT_DIR / f".llm_alert_{_today()}_{tag}"
    if flag.exists():
        return
    try:
        flag.write_text("1")
        from utils.telegram_notify import send_message_sync

        send_message_sync(text)
    except Exception as exc:  # noqa: BLE001 - 알림 실패가 호출 흐름을 막으면 안 된다
        logger.info("LLM 알림 전송 실패(무시): %s", exc)


def _warn_if_near_limit() -> None:
    totals = today_totals()
    if totals["cost"] >= settings.llm_daily_budget_usd * 0.8:
        _alert_once(
            "daily80",
            f"⚠️ LLM 사용량 경고: 오늘 ${totals['cost']:.2f} / 일일 한도 ${settings.llm_daily_budget_usd:.2f} "
            "(80% 도달). 평소(글 3편 약 $0.16~0.35)보다 많습니다 - 중복 실행이나 루프를 확인하세요.",
        )
    month = month_cost()
    if month >= settings.llm_monthly_budget_usd * 0.8:
        _alert_once(
            "month80",
            f"⚠️ LLM 월 사용량 경고: 이번 달 ${month:.2f} / 월 한도 ${settings.llm_monthly_budget_usd:.2f} (80% 도달).",
        )
    policy_month = month_cost(policy=True)
    if policy_month >= policy_monthly_budget() * 0.8:
        _alert_once(
            "policy80",
            f"ℹ️ 새해 기준 자동 조사 비용: 이번 달 ${policy_month:.2f} / 조사 전용 한도 ${policy_monthly_budget():.2f}. "
            "한도에 닿으면 이번 달 조사만 멈추고 글 발행은 그대로 됩니다.",
        )


def check_budget(purpose: str, site: Optional[str] = None) -> None:
    """오늘 누적이 한도를 넘었으면 LLMGuardError. 호출 직전에 항상 부른다."""
    totals = today_totals()
    if purpose in POLICY_PURPOSES:
        if totals["policy_cost"] >= policy_daily_budget():
            raise LLMGuardError(f"기준 조사 일일 예산 초과: 오늘 ${totals['policy_cost']:.2f} / ${policy_daily_budget():.2f}.")
        policy_month = month_cost(policy=True)
        if policy_month >= policy_monthly_budget():
            raise LLMGuardError(
                f"기준 조사 월 예산 초과: 이번 달 ${policy_month:.2f} / ${policy_monthly_budget():.2f} "
                "(POLICY_MONTHLY_BUDGET_USD로 조정)."
            )
    elif totals["cost"] >= settings.llm_daily_budget_usd:
        raise LLMGuardError(
            f"일일 LLM 예산 초과: 오늘 ${totals['cost']:.2f} / 한도 ${settings.llm_daily_budget_usd:.2f} "
            "(LLM_DAILY_BUDGET_USD로 조정). 호출을 중단합니다."
        )
    month = month_cost()
    if purpose not in POLICY_PURPOSES and month >= settings.llm_monthly_budget_usd:
        raise LLMGuardError(
            f"월 LLM 예산 초과: 이번 달 ${month:.2f} / 한도 ${settings.llm_monthly_budget_usd:.2f} "
            "(LLM_MONTHLY_BUDGET_USD로 조정). 호출을 중단합니다."
        )
    # 연 1회 기준 갱신 조사(policy_update)는 글 생성용 하루 호출 한도와 따로 센다(자체 한도 POLICY_UPDATE_MAX_CALLS_PER_DAY).
    update_calls = sum(1 for r in totals["records"] if r.get("purpose") == "policy_update")
    if purpose == "policy_update":
        update_cap = int(os.environ.get("POLICY_UPDATE_MAX_CALLS_PER_DAY", "8"))
        if update_calls >= update_cap:
            raise LLMGuardError(f"기준 갱신 조사 일일 호출 한도 초과: 오늘 {update_calls}회 / 한도 {update_cap}회.")
    elif totals["calls"] - update_calls + len(totals["pending"]) >= settings.llm_max_calls_per_day:
        raise LLMGuardError(
            f"일일 LLM 호출 수 초과: 오늘 {totals['calls']}회 / 한도 {settings.llm_max_calls_per_day}회 "
            "(LLM_MAX_CALLS_PER_DAY로 조정). 호출을 중단합니다."
        )
    if purpose == "generate" and site:
        generations = sum(
            1 for r in totals["records"] if r.get("purpose") == "generate" and r.get("site") == site
        ) + sum(1 for r in totals["pending"] if r.get("purpose") == "generate" and r.get("site") == site)
        if generations >= settings.llm_max_generations_per_site_per_day:
            raise LLMGuardError(
                f"Site {site}의 오늘 글 생성 {generations}회 - 한도 {settings.llm_max_generations_per_site_per_day}회 "
                "초과(LLM_MAX_GENERATIONS_PER_SITE_PER_DAY로 조정). 중복 실행/루프를 의심하세요."
            )


def _prompt_chars(params: Dict[str, Any]) -> int:
    return sum(
        len(json.dumps(params.get(key, ""), ensure_ascii=False)) for key in ("system", "messages", "tools")
    )


def _run_batch(client: Any, params: Dict[str, Any], purpose: str, site: Optional[str] = None) -> Optional[Any]:
    """요청 1건짜리 배치를 만들어 결과 Message를 돌려준다. 실패/시간초과면 None(호출부가 일반 호출로 폴백)."""
    custom_id = f"{purpose}-{uuid.uuid4().hex[:8]}"
    try:
        batch = client.messages.batches.create(requests=[{"custom_id": custom_id, "params": params}])
    except Exception as exc:  # noqa: BLE001
        logger.warning("[LLM] 배치 생성 실패 - 일반 호출로 폴백: %s", exc)
        return None
    record_batch_submit(batch.id, purpose, site)
    outcome_box = {"outcome": "fallback"}
    try:
        return _wait_for_batch(client, batch, custom_id, outcome_box)
    finally:
        record_batch_end(batch.id, outcome_box["outcome"])


def _wait_for_batch(client: Any, batch: Any, custom_id: str, outcome_box: Dict[str, str]) -> Optional[Any]:
    """제출된 배치를 기다려 결과를 돌려준다(시간초과 시 취소). outcome_box에 결과 사유를 남긴다."""
    deadline = time.time() + settings.llm_batch_timeout_seconds
    delay = 5.0
    ended = False
    while time.time() < deadline:
        try:
            batch = client.messages.batches.retrieve(batch.id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[LLM] 배치 상태 조회 실패(재시도): %s", exc)
        else:
            if batch.processing_status == "ended":
                ended = True
                break
        time.sleep(delay)
        delay = min(delay * 1.5, 30.0)

    if not ended:
        logger.warning("[LLM] 배치가 %ss 안에 안 끝나 취소하고 일반 호출로 폴백합니다.", settings.llm_batch_timeout_seconds)
        try:
            client.messages.batches.cancel(batch.id)
            for _ in range(18):  # 취소 직전에 이미 처리됐을 수 있어 결과를 최대 90초 더 확인
                time.sleep(5)
                batch = client.messages.batches.retrieve(batch.id)
                if batch.processing_status == "ended":
                    break
        except Exception as exc:  # noqa: BLE001
            logger.warning("[LLM] 배치 취소 중 오류(무시): %s", exc)

    try:
        for result in client.messages.batches.results(batch.id):
            if result.custom_id == custom_id and result.result.type == "succeeded":
                outcome_box["outcome"] = "succeeded"
                return result.result.message
            if result.custom_id == custom_id:
                logger.warning("[LLM] 배치 결과 %s - 일반 호출로 폴백", result.result.type)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[LLM] 배치 결과 조회 실패 - 일반 호출로 폴백: %s", exc)
    return None


def call_message(
    client: Any,
    *,
    purpose: str,
    site: Optional[str] = None,
    use_batch: bool = False,
    **params: Any,
) -> Any:
    """가드 검사 -> (배치 시도 ->) 일반 호출 -> 사용량 기록. 반환값은 anthropic Message."""
    check_budget(purpose, site)

    size = _prompt_chars(params)
    if size > settings.llm_max_prompt_chars:
        raise LLMGuardError(
            f"프롬프트가 비정상적으로 큽니다({size:,}자 > {settings.llm_max_prompt_chars:,}자). "
            "수집 데이터 폭주를 의심해 호출을 중단합니다(LLM_MAX_PROMPT_CHARS로 조정)."
        )

    model = params.get("model", "")
    started = time.time()
    message = None
    batched = False
    if use_batch and settings.llm_use_batch:
        message = _run_batch(client, params, purpose, site)
        batched = message is not None
    if message is None:
        message = client.messages.create(**params)

    record_usage(
        purpose,
        model,
        getattr(message, "usage", None),
        site=site,
        batch=batched,
        stop_reason=getattr(message, "stop_reason", None),
        seconds=time.time() - started,
        request_id=getattr(message, "id", ""),
    )
    return message


# ---------------------------------------------------------------------------
# 이미지 생성 비용 가드 (Gemini/Flux 유료 생성만 횟수를 센다)
# ---------------------------------------------------------------------------
def image_generation_allowed() -> bool:
    count = sum(1 for r in _read_records(_today()) if r.get("kind") == "image")
    if count >= settings.image_max_per_day:
        logger.warning("[IMG] 일일 유료 이미지 생성 한도(%s) 도달 - 무료 폴백만 사용합니다.", settings.image_max_per_day)
        return False
    return True


def record_image(source: str, site: Optional[str] = None) -> None:
    _append(
        {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "date": _today(),
            "kind": "image",
            "source": source,
            "site": site,
        }
    )


# ---------------------------------------------------------------------------
# CLI 요약 (python main.py usage)
# ---------------------------------------------------------------------------
def format_summary(days: int = 7) -> str:
    records = _read_records(days=days)
    if not records:
        return "사용량 기록이 없습니다."
    by_day: Dict[str, Dict[str, float]] = {}
    by_purpose: Dict[str, Dict[str, float]] = {}
    for rec in records:
        day = by_day.setdefault(rec["date"], {"calls": 0, "cost": 0.0, "images": 0})
        if rec.get("kind") == "image":
            day["images"] += 1
            continue
        if rec.get("kind") == "gemini":
            day["gemini"] = day.get("gemini", 0) + 1
            continue
        if rec.get("kind") != "llm":
            continue
        day["calls"] += 1
        day["cost"] += rec.get("cost_usd", 0.0)
        purpose = by_purpose.setdefault(rec.get("purpose", "?"), {"calls": 0, "cost": 0.0})
        purpose["calls"] += 1
        purpose["cost"] += rec.get("cost_usd", 0.0)
    lines = [f"최근 {days}일 LLM 사용량 (일일 한도 ${settings.llm_daily_budget_usd:.2f}, 호출 {settings.llm_max_calls_per_day}회)"]
    for day in sorted(by_day):
        d = by_day[day]
        lines.append(f"  {day}  호출 {int(d['calls'])}회  ${d['cost']:.3f}  이미지(유료) {int(d['images'])}장  무료 Gemini {int(d.get('gemini', 0))}회")
    lines.append("용도별:")
    for name, p in sorted(by_purpose.items(), key=lambda kv: -kv[1]["cost"]):
        lines.append(f"  {name:<18} {int(p['calls'])}회  ${p['cost']:.3f}")
    lines.append(f"합계 ${sum(d['cost'] for d in by_day.values()):.3f}")
    return "\n".join(lines)


def reap_orphan_batches(client: Any) -> int:
    """데몬 시작 시 호출: 이전 프로세스가 제출만 하고 끝내지 못한 배치를 취소한다(결과는 어차피 버려지므로)."""
    records = _read_records(days=2)
    orphans = _pending_batches(records)
    reaped = 0
    for rec in orphans:
        try:
            client.messages.batches.cancel(rec["batch_id"])
        except Exception as exc:  # noqa: BLE001 - 이미 끝났거나 만료된 배치일 수 있다
            logger.info("[LLM] 고아 배치 %s 취소 불가(무시): %s", rec["batch_id"], exc)
        record_batch_end(rec["batch_id"], "reaped")
        reaped += 1
    if reaped:
        logger.warning("[LLM] 이전 실행에서 끝내지 못한 배치 %s건을 정리했습니다.", reaped)
    return reaped
