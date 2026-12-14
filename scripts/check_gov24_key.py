"""보조금24(대한민국 공공서비스 정보) API 키 확인 도구. 키 값은 화면에 보이지 않습니다.

1) 지금 .env 에 있는 공공데이터 키로 보조금24를 조회해 봅니다.
2) 공공데이터포털 '활용신청 상세' 화면의 일반 인증키를 붙여 넣으면(화면에 안 보임)
   - 지금 키와 같은지
   - 그 키로 보조금24가 되는지 알려 줍니다.
3) 붙여 넣은 키는 되고 지금 키는 안 되면, .env 의 GOV24_API_KEY 에 저장할지 물어봅니다.
   (날씨·가격에 쓰는 PUBLIC_DATA_API_KEY 는 건드리지 않습니다.)

실행: venv\\Scripts\\python.exe scripts\\check_gov24_key.py
"""
from __future__ import annotations

import getpass
import sys
import urllib.parse
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"
NAME = "GOV24_API_KEY"  # 저장할 이름
READ_ORDER = ("GOV24_API_KEY", "PUBLIC_DATA_API_KEY")  # 실제 프로그램과 같은 순서로 읽는다
URL = "https://api.odcloud.kr/api/gov24/v3/serviceList"


def env_key() -> str:
    if not ENV.exists():
        return ""
    vals = {}
    for ln in ENV.read_text(encoding="utf-8").splitlines():
        if "=" in ln and not ln.lstrip().startswith("#"):
            k, v = ln.split("=", 1)
            vals[k.strip()] = v.strip().strip('"').strip("'")
    for name in READ_ORDER:
        if vals.get(name):
            return vals[name]
    return ""


def works(key: str) -> tuple:
    """(성공 여부, 짧은 설명). 인코딩/디코딩 두 형태 모두 시도한다."""
    last = ""
    for k in dict.fromkeys([key, urllib.parse.unquote(key)]):
        try:
            r = requests.get(URL, params={"page": 1, "perPage": 1, "returnType": "JSON", "serviceKey": k}, timeout=30)
        except requests.RequestException as exc:
            return False, f"연결 실패({type(exc).__name__})"
        if r.status_code == 200:
            return True, f"정상 (전체 서비스 {r.json().get('totalCount', '?')}개)"
        try:
            last = r.json().get("msg", "") or r.text[:80]
        except ValueError:
            last = r.text[:80]
        last = f"{r.status_code} {last}"
    return False, last


def save(value: str) -> None:
    lines = ENV.read_text(encoding="utf-8").splitlines() if ENV.exists() else []
    lines = [ln for ln in lines if not ln.startswith(NAME + "=")]
    lines.append(f"{NAME}={value}")
    ENV.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    cur = env_key()
    if cur:
        ok, msg = works(cur)
        print(f"[지금 키] 보조금24 조회: {'✅ ' if ok else '❌ '}{msg}")
        if ok:
            print("지금 키로 잘 됩니다. 더 할 일이 없어요.")
            return 0
    else:
        print("[지금 키] .env 에 공공데이터 키가 없습니다.")

    print("\n공공데이터포털 → 마이페이지 → 데이터활용 → Open API → 활용신청 현황 →")
    print("'행정안전부_대한민국 공공서비스 정보' 를 눌러 나오는 '일반 인증키'를 복사해 붙여 넣으세요.")
    new = getpass.getpass("인증키 (화면에 안 보임, 건너뛰려면 Enter): ").strip().strip('"').strip("'")
    if not new:
        print("건너뛰었습니다.")
        return 1
    same = urllib.parse.unquote(new) == urllib.parse.unquote(cur) if cur else False
    print(f"지금 키와 {'같은 키예요' if same else '다른 키예요'}.")
    ok, msg = works(new)
    print(f"[붙여 넣은 키] 보조금24 조회: {'✅ ' if ok else '❌ '}{msg}")
    if ok and not same:
        if input("이 키를 .env 의 GOV24_API_KEY 로 저장할까요? 저장하려면 y: ").strip().lower() == "y":
            save(new)
            print(f"GOV24_API_KEY 로 저장했습니다 (길이 {len(new)}). 서버 .env 에도 같은 이름으로 넣어야 서버 알림이 됩니다.")
    elif not ok:
        print("이 키로도 안 됩니다. 활용신청 상태가 '승인'인지, 승인 뒤 1~2시간이 지났는지 확인해 주세요.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
