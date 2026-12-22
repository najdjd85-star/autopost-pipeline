"""냉장고 파먹기(사이트 D) 정적 사이트 빌드. 서버·AI 호출 없이 site_d/dist 에 HTML을 만든다.

실행: venv/Scripts/python.exe site_d/build.py            (dist 생성)
      SITE_D_BASE=https://주소 venv/Scripts/python.exe site_d/build.py   (사이트맵·canonical 주소 지정)
미리보기: venv/Scripts/python.exe -m http.server 8791 --directory site_d/dist
"""
from __future__ import annotations

import html
import json
import re
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import i18n  # noqa: E402
from i18n import T  # noqa: E402
from nutrition_data import DAILY, EXTRA, NUTRI, compute  # noqa: E402
from prices import KAMIS_DATE, LIVE_DATE, ONLINE_DATE, PRICE_100G, cost_per_serving  # noqa: E402
from recipes_data import ALIASES, CATEGORIES, EMOJI, RECIPE_CATS, RECIPE_ICON, RECIPES, STAPLE_DEFAULTS, STAPLES  # noqa: E402

STEP_IMAGES = os.environ.get("SITE_D_STEP_IMAGES", "0") == "1"  # AI 단계 이미지는 장면이 자주 틀려서 기본으로 끈다
BASE = os.environ.get("SITE_D_BASE", "https://cook.dailyfixpoint.com").rstrip("/")
SITE_NAME = "냉장고 파먹기"   # 화면에는 site_name() 으로(언어별 이름)
DIST = HERE / "dist"
COUPANG_DISCLOSURE = "이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다."
FTC_DISCLOSURE = "이 사이트에는 제휴마케팅이 포함된 링크가 있으며 구매 시 커미션을 지급받을 수 있습니다."
REL = "sponsored nofollow noopener noreferrer"
ADSENSE_CLIENT = "ca-pub-5672149391967711"   # 허브·워드프레스와 같은 계정
FOOD_API = "https://life.dailyfixpoint.com/wp-json/wp/v2/"   # B사이트 식비 글을 가져오는 주소
GA_ID = "G-76Q2YM2QTY"   # 구글 애널리틱스(cook·허브 공용)
CONTACT_EMAIL = "najdjd85@gmail.com"          # 허브 문의 쪽과 같은 공개 주소
ADSENSE_TAG = f'<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={ADSENSE_CLIENT}" crossorigin="anonymous"></script>'


GA_TAG = (f'<script async src="https://www.googletagmanager.com/gtag/js?id={GA_ID}"></script>'
          f"<script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments);}}gtag('js',new Date());gtag('config','{GA_ID}');</script>")


def esc(s: str) -> str:
    return html.escape(s, quote=True)


def site_name() -> str:
    return T(SITE_NAME)


def recs() -> list:
    """지금 만드는 언어의 레시피(번역이 없는 레시피는 그 언어 사이트에서 뺀다)."""
    return [r for r in RECIPES if i18n.translated(r["slug"])]


def won(cost: int) -> str:
    return T("약 {c}원", c=format(cost, ","))


def load_photos() -> dict:
    """레시피 사진 {슬러그: 정보}. 위키미디어 CC 사진(photos.json)이 우선이고, 없는 레시피는 AI로 만든 참고 이미지(photos_ai/)를 쓴다."""
    path = HERE / "photos.json"
    photos = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    ai_dir = HERE / "photos_ai"
    if ai_dir.exists():
        for f in sorted(ai_dir.glob("*.jpg")):
            if not f.name.startswith("_") and f.stem not in photos:
                photos[f.stem] = {"file": f.name, "dir": "photos_ai", "ai": True}
    return photos


_PART = "을를은는이가에와과로도의만"
_SKIP_Q = ("약간", "적당", "조금")


def annotate_step(text: str, recipe: dict, used: set) -> str:
    """순서 글에서 재료가 처음 나올 때 그 재료의 분량을 괄호로 붙인다(이미 분량이 적혀 있거나 '계란후라이'처럼 다른 낱말의 일부면 건너뜀)."""
    import re as _re

    names = []  # (찾을 낱말, 재료)
    for i in recipe["ingredients"]:
        if any(w in i["q"] for w in _SKIP_Q) and not _re.search(r"\d", i["q"]):
            continue
        for alias in ALIASES.get(i["n"], [i["n"]]) + [i["n"]]:
            if i["n"] != "물":  # 물은 데칠 물·육수 등 쓰임이 달라 분량을 붙이지 않는다
                names.append((alias, i))
    names.sort(key=lambda t: -len(t[0]))
    out, pos = [], 0
    pattern = _re.compile("|".join(_re.escape(a) for a, _ in names)) if names else None
    while pattern:
        m = pattern.search(text, pos)
        if not m:
            break
        word = m.group()
        ing = next(i for a, i in names if a == word)
        nxt = text[m.end():m.end() + 14]
        prev = text[m.start() - 1] if m.start() else ""
        ok_follow = (not nxt) or nxt[0] in " ,.·/" or (nxt[0] in _PART and (len(nxt) == 1 or not ("가" <= nxt[1] <= "힣")))
        has_amount = _re.match(r"\s*[\d(]|\s*(약간|한 |조금|몇|넉넉|반 )", nxt) is not None
        glued = bool(prev) and "가" <= prev <= "힣" and len(word) == 1  # 한 글자 재료(떡·밥·무…)는 다른 낱말 안에 든 경우를 건너뛴다
        if ok_follow and not has_amount and not glued and ing["n"] not in used:
            used.add(ing["n"])
            qd = _re.sub(r"\s*\(([^)]*)\)", lambda mo: " " + mo.group(1), ing["q"]).strip()  # 분량 안의 괄호는 풀어서 겹치지 않게
            out.append(esc(text[pos:m.end()]) + f'<b class="amt">({esc(qd)})</b>')
        else:
            out.append(esc(text[pos:m.end()]))
        pos = m.end()
    out.append(esc(text[pos:]))
    return "".join(out)


# 단계 글의 동사로 정하는 동작 배지(그림이 틀릴 일이 없는 안내용). 앞에서부터 처음 맞는 것을 쓴다.
_STEP_ACTIONS = [
    (r"데쳐|데칩니다|데친|삶", "♨️", "데치기·삶기"),
    (r"불려|불린|담가", "💧", "불리기"),
    (r"썰|썹니다|다집니다|다져|송송|채 ", "🔪", "손질하기"),
    (r"섞|무치|무칩|버무|풀어|풉니다|재웁|비벼|비빕", "🥣", "섞기·무치기"),
    (r"볶", "🍳", "볶기"),
    (r"부칩니다|부쳐|부치|굽", "🥞", "굽기·부치기"),
    (r"끓|졸", "🍲", "끓이기"),
    (r"전자레인지|돌려", "⏲️", "전자레인지"),
    (r"간을|간하|간합니다", "👅", "간 맞추기"),
    (r"뿌립니다|뿌려|올립니다|올려|담습니다|담아|마무리|두릅니다", "🍽️", "마무리"),
]


def step_action(text: str) -> str:
    import re as _re

    for pat, emoji, label in _STEP_ACTIONS:
        if _re.search(pat, text):
            return f'<span class="sact">{emoji} {T(label)}</span>'
    return ""


def annotate_step_en(text: str, recipe: dict, used: set) -> str:
    """영어 순서 글에서 재료가 처음 나올 때 그 재료의 분량을 괄호로 붙인다(한국어판과 같은 규칙)."""
    names = []
    for i in recipe["ingredients"]:
        if i["n"] == "물":
            continue
        if any(w in i["q"] for w in _SKIP_Q) and not re.search(r"\d", i["q"]):
            continue
        nm = i18n.ing(i["n"]).lower()
        if nm and nm != i["n"]:
            names.append((nm, i))
    names.sort(key=lambda t: -len(t[0]))
    if not names:
        return esc(text)
    pattern = re.compile(r"(?<![A-Za-z])(" + "|".join(re.escape(a) for a, _ in names) + r")(?:es|s)?(?![A-Za-z])", re.I)
    out, pos = [], 0
    while True:
        m = pattern.search(text, pos)
        if not m:
            break
        ing = next(i for a, i in names if a == m.group(1).lower())
        has_amount = re.match(r"\s*[\d(]", text[m.end():m.end() + 12]) is not None
        stated = re.search(r"\d\s*(?:[A-Za-z]{1,6}\.?\s+)?(?:of\s+)?$", text[max(0, m.start() - 14):m.start()]) is not None   # "3 eggs", "2 tbsp of soy sauce"처럼 글에 이미 분량이 있다
        if (has_amount or stated) and ing["n"] not in used:
            used.add(ing["n"])
            out.append(esc(text[pos:m.end()]))
        elif not has_amount and ing["n"] not in used:
            used.add(ing["n"])
            qd = re.sub(r"\s*\(([^)]*)\)", lambda mo: ", " + mo.group(1), i18n.qty(ing["q"])).strip()
            out.append(esc(text[pos:m.end()]) + f' <b class="amt">({esc(qd)})</b>')
        else:
            out.append(esc(text[pos:m.end()]))
        pos = m.end()
    out.append(esc(text[pos:]))
    return "".join(out)


def annotated_steps(recipe: dict) -> list:
    used: set = set()
    if i18n.is_ko():
        return [annotate_step(st, recipe, used) for st in recipe["steps"]]
    return [annotate_step_en(st, recipe, used) for st in i18n.rtext(recipe)["steps"]]


# 순서 글에서 불 세기와 시간을 눈에 띄게 표시하고, 문장마다 줄을 나눈다(글 내용은 그대로라 다시 번역할 필요가 없다).
_HEAT_KO = re.compile(r"아주 약한 불|약한 불|중약불|중강불|중불|약불|강불|센 불")
_HEAT_EN = re.compile(r"\b(?:medium[- ]high|medium[- ]low|medium|high|low) heat\b", re.I)
_TIME_KO = re.compile(r"(?<![\d.])\d+(?:\.\d+)?(?:\s?[~\-]\s?\d+)?\s?(?:시간(?:\s?\d+분)?|분(?:\s?\d+초)?|초)(?![의량쇄리장고])")
_TIME_EN = re.compile(r"\b\d+(?:\.\d+)?(?:\s?(?:-|–|to)\s?\d+)?[ -]?(?:hours?|hrs?|minutes?|mins?|seconds?|secs?)\b(?:(?: and)? \d+ (?:minutes?|mins?|seconds?|secs?)\b)?", re.I)
_SENT_KO = re.compile(r"(?<=[가-힣>)][.!?])\s+")
_SENT_EN = re.compile(r"(?<=[a-z>)][.!?])\s+(?=[A-Z])")


def step_lines(s_html: str) -> str:
    ko = i18n.is_ko()
    parts = re.split(r'(<b class="amt">.*?</b>)', s_html)   # 재료 분량 괄호 안은 건드리지 않는다
    for n in range(0, len(parts), 2):
        t = (_HEAT_KO if ko else _HEAT_EN).sub(lambda m: f'<b class="kh">{m.group()}</b>', parts[n])
        parts[n] = (_TIME_KO if ko else _TIME_EN).sub(lambda m: f'<b class="kt">{m.group()}</b>', t)
    return "".join(f'<span class="sl">{x}</span>' for x in (_SENT_KO if ko else _SENT_EN).split("".join(parts)))


def photo_html(slug: str, name: str, photos: dict) -> str:
    """레시피 사진과 출처 표기(작성자·라이선스·원본 링크). CC 라이선스는 출처 표기가 조건이다."""
    p = photos.get(slug)
    if not p:
        return ""
    if p.get("ai"):
        alt = esc(T("{name} 참고 이미지", name=name))
        cap = esc(T("AI로 만든 참고 이미지예요. 실제 완성된 모습은 재료와 조리 방법에 따라 조금 다를 수 있어요."))
        return (
            f'<figure class="photo"><img src="../assets/img/{esc(p["file"])}" alt="{alt}" width="640" height="480" loading="eager" fetchpriority="high">'
            f'<figcaption>{cap}</figcaption></figure>'
        )
    lic = f'<a href="{esc(p["license_url"])}" target="_blank" rel="noopener">{esc(p["license"])}</a>' if p.get("license_url") else esc(p["license"])
    alt = esc(T("{name} 사진", name=name))
    credit = esc(T("사진:"))
    artist = T(p["artist"]) if p["artist"] == "작성자 정보는 원본 페이지 참고" else p["artist"]   # 작성자 이름은 출처 표기라 번역하지 않는다
    return (
        f'<figure class="photo"><img src="../assets/img/{esc(p["file"])}" alt="{alt}" width="640" loading="eager">'
        f'<figcaption>{credit} {esc(artist)} · {lic} · <a href="{esc(p["page"])}" target="_blank" rel="noopener">Wikimedia Commons</a></figcaption></figure>'
    )


def load_trending() -> dict:
    """화면의 '인기 요리' 줄 데이터. trending.json(데이터랩 일별 추정, 매일 18시 갱신)이 있으면 그것을, 없으면 월간 검색량 순위를 쓴다."""
    known = {r["slug"] for r in RECIPES}
    path = HERE / "trending.json"
    if path.exists():
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            slugs = [i["slug"] for i in d.get("items", []) if i.get("slug") in known][:8]
            if slugs:
                return {"kind": "daily", "slugs": slugs, "date": d.get("date", ""), "updated": d.get("updated", "")}
        except (ValueError, KeyError):
            pass
    slugs = load_popular()
    pop = HERE / "popularity.json"
    upd = json.loads(pop.read_text(encoding="utf-8")).get("updated", "") if pop.exists() else ""
    return {"kind": "monthly", "slugs": slugs, "date": upd, "updated": upd}


def load_popular() -> list:
    """site_d/popularity.json: {"updated": "YYYY-MM-DD", "volumes": {슬러그: 월간 검색량}} -> 검색량 큰 순서의 슬러그 목록."""
    path = HERE / "popularity.json"
    if not path.exists():
        return []
    try:
        vols = json.loads(path.read_text(encoding="utf-8")).get("volumes", {})
    except ValueError:
        return []
    known = {r["slug"] for r in RECIPES}
    return [s for s, v in sorted(vols.items(), key=lambda t: -t[1]) if s in known and v][:8]


def affiliate_data() -> dict:
    """affiliate.json 을 읽되, 링크 점검(tools/check_links.py)에서 만료로 나온 주소는 빈 값으로 바꿔 사이트에서 숨긴다."""
    data = json.loads((HERE / "affiliate.json").read_text(encoding="utf-8"))
    try:
        broken = {b["url"] for b in json.loads((HERE / "links_broken.json").read_text(encoding="utf-8")).get("broken", [])}
    except (OSError, ValueError, KeyError):
        broken = set()
    if not broken:
        return data
    data["ingredients"] = {k: ("" if v in broken else v) for k, v in (data.get("ingredients") or {}).items()}
    data["tools"] = {k: ({**t, "url": ""} if t.get("url") in broken else t) for k, t in (data.get("tools") or {}).items()}
    for key in ("extras", "variants", "category_products"):
        data[key] = {k: [x for x in xs if x.get("url") not in broken] for k, xs in (data.get(key) or {}).items()}
    return data


def load_affiliate_all() -> tuple:
    """affiliate.json -> (재료 링크 {이름: url}, 도구 {이름: {label, url, match}}). 링크가 빈 항목은 뺀다. 예전의 평평한 형식도 읽는다."""
    data = affiliate_data()
    if "ingredients" in data or "tools" in data:
        ing = {k: v for k, v in (data.get("ingredients") or {}).items() if v}
        tools = {k: t for k, t in (data.get("tools") or {}).items() if t.get("url")}
    else:
        ing = {k: v for k, v in data.items() if not k.startswith("_") and isinstance(v, str) and v}
        tools = {}
    return ing, tools


def load_extras() -> tuple:
    """affiliate.json -> (버튼에 쓸 재료 표시 이름 {재료: 이름}, 같은 재료의 다른 상품 {재료: [{label, url}]})."""
    data = affiliate_data()
    return data.get("ingredient_labels") or {}, data.get("extras") or {}


def category_products(slug: str) -> str:
    """affiliate.json 의 category_products: 카테고리 페이지·그 카테고리 레시피 페이지에 따로 보여 줄 용품 버튼."""
    data = affiliate_data()
    items = (data.get("category_products") or {}).get(slug) or []
    if not items:
        return ""
    links = "".join(f'<a class="buy" href="{esc(x["url"])}" target="_blank" rel="{REL}">{esc(T("{label} 보러가기", label=i18n.label(x["label"])))}</a> ' for x in items if x.get("url"))
    title = esc(T("이 카테고리 용품"))
    return f'<div class="panel"><strong>{title}</strong><div class="chips" style="margin-top:8px">{links}</div></div>' if links else ""


def load_variants() -> dict:
    """affiliate.json 의 variants: {재료: [{when(정규식), label, url}]} - 요리 이름에 따라 다른 상품 버튼을 쓴다."""
    data = affiliate_data()
    return data.get("variants") or {}


def pick_variant(ingredient: str, recipe_name: str, variants: dict, q: str = ""):
    """요리 이름(when) 또는 그 재료의 분량 글(q, 예: '홍두깨살 300g')에 맞는 다른 상품. 링크가 빈 항목은 건너뛴다."""
    import re as _re

    for v in variants.get(ingredient, []):
        if not v.get("url"):
            continue
        if (v.get("when") and _re.search(v["when"], recipe_name)) or (v.get("q") and q and _re.search(v["q"], q)):
            return v
    return None


def recipe_variants(r: dict, variants: dict) -> dict:
    """앱(app.js)에 넘길 이 레시피의 재료별 맞춤 상품 {재료: [버튼 이름, 링크]}(기본 링크와 다를 때만)."""
    out = {}
    for i in r["ingredients"]:
        v = pick_variant(i["n"], r["name"], variants, i["q"])
        if v:
            out[i["n"]] = [i18n.label(v["label"]), v["url"]]
    return out


def load_affiliate() -> dict:
    return load_affiliate_all()[0]


GENERIC_TOOLS = {"프라이팬", "냄비", "칼·도마", "믹싱볼", "계량스푼", "뒤집개", "주걱", "조리도구 세트 1", "조리도구 세트 2", "냄비 뚜껑", "숟가락·젓가락 세트"}


def tools_for(recipe: dict, tools: dict) -> list:
    """이 레시피의 조리 순서에 쓰이는 도구 중 링크가 있는 것."""
    import re as _re

    text = recipe["name"] + " " + " ".join(recipe["steps"]) + " " + " ".join(i["q"] for i in recipe["ingredients"])
    hit = [(k, t) for k, t in tools.items() if t.get("match") and _re.search(t["match"], text)]
    # 이 요리에만 필요한 구체적인 도구(얼음 틀·튀김 냄비·에어프라이어 등)를 먼저, 어디나 쓰는 흔한 도구(팬·도마·계량스푼 등)는 남는 자리에만 보여 준다
    specific = [x for x in hit if x[0] not in GENERIC_TOOLS]
    generic = [x for x in hit if x[0] in GENERIC_TOOLS]
    return (specific + generic)[:5]  # 한 레시피에 도구 버튼은 최대 5개


def recipe_problems(r: dict) -> list:
    """레시피 한 개의 데이터 문제 목록(모르는 재료, 무게 누락, 모호한 분량, 짧은 순서 등). 자동 레시피 도구도 이 검사를 쓴다."""
    import re as _re

    known = set(ALIASES) | set(STAPLES)
    cat_slugs = {c[0] for c in RECIPE_CATS}
    problems = []
    nm = r["name"]
    if len(r["steps"]) < 4:
        problems.append(f"{nm}: 순서가 너무 짧음(4단계 이상)")
    if len(r["tips"]) < 1:
        problems.append(f"{nm}: 팁 없음")
    if not r["cats"] or any(c not in cat_slugs for c in r["cats"]):
        problems.append(f"{nm}: 카테고리 오류 {r['cats']}")
    for i in r["ingredients"]:
        n, q = i["n"], i["q"]
        if n not in known:
            problems.append(f"{nm}: 알 수 없는 재료 '{n}' (ALIASES/STAPLES에 추가 필요)")
            continue
        if n not in PRICE_100G:
            problems.append(f"{nm}: 가격표(prices.py)에 없는 재료 '{n}'")
        if n not in NUTRI or n not in EXTRA:
            problems.append(f"{nm}: 영양 표에 없는 재료 '{n}'")
        if not i["g"] and n not in ("물", "후추"):
            problems.append(f"{nm}: '{n}' 무게(g) 누락")
        if "컵" in q and not _re.search(r"\d\s*(ml|g|kg|L)", q):
            problems.append(f"{nm}: '{n}' 분량 '{q}' - 컵만 적지 말고 ml 또는 g을 함께 적으세요")
        if _re.search(r"약간|적당|조금|한 줌|한줌", q) and n not in ("후추",):
            problems.append(f"{nm}: '{n}' 분량이 모호함 '{q}'")
    return problems


def validate() -> None:
    """레시피 데이터가 앱에서 깨지지 않는지 검사한다(모르는 재료, 무게 누락, 모호한 분량, 빈 순서, 중복 슬러그 등)."""
    slugs, problems = set(), []
    for r in RECIPES:
        if r["slug"] in slugs:
            problems.append(f"슬러그 중복: {r['slug']}")
        slugs.add(r["slug"])
        problems += recipe_problems(r)
        if r["slug"] not in RECIPE_ICON:
            problems.append(f"{r['name']}: 아이콘 없음")
    listed = {n for names in CATEGORIES.values() for n in names}
    for n in ALIASES:
        if n not in EMOJI:
            problems.append(f"이모지 없음: {n}")
        if n not in listed:
            problems.append(f"분류에 없는 재료: {n}")
    for n in listed:
        if n not in ALIASES:
            problems.append(f"ALIASES에 없는 분류 재료: {n}")
    for n in STAPLES:
        if n != "물" and n not in EMOJI:
            problems.append(f"이모지 없음(양념): {n}")
    if problems:
        raise SystemExit("데이터 오류:\n- " + "\n- ".join(problems[:60]) + (f"\n... 외 {len(problems) - 60}건" if len(problems) > 60 else ""))


_CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_CHO_BASE = {"ㄲ": "ㄱ", "ㄸ": "ㄷ", "ㅃ": "ㅂ", "ㅆ": "ㅅ", "ㅉ": "ㅈ"}


def initial(ch: str) -> str:
    """한글 낱말의 첫 글자 초성(쌍자음은 기본 자음으로 묶는다). 한글이 아니면 '기타'."""
    if "가" <= ch <= "힣":
        c = _CHO[(ord(ch) - 0xAC00) // 588]
        return _CHO_BASE.get(c, c)
    return "기타"


def initials_of(name: str) -> str:
    return "".join(_CHO_BASE.get(_CHO[(ord(c) - 0xAC00) // 588], _CHO[(ord(c) - 0xAC00) // 588]) if "가" <= c <= "힣" else c for c in name if c != " ")


def ingredient_keys(r: dict) -> str:
    """검색용: 레시피 재료 이름과 그 별칭(숙주 -> 숙주나물 등)을 공백 없이 이어 붙인다(영어판은 영어 이름·별칭도 함께)."""
    out = []
    for i in r["ingredients"]:
        out.append(i["n"])
        out += ALIASES.get(i["n"], [])
        if not i18n.is_ko():
            en = i18n.cur().ing.get(i["n"]) or {}
            out += [en.get("name", "")] + list(en.get("aliases", []))
    if i18n.is_ko():
        return " ".join(dict.fromkeys(out)).replace(" ", "")
    return "|".join(dict.fromkeys(x.replace(" ", "") for x in out if x))


def _extra_attrs(r: dict) -> str:
    """모든 레시피 목록의 한 줄(li)에 붙이는 필터·정렬용 데이터(종류·주재료·시간·칼로리·재료비·나트륨)."""
    per = compute(r["slug"])["per"]
    return (f' data-t="{esc(dish_type(r["name"]))}" data-g="|{"|".join(main_groups(r))}|" data-m="{r["minutes"]}"'
            f' data-kc="{per["kcal"]}" data-cost="{cost_per_serving(r)}" data-na="{per["sodium"]}"')


def group_key(r: dict) -> str:
    n = i18n.rtext(r)["name"]
    return initial(n[0]) if i18n.is_ko() else i18n.initial_en(n)


def all_recipes_html(page: bool = False) -> str:
    """모든 레시피를 가나다순(영어판은 ABC순) 묶음으로 보여 주는 목록. 레시피가 많아져도 묶음 필터·검색으로 좁힐 수 있다."""
    ko = i18n.is_ko()
    rs = recs()
    ordered = sorted(rs, key=lambda r: i18n.rtext(r)["name"] if ko else i18n.rtext(r)["name"].lower())
    groups: dict = {}
    for r in ordered:
        groups.setdefault(group_key(r), []).append(r)
    if ko:
        order = [c for c in "ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ" if c in groups] + (["기타"] if "기타" in groups else [])
    else:
        order = sorted(k for k in groups if k != "#") + (["#"] if "#" in groups else [])
    all_lbl = esc(T("전체"))
    chips = f'<button type="button" class="chip on" data-i="">{all_lbl}</button>' + "".join(f'<button type="button" class="chip" data-i="{c}">{c}<small>{len(groups[c])}</small></button>' for c in order)
    body = ""
    for c in order:
        lis = ""
        for r in groups[c]:
            name = i18n.rtext(r)["name"]
            sname = name if ko else name + " " + r["name"]
            extra = (" data-k=" + chr(34) + esc(ingredient_keys(r)) + chr(34) + _extra_attrs(r)) if page else ""
            if is_special(r):
                mid = T("반려동물") if is_pet(r) else T("유아식")
            else:
                mid = str(compute(r["slug"])["per"]["kcal"]) + "kcal"
            meta = T("{m}분 · {mid} · {won}", m=r["minutes"], mid=mid, won=won(cost_per_serving(r)))
            lis += f'<li data-n="{esc(sname)}" data-c="{esc(initials_of(r["name"]))}"{extra}><a href="recipes/{r["slug"]}.html">{esc(name)}</a><span>{meta}</span></li>'
        body += f'<div class="rgroup" data-i="{c}"><h3>{c} <small>{len(groups[c])}</small></h3><ul class="rlist">{lis}</ul></div>'
    none_msg = esc(T("일치하는 요리가 없어요."))
    if page:
        tcount: dict = {}
        gcount: dict = {}
        for r in rs:
            tcount[dish_type(r["name"])] = tcount.get(dish_type(r["name"]), 0) + 1
            for g in main_groups(r):
                gcount[g] = gcount.get(g, 0) + 1
        tchips = f'<button type="button" class="chip on" data-v="">{all_lbl}</button>' + "".join(
            f'<button type="button" class="chip" data-v="{esc(t)}">{esc(T(t))}<small>{tcount[t]}</small></button>'
            for t in sorted(tcount, key=lambda t: (t == "기타", -tcount[t], t))
        )
        gchips = f'<button type="button" class="chip on" data-v="">{all_lbl}</button>' + "".join(
            f'<button type="button" class="chip" data-v="{esc(g)}">{esc(T(g))}<small>{gcount[g]}</small></button>'
            for g in sorted(gcount, key=lambda g: (-gcount[g], g))
        )
        ph = esc(T("요리 이름·재료 검색 (초성도 돼요: ㄱㅊ)"))
        return (
            f'<div class="rsearch"><input id="rq" type="search" placeholder="{ph}" aria-label="{esc(T("레시피 검색"))}" autocomplete="off"></div>'
            f'<div id="rtypes" class="initials" role="group" aria-label="{esc(T("요리 종류"))}"><span class="flab">{esc(T("종류"))}</span>{tchips}</div>'
            f'<div id="rings" class="initials" role="group" aria-label="{esc(T("주재료"))}"><span class="flab">{esc(T("재료"))}</span>{gchips}</div>'
            f'<div id="ri" class="initials" role="group" aria-label="{esc(T("초성"))}"><span class="flab">{esc(T("초성"))}</span>{chips}</div>'
            f'<div class="ctools"><span id="rcount" class="ccnt"></span>{sort_select("rsort")}</div>'
            f'<div id="rl">{body}</div><p id="rnone" class="empty" hidden>{none_msg}</p>'
        )
    ph = esc(T("요리 이름 검색 (초성도 돼요: ㄱㅊ)"))
    head = esc(T("모든 레시피"))
    sub = esc(T("{n}개 · 가나다순 · 눌러서 펼치기", n=len(rs)))
    return (
        f'<details class="allrecipes" id="allrecipes"><summary><h2>{head} <small class="mut">{sub}</small></h2></summary>'
        f'<div class="rsearch"><input id="rq" type="search" placeholder="{ph}" aria-label="{esc(T("레시피 검색"))}" autocomplete="off"></div>'
        f'<div id="ri" class="initials">{chips}</div><div id="rl">{body}</div><p id="rnone" class="empty" hidden>{none_msg}</p></details>'
    )


def sort_select(sid: str) -> str:
    opts = [("n", "가나다순"), ("m", "조리 시간 짧은 순"), ("kc", "칼로리 낮은 순"), ("cost", "재료비 낮은 순"), ("na", "나트륨 낮은 순")]
    return f'<select id="{sid}" aria-label="{esc(T("정렬"))}">' + "".join(f'<option value="{v}">{esc(T(t))}</option>' for v, t in opts) + "</select>"


THUMBS = False  # PIL 이 있으면 main() 에서 켠다(없으면 원본 사진을 그대로 쓴다)


def thumb_rel(p: dict) -> str:
    return f'assets/img/t/{p["file"]}' if THUMBS else f'assets/img/{p["file"]}'


def make_thumbs(photos: dict) -> bool:
    try:
        from PIL import Image
    except ImportError:
        return False
    (DIST / "assets" / "img" / "t").mkdir(exist_ok=True)
    for p in photos.values():
        im = Image.open(HERE / p.get("dir", "photos") / p["file"]).convert("RGB")
        im.thumbnail((192, 144))
        im.save(DIST / "assets" / "img" / "t" / p["file"], quality=76, optimize=True)
    return True


_TYPE_RULES = [
    ("덮밥", ("덮밥", "규동", "가츠동", "오야코동", "타마고동"), ()),
    ("볶음밥", ("볶음밥",), ()),
    ("비빔밥", ("비빔밥", "헛제삿밥"), ()),
    ("김밥·주먹밥·초밥", ("김밥", "주먹밥", "오니기리", "초밥"), ()),
    ("죽", ("범벅",), ("죽",)),
    ("국밥", ("국밥", "온반"), ()),
    ("밥", ("리조또", "카레라이스", "오므라이스", "오차즈케"), ("밥",)),
    ("면·국수", ("냉면", "국수", "수제비", "라면", "우동", "파스타", "스파게티", "짜장면", "짬뽕", "소바", "당면", "쫄면", "야키", "소면"), ()),
    ("전·부침", ("부침", "지짐", "빈대떡", "전병", "총떡"), ("전",)),
    ("찌개·전골", ("찌개", "전골", "짜글이"), ()),
    ("탕", ("곰탕", "갈비탕", "백숙", "매운탕"), ("탕",)),
    ("국·수프", ("수프", "스프", "시루", "육수"), ("국",)),
    ("분식", ("떡볶이", "라볶이", "순대", "어묵", "만두", "핫도그", "꼬치"), ()),
    ("구이·튀김", ("구이", "튀김", "강정", "가스", "너겟", "크로켓", "치킨", "가라아게", "데리야키", "스테이크", "불고기", "갈비", "통닭", "떡갈비", "로스"), ()),
    ("볶음", ("볶음", "두루치기", "잡채", "칠리", "깐풍기", "탕수육"), ()),
    ("조림·찜", ("조림", "찜", "수육", "보쌈", "감바스"), ()),
    ("무침·샐러드·반찬", ("무침", "나물", "샐러드", "냉채", "겉절이", "김치", "깍두기", "소박이", "생채", "피클", "쌈", "겨자채", "장아찌", "양념", "마리네이드", "절임", "초고추장"), ()),
    ("샌드위치·빵", ("샌드위치", "토스트", "피자", "버거", "마늘빵", "퀘사디아", "크로크", "팬케이크", "머핀"), ()),
    ("간식·디저트", ("쿠키", "푸딩", "아이스", "스무디", "에이드", "라떼", "요거트", "떡", "케이크", "팝", "약과", "약식", "호두과자", "맛탕", "오트밀", "차", "볼", "계란빵"), ()),
    ("계란·두부", ("계란", "달걀", "두부", "스크램블", "오믈렛"), ()),
]


def dish_type(name: str) -> str:
    """이름에서 요리 종류를 짐작한다(카테고리 안에서 밥·덮밥·국·찌개처럼 나눠 보여 주려는 용도)."""
    n = re.sub(r"\(.*?\)", "", name).replace(" ", "")
    for label, has, ends in _TYPE_RULES:
        if any(k in n for k in has) or any(n.endswith(k) for k in ends):
            return label
    return "기타"


ING_GROUPS = {
    "김치": ("김치",),
    "계란": ("계란", "메추리알"),
    "두부": ("두부", "순두부"),
    "스팸·햄·소시지": ("스팸", "햄", "소시지", "베이컨"),
    "소고기": ("소고기",),
    "돼지고기": ("돼지고기",),
    "닭고기": ("닭", "닭가슴살"),
    "오리": ("오리고기", "훈제오리"),
    "생선": ("고등어", "삼치", "연어", "갈치", "동태", "꽁치캔", "가자미", "조기", "옥돔", "북어", "명란", "참치캔", "과메기", "홍어", "아귀"),
    "해물": ("새우", "오징어", "낙지", "문어", "꼬막", "바지락", "홍합", "굴", "전복", "꽃게", "게맛살", "올갱이", "건새우"),
    "어묵": ("어묵",),
    "버섯": ("버섯",),
    "감자·고구마": ("감자", "고구마", "단호박"),
    "면·떡": ("라면", "소면", "냉면", "메밀국수", "당면", "스파게티면", "우동면", "칼국수", "쌀국수", "쫄면", "떡", "떡국떡"),
}


def main_groups(r: dict) -> list:
    """레시피의 주재료 묶음(김치·계란·생선 …). 40g 이상 쓰는 재료만 주재료로 본다."""
    names = {i["n"] for i in r["ingredients"] if not i["opt"] and i["g"] >= 40}
    return [g for g, members in ING_GROUPS.items() if names & set(members)]


def recipe_card_html(r: dict, photos: dict, prefix: str = "../", attrs: bool = False) -> str:
    p = photos.get(r["slug"])
    tx = i18n.rtext(r)
    name = tx["name"]
    if attrs:
        _per = compute(r["slug"])["per"]
        sname = name if i18n.is_ko() else name + " " + r["name"]
        extra = (f' data-n="{esc(sname)}" data-c="{esc(initials_of(r["name"]))}" data-k="{esc(ingredient_keys(r))}" data-t="{esc(dish_type(r["name"]))}" data-i="|{"|".join(main_groups(r))}|"'
                 f' data-m="{r["minutes"]}" data-kc="{_per["kcal"]}" data-cost="{cost_per_serving(r)}" data-na="{_per["sodium"]}"')
    else:
        extra = ""
    sodium = T(" · 나트륨 {n}mg", n=format(compute(r["slug"])["per"]["sodium"], ",")) if "lowsalt" in r["cats"] and not is_special(r) else ""
    thumb = f'<img src="{prefix}{thumb_rel(p)}" alt="{esc(name)}" loading="lazy" decoding="async" width="96" height="72">' if p else f'<span>{r["icon"]}</span>'
    if is_special(r):
        tail = T("1회분 {won}", won=won(cost_per_serving(r)))
    else:
        tail = T("1인분 {k}kcal · {won}", k=compute(r["slug"])["per"]["kcal"], won=won(cost_per_serving(r))) + sodium
    small = T("{m}분 · {lvl} · {tail}", m=r["minutes"], lvl=T(r["level"]), tail=tail)
    return (
        f'<a class="rcard"{extra} href="{prefix}recipes/{r["slug"]}.html"><div class="rthumb">{thumb}</div>'
        f'<div class="rbody"><b>{esc(name)}</b><small>{small}</small>'
        f'<p>{esc(tx["desc"])}</p></div></a>'
    )


def categories_section() -> str:
    """메인의 카테고리: 상황·메뉴·나라별·건강·가족으로 묶어서 보여 준다(카드가 20개가 넘어도 한눈에 찾도록)."""
    rs = recs()
    count = {c[0]: sum(1 for r in rs if c[0] in r["cats"]) for c in RECIPE_CATS}
    cat_of = {c[0]: c for c in RECIPE_CATS}
    seen = set()
    out = "<h2>" + esc(T("어떤 요리를 찾으세요?")) + ' <small class="mut">' + esc(T("카테고리")) + "</small></h2>"
    for gname, xs in CAT_GROUPS:
        cards = ""
        for x in xs:
            if x in cat_of and count.get(x):
                c = cat_of[x]
                seen.add(x)
                cards += '<a class="catcard" href="category/' + x + '.html"><span class="ce">' + c[2] + "</span><b>" + esc(T(c[1])) + "</b><small>" + esc(T("{n}개", n=count[x])) + "</small></a>"
        if cards:
            out += '<div class="catgroup"><h3>' + esc(T(gname)) + '</h3><div class="catgrid">' + cards + "</div></div>"
    rest = "".join(
        '<a class="catcard" href="category/' + c[0] + '.html"><span class="ce">' + c[2] + "</span><b>" + esc(T(c[1])) + "</b><small>" + esc(T("{n}개", n=count[c[0]])) + "</small></a>"
        for c in RECIPE_CATS if count[c[0]] and c[0] not in seen
    )
    if rest:
        out += '<div class="catgroup"><h3>' + esc(T("기타")) + '</h3><div class="catgrid">' + rest + "</div></div>"
    return out


LIST_UI = {"shownOf": "{s}개 보이는 중 (전체 {t}개)", "total": "전체 {t}개"}


def list_ui_script() -> str:
    """목록 검색 스크립트(list.js·catsearch.js)가 쓰는 문구·정렬 언어."""
    d = {k: T(v) for k, v in LIST_UI.items()}
    d["loc"] = i18n.code()
    return "<script>window.LISTUI=" + json.dumps(d, ensure_ascii=False) + ";</script>"


def category_page(tpl: str, cat: tuple, photos: dict, rel: str) -> str:
    slug, name, emoji, desc = cat
    ko = i18n.is_ko()
    items = sorted([r for r in recs() if slug in r["cats"]], key=lambda r: i18n.rtext(r)["name"] if ko else i18n.rtext(r)["name"].lower())
    avg = round(sum(r["minutes"] for r in items) / len(items))
    cards = "".join(recipe_card_html(r, photos, attrs=True) for r in items)
    # 모든 카테고리에 검색창·종류 칩·정렬을 둔다(레시피가 몇 개든, 나중에 늘어도 그대로 동작한다)
    type_count: dict = {}
    for r in items:
        t = dish_type(r["name"])
        type_count[t] = type_count.get(t, 0) + 1
    order = sorted(type_count, key=lambda t: (t == "기타", -type_count[t], t))
    all_lbl = esc(T("전체"))
    chips = f'<button type="button" class="chip on" data-t="">{all_lbl}<small>' + str(len(items)) + "</small></button>" + "".join(
        f'<button type="button" class="chip" data-t="{esc(t)}">{esc(T(t))}<small>{type_count[t]}</small></button>' for t in order
    )
    ing_count: dict = {}
    for r in items:
        for g in main_groups(r):
            ing_count[g] = ing_count.get(g, 0) + 1
    ing_order = sorted(ing_count, key=lambda g: (-ing_count[g], g))
    ichips = f'<button type="button" class="chip on" data-i="">{all_lbl}</button>' + "".join(
        f'<button type="button" class="chip" data-i="{esc(g)}">{esc(T(g))}<small>{ing_count[g]}</small></button>' for g in ing_order
    )
    ph = esc(T("이 카테고리에서 검색 (요리 이름·재료·초성)"))
    cards = (
        f'<div class="rsearch"><input id="cq" type="search" placeholder="{ph}" aria-label="{esc(T("카테고리 안에서 검색"))}" autocomplete="off"></div>'
        f'<div id="ctypes" class="initials" role="group" aria-label="{esc(T("요리 종류"))}"><span class="flab">{esc(T("종류"))}</span>{chips}</div>'
        + (f'<div id="cings" class="initials" role="group" aria-label="{esc(T("주재료"))}"><span class="flab">{esc(T("재료"))}</span>{ichips}</div>' if ing_order else "")
        + f'<div class="ctools"><span id="ccount" class="ccnt"></span>{sort_select("csort")}</div>'
        f'<p id="cnone" class="empty" hidden>{esc(T("일치하는 요리가 없어요."))}</p><div id="clist">' + cards + "</div>"
        + list_ui_script() + '<script src="../assets/catsearch.js"></script>'
    )
    cards = (
        (pet_guide_html() if slug == "pet" else "") + cards
    )
    others = "".join(
        f'<a class="chip" href="{c[0]}.html" style="text-decoration:none">{c[2]} {esc(T(c[1]))}</a>'
        for c in RECIPE_CATS if c[0] != slug and any(c[0] in r["cats"] for r in recs())
    )
    tail = T("급여할 때 주의사항이 있어요.") if slug == "pet" else (T("월령별 주의사항이 있어요.") if slug == "baby" else T("칼로리와 영양성분표가 있어요."))
    intro = T("{desc} 이 카테고리에는 레시피 {n}개가 있고, 평균 조리 시간은 약 {avg}분이에요. 가나다순으로 정렬했고(위의 종류 버튼과 정렬 선택으로 바꿔 볼 수 있어요), 각 레시피에는 정확한 분량(ml·g), 단계별 조리 순서, {tail}",
              desc=esc(T(desc)), n=len(items), avg=avg, tail=tail)
    out = tpl_t(tpl)
    vars_ = {
        "SITE_NAME": site_name(), "BASE": BASE, "NAME": esc(T(name)), "SLUG": slug, "EMOJI": emoji, "INTRO": intro,
        "COUNT": str(len(items)), "CARDS": cards + category_products(slug), "OTHERS": others,
    }
    vars_.update(page_vars(rel))
    for k, v in vars_.items():
        out = out.replace("{{" + k + "}}", v)
    return out


def sorted_categories() -> dict:
    """분류 안의 재료를 레시피에 많이 쓰이는 순서로 정렬한다(자주 쓰는 재료가 앞에 오게)."""
    use: dict = {}
    for r in RECIPES:
        for i in r["ingredients"]:
            use[i["n"]] = use.get(i["n"], 0) + 1
    return {cat: sorted(names, key=lambda n: (-use.get(n, 0), n)) for cat, names in CATEGORIES.items()}


def tpl_t(tpl: str) -> str:
    """템플릿 안의 {%t 한국어 문구%} 를 현재 언어로 바꾼다(문구 속 {{자리}}는 그대로 남아 뒤에서 채워진다)."""
    return re.sub(r"\{%t (.+?)%\}", lambda m: T(m.group(1)), tpl)


def disclosure(has_links: bool) -> str:
    if not has_links:
        return ""
    if i18n.is_ko():
        return f"<p>{esc(FTC_DISCLOSURE)}<br>{esc(COUPANG_DISCLOSURE)}</p>"
    # 쿠팡 파트너스 고지 문구는 한국어 원문도 함께 둔다
    return f'<p>{esc(T(FTC_DISCLOSURE))}<br>{esc(T(COUPANG_DISCLOSURE))}<br><span lang="ko">{esc(COUPANG_DISCLOSURE)}</span></p>'


def related(recipe: dict, limit: int = 4) -> list:
    mine = {i["n"] for i in recipe["ingredients"] if i["n"] not in STAPLES}
    scored = []
    for o in recs():
        if o["slug"] == recipe["slug"]:
            continue
        theirs = {i["n"] for i in o["ingredients"] if i["n"] not in STAPLES}
        scored.append((len(mine & theirs), -o["minutes"], o))
    scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return [o for s, _m, o in scored[:limit] if s > 0]


def _tag_low_sodium() -> None:
    """1인분 나트륨 500mg 이하인 사람용 요리는 '저염식 요리' 카테고리에도 자동으로 넣는다(손으로 적은 저염 레시피와 합쳐진다)."""
    for r in RECIPES:
        if "lowsalt" in r["cats"] or any(c in r["cats"] for c in ("pet", "baby")) or r["cats"] == ["kidsnack"]:
            continue
        per = compute(r["slug"])["per"]
        if per["sodium"] <= 500 and per["kcal"] >= 80:
            r["cats"].append("lowsalt")


_tag_low_sodium()


SW_REGISTER = ("<script>(function(){if(\"serviceWorker\" in navigator){addEventListener(\"load\",function(){navigator.serviceWorker.register(\"/sw.js\").catch(function(){});});}var seen={};function pf(a){if(!a||seen[a.href]||(navigator.connection&&navigator.connection.saveData)){return;}seen[a.href]=1;fetch(a.href,{credentials:\"same-origin\"}).catch(function(){});}document.addEventListener(\"pointerdown\",function(e){pf(e.target.closest&&e.target.closest('a[href*=\"recipes/\"]'));},{passive:true});var r=document.getElementById(\"results\");if(r&&window.MutationObserver){var t;new MutationObserver(function(){clearTimeout(t);t=setTimeout(function(){[].slice.call(r.querySelectorAll('a[href*=\"recipes/\"]')).slice(0,3).forEach(pf);},900);}).observe(r,{childList:true,subtree:true});}})();</script>")


CAT_GROUPS = [
    ("💪 건강·다이어트", ["lowsalt", "diet", "protein", "light"]),
    ("🍽️ 메뉴로 찾기", ["rice", "soup", "side", "noodle", "jeon", "anju", "dinner"]),
    ("⏱️ 상황으로 찾기", ["quick5", "onepan", "brunch", "lunchbox"]),
    ("🌏 나라별 요리", ["western", "japan", "china"]),
    ("🇰🇷 지역별 한식", ["gyeongsang", "jeolla", "chungcheong", "gangwon", "jeju", "seoulgyeonggi", "north"]),
    ("👨‍👩‍👧 가족·반려동물", ["baby", "kidsnack", "pet"]),
]


def is_pet(r: dict) -> bool:
    return "pet" in r["cats"]


def is_special(r: dict) -> bool:
    """반려동물·유아식: 사람 어른 기준 영양성분표를 보여 주지 않고 '1회분'으로 센다(재료 선택 결과에도 섞지 않는다)."""
    return "pet" in r["cats"] or "baby" in r["cats"]


BABY_ITEMS = (
    "12개월 미만 아이에게는 꿀을 주지 마세요. 소금·간장·양념은 넣지 않거나 아주 약하게만 쓰세요.",
    "처음 먹이는 재료는 한 번에 한 가지씩, 소량으로 시작해 알레르기(계란·우유·생선·견과·밀)와 소화 반응을 살펴 주세요.",
    "견과류·포도·방울토마토·떡·소시지는 통째로 주면 질식 위험이 있어요. 잘게 자르거나 으깨 주세요.",
    "고기·생선·계란은 속까지 완전히 익히고, 가시와 뼈는 꼭 확인하세요. 만든 음식은 냉장 1일, 냉동 1주 안에 먹이세요.",
    "월령별 이유식 단계와 알레르기 진단은 소아과 전문의와 상의하세요. 사람 어른용 영양성분표는 맞지 않아 표시하지 않았어요.",
)
KID_ITEMS = (
    "견과류·떡·방울토마토 등은 아이 나이에 맞게 잘게 자르거나 으깨 주세요(질식 주의).",
    "알레르기가 있는 재료(계란·우유·밀·견과)가 있는지 확인하고, 단맛은 줄여 주세요.",
)
PET_ITEMS = (
    "소금·간장·설탕·양념은 넣지 않아요. 사람 음식 간은 강아지·고양이에게 너무 짜요.",
    "양파·대파·마늘·부추, 포도·건포도, 초콜릿, 자일리톨, 마카다미아는 절대 주지 마세요.",
    "처음 먹이는 재료는 아주 조금부터 시작해 알레르기·소화 반응을 살펴 주세요.",
    "간식은 하루 열량의 10% 이내로 주고, 지병이 있거나 어리거나 노령이면 수의사와 먼저 상담하세요.",
    "사람용 영양성분표는 맞지 않아 표시하지 않았어요. 만든 음식은 냉장 2일, 냉동 2주 안에 먹이세요.",
)


def _note(title: str, items: tuple) -> str:
    return '<div class="petnote"><strong>' + T(title) + "</strong><ul>" + "".join("<li>" + T(x) + "</li>" for x in items) + "</ul></div>"


def note_for(r: dict) -> str:
    if "pet" in r["cats"]:
        return _note("🐾 반려동물에게 주기 전에 꼭 읽어 주세요", PET_ITEMS)
    if "baby" in r["cats"]:
        return _note("👶 아이에게 먹이기 전에 꼭 읽어 주세요", BABY_ITEMS)
    if "kidsnack" in r["cats"]:
        return _note("🧒 아이 간식 주의", KID_ITEMS)
    return ""


def pet_feed_html(r: dict, nut: dict) -> str:
    """반려동물 레시피의 체급별 하루 급여량 표(하루 열량의 10% 이내, 중성화 성견·성묘 기준)."""
    import pet_feeding as pf

    inf = pf.info(r, nut["total_kcal"])
    cat = inf["species"] == "cat"
    unit = T(inf["unit"]) if inf["unit"] else ""
    head = T("🐱 고양이 크기별 하루 급여량") if cat else T("🐶 강아지 크기별 하루 급여량")
    sub = T("이 레시피 전체 약 {k}kcal · 완성 약 {g}g", k=format(int(inf["total"]), ","), g=format(int(inf["finished"]), ","))
    if inf["pieces"]:
        ro = "으로" if inf["unit"] and (ord(inf["unit"][-1]) - 0xAC00) % 28 else "로"   # 받침이 있으면 '으로'(조각으로), 없으면 '로'(개로)
        sub += " · " + T("{n}{u}{ro} 나누면 1{u}에 약 {k}kcal", n=inf["pieces"], u=unit, ro=ro, k=int(round(inf["total"] / inf["pieces"])))
    body = ""
    for name, ex, rng, kcal, g, cnt in pf.rows(inf):
        cnt_txt = ""
        if cnt is not None:
            c_ = pf.count_text(cnt)
            # 한국어는 '1.5개', 영어는 '1.5 pieces'(1개 이하는 'piece')
            cnt_txt = " · " + (c_ + unit if i18n.is_ko() else c_ + " " + ("piece" if c_ in ("1", "1/4", "1/2", "3/4") else unit))
        amt = T("약 {g}g", g=g) + cnt_txt
        body += (f'<tr><td><b>{esc(T(name))}</b><small>{esc(T(ex))}</small></td><td>{esc(T(rng))}</td>'
                 f'<td class="num"><b>{esc(amt)}</b><small>{kcal}kcal</small></td></tr>')
    kind_note = (T("화식·토핑도 사료에 얹어 줄 때는 이 양까지만 주세요. 집밥만으로 주식을 바꾸려면 칼슘·필수 지방산 같은 영양 균형이 필요하니 수의사와 상담하세요.")
                 if inf["kind"] == "meal" else T("간식이라 하루에 이 양을 넘기지 마세요. 여러 번에 나눠 줘도 돼요."))
    notes = [
        T("하루에 필요한 열량의 10%까지를 간식·토핑으로 주는 기준이에요(중성화한 성견·성묘). 준 만큼 사료를 줄여 주세요."),
        kind_note,
        T("활동량이 많으면 1.2배, 노령이거나 살이 쪘으면 0.8배로 조절하고, 처음 주는 재료는 표의 절반부터 시작하세요."),
        T("새끼(생후 12개월 미만)·임신·질환이 있으면 필요한 양이 크게 달라지니 수의사와 먼저 상담하세요."),
        T("완성 무게는 굽기·말리기 정도에 따라 달라지는 대략치예요. 저울이 없으면 개수나 kcal로 맞춰 주세요."),
    ]
    return (f'<div class="feed"><h2>{esc(head)}</h2><p class="note">{esc(sub)}</p>'
            f'<table class="feedt"><thead><tr><th>{esc(T("크기"))}</th><th>{esc(T("체중"))}</th><th class="num">{esc(T("하루 최대"))}</th></tr></thead><tbody>{body}</tbody></table>'
            '<ul class="feedn">' + "".join(f"<li>{esc(x)}</li>" for x in notes) + "</ul></div>")


def pet_guide_html() -> str:
    """반려동물 카테고리 첫머리: 크기별 하루 간식 열량 한눈에 보기."""
    import pet_feeding as pf

    def table(classes, species):
        rows_ = "".join(
            f'<tr><td><b>{esc(T(n))}</b><small>{esc(T(ex))}</small></td><td>{esc(T(rng))}</td><td class="num"><b>{int(round(pf.daily_kcal(kg, species) * pf.TREAT_SHARE))}kcal</b></td></tr>'
            for n, ex, rng, kg in classes)
        return f'<table class="feedt"><thead><tr><th>{esc(T("크기"))}</th><th>{esc(T("체중"))}</th><th class="num">{esc(T("하루 간식 최대"))}</th></tr></thead><tbody>{rows_}</tbody></table>'

    return ('<div class="feed"><h2>' + esc(T("🐾 우리 아이는 하루에 얼마나 줘도 될까요?")) + "</h2>"
            + '<p class="note">' + esc(T("간식·토핑은 하루 열량의 10%까지가 기준이에요. 각 레시피 페이지에 크기별로 몇 g·몇 개인지 계산해 두었어요.")) + "</p>"
            + "<h3>" + esc(T("강아지")) + "</h3>" + table(pf.DOG_CLASSES, "dog")
            + "<h3>" + esc(T("고양이")) + "</h3>" + table(pf.CAT_CLASSES, "cat") + "</div>")


# ---------------------------------------------------------------- 오늘의 추천식단
MEAL_CARB = {"밥", "현미밥", "라면", "소면", "냉면", "메밀국수", "당면", "스파게티면", "우동면", "칼국수", "쌀국수", "쫄면", "떡", "떡국떡", "만두", "식빵", "또띠아", "모닝빵", "바게트", "오트밀", "찹쌀", "쌀", "감자", "고구마", "단호박"}
MEAL_UI = {
    "weekTitle": "일주일 식단", "spanDay": "하루", "spanWeek": "일주일", "mealsAll": "세 끼 모두", "mealsDinner": "저녁만", "otherWeek": "🔄 새 일주일 식단 짜기", "swapDay": "이 날만 바꾸기",
    "wToday": "오늘", "weekDate": "{d}부터 7일", "costWeek": "{n}인 일주일 재료비", "weekFoods": "장볼 재료 {c}가지", "weekAvgDay": "1인 하루 평균 {k}kcal",
    "weekAvgDinner": "저녁 1인 평균 {k}kcal", "shopSubWeek": "{n}인 기준 일주일치 재료(g)",
    "weekNote": "짠 식단은 이 기기에 7일 동안 저장돼요. 이미 산 재료를 쓰는 요리를 우선 골랐어요. 재료비는 쓴 양만 계산한 어림값이라, 팩 단위로 사면 실제 지출은 더 클 수 있어요.",
    "title": "오늘의 추천식단", "people": "먹는 사람 수", "p1": "1인", "p2": "2인", "p3": "3인", "p4": "4인", "p5": "5인",
    "modeNormal": "일반 식단", "modeDiet": "다이어트 식단", "other": "🔄 다른 식단 보기", "swap": "이 끼니만 바꾸기",
    "mealB": "아침", "mealL": "점심", "mealD": "저녁", "side": "곁들임", "rice": "밥 {g}g 포함", "withRice": "밥 별도(1인 {g}g)",
    "perPerson": "1인 하루 합계", "kcal": "열량", "carb": "탄수화물", "protein": "단백질", "fat": "지방", "sodium": "나트륨",
    "sodiumPct": "하루 기준(2,000mg)의 {p}%", "costDay": "{n}인 하루 재료비", "costMeal": "{n}인 {won}", "perServ": "1인분 {k}kcal",
    "min": "{m}분", "shop": "장보기 목록", "shopSub": "{n}인 기준 하루치 재료(g)", "staples": "집에 있는지 확인할 양념",
    "buy": "사러가기", "todayDate": "오늘 {d}", "dietNote": "다이어트 식단은 하루 약 {k}kcal(밥은 평소의 2/3 양) 기준이에요.",
    "normalNote": "일반 식단은 하루 약 {k}kcal 기준이에요.", "viewRecipe": "레시피 보기", "kcalUnit": "kcal", "won": "약 {c}원",
    "empty": "조건에 맞는 식단을 만들지 못했어요. 다른 식단 보기를 눌러 보세요.", "ratio": "열량 비율", "target": "목표 {k}kcal",
}
MEAL_CITIES = [("seoul", "서울"), ("busan", "부산"), ("daegu", "대구"), ("incheon", "인천"), ("gwangju", "광주"), ("daejeon", "대전"),
               ("ulsan", "울산"), ("sejong", "세종"), ("jeju", "제주"), ("gangneung", "강릉"), ("jeonju", "전주")]   # tools/fetch_weather.py 의 CITIES 와 같은 코드
MEAL_UI.update({
    "wTitle": "오늘 날씨", "wLine": "최고 {tmax}° / 최저 {tmin}° · 강수확률 {pop}%", "why": "오늘 이렇게 골랐어요", "city": "지역", "loading": "날씨 확인 중…",
    "noWeather": "날씨 정보를 못 받아 계절과 요일로 골랐어요.", "noWeatherShort": "날씨 정보 없음 (계절·요일로 추천)", "wNow": "지금 먹을 끼니", "식단 종류": "식단 종류",
    "rHot": "🥵 최고 {t}°로 더운 날이라 시원하고 가벼운 메뉴를 넣었어요", "rWarm": "☀️ 최고 {t}°로 따뜻한 날이라 가벼운 메뉴를 넣었어요",
    "rCold": "🥶 최고 {t}°로 추운 날이라 따뜻한 국물 요리를 넣었어요", "rChilly": "🧥 최고 {t}°로 쌀쌀해서 뜨끈한 메뉴를 넣었어요",
    "rRain": "☔ 비가 와서 전·부침이나 따뜻한 국물 면 요리를 넣었어요", "rSnow": "❄️ 눈이 와서 몸이 따뜻해지는 국물 요리를 넣었어요",
    "rColdMorning": "🌡️ 아침 기온이 {t}°라 아침은 따뜻한 메뉴로 시작해요", "rBusy": "💼 평일이라 아침은 빨리 만들 수 있는 메뉴로 골랐어요",
    "rMonday": "📅 월요일이라 부담 없이 가벼운 끼니를 넣었어요", "rFriday": "🎉 금요일 저녁이라 한 상 차려 먹기 좋은 메뉴를 넣었어요",
    "rWeekend": "🛋️ 주말이라 조금 여유 있게 만드는 메뉴도 넣었어요", "rFamily": "👨‍👩‍👧 {n}인 가족이라 함께 나눠 먹기 좋은 메뉴를 우선했어요",
    "rDiet": "🥗 다이어트 식단이라 열량은 낮추고 채소·단백질을 챙겼어요", "rYear": "🎍 새해라 떡국을 넣었어요", "rDongji": "🫘 동지라 팥죽을 넣었어요",
    "rBok": "🍗 삼복더위엔 닭 요리로 기운을 챙겨요", "rSam": "🥓 3월 3일 삼겹살데이라 삼겹살을 넣었어요", "rGarae": "🍡 11월 11일 가래떡데이라 떡 요리를 넣었어요",
})
MEAL_TARGET = {"normal": {"b": 500, "l": 750, "d": 750}, "diet": {"b": 400, "l": 550, "d": 550}}
MEAL_RICE_G = {"normal": 210, "diet": 140}


def meal_rice() -> dict:
    out = {}
    for mode, g in MEAL_RICE_G.items():
        k = g / 100
        kcal, c, p, f = NUTRI["밥"]
        out[mode] = {"g": g, "k": round(kcal * k), "c": round(c * k, 1), "p": round(p * k, 1), "f": round(f * k, 1), "na": round(EXTRA["밥"][4] * k), "w": round(PRICE_100G["밥"] * k)}
    return out


def meal_tags(name: str, t: str) -> str:
    """식단 추천용 표시(한국어 이름·종류로 판단): c 시원한 요리, h 뜨끈한 국물, n 국물 면, j 전·튀김, g 나눠 먹기 좋은 요리, y 떡국, z 팥죽, b 복날 닭 요리, s 삼겹살, r 떡."""
    tg = ""
    cold = any(w in name for w in ("냉", "콩국수", "물회", "샐러드", "쫄면", "비빔국수", "에이드", "빙수", "화채"))
    noodle_soup = any(w in name for w in ("칼국수", "수제비", "우동", "라면", "짬뽕", "국수")) and not cold and "비빔" not in name
    if cold:
        tg += "c"
    if (t in ("국·수프", "찌개·전골", "탕", "국밥", "죽") or noodle_soup) and not cold:
        tg += "h"
    if noodle_soup:
        tg += "n"
    if t == "전·부침" or any(w in name for w in ("튀김", "가스", "치킨", "강정")):
        tg += "j"
    if t in ("찌개·전골", "탕", "구이·튀김", "조림·찜", "전·부침", "볶음", "국밥"):
        tg += "g"
    for flag, words in (("y", ("떡국",)), ("z", ("팥죽",)), ("b", ("삼계탕", "백숙", "닭곰탕", "닭개장")), ("s", ("삼겹살",)), ("r", ("가래떡", "떡볶이"))):
        if any(w in name for w in words):
            tg += flag
    return tg


def meal_items(rs: list, photos: dict) -> list:
    """식단 짜기에 쓸 레시피 목록(반려동물·유아식·간식·안주 전용은 뺀다). 영양은 1인분 기준, 재료는 레시피 전체 무게(g)."""
    out = []
    for r in rs:
        if is_special(r) or "kidsnack" in r["cats"] or set(r["cats"]) <= {"anju"}:
            continue
        t = dish_type(r["name"])
        if t == "간식·디저트":
            continue
        per = compute(r["slug"])["per"]
        k = per["kcal"]
        sv = r["servings"]
        carb = any(i["n"] in MEAL_CARB and i["g"] / sv >= (150 if i["n"] in ("감자", "고구마", "단호박") else 60) for i in r["ingredients"])
        side = ("side" in r["cats"] or t in ("무침·샐러드·반찬", "국·수프")) and k <= 200
        brk = "brunch" in r["cats"] or t in ("죽", "샌드위치·빵", "계란·두부")
        main = (not side) and k >= 120
        if not (side or brk or main):
            continue
        slots = ("b" if brk and k >= 120 else "") + ("l" if main else "") + ("d" if main and t != "샌드위치·빵" else "")
        foods = [[i["n"], round(i["g"], 1)] for i in r["ingredients"] if i["n"] not in STAPLES and i["n"] != "물" and i["g"] and not i["opt"]]
        staples = [i["n"] for i in r["ingredients"] if i["n"] in STAPLES and i["n"] != "물" and not i["opt"]]
        p = photos.get(r["slug"])
        out.append({
            "s": r["slug"], "n": i18n.rtext(r)["name"], "m": r["minutes"], "k": k, "p": per["protein"], "c": per["carb"], "f": per["fat"], "na": per["sodium"],
            "w": cost_per_serving(r), "sv": sv, "r": 0 if carb else 1, "i": (thumb_rel(p) if p else ""), "t": t, "g": main_groups(r),
            "sl": slots, "sd": 1 if side else 0, "dt": 1 if {"diet", "light", "protein", "lowsalt"} & set(r["cats"]) else 0,
            "ing": foods, "st": staples, "tg": meal_tags(r["name"], t),
        })
    return out


def meal_page(tpl: str, rs: list, photos: dict, aff: dict) -> str:
    items = meal_items(rs, photos)
    names = {}
    for it in items:
        for n, _g in it["ing"]:
            names[n] = i18n.ing_cap(n)
        for n in it["st"]:
            names[n] = i18n.ing_cap(n)
    names["밥"] = i18n.ing_cap("밥")
    data = {
        "items": items, "rice": meal_rice(), "target": MEAL_TARGET, "names": names if not i18n.is_ko() else {},
        "aff": {n: aff[n] for n in names if n in aff}, "loc": "ko-KR" if i18n.is_ko() else "en-US", "lang": i18n.code(),
        "ui": {k: T(v) for k, v in MEAL_UI.items()},
        "cities": [{"k": k, "n": T(n)} for k, n in MEAL_CITIES],
        "asset": "" if i18n.is_ko() else "../",
    }
    out = tpl_t(tpl)
    vars_ = {
        "SITE_NAME": site_name(), "BASE": BASE, "DISCLOSURE": disclosure(bool(aff)), "MEALDATA": json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"),
        "LISTUI": "",
    }
    vars_.update(page_vars("meal.html"))
    for k, v in vars_.items():
        out = out.replace("{{" + k + "}}", v)
    return out


def food_articles(limit: int = 6) -> list:
    """B사이트 '식비 절약' 카테고리에 공개된 글. 서버 빌드가 매일 돌아서 새 글이 저절로 붙는다. 못 받으면 칸을 비운다."""
    import urllib.parse
    import urllib.request

    def get(path: str) -> list:
        req = urllib.request.Request(FOOD_API + path, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))

    try:
        cats = get("categories?search=" + urllib.parse.quote("식비 절약"))
        if not cats:
            return []
        posts = get(f'posts?categories={cats[0]["id"]}&per_page={limit}&_fields=title,link')
        return [(html.unescape(p["title"]["rendered"]), p["link"]) for p in posts]
    except (OSError, ValueError, KeyError) as exc:
        print("식비 글 목록 생략:", exc)
        return []


def save_row(r: dict, photos: dict) -> str:
    p = photos.get(r["slug"])
    img = f'<img src="{thumb_rel(p)}" alt="" width="56" height="56" loading="lazy">' if p else '<span class="snoimg"></span>'
    meta = T("1인분 약 {won}원 · {m}분", won=format(cost_per_serving(r), ","), m=r["minutes"])
    return f'<li><a href="recipes/{r["slug"]}.html">{img}<span><b>{esc(i18n.rtext(r)["name"])}</b><em>{esc(meta)}</em></span></a></li>'


def save_page(tpl: str, rs: list, photos: dict) -> str:
    people = [r for r in rs if not is_special(r) and "kidsnack" not in r["cats"] and not set(r["cats"]) <= {"anju"} and dish_type(r["name"]) != "간식·디저트"]
    by_cost = sorted(people, key=cost_per_serving)
    live = json.loads((HERE / "prices_live.json").read_text(encoding="utf-8"))["per100g"]
    foods = set(CATEGORIES["채소"] + CATEGORIES["고기·해산물"] + CATEGORIES["계란·두부·유제품"]) - set(STAPLES)
    cheap = []
    for name, won in sorted(live.items(), key=lambda kv: kv[1]):
        best = next((r for r in by_cost if any(i["n"] == name and not i["opt"] and i["g"] / r["servings"] >= 40 for i in r["ingredients"])), None)
        if name in foods and best:
            cheap.append(
                f'<li><b>{esc(i18n.ing_cap(name))}</b><span>{esc(T("100g 약 {won}원", won=format(won, ",")))}</span>'
                f'<a href="recipes/{best["slug"]}.html">{esc(i18n.rtext(best)["name"])}</a></li>'
            )
    groups = (
        ("한 그릇으로 끝나는 끼니", "반찬 없이 이것만으로 한 끼가 돼요.", lambda r: {"rice", "noodle", "onepan"} & set(r["cats"]) and compute(r["slug"])["per"]["kcal"] >= 300 and "만두" not in r["name"]),
        ("국·찌개", "밥값은 빠진 재료비예요.", lambda r: dish_type(r["name"]) in ("찌개·전골", "국·수프", "탕") and "육수" not in r["name"]),
        ("반찬", "밥값은 빠진 재료비예요.", lambda r: "side" in r["cats"]),
    )
    group_html = ""
    for title, note, match in groups:
        rows = "".join(save_row(r, photos) for r in [x for x in by_cost if match(x)][:6])
        group_html += f'<h2>{esc(T(title))}</h2><p class="note">{esc(T(note))}</p><ul class="slist">{rows}</ul>'
    articles = ""
    if i18n.is_ko():
        links = "".join(f'<li><a href="{esc(u)}">{esc(t)}</a></li>' for t, u in food_articles())
        if links:
            articles = f'<h2>식비 절약 글</h2><ul class="sposts">{links}</ul>'
    out = tpl_t(tpl)
    vars_ = {"SITE_NAME": site_name(), "BASE": BASE, "CHEAP": "".join(cheap[:8]), "GROUPS": group_html, "ARTICLES": articles, "PRICE_NOTE": esc(price_note())}
    vars_.update(page_vars("save.html"))
    for k, v in vars_.items():
        out = out.replace("{{" + k + "}}", v)
    return out


# 가계부(ledger.html, 생활 전체를 적는 일반 가계부): 화면 문구(JS)와 분류. 분류 키(k)는 저장되는 값이라 바꾸지 않는다.
LEDGER_UI = {
    "won": "{n}원", "leftT": "이번 달 남은 돈", "spentT": "이번 달 쓴 돈", "leftM": "남은 돈", "spentM": "쓴 돈", "budgetIs": "예산 {won} ✏️", "setBudget": "예산 정하기 ✏️",
    "noBudget": "예산을 정하면 하루에 얼마씩 쓰면 되는지 알려 드려요.", "over": "예산보다 {won} 더 썼어요.",
    "daily": "남은 {d}일 동안 하루 {won}씩 쓰면 돼요.", "pastLeft": "예산에서 {won}이 남았어요.", "future": "아직 오지 않은 기간이에요.",
    "incT": "수입 {won}",
    "empty": "이 기간에는 아직 기록이 없어요. 위에서 금액을 넣고 분류를 누르세요.", "editRow": "이 기록 고치기", "delRow": "이 기록 지우기",
    "add": "기록하기", "update": "고치기", "needAmt": "금액을 먼저 넣어 주세요.", "tooBig": "금액이 너무 커요.", "needDate": "날짜를 골라 주세요.",
    "added": "{won} 기록했어요.", "updated": "고쳤어요.", "deleted": "{won} 기록을 지웠어요.",
    "smsCancel": "결제 취소 문자예요. 이미 기록했다면 그 기록을 지워 주세요.", "smsNone": "문자에서 금액을 찾지 못했어요. 직접 넣어 주세요.",
    "smsOk": "찾았어요. 금액·날짜·분류를 확인하고 '기록하기'를 누르세요.",
    "noStore": "이 브라우저에서는 저장할 수 없어요(사생활 보호 모드 등). 일반 모드로 열어 주세요.",
    "nothing": "아직 저장할 기록이 없어요.", "csvHead": "날짜,구분,분류,금액,메모", "inc": "수입", "exp": "지출",
    "saved": "기록 {n}개를 백업 파일로 저장했어요.", "loaded": "새 기록 {n}개를 불러왔어요.", "badFile": "이 가계부의 백업 파일이 아니에요.",
    "bkHint": "마지막 백업 후 한 달이 지났어요. 백업 파일로 저장해 두세요.",
    "leftW": "이번 주 남은 돈", "spentW": "이번 주 쓴 돈", "leftC": "이번 기간 남은 돈", "spentC": "이번 기간 쓴 돈",
    "subEtc": "그 외", "times": "{n}번", "subHint": "'그 외'는 메모가 없거나 처음 보는 말이에요. 메모에 가게나 음식 이름을 적으면 더 잘 나눠져요.",
    "lastDay": "말일", "badRange": "시작 날짜와 끝 날짜를 확인해 주세요.", "longRange": "기간은 400일까지 정할 수 있어요.",
    "perBtn": "📅 예산 기간: {p} · 바꾸기", "pMonth": "매달 {d}일부터", "pMonthLast": "매달 말일부터", "pWeek": "매주 {w}부터", "pCustom": "직접 정한 기간",
    "reloading": "새로 받는 중…",
    "freqT": "자주 쓰는 기록", "freqOk": "채웠어요. 날짜를 확인하고 '기록하기'를 누르세요.",
}
LEDGER_CATS = {
    "out": [("food", "🍚", "식비"), ("cafe", "☕", "카페·간식"), ("mart", "🛒", "마트·생활"), ("house", "🏠", "주거·관리비"),
            ("phone", "📱", "통신"), ("trans", "🚗", "교통·차량"), ("shop", "👕", "쇼핑·미용"), ("health", "💊", "의료·건강"),
            ("fun", "🎬", "문화·여가"), ("edu", "📚", "교육"), ("gift", "🎁", "경조사·선물"), ("etc", "✨", "기타")],
    "in": [("salary", "💵", "월급"), ("side", "💼", "부수입"), ("allow", "🪙", "용돈"), ("interest", "🏦", "이자·배당"), ("inetc", "✨", "기타 수입")],
}


def ledger_page(tpl: str) -> str:
    data = {
        "ui": {k: T(v) for k, v in LEDGER_UI.items()},
        "cats": {t: [{"k": k, "e": e, "n": T(n)} for k, e, n in xs] for t, xs in LEDGER_CATS.items()},
        "loc": "ko-KR" if i18n.is_ko() else "en-US",
    }
    out = tpl_t(tpl)
    vars_ = {"SITE_NAME": site_name(), "BASE": BASE, "HBDATA": json.dumps(data, ensure_ascii=False).replace("</", "<\\/")}
    vars_.update(page_vars("ledger.html"))
    for k, v in vars_.items():
        out = out.replace("{{" + k + "}}", v)
    return out


def price_note() -> str:
    # 모든 레시피 쪽에 들어가는 문장이라 짧게(같은 긴 안내문이 쪽마다 되풀이되면 검색엔진이 얇은 쪽으로 본다). 자세한 기준은 소개 쪽에 있다.
    if LIVE_DATE:
        return T("예상 재료비는 사용한 양만 계산한 어림값이에요(KAMIS·통계청 가격 참고). 실제로는 한 팩 단위로 사서 더 들 수 있어요.")
    return T("예상 재료비는 사용한 양만 계산한 어림값이에요(대형마트·온라인 평균가 기준). 실제로는 한 팩 단위로 사서 더 들 수 있어요.")


def buy_label(n: str, labels: dict) -> str:
    """재료 구매 버튼에 쓸 이름(affiliate.json 의 표시 이름이 있으면 그것)."""
    lab = labels.get(n, n)
    if i18n.is_ko():
        return lab
    return i18n.ing_cap(lab) if lab in i18n.cur().ing else i18n.label(lab)


_EXTRA: dict = {}


def extra_html(r: dict, name: str) -> str:
    """recipe_extra.json(tools/enrich_recipes.py 가 만든 요리별 도움말): 손질 요령·바꿔 쓰는 재료·자주 하는 실수·보관법. 한국어 쪽에만 보여 준다."""
    if i18n.code() != "ko":
        return ""
    if not _EXTRA:
        p = HERE / "recipe_extra.json"
        _EXTRA["d"] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    x = _EXTRA["d"].get(r["slug"])
    if not x:
        return ""
    out = '<h2>' + esc(f"{name} 더 잘 만드는 요령") + '</h2><div class="xtra">'
    if x.get("prep"):
        out += "<h3>손질 요령</h3><ul>" + "".join(f"<li>{esc(s)}</li>" for s in x["prep"]) + "</ul>"
    if x.get("swap"):
        out += "<h3>재료가 없을 때 바꿔 쓰기</h3><ul>" + "".join(f'<li><b>{esc(s["from"])} → {esc(s["to"])}</b> {esc(s["note"])}</li>' for s in x["swap"]) + "</ul>"
    if x.get("fail"):
        out += "<h3>이럴 땐 이렇게</h3><dl>" + "".join(f'<dt>{esc(f["q"])}</dt><dd>{esc(f["a"])}</dd>' for f in x["fail"]) + "</dl>"
    if x.get("store"):
        out += "<h3>남았을 때 보관</h3><p>" + esc(x["store"]) + "</p>"
    if x.get("pair"):
        out += "<h3>같이 먹으면 좋아요</h3><p>" + esc(x["pair"]) + "</p>"
    return out + "</div>"


def recipe_page(tpl: str, r: dict, aff: dict, photos: dict, tools: dict) -> str:
    tx = i18n.rtext(r)
    name = tx["name"]
    opt = T(" (선택)")
    ing_html = "".join(
        f'<li><span>{esc(i18n.ing_cap(i["n"]))}{opt if i["opt"] else ""}</span><span class="q">{esc(i18n.qty(i["q"]))}</span></li>' for i in r["ingredients"]
    )
    # 사러가기는 주재료만(양념·밥·물은 빼고 무게가 큰 순서로 최대 5개). 버튼이 많으면 제휴 사이트처럼 보여서 줄였다.
    mains = sorted((i for i in r["ingredients"] if i["n"] in aff and i["n"] not in STAPLES and i["n"] not in ("밥", "물") and not i["opt"]), key=lambda i: -i["g"])
    buy_items = [(i["n"], aff[i["n"]]) for i in mains[:5]]
    buy = ""
    if buy_items:
        labels = load_extras()[0]
        variants = load_variants()
        pairs = []
        qmap = {i["n"]: i["q"] for i in r["ingredients"]}
        for n, u in buy_items:
            v = pick_variant(n, r["name"], variants, qmap.get(n, ""))
            pairs.append((i18n.label(v["label"]), v["url"]) if v else (buy_label(n, labels), u))
        links = "".join(f'<a class="buy" href="{esc(u)}" target="_blank" rel="{REL}">{esc(T("{label} 사러가기", label=n))}</a> ' for n, u in pairs)
        buy += f'<div class="panel"><strong>{esc(T("재료 사러가기"))}</strong><div class="chips" style="margin-top:8px">{links}</div></div>'
    step_imgs = HERE / "stepimgs"
    li = []
    for n, s_html in enumerate(annotated_steps(r), 1):
        img = step_imgs / f'{r["slug"]}-{n}.jpg'
        alt = esc(T("{name} {n}단계 참고 이미지", name=name, n=n))
        pic = f'<img class="stepimg" src="../assets/steps/{r["slug"]}-{n}.jpg" alt="{alt}" width="640" height="427" loading="lazy">' if (STEP_IMAGES and img.exists()) else ""
        li.append(f'<li><div class="shead">{step_action(r["steps"][n - 1])}</div>{step_lines(s_html)}{pic}</li>')
    steps = "".join(li)
    steps_hint = esc(T("총 {n}단계예요. 끝낸 단계를 누르면 체크돼요.", n=len(li)))
    steps_note = (
        '<p class="note">' + T("※ 단계별 이미지는 AI로 만든 참고 이미지라 실제 모습과 다를 수 있어요.") + "</p>" if (STEP_IMAGES and any((step_imgs / f'{r["slug"]}-{n}.jpg').exists() for n in range(1, len(r["steps"]) + 1))) else ""
    )
    tip = ("<h2>" + esc(T("요리 팁")) + '</h2><ul class="tips">' + "".join(f"<li>{esc(t)}</li>" for t in tx["tips"]) + "</ul>") if tx.get("tips") else ""
    tip += extra_html(r, name)
    cat_names = {c[0]: (c[1], c[2]) for c in RECIPE_CATS}
    cats_html = "".join(f'<a class="chip" href="../category/{c}.html" style="text-decoration:none">{cat_names[c][1]} {esc(T(cat_names[c][0]))}</a>' for c in r["cats"])
    measure = '<p class="note">' + T("계량: 1컵 200ml · 1큰술 15ml · 1작은술 5ml") + "</p>"
    rel = "".join(f'<a class="chip" href="{esc(o["slug"])}.html" style="text-decoration:none">{esc(i18n.rtext(o)["name"])}</a>' for o in related(r))
    nut = compute(r["slug"])
    per = nut["per"]
    nut_rows = "".join(
        f'<tr><td>{esc(i18n.ing_cap(x["n"]))}</td><td class="num">{x["g"]:g}g</td><td class="num">{x["kcal"]} kcal</td><td class="num">{x["sodium"]:,}mg</td></tr>'
        for x in nut["rows"]
        if x["kcal"] > 0 or x["sodium"] > 0
    )

    def pct(key: str) -> str:
        return f'{round(per[key] / DAILY[key] * 100)}%'

    facts = [
        ("열량", f'{per["kcal"]:,} kcal', pct("kcal"), "main"),
        ("나트륨", f'{per["sodium"]:,} mg', pct("sodium"), "main"),
        ("탄수화물", f'{per["carb"]} g', pct("carb"), "main"),
        ("당류", f'{per["sugar"]} g', pct("sugar"), "sub"),
        ("식이섬유", f'{per["fiber"]:g} g', pct("fiber"), "sub"),
        ("지방", f'{per["fat"]} g', pct("fat"), "main"),
        ("포화지방", f'{per["satfat"]:g} g', pct("satfat"), "sub"),
        ("콜레스테롤", f'{per["chol"]} mg', pct("chol"), "main"),
        ("단백질", f'{per["protein"]} g', pct("protein"), "main"),
    ]
    facts_rows = "".join(
        f'<tr class="{kind}"><td>{T(fname)}</td><td class="num">{val}</td><td class="num pc">{p}</td></tr>' for fname, val, p, kind in facts
    )
    carb_base = {"밥", "라면", "소면", "떡", "만두", "식빵"}
    rice_note = "" if carb_base & {x["n"] for x in nut["rows"]} else T("밥이나 면은 포함하지 않았어요(밥 1공기는 약 315kcal). ")
    total_note = T(" · 총 {n}인분 분량", n=nut["servings"]) if nut["servings"] > 1 else ""
    basis = esc(T("1인분 기준"))
    h_ing, h_amt, h_kcal, h_na, h_sum = esc(T("재료")), esc(T("사용량")), esc(T("열량")), esc(T("나트륨")), esc(T("전체 합계"))
    tot_kcal, tot_na = format(nut["total_kcal"], ","), format(nut["total_sodium"], ",")
    nutrition = (
        "<h2>" + esc(T("영양성분표")) + '</h2><div class="panel nutri">'
        f'<div class="kcal-big"><strong>{per["kcal"]:,}</strong> kcal <span>{basis}{total_note}</span></div>'
        f'<table class="facts"><thead><tr><th>{basis}</th><th class="num">{esc(T("함량"))}</th><th class="num">{esc(T("1일 기준치"))}</th></tr></thead><tbody>{facts_rows}</tbody></table>'
        '<p class="note">' + T("1일 기준치는 식품표시 기준(열량 2,000kcal 성인 기준)이며, 개인의 필요량에 따라 다를 수 있어요.") + "</p>"
        "<h3>" + esc(T("재료별 열량·나트륨 (전체 분량)")) + "</h3>"
        f'<table><thead><tr><th>{h_ing}</th><th class="num">{h_amt}</th><th class="num">{h_kcal}</th><th class="num">{h_na}</th></tr></thead><tbody>{nut_rows}'
        f'<tr class="sum"><td>{h_sum}</td><td class="num"></td><td class="num">{tot_kcal} kcal</td><td class="num">{tot_na}mg</td></tr></tbody></table>'
        '<p class="note">' + T("식품성분표 평균값으로 계산한 참고용 추정치예요(선택 재료 포함). ")
        + f'{rice_note}' + T("나트륨은 간을 얼마나 하는지, 국물을 얼마나 먹는지에 따라 크게 달라져요.") + "</p></div>"
    )
    servings_txt = T("{n}인분", n=nut["servings"], s="" if nut["servings"] == 1 else "s")
    jsonld = {
        "@context": "https://schema.org",
        "@type": "Recipe",
        "name": name,
        "description": tx["desc"],
        "totalTime": f"PT{r['minutes']}M",
        "recipeYield": servings_txt,
        "prepTime": f"PT{max(5, r['minutes'] // 3)}M",
        "nutrition": {"@type": "NutritionInformation", "calories": f'{per["kcal"]} kcal', "servingSize": T("1인분"),
                      "carbohydrateContent": f'{per["carb"]} g', "proteinContent": f'{per["protein"]} g', "fatContent": f'{per["fat"]} g',
                      "sodiumContent": f'{per["sodium"]} mg', "sugarContent": f'{per["sugar"]} g', "fiberContent": f'{per["fiber"]} g',
                      "saturatedFatContent": f'{per["satfat"]} g', "cholesterolContent": f'{per["chol"]} mg'},
        "recipeIngredient": [f'{i18n.ing(i["n"])} {i18n.qty(i["q"])}' for i in r["ingredients"]],
        "recipeInstructions": [{"@type": "HowToStep", "text": st} for st in tx["steps"]],
        **({"image": f'{BASE}/assets/img/{photos[r["slug"]]["file"]}'} if r["slug"] in photos else {}),
        "recipeCategory": T(cat_names[r["cats"][0]][0]),
        "keywords": ", ".join([name, T("레시피"), T(cat_names[r["cats"][0]][0])]),
        "recipeCuisine": T("한식"),
        "inLanguage": i18n.code(),
    }
    out = tpl_t(tpl)
    vars_ = {
        "SITE_NAME": site_name(), "BASE": BASE, "NAME": esc(name), "SLUG": r["slug"], "MINUTES": str(r["minutes"]), "COST": f"{cost_per_serving(r):,}", "PRICE_NOTE": price_note(),
        "MDESC": esc(T("{name} 만드는 법: {desc} {m}분, 1인분 {k}kcal.", name=name, desc=tx["desc"], m=r["minutes"], k=format(per["kcal"], ","))),
        "LEVEL": esc(T(r["level"])), "DESC": esc(tx["desc"]), "INGREDIENTS": ing_html, "BUY": (f'<div id="buy">{buy}</div>' if buy else ""),
        "BUY_HINT": ('<p class="note buyhint"><a href="#buy">' + T("없는 재료는 맨 아래에서 바로 살 수 있어요 ↓") + "</a></p>" if buy else ""),
        "STEPS": steps, "STEPS_HINT": steps_hint, "STEPS_NOTE": steps_note, "TIP": tip, "CATS": cats_html, "MEASURE": measure,
        "RELATED": rel, "DISCLOSURE": disclosure(bool(buy_items)),
        "PHOTO": photo_html(r["slug"], name, photos), "ICON": RECIPE_ICON[r["slug"]],
        "SERVINGS": (T("여러 번 나눠 {n}회분", n=nut["servings"]) if is_special(r) else servings_txt), "NUTRITION": ("" if is_special(r) else nutrition),
        "PETNOTE": note_for(r) + (pet_feed_html(r, nut) if is_pet(r) else ""), "COSTLABEL": (T("1회분") if is_special(r) else T("1인분")),
        "JSONLD": json.dumps(jsonld, ensure_ascii=False).replace("</", "<\\/"),
    }
    vars_.update(page_vars("recipes/" + r["slug"] + ".html"))
    for k, v in vars_.items():
        out = out.replace("{{" + k + "}}", v)
    return out


# 앱(app.js)이 쓰는 화면 문구. 한국어 문구를 열쇠로 ui.json 에서 번역을 찾는다. {자리}는 app.js 가 채운다.
JS_UI = {
    "qDaily": "오늘 많이 찾은 요리", "qMonthly": "많이 찾는 요리",
    "qNoteD": "{d} 기준 · 네이버 검색 · 누르면 재료가 담겨요", "qNote": "네이버 검색 · 누르면 재료가 담겨요", "qNoteM": "네이버 월간 검색량 순 · 누르면 재료가 담겨요",
    "pantryHave": "기본 양념 {n}개 있음 ({list})", "pantryMore": " 외", "pantryNone": "집에 있는 양념을 알려 주세요", "change": "바꾸기", "sep": "·",
    "shelfNote": "집에 있는 양념을 눌러 주세요. 없는 양념이 필요한 요리는 '양념만 더 필요해요'로 따로 보여 드려요.",
    "wipeAll": "모두 비우기", "baseSpice": "기본 양념으로", "recentH": "최근에 고른 재료", "addAll": "모두 담기",
    "recentWipeAria": "최근에 고른 재료 기록 모두 지우기", "removeRecentAria": "{n} 기록에서 지우기",
    "nSelected": "{n}개 선택", "less": "접기 ▴", "more": "다른 재료 {n}개 더 보기 ▾",
    "selEmpty": "위에서 재료를 눌러 담아 보세요", "removeAria": "{n} 빼기", "justPicked": "방금 고른 요리",
    "meta": "{m}분 · 1인분 {k}kcal · {won}", "won": "약 {c}원", "lack": "{n} 없음",
    "buyMissing": "없는 재료 사러가기", "buyMissingMore": "없는 재료 사러가기 ▾", "buyOne": "{n} 사러가기", "allHave": "재료 다 있어요",
    "nItems": "{n}개", "moreN": "더 보기 ({n}개)", "emptyHint": "재료를 고르면 만들 수 있는 요리가 여기에 나와요.",
    "barText": "재료 {a}개 · 바로 {b}개 · 양념만 더 {c}개 · 1가지만 더 {d}개",
    "nothing": "딱 맞는 요리를 못 찾았어요. 재료나 양념을 한두 개 더 골라 보세요.",
    "g0": "지금 바로 만들 수 있어요", "g1": "재료는 다 있어요 · 양념만 더 필요해요", "g2": "재료 1가지만 더 있으면", "g3": "재료 2가지가 더 필요해요",
    "viewRecipe": "레시피 보기", "addIngs": "이 요리 재료 담기", "unknown": "아직 모르는 재료·요리예요: {list}",
    "recentTab": "최근", "pickedT": "내가 고른 재료", "pickedN": "내가 고른 재료 {n}개",
}

ACTIVE: list = ["ko"]       # 이번에 만드는 언어들(번역 파일이 있는 언어만)
INDEXABLE: list = ["ko"]    # 검색엔진에 알리는 언어(영어는 SITE_D_INDEX_EN=1 일 때만 넣는다)
LANG_PFX = {c[0]: c[3] for c in i18n.LANGS}
LANG_NAME = {c[0]: c[1] for c in i18n.LANGS}
HREFLANG = {c[0]: c[2] for c in i18n.LANGS}


def lang_path(code: str, rel: str) -> str:
    """사이트 루트 기준 주소(/en/recipes/x.html). index.html 은 폴더 주소로."""
    return "/" + LANG_PFX[code] + ("" if rel == "index.html" else rel)


def lang_url(code: str, rel: str) -> str:
    return BASE + lang_path(code, rel)


def lang_has_page(code: str, rel: str) -> bool:
    """그 언어 사이트에 같은 쪽이 있는가(번역이 없는 레시피는 그 언어 사이트에 없다)."""
    if code == "ko":
        return True
    lg = i18n.get(code)
    if rel.startswith("recipes/"):
        return rel[len("recipes/"):-len(".html")] in lg.rec
    if rel.startswith("category/"):
        slug = rel[len("category/"):-len(".html")]
        return any(slug in r["cats"] and r["slug"] in lg.rec for r in RECIPES)
    return True


def load_seo_keep():
    """seo_index.json: 검색엔진에 알리는 레시피 목록(검색량 상위). 파일이 없으면 None(= 모든 레시피를 알린다).
    목록 밖 레시피는 사이트에서는 그대로 쓰지만 noindex 를 달고 사이트맵에서 뺀다(비슷한 틀의 쪽이 너무 많으면 사이트 전체 평가가 떨어진다)."""
    p = HERE / "seo_index.json"
    if not p.exists():
        return None
    return {"recipes/" + s + ".html" for s in json.loads(p.read_text(encoding="utf-8")).get("slugs", [])}


SEO_KEEP = None


def noindex_rel(rel: str) -> bool:
    return SEO_KEEP is not None and rel.startswith("recipes/") and rel not in SEO_KEEP


def page_vars(rel: str) -> dict:
    """템플릿 공통 자리: 언어, 주소 앞부분, 다른 언어 쪽 안내(hreflang), 색인 제외 표시."""
    code = i18n.code()
    alts = [c for c in ACTIVE if c in INDEXABLE and lang_has_page(c, rel)]
    alt = ""
    if len(alts) > 1 and code in INDEXABLE and not noindex_rel(rel):
        alt = "\n" + "\n".join(f'<link rel="alternate" hreflang="{HREFLANG[c]}" href="{lang_url(c, rel)}">' for c in alts) + f'\n<link rel="alternate" hreflang="x-default" href="{lang_url("ko", rel)}">'
    robots = "" if (code in INDEXABLE and not noindex_rel(rel)) else '\n<meta name="robots" content="noindex,follow">'
    return {"LANG": HREFLANG[code], "PFX": LANG_PFX[code], "ALT": alt, "ROBOTS": robots}


LANG_SCRIPT = r"""<script>(function(){
var l=document.documentElement.lang,ls=function(k,v){try{if(v===undefined){return localStorage.getItem(k);}localStorage.setItem(k,v);}catch(x){}return null;};
document.addEventListener("click",function(e){var a=e.target.closest&&e.target.closest("a[data-lang]");if(a){ls("fridge_lang",a.getAttribute("data-lang"));}});
var p=ls("fridge_lang");
if(p&&p!==l){var t=document.querySelector('.langpanel a[data-lang="'+p+'"]');if(t){location.replace(t.href+location.search+location.hash);return;}}
var hint=document.querySelector(".langhint"),bar=document.querySelector(".langbar");
if(!p&&hint&&!ls("fridge_lang_hint")){hint.hidden=false;ls("fridge_lang_hint","1");var hide=function(){hint.hidden=true;};setTimeout(hide,9000);document.addEventListener("pointerdown",hide,{once:true});}
if(!p&&bar&&!ls("fridge_lang_bar")&&(navigator.language||"").toLowerCase().indexOf(l)!==0){bar.hidden=false;var x=bar.querySelector("button");if(x){x.addEventListener("click",function(){bar.hidden=true;ls("fridge_lang_bar","1");});}}
})();</script>"""

# 기본(한국어) 화면에서 다른 언어를 권하는 안내 배너 문구: 그 언어 사람이 읽도록 그 언어로 쓴다
LANG_BANNER = {"en": ("🌐 This site is available in English", "View in English")}


def lang_menu(rel: str) -> str:
    """머리말 오른쪽 위의 언어 선택(같은 쪽의 다른 언어로 가고, 고른 언어는 기억해 다음에도 그 언어로 연다).
    눈에 잘 띄도록 버튼을 강조하고, 처음 온 사람에게는 말풍선으로 알리며, 한국어가 아닌 브라우저로 온 사람에게는 영어 안내 배너를 보여 준다."""
    if len(ACTIVE) < 2:
        return ""
    cur = i18n.code()
    items = ""
    for c in ACTIVE:
        href = lang_path(c, rel if lang_has_page(c, rel) else "index.html")
        items += f'<a href="{href}" hreflang="{HREFLANG[c]}" lang="{HREFLANG[c]}" data-lang="{c}"' + (' class="on"' if c == cur else "") + f">{LANG_NAME[c]}</a>"
    names = " · ".join(LANG_NAME[c] for c in ACTIVE if c != cur)
    hint = f'<div class="langhint" hidden>Language · 언어 : {names}</div>' if cur == "ko" else ""
    html_ = f'<div class="langsw"><details class="langmenu"><summary aria-label="Language">🌐 <span class="ln">{LANG_NAME[cur]}</span></summary><div class="langpanel">{items}</div></details>{hint}</div>'
    bar = ""
    other = next((c for c in ACTIVE if c != cur and c in LANG_BANNER), "")
    if cur == "ko" and other:
        href = lang_path(other, rel if lang_has_page(other, rel) else "index.html")
        txt, btn = LANG_BANNER[other]
        bar = f'<div class="langbar" hidden lang="{HREFLANG[other]}"><span>{txt}</span><a href="{href}" data-lang="{other}">{btn}</a><button type="button" aria-label="Close">✕</button></div>'
    return html_ + bar + LANG_SCRIPT


def active_langs() -> list:
    return ["ko"] + [c[0] for c in i18n.LANGS[1:] if i18n.get(c[0]).rec]


def build_lang(code: str, aff: dict, tools: dict, photos: dict) -> list:
    """한 언어의 사이트를 만든다(한국어는 dist 바로 아래, 다른 언어는 dist/<코드>/). 만든 쪽의 상대 주소 목록(사이트맵 순서)을 돌려준다."""
    i18n.use(code)
    ko = code == "ko"
    root = DIST / LANG_PFX[code].rstrip("/") if LANG_PFX[code] else DIST
    (root / "recipes").mkdir(parents=True, exist_ok=True)
    (root / "category").mkdir(parents=True, exist_ok=True)
    rs = recs()
    written: list = []
    rels: list = []

    def emit(rel: str, text: str) -> None:
        p = root / rel
        p.write_text(text, encoding="utf-8")
        written.append(p)
        rels.append(rel)

    labels_ko = load_extras()[0]
    variants_ko = load_variants()
    ing_keys = list(ALIASES) + [x for x in STAPLES if x not in ALIASES]
    data = {
        "staples": STAPLES,
        "stapleDefaults": STAPLE_DEFAULTS,
        "emoji": EMOJI,
        "trending": load_trending(),
        "aliases": ALIASES if ko else i18n.english_aliases(ALIASES, ing_keys),
        "categories": sorted_categories() if ko else {T(k): v for k, v in sorted_categories().items()},
        "affiliate": aff,
        "labels": labels_ko if ko else {n: buy_label(n, labels_ko) for n in labels_ko},
        "variants": variants_ko if ko else {k: [{**v, "label": i18n.label(v["label"])} for v in vs] for k, vs in variants_ko.items()},
        "recipes": [
            {"slug": r["slug"], "name": i18n.rtext(r)["name"], "minutes": r["minutes"], "level": r["level"], "desc": i18n.rtext(r)["desc"],
             "icon": RECIPE_ICON[r["slug"]], "img": (thumb_rel(photos[r["slug"]]) if r["slug"] in photos else ""), "kcal": compute(r["slug"])["per"]["kcal"], "cost": cost_per_serving(r), "pet": is_special(r), "ini": initials_of(r["name"]),
             **({} if ko else {"ko": r["name"]}),
             **({"av": recipe_variants(r, variants_ko)} if recipe_variants(r, variants_ko) else {}),
             "ingredients": [{"n": i["n"], "opt": i["opt"]} for i in r["ingredients"]]}
            for r in rs
        ],
        "ui": {k: T(v) for k, v in JS_UI.items()},
        "loc": "ko-KR" if ko else "en-US",
        "asset": "" if ko else "../",
        "lang": code,
    }
    if not ko:
        data["names"] = {n: i18n.ing_cap(n) for n in ing_keys}
    # 첫 화면은 가볍게: 레시피 자료(수백 KB)는 html 안에 넣지 않고 따로 파일로 둔다(브라우저가 저장해 두고 다시 쓴다).
    # 레시피 전체 목록(수백 개 링크)은 '모든 레시피' 쪽에만 두고, 첫 화면에는 사이트 설명과 카테고리만 둔다.
    import hashlib as _h

    data_js = "window.FRIDGE=" + json.dumps(data, ensure_ascii=False) + ";\n"
    (DIST / "assets" / f"data-{code}.js").write_text(data_js, encoding="utf-8")
    nrec = format(len(rs), ",")
    intro = (
        '<section class="about"><h2>' + esc(T("냉장고 파먹기는 이런 곳이에요")) + "</h2><p>"
        + esc(T("냉장고에 남은 재료로 오늘 무엇을 만들 수 있는지 알려 주는 무료 집밥 도우미예요. 재료를 고르면 지금 바로 만들 수 있는 요리와, 재료 1~2가지만 더 있으면 되는 요리를 나눠서 보여 드려요."))
        + "</p><p>" + esc(T("모든 레시피에 재료 양, 만드는 순서, 1인분 예상 재료비와 칼로리를 정리했어요. 양념은 '양념' 줄에서 집에 있는 것만 고르면 되고, 고른 재료는 이 기기에만 저장돼요."))
        + "</p></section>"
        + categories_section()
        + '<p class="allrec"><a class="btn ghost" href="all.html">' + esc(T("📖 레시피 {n}개 모두 보기", n=nrec)) + "</a></p>"
    )
    homeld = {"@context": "https://schema.org", "@graph": [
        {"@type": "WebSite", "name": site_name(), "url": BASE + "/" + LANG_PFX[code], "inLanguage": HREFLANG[code]},
        {"@type": "WebApplication", "name": site_name(), "url": BASE + "/" + LANG_PFX[code], "applicationCategory": "LifestyleApplication", "operatingSystem": "All",
         "description": T("냉장고에 있는 재료를 고르면 지금 만들 수 있는 요리와 재료 1~2개만 더 있으면 되는 요리를 알려드려요. 칼로리 표가 있는 자취 집밥 레시피 {{COUNT}}개.").replace("{{COUNT}}", str(len(rs))),
         "offers": {"@type": "Offer", "price": "0", "priceCurrency": "KRW"}, "inLanguage": HREFLANG[code]},
    ]}
    index = tpl_t((HERE / "templates" / "index.html").read_text(encoding="utf-8"))
    vars_ = {
        "SITE_NAME": site_name(), "BASE": BASE, "COUNT": str(len(rs)), "INTRO": intro,
        "DISCLOSURE": disclosure(bool(aff or tools)), "DATAFILE": f"{code}.js?v=" + _h.md5(data_js.encode("utf-8")).hexdigest()[:8],
        "HOMELD": json.dumps(homeld, ensure_ascii=False).replace("</", "<\\/"),
    }
    vars_.update(page_vars("index.html"))
    for k, v in vars_.items():
        index = index.replace("{{" + k + "}}", v)
    emit("index.html", index)

    atpl = tpl_t((HERE / "templates" / "all.html").read_text(encoding="utf-8"))
    vars_ = {"SITE_NAME": site_name(), "BASE": BASE, "COUNT": str(len(rs)), "LIST": all_recipes_html(True), "LISTUI": list_ui_script()}
    vars_.update(page_vars("all.html"))
    for k, v in vars_.items():
        atpl = atpl.replace("{{" + k + "}}", v)
    emit("all.html", atpl)

    emit("meal.html", meal_page((HERE / "templates" / "meal.html").read_text(encoding="utf-8"), rs, photos, aff))
    emit("save.html", save_page((HERE / "templates" / "save.html").read_text(encoding="utf-8"), rs, photos))
    emit("ledger.html", ledger_page((HERE / "templates" / "ledger.html").read_text(encoding="utf-8")))

    from site_pages import PAGES, UPDATED

    ptpl = tpl_t((HERE / "templates" / "page.html").read_text(encoding="utf-8"))
    for key, langs in PAGES.items():
        title, desc, body = langs["ko" if ko else "en"]
        body = body.replace("{count}", format(len(rs), ",")).replace("{email}", CONTACT_EMAIL).replace("{updated}", UPDATED)
        page = ptpl
        vars_ = {"SITE_NAME": site_name(), "BASE": BASE, "TITLE": esc(title), "DESC": esc(desc), "BODY": body, "REL": key + ".html"}
        vars_.update(page_vars(key + ".html"))
        for k, v in vars_.items():
            page = page.replace("{{" + k + "}}", v)
        emit(key + ".html", page)

    ctpl = (HERE / "templates" / "category.html").read_text(encoding="utf-8")
    for cat in RECIPE_CATS:
        if any(cat[0] in r["cats"] for r in rs):
            rel = f"category/{cat[0]}.html"
            emit(rel, category_page(ctpl, cat, photos, rel))

    tpl = (HERE / "templates" / "recipe.html").read_text(encoding="utf-8")
    for r in rs:
        emit(f"recipes/{r['slug']}.html", recipe_page(tpl, r, aff, photos, tools))

    decorate(code, root, written, rs)
    return rels


def decorate(code: str, root: Path, written: list, rs: list) -> None:
    """어느 화면에서나 보이는 카테고리 막대·왼쪽 목록·인기 요리 칸, 언어 선택을 쪽마다 붙인다. 좁은 화면은 위에 붙는 '카테고리' 버튼(누르면 묶음별로 펼침), 넓은 화면은 왼쪽 고정(묶음 접기) + 오른쪽 인기 요리 칸."""
    nm = {r["slug"]: r for r in rs}
    # 오른쪽 '많이 찾는 요리' 칸은 월간 검색량 순(매일 바뀌는 순위를 모든 쪽에 넣으면 쪽 전체가 날마다 바뀐 것처럼 보인다)
    top = [nm[x] for x in load_popular() if x in nm][:5]
    cat_of = {c[0]: c for c in RECIPE_CATS}
    present = {c[0] for c in RECIPE_CATS if any(c[0] in r["cats"] for r in rs)}
    groups = [(g, [x for x in slugs_ if x in cat_of and x in present]) for g, slugs_ in CAT_GROUPS]
    seen = {x for _g, xs in groups for x in xs}
    rest = [c[0] for c in RECIPE_CATS if c[0] not in seen and c[0] in present]
    if rest:
        groups[0] = (groups[0][0], groups[0][1] + rest)
    for page in written:
        rel = page.relative_to(root).parts
        rel_s = "/".join(rel)
        t = page.read_text(encoding="utf-8")
        if "</header>" not in t or 'class="catbar"' in t:
            continue
        prefix = "" if len(rel) == 1 else "../"
        active = page.stem if rel[0] == "category" else ""
        on = ' class="on"'
        def cbl(long_: str, short_: str) -> str:   # 넓은 화면은 긴 이름, 좁은 화면(아래 고정 메뉴)은 아이콘 + 짧은 이름
            ic, _, lt = T(long_).partition(" ")
            st = T(short_).partition(" ")[2]
            return '<span class="ci" aria-hidden="true">' + ic + '</span><span class="lg">' + lt + '</span><span class="sh">' + st + "</span>"

        home = '<a class="cb-link"' if rel != ("index.html",) else '<a class="cb-link on"'
        home += ' href="' + (prefix or "./") + '">' + cbl("🧊 재료로 찾기", "🧊 재료") + "</a>"
        mealink = '<a class="cb-link' + (" on" if rel == ("meal.html",) else "") + '" href="' + prefix + 'meal.html">' + cbl("🍱 오늘의 식단", "🍱 식단") + "</a>"
        savelink = '<a class="cb-link' + (" on" if rel == ("save.html",) else "") + '" href="' + prefix + 'save.html">' + cbl("💰 식비 절약", "💰 식비") + "</a>"
        savelink += '<a class="cb-link' + (" on" if rel == ("ledger.html",) else "") + '" href="' + prefix + 'ledger.html">' + cbl("📒 가계부", "📒 가계부") + "</a>"
        panel = ""
        rail = ""
        for gname, xs in groups:
            panel += "<h4>" + esc(T(gname)) + "</h4><div class=\"catgrid2\">"
            rail += "<details" + (" open" if (active in xs or (not active and gname == groups[0][0])) else "") + "><summary>" + esc(T(gname)) + "</summary>"
            for x in xs:
                c = cat_of[x]
                link = '<a href="' + prefix + "category/" + x + '.html"' + (on if x == active else "") + "><span>" + c[2] + "</span>" + esc(T(c[1])) + "</a>"
                panel += link
                rail += link
            panel += "</div>"
            rail += "</details>"
        allink = '<a class="cb-link' + (" on" if rel == ("all.html",) else "") + '" href="' + prefix + 'all.html">' + cbl("📖 모든 레시피", "📖 전체") + "</a>"
        cur = ('<span class="cb-cur">' + cat_of[active][2] + " " + esc(T(cat_of[active][1])) + "</span>") if active in cat_of else ""
        aria = esc(T("요리 카테고리"))
        bar = '<nav class="catbar" aria-label="' + aria + '">' + home + mealink + savelink + '<details class="catmenu"><summary' + (' class="on"' if active in cat_of else "") + ">" + cbl("☰ 카테고리", "☰ 분류") + '</summary><div class="catpanel">' + panel + "</div></details>" + allink + cur + "</nav>"
        railhtml = '<nav class="catrail" aria-label="' + aria + '"><b class="catnav-t">' + aria + "</b>" + home.replace("cb-link", "rail-home") + mealink.replace("cb-link", "rail-home") + savelink.replace("cb-link", "rail-home") + allink.replace("cb-link", "rail-home") + rail + "</nav>"
        toprail = ""
        for i, r in enumerate(top, 1):
            toprail += '<a href="' + prefix + "recipes/" + r["slug"] + '.html"><b>' + str(i) + "</b>" + esc(i18n.rtext(r)["name"]) + "</a>"
        side = '<aside class="toprail" aria-label="' + esc(T("많이 찾는 요리")) + '"><b class="catnav-t">' + esc(T("많이 찾는 요리")) + "</b>" + toprail + "</aside>"
        close_js = (
            "<script>(function(){var d=document.querySelector('.catmenu');if(!d){return;}"
            "d.addEventListener('toggle',function(){document.documentElement.classList.toggle('menu-open',d.open);});"
            "document.addEventListener('click',function(e){if(d.open&&!e.target.closest('.catbar')){d.open=false;}});"
            "document.addEventListener('keydown',function(e){if(e.key==='Escape'&&d.open){d.open=false;}});})();</script>"
        )
        t = t.replace("</header>", lang_menu(rel_s) + "</header>" + chr(10) + bar + railhtml + side, 1).replace("</body>", close_js + "</body>", 1)
        flinks = ('<nav class="flinks" aria-label="' + esc(T("사이트 안내")) + '"><a href="' + prefix + 'about.html">' + esc(T("소개")) + '</a><a href="' + prefix + 'contact.html">' + esc(T("문의"))
                  + '</a><a href="' + prefix + 'privacy.html">' + esc(T("개인정보처리방침")) + "</a></nav>")
        t = t.replace("</footer>", flinks + "</footer>", 1).replace("</head>", ADSENSE_TAG + chr(10) + GA_TAG + chr(10) + "</head>", 1)
        if code != "ko":   # 한 단계 안쪽 폴더(/en/)에 있는 쪽이라 공용 파일(assets/…) 주소를 한 단계 더 올려 준다
            t = re.sub(r"""(["'])((?:\.\./)*)assets/""", r"\1\2../assets/", t)
        page.write_text(t, encoding="utf-8")


def main() -> None:
    global ACTIVE, INDEXABLE, SEO_KEEP
    validate()
    SEO_KEEP = load_seo_keep()
    aff, tools = load_affiliate_all()
    photos = load_photos()
    ACTIVE = active_langs()
    # 번역 쪽(영어 832쪽)은 당분간 검색에서 뺀다(2026-12-17): 새 도메인에 기계 번역 쪽이 한꺼번에 올라가 사이트 평가를 떨어뜨릴 수 있다.
    # 사람은 그대로 볼 수 있다. 다시 검색에 넣으려면 SITE_D_INDEX_EN=1 로 빌드한다.
    INDEXABLE = [c for c in ACTIVE if c == "ko" or os.environ.get("SITE_D_INDEX_" + c.upper()) == "1"]
    if DIST.exists():
        shutil.rmtree(DIST)
    (DIST / "assets").mkdir(parents=True)
    for name in ("style.css", "app.js"):
        shutil.copy(HERE / "static" / name, DIST / "assets" / name)
    (DIST / "assets" / "img").mkdir()
    if (HERE / "static" / "mascot").exists():  # 캐릭터(투명 PNG) 와 파비콘
        shutil.copytree(HERE / "static" / "mascot", DIST / "assets" / "mascot")
    if (HERE / "trending.json").exists():  # 페이지가 직접 읽는 파일(매일 이 파일만 바꿔도 화면이 갱신된다)
        shutil.copy(HERE / "trending.json", DIST / "trending.json")
    if (HERE / "weather.json").exists():  # 오늘의 추천식단이 읽는 날씨 요약(매일 tools/fetch_weather.py 가 갱신)
        shutil.copy(HERE / "weather.json", DIST / "weather.json")
    if STEP_IMAGES:
        (DIST / "assets" / "steps").mkdir()
        for f in (HERE / "stepimgs").glob("*.jpg"):
            shutil.copy(f, DIST / "assets" / "steps" / f.name)
    for p in photos.values():
        shutil.copy(HERE / p.get("dir", "photos") / p["file"], DIST / "assets" / "img" / p["file"])
    global THUMBS
    THUMBS = make_thumbs(photos)

    pages = {code: build_lang(code, aff, tools, photos) for code in ACTIVE}
    shutil.copy(HERE / "static" / "list.js", DIST / "assets" / "list.js")
    shutil.copy(HERE / "static" / "catsearch.js", DIST / "assets" / "catsearch.js")
    shutil.copy(HERE / "static" / "meal.js", DIST / "assets" / "meal.js")
    shutil.copy(HERE / "static" / "steps.js", DIST / "assets" / "steps.js")
    shutil.copy(HERE / "static" / "ledger.js", DIST / "assets" / "ledger.js")
    shutil.copy(HERE / "static" / "ledger_ai.js", DIST / "assets" / "ledger_ai.js")
    shutil.copy(HERE / "static" / "ledger_more.js", DIST / "assets" / "ledger_more.js")
    shutil.copy(HERE / "static" / "ledger_dict.js", DIST / "assets" / "ledger_dict.js")
    if (HERE / "promo_media").exists():   # 홍보 영상 등(인스타·스레드가 공개 주소로 가져간다): https://…/promo/<파일>
        shutil.copytree(HERE / "promo_media", DIST / "promo")
    multi = len([c for c in INDEXABLE if pages.get(c)]) > 1
    # lastmod: 쪽 내용이 실제로 바뀐 날만 적는다. 매일 빌드해도 글이 그대로면 날짜가 그대로다.
    # 비교할 때 숫자(가격·검색량·개수)와 파일 버전 꼬리표(?v=)는 빼고 본다. 기록은 서버에만 둔다(.lastmod.json, git 에 올리지 않음).
    import hashlib as _hl
    import time as _tm

    lm_path = HERE / ".lastmod.json"
    try:
        lm_old = json.loads(lm_path.read_text(encoding="utf-8")) if lm_path.exists() else {}
    except ValueError:
        lm_old = {}
    lm_new: dict = {}
    today = _tm.strftime("%Y-%m-%d", _tm.gmtime(_tm.time() + 9 * 3600))
    entries = []
    for code in INDEXABLE:
        for rel in pages[code]:
            if noindex_rel(rel):
                continue
            loc = lang_url(code, rel)
            f = (DIST / LANG_PFX[code].rstrip("/") / rel) if LANG_PFX[code] else (DIST / rel)
            body = re.sub(r"\d", "", re.sub(r"\?v=[0-9a-f]+", "", f.read_text(encoding="utf-8"))) if f.exists() else ""
            hsh = _hl.md5(body.encode("utf-8")).hexdigest()[:12]
            prev = lm_old.get(loc)
            lm_new[loc] = prev if (prev and prev[0] == hsh) else [hsh, today]
            links = ""
            alts = [c for c in INDEXABLE if rel in pages[c]]
            if len(alts) > 1:
                links = "".join(f'<xhtml:link rel="alternate" hreflang="{HREFLANG[c]}" href="{lang_url(c, rel)}"/>' for c in alts) + f'<xhtml:link rel="alternate" hreflang="x-default" href="{lang_url("ko", rel)}"/>'
            entries.append(f"<url><loc>{loc}</loc><lastmod>{lm_new[loc][1]}</lastmod>{links}</url>")
    try:
        lm_path.write_text(json.dumps(lm_new, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    xmlns = ' xmlns:xhtml="http://www.w3.org/1999/xhtml"' if multi else ""
    sitemap = f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"{xmlns}>\n' + "\n".join(entries) + "\n</urlset>\n"
    (DIST / "sitemap.xml").write_text(sitemap, encoding="utf-8")
    (DIST / "ads.txt").write_text("google.com, " + ADSENSE_CLIENT.replace("ca-", "") + ", DIRECT, f08c47fec0942fa0\n", encoding="utf-8")
    (DIST / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {BASE}/sitemap.xml\n", encoding="utf-8")
    # 브라우저·서버 캐시가 옛 css/js 를 계속 쓰지 않도록 파일 주소에 내용 해시를 붙인다
    import hashlib

    ver = hashlib.md5((HERE / "static" / "app.js").read_bytes() + (HERE / "static" / "style.css").read_bytes() + (HERE / "static" / "list.js").read_bytes() + (HERE / "static" / "catsearch.js").read_bytes() + (HERE / "static" / "meal.js").read_bytes() + (HERE / "static" / "steps.js").read_bytes() + (HERE / "static" / "ledger.js").read_bytes() + (HERE / "static" / "ledger_ai.js").read_bytes() + (HERE / "static" / "ledger_dict.js").read_bytes() + (HERE / "static" / "ledger_more.js").read_bytes()).hexdigest()[:8]
    import re as _re2

    img_re = _re2.compile(r"assets/img/(?:t/)?[A-Za-z0-9_.\-]+\.jpg")
    img_cache: dict = {}

    def img_ver(m):
        path = m.group(0)
        if path not in img_cache:
            f = DIST / path
            img_cache[path] = (path + "?v=" + hashlib.md5(f.read_bytes()).hexdigest()[:8]) if f.exists() else path
        return img_cache[path]

    for page in DIST.rglob("*.html"):
        t = img_re.sub(img_ver, page.read_text(encoding="utf-8"))
        t2 = t.replace('assets/style.css"', f'assets/style.css?v={ver}"').replace('assets/app.js"', f'assets/app.js?v={ver}"').replace('assets/list.js"', f'assets/list.js?v={ver}"').replace('assets/catsearch.js"', f'assets/catsearch.js?v={ver}"').replace('assets/meal.js"', f'assets/meal.js?v={ver}"').replace('assets/steps.js"', f'assets/steps.js?v={ver}"').replace('assets/ledger.js"', f'assets/ledger.js?v={ver}"').replace('assets/ledger_ai.js"', f'assets/ledger_ai.js?v={ver}"').replace('assets/ledger_dict.js"', f'assets/ledger_dict.js?v={ver}"').replace('assets/ledger_more.js"', f'assets/ledger_more.js?v={ver}"')
        t2 = t2.replace("</body>", SW_REGISTER + "</body>", 1) if "serviceWorker" not in t2 else t2
        if t2 != t:
            page.write_text(t2, encoding="utf-8")
    for dfile in (DIST / "assets").glob("data-*.js"):   # 첫 화면 레시피 자료 속 사진 주소에도 버전 꼬리표를 붙인다
        dt = dfile.read_text(encoding="utf-8")
        dt2 = img_re.sub(img_ver, dt)
        if dt2 != dt:
            dfile.write_text(dt2, encoding="utf-8")
    # 쪽마다 새로고침하지 않아도 최신 화면이 보이게 하는 서비스 워커(루트에 둬야 사이트 전체에 적용된다)
    import time as _time

    (DIST / "version.json").write_text(json.dumps({"v": _time.strftime("%Y%m%d%H%M%S")}), encoding="utf-8")
    try:   # 첫 화면의 큰 캐릭터 그림은 화면에 보이는 크기(132x147)의 2배로 줄여 용량을 아낀다
        from PIL import Image as _Im

        _op = DIST / "assets" / "mascot" / "open.png"
        _im = _Im.open(_op).convert("RGBA")
        _im = _im.resize((264, int(264 * _im.height / _im.width)), _Im.LANCZOS)
        _im.quantize(128, method=_Im.FASTOCTREE).save(_op, optimize=True)
    except Exception:  # noqa: BLE001
        pass
    (DIST / "sw.js").write_text("// build " + ver + chr(10) + (HERE / "static" / "sw.js").read_text(encoding="utf-8"), encoding="utf-8")
    print(f"빌드 완료: 레시피 {len(RECIPES)}개, 제휴 링크: 재료 {len(aff)}개, 도구 {len(tools)}개 -> {DIST}")
    for code in ACTIVE[1:]:
        lg = i18n.get(code)
        print(f"  [{code}] 레시피 {len(pages[code]) and sum(1 for r in pages[code] if r.startswith('recipes/'))}개 / 전체 {len(RECIPES)}개" + (" (색인 제외)" if code not in INDEXABLE else ""))
        if lg.missing:
            print(f"  [{code}] 번역이 없는 화면 문구 {len(lg.missing)}개:", sorted(lg.missing)[:12])


if __name__ == "__main__":
    main()
