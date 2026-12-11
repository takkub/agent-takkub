// Web Settings window. Display layer only: values and schema come from Python
// (settings_web.py → settings_web_pages/*), edits are staged here and sent on
// "บันทึกและใช้"; the Qt SettingsWindow handlers do the actual saving.
(function () {
  var bridge = null, S = null;
  var stage = {};      // page id -> { field id -> new value } (only fields that differ)
  var query = '';
  var $r = document.getElementById('root');

  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function I(n, sz) {
    return '<svg aria-hidden="true" width="' + (sz || 15) + '" height="' + (sz || 15) + '" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">' + (window.ICON_PATHS[n] || '') + '</svg>';
  }
  function send(name, args) { if (bridge) bridge.command(name, JSON.stringify(args || {})); }
  function same(a, b) { return JSON.stringify(a) === JSON.stringify(b); }

  function base(p) { var d = S.pages[p]; return d && d.values ? d.values : {}; }
  function cur(p, id) { var st = stage[p]; if (st && id in st) return st[id]; return base(p)[id]; }
  function setVal(p, id, v) {
    var st = stage[p] || (stage[p] = {});
    if (same(v, base(p)[id])) delete st[id]; else st[id] = v;
    render();
  }
  function count() { var n = 0; for (var p in stage) n += Object.keys(stage[p]).length; return n; }
  var NAVICON = { general: 'dia', roles: 'role', pipeline: 'flow', tools: 'term', skills: 'spark', knowledge: 'list', accounts: 'user', usage: 'chart' };
  var NAVTINT = { general: 'blue', roles: 'violet', pipeline: 'teal', tools: 'amber', skills: 'pink', knowledge: 'green', accounts: 'blue', usage: 'violet' };
  var GRID = { general: 1, tools: 1, knowledge: 1, usage: 1 };
  function tile(id, big) { return '<span class="tile t-' + (NAVTINT[id] || 'blue') + (big ? ' big' : '') + '">' + I(NAVICON[id] || 'dia', big ? 18 : 14) + '</span>'; }

  // ── extension point for page files (p_*.js) ─────────────────────────
  // SettingsAPI.types[type] = { render: function (page, field, value, api) -> html }.
  // A custom control changes a value with SettingsAPI.setVal(page, id, value) and
  // runs a Python action with SettingsAPI.act(page, name, args).
  var TYPES = {};
  window.SettingsAPI = { types: TYPES, esc: esc, icon: I, cur: cur, base: base, same: same, setVal: setVal, send: send,
    act: function (page, name, args) { send('act', { page: page, name: name, args: args || {} }); },
    render: function () { render(); }, state: function () { return S; } };

  // ── field renderers ────────────────────────────────────────────────
  function field(p, f) {
    var v = cur(p, f.id), dis = f.enabled === false, h = '';
    if (TYPES[f.type]) return TYPES[f.type].render(p, f, v, window.SettingsAPI);
    var on = function (x) { return same(x, v) ? ' on' : ''; };
    if (f.type === 'segmented') {
      h = '<div class="sg" role="radiogroup" style="align-self:flex-start">' + f.options.map(function (o) {
        return '<button role="radio" aria-checked="' + (same(o[0], v)) + '" class="' + on(o[0]).trim() + '" data-set="' + esc(p) + '|' + esc(f.id) + '" data-v="' + esc(JSON.stringify(o[0])) + '">' + esc(o[1]) + '</button>';
      }).join('') + '</div>';
    } else if (f.type === 'select') {
      h = (f.label ? '<span class="mu">' + esc(f.label) + '</span>' : '') + '<select class="in" data-sel="' + esc(p) + '|' + esc(f.id) + '" style="align-self:flex-start;min-width:260px">' + f.options.map(function (o) {
        return '<option value="' + esc(o[0]) + '"' + (o[0] === v ? ' selected' : '') + '>' + esc(o[1]) + '</option>';
      }).join('') + '</select>';
    } else if (f.type === 'toggle') {
      h = '<div class="frow"><button class="tg' + (v ? ' on' : '') + '" role="switch" aria-checked="' + !!v + '" aria-label="' + esc(f.label) + '"' + (dis ? ' disabled' : '') + ' data-tog="' + esc(p) + '|' + esc(f.id) + '"></button><span' + (dis ? ' class="fa"' : '') + '>' + esc(f.label) + '</span></div>';
    } else if (f.type === 'checks') {
      h = '<span class="mu">' + esc(f.label) + '</span><div class="r w" style="gap:14px">' + f.options.map(function (o) {
        var c = (v || []).indexOf(o[0]) >= 0;
        return '<button class="chk" role="checkbox" aria-checked="' + c + '" data-chk="' + esc(p) + '|' + esc(f.id) + '|' + esc(o[0]) + '"><span class="cb' + (c ? ' on' : '') + '">' + (c ? I('check', 11) : '') + '</span>' + esc(o[1]) + '</button>';
      }).join('') + '</div>';
    } else if (f.type === 'button') {
      h = '<div class="frow lbl"><span class="mu">' + esc(f.label) + '</span><button class="b s" data-act="pyact" data-page="' + esc(p) + '" data-name="' + esc(f.id) + '"' + (dis ? ' disabled' : '') + '>' + esc(f.text || f.label) + '</button></div>';
    } else if (f.type === 'readonly') {
      h = '<div class="frow lbl"><span class="mu">' + esc(f.label) + '</span><span class="in off" style="min-width:200px">' + esc(f.value) + '</span></div>';
    }
    return '<div class="c" style="gap:6px">' + h + (f.hint ? '<p class="fa">' + esc(f.hint) + '</p>' : '') + '</div>';
  }

  function pageBody(p) {
    var d = S.pages[p], nav = S.nav.filter(function (n) { return n.id === p; })[0];
    if (!nav) return '';
    var h = '<div class="r" style="gap:10px">' + tile(nav.id, true) + '<h1 class="h1">' + esc(nav.label) + '</h1></div>';
    if (!nav.ported || !d) {
      return h + '<div class="cd c" style="gap:10px;max-width:560px"><span class="h2">หน้านี้ยังไม่ได้ย้ายมาเป็นแบบเว็บ</span><p class="fa">ใช้หน้าเดิมไปก่อน — ค่าทั้งหมดเหมือนกัน</p><div class="r"><button class="b p" data-act="openQt" data-page="' + esc(p) + '">เปิดหน้านี้แบบเดิม</button></div></div>';
    }
    if (d.error) return h + '<div class="cd c" style="border-color:var(--err)"><span class="h2 err">โหลดหน้านี้ไม่สำเร็จ</span><p class="fa">' + esc(d.error) + '</p><div class="r"><button class="b" data-act="openQt" data-page="' + esc(p) + '">เปิดหน้านี้แบบเดิม</button></div></div>';
    h += '<p class="mu">' + (nav.id === 'general' ? 'ธีมสี · โหมดเครื่อง · ภาษา — มีผลกับทุกโปรเจค' : '') + '</p>';
    h += '<div class="cols">';
    d.schema.forEach(function (card) {
      h += '<div class="cd c" style="gap:11px"><span class="h2">' + esc(card.title) + '</span>' + card.fields.map(function (f) { return field(p, f); }).join('') + (card.hint ? '<p class="fa">' + esc(card.hint) + '</p>' : '') + '</div>';
    });
    return h + '</div>';
  }

  // ── search ─────────────────────────────────────────────────────────
  function searchResults() {
    var q = query.trim().toLowerCase(), out = [];
    if (!q) return out;
    S.nav.forEach(function (n) {
      if (n.label.toLowerCase().indexOf(q) >= 0) out.push({ p: n.id, t: n.label, s: 'หน้า' });
      var d = S.pages[n.id];
      if (d && d.schema) d.schema.forEach(function (c) {
        var txt = [c.title, c.hint || ''].concat(c.fields.map(function (f) { return (f.label || '') + ' ' + (f.hint || ''); })).join(' ');
        if (txt.toLowerCase().indexOf(q) >= 0) out.push({ p: n.id, t: c.title, s: n.label });
      });
    });
    return out.slice(0, 12);
  }

  // ── frame ──────────────────────────────────────────────────────────
  function render() {
    if (!S) return;
    document.body.className = S.theme === 'light' ? 'light' : '';
    var p = S.page, n = count(), h = '';
    h += '<header id="hd" class="r"><span class="h2">Settings</span>' + (S.project ? '<span class="ch">' + esc(S.project) + '</span>' : '') + '<span class="sp"></span>' +
      '<label class="in" style="width:240px">' + I('search', 13) + '<input id="q" placeholder="ค้นหาการตั้งค่า…" value="' + esc(query) + '" aria-label="ค้นหาการตั้งค่า"></label>' +
      '<button class="ic" data-act="close" aria-label="ปิดหน้าต่าง" title="ปิด (Esc)">' + I('x') + '</button></header>';
    var res = searchResults();
    if (query.trim()) h += '<div class="sres cd" role="listbox">' + (res.length ? res.map(function (r) { return '<button data-goto="' + esc(r.p) + '"><span>' + esc(r.t) + '</span><span class="fa">' + esc(r.s) + '</span></button>'; }).join('') : '<div class="c" style="padding:10px"><span class="h2">ไม่พบผลค้นหา</span><span class="fa">ลองคำอื่น</span></div>') + '</div>';
    h += '<div id="sbody"><nav id="snav" class="c" aria-label="หมวดการตั้งค่า">';
    var last = '';
    S.nav.forEach(function (x) {
      if (x.section !== last) { h += '<span class="lb en" style="padding:10px 10px 4px">' + esc(x.section) + '</span>'; last = x.section; }
      var dirty = stage[x.id] && Object.keys(stage[x.id]).length;
      h += '<button class="nv' + (x.id === p ? ' on' : '') + '" data-goto="' + esc(x.id) + '">' + tile(x.id) + esc(x.label) + (dirty ? '<span class="dt wa" style="margin-left:auto" title="มีการแก้ที่ยังไม่บันทึก"></span>' : '') + '</button>';
    });
    var body = pageBody(p), two = GRID[p] && body.split('<div class="cd c"').length > 2;
    h += '</nav><main id="smain"' + (two ? ' class="g2"' : '') + '>' + body + '</main></div>';
    if (n > 0) {
      var pn = stage[p] ? Object.keys(stage[p]).length : 0;
      h += '<footer id="sft" class="r"><span class="r fa"><span class="dt wa"></span>แก้ไขแล้ว ' + n + ' จุด ยังไม่บันทึก</span><span class="sp"></span>' +
        '<button class="b g' + (pn ? '' : ' off') + '" data-act="revert"' + (pn ? '' : ' disabled') + '>คืนค่าที่แก้ในหน้านี้</button><button class="b" data-act="close">ยกเลิก</button><button class="b p" data-act="save">บันทึกและใช้ (' + n + ')</button></footer>';
    }
    var sy = document.getElementById('smain') ? document.getElementById('smain').scrollTop : 0;
    var hadQ = document.activeElement && document.activeElement.id === 'q', pos = hadQ ? document.activeElement.selectionStart : 0;
    $r.className = 'cp' + (S.theme === 'light' ? ' light' : '');
    $r.innerHTML = h;
    var m = document.getElementById('smain'); if (m) m.scrollTop = sy;
    if (hadQ) { var q = document.getElementById('q'); q.focus(); q.setSelectionRange(pos, pos); }
  }

  // ── events ─────────────────────────────────────────────────────────
  function gotoPage(id) { S.page = id; query = ''; send('page', { id: id }); render(); }
  document.addEventListener('click', function (e) {
    var t = e.target.closest('button'); if (!t) return;
    if (t.dataset.goto) return gotoPage(t.dataset.goto);
    if (t.dataset.set) { var a = t.dataset.set.split('|'); return setVal(a[0], a[1], JSON.parse(t.dataset.v)); }
    if (t.dataset.tog) { var b = t.dataset.tog.split('|'); return setVal(b[0], b[1], !cur(b[0], b[1])); }
    if (t.dataset.chk) {
      var c = t.dataset.chk.split('|'), list = (cur(c[0], c[1]) || []).slice(), i = list.indexOf(c[2]);
      if (i >= 0) list.splice(i, 1); else list.push(c[2]);
      return setVal(c[0], c[1], list.sort());
    }
    var act = t.dataset.act;
    if (act === 'close') send('close');
    else if (act === 'revert') { delete stage[S.page]; render(); }
    else if (act === 'save') send('save', { changes: stage });
    else if (act === 'pyact') send('act', { page: t.dataset.page, name: t.dataset.name, args: {} });
    else if (act === 'openQt') send('openQt', { page: t.dataset.page });
  });
  document.addEventListener('change', function (e) {
    var s = e.target.dataset && e.target.dataset.sel; if (!s) return;
    var a = s.split('|'); setVal(a[0], a[1], e.target.value);
  });
  document.addEventListener('input', function (e) { if (e.target.id === 'q') { query = e.target.value; render(); } });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') { if (query) { query = ''; render(); } else send('close'); }
  });

  // never let a dropped link/file navigate the page away
  document.addEventListener('dragover', function (e) { e.preventDefault(); });
  document.addEventListener('drop', function (e) { e.preventDefault(); });
  window.__set = function (state, keepStage) { S = state; if (!keepStage) stage = {}; render(); };
  // start the channel only after every p_*.js has registered its field types: a state pushed
  // earlier rendered the custom cards (knowledge/skills/...) as empty and never re-rendered
  function connect() { new QWebChannel(qt.webChannelTransport, function (ch) { bridge = ch.objects.Settings; bridge.ready(); }); }
  if (document.readyState === 'complete') connect(); else window.addEventListener('load', connect);
})();
