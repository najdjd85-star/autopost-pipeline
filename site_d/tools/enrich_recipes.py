"""검색에 알리는 레시피(seo_index.json)에 '그 요리에만 해당하는' 도움말을 더한다 -> site_d/recipe_extra.json

쪽마다 같은 틀·같은 안내문만 있으면 검색엔진이 얇은 쪽으로 본다. 그래서 요리별로
손질 요령, 재료가 없을 때 바꿔 쓰는 법, 자주 하는 실수와 해결, 남았을 때 보관법을 무료 Gemini로 만들어 붙인다.
- 무료 Gemini 키 풀(gemini_llm)만 쓴다. 키가 없거나 모두 실패하면 그 요리는 건너뛴다(다음에 다시 실행하면 이어서 한다).
- 이미 만든 요리는 건너뛴다. 다시 만들려면 --redo 슬러그 ...
- 결과는 사람이 훑어보고 고칠 수 있게 보기 좋은 JSON으로 저장한다. 빌드(build.py)는 한국어 쪽에만 이 내용을 보여 준다.
실행: venv/Scripts/python.exe -X utf8 site_d/tools/enrich_recipes.py [--lite] [--limit N] [--redo slug ...]
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

from recipes_data import RECIPES  # noqa: E402

OUT = HERE / "recipe_extra.json"

SYSTEM = (
    "너는 한국 가정식 요리 선생님이야. 자취생과 요리 초보에게 친절한 해요체로, 짧고 구체적으로 알려 줘. "
    "주어진 레시피의 재료·양·순서와 어긋나는 말을 하지 마. 건강·질병 효능, 다이어트 효과, 출처 없는 숫자 주장은 쓰지 마. "
    "보관 기간은 보수적으로(냉장 1~3일 안쪽, 냉동은 2~4주 안쪽) 쓰고, 다시 데울 때는 속까지 충분히 데우라고 해. "
    "이미 있는 '요리 팁'과 같은 내용은 되풀이하지 마. 영어·이모지·마크다운을 쓰지 마."
)

PROMPT = """레시피: {name} ({minutes}분, {servings}인분)
설명: {desc}
재료: {ings}
만드는 순서:
{steps}
이미 있는 요리 팁(되풀이 금지):
{tips}

이 요리에만 해당하는 도움말을 JSON 하나로 만들어 줘. 형식:
{{
 "prep": ["재료 손질 요령 1문장", "…"],            // 2개. 이 요리의 주재료를 어떻게 다듬고 썰면 좋은지
 "swap": [{{"from": "재료 이름", "to": "대신 쓸 재료", "note": "바꾸면 맛이나 순서가 어떻게 달라지는지 1문장"}}],  // 2~3개. 위 재료 목록에 있는 재료만 from 에 써
 "fail": [{{"q": "자주 겪는 문제(예: 국물이 싱거워요)", "a": "원인과 해결 1~2문장"}}],   // 3개
 "store": "남았을 때 보관하고 다시 먹는 법 1~2문장",
 "pair": "같이 먹기 좋은 반찬이나 곁들임 1문장"
}}
각 문장은 60자 안쪽으로 짧게."""


def recipe_text(r: dict) -> dict:
    ings = ", ".join(f'{i["n"]} {i["q"]}' + (" (선택)" if i.get("opt") else "") for i in r["ingredients"])
    steps = "\n".join(f"{n}. {s}" for n, s in enumerate(r["steps"], 1))
    tips = "\n".join("- " + t for t in (r.get("tips") or [])) or "- 없음"
    return {"name": r["name"], "minutes": r["minutes"], "servings": r.get("servings", 1), "desc": r["desc"], "ings": ings, "steps": steps, "tips": tips}


BAD = re.compile(r"[A-Za-z]{4,}|[\U0001F300-\U0001FAFF]|\*\*|#")


def valid(x, r: dict) -> str:
    """문제가 있으면 이유를, 괜찮으면 빈 문자열을 돌려준다."""
    if not isinstance(x, dict):
        return "형식"
    try:
        prep, swap, fail, store, pair = x["prep"], x["swap"], x["fail"], x["store"], x["pair"]
    except KeyError as e:
        return f"빠진 칸 {e}"
    if not (isinstance(prep, list) and 1 <= len(prep) <= 3 and all(isinstance(s, str) and 8 <= len(s) <= 120 for s in prep)):
        return "prep"
    names = {i["n"] for i in r["ingredients"]}
    if not (isinstance(swap, list) and 1 <= len(swap) <= 4):
        return "swap"
    for s in swap:
        if not (isinstance(s, dict) and s.get("from") and s.get("to") and s.get("note")):
            return "swap 칸"
        if not any(s["from"] in n or n in s["from"] for n in names):
            return f"swap 재료 없음: {s['from']}"
    if not (isinstance(fail, list) and 2 <= len(fail) <= 4 and all(isinstance(f, dict) and f.get("q") and f.get("a") for f in fail)):
        return "fail"
    if not (isinstance(store, str) and 10 <= len(store) <= 200 and isinstance(pair, str) and 5 <= len(pair) <= 150):
        return "store/pair"
    def vals(v):   # 키 이름(prep·swap 등)은 빼고 글자만 검사
        if isinstance(v, dict):
            return " ".join(vals(y) for y in v.values())
        if isinstance(v, list):
            return " ".join(vals(y) for y in v)
        return str(v)
    flat = vals(x)
    if BAD.search(flat):
        return "영어·이모지·마크다운"
    for t in r.get("tips") or []:   # 기존 팁을 그대로 베끼지 않았는지
        if len(t) > 20 and t[:20] in flat:
            return "기존 팁 반복"
    return ""


def main() -> None:
    import gemini_llm

    args = sys.argv[1:]
    limit = 0
    redo: set = set()
    model = "lite" if "--lite" in args else "flash"   # flash 가 계속 503(붐빔)일 때 --lite 로 가벼운 모델 사용
    if "--lite" in args:
        args.remove("--lite")
    if "--limit" in args:
        limit = int(args[args.index("--limit") + 1])
    if "--redo" in args:
        redo = set(args[args.index("--redo") + 1:])
    keep = json.loads((HERE / "seo_index.json").read_text(encoding="utf-8"))["slugs"]
    by = {r["slug"]: r for r in RECIPES}
    out = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    todo = [s for s in keep if s in by and (s not in out or s in redo)]
    if limit:
        todo = todo[:limit]
    print(f"만들 요리 {len(todo)}개 (이미 {len(out)}개)", flush=True)
    done = fail = 0
    for slug in todo:
        r = by[slug]
        res = None
        why = ""
        for _ in range(2):
            res = gemini_llm.generate_json(PROMPT.format(**recipe_text(r)), purpose="site_d_recipe_extra", system=SYSTEM, model=model, allow_lite=False, max_output=4096)
            why = valid(res, r) if res is not None else "응답 없음"
            if not why:
                break
            time.sleep(3)
        if why:
            fail += 1
            print(f"  실패 {slug} {r['name']}: {why}", flush=True)
            if why == "응답 없음" and fail >= 5 and done == 0:
                print("Gemini 응답이 계속 없어 멈춥니다(키·한도 확인).")
                break
            continue
        out[slug] = res
        done += 1
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  {done}. {r['name']}", flush=True)
        time.sleep(4)   # 무료 한도(분당 요청 수)를 넘지 않게 천천히
    print(f"끝: 새로 {done}개, 실패 {fail}개, 전체 {len(out)}개")


if __name__ == "__main__":
    main()
