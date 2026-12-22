(function () {
  // 가계부 아래 탭 3개: 수입 정리 · 매달 내는 돈(납부 체크) · 자산 기록. ledger.js 의 기록(HBX)을 함께 쓰고, 이 기기에만 저장한다.
  // 저장 위치(같은 fridge_ledger 안): db.fixed = 매달 내는/받는 돈 [{id,t,n,a,day,c,rec,paid:{"YYYY-MM": 기록id|"1"},pa:{"YYYY-MM":금액}}]
  //                                  db.assets = {snaps:[{d, items:[{n,k,a}]}]}   (잔액을 적은 날마다 한 줄)
  var H = window.HB, X = window.HBX;
  var box = document.getElementById("hb-more");
  if (!H || !X || !box) { return; }
  if (H.loc !== "ko-KR") { box.hidden = true; return; }   // 지금은 한국어 화면에서만
  box.hidden = false;
  var db = X.db();
  if (!Array.isArray(db.fixed)) { db.fixed = []; }
  if (!db.assets || !Array.isArray(db.assets.snaps)) { db.assets = { snaps: [] }; }
  var OUT = X.cats.out, IN = X.cats["in"];
  var KINDS = [["bank", "🏦", "통장"], ["save", "💰", "적금·예금"], ["invest", "📈", "투자·연금"], ["cash", "💵", "현금"], ["house", "🏠", "보증금·부동산"], ["debt", "🧾", "갚을 돈(카드·대출)"]];
  var tab = "all", bOff = 0, payOpen = "", formOpen = "", editAsset = false;

  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) { e.className = cls; } if (text != null) { e.textContent = text; } return e; }
  function btn(cls, text, fn) { var b = el("button", cls, text); b.type = "button"; b.addEventListener("click", fn); return b; }
  function num(s) { return +(String(s || "").replace(/[^0-9]/g, "") || 0); }
  function fmt(n) { return X.fmt(n); }
  function man(n) {   // 화면에 짧게: 312만, 1,500만, 4.5만, 8,000원
    var a = Math.abs(n), s;
    if (a >= 100000000) { s = (Math.round(a / 1e7) / 10) + "억"; }
    else if (a >= 10000) { s = (a >= 100000 ? fmt(Math.round(a / 10000)) : (Math.round(a / 1000) / 10)) + "만"; }
    else { s = fmt(a) + "원"; }
    return (n < 0 ? "−" : "") + s;
  }
  function amtInput(v, ph) {
    var i = el("input", "hm-amt"); i.inputMode = "numeric"; i.autocomplete = "off"; i.placeholder = ph || "0";
    i.value = v ? fmt(v) : "";
    i.addEventListener("input", function () { var n = num(i.value); i.value = n ? fmt(n) : ""; });
    return i;
  }
  function save() { X.save(); }
  function newId() { return Date.now().toString(36) + Math.random().toString(36).slice(2, 6); }
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function todayD() { var t = new Date(); return new Date(t.getFullYear(), t.getMonth(), t.getDate()); }
  function ymOf(o) { var t = todayD(), d = new Date(t.getFullYear(), t.getMonth() + o, 1); return d.getFullYear() + "-" + pad(d.getMonth() + 1); }
  function dueDate(f, ym) { var y = +ym.slice(0, 4), m = +ym.slice(5, 7) - 1, last = new Date(y, m + 1, 0).getDate(); return new Date(y, m, Math.min(f.day || 1, last)); }
  function dayLabel(f) { return f.day >= 31 ? "매달 말일" : "매달 " + f.day + "일"; }
  function catName(t, k) { var L2 = t === "in" ? IN : OUT; for (var i = 0; i < L2.length; i++) { if (L2[i].k === k) { return L2[i].e + " " + L2[i].n; } } return ""; }
  function sum(rows, t) { var s = 0; rows.forEach(function (r) { if ((r.t === "in") === (t === "in")) { s += r.a; } }); return s; }
  function rowsIn(p) { return X.rows().filter(function (r) { return r.d >= p.f && r.d <= p.to; }); }
  function pShort(p) { var a = X.parseD(p.f); return p.plain ? (a.getMonth() + 1) + "월" : (a.getMonth() + 1) + "/" + a.getDate(); }   // 월급날 기준 기간은 시작 날짜로
  function isPaid(f, ym) {   // 냈다고 적은 기록을 나중에 지웠으면 '안 냄'으로 돌아간다
    var v = f.paid && f.paid[ym];
    if (!v) { return false; }
    return v === "1" || X.rows().some(function (r) { return r.id === v; });
  }
  function josa(w, a, b) { var c = w.charCodeAt(w.length - 1); return (c >= 0xAC00 && c <= 0xD7A3 && (c - 0xAC00) % 28) ? a : b; }   // 받침 있으면 a(은), 없으면 b(는)
  function key(s) { return String(s || "").replace(/\s+/g, ""); }
  // 기록이 들어올 때(말로 하기 등) 메모가 등록한 이름과 같으면 그 달 '냈어요/받았어요'로 자동 체크한다
  var marking = false, add0 = X.add;
  X.add = function (list) {
    var ids = add0.apply(X, arguments);
    if (marking || !ids || !ids.length) { return ids; }
    var changed = false;
    list.forEach(function (x, i) {
      var m = key(x.m); if (m.length < 2) { return; }
      var ym = String(x.d).slice(0, 7);
      db.fixed.forEach(function (f) {
        var n = key(f.n);
        if ((f.t || "out") !== x.t || isPaid(f, ym) || !(m.indexOf(n) > -1 || n.indexOf(m) > -1)) { return; }
        if (!f.paid) { f.paid = {}; } if (!f.pa) { f.pa = {}; }
        f.paid[ym] = ids[i]; f.pa[ym] = x.a; changed = true;
      });
    });
    if (changed) { save(); draw(); }
    return ids;
  };

  // ---- 틀 ----
  // 화면 순서(한국어): 입력(말로 하기·직접 입력) → 탭 줄(스크롤해도 위에 붙음) → 탭 내용
  // 탭: 한눈에(예산+요약 카드) · 지출(예산+분류별+기록) · 수입 · 납부 · 자산. 보이기/숨기기는 main[data-tab] 과 CSS 로 한다
  box.textContent = "";
  var main = box.closest("main"), sumSec = main && main.querySelector(".hb-sum"), catSec = document.getElementById("hb-catsec");
  var tabs = el("div", "hm-tabs hb-tabs"); tabs.setAttribute("role", "group"); tabs.setAttribute("aria-label", "가계부 보기");
  var anchor = el("div", "hb-tabanchor");
  [["all", "📋", "한눈에"], ["out", "💸", "지출"], ["in", "💵", "수입"], ["bill", "🧾", "납부"], ["asset", "🏦", "자산"]].forEach(function (x) {
    var b = btn("segb", null, function () {
      tab = x[0]; formOpen = ""; payOpen = ""; editAsset = false; draw();
      var y = anchor.getBoundingClientRect().top + window.scrollY;   // 아래로 내려 와 있었으면 탭 바로 아래부터 보이게
      if (window.scrollY > y) { window.scrollTo(0, y); }
    });
    b.appendChild(el("span", "hb-ti", x[1])); b.appendChild(el("span", "hb-tl", x[2]));
    b.setAttribute("data-k", x[0]); tabs.appendChild(b);
  });
  var panel = el("div", "hm-panel");
  box.appendChild(panel);
  if (main && sumSec && catSec) {
    main.classList.add("tabbed");
    catSec.parentNode.insertBefore(anchor, catSec);
    catSec.parentNode.insertBefore(tabs, catSec);
    catSec.parentNode.insertBefore(sumSec, catSec);   // 예산 카드는 탭 아래(한눈에·지출)로
  }

  function metric(label, val, cls) { var d = el("div", "hm-mc"); d.appendChild(el("small", null, label)); d.appendChild(el("b", cls || null, val)); return d; }
  function h3(t) { return el("h3", "hm-h", t); }
  function note(t) { return el("p", "note", t); }

  // ---- 1. 수입 ----
  function drawIncome() {
    var P = X.cur(), rows = rowsIn(P), inc = sum(rows, "in"), out = sum(rows, "out"), left = inc - out;
    panel.appendChild(el("p", "hm-per", X.periodLabel(P)));
    var g = el("div", "hm-grid3");
    g.appendChild(metric("들어온 돈", man(inc)));
    g.appendChild(metric("나간 돈", man(out)));
    g.appendChild(metric("남은 돈", (left > 0 ? "+" : "") + man(left), left >= 0 ? "hm-pos" : "hm-neg"));
    panel.appendChild(g);
    var prev = sum(rowsIn(X.period(P.off - 1)), "in"), bits = [];
    if (inc > 0) { bits.push("저축률 " + Math.round(left / inc * 100) + "%"); }
    if (inc > 0 && prev > 0 && inc !== prev) { bits.push("지난 기간보다 수입 " + man(Math.abs(inc - prev)) + (inc > prev ? " 많아요" : " 적어요")); }
    if (bits.length) { panel.appendChild(el("p", "hm-sub", bits.join(" · "))); }

    panel.appendChild(h3("어디서 들어왔나"));
    var by = {}, memo = {};
    rows.forEach(function (r) { if (r.t !== "in") { return; } by[r.c] = (by[r.c] || 0) + r.a; if (r.m && catName("in", r.c).indexOf(r.m) < 0) { (memo[r.c] = memo[r.c] || {})[r.m] = 1; } });
    var keys = Object.keys(by).sort(function (a, b) { return by[b] - by[a]; });
    if (!keys.length) { panel.appendChild(note("이 기간에 적은 수입이 없어요. 말로 하기에 \"월급 320만 들어왔어\"처럼 적거나, 직접 입력에서 '수입'을 골라 적어 보세요.")); }
    keys.forEach(function (k) {
      var r = el("div", "hm-row"), l = el("div", "hm-grow");
      var t = el("div", null, catName("in", k) || k), ms = Object.keys(memo[k] || {}).slice(0, 3);
      if (ms.length) { t.appendChild(el("span", "hm-sub", " (" + ms.join("·") + ")")); }
      l.appendChild(t);
      var bar = el("div", "hm-bar"), fill = el("i"); fill.style.width = Math.max(2, Math.round(by[k] / inc * 100)) + "%"; bar.appendChild(fill); l.appendChild(bar);
      r.appendChild(l); r.appendChild(el("b", "hm-amtv", man(by[k]))); panel.appendChild(r);
    });

    panel.appendChild(h3("매달 들어오는 돈"));
    drawFixedList("in");

    panel.appendChild(h3("최근 6기간 수입·지출"));
    var ch = el("div", "hm-chart"), lab = el("div", "hm-chartl"), data = [], mx = 1;
    for (var o = P.off - 5; o <= P.off; o++) { var p = X.period(o), rs = rowsIn(p), a = sum(rs, "in"), b = sum(rs, "out"); data.push([pShort(p), a, b]); mx = Math.max(mx, a, b); }
    data.forEach(function (d) {
      var c = el("div", "hm-col");
      var i1 = el("i", "hm-in"), i2 = el("i", "hm-out");
      i1.style.height = Math.round(d[1] / mx * 100) + "%"; i2.style.height = Math.round(d[2] / mx * 100) + "%";
      i1.title = "수입 " + X.won(d[1]); i2.title = "지출 " + X.won(d[2]);
      c.appendChild(i1); c.appendChild(i2); ch.appendChild(c); lab.appendChild(el("span", null, d[0]));
    });
    panel.appendChild(ch); panel.appendChild(lab);
    panel.appendChild(el("p", "hm-sub", "초록 = 수입, 주황 = 지출 · 기간은 위 예산 기간을 따라요"));
  }

  // ---- 매달 내는 돈 / 들어오는 돈 목록(납부 탭·수입 탭 공용) ----
  function fixedOf(t) { return db.fixed.filter(function (f) { return (f.t || "out") === t; }).sort(function (a, b) { return a.day - b.day; }); }
  function setPaid(f, ym, amount) {
    if (!f.paid) { f.paid = {}; }
    if (!f.pa) { f.pa = {}; }
    f.pa[ym] = amount;
    if (f.rec) {
      var due = dueDate(f, ym), t = todayD(), d = due > t ? t : due;   // 미리 냈으면 오늘, 늦게 적으면 납부일로 기록
      if (ymOf(0) === ym) { d = t; }
      marking = true;
      var ids = X.add([{ d: X.ymd(d), t: f.t || "out", c: f.c, a: amount, m: f.n }]);
      marking = false;
      f.paid[ym] = ids[0] || "1";
    } else { f.paid[ym] = "1"; }
    save(); X.redraw();
  }
  function unPaid(f, ym) {
    var id = f.paid && f.paid[ym];
    if (id && id !== "1") { X.removeIds([id]); }
    delete f.paid[ym]; save(); X.redraw();
  }
  function drawFixedList(t, compact) {
    var ym = t === "in" || compact ? ymOf(0) : ymOf(bOff), list = fixedOf(t), today = todayD();
    var wrap = el("div", "hm-list");
    if (!list.length && compact) {   // 한눈에: 안내 한 줄과 등록 버튼만
      wrap.appendChild(btn("hm-addlink", t === "in" ? "+ 월급처럼 매달 들어오는 돈 등록" : "+ 카드값·관리비처럼 매달 내는 돈 등록", function () { tab = t === "in" ? "in" : "bill"; formOpen = "new:" + t; draw(); var n = document.getElementById("hm-fname"); if (n) { n.focus(); } }));
      panel.appendChild(wrap); return;
    }
    if (!list.length) {
      wrap.appendChild(note(t === "in" ? "월급처럼 매달 들어오는 돈을 적어 두면 들어올 날을 알려 주고, '받았어요'를 누르면 수입으로 기록해요." : "카드값·관리비·통신비처럼 매달 내는 돈을 한 번 적어 두면, 달마다 냈는지 체크하고 덜 낸 돈을 알려 드려요."));
      var sug = el("div", "hm-chips");
      (t === "in" ? [["월급", "salary", 25]] : [["카드값", "etc", 14], ["관리비", "house", 25], ["월세", "house", 1], ["통신비", "phone", 21], ["보험료", "health", 10], ["구독료", "fun", 5]]).forEach(function (s) {
        sug.appendChild(btn("hm-chip", "+ " + s[0], function () { formOpen = "new:" + t; draw(); var f = document.getElementById("hm-fname"); if (f) { f.value = s[0]; f.dispatchEvent(new Event("input")); document.getElementById("hm-fcat").value = s[1]; document.getElementById("hm-fday").value = s[2]; document.getElementById("hm-famt").focus(); } }));
      });
      wrap.appendChild(sug);
    }
    list.forEach(function (f) {
      if (formOpen === "edit:" + f.id) { wrap.appendChild(fixedForm(t, f)); return; }
      var r = el("div", "hm-row"), l = el("div", "hm-grow"), paid = isPaid(f, ym);
      var amt = (f.pa && f.pa[ym]) || f.a;
      l.appendChild(el("div", null, f.n));
      l.appendChild(el("div", "hm-sub", dayLabel(f) + " · " + man(amt) + (f.rec ? "" : (t === "in" ? " · 수입으로 안 셈" : " · 지출로 안 셈"))));
      l.addEventListener("click", function () { if (compact) { tab = t === "in" ? "in" : "bill"; bOff = 0; } formOpen = "edit:" + f.id; payOpen = ""; draw(); });
      l.className = "hm-grow hm-click";
      r.appendChild(l);
      if (!paid) {
        var dd = Math.round((dueDate(f, ym) - today) / 864e5);
        if (ym === ymOf(0) || ym < ymOf(0)) {
          var tag = dd > 7 ? "" : dd > 0 ? dd + "일 남음" : dd === 0 ? "오늘" : (-dd) + "일 지남";
          if (tag) { r.appendChild(el("span", "hm-due" + (dd < 0 ? " late" : ""), tag)); }
        }
      }
      var doneTxt = t === "in" ? "받았어요 ✓" : "냈어요 ✓", todoTxt = t === "in" ? "안 받음" : "안 냄";
      r.appendChild(btn("hm-pay" + (paid ? " done" : ""), paid ? doneTxt : todoTxt, function () {
        if (paid) { unPaid(f, ym); return; }
        payOpen = payOpen === f.id ? "" : f.id; draw();
        var i = document.getElementById("hm-payamt"); if (i) { i.focus(); i.select(); }
      }));
      wrap.appendChild(r);
      if (payOpen === f.id && !paid) {
        var pr = el("div", "hm-payrow"), inp = amtInput(amt);
        inp.id = "hm-payamt"; inp.setAttribute("aria-label", "이번 달 금액");
        pr.appendChild(el("span", "hm-sub", "이번 달 금액"));
        pr.appendChild(inp); pr.appendChild(el("span", "hm-sub", "원"));
        var ok = function () { var a = num(inp.value); if (!a) { inp.focus(); return; } payOpen = ""; setPaid(f, ym, a); };
        inp.addEventListener("keydown", function (e) { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); ok(); } });
        pr.appendChild(btn("btn small", t === "in" ? "받았어요" : "냈어요", ok));
        pr.appendChild(btn("btn ghost small", "취소", function () { payOpen = ""; draw(); }));
        wrap.appendChild(pr);
      }
    });
    if (compact) { panel.appendChild(wrap); return; }
    if (formOpen === "new:" + t) { wrap.appendChild(fixedForm(t, null)); }
    else { wrap.appendChild(btn("hm-addlink", t === "in" ? "+ 매달 들어오는 돈 추가" : "+ 매달 내는 돈 추가", function () { formOpen = "new:" + t; payOpen = ""; draw(); var n = document.getElementById("hm-fname"); if (n) { n.focus(); } })); }
    panel.appendChild(wrap);
  }
  function fixedForm(t, f) {
    var fm = el("form", "hm-form"), cats = t === "in" ? IN : OUT;
    var name = el("input"); name.id = "hm-fname"; name.maxLength = 20; name.placeholder = t === "in" ? "이름 (예: 월급)" : "이름 (예: 관리비, 신한카드 대금)"; name.value = f ? f.n : ""; name.setAttribute("aria-label", "이름");
    var amt = amtInput(f ? f.a : 0, t === "in" ? "3,000,000" : "180,000"); amt.id = "hm-famt"; amt.setAttribute("aria-label", "보통 금액");
    var day = el("select"); day.id = "hm-fday"; day.setAttribute("aria-label", "매달 며칠");
    for (var i = 1; i <= 31; i++) { var o = el("option", null, i === 31 ? "말일" : i + "일"); o.value = i; day.appendChild(o); }
    day.value = f ? f.day : (t === "in" ? 25 : 25);
    var cat = el("select"); cat.id = "hm-fcat"; cat.setAttribute("aria-label", "분류");
    cats.forEach(function (c) { var o = el("option", null, c.e + " " + c.n); o.value = c.k; cat.appendChild(o); });
    cat.value = f ? f.c : (t === "in" ? "salary" : "house");
    var rec = el("input"); rec.type = "checkbox"; rec.id = "hm-frec"; rec.checked = f ? !!f.rec : true;
    var touched = !!f;
    rec.addEventListener("change", function () { touched = true; });
    name.addEventListener("input", function () {   // 카드값은 이미 쓴 돈을 갚는 것이라 지출로 다시 세지 않는 게 기본
      if (t === "out" && !touched) { rec.checked = !/카드|card/i.test(name.value); }
      if (t === "out" && !f) { var m = X.dict.match(name.value, "out", null); if (m && m.c) { cat.value = m.c; } }
    });
    var r1 = el("div", "hm-frow"); r1.appendChild(name);
    var r2 = el("div", "hm-frow"); r2.appendChild(amt); r2.appendChild(el("span", "hm-sub", "원")); r2.appendChild(day);
    var r3 = el("div", "hm-frow"); r3.appendChild(cat);
    var lb = el("label", "hm-check"); lb.appendChild(rec); lb.appendChild(document.createTextNode(t === "in" ? " 받았다고 누르면 수입으로 기록" : " 냈다고 누르면 지출로 기록"));
    var err = el("p", "hb-err"); err.setAttribute("role", "alert");
    fm.appendChild(r1); fm.appendChild(r2); fm.appendChild(r3); fm.appendChild(lb);
    if (t === "out") { fm.appendChild(note("카드값은 카드로 쓴 돈을 이미 지출로 적었다면 끄세요(두 번 세지 않게). 관리비·통신비처럼 따로 적지 않는 돈은 켜 두세요.")); }
    fm.appendChild(err);
    var bs = el("div", "hb-btns");
    var sv = el("button", "btn small", "저장"); sv.type = "submit"; bs.appendChild(sv);
    bs.appendChild(btn("btn ghost small", "닫기", function () { formOpen = ""; draw(); }));
    if (f) {
      bs.appendChild(btn("btn ghost small hm-del", "지우기", function () {
        if (!confirm("'" + f.n + "' 항목을 지울까요? 이미 적힌 지출·수입 기록은 그대로 남아요.")) { return; }
        db.fixed = db.fixed.filter(function (x) { return x.id !== f.id; }); formOpen = ""; save(); draw();
      }));
    }
    fm.appendChild(bs);
    [name, amt].forEach(function (x) { x.addEventListener("input", function () { err.textContent = ""; }); });
    fm.addEventListener("submit", function (e) {
      e.preventDefault();
      var n = name.value.trim(), a = num(amt.value);
      if (!n) { err.textContent = "이름을 적어 주세요."; name.focus(); return; }
      if (!a) { err.textContent = "보통 내는(받는) 금액을 적어 주세요. 달마다 다르면 대략적인 금액이면 돼요."; amt.focus(); return; }
      var x = f || { id: newId(), t: t, paid: {}, pa: {} };
      x.n = n.slice(0, 20); x.a = Math.min(a, 9999999999); x.day = +day.value; x.c = cat.value; x.rec = rec.checked;
      if (!f) { db.fixed.push(x); }
      formOpen = ""; save(); draw();
    });
    return fm;
  }

  // ---- 0. 한눈에: 수입·납부·자산을 한 화면에 짧게(카드마다 '자세히'로 해당 탭) ----
  function card(title, k, fill) {
    var c = el("section", "hm-card"), hd = el("div", "hm-cardh");
    hd.appendChild(el("b", null, title));
    hd.appendChild(btn("hm-detail", "자세히 ›", function () { tabs.querySelector("[data-k=" + k + "]").click(); }));
    c.appendChild(hd);
    var outer = panel; panel = c; fill(); panel = outer;
    panel.appendChild(c);
  }
  function drawOverview() {
    var P = X.cur(), rows = rowsIn(P), inc = sum(rows, "in"), out = sum(rows, "out"), left = inc - out;
    card("💸 지출 · " + X.periodLabel(P), "out", function () {
      var by = {};
      rows.forEach(function (r) { if (r.t !== "in") { by[r.c] = (by[r.c] || 0) + r.a; } });
      var ks = Object.keys(by).sort(function (a, b) { return by[b] - by[a]; });
      if (!ks.length) { panel.appendChild(el("p", "hm-sub", "이 기간에 적은 지출이 없어요. 위에 \"점심 9천원\"처럼 적어 보세요.")); return; }
      panel.appendChild(el("p", "hm-cardsum", "쓴 돈 " + X.won(out)));
      ks.slice(0, 4).forEach(function (k) {
        var r = el("div", "hm-row"), l = el("div", "hm-grow");
        l.appendChild(el("div", null, catName("out", k) || k));
        var bar = el("div", "hm-bar hm-barout"), fill = el("i"); fill.style.width = Math.max(2, Math.round(by[k] / out * 100)) + "%"; bar.appendChild(fill); l.appendChild(bar);
        r.appendChild(l); r.appendChild(el("b", "hm-amtv", man(by[k]) + " · " + Math.round(by[k] / out * 100) + "%")); panel.appendChild(r);
      });
      if (ks.length > 4) { panel.appendChild(el("p", "hm-sub", "그 밖에 " + (ks.length - 4) + "개 분류 · 자세히 누르면 모두 보여요")); }
    });
    card("💵 수입", "in", function () {
      var g = el("div", "hm-grid3");
      g.appendChild(metric("들어온 돈", man(inc)));
      g.appendChild(metric("나간 돈", man(out)));
      g.appendChild(metric("남은 돈", (left > 0 ? "+" : "") + man(left), left >= 0 ? "hm-pos" : "hm-neg"));
      panel.appendChild(g);
      var by = {};
      rows.forEach(function (r) { if (r.t === "in") { by[r.c] = (by[r.c] || 0) + r.a; } });
      var ks = Object.keys(by).sort(function (a, b) { return by[b] - by[a]; }).slice(0, 4);
      var line = ks.map(function (k) { return (catName("in", k) || k) + " " + man(by[k]); }).join(" · ");
      if (inc > 0) { line = "저축률 " + Math.round(left / inc * 100) + "%" + (line ? " · " + line : ""); }
      panel.appendChild(el("p", "hm-sub", line || "이 기간에 적은 수입이 없어요."));
      if (fixedOf("in").length) { drawFixedList("in", true); }
    });
    card("🧾 이번 달 납부", "bill", function () {
      var ym = ymOf(0), list = fixedOf("out"), lft = 0, pd = 0;
      list.forEach(function (f) { if (isPaid(f, ym)) { pd++; } else { lft += (f.pa && f.pa[ym]) || f.a; } });
      if (list.length) { panel.appendChild(el("p", "hm-cardsum", (lft ? "낼 돈 " + man(lft) + " 남음" : "모두 냈어요") + " · " + list.length + "개 중 " + pd + "개 냄")); }
      drawFixedList("out", true);
    });
    card("🏦 자산", "asset", function () {
      var ss = snaps(), last = ss[0];
      if (!last) {
        panel.appendChild(btn("hm-addlink", "+ 통장·적금 잔액 적고 순자산 보기", function () { tab = "asset"; editAsset = true; draw(); }));
        return;
      }
      var net = netOf(last), s = el("p", "hm-cardsum", "순자산 " + X.won(net));
      if (ss[1]) { var df = net - netOf(ss[1]); s.appendChild(el("span", df >= 0 ? "hm-pos" : "hm-neg", "  " + (df >= 0 ? "+" : "") + man(df))); }
      panel.appendChild(s);
      panel.appendChild(el("p", "hm-sub", last.items.slice().sort(function (a, b) { return (a.k === "debt") - (b.k === "debt") || b.a - a.a; }).slice(0, 5).map(function (it) { return kindOf(it.k)[1] + " " + it.n + " " + (it.k === "debt" ? "−" : "") + man(it.a); }).join(" · ") + " (" + dLabel(last.d) + ")"));
      panel.appendChild(btn("hm-addlink", "+ 오늘 잔액 기록하기", function () { tab = "asset"; editAsset = true; draw(); }));
    });
  }

  // ---- 2. 납부 ----
  function drawBills() {
    var ym = ymOf(bOff), list = fixedOf("out"), left = 0, paid = 0;
    list.forEach(function (f) { if (isPaid(f, ym)) { paid++; } else { left += (f.pa && f.pa[ym]) || f.a; } });
    var nav = el("div", "hm-nav");
    nav.appendChild(btn("hm-navb", "‹", function () { bOff -= 1; payOpen = ""; draw(); }));
    nav.appendChild(el("b", null, (+ym.slice(5, 7)) + "월" + (bOff === 0 ? " (이번 달)" : "")));
    var nx = btn("hm-navb", "›", function () { if (bOff < 1) { bOff += 1; payOpen = ""; draw(); } }); nx.disabled = bOff >= 1; nav.appendChild(nx);
    panel.appendChild(nav);
    if (list.length) {
      var m = el("div", "hm-mc hm-mcrow");
      var l = el("div"); l.appendChild(el("small", null, "이번 달 낼 돈")); l.appendChild(el("b", null, left ? man(left) + " 남음" : "모두 냈어요"));
      m.appendChild(l); m.appendChild(el("span", "hm-sub", list.length + "개 중 " + paid + "개 냄"));
      panel.appendChild(m);
    }
    panel.appendChild(h3("매달 내는 돈"));
    drawFixedList("out");
  }

  // ---- 3. 자산 ----
  function kindOf(k) { for (var i = 0; i < KINDS.length; i++) { if (KINDS[i][0] === k) { return KINDS[i]; } } return KINDS[0]; }
  function netOf(s) { var n = 0; s.items.forEach(function (it) { n += it.k === "debt" ? -it.a : it.a; }); return n; }
  function snaps() { return db.assets.snaps.slice().sort(function (a, b) { return a.d < b.d ? 1 : -1; }); }
  function dLabel(d) { var x = X.parseD(d); return (x.getMonth() + 1) + "월 " + x.getDate() + "일" + (x.getFullYear() !== new Date().getFullYear() ? " (" + x.getFullYear() + ")" : ""); }
  function saveSnap(items) {
    var d = X.ymd(todayD());
    db.assets.snaps = db.assets.snaps.filter(function (s) { return s.d !== d; });
    db.assets.snaps.push({ d: d, items: items });
    if (db.assets.snaps.length > 240) { db.assets.snaps = snaps().slice(0, 240); }
    save();
  }
  function drawAssets() {
    var ss = snaps(), last = ss[0];
    if (editAsset) { panel.appendChild(assetForm(last)); return; }
    if (!last) {
      panel.appendChild(note("통장·적금·투자·현금 잔액과 갚을 카드값·대출을 원하는 날 적어 두면, 그날의 순자산(가진 돈 − 갚을 돈)을 기록하고 지난번보다 얼마나 늘었는지 보여 드려요. 은행과 연결하지 않고 직접 적는 방식이에요."));
      panel.appendChild(btn("btn hm-wide", "잔액 적기", function () { editAsset = true; draw(); }));
      return;
    }
    var net = netOf(last), prev = ss[1], m = el("div", "hm-mc");
    m.appendChild(el("small", null, "순자산 (" + dLabel(last.d) + " 기록)"));
    m.appendChild(el("b", null, X.won(net)));
    if (prev) { var df = net - netOf(prev); m.appendChild(el("span", "hm-sub " + (df >= 0 ? "hm-pos" : "hm-neg"), "  " + dLabel(prev.d) + "보다 " + (df >= 0 ? "+" : "") + man(df))); }
    panel.appendChild(m);
    panel.appendChild(h3("계좌·자산"));
    last.items.slice().sort(function (a, b) { return (a.k === "debt") - (b.k === "debt") || b.a - a.a; }).forEach(function (it) {
      var r = el("div", "hm-row"), k = kindOf(it.k);
      r.appendChild(el("div", "hm-grow", k[1] + " " + it.n));
      r.appendChild(el("b", "hm-amtv" + (it.k === "debt" ? " hm-neg" : ""), (it.k === "debt" ? "−" : "") + man(it.a)));
      panel.appendChild(r);
    });
    panel.appendChild(btn("btn hm-wide", "오늘 잔액 기록하기", function () { editAsset = true; draw(); }));
    panel.appendChild(h3("순자산 기록"));
    ss.slice(0, 12).forEach(function (s, i) {
      var r = el("div", "hm-row");
      r.appendChild(el("span", "hm-sub hm-grow", dLabel(s.d)));
      var n = netOf(s), nx = ss[i + 1];
      if (nx) { var df = n - netOf(nx); r.appendChild(el("span", "hm-sub " + (df >= 0 ? "hm-pos" : "hm-neg"), (df >= 0 ? "+" : "") + man(df))); }
      r.appendChild(el("b", "hm-amtv", man(n)));
      r.appendChild(btn("hm-x", "✕", function () {
        if (!confirm(dLabel(s.d) + " 잔액 기록을 지울까요?")) { return; }
        db.assets.snaps = db.assets.snaps.filter(function (x) { return x.d !== s.d; }); save(); draw();
      }));
      panel.appendChild(r);
    });
    panel.appendChild(el("p", "hm-sub", "한 달에 한 번(월급날 등) 적으면 충분해요. 같은 날 다시 적으면 그날 기록을 고쳐요."));
  }
  function assetForm(last) {
    var fm = el("form", "hm-form"), rows = el("div");
    var base = last ? last.items : [{ n: "월급 통장", k: "bank", a: 0 }, { n: "적금", k: "save", a: 0 }, { n: "카드값(다음 달 결제)", k: "debt", a: 0 }];
    function addRow(it) {
      var r = el("div", "hm-arow");
      var n = el("input"); n.maxLength = 20; n.value = it.n || ""; n.placeholder = "이름 (예: 국민 통장)"; n.setAttribute("aria-label", "이름");
      var k = el("select"); k.setAttribute("aria-label", "종류");
      KINDS.forEach(function (x) { var o = el("option", null, x[1] + " " + x[2]); o.value = x[0]; k.appendChild(o); });
      k.value = it.k || "bank";
      var a = amtInput(it.a, "0"); a.setAttribute("aria-label", "잔액");
      var x = btn("hm-x", "✕", function () { r.remove(); }); x.setAttribute("aria-label", "이 줄 빼기");
      r.appendChild(n); r.appendChild(k); r.appendChild(a); r.appendChild(x);
      rows.appendChild(r);
    }
    base.forEach(addRow);
    fm.appendChild(el("p", "hm-sub", "오늘(" + dLabel(X.ymd(todayD())) + ") 잔액을 적어 주세요. 지난번 금액이 미리 채워져 있어요."));
    fm.appendChild(rows);
    fm.appendChild(btn("hm-addlink", "+ 계좌·자산 추가", function () { addRow({ n: "", k: "bank", a: 0 }); rows.lastChild.querySelector("input").focus(); }));
    var err = el("p", "hb-err"); err.setAttribute("role", "alert"); fm.appendChild(err);
    var bs = el("div", "hb-btns"), sv = el("button", "btn small", "저장"); sv.type = "submit"; bs.appendChild(sv);
    bs.appendChild(btn("btn ghost small", "닫기", function () { editAsset = false; draw(); }));
    fm.appendChild(bs);
    fm.addEventListener("submit", function (e) {
      e.preventDefault();
      var items = [];
      Array.prototype.forEach.call(rows.children, function (r) {
        var ins = r.querySelectorAll("input"), n = ins[0].value.trim(), a = num(ins[1].value), k = r.querySelector("select").value;
        if (n || a) { items.push({ n: (n || kindOf(k)[2]).slice(0, 20), k: k, a: Math.min(a, 99999999999) }); }
      });
      if (!items.length) { err.textContent = "잔액을 하나 이상 적어 주세요."; return; }
      saveSnap(items); editAsset = false; draw();
    });
    return fm;
  }

  function draw() {
    db = X.db();
    if (!Array.isArray(db.fixed)) { db.fixed = []; }
    if (!db.assets || !Array.isArray(db.assets.snaps)) { db.assets = { snaps: [] }; }
    Array.prototype.forEach.call(tabs.children, function (b) { var on = b.getAttribute("data-k") === tab; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on ? "true" : "false"); });
    panel.textContent = "";
    if (main) { main.setAttribute("data-tab", tab); }
    if (tab === "out") { return; }   // 지출 탭은 ledger.js 가 그리는 예산·분류별·기록을 그대로 보여 준다
    if (tab === "all") { drawOverview(); } else if (tab === "in") { drawIncome(); } else if (tab === "bill") { drawBills(); } else { drawAssets(); }
  }

  // ---- 백업 불러오기(ledger.js 가 부른다): 같은 id·같은 날짜는 건너뛰고 합친다. 합친 개수를 돌려준다 ----
  function restore(j) {
    var n = 0, have = {};
    db = X.db();
    if (!Array.isArray(db.fixed)) { db.fixed = []; }
    if (!db.assets || !Array.isArray(db.assets.snaps)) { db.assets = { snaps: [] }; }
    db.fixed.forEach(function (f) { have[f.id] = 1; });
    (Array.isArray(j.fixed) ? j.fixed : []).forEach(function (f) {
      if (!f || typeof f.id !== "string" || have[f.id] || !f.n || !(f.a > 0)) { return; }
      db.fixed.push({ id: f.id.slice(0, 20), t: f.t === "in" ? "in" : "out", n: String(f.n).slice(0, 20), a: Math.min(Math.round(+f.a), 9999999999), day: Math.min(Math.max(+f.day || 1, 1), 31), c: String(f.c || "etc").slice(0, 10), rec: !!f.rec, paid: (f.paid && typeof f.paid === "object") ? f.paid : {}, pa: (f.pa && typeof f.pa === "object") ? f.pa : {} });
      n++;
    });
    var days = {}; db.assets.snaps.forEach(function (s) { days[s.d] = 1; });
    ((j.assets && Array.isArray(j.assets.snaps)) ? j.assets.snaps : []).forEach(function (s) {
      if (!s || !/^\d{4}-\d{2}-\d{2}$/.test(s.d) || days[s.d] || !Array.isArray(s.items)) { return; }
      var items = s.items.filter(function (it) { return it && it.n && it.a >= 0; }).map(function (it) { return { n: String(it.n).slice(0, 20), k: kindOf(it.k)[0], a: Math.min(Math.round(+it.a), 99999999999) }; });
      if (items.length) { db.assets.snaps.push({ d: s.d, items: items }); days[s.d] = 1; n++; }
    });
    return n;
  }

  // ---- 말로 하기(ledger_ai.js)에서 먼저 물어본다: 처리했으면 답 문장, 아니면 null ----
  function amounts(q) { return window.HBAI && window.HBAI.scanAmounts ? window.HBAI.scanAmounts(q) : []; }
  function chat(q) {
    db = X.db();
    var s = q.replace(/\s+/g, " ").trim(), ym = ymOf(0), out = fixedOf("out"), inn = fixedOf("in");
    // 아직 안 낸 것
    if (/(안\s*낸|미납|못\s*낸|낼\s*돈|내야\s*(할|하는|돼)|납부\s*(현황|목록|상황|안|뭐|남)|뭐\s*(안|아직)\s*냈)/.test(s) || (/(납부|고정\s*지출|매달\s*내는)/.test(s) && /\?|뭐|알려|얼마|확인/.test(s))) {
      if (!out.length) { return "매달 내는 돈이 아직 없어요. 아래 '🧾 납부' 탭에서 카드값·관리비 같은 항목을 한 번 등록하면, 달마다 냈는지 알려 드릴게요."; }
      var un = out.filter(function (f) { return !isPaid(f, ym); });
      if (!un.length) { return "이번 달 매달 내는 돈 " + out.length + "개를 모두 냈어요."; }
      var tot = 0, t = todayD();
      var lines = un.map(function (f) { var a = (f.pa && f.pa[ym]) || f.a, dd = Math.round((dueDate(f, ym) - t) / 864e5); tot += a; return "· " + f.n + " " + X.won(a) + " (" + (dd > 0 ? dd + "일 남음" : dd === 0 ? "오늘" : (-dd) + "일 지남") + ")"; });
      return "이번 달 아직 안 낸 돈 " + un.length + "개, 모두 " + X.won(tot) + "이에요.\n" + lines.join("\n");
    }
    // ○○ 냈어 / 월급 받았어 (등록한 이름이 들어 있고 금액이 하나 이하일 때만: 여러 개를 한꺼번에 적은 문장은 보통 기록으로 처리)
    var am = amounts(s);
    if (am.length <= 1) {
      var paidVerb = /(냈|납부|이체|빠져\s*나갔|결제했|갚았|완납)/.test(s) && !/(안|못)\s*(냈|갚)/.test(s), gotVerb = /(받았|들어왔|입금)/.test(s);
      var pick = function (list) { var best = null; list.forEach(function (f) { var key = f.n.replace(/\s+/g, ""); if (s.replace(/\s+/g, "").indexOf(key) > -1 && (!best || key.length > best.n.replace(/\s+/g, "").length)) { best = f; } }); return best; };
      var f = paidVerb ? pick(out) : gotVerb ? pick(inn) : null;
      if (f) {
        if (isPaid(f, ym)) { return f.n + josa(f.n, "은", "는") + " 이번 달 이미 " + (f.t === "in" ? "받았다고" : "냈다고") + " 체크돼 있어요."; }
        var a = am.length ? am[0].a : ((f.pa && f.pa[ym]) || f.a);
        setPaid(f, ym, a);
        if (tab !== "all") { tab = f.t === "in" ? "in" : "bill"; } bOff = 0; draw();
        return f.n + " " + X.won(a) + " " + (f.t === "in" ? "받았다고" : "냈다고") + " 체크했어요" + (f.rec ? (f.t === "in" ? "(수입에도 기록했어요)." : "(지출에도 기록했어요).") : (f.t === "in" ? "." : "(카드값처럼 지출로는 다시 세지 않았어요)."));
      }
    }
    // 잔액 적기: "통장 잔액 320만", "적금 1500만 있어"
    if (am.length === 1 && /(잔액|잔고|있어|남았어|모았어|들어\s*있|평가액|대출\s*(남|잔))/.test(s) && /(통장|계좌|적금|예금|주식|펀드|연금|현금|코인|대출|보증금|잔액|잔고)/.test(s) && !/(썼|샀|결제)/.test(s)) {
      var ss = snaps(), items = ss[0] ? ss[0].items.map(function (it) { return { n: it.n, k: it.k, a: it.a }; }) : [];
      var flat = s.replace(/\s+/g, ""), hit = null;
      items.forEach(function (it) { var k = it.n.replace(/\s+/g, ""); if (flat.indexOf(k) > -1 && (!hit || k.length > hit.n.replace(/\s+/g, "").length)) { hit = it; } });
      var kind = /대출|카드\s*값|갚을/.test(s) ? "debt" : /적금|예금/.test(s) ? "save" : /주식|펀드|연금|코인|투자/.test(s) ? "invest" : /현금/.test(s) ? "cash" : /보증금|전세|집/.test(s) ? "house" : "bank";
      if (!hit) { items.forEach(function (it) { if (!hit && it.k === kind) { hit = it; } }); }
      if (!hit) { hit = { n: kindOf(kind)[2].replace(/\(.*\)/, ""), k: kind, a: 0 }; items.push(hit); }
      hit.a = am[0].a;
      saveSnap(items); if (tab !== "all") { tab = "asset"; } editAsset = false; draw();
      return "오늘 " + hit.n + " 잔액을 " + X.won(hit.a) + "으로 적었어요. 순자산은 " + X.won(netOf({ items: items })) + "이에요. (아래 '🏦 자산' 탭에서 고칠 수 있어요)";
    }
    // 자산 물어보기
    if (/(순자산|자산|재산|모은\s*돈|총\s*잔액)/.test(s) && !am.length) {
      var s2 = snaps();
      if (!s2.length) { return "아직 적은 잔액이 없어요. \"통장 잔액 320만\"처럼 적거나 아래 '🏦 자산' 탭에서 계좌별로 적어 보세요."; }
      var n0 = netOf(s2[0]), msg = dLabel(s2[0].d) + " 기록 기준 순자산은 " + X.won(n0) + "이에요.";
      if (s2[1]) { var d1 = n0 - netOf(s2[1]); msg += " " + dLabel(s2[1].d) + "보다 " + (d1 >= 0 ? X.won(d1) + " 늘었어요." : X.won(-d1) + " 줄었어요."); }
      return msg;
    }
    return null;
  }

  window.HBMORE = { draw: draw, restore: restore, chat: chat };
  draw();
})();
