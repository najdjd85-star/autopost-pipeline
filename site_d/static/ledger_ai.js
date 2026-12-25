(function () {
  // 가계부 '말로 하기·물어보기': AI 서버 없이 이 기기 안에서 한국어 문장을 읽어 기록하고, 기록을 보고 질문에 답한다(비용 0원, 어디로도 보내지 않음).
  // 1) 문장 속 금액(320만원·6만5천·삼만 원·만오천원·1.5만)·날짜(어제·15일·지난주 금요일)·분류 단어를 찾아 항목으로 나눈다 → 확인 후 한 번에 기록.
  // 2) 금액이 없고 묻는 말이면 기간·분류·항목 이름을 찾아 답한다(얼마 썼어·남은 돈·비교·평균·예상·저축·아끼는 법·정리 등).
  var X = window.HBX, H = window.HB;
  if (!X || !document.getElementById("hb-chat")) { return; }
  if (H.loc !== "ko-KR") { var mt = document.getElementById("hb-modes"); if (mt) { mt.hidden = true; } return; }   // 한국어 문장 전용
  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) { e.className = cls; } if (text != null) { e.textContent = text; } return e; }
  var won = X.won, fmt = X.fmt, ymd = X.ymd, parseD = X.parseD;
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function now() { return new Date(); }
  function addDays(d, n) { return new Date(d.getFullYear(), d.getMonth(), d.getDate() + n); }
  function lastDay(y, m) { return new Date(y, m + 1, 0).getDate(); }
  function catName(t, c) { return X.catOf({ t: t, c: c }).n; }
  function catEm(t, c) { return X.catOf({ t: t, c: c }).e; }
  function pct(a, b) { return b ? Math.round(a / b * 100) : 0; }

  // ---------------------------------------------------------------- 분류 단어
  var IN_RE = /월급|급여|연봉|상여|보너스|성과급|인센티브|알바비|알바|부업|부수입|수당|원고료|강의료|받았|받음|받고|받은|들어왔|들어옴|들어와|들어온|입금|수입|벌었|이자\s*(?:받|들어|입금)|배당|환급|캐시백|팔았|판매|당근|지원금|돌려받/;
  var OUT_OVER = /드렸|드림|드리|줬|주고|보냈|냈|납부|송금했|이체했|결제|썼|샀|지출/;

  function learnedCat(seg, t) {
    var L = X.learned(), best = "", r = null;
    Object.keys(L).forEach(function (w) { if (w.length > best.length && seg.indexOf(w) > -1 && L[w].split("|")[0] === t) { best = w; r = L[w].split("|")[1]; } });
    return r;
  }
  function guessCat(seg, t) {
    var lc = learnedCat(seg, t); if (lc) { return lc; }
    var g = X.dict.match(seg, t);
    return g ? g.c : (t === "in" ? "inetc" : "etc");
  }

  // ---------------------------------------------------------------- 금액(아라비아 숫자 + 한글 숫자)
  var KD = { "일": 1, "이": 2, "삼": 3, "사": 4, "오": 5, "육": 6, "칠": 7, "팔": 8, "구": 9 };
  var SU = { "십": 10, "백": 100, "천": 1000 }, BU = { "만": 10000, "억": 100000000 };
  function numValue(tok) {   // 유효하지 않으면 null
    var parts = tok.replace(/\s+/g, "").match(/\d+(?:[.,]\d+)*|[일이삼사오육칠팔구]|[십백천만억]/g);
    if (!parts || parts.join("") !== tok.replace(/\s+/g, "")) { return null; }
    var total = 0, sec = 0, n = null, prev = "";
    for (var i = 0; i < parts.length; i++) {
      var p = parts[i];
      if (/^\d/.test(p)) { if (n !== null) { return null; } n = parseFloat(p.replace(/,/g, "")); prev = "n"; }
      else if (KD[p]) { if (prev === "n" || prev === "k") { return null; } n = KD[p]; prev = "k"; }
      else if (SU[p]) { sec += (n === null ? 1 : n) * SU[p]; n = null; prev = "s"; }
      else if (BU[p]) { var v = sec + (n === null ? 0 : n); total += (v || 1) * BU[p]; sec = 0; n = null; prev = "b"; }
    }
    var r = total + sec + (n === null ? 0 : n);
    return r > 0 ? Math.round(r) : null;
  }
  var TOK = /[0-9일이삼사오육칠팔구십백천만억](?:[0-9,.일이삼사오육칠팔구십백천만억]|[ \t](?=[0-9일이삼사오육칠팔구십백천만억]))*/g;   // 줄바꿈은 넘지 않는다
  var AFTER_OK = /^(?:씩|정도|쯤|어치|짜리|이|가|을|를|은|는|에|으로|로|도|이고|이요|이야|이었|였|입|이에요|예요|임|짜|들|만|밖에|넘게|가량|남짓|내외)/;
  function scanAmounts(s) {
    var out = [], m;
    TOK.lastIndex = 0;
    while ((m = TOK.exec(s))) {
      var raw = m[0].replace(/[\s,.]+$/, ""), start = m.index;
      var words = raw.split(/\s+/), found = null;
      for (var q = 0; q < words.length * words.length && !found; q++) {   // 앞쪽·뒤쪽 낱말이 숫자가 아니면(예: '오이 3천', '24,900 2026-12-23') 하나씩 떼어 본다
        var i = Math.floor(q / words.length), j = words.length - (q % words.length);
        if (j <= i) { continue; }
        var cand = words.slice(i, j).join(" "), off = raw.indexOf(cand, i ? raw.indexOf(words[i]) : 0);
        var st = start + off, en = st + cand.length, after = s.slice(en), hasWon = /^\s*원/.test(after);
        var before = s.charAt(st - 1), kor = /[일이삼사오육칠팔구십백천만억]/.test(cand), unit = /[십백천만억]/.test(cand);
        if (kor && /[가-힣]/.test(before) && !/^\d/.test(cand)) { continue; }   // '이마트', '통신비' 같은 낱말 속 글자
        var v = numValue(cand); if (!v) { continue; }
        var next = after.replace(/^\s*원/, "");
        if (hasWon) { found = { a: v, s: st, e: en + after.match(/^\s*원/)[0].length }; break; }
        if (/^[ \t]*[:\/\-]?\d/.test(after) || /^[ \t]*(?:[일월시분초년번개명잔병권장층호kg%세살]|박|주|주일|달|개월|시간|인분)/.test(after) && !/^\s*(?:일시불)/.test(after)) { continue; }   // 다음 줄 맨 앞 숫자(날짜)는 보지 않는다
        if (kor || unit) {
          if (!unit) { continue; }
          if (/^[가-힣]/.test(after) && !AFTER_OK.test(after)) { continue; }   // '만두', '천천히', '백화점'
          found = { a: v, s: st, e: en }; break;
        }
        var digits = cand.replace(/[^0-9]/g, "");
        if (/\./.test(cand) || digits.length < 3 || /^0/.test(digits)) { continue; }
        found = { a: v, s: st, e: en };
      }
      if (found && found.a <= 9999999999) { out.push(found); }
    }
    return out;
  }

  // ---------------------------------------------------------------- 날짜
  var WD = { "일": 0, "월": 1, "화": 2, "수": 3, "목": 4, "금": 5, "토": 6 };
  function dateIn(seg, ctx) {
    var t = now(), m;
    if ((m = seg.match(/(20\d\d)\s*[-.\/년]\s*(\d{1,2})\s*[-.\/월]\s*(\d{1,2})/))) {
      var YY = +m[1], MM = +m[2], DD = +m[3];
      if (MM >= 1 && MM <= 12 && DD >= 1 && DD <= 31) { return YY + "-" + pad(MM) + "-" + pad(Math.min(DD, lastDay(YY, MM - 1))); }
    }
    if (/엊그제|그제|그저께/.test(seg)) { return ymd(addDays(t, -2)); }
    if (/어제|어저께/.test(seg)) { return ymd(addDays(t, -1)); }
    if (/오늘|금일|방금|아까/.test(seg)) { return ymd(t); }
    if ((m = seg.match(/(\d+|하루|이틀|사흘|나흘|닷새|일주일)\s*(?:일\s*)?전/))) {
      var k = { "하루": 1, "이틀": 2, "사흘": 3, "나흘": 4, "닷새": 5, "일주일": 7 }[m[1]] || +m[1];
      if (k && k < 400) { return ymd(addDays(t, -k)); }
    }
    if ((m = seg.match(/(지난주|저번\s*주|이번\s*주|금주)?\s*([일월화수목금토])요일/))) {
      var wd = WD[m[2]], base = t, diff = (t.getDay() - wd + 7) % 7;
      if (m[1] && /지난|저번/.test(m[1])) { var mon = addDays(t, -((t.getDay() + 6) % 7) - 7); return ymd(addDays(mon, (wd + 6) % 7)); }
      return ymd(addDays(base, -diff));
    }
    var y = t.getFullYear(), mo = t.getMonth();
    if ((m = seg.match(/(\d{1,2})\s*월\s*(\d{1,2})\s*일/)) || (m = seg.match(/(?:^|[^\d])(\d{1,2})[\/.](\d{1,2})(?![\d.])/))) {
      var M = +m[1], D = +m[2];
      if (M >= 1 && M <= 12 && D >= 1 && D <= 31) { if (M - 1 > mo) { y -= 1; } return y + "-" + pad(M) + "-" + pad(Math.min(D, lastDay(y, M - 1))); }
    }
    var prevM = /지난\s*달|저번\s*달|전달|지난달/.test(seg);
    if ((m = seg.match(/(?:^|[^\d])(\d{1,2})\s*일(?![가-힣]*요일)/))) {
      var d = +m[1];
      if (d >= 1 && d <= 31) {
        if (prevM || d > t.getDate()) { mo -= 1; if (mo < 0) { mo = 11; y -= 1; } }
        return y + "-" + pad(mo + 1) + "-" + pad(Math.min(d, lastDay(y, mo)));
      }
    }
    if (prevM) { var pm = new Date(y, mo - 1, 1); return ymd(new Date(pm.getFullYear(), pm.getMonth(), Math.min(t.getDate(), lastDay(pm.getFullYear(), pm.getMonth())))); }
    return ctx;
  }

  // ---------------------------------------------------------------- 문장 → 항목
  var VERB = /^\s*(?:씩|정도|쯤|어치|짜리)?\s*(썼|씀|쓰고|쓴|냈|내고|납부|들어왔|들어옴|들어와|들어온|받았|받음|받고|받은|드렸|드림|드리고|줬|주고|결제|지출|나갔|나감|입금|샀|사고|구매|했|하고|였|이었|입니다|이에요|예요|이고|이요|지불|계산|충전|송금|보냈|보냄|이체|벌었|벌고|팔았|팔고|나왔|빠져|빠짐|시켜|먹었|먹고|먹음|사먹|마셨|마시고|주문)[가-힣]*/;
  var VERBW = /^(썼|씀|쓰고|쓴|냈|내고|납부|들어왔|들어옴|들어와|들어온|받았|받음|받고|받은|드렸|드림|드리고|줬|주고|결제|지출|나갔|나감|입금|샀|사고|구매|했|하고|였|이었|입니다|이에요|예요|이고|이요|지불|계산|송금|보냈|보냄|이체|벌었|벌고|팔았|팔고|나왔|빠져|빠짐|시켜|먹었|먹고|먹음|사먹|마셨|마시고|주문)[가-힣]{0,4}$/;
  var CONNECT = /^\s*(그리고|또|하고|랑|이랑|및|와|과)(?![가-힣])/;
  var STOP = /이번\s*달|이번달|지난\s*달|저번\s*달|지난주|저번\s*주|이번\s*주|오늘|어제|어저께|그제|그저께|엊그제|방금|아까|금일|(\d+|하루|이틀|사흘|나흘|닷새|일주일)\s*(?:일\s*)?전|[일월화수목금토]요일|20\d\d\s*[-.\/년]\s*\d{1,2}\s*[-.\/월]\s*\d{1,2}\s*일?|\d{1,2}\s*월\s*\d{1,2}\s*일|\d{1,2}\s*일|\d{1,2}[\/.]\d{1,2}|정리\s*해\s*줘|정리해주세요|기록\s*해\s*줘|기록해주세요|적어\s*줘|넣어\s*줘|해\s*줘|좀|그리고|또|총|합쳐서|이렇게|요렇게|이런\s*식으로|이거|다\s*(?=썼|정리|기록)/g;
  function memoOf(seg, amt) {
    var s = seg.slice(0, amt.s - amt.base) + " " + seg.slice(amt.e - amt.base);
    s = s.replace(STOP, " ").replace(/[,.!?~·…"'()\[\]]/g, " ");
    s = s.split(/\s+/).map(function (w) {
      if (VERBW.test(w) || /^(원|씩|정도|쯤|어치|짜리|에서|으로|로|을|를|이|가|은|는|도|에|랑|하고|그리고|돈|비용|값)$/.test(w)) { return ""; }
      w = w.replace(/(에서|에게|한테|으로|이랑|하고)$/, "");
      if (w.length >= 3) { w = w.replace(/(을|를|이|가|은|는|도|에|로|랑|과|와)$/, ""); }
      return w;
    }).filter(Boolean).join(" ");
    return s.slice(0, 24).trim();
  }
  function parseEntries(text) {
    var s = text.replace(/\r/g, ""), amts = scanAmounts(s), items = [], prevEnd = 0, ctx = ymd(now());
    amts.forEach(function (a, i) {
      var end = a.e, rest = s.slice(end), m;
      while ((m = rest.match(VERB)) || (m = rest.match(CONNECT))) { end += m[0].length; rest = s.slice(end); }
      if (i + 1 >= amts.length) { end = s.length; }   // 마지막 금액 뒤 말(예: '삼만 원 커피')은 이 항목에 붙인다
      else { var k = s.slice(end, amts[i + 1].s).replace(/(\d)[.,](?=\d)/g, "$1_").search(/[,.\n·]|그리고/); if (k > 0) { end += k; } }
      var segStart = prevEnd, chunk = s.slice(prevEnd, a.s).replace(/(\d)[.,](?=\d)/g, "$1_"), sep = Math.max(chunk.lastIndexOf("\n"), chunk.lastIndexOf(","), chunk.lastIndexOf("."), chunk.lastIndexOf("그리고"));
      var seg = s.slice(segStart, end), segFromSep = sep > -1 ? s.slice(prevEnd + sep + 1, end) : seg;
      ctx = dateIn(s.slice(prevEnd, a.s) + " " + s.slice(a.e, end), ctx);   // 금액(1.5만 등)을 날짜로 읽지 않게 뺀다
      var isIn = IN_RE.test(segFromSep) && !OUT_OVER.test(segFromSep.replace(/결제받|입금받/, ""));
      if (/용돈/.test(segFromSep) && /드렸|드림|드리|줬|주고|보냈/.test(segFromSep)) { isIn = false; }
      var t = isIn ? "in" : "out";
      var c = guessCat(segFromSep, t);
      var memo = memoOf(segFromSep, { s: a.s, e: a.e, base: end - segFromSep.length });
      items.push({ t: t, c: c, a: a.a, d: ctx, m: memo });
      prevEnd = end;
    });
    return items;
  }

  // ---------------------------------------------------------------- 기간
  function period(q) {
    var t = now(), y = t.getFullYear(), mo = t.getMonth(), m, f, to, label, kind = "month";
    if (/오늘|금일/.test(q)) { f = to = ymd(t); label = "오늘"; kind = "day"; }
    else if (/어제/.test(q)) { f = to = ymd(addDays(t, -1)); label = "어제"; kind = "day"; }
    else if (/지난주|저번\s*주|전주/.test(q)) { var mon = addDays(t, -((t.getDay() + 6) % 7) - 7); f = ymd(mon); to = ymd(addDays(mon, 6)); label = "지난주"; kind = "week"; }
    else if (/이번\s*주|금주|요번\s*주|한\s*주/.test(q)) { var mo2 = addDays(t, -((t.getDay() + 6) % 7)); f = ymd(mo2); to = ymd(t); label = "이번 주"; kind = "week"; }
    else if ((m = q.match(/최근\s*(\d+)\s*일/))) { f = ymd(addDays(t, -(+m[1] - 1))); to = ymd(t); label = "최근 " + m[1] + "일"; kind = "days"; }
    else if (/올해|올\s*한\s*해|금년|연간|일년|1년|이번\s*년/.test(q)) { f = y + "-01-01"; to = ymd(t); label = "올해"; kind = "year"; }
    else if (/작년|지난해/.test(q)) { f = (y - 1) + "-01-01"; to = (y - 1) + "-12-31"; label = "작년"; kind = "year"; }
    else if (/전체|지금까지|여태|모든\s*기록|누적/.test(q)) { f = "0000-01-01"; to = "9999-12-31"; label = "지금까지"; kind = "all"; }
    else if (/지난\s*달|저번\s*달|전달|지난달|전월/.test(q) && X.periodCfg().type !== "month") { var p = new Date(y, mo - 1, 1); f = ymd(p); to = ymd(new Date(p.getFullYear(), p.getMonth(), lastDay(p.getFullYear(), p.getMonth()))); label = (p.getMonth() + 1) + "월"; }
    else if ((m = q.match(/(\d{1,2})\s*월(?!\s*\d{1,2}\s*일)/)) && +m[1] >= 1 && +m[1] <= 12) { var M = +m[1] - 1, Y = M > mo ? y - 1 : y; f = Y + "-" + pad(M + 1) + "-01"; to = Y + "-" + pad(M + 1) + "-" + pad(lastDay(Y, M)); label = (M + 1) + "월"; }
    else if (/지난\s*달|저번\s*달|전달|지난달|전월|지난\s*기간|저번\s*기간/.test(q)) { return bp(-1); }
    else if (/이번\s*달|이번달|요번\s*달|금월|한\s*달/.test(q) && X.periodCfg().type !== "month") { f = y + "-" + pad(mo + 1) + "-01"; to = y + "-" + pad(mo + 1) + "-" + pad(lastDay(y, mo)); label = "이번 달"; }
    else { return bp(0); }
    return { f: f, to: to, label: label, kind: kind };
  }
  function bp(o) {   // 예산 기간(매달 1일이면 그냥 달, 아니면 '이번 기간(12/25~1/24)')
    var p = X.period(o), cur = o === 0, name;
    if (p.plain) { name = cur ? "이번 달" : (parseD(p.f).getMonth() + 1) + "월"; }
    else if (p.type === "week" && cur) { name = "이번 주"; }
    else { name = (cur ? "이번 기간" : o === -1 ? "지난 기간" : "그 기간") + "(" + X.periodLabel(p) + ")"; }
    return { f: p.f, to: p.to, label: name, kind: "bp", off: o };
  }
  function shortName(p) { return p.label.replace(/\(.*\)$/, ""); }
  function prevPeriod(p) {
    if (p.kind === "bp") {
      var q2 = bp(p.off - 1), t0 = ymd(now()), pe = X.period(p.off - 1).to;
      if (p.f <= t0 && t0 <= p.to) { var n0 = Math.round((parseD(t0) - parseD(p.f)) / 864e5); q2.to = ymd(addDays(parseD(q2.f), n0)); if (q2.to > pe) { q2.to = pe; } q2.label = shortName(q2) + " 같은 날짜까지"; }
      return q2;
    }
    var f = parseD(p.f), to = parseD(p.to), t = now();
    if (p.kind === "month") { var a = new Date(f.getFullYear(), f.getMonth() - 1, 1), cut = p.label === "이번 달" ? Math.min(t.getDate(), lastDay(a.getFullYear(), a.getMonth())) : lastDay(a.getFullYear(), a.getMonth()); return { f: ymd(a), to: ymd(new Date(a.getFullYear(), a.getMonth(), cut)), label: (a.getMonth() + 1) + "월" + (p.label === "이번 달" ? " 같은 기간" : "") }; }
    if (p.kind === "week") { return { f: ymd(addDays(f, -7)), to: ymd(addDays(p.label === "이번 주" ? t : to, -7)), label: p.label === "이번 주" ? "지난주 같은 기간" : "그 전주" }; }
    if (p.kind === "day") { return { f: ymd(addDays(f, -1)), to: ymd(addDays(to, -1)), label: "그 전날" }; }
    if (p.kind === "year") { return { f: (f.getFullYear() - 1) + p.f.slice(4), to: (to.getFullYear() - 1) + p.to.slice(4), label: "작년 같은 기간" }; }
    var n = Math.round((to - f) / 86400000) + 1; return { f: ymd(addDays(f, -n)), to: ymd(addDays(f, -1)), label: "그 전 " + n + "일" };
  }
  function inP(r, p) { return r.d >= p.f && r.d <= p.to; }
  function stats(p) {
    var out = 0, inc = 0, by = {}, inBy = {}, n = 0, list = [];
    X.rows().forEach(function (r) { if (!inP(r, p)) { return; } list.push(r); if (r.t === "in") { inc += r.a; inBy[r.c] = (inBy[r.c] || 0) + r.a; } else { out += r.a; by[r.c] = (by[r.c] || 0) + r.a; n++; } });
    var fx = window.HBMORE && window.HBMORE.fixedSet ? window.HBMORE.fixedSet() : {}, fo = 0, lby = {};   // 생활비(live) = 고정지출로 낸 기록을 뺀 지출
    list.forEach(function (r) { if (r.t === "in") { return; } if (fx[r.id]) { fo += r.a; } else { lby[r.c] = (lby[r.c] || 0) + r.a; } });
    return { out: out, inc: inc, by: by, inBy: inBy, n: n, list: list, fo: fo, live: out - fo, lby: lby };
  }
  function topCats(by, k) { return Object.keys(by).sort(function (a, b) { return by[b] - by[a]; }).slice(0, k || 3); }
  function daysElapsed(p) { var t = ymd(now()), e = p.to < t ? p.to : t, f = parseD(p.f); if (p.f === "0000-01-01") { var first = X.rows().reduce(function (m2, r) { return !m2 || r.d < m2 ? r.d : m2; }, ""); if (!first) { return 1; } f = parseD(first); } return Math.max(1, Math.round((parseD(e) - f) / 86400000) + 1); }

  // 질문 속 분류·항목 이름
  var CATWORDS = { food: /식비|밥값|먹는\s*데|먹은|외식|배달/, cafe: /카페|커피|간식/, mart: /마트|생활비|생필품|생활용품|장보기/, house: /주거|관리비|월세|공과금|집세/, phone: /통신|휴대폰|핸드폰|폰/, trans: /교통|차량|택시|주유|기름/, shop: /쇼핑|옷|미용/, health: /의료|병원|약|건강|운동/, fun: /문화|여가|취미|구독|영화|여행/, edu: /교육|학원|공부/, gift: /경조사|선물|축의금|용돈\s*드/, etc: /기타/ };
  var QSTOP = /이번\s*달|이번달|지난\s*달|저번\s*달|지난달|이번\s*주|지난주|저번\s*주|오늘|어제|올해|작년|최근|\d+\s*월|\d+\s*일|얼마|몇\s*번|몇번|몇|어디|뭐|무엇|썼|쓴|사용|지출|수입|나갔|들어|해\s*줘|알려|보여|정리|요약|분석|총|전체|합계|다|에서|에|은|는|이|가|을|를|나|좀|요|야|어|니|냐|까|제일|가장|많이|적게|비교|평균|예상|남았|남은|예산|하루|돈|원|번|갔|마셨|먹었|샀|결제|했|정도|대충|대략|지금까지|모두/g;
  function memoTerm(q) {
    var rest = q.replace(/[?!.,~]/g, " ").replace(QSTOP, " ").split(/\s+/).filter(function (w) { return w.length >= 2; });
    for (var i = 0; i < rest.length; i++) {
      var w = rest[i].replace(/(에서|에게|한테|으로|이랑|하고|은|는|이|가|을|를|에|로|도|랑)$/, "");
      if (w.length < 2) { continue; }
      var hit = X.rows().some(function (r) { return (r.m || "").indexOf(w) > -1; });
      if (hit) { return w; }
    }
    return "";
  }
  function subIn(q) {   // 질문 속 세부 항목 이름(한식·중식·배달·술·주유 등)
    var best = null;
    X.cats.out.forEach(function (c) {
      X.dict.subs(c.k, "out").forEach(function (sn) {
        sn.split(/[·()]/).forEach(function (part) { part = part.trim(); if (part.length >= 2 && q.indexOf(part) > -1 && (!best || part.length > best.len)) { best = { c: c.k, s: sn, len: part.length }; } });
      });
    });
    return best;
  }
  function catIn(q) { var ks = Object.keys(CATWORDS); for (var i = 0; i < ks.length; i++) { if (CATWORDS[ks[i]].test(q)) { return ks[i]; } } return ""; }

  // ---------------------------------------------------------------- 답하기
  function lines(arr) { return arr.filter(Boolean).join("\n"); }
  function noData(p) { return p.label + " 기록이 아직 없어요. 예를 들어 \"어제 마트 3만원, 커피 4500원 썼어\"처럼 적어 주세요."; }
  function fixSplit(s) {   // 고정지출이 섞여 있으면 "(생활비 ○원 · 고정지출 ○원)"
    var fx = window.HBMORE && window.HBMORE.fixedSet ? window.HBMORE.fixedSet() : {}, fo = 0;
    s.list.forEach(function (r) { if (r.t !== "in" && fx[r.id]) { fo += r.a; } });
    return fo ? " (생활비 " + won(s.out - fo) + " · 고정지출 " + won(fo) + ")" : "";
  }
  function budgetLine() {
    var b = X.budget(), t = now(); if (!b) { return ""; }
    var p = bp(0), s = stats(p), fx = window.HBMORE && window.HBMORE.fixedSet ? window.HBMORE.fixedSet() : {}, fo = 0;
    s.list.forEach(function (r) { if (r.t !== "in" && fx[r.id]) { fo += r.a; } });
    var left = b - (s.out - fo), days = Math.round((parseD(p.to) - parseD(ymd(t))) / 864e5) + 1, nm = shortName(p);
    nm += fo ? " 생활비" : "";
    return left >= 0 ? nm + " 예산 " + won(b) + " 중 " + won(left) + " 남았어요. 남은 " + days + "일 동안 하루 " + won(Math.floor(left / days)) + "씩 쓰면 돼요." : nm + " 예산 " + won(b) + "을 " + won(-left) + " 넘었어요.";
  }
  function forecast() {
    var t = now(), p = bp(0), s = stats(p), d = Math.round((parseD(ymd(t)) - parseD(p.f)) / 864e5) + 1, L2 = Math.round((parseD(p.to) - parseD(p.f)) / 864e5) + 1;
    if (!s.live) { return ""; }
    var est = Math.round(s.live / d * L2 / 1000) * 1000;
    return "지금 속도(하루 평균 " + won(Math.round(s.live / d)) + ")면 " + shortName(p) + (s.fo ? " 생활비는" : " 지출은") + " 약 " + won(est) + "이 될 것 같아요." + (X.budget() ? (est > X.budget() ? " 예산보다 약 " + won(est - X.budget()) + " 많아요." : " 예산 안이에요.") : "");
  }
  function catLine(by, tot, k) { return topCats(by, k).map(function (c) { return catEm("out", c) + " " + catName("out", c) + " " + won(by[c]) + " (" + pct(by[c], tot) + "%)"; }).join("\n"); }
  function report(p) {
    var s = stats(p); if (!s.list.length) { return noData(p); }
    var pp = prevPeriod(p), ps = stats(pp), diff = s.out - ps.out, days = daysElapsed(p);
    return lines([
      "📊 " + p.label + " 정리",
      "지출 " + won(s.out) + " · 수입 " + won(s.inc) + (s.inc ? " · 남은 돈 " + (s.inc - s.out >= 0 ? won(s.inc - s.out) : "-" + won(s.out - s.inc)) : ""),
      fixSplit(s) ? "└" + fixSplit(s).replace(/^ \(|\)$/g, " ") : "",
      s.live ? (s.fo ? "생활비 많이 쓴 곳\n" : "많이 쓴 곳\n") + catLine(s.lby, s.live, 3) : "",
      s.live && p.kind !== "day" ? (s.fo ? "생활비 " : "") + "하루 평균 " + won(Math.round(s.live / days)) + " (" + days + "일 기준)" : "",
      ps.out ? pp.label + "보다 " + won(Math.abs(diff)) + (diff >= 0 ? " 더 썼어요." : " 덜 썼어요.") : "",
      p.kind === "bp" && p.off === 0 ? forecast() : "",
      p.kind === "bp" && p.off === 0 ? budgetLine() : ""
    ]);
  }
  function answer(q) {
    var p = period(q), s, c, w, tot;
    if (/^(안녕|하이|hi|hello|반가)/i.test(q)) { return "안녕하세요! 쓴 돈·받은 돈을 문장으로 적거나, 가계부에 대해 물어보세요. \"뭐 할 수 있어?\"라고 하면 예시를 보여 드려요."; }
    if (/고마워|고맙|감사|땡큐|ㄱㅅ/.test(q)) { return "천만에요! 결제하면 바로 적어 두세요. 언제든 \"이번 달 정리해줘\"라고 물어보세요."; }
    if (/누구|정체|AI야|사람이야|로봇/.test(q)) { return "이 가계부 안에서 문장을 읽고 기록과 계산을 도와 드리는 도우미예요. 적은 내용은 이 기기 안에서만 처리하고 어디로도 보내지 않아요."; }
    if (/뭐\s*할\s*수|무엇을\s*할|뭘\s*할|사용법|어떻게\s*써|어떻게\s*사용|도움말|도와줘|기능|예시|명령/.test(q)) { return { help: 1 }; }
    if (/(마지막|방금|최근|아까)\s*(?:에\s*)?(?:적은|기록한|넣은|입력한)?\s*(?:기록|거|것|항목|내역)?\s*.*(지워|삭제|취소|없애|빼)/.test(q)) {
      var lr = X.lastRow(); if (!lr) { return "지울 기록이 없어요."; }
      X.remove(lr.id); return "마지막 기록(" + catName(lr.t, lr.c) + (lr.m ? " " + lr.m : "") + " " + won(lr.a) + ")을 지웠어요. 아래 '되돌리기'로 되살릴 수 있어요.";
    }
    if (/예산|월급날|시작일/.test(q) && /(으로|로)?\s*(해|설정|바꿔|변경|정해|잡아|맞춰|올려|내려|늘려|줄여)/.test(q)) {
      var am = scanAmounts(q), per = null, pm;
      if (/매주|주간|일주일|한\s*주|주\s*단위/.test(q)) { per = { type: "week", start: 1 }; }
      else if ((pm = q.match(/(\d{1,2})\s*일\s*(?:부터|시작|기준|로|으로|에)|월급날\D{0,6}(\d{1,2})\s*일|(말일)/))) { per = { type: "month", start: pm[3] ? 31 : Math.min(Math.max(+(pm[1] || pm[2]), 1), 31) }; }
      else if (/매달|한\s*달|월간|월\s*단위/.test(q)) { per = { type: "month", start: X.periodCfg().type === "month" ? X.periodCfg().start : 1 }; }
      if (!am.length && !per) { return "예산 금액이나 기간을 같이 적어 주세요. 예: \"예산 150만원으로 해줘\", \"예산 기간 매달 25일부터로 해줘\", \"매주 예산 30만원으로 해줘\""; }
      X.setBudget(am.length ? am[0].a : null, per);
      var c2 = X.periodCfg(), desc = c2.type === "week" ? "매주(월요일부터 7일)" : c2.type === "custom" ? "직접 정한 기간" : c2.start === 1 ? "매달 1일부터" : c2.start >= 29 ? "매달 말일부터" : "매달 " + c2.start + "일부터";
      return lines([(am.length ? "예산을 " + won(am[0].a) + "으로, " : "") + "예산 기간을 " + desc + "로 정했어요. (" + X.periodLabel(X.period(0)) + ")", X.budget() ? budgetLine() : "예산 금액도 정해 주세요. 예: \"예산 150만원으로 해줘\""]);
    }
    if (/예산\s*(?:없애|지워|삭제|빼)/.test(q)) { X.setBudget(0); return "예산을 지웠어요."; }
    s = stats(p);
    if (/정리|요약|분석|리포트|보고서|결산|한눈에|어땠|어때|상황|현황/.test(q)) { return report(p); }
    if (/비교|대비|보다|늘었|줄었|차이|변화/.test(q)) {
      if (/(지난|저번)\s*(달|주|기간)|전달|전월|전주/.test(q) && !/(전전|그\s*전)/.test(q)) { p = /주/.test(q) ? period("이번 주") : bp(0); s = stats(p); }   // '지난달이랑 비교' = 이번 달 vs 지난달
      var pp = prevPeriod(p), ps = stats(pp); if (!s.list.length && !ps.list.length) { return noData(p); }
      var d = s.out - ps.out, ch = [];
      var keys = {}; Object.keys(s.by).concat(Object.keys(ps.by)).forEach(function (k) { keys[k] = 1; });
      Object.keys(keys).map(function (k) { return [k, (s.by[k] || 0) - (ps.by[k] || 0)]; }).sort(function (a, b) { return Math.abs(b[1]) - Math.abs(a[1]); }).slice(0, 3).forEach(function (x) { if (x[1]) { ch.push(catEm("out", x[0]) + " " + catName("out", x[0]) + " " + (x[1] > 0 ? "+" : "-") + won(Math.abs(x[1]))); } });
      return lines([p.label + " 지출 " + won(s.out) + " · " + pp.label + " " + won(ps.out), d ? won(Math.abs(d)) + (d > 0 ? " 더 썼어요" : " 덜 썼어요") + (ps.out ? " (" + (d > 0 ? "+" : "-") + pct(Math.abs(d), ps.out) + "%)." : ".") : "똑같이 썼어요.", ch.length ? "많이 달라진 곳\n" + ch.join("\n") : ""]);
    }
    if (/저축|모았|모은|남는\s*돈|남은\s*돈\s*(?:은|이)?\s*(?:수입|얼마)|순수익|흑자|적자|수입에서|저축률|플러스|마이너스/.test(q)) {
      if (!s.inc && !s.out) { return noData(p); }
      var net = s.inc - s.out;
      return lines([p.label + " 수입 " + won(s.inc) + " − 지출 " + won(s.out) + " = " + (net >= 0 ? won(net) + " 남았어요." : won(-net) + " 모자라요."), s.inc ? "저축률(수입 중 남은 돈) " + pct(Math.max(net, 0), s.inc) + "%예요." + (net > 0 && pct(net, s.inc) >= 20 ? " 잘하고 있어요!" : "") : "수입 기록이 없어서 저축률은 계산할 수 없어요. \"월급 300만원 들어왔어\"처럼 적어 주세요."]);
    }
    if (/아끼|아낄|절약|줄이|줄일|팁|조언|추천|어떻게\s*하면|방법|개선|문제/.test(q)) { return tips(); }
    if (/구독/.test(q)) {
      var subs = {}, re = /넷플릭스|유튜브|티빙|웨이브|쿠팡플레이|디즈니|왓챠|멜론|스포티파이|지니|구독|클라우드|ChatGPT|GPT/;
      X.rows().forEach(function (r) { if (r.t !== "in" && re.test(r.m || "") && inP(r, p)) { subs[r.m] = (subs[r.m] || 0) + r.a; } });
      var ks = Object.keys(subs); if (!ks.length) { return p.label + " 구독 기록이 없어요. 넷플릭스·유튜브처럼 메모에 이름을 적으면 모아 드려요."; }
      tot = ks.reduce(function (a, k) { return a + subs[k]; }, 0);
      return lines([p.label + " 구독료 " + won(tot), ks.map(function (k) { return "· " + k + " " + won(subs[k]); }).join("\n"), "1년이면 약 " + won(tot * (p.kind === "month" ? 12 : 1)) + "이에요. 안 쓰는 구독은 정리해 보세요."]);
    }
    if (/남았|남은|예산|써도|더\s*쓸|쓸\s*수|초과|넘었|넘을|하루에\s*얼마|하루\s*얼마/.test(q) && !/평균/.test(q)) {
      if (!X.budget()) { var b0 = bp(0), ss = stats(b0); return "아직 예산을 정하지 않았어요. \"예산 150만원으로 해줘\"라고 해 보세요." + (ss.out ? "\n" + b0.label + " 지금까지 " + won(ss.out) + " 썼어요." + fixSplit(ss) : ""); }
      return lines([budgetLine(), forecast()]);
    }
    if (/예상|이대로|이\s*속도|말까지|월말|얼마\s*쓸|쓸\s*것\s*같/.test(q)) { return forecast() || "이번 기간 지출 기록이 아직 없어요."; }
    if (/평균/.test(q)) {
      if (!s.out) { return noData(p); }
      var dd = daysElapsed(p);
      return lines([p.label + " 하루 평균 지출 " + won(Math.round(s.out / dd)) + " (" + dd + "일, 총 " + won(s.out) + ")", p.kind === "year" || p.kind === "all" ? "한 달 평균 약 " + won(Math.round(s.out / dd * 30.4)) + "이에요." : "", "한 번에 평균 " + won(Math.round(s.out / Math.max(1, s.n))) + "씩 썼어요."]);
    }
    if (/제일\s*(?:비싼|큰)|가장\s*(?:비싼|큰)|큰\s*지출|큰돈|큰\s*돈|비싼/.test(q)) {
      var big = s.list.filter(function (r) { return r.t !== "in"; }).sort(function (a, b) { return b.a - a.a; }).slice(0, 5);
      if (!big.length) { return noData(p); }
      return p.label + " 큰 지출\n" + big.map(function (r, i) { return (i + 1) + ". " + r.d.slice(5).replace("-", "/") + " " + catEm(r.t, r.c) + " " + (r.m || catName(r.t, r.c)) + " " + won(r.a); }).join("\n");
    }
    var sq = subIn(q);
    if (sq) {
      var sh = s.list.filter(function (r) { if (r.t === "in" || r.c !== sq.c) { return false; } var g = X.dict.match(r.m, "out", r.c); return g && g.s === sq.s; });
      if (sh.length) {
        var ssum = sh.reduce(function (a, r) { return a + r.a; }, 0);
        return lines([p.label + " " + catEm("out", sq.c) + " " + sq.s + " " + won(ssum) + " (" + sh.length + "번" + (s.out ? ", 지출의 " + pct(ssum, s.out) + "%" : "") + ")", "최근: " + sh.slice().sort(function (a, b) { return a.d < b.d ? 1 : -1; }).slice(0, 3).map(function (r) { return r.d.slice(5).replace("-", "/") + " " + (r.m || "") + " " + won(r.a); }).join(", ")]);
      }
    }
    w = memoTerm(q); c = catIn(q);
    if (sq && !w && !(c && c !== sq.c)) { return p.label + " " + catEm("out", sq.c) + " " + sq.s + " 기록이 없어요. 메모에 음식·가게 이름을 적으면 세부 항목으로 모아 드려요."; }
    if (w) {
      var hits = s.list.filter(function (r) { return (r.m || "").indexOf(w) > -1; }), sum = hits.reduce(function (a, r) { return a + r.a; }, 0);
      if (!hits.length) { return p.label + "에는 '" + w + "' 기록이 없어요."; }
      var inHits = hits.every(function (r) { return r.t === "in"; });
      return lines([p.label + " '" + w + "' " + hits.length + "번, " + (inHits ? "받은 돈 " : "") + won(sum), hits.length > 1 ? "한 번에 평균 " + won(Math.round(sum / hits.length)) : "", "최근: " + hits.slice().sort(function (a, b) { return a.d < b.d ? 1 : -1; }).slice(0, 3).map(function (r) { return r.d.slice(5).replace("-", "/") + " " + won(r.a); }).join(", ")]);
    }
    if (/수입|월급|벌었|들어온|들어왔|받은\s*돈/.test(q)) {
      if (!s.inc) { return p.label + " 수입 기록이 없어요. \"월급 300만원 들어왔어\"처럼 적어 주세요."; }
      return lines([p.label + " 수입 " + won(s.inc), topCats(s.inBy, 5).map(function (k) { return catEm("in", k) + " " + catName("in", k) + " " + won(s.inBy[k]); }).join("\n")]);
    }
    if (c) {
      var v = s.by[c] || 0, cnt = s.list.filter(function (r) { return r.t !== "in" && r.c === c; }).length;
      if (!v) { return p.label + " " + catName("out", c) + " 기록이 없어요."; }
      return lines([p.label + " " + catEm("out", c) + " " + catName("out", c) + " " + won(v) + " (" + cnt + "번, 지출의 " + pct(v, s.out) + "%)", (function () { var pp2 = prevPeriod(p), pv = stats(pp2).by[c] || 0; return pv ? pp2.label + "보다 " + won(Math.abs(v - pv)) + (v >= pv ? " 더 썼어요." : " 덜 썼어요.") : ""; })()]);
    }
    if (/어디|뭐에|무엇에|어느|순위|많이\s*쓴|제일|가장|비중|top|TOP/.test(q)) {
      if (!s.out) { return noData(p); }
      return p.label + " 많이 쓴 곳\n" + catLine(s.by, s.out, 5);
    }
    if (/뭐\s*썼|뭐\s*샀|내역|목록|기록\s*보여|기록\s*알려|무엇을\s*샀|뭘\s*샀|뭘\s*썼|어떤\s*거/.test(q)) {
      if (!s.list.length) { return noData(p); }
      var li = s.list.slice().sort(function (a, b) { return a.d < b.d ? 1 : a.d > b.d ? -1 : (a.id < b.id ? 1 : -1); });
      return p.label + " 기록 " + li.length + "건\n" + li.slice(0, 12).map(function (r) { return r.d.slice(5).replace("-", "/") + " " + catEm(r.t, r.c) + " " + (r.m || catName(r.t, r.c)) + " " + (r.t === "in" ? "+" : "-") + won(r.a); }).join("\n") + (li.length > 12 ? "\n… 외 " + (li.length - 12) + "건은 아래 기록에서 보세요." : "");
    }
    if (/얼마|썼|지출|쓴\s*돈|총|합계|나갔/.test(q)) {
      if (!s.list.length) { return noData(p); }
      return lines([p.label + " 지출 " + won(s.out) + " (" + s.n + "건)" + (s.inc ? " · 수입 " + won(s.inc) : ""), s.out ? "많이 쓴 곳: " + topCats(s.by, 2).map(function (k) { return catName("out", k) + " " + won(s.by[k]); }).join(", ") : "", p.kind === "bp" && p.off === 0 ? budgetLine() : ""]);
    }
    return null;
  }
  function tips() {
    var p = bp(0), s = stats(p), out = [];
    if (s.n < 3) { return "기록이 조금 더 쌓이면 어디서 아낄 수 있는지 찾아 드릴게요. 우선 결제할 때마다 바로 적어 보세요."; }
    var cafeN = s.list.filter(function (r) { return r.t !== "in" && r.c === "cafe"; }).length;
    if (cafeN >= 5) { var avg = Math.round((s.by.cafe || 0) / cafeN); out.push("☕ 카페·간식에 " + cafeN + "번, " + won(s.by.cafe) + " 썼어요. 일주일에 2번만 줄여도 한 달 약 " + won(avg * 8) + " 아껴요."); }
    var deliv = s.list.filter(function (r) { return r.t !== "in" && /배달|배민|요기요|쿠팡이츠/.test(r.m || ""); });
    if (deliv.length >= 3) { var ds = deliv.reduce(function (a, r) { return a + r.a; }, 0); out.push("🛵 배달을 " + deliv.length + "번(" + won(ds) + ") 시켰어요. 배달비와 최소 주문 금액을 생각하면 집밥이 훨씬 싸요. 냉장고에 있는 재료로 만들 요리는 이 사이트 첫 화면에서 찾아보세요."); }
    if ((s.by.food || 0) > s.out * 0.35) { out.push("🍚 식비가 지출의 " + pct(s.by.food, s.out) + "%예요. 일주일 식단을 미리 짜고 장을 한 번에 보면 충동 구매가 줄어요."); }
    var sub = s.list.filter(function (r) { return r.t !== "in" && /넷플릭스|유튜브|티빙|웨이브|쿠팡플레이|디즈니|왓챠|멜론|스포티파이|구독/.test(r.m || ""); });
    if (sub.length >= 2) { out.push("📺 구독 " + sub.length + "개(" + won(sub.reduce(function (a, r) { return a + r.a; }, 0)) + ")가 있어요. 한 달 동안 안 본 구독은 해지해 보세요."); }
    if ((s.by.shop || 0) > s.out * 0.2) { out.push("👕 쇼핑·미용이 지출의 " + pct(s.by.shop, s.out) + "%예요. 사고 싶은 건 장바구니에 넣고 사흘 뒤에 다시 보세요."); }
    if ((s.by.trans || 0) > s.out * 0.2) { out.push("🚗 교통비가 " + pct(s.by.trans, s.out) + "%예요. 택시가 많다면 K-패스 같은 대중교통 환급 제도를 확인해 보세요."); }
    var top = topCats(s.by, 1)[0];
    if (!out.length && top) { out.push(catEm("out", top) + " 가장 많이 쓴 곳은 " + catName("out", top) + "(" + won(s.by[top]) + ", " + pct(s.by[top], s.out) + "%)예요. 여기서 10%만 줄여도 " + won(Math.round(s.by[top] * 0.1)) + " 아낄 수 있어요."); }
    var f = forecast(); if (f) { out.push("📈 " + f); }
    if (!X.budget()) { out.push("💡 한 달 예산을 정하면 하루에 쓸 돈을 알려 드려요. \"예산 150만원으로 해줘\"라고 해 보세요."); }
    return p.label + " 기록을 보고 찾은 것\n" + out.join("\n");
  }

  // ---------------------------------------------------------------- 대화 화면
  var chat = $("hb-chat"), input = $("hb-q");
  var SUGG = ["어제 마트 3만2천원, 커피 4500원 썼어", "이번 달 정리해줘", "식비 얼마 썼어?", "얼마 남았어?", "지난달이랑 비교해줘", "어떻게 아낄 수 있어?", "뭐 할 수 있어?"];
  var HELP = [
    ["✍️ 적기", ["어제 마트 3만 2천원, 택시 만원 썼어", "월급 320만원 들어왔고 관리비 18만, 통신비 6만5천 냈어", "지난주 금요일 회식 오만원", "15일 병원 삼만 원, 약국 8천원"]],
    ["🔎 얼마 썼는지", ["오늘 얼마 썼어?", "이번 주 지출 알려줘", "11월에 얼마 썼어?", "올해 총 지출은?"]],
    ["📂 분류·항목별", ["식비 얼마야?", "커피 몇 번 마셨어?", "어디에 제일 많이 썼어?", "제일 큰 지출 뭐야?"]],
    ["💰 예산·저축", ["얼마 남았어?", "하루에 얼마 써도 돼?", "이번 달 얼마 모았어?", "이대로면 이번 달 얼마 쓸까?"]],
    ["📊 정리·비교", ["이번 달 정리해줘", "지난달이랑 비교해줘", "하루 평균 얼마 써?", "구독료 얼마야?"]],
    ["🧾 고정지출·자산", ["관리비 매달 25일 18만 고정지출 등록", "관리비 냈어", "아직 안 낸 거 뭐야?", "통장 잔액 320만", "순자산 얼마야?"]],
    ["⚙️ 명령", ["예산 150만원으로 해줘", "방금 기록 지워줘", "어떻게 아낄 수 있어?"]]
  ];
  function scrollEnd() { chat.scrollTop = chat.scrollHeight; }
  function bubble(who, text) {
    var b = el("div", "hb-msg " + who); if (text != null) { b.textContent = text; }
    chat.appendChild(b);
    while (chat.children.length > 40) { chat.removeChild(chat.firstChild); }
    scrollEnd(); return b;
  }
  function chipRow(list, box) {
    var row = el("div", "hb-sugg");
    list.forEach(function (t) { var b = el("button", "hb-schip", t); b.type = "button"; b.addEventListener("click", function () { send(t); }); row.appendChild(b); });
    (box || chat).appendChild(row); scrollEnd(); return row;
  }
  function showHelp() {
    var b = bubble("bot", "이렇게 말해 보세요. 누르면 바로 해 볼 수 있어요.");
    HELP.forEach(function (g) { b.appendChild(el("b", "hb-hg", g[0])); chipRow(g[1], b); });
  }
  function catSelect(it) {
    var s = el("select", "hb-psel"); s.setAttribute("aria-label", "분류");
    [["out", "지출"], ["in", "수입"]].forEach(function (g) {
      var og = document.createElement("optgroup"); og.label = g[1];
      X.cats[g[0]].forEach(function (c) { var o = el("option", "", c.e + " " + c.n); o.value = g[0] + "|" + c.k; if (it.t === g[0] && it.c === c.k) { o.selected = true; } og.appendChild(o); });
      s.appendChild(og);
    });
    return s;
  }
  function memoKey(m) { var w = (m || "").split(/\s+/).filter(function (x) { return x.length >= 2; }); return w.length ? w[w.length - 1] : ""; }
  function preview(items) {
    var b = bubble("bot"), box = el("div", "hb-prev");
    b.appendChild(el("p", "hb-pt", items.length + "건으로 정리했어요. 맞는지 보고 기록하세요. 틀린 곳은 바로 고칠 수 있어요."));
    var rows = X.rows();
    function sum() {
      var o = 0, i = 0; items.forEach(function (x) { if (!x.off) { if (x.t === "in") { i += x.a; } else { o += x.a; } } });
      tot.textContent = "지출 " + won(o) + (i ? " · 수입 " + won(i) : "");
      var n = items.filter(function (x) { return !x.off; }).length; go.textContent = n + "건 기록하기"; go.disabled = !n;
    }
    items.forEach(function (it) {
      var r = el("div", "hb-pitem"), top = el("div", "hb-prow"), bot = el("div", "hb-prow");
      var d = el("input", "hb-pdate"); d.type = "date"; d.value = it.d; d.setAttribute("aria-label", "날짜");
      d.addEventListener("change", function () { if (/^\d{4}-\d{2}-\d{2}$/.test(d.value)) { it.d = d.value; } });
      var sel = catSelect(it);
      sel.addEventListener("change", function () {
        var v = sel.value.split("|"); it.t = v[0]; it.c = v[1]; amt.classList.toggle("in", it.t === "in"); sum();
        var k = memoKey(it.m); if (k) { X.learned()[k] = it.t + "|" + it.c; X.save(); }   // 고친 분류는 기억해 다음부터 그렇게 넣는다
      });
      var x = el("button", "hb-px", "✕"); x.type = "button"; x.setAttribute("aria-label", "이 항목 빼기");
      x.addEventListener("click", function () { it.off = !it.off; r.classList.toggle("off", it.off); x.textContent = it.off ? "↺" : "✕"; sum(); });
      var memo = el("input", "hb-pmemo"); memo.value = it.m; memo.placeholder = "메모"; memo.maxLength = 40; memo.setAttribute("aria-label", "메모");
      memo.addEventListener("input", function () { it.m = memo.value; });
      var amt = el("input", "hb-pamt" + (it.t === "in" ? " in" : "")); amt.inputMode = "numeric"; amt.value = fmt(it.a); amt.setAttribute("aria-label", "금액");
      amt.addEventListener("input", function () { var n = +(amt.value.replace(/[^0-9]/g, "") || 0); it.a = n; amt.value = n ? fmt(n) : ""; sum(); });
      top.appendChild(d); top.appendChild(sel); top.appendChild(x);
      bot.appendChild(memo); bot.appendChild(amt); bot.appendChild(el("span", "hb-pwon", "원"));
      r.appendChild(top); r.appendChild(bot);
      if (rows.some(function (o) { return o.d === it.d && o.a === it.a && o.t === it.t; })) { r.appendChild(el("p", "hb-pdup", "⚠️ 같은 날 같은 금액 기록이 이미 있어요. 중복이면 ✕로 빼세요.")); }
      box.appendChild(r);
    });
    var foot = el("div", "hb-pfoot"), tot = el("span", "hb-ptot"), go = el("button", "btn small", ""), no = el("button", "btn ghost small", "취소");
    go.type = "button"; no.type = "button";
    foot.appendChild(tot); foot.appendChild(no); foot.appendChild(go); box.appendChild(foot); b.appendChild(box);
    sum();
    no.addEventListener("click", function () { box.remove(); b.appendChild(el("p", "hb-pt", "기록하지 않았어요.")); });
    go.addEventListener("click", function () {
      var list = items.filter(function (x) { return !x.off && x.a > 0; });
      if (!list.length) { return; }
      var ids = X.add(list);
      if (!ids.length) { b.appendChild(el("p", "hb-pdup", "저장하지 못했어요. 사생활 보호 모드라면 일반 모드로 열어 주세요.")); return; }
      box.remove();
      var o = list.filter(function (x) { return x.t !== "in"; }).reduce(function (a, x2) { return a + x2.a; }, 0);
      var done = bubble("bot", lines([list.length + "건 기록했어요." + (o ? " (지출 " + won(o) + ")" : ""), budgetLine()]));
      var u = el("button", "hb-link", "되돌리기"); u.type = "button";
      u.addEventListener("click", function () { X.removeIds(ids); u.remove(); done.appendChild(el("span", "hb-pt", " → 되돌렸어요.")); });
      done.appendChild(el("br")); done.appendChild(u);
    });
    scrollEnd();
  }
  function send(text) {
    text = (text || "").trim(); if (!text) { input.focus(); return; }
    greet();
    bubble("me", text); input.value = ""; autoGrow();
    var q = text, items = [];
    var more = window.HBMORE && window.HBMORE.chat(q);   // 매달 내는 돈 체크·잔액 적기·자산 질문(ledger_more.js)
    if (more) { bubble("bot", more); return; }
    var cmdBudget = /예산/.test(q) && /(으로|로)?\s*(해|설정|바꿔|변경|정해|잡아|맞춰|올려|내려|늘려|줄여)/.test(q);
    var askOnly = /\?$|얼마(?!\s*원)|몇\s*번|몇번|어디|뭐야|알려|비교|평균|예상|남았|정리해|요약|분석/.test(q) && !/썼어|냈어|들어왔|받았|샀어|결제했/.test(q);
    if (!cmdBudget && !(askOnly && !/\d\s*원|[천만]\s*원/.test(q))) { items = parseEntries(q); }
    if (items.length) { preview(items); return; }
    var a = answer(q);
    if (a && a.help) { showHelp(); return; }
    if (a) { bubble("bot", a); return; }
    bubble("bot", "잘 알아듣지 못했어요. 금액을 넣어 적거나(예: \"택시 12,000원\"), 아래처럼 물어보세요.");
    chipRow(["이번 달 정리해줘", "식비 얼마 썼어?", "얼마 남았어?", "뭐 할 수 있어?"]);
  }
  function autoGrow() { input.style.height = "auto"; input.style.height = Math.min(260, input.scrollHeight + 2) + "px"; }

  // 입력 방식(직접 입력 / 말로 하기) 바꾸기 — 마지막에 쓴 방식을 기억한다
  var modes = $("hb-modes"), started = false;
  function setMode(m) {
    Array.prototype.forEach.call(modes.querySelectorAll("button"), function (b) { var on = b.getAttribute("data-m") === m; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on ? "true" : "false"); });
    $("hb-mform").hidden = m !== "chat" ? false : true; $("hb-mchat").hidden = m !== "chat";
    if (m === "chat") { greet(); }
  }
  function greet() {
    if (started) { return; }
    started = true;
    bubble("bot", "무엇이든 적거나 물어보세요. 쓴 돈·받은 돈을 문장으로 적으면 정리해서 기록하고, 기록을 보고 질문에 답해 드려요.");
    chipRow(SUGG);
  }
  Array.prototype.forEach.call(modes.querySelectorAll("button"), function (b) {
    b.addEventListener("click", function () { var m = b.getAttribute("data-m"); X.mode(m); setMode(m); if (m === "chat") { input.focus(); } });
  });
  $("hb-qgo").addEventListener("click", function () { send(input.value); });
  input.addEventListener("keydown", function (e) { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(input.value); } });
  input.addEventListener("input", autoGrow);
  modes.hidden = false;
  setMode(X.mode() === "form" ? "form" : "chat");

  window.HBAI = { parseEntries: parseEntries, answer: answer, scanAmounts: scanAmounts, send: send, show: setMode };   // 점검용
})();
