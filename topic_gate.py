"""발행 문지기: '이전 글과 다른 새로운 내용'이 있을 때만 새 글을 쓰게 한다.

- 세 안내소의 공개 글 전부와 비교해 같은 제도·주제를 이미 다뤘으면 새 글을 쓰지 않는다.
  예전 검사는 주제 낱말이 글자 그대로 같은지만 봐서 '실업급여 조건'·'실업급여 신청 방법'·'실업급여 계산'이
  모두 새 주제로 통과했다. 여기서는 '조건·신청·방법·계산' 같은 곁말을 떼고 핵심 주제끼리 비교한다.
- 새 글은 사이트마다 MIN_DAYS일에 한 편을 넘지 않는다(.env의 MIN_DAYS_BETWEEN_POSTS로 바꿀 수 있다).
- 정책 기준이 바뀐 제도는 새 글이 아니라 이미 있는 글을 같은 주소에서 고친다(existing_post로 찾는다).

토큰을 쓰지 않는다.
"""
from __future__ import annotations

import html as _html
import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from config import OUTPUT_DIR, settings
from utils.http import safe_get
from utils.logger import get_logger

logger = get_logger(__name__)

MIN_DAYS = int(os.environ.get("MIN_DAYS_BETWEEN_POSTS", "7") or 7)
_UA = {"User-Agent": "Mozilla/5.0"}

# 주제를 가르지 못하는 곁말. 이 말만 다르면 같은 주제로 본다.
_GENERIC = {
    "조건", "신청", "방법", "신청방법", "계산", "계산기", "계산법", "비교", "추천", "기준", "자격", "대상", "서류", "준비물", "일정", "기간", "기한",
    "금액", "혜택", "정리", "총정리", "안내", "발급", "조회", "변경", "해지", "주의사항", "종류", "차이", "급여", "지원", "지원금", "제도", "사업",
    "구매", "개통", "가입", "사용처", "선정기준", "공급", "주택공급", "후기", "절약", "줄이기", "요금", "요금제", "비용", "가격", "한도", "환급",
    "필요성", "활용", "절세", "방법론", "사용법", "고르는", "줄이는", "아끼기", "쓰는", "절차", "예방", "관리", "신고", "수령", "할인", "전환", "확인", "보증료",
}
# 표기는 달라도 같은 제도. 왼쪽 말이 나오면 오른쪽 말로 바꿔서 비교한다.
_ALIASES = [
    (r"구직급여", "실업급여"), (r"내\s*일배움카드", "내일배움카드"), (r"국민행복카드|임신[·\s]*출산\s*진료비(\s*바우처)?", "임신출산바우처"),
    (r"출산전후휴가|출산휴가\s*급여", "출산휴가"), (r"배우자\s*출산휴가", "배우자출산휴가"), (r"디딤돌\s*대출", "디딤돌"),
    (r"미국\s*주식|서학개미", "해외주식"), (r"자녀\s*세액공제", "자녀세액공제"), (r"중소기업\s*(취업)?\s*청년(\s*소득세)?(\s*감면)?", "중소기업청년감면"),
    (r"부가세|부가가치세", "부가세"), (r"간이과세자?", "간이과세"), (r"종소세", "종합소득세"), (r"종부세", "종합부동산세"),
    (r"양도세|양도소득세", "양도세"), (r"전기세|전기요금", "전기요금"), (r"장기요양(보험|등급)?", "장기요양"), (r"생애\s*최초", "생애최초"),
    (r"손\s*없는\s*날|포장\s*이사", "이사업체"), (r"1세대\s*1주택", "1세대1주택"), (r"청년\s*월세", "청년월세"), (r"기초생활\s*수급자?", "기초생활수급"),
]


# 큰 제도 이름은 겹쳐도 검색하는 사람과 답이 전혀 달라 따로 쓸 주제
_DISTINCT = {"국민연금 수령액", "연말정산 간소화", "학자금대출"}


def _norm(text: str) -> str:
    t = _html.unescape(re.sub(r"<[^>]+>", "", text or ""))
    for pat, rep in _ALIASES:
        t = re.sub(pat, rep, t)
    return t


def core(keyword: str) -> List[str]:
    """주제의 핵심 낱말들. 곁말만으로 된 주제는 원래 낱말을 그대로 쓴다."""
    words = [w for w in re.findall(r"[가-힣A-Za-z0-9\-]{2,}", _norm(keyword))]
    kept = [w for w in words if w not in _GENERIC]
    return kept or words


def same_topic(keyword: str, title: str) -> bool:
    flat = _norm(title).replace(" ", "").lower()
    words = core(keyword)
    return bool(words) and all(w.lower() in flat for w in words)


def already_covered(keyword: str, titles: List[str]) -> bool:
    """새 글을 쓸 만큼 새로운 주제가 아닌가. 핵심 낱말(세 글자 이상)이 하나라도 기존 제목에 있으면 그 글에 보탤 내용으로 본다
    ('알뜰폰 번호이동'은 알뜰폰 글에, '긴급복지 의료지원'은 긴급복지 글에)."""
    if any(same_topic(keyword, t) for t in titles):
        return True
    if keyword in _DISTINCT:
        return False
    flats = [_norm(t).replace(" ", "").lower() for t in titles]
    return any(w.lower() in f for w in core(keyword) if len(w) >= 3 for f in flats)


def published(site: str) -> List[Dict[str, Any]]:
    """한 사이트의 공개 글 전부 [{site,id,title,link,date_gmt}]. 하나라도 못 읽으면 예외(모르는 채로 쓰면 또 겹친다)."""
    base = settings.sites[site].wp_url.rstrip("/")
    rows: List[Dict[str, Any]] = []
    page = 1
    while True:
        resp = safe_get(f"{base}/wp-json/wp/v2/posts", headers=_UA, timeout=20,
                        params={"per_page": 100, "page": page, "_fields": "id,title,link,date_gmt"})
        if resp is None or resp.status_code != 200:
            raise RuntimeError(f"[Site {site}] 글 목록 조회 실패({getattr(resp, 'status_code', None)})")
        data = resp.json()
        rows += [{"site": site, "id": p["id"], "title": _html.unescape(p["title"]["rendered"]), "link": p["link"], "date_gmt": p["date_gmt"]} for p in data]
        if len(data) < 100:
            return rows
        page += 1


def all_published() -> Dict[str, List[Dict[str, Any]]]:
    return {s: published(s) for s in ("A", "B", "C")}


def existing_post(keyword: str, posts: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """이 주제를 이미 다룬 글(여럿이면 가장 먼저 쓴 글 = 대표 글)."""
    hits = [p for p in posts if same_topic(keyword, p["title"])]
    return min(hits, key=lambda p: p["date_gmt"], default=None)


def days_since_last(posts: List[Dict[str, Any]], now: Optional[datetime] = None) -> float:
    if not posts:
        return 999.0
    now = now or datetime.now(timezone.utc)
    last = max(datetime.fromisoformat(p["date_gmt"]).replace(tzinfo=timezone.utc) for p in posts)
    return (now - last) / timedelta(days=1)


def gov24_facts(keyword: str, limit: int = 2) -> List[Dict[str, str]]:
    """정부24 공식 데이터에서 이 제도의 대상·금액·기한·상세 주소를 찾는다(허브가 매일 받아 둔 저장본). 없으면 빈 목록."""
    try:
        data = json.loads((OUTPUT_DIR / "gov24_hub_cache.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    hits = [r["s"] for r in data if same_topic(keyword, (r.get("s") or {}).get("서비스명", ""))]
    hits.sort(key=lambda s: -int(s.get("조회수") or 0))
    return hits[:limit]


def gov24_block(keyword: str) -> str:
    rows = gov24_facts(keyword)
    if not rows:
        return ""
    out = ["[정부24 공식 자료 - 금액·대상·기한은 이 자료를 우선한다]"]
    for s in rows:
        out.append(f"- {s.get('서비스명')} ({s.get('소관기관명')}, 수정 {str(s.get('수정일시'))[:8]})")
        for k in ("지원대상", "선정기준", "지원내용", "신청기한", "신청방법", "전화문의"):
            if s.get(k):
                text = re.sub(r"\s+", " ", str(s[k]))[:500]
                out.append(f"  {k}: {text}")
        if s.get("상세조회URL"):
            out.append(f"  공식 상세 페이지: {s['상세조회URL']}")
    return "\n".join(out) + "\n본문에서 이 공식 상세 페이지를 한 번 이상 링크하고, 자료에 있는 금액·기준은 구체적으로 쓰세요.\n\n"
