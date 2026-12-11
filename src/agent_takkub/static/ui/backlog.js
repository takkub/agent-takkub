// Backlog board (backlog_web.py). Display layer only: state in, commands out.
(function () {
  var bridge = null, S = null, $r = document.getElementById('root'), built = false, tmr = null;
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function I(n, sz) { return '<svg aria-hidden="true" width="' + (sz || 15) + '" height="' + (sz || 15) + '" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">' + (window.ICON_PATHS[n] || '') + '</svg>'; }
  function cmd(n, a) { bridge.command(n, JSON.stringify(a || {})); }
  var COLS = [['wait', 'รอ'], ['doing', 'กำลังทำ'], ['done', 'เสร็จ']];
  function chip(it) { return it.status === 'doing' ? 'ok' : it.status === 'blocked' ? 'er' : it.status === 'done' ? 'fl' : it.status === 'todo' ? '' : 'wa'; }

  function card(it, sel) {
    return '<button class="cd in2 bc' + (sel === it.id ? ' sel' : '') + (it.col === 'done' ? ' dn' : '') + '" data-id="' + esc(it.id) + '">' +
      '<span class="tt">' + esc(it.title) + '</span>' +
      '<span class="r w" style="gap:6px">' + (it.order ? '<span class="ch fl">' + it.order + '</span>' : '') +
      '<span class="ch ' + chip(it) + '">' + esc(it.status_label) + '</span>' +
      (it.sev === 'high' ? '<span class="ch er">HIGH</span>' : it.sev === 'low' ? '<span class="ch">LOW</span>' : '') +
      (it.customer ? '<span class="ch wa">ลูกค้า</span>' : '') +
      '<span class="fa mo sp" style="text-align:right">' + esc(it.age) + '</span></span>' +
      (it.sub ? '<span class="sb' + (it.sub_reason ? ' rs' : '') + '">' + esc(it.sub) + '</span>' : '') + '</button>';
  }

  function board() {
    var keep = {}, i;
    [].forEach.call(document.querySelectorAll('.col'), function (c) { keep[c.getAttribute('data-col')] = c.querySelector('.cl').scrollTop; });
    var h = COLS.map(function (c) {
      var its = S.items.filter(function (x) { return x.col === c[0]; });
      return '<div class="col" data-col="' + c[0] + '"><span class="lb">' + c[1] + ' · ' + its.length + '</span><div class="cl">' +
        (its.length ? its.map(function (x) { return card(x, S.selected && S.selected.id); }).join('') : '<div class="emp">ไม่มีงาน</div>') + '</div></div>';
    }).join('');
    document.getElementById('board').innerHTML = h;
    for (i in keep) { var el = document.querySelector('.col[data-col="' + i + '"] .cl'); if (el) el.scrollTop = keep[i]; }
  }

  function side() {
    var el = document.getElementById('side'), s = S.selected;
    if (!s) { el.style.display = 'none'; el.innerHTML = ''; return; }
    var it = S.items.filter(function (x) { return x.id === s.id; })[0]; if (!it) { el.style.display = 'none'; return; }
    el.style.display = 'flex';
    var sc = el.querySelector('.dtx'), top = sc ? sc.scrollTop : 0;
    el.innerHTML = '<div class="r w" style="gap:6px"><span class="ch mo">#' + esc(it.id) + '</span><span class="sp"></span><span class="ch ' + chip(it) + '">' + esc(it.status_label) + '</span>' +
      '<span class="ch ' + (it.sev === 'high' ? 'er' : '') + '">' + esc(it.sev.toUpperCase()) + '</span>' + (it.customer ? '<span class="ch wa">ลูกค้า</span>' : '') +
      '<button class="ic hv" aria-label="ปิดรายละเอียด" data-cmd="deselect">' + I('x') + '</button></div>' +
      '<span class="h2" style="word-break:break-word">' + esc(it.title) + '</span>' +
      '<div class="cd in2 mg">' + s.meta.map(function (m) { return '<span class="c" style="gap:2px"><span class="lb">' + esc(m[0]) + '</span><span class="v">' + esc(m[1]) + '</span></span>'; }).join('') + '</div>' +
      '<span class="lb">รายละเอียด / ข้อสังเกต</span><div class="cd in2 dtx">' + esc(s.detail) + '</div>' +
      '<div class="r"><button class="b" data-quick="defer">' + I('clip') + 'พักไว้</button><button class="b" data-quick="done">' + I('check') + 'เสร็จแล้ว</button><span class="sp"></span>' +
      '<button class="b p" data-cmd="confirm">' + I('send') + 'สั่งทำใบนี้</button></div>';
    var n = el.querySelector('.dtx'); if (n) n.scrollTop = top;
  }

  function foot() {
    document.getElementById('ft').innerHTML = '<button class="chk" role="checkbox" aria-checked="' + S.order_mode + '" data-order="1"><span class="cb' + (S.order_mode ? ' on' : '') + '">' + (S.order_mode ? I('check', 12) : '') + '</span>โหมดเลือกลำดับงาน</button>' +
      '<span class="fa" style="color:var(--sel)">' + esc(S.pick_label) + '</span><span class="sp"></span>' +
      '<button class="b" data-cmd="close">ปิด</button><button class="b p' + (S.ok_enabled ? '' : ' off') + '"' + (S.ok_enabled ? '' : ' disabled') + ' data-cmd="confirm">' + esc(S.ok_text) + '</button>';
  }

  function build() {
    $r.innerHTML = '<div id="hd" class="r"><span class="h2">Backlog · <span id="pj"></span></span><span class="fa" id="pg"></span><span class="bar"><i id="pgb"></i></span><span class="sp"></span>' +
      '<label class="in">' + I('search', 13) + '<input id="q" placeholder="ค้นหาชื่องาน หรือ #id…" aria-label="ค้นหา"></label>' +
      '<button class="b p s" data-cmd="add">' + I('plus', 13) + 'เพิ่มงาน</button><button class="ic bd" aria-label="ปิด" data-cmd="close">' + I('x') + '</button></div>' +
      '<div id="bd"><div id="board"></div><div id="side" style="display:none"></div></div><div id="ft" class="r"></div>';
    built = true;
  }

  function render() {
    $r.className = 'cp' + (S.theme === 'light' ? ' light' : '');
    document.body.className = S.theme === 'light' ? 'light' : '';
    if (!built) build();
    document.getElementById('pj').textContent = S.project;
    document.getElementById('pg').textContent = S.done + '/' + S.total + ' เสร็จ (' + S.pct + '%)';
    document.getElementById('pgb').style.width = S.pct + '%';
    board(); side(); foot();
  }

  document.addEventListener('click', function (e) {
    var t = e.target.closest('[data-id],[data-cmd],[data-quick],[data-order]'); if (!t || t.disabled) return;
    if (t.hasAttribute('data-id')) cmd('select', { id: t.getAttribute('data-id') });
    else if (t.hasAttribute('data-quick')) cmd('quick', { verb: t.getAttribute('data-quick') });
    else if (t.hasAttribute('data-order')) cmd('order', { on: !S.order_mode });
    else cmd(t.getAttribute('data-cmd'));
  });
  document.addEventListener('input', function (e) {
    if (e.target.id !== 'q') return;
    clearTimeout(tmr); var v = e.target.value; tmr = setTimeout(function () { cmd('search', { text: v }); }, 120);
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') { e.preventDefault(); cmd('close'); } });
  // never let a dropped link/file navigate the page away
  document.addEventListener('dragover', function (e) { e.preventDefault(); });
  document.addEventListener('drop', function (e) { e.preventDefault(); });
  window.__set = function (st) { S = st; render(); };
  new QWebChannel(qt.webChannelTransport, function (ch) { bridge = ch.objects.Backlog; bridge.ready(); });
})();
