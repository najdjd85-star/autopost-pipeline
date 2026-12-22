(function () {
  // 가계부(생활 전체): 금액 → 분류 → 기록하기. 기록은 이 브라우저(localStorage "fridge_ledger")에만 저장하고 어디로도 보내지 않는다.
  var H = window.HB, U = H.ui, KEY = "fridge_ledger";
  var OUT = H.cats.out, IN = H.cats["in"];
  function L(k, v) { var s = U[k] != null ? U[k] : k; if (v) { Object.keys(v).forEach(function (n) { s = s.split("{" + n + "}").join(v[n]); }); } return s; }
  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) { e.className = cls; } if (text != null) { e.textContent = text; } return e; }
  function fmt(n) { return Math.round(n).toLocaleString(H.loc); }
  function won(n) { return L("won", { n: fmt(n) }); }
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function ymd(d) { return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()); }
  function today() { return ymd(new Date()); }
  function parseD(s) { var p = s.split("-"); return new Date(+p[0], +p[1] - 1, +p[2]); }
  function num(s) { return +(String(s || "").replace(/[^0-9]/g, "") || 0); }
  function catOf(r) { var L2 = r.t === "in" ? IN : OUT; for (var i = 0; i < L2.length; i++) { if (L2[i].k === r.c) { return L2[i]; } } return L2[L2.length - 1]; }

  // ---- 저장 ----
  var db = { v: 1, budget: 0, rows: [], bk: 0 }, canStore = true;
  try { var sv = JSON.parse(localStorage.getItem(KEY) || "null"); if (sv && Array.isArray(sv.rows)) { db = sv; } } catch (e) { canStore = false; }
  var OLD = { grocery: "food", dine: "food", deliv: "food", home: "mart", fixed: "house" };   // 첫 판(식비 위주) 분류를 새 분류로
  function fixCat(r) { if (r.t !== "in" && OLD[r.c]) { r.c = OLD[r.c]; } return r; }
  db.rows.forEach(fixCat);
  function save() { try { localStorage.setItem(KEY, JSON.stringify(db)); return true; } catch (e) { canStore = false; err(L("noStore")); return false; } }
  function newId() { return Date.now().toString(36) + Math.random().toString(36).slice(2, 6); }

  // ---- 화면 상태 ----
  var now = new Date(), view = { y: now.getFullYear(), m: now.getMonth() };
  var type = "out", cat = OUT[0].k, editId = null, undo = null, undoTimer = 0;
  function mkey(y, m) { return y + "-" + pad(m + 1); }
  function inMonth(r) { return r.d.slice(0, 7) === mkey(view.y, view.m); }

  function err(msg, ok) { var e = $("hb-err"); e.textContent = msg || ""; e.className = "hb-err" + (ok ? " ok" : ""); }

  // ---- 분류 버튼 ----
  function drawCats() {
    var box = $("hb-cats"); box.textContent = "";
    (type === "out" ? OUT : IN).forEach(function (c) {
      var b = el("button", "hb-cat" + (c.k === cat ? " on" : "")); b.type = "button";
      b.setAttribute("aria-pressed", c.k === cat ? "true" : "false");
      b.appendChild(el("span", "em", c.e)); b.appendChild(el("span", "", c.n));
      b.addEventListener("click", function () { cat = c.k; drawCats(); });
      box.appendChild(b);
    });
  }
  function setType(t, keepCat) {
    type = t;
    if (!keepCat) { cat = (t === "out" ? OUT : IN)[0].k; }
    Array.prototype.forEach.call($("hb-type").querySelectorAll("button"), function (b) { b.classList.toggle("on", b.getAttribute("data-t") === t); });
    drawCats();
  }

  // ---- 요약 ----
  function drawSummary(rows) {
    var spent = 0, inc = 0;
    rows.forEach(function (r) { if (r.t === "in") { inc += r.a; } else { spent += r.a; } });
    var cur = view.y === now.getFullYear() && view.m === now.getMonth();
    var past = view.y < now.getFullYear() || (view.y === now.getFullYear() && view.m < now.getMonth());
    var b = (rows.length || cur || !past) ? db.budget || 0 : 0;   // 기록이 없는 지난달에는 예산을 적용하지 않는다
    $("hb-sumlabel").textContent = b ? L(cur ? "leftT" : "leftM") : L(cur ? "spentT" : "spentM");
    $("hb-budbtn").textContent = db.budget ? L("budgetIs", { won: won(db.budget) }) : L("setBudget");
    var fill = $("hb-barfill"), daily = $("hb-daily");
    if (!b) {
      $("hb-left").textContent = won(spent);
      $("hb-left").classList.remove("over");
      fill.parentNode.hidden = true;
      daily.textContent = db.budget ? "" : L("noBudget");
      return;
    }
    var left = b - spent;
    fill.parentNode.hidden = false;
    fill.style.width = Math.min(100, spent / b * 100) + "%";
    fill.classList.toggle("over", left < 0);
    $("hb-left").textContent = left < 0 ? "-" + won(-left) : won(left);
    $("hb-left").classList.toggle("over", left < 0);
    if (left < 0) { daily.textContent = L("over", { won: won(-left) }); }
    else if (cur) {
      var last = new Date(view.y, view.m + 1, 0).getDate(), days = last - now.getDate() + 1;
      daily.textContent = L("daily", { d: days, won: won(Math.floor(left / days)) });
    } else if (past) { daily.textContent = L("pastLeft", { won: won(left) }); }
    else { daily.textContent = L("future"); }
  }

  // ---- 분류별 ----
  function drawByCat(rows) {
    var by = {}, inc = 0, any = false;
    rows.forEach(function (r) { if (r.t === "in") { inc += r.a; } else { by[r.c] = (by[r.c] || 0) + r.a; any = true; } });
    var sec = $("hb-catsec"), box = $("hb-bycat");
    sec.hidden = !any && !inc; box.textContent = "";
    var keys = Object.keys(by).sort(function (a, b2) { return by[b2] - by[a]; }), mx = 1;
    keys.forEach(function (k) { mx = Math.max(mx, by[k]); });
    var tot = 0; keys.forEach(function (k) { tot += by[k]; });
    keys.forEach(function (k) {
      var c = catOf({ t: "out", c: k }), row = el("div", "hb-crow");
      row.appendChild(el("span", "hb-cname", c.e + " " + c.n));
      var bar = el("span", "hb-cbar"), f = el("i"); f.style.width = (by[k] / mx * 100) + "%"; bar.appendChild(f); row.appendChild(bar);
      row.appendChild(el("span", "hb-camt", won(by[k]) + " · " + Math.round(by[k] / tot * 100) + "%"));
      box.appendChild(row);
    });
    $("hb-inc").textContent = inc ? L("incT", { won: won(inc) }) : "";
  }

  // ---- 기록 목록 ----
  function drawList(rows) {
    var box = $("hb-list"); box.textContent = "";
    if (!rows.length) { box.appendChild(el("p", "hb-empty", L("empty"))); return; }
    rows = rows.slice().sort(function (a, b) { return a.d < b.d ? 1 : a.d > b.d ? -1 : (b.id > a.id ? 1 : -1); });
    var curD = "", grp = null;
    rows.forEach(function (r) {
      if (r.d !== curD) {
        curD = r.d;
        var dayOut = 0; rows.forEach(function (x) { if (x.d === r.d && x.t !== "in") { dayOut += x.a; } });
        var h = el("div", "hb-day");
        h.appendChild(el("b", "", parseD(r.d).toLocaleDateString(H.loc, { month: "long", day: "numeric", weekday: "short" })));
        if (dayOut) { h.appendChild(el("span", "", "-" + won(dayOut))); }
        box.appendChild(h);
        grp = el("ul", "hb-rows"); box.appendChild(grp);
      }
      var c = catOf(r), li = el("li", "hb-row" + (r.id === editId ? " editing" : ""));
      var main = el("button", "hb-rmain"); main.type = "button"; main.setAttribute("aria-label", L("editRow"));
      main.appendChild(el("span", "em", c.e));
      var tx = el("span", "hb-rtx"); tx.appendChild(el("b", "", c.n)); if (r.m) { tx.appendChild(el("em", "", r.m)); } main.appendChild(tx);
      main.appendChild(el("span", "hb-ramt" + (r.t === "in" ? " in" : ""), (r.t === "in" ? "+" : "-") + won(r.a)));
      main.addEventListener("click", function () { startEdit(r); });
      var del = el("button", "hb-del", "✕"); del.type = "button"; del.setAttribute("aria-label", L("delRow"));
      del.addEventListener("click", function () { remove(r.id); });
      li.appendChild(main); li.appendChild(del); grp.appendChild(li);
    });
  }

  function draw() {
    $("hb-mlabel").textContent = new Date(view.y, view.m, 1).toLocaleDateString(H.loc, { year: "numeric", month: "long" });
    $("hb-next").disabled = view.y === now.getFullYear() && view.m === now.getMonth();
    var rows = db.rows.filter(inMonth);
    drawSummary(rows); drawByCat(rows); drawList(rows); drawBackupHint();
  }

  // ---- 입력 ----
  function resetForm() {
    editId = null; $("hb-amt").value = ""; $("hb-memo").value = "";
    $("hb-add").textContent = L("add"); $("hb-cancel").hidden = true;
  }
  function submit() {
    var a = num($("hb-amt").value), d = $("hb-date").value;
    if (!a) { err(L("needAmt")); $("hb-amt").focus(); return; }
    if (a > 9999999999) { err(L("tooBig")); return; }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(d)) { err(L("needDate")); return; }
    var row = { id: editId || newId(), d: d, t: type, c: cat, a: a, m: $("hb-memo").value.trim().slice(0, 40) };
    if (editId) { db.rows = db.rows.map(function (r) { return r.id === editId ? row : r; }); }
    else { db.rows.push(row); }
    if (!save()) { return; }
    var p = parseD(d); view = { y: p.getFullYear(), m: p.getMonth() };
    err(editId ? L("updated") : L("added", { won: won(a) }), true);
    resetForm(); draw();
  }
  function startEdit(r) {
    editId = r.id; setType(r.t, true); cat = r.c; drawCats();
    $("hb-date").value = r.d; $("hb-amt").value = fmt(r.a); $("hb-memo").value = r.m || "";
    $("hb-add").textContent = L("update"); $("hb-cancel").hidden = false; err("");
    draw();
    $("hb-amt").focus(); $("hb-amt").scrollIntoView({ block: "center", behavior: "smooth" });
  }
  function remove(id) {
    var i = -1; db.rows.forEach(function (r, j) { if (r.id === id) { i = j; } });
    if (i < 0) { return; }
    undo = db.rows.splice(i, 1)[0];
    if (editId === id) { resetForm(); }
    save(); draw();
    $("hb-undot").textContent = L("deleted", { won: won(undo.a) }); $("hb-undo").hidden = false;
    clearTimeout(undoTimer); undoTimer = setTimeout(function () { $("hb-undo").hidden = true; undo = null; }, 7000);
  }
  $("hb-undobtn").addEventListener("click", function () {
    if (undo) { db.rows.push(undo); undo = null; save(); draw(); }
    $("hb-undo").hidden = true;
  });

  // ---- 카드 결제 문자 ----
  var GUESS = [
    ["food", /배달의민족|배민|요기요|쿠팡이츠|땡겨요|식당|김밥|분식|치킨|피자|버거|맥도날드|롯데리아|버거킹|국밥|고기|횟집|반점|짬뽕|뷔페|레스토랑|주점|포차|정육|청과|반찬/],
    ["cafe", /카페|커피|스타벅스|투썸|이디야|메가커피|메가MGC|빽다방|컴포즈|베이커리|파리바게뜨|뚜레쥬르|배스킨|던킨/],
    ["mart", /마트|이마트|홈플러스|롯데슈퍼|하나로|농협|컬리|쿠팡|식자재|더프레시|노브랜드|트레이더스|코스트코|다이소|편의점|CU|GS25|세븐일레븐|이마트24|세탁/],
    ["trans", /택시|카카오T|티머니|버스|지하철|코레일|KTX|SRT|주유|오일|에너지|칼텍스|S-OIL|하이패스|주차|자동차|정비/],
    ["phone", /통신|SKT|KT|LG유플러스|U\+|알뜰폰/],
    ["house", /관리비|월세|도시가스|한전|전기|수도|아파트/],
    ["health", /병원|의원|약국|치과|한의원|안과|피부과|정형외과|내과|소아과/],
    ["shop", /올리브영|무신사|지그재그|에이블리|미용실|헤어|네일|유니클로|자라|백화점|아울렛/],
    ["fun", /넷플릭스|유튜브|티빙|웨이브|디즈니|CGV|메가박스|롯데시네마|서점|교보|예스24|알라딘|여행|호텔|숙박|야놀자|여기어때/],
    ["edu", /학원|교습|학습지|인강|강의|클래스/]
  ];

  function parseSms(t) {
    if (/취소/.test(t)) { return { cancel: true }; }
    var out = {}, m, re = /([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)\s*원/g;
    while ((m = re.exec(t))) {
      var before = t.slice(Math.max(0, m.index - 6), m.index);
      if (/누적|잔액|한도|남은|잔여|포인트/.test(before)) { continue; }
      out.a = num(m[1]); break;
    }
    var dm = t.replace(/[0-9,]+\s*원/g, " ").match(/(?:^|[^0-9])(1[0-2]|0?[1-9])[\/.\-월]\s?([12][0-9]|3[01]|0?[1-9])(?:일)?(?![0-9])/);
    if (dm) {
      var y = now.getFullYear(), mo = +dm[1], da = +dm[2];
      if (mo > now.getMonth() + 1) { y -= 1; }
      out.d = y + "-" + pad(mo) + "-" + pad(da);
    }
    var tm = t.match(/[0-9]{1,2}:[0-9]{2}\s*([^\n]*)/), shop = "";
    if (tm && tm[1]) { shop = tm[1]; }
    if (!shop.replace(/\s/g, "")) {
      var lines = t.split(/\n+/).map(function (s) { return s.trim(); }).filter(function (s) {
        return s && !/원|승인|카드|발신|누적|잔액|일시불|할부|체크|^\[|\*|[0-9]{1,2}[\/.][0-9]{1,2}|[0-9]{1,2}:[0-9]{2}/.test(s) && s.length <= 24;
      });
      shop = lines.length ? lines[lines.length - 1] : "";
    }
    shop = shop.replace(/(누적|잔액|사용가능).*$/, "").replace(/\s+/g, " ").trim().slice(0, 24);
    if (shop) { out.m = shop; }
    for (var i = 0; i < GUESS.length; i++) { if (GUESS[i][1].test(shop || t)) { out.c = GUESS[i][0]; break; } }
    return out;
  }
  $("hb-smsgo").addEventListener("click", function () {
    var r = parseSms($("hb-smstext").value || "");
    if (r.cancel) { err(L("smsCancel")); return; }
    if (!r.a) { err(L("smsNone")); return; }
    if (editId) { resetForm(); }
    setType("out");
    if (r.c) { cat = r.c; drawCats(); }
    $("hb-amt").value = fmt(r.a);
    if (r.d) { $("hb-date").value = r.d; }
    if (r.m) { $("hb-memo").value = r.m; }
    $("hb-smstext").value = "";
    err(L("smsOk"), true);
    $("hb-add").scrollIntoView({ block: "center", behavior: "smooth" });
  });

  // ---- 예산 ----
  $("hb-budbtn").addEventListener("click", function () {
    var f = $("hb-budform"); f.hidden = !f.hidden;
    if (!f.hidden) { $("hb-budget").value = db.budget ? fmt(db.budget) : ""; $("hb-budget").focus(); }
  });
  $("hb-budcancel").addEventListener("click", function () { $("hb-budform").hidden = true; });
  $("hb-budform").addEventListener("submit", function (e) {
    e.preventDefault();
    db.budget = Math.min(num($("hb-budget").value), 9999999999);
    if (save()) { $("hb-budform").hidden = true; draw(); }
  });

  // ---- 백업 ----
  function download(name, text, mime) {
    var a = document.createElement("a"), url = URL.createObjectURL(new Blob([text], { type: mime }));
    a.href = url; a.download = name; document.body.appendChild(a); a.click();
    setTimeout(function () { URL.revokeObjectURL(url); a.remove(); }, 1000);
  }
  function stamp() { return today().replace(/-/g, ""); }
  function csvCell(s) { s = String(s == null ? "" : s); return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; }
  $("hb-csv").addEventListener("click", function () {
    if (!db.rows.length) { bkMsg(L("nothing")); return; }
    var rows = db.rows.slice().sort(function (a, b) { return a.d < b.d ? -1 : a.d > b.d ? 1 : 0; });
    var lines = [L("csvHead")].concat(rows.map(function (r) {
      return [r.d, r.t === "in" ? L("inc") : L("exp"), catOf(r).n, r.a, r.m || ""].map(csvCell).join(",");
    }));
    download("ledger-" + stamp() + ".csv", "﻿" + lines.join("\r\n"), "text/csv;charset=utf-8");
  });
  $("hb-save").addEventListener("click", function () {
    if (!db.rows.length) { bkMsg(L("nothing")); return; }
    download("ledger-backup-" + stamp() + ".json", JSON.stringify({ app: "fridge-ledger", v: 1, budget: db.budget, rows: db.rows }), "application/json");
    db.bk = Date.now(); save(); bkMsg(L("saved", { n: fmt(db.rows.length) }));
  });
  $("hb-load").addEventListener("click", function () { $("hb-file").click(); });
  $("hb-file").addEventListener("change", function () {
    var f = this.files && this.files[0]; this.value = "";
    if (!f) { return; }
    if (f.size > 5000000) { bkMsg(L("badFile")); return; }
    var rd = new FileReader();
    rd.onload = function () {
      var j; try { j = JSON.parse(rd.result); } catch (e) { j = null; }
      if (!j || j.app !== "fridge-ledger" || !Array.isArray(j.rows)) { bkMsg(L("badFile")); return; }
      var have = {}, n = 0; db.rows.forEach(function (r) { have[r.id] = 1; });
      j.rows.forEach(function (r) {
        if (!r || typeof r.id !== "string" || have[r.id] || !/^\d{4}-\d{2}-\d{2}$/.test(r.d) || !(r.a > 0)) { return; }
        db.rows.push(fixCat({ id: r.id.slice(0, 20), d: r.d, t: r.t === "in" ? "in" : "out", c: String(r.c || "etc").slice(0, 10), a: Math.min(Math.round(+r.a), 9999999999), m: String(r.m || "").slice(0, 40) }));
        have[r.id] = 1; n++;
      });
      if (!db.budget && +j.budget > 0) { db.budget = Math.min(Math.round(+j.budget), 9999999999); }
      if (save()) { bkMsg(L("loaded", { n: fmt(n) })); draw(); }
    };
    rd.readAsText(f);
  });
  var bkManual = false;   // 백업 버튼을 눌러 나온 안내는 자동 안내(한 달 지남)로 덮지 않는다
  function bkMsg(s) { bkManual = true; $("hb-bkmsg").textContent = s; }
  function drawBackupHint() {
    if (bkManual) { return; }
    var need = db.rows.length >= 20 && Date.now() - (db.bk || 0) > 30 * 86400000;
    $("hb-bkmsg").textContent = need ? L("bkHint") : "";
  }

  // ---- 연결 ----
  Array.prototype.forEach.call($("hb-type").querySelectorAll("button"), function (b) {
    b.addEventListener("click", function () { setType(b.getAttribute("data-t")); });
  });
  $("hb-amt").addEventListener("input", function () { err(""); var n = num(this.value); this.value = n ? fmt(n) : ""; });
  Array.prototype.forEach.call(document.querySelectorAll(".hb-quick button"), function (b) {
    b.addEventListener("click", function () { err(""); $("hb-amt").value = fmt(num($("hb-amt").value) + (+b.getAttribute("data-v"))); });
  });
  ["hb-amt", "hb-memo"].forEach(function (id) {
    $(id).addEventListener("keydown", function (e) { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); submit(); } });
  });
  $("hb-add").addEventListener("click", submit);
  $("hb-cancel").addEventListener("click", function () { resetForm(); err(""); draw(); });
  $("hb-prev").addEventListener("click", function () { view.m -= 1; if (view.m < 0) { view.m = 11; view.y -= 1; } draw(); });
  $("hb-next").addEventListener("click", function () { view.m += 1; if (view.m > 11) { view.m = 0; view.y += 1; } draw(); });
  $("hb-date").value = today(); $("hb-date").max = ymd(new Date(now.getFullYear() + 1, 11, 31));
  if (!canStore) { err(L("noStore")); }
  setType("out"); resetForm(); draw();

  // ---- 자주 쓰는 기록(최근 120일에 2번 이상 같은 분류·메모·금액) → 누르면 입력 칸을 채운다 ----
  function drawFreq() {
    var box = $("hb-freq"); if (!box) { return; }
    var since = ymd(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 120)), cnt = {}, ex = {};
    db.rows.forEach(function (r) { if (r.d >= since && r.m) { var k = r.t + "|" + r.c + "|" + r.m + "|" + r.a; cnt[k] = (cnt[k] || 0) + 1; ex[k] = r; } });
    var keys = Object.keys(cnt).filter(function (k) { return cnt[k] >= 2; }).sort(function (a, b) { return cnt[b] - cnt[a]; }).slice(0, 6);
    box.textContent = ""; box.hidden = !keys.length;
    if (!keys.length) { return; }
    box.appendChild(el("span", "hb-freqt", L("freqT")));
    keys.forEach(function (k) {
      var r = ex[k], b = el("button", "hb-fchip", catOf(r).e + " " + r.m + " " + fmt(r.a)); b.type = "button";
      b.addEventListener("click", function () {
        if (editId) { resetForm(); }
        setType(r.t, true); cat = r.c; drawCats();
        $("hb-amt").value = fmt(r.a); $("hb-memo").value = r.m; $("hb-date").value = today();
        err(L("freqOk"), true); $("hb-add").focus();
      });
      box.appendChild(b);
    });
  }
  var draw0 = draw;
  draw = function () { draw0(); drawFreq(); };
  draw();

  // ---- 대화형 입력(ledger_ai.js)이 쓰는 연결 고리 ----
  window.HBX = {
    rows: function () { return db.rows; },
    budget: function () { return db.budget || 0; },
    setBudget: function (n) { db.budget = Math.min(Math.max(0, Math.round(n)), 9999999999); save(); draw(); },
    add: function (list) {
      var ids = [], last = "";
      list.forEach(function (x) { var r = fixCat({ id: newId() + ids.length, d: x.d, t: x.t, c: x.c, a: Math.min(Math.round(x.a), 9999999999), m: String(x.m || "").slice(0, 40) }); db.rows.push(r); ids.push(r.id); if (r.d > last) { last = r.d; } });
      if (!save()) { return []; }
      if (last) { var p = parseD(last); view = { y: p.getFullYear(), m: p.getMonth() }; }
      draw(); return ids;
    },
    removeIds: function (ids) { var s = {}; ids.forEach(function (i) { s[i] = 1; }); db.rows = db.rows.filter(function (r) { return !s[r.id]; }); save(); draw(); },
    lastRow: function () { var b = null; db.rows.forEach(function (r) { if (!b || r.id > b.id) { b = r; } }); return b; },
    remove: remove,
    learned: function () { if (!db.learn || typeof db.learn !== "object") { db.learn = {}; } return db.learn; },
    save: save, catOf: catOf, won: won, fmt: fmt, ymd: ymd, parseD: parseD, cats: { out: OUT, "in": IN },
    mode: function (m) { if (m) { db.mode = m; save(); } return db.mode || "form"; }
  };
})();
