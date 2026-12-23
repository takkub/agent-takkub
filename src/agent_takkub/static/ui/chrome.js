/* Main-window chrome (project rail, pane tabs, pane header, composer, Tasks
   panel, bottom bar). Markup/classes mirror the approved mockup (snip_main.py);
   data comes from Python via window.setState, commands go back through the
   `Cockpit` QWebChannel object. Nothing here owns state that matters: every
   action calls an existing Qt handler. */
(function () {
  'use strict';
  var S = null;                 // last state from Python
  var bridge = null;            // QWebChannel "Cockpit"
  var U = { pop: null, pal: null, drawer: false, qsel: {}, qkey: '', files: false };
  var cache = {};               // container id -> last html
  var $ = function (id) { return document.getElementById(id); };

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function I(name, size) {
    size = size || 15;
    return '<svg aria-hidden="true" width="' + size + '" height="' + size + '" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">' + (window.ICON_PATHS[name] || '') + '</svg>';
  }
  function put(id, html) {
    if (cache[id] === html) return false;
    cache[id] = html;
    $(id).innerHTML = html;
    return true;
  }
  function send(name, args) {
    if (bridge) bridge.command(name, JSON.stringify(args || {}));
  }
  function role(label, color) {
    return '<span class="r" style="gap:7px;font-weight:600"><span class="rl" style="background:' + esc(color) + '"></span><span class="rn" style="--rc:' + esc(color) + '">' + esc(label) + '</span></span>';
  }
  // stable colour per project name
  var TINTS = ['blue', 'violet', 'teal', 'amber', 'pink', 'green'];
  function tint(name) {
    var n = 0; for (var i = 0; i < String(name).length; i++) n = (n * 31 + String(name).charCodeAt(i)) >>> 0;
    return TINTS[n % TINTS.length];
  }
  function pctVar(p) { return p > 85 ? 'var(--err)' : p >= 60 ? 'var(--warn)' : 'var(--ok)'; }
  function ico(name, colour, size) { return '<span class="ico" style="color:var(--c-' + colour + ')">' + I(name, size || 13) + '</span>'; }

  // ── layout mode ───────────────────────────────────────────────────
  function mode() {
    var w = window.innerWidth;
    return { railNarrow: w < 1100 || (S && S.railCollapsed), drawer: w < 1200 };
  }

  // ── drag handles (rail / Tasks) ───────────────────────────────────
  var LIM = { rail: [56, 420, 232], tasks: [260, 640, 300] };
  function clampW(k, v) { return Math.max(LIM[k][0], Math.min(LIM[k][1], Math.round(v))); }
  function placeGutters() {
    var m = mode(), r = $('rail').getBoundingClientRect(), t = $('tasks').getBoundingClientRect();
    var gr = $('gr'), gt = $('gt');
    gr.style.display = m.railNarrow ? 'none' : 'block'; gr.style.left = (r.right - 4) + 'px';
    var tv = $('tasks').style.display !== 'none';
    gt.style.display = tv ? 'block' : 'none'; gt.style.left = (t.left - 3) + 'px';
  }
  (function () {
    var cur = null;
    document.addEventListener('mousedown', function (e) {
      var g = e.target.closest && e.target.closest('.gut'); if (!g) return;
      var k = g.dataset.split, el = $(k === 'rail' ? 'rail' : 'tasks');
      cur = { k: k, g: g, x: e.clientX, w: el.getBoundingClientRect().width }; g.classList.add('drag'); e.preventDefault();
    });
    document.addEventListener('mousemove', function (e) {
      if (!cur) return;
      var d = e.clientX - cur.x, w = clampW(cur.k, cur.k === 'rail' ? cur.w + d : cur.w - d);
      U[cur.k === 'rail' ? 'railW' : 'tasksW'] = w;
      $(cur.k === 'rail' ? 'rail' : 'tasks').style.width = w + 'px'; placeGutters();
    });
    document.addEventListener('mouseup', function () {
      if (!cur) return;
      var k = cur.k; cur.g.classList.remove('drag'); cur = null;
      var a = {}; a[k] = U[k === 'rail' ? 'railW' : 'tasksW']; send('setLayout', a); reportSlot();
    });
    document.addEventListener('dblclick', function (e) {
      var g = e.target.closest && e.target.closest('.gut'); if (!g) return;
      var k = g.dataset.split, a = {}; U[k === 'rail' ? 'railW' : 'tasksW'] = LIM[k][2]; a[k] = LIM[k][2];
      renderAll(); send('setLayout', a);
    });
  })();

  // ── rail ──────────────────────────────────────────────────────────
  function renderRail() {
    var m = mode(), h;
    var rail = $('rail');
    rail.style.width = m.railNarrow ? '56px' : clampW('rail', U.railW || (S && S.railW) || 232) + 'px';
    rail.style.padding = m.railNarrow ? '10px' : '12px';
    rail.style.gap = m.railNarrow ? '8px' : '10px';
    rail.style.alignItems = m.railNarrow ? 'center' : 'stretch';
    if (m.railNarrow) {
      h = '<button class="ic bd" data-act="overview" aria-label="ภาพรวมทุกโปรเจค" title="ภาพรวมทุกโปรเจค">' + I('grid') + '</button><span class="hr" style="width:100%"></span>';
      S.projects.forEach(function (p) {
        var dot = p.need ? '<span class="dt wa" style="position:absolute;right:-2px;top:-2px"></span>' : '';
        var sel = p.active ? 'border:2px solid var(--sel)' : '';
        h += '<button class="av t-' + tint(p.name) + '" data-act="switchProject" data-index="' + p.index + '" data-ctx="' + p.index + '" style="width:36px;height:36px;position:relative;cursor:pointer;' + sel + '" aria-label="โปรเจค ' + esc(p.name) + '" title="' + esc(p.name) + '">' + esc(p.ini) + dot + '</button>';
      });
      h += '<span class="sp"></span><button class="ic" data-act="webscanOpen" aria-label="สแกนเว็บ" title="สแกนความปลอดภัยเว็บ (Nikto)">' + I('search') + '</button>' + tunnelDot(S.nav || {}) + '<button class="ic bd" data-act="newProject" data-anchor="newProject" aria-label="New project" title="New project">' + I('plus') + '</button><button class="ic" data-act="railToggle" aria-label="ขยายแถบ" title="ขยายแถบ">' + I('side') + '</button>';
    } else {
      h = '<button class="b" data-act="overview" style="justify-content:flex-start;width:100%">' + I('grid') + 'ภาพรวมทุกโปรเจค</button>' +
        '<div class="r" style="margin-top:6px"><span class="lb">โปรเจค</span>' + tunnelDot(S.nav || {}) + '<span class="sp"></span>' + ((S.nav || {}).pmOpen ? '<button class="ic" data-act="pmClose" aria-label="ปิด PM" title="ปิด PM (ปิด session ของ PM — เปิดใหม่ได้ทุกเมื่อ)">' + I('x', 13) + '</button>' : '') + '<button class="ic" data-act="newProject" data-anchor="newProject" aria-label="เพิ่มโปรเจค" title="เพิ่มโปรเจค">' + I('plus') + '</button></div><div class="c scroll" style="gap:2px;flex:0 1 auto;max-height:42%">';
      S.projects.forEach(function (p) {
        var tail = p.need ? '<span class="st wa">รอคุณ ' + p.need + '</span>' : '';
        h += '<button class="nv' + (p.active ? ' on' : '') + '" data-act="switchProject" data-index="' + p.index + '" data-ctx="' + p.index + '" style="height:46px"><span class="av t-' + tint(p.name) + '">' + esc(p.ini) + '</span>' +
          '<span class="c sp" style="gap:0;min-width:0"><span class="ellip">' + esc(p.name) + '</span><span class="me ellip">' + esc(p.sub) + (p.ctx == null ? '' : ' · context ' + p.ctx + '%') + '</span></span>' + tail + '</button>';
      });
      var pend = (S.nav || {}).pending || [];
      if (pend.length) {
        h += '</div><div class="c" style="gap:2px;margin-top:6px;max-height:96px;overflow:auto"><span class="lb">โปรเจคอื่นที่มี task ค้าง</span>' + pend.map(function (t, i) { return '<button class="b s g" data-act="pending" data-i="' + i + '" style="justify-content:flex-start;flex:none" title="เปิดโปรเจคนี้"><span class="ellip">' + esc(t) + '</span></button>'; }).join('');
      }
      h += '</div><div class="r" style="margin-top:6px"><span class="lb sp">ไฟล์</span><button class="ic" data-act="filesToggle" aria-expanded="' + U.files + '" aria-label="' + (U.files ? 'ซ่อนไฟล์' : 'แสดงไฟล์') + '" title="' + (U.files ? 'ซ่อนไฟล์ของโปรเจค' : 'แสดงไฟล์ของโปรเจค') + '"><span style="display:inline-flex;transform:rotate(' + (U.files ? '0' : '-90') + 'deg)">' + I('down', 13) + '</span></button></div>' +
        (U.files ? '<div id="fslot" class="ftree scroll" data-anchor="files" role="tree" aria-label="ไฟล์ของโปรเจค">' + fileTree(S.files || []) + '</div>' : '<span class="sp"></span>') +
        '<button class="b" data-act="newProject" style="width:100%;justify-content:center">' + I('plus') + 'New project</button>' +
        '<button class="b g" data-act="webscanOpen" style="width:100%;justify-content:center" title="สแกนความปลอดภัยเว็บด้วย Nikto">' + I('search') + 'สแกนเว็บ</button>' +
        '<button class="b g" data-act="railToggle" style="width:100%;justify-content:center">' + I('side') + 'ย่อแถบ</button>';
    }
    var tree = document.getElementById('fslot'), sc = tree ? tree.scrollTop : 0;
    if (put('rail', h) && sc && document.getElementById('fslot')) document.getElementById('fslot').scrollTop = sc;
  }

  function tunnelDot(nv) {
    var c = nv.tunnel === 'running' ? ' ok' : nv.tunnel === 'error' ? ' er' : '';
    return '<span class="dt' + c + '" role="img" aria-label="' + esc(nv.tunnelTip || 'Tunnel') + '" title="' + esc(nv.tunnelTip || '') + '" style="flex:none"></span>';
  }

  var KIND = { py: 'blue', js: 'amber', jsx: 'amber', ts: 'amber', tsx: 'amber', mjs: 'amber', cjs: 'amber', md: 'teal', json: 'violet', yml: 'violet', yaml: 'violet', toml: 'violet', png: 'pink', jpg: 'pink', jpeg: 'pink', gif: 'pink', svg: 'pink', webp: 'pink', ico: 'pink' };
  function fileTree(rows) {
    if (!rows.length) return '<span class="me" style="padding:4px 8px">ไม่มีไฟล์ให้แสดง</span>';
    return rows.map(function (r) {
      var pad = 'padding-left:' + (4 + r.depth * 12) + 'px';
      if (r.kind === 'loading') return '<span class="tr me" style="' + pad + ';cursor:default"><span class="tw"></span>กำลังอ่าน…</span>';
      var branch = r.kind === 'root' || r.kind === 'dir' || r.kind === 'header';
      var icon;
      if (r.kind === 'root') icon = ico('git', 'violet', 14);
      else if (r.kind === 'header') icon = ico('sync', 'violet', 14);
      else if (r.kind === 'dir') icon = ico('folder', 'amber', 14);
      else {
        var ext = (/\.([a-z0-9]+)$/i.exec(r.path || r.name) || [])[1];
        var c = KIND[String(ext || '').toLowerCase()];
        icon = '<span class="ico" style="color:' + (c ? 'var(--c-' + c + ')' : 'var(--tx3)') + '">' + I('file', 14) + '</span>';
      }
      var dim = r.name.charAt(0) === '.' ? ' dim' : '';
      return '<button class="tr' + (r.sel ? ' sel' : '') + dim + (r.kind === 'root' || r.kind === 'header' ? ' hd' : '') + '" role="treeitem"' + (branch ? ' aria-expanded="' + r.open + '"' : '') +
        ' data-act="fnode" data-id="' + r.id + '" data-kind="' + r.kind + '" data-path="' + esc(r.path) + '" style="' + pad + '" title="' + esc(r.path || r.name) + '">' +
        '<span class="tw">' + (branch ? I(r.open ? 'down' : 'right', 11) : '') + '</span>' + icon + '<span class="ellip"' + (r.color ? ' style="color:' + esc(r.color) + '"' : '') + '>' + esc(r.name) + '</span></button>';
    }).join('');
  }

  // ── pane tabs ─────────────────────────────────────────────────────
  function renderTabs() {
    var m = mode(), h = '';
    if (S.waitingTotal > 0) {
      h += '<button class="b s" data-act="jumpWaiting" title="ไปที่ pane ที่รอคำตอบถัดไป (Ctrl+Shift+A)" style="border-color:var(--warn);color:var(--warn)">' + I('warn', 13) + 'ต้องตอบ · ' + S.waitingTotal + '</button>';
    }
    h += '<div class="tscr">';
    S.panes.forEach(function (p, i) {
      var cls = p.current ? ' on' : '';
      if (p.status === 'waiting') cls += ' wa'; else if (p.status === 'error') cls += ' er';
      var st = '';
      if (p.statusText) st = '<span class="st ' + (p.status === 'waiting' ? 'wa' : p.status === 'error' ? 'er' : 'ok') + '">' + esc(p.statusText) + '</span>';
      var model = (!m.railNarrow || !m.drawer || true) && p.model && !(m.drawer && window.innerWidth < 1100) ? '<span class="me">' + esc(p.model) + '</span>' : '';
      var key = i < 9 ? ' (Ctrl+Shift+' + (i + 1) + ')' : '';
      h += '<button class="pt' + cls + '" data-act="switchPane" data-role="' + esc(p.role) + '"' + (p.current ? ' style="border-bottom-color:' + esc(p.color) + '"' : '') + ' title="' + esc(p.provider || p.label) + key + '"><span class="rl" style="background:' + esc(p.color) + '"></span>' + esc(p.label) + model + st + '</button>';
    });
    h += '</div><button class="ic" data-act="newPane" aria-label="เปิด pane ใหม่ (Shell)" title="เปิด pane ใหม่ (Shell)">' + I('plus') + '</button><span class="sp"></span>';
    if (S.viewMode) {
      var seg = function (m, label, tip) { return '<button class="' + (S.viewMode === m ? 'on' : '') + '" data-act="viewMode" data-mode="' + m + '" aria-pressed="' + (S.viewMode === m) + '" title="' + tip + ' (Ctrl+Shift+O)">' + label + '</button>'; };
      h += '<span class="sg" role="group" aria-label="รูปแบบมุมมอง">' + seg('text', 'ข้อความ', 'มุมมอง terminal') + seg('3d', '3D', 'ออฟฟิศ 3D') + seg('pip', 'ย่อ', 'terminal พร้อมออฟฟิศ 3D กรอบเล็ก') + '</span>';
    }
    if (m.drawer) {
      var n = (S.tasks.total || 0) + ((S.tasks.questions || []).length);
      h += '<button class="b s" data-act="drawerToggle" title="แผง Tasks (Ctrl+Shift+T)">' + I('list', 13) + 'Tasks · ' + n + '</button>';
    }
    if (put('tabs', h)) fitTabs();
  }
  // forces a layout: only when the tabs or their width changed, not every push
  function fitTabs() {
    var tscr = document.querySelector('#tabs .tscr');
    if (tscr) { tscr.classList.remove('tight'); if (tscr.scrollWidth > tscr.clientWidth) tscr.classList.add('tight'); }
    var on = document.querySelector('#tabs .pt.on'); if (on && on.scrollIntoView) on.scrollIntoView({ inline: 'nearest', block: 'nearest' });
  }
  if (window.ResizeObserver) new ResizeObserver(fitTabs).observe($('tabs'));

  // ── office 3D (loaded only when first entered) ────────────────────
  var officeLoad = null;
  function loadOffice() {
    if (officeLoad) return officeLoad;
    var css = document.createElement('link');
    css.rel = 'stylesheet'; css.href = 'office3d.css';
    document.head.appendChild(css);
    officeLoad = ['../vendor/three/three.min.js', '../vendor/three/OrbitControls.js', 'office3d_live.js', 'office3d_fun.js', 'office3d.js'].reduce(function (p, src) {
      return p.then(function () {
        return new Promise(function (ok, bad) {
          var el = document.createElement('script');
          el.src = src; el.onload = ok; el.onerror = function () { bad(new Error(src)); };
          document.body.appendChild(el);
        });
      });
    }, Promise.resolve()).then(function () {
      Office.hooks.onTerminal = function (r) { send('viewMode', { mode: 'text' }); send('switchPane', { role: r }); };
      Office.hooks.onReady = function (info) { send('officeReady', info); };
      Office.hooks.onPerf = function (info) { send('officePerf', info); };
      Office.hooks.onCommand = send;
      // the real question card lives under the scene: bring it forward
      Office.hooks.onAnswer = function () {
        var box = $('qcard'), o = box.querySelector('.qopt');
        box.scrollIntoView({ block: 'nearest' });
        if (o) o.focus();
        box.classList.add('flash'); setTimeout(function () { box.classList.remove('flash'); }, 1600);
      };
      Office.hooks.onDraft = function (text) { var t = $('ta'); t.value = t.value ? t.value + '\n' + text : text; t.focus(); fit(); };
      Office.hooks.onFail = function (msg) { window.toast(msg); send('viewMode', { mode: 'text' }); };
    });
    return officeLoad;
  }
  function renderOffice() {
    if (S.viewMode !== '3d' || !S.office) { if (window.Office) Office.hide(); return; }
    loadOffice().then(function () {
      if (S.viewMode === '3d' && S.office) Office.show($('slot'), S.office, S.theme !== 'light');
    }).catch(function (e) { console.error(e); window.toast('โหลดมุมมอง 3D ไม่ได้'); send('viewMode', { mode: 'text' }); });
  }

  // ── pane header ───────────────────────────────────────────────────
  function renderHdr() {
    var hd = S.header, h = '';
    if (!hd) { $('hdr').style.display = 'none'; return; }
    $('hdr').style.display = '';
    var chip = '';
    if (!hd.hasSession) chip = '<span class="ch"><span class="dt"></span>ยังไม่เริ่ม</span><button class="b s" data-act="paneAction" data-action="spawn">Spawn</button>';
    else if (hd.status === 'running') chip = '<span class="ch in"><span class="dt" style="background:var(--info)"></span>' + esc(hd.statusText.replace(' ', ' · ')) + '</span>';
    else if (hd.status === 'waiting') chip = '<span class="ch wa"><span class="dt wa"></span>รอคำตอบ</span>';
    else if (hd.status === 'error') chip = '<span class="ch er"><span class="dt er"></span>ล้มเหลว</span>';
    else if (hd.status === 'exited') chip = '<span class="ch wa"><span class="dt wa"></span>ออกแล้ว</span><button class="b s" data-act="paneAction" data-action="spawn">Spawn</button>';
    else chip = '<span class="ch ok"><span class="dt ok"></span>พร้อม</span>';
    if (hd.locked) chip += '<span class="ch" title="ล็อกการพิมพ์ใน pane — พิมพ์ผ่านช่องข้างล่าง">ล็อกการพิมพ์</span>';
    if (hd.note) chip += '<span class="me ellip" style="min-width:0;max-width:240px" title="' + esc(hd.note) + '">' + esc(hd.note) + '</span>';
    var usage = '';
    if (hd.usageText) {
      usage = '<span class="me mo">' + esc(hd.usageText) + '</span>' + (hd.usagePct != null ? '<span class="bar" style="width:70px"><i style="width:' + Math.min(100, hd.usagePct) + '%"></i></span>' : '');
    }
    var h2 = role(hd.label, hd.color) + '<span class="mu">' + esc(hd.project) + '</span>' + (hd.provider ? '<span class="me mo">' + esc(hd.provider) + '</span>' : '') + chip +
      '<span class="sp"></span>' + usage +
      '<button class="ic" data-act="paneAction" data-action="scrollBottom" aria-label="เลื่อนลงล่างสุด" title="เลื่อนลงล่างสุด">' + I('bottom') + '</button>' +
      '<button class="ic" data-act="palette" aria-label="ค้นหาโปรเจค pane การตั้งค่า" title="ค้นหาโปรเจค / pane / การตั้งค่า (Ctrl+K)">' + I('search') + '</button>' +
      '<button class="ic" data-act="moreMenu" aria-label="เพิ่มเติม: ส่งออก ล้างหน้าจอ ขนาดตัวอักษร" title="เพิ่มเติม">' + I('more') + '</button>' +
      '<button class="ic" data-act="closePane" data-role="' + esc(hd.role) + '" aria-label="ปิด pane" title="ปิด pane">' + I('x') + '</button>';
    put('hdr', h2);
  }

  // ── composer ──────────────────────────────────────────────────────
  function renderComposer() {
    var c = S.composer, comp = $('comp');
    if (!c) { comp.style.display = 'none'; return; }
    comp.style.display = '';
    var ta = $('ta');
    if (ta.placeholder !== c.placeholder) ta.placeholder = c.placeholder;
    ta.style.fontSize = c.fontPt ? Math.round(c.fontPt * 4 / 3) + 'px' : '';
    var chips = '';
    (c.attachments || []).forEach(function (a) {
      chips += '<span class="ch fl">' + I('clip', 12) + esc(a.name) + '<button data-act="removeAttachment" data-path="' + esc(a.path) + '" aria-label="ลบไฟล์แนบ" style="border:0;background:transparent;color:var(--tx3);padding:0;cursor:pointer">×</button></span>';
    });
    chips += '<span class="sp"></span>' + (c.status ? '<span class="fa" style="color:var(--warn)">' + esc(c.status) + '</span>' : (mode().drawer ? '' : '<span class="me hint">Enter ส่ง · Shift+Enter ขึ้นบรรทัด</span>'));
    put('chips', chips);
    var q = c.question;
    $('qcard').style.display = q ? '' : 'none';
    $('inrow').style.display = q ? 'none' : '';
    $('chips').style.display = q ? 'none' : '';
    if (q) renderQuestion(q); else put('qcard', '');
    var on = c.keysOn ? ' style="border-color:var(--sel);background:var(--selbg)"' : '';
    put('inbtns',
      '<button class="ic bd" data-act="attach" aria-label="แนบไฟล์" title="แนบไฟล์/รูป">' + I('clip') + '</button>' +
      '<button class="ic bd" data-act="keysMode" aria-pressed="' + (c.keysOn ? 'true' : 'false') + '" aria-label="สลับโหมด CLI" title="พิมพ์ลง terminal ตรง (โหมด CLI)"' + on + '>' + I('kbd') + '</button>' +
      '<button class="b p" data-act="sendNow" title="ส่ง (Enter)">' + I('send') + 'ส่ง</button>');
  }

  function renderQuestion(qs) {
    var key = JSON.stringify(qs);
    if (U.qkey !== key) { U.qkey = key; U.qsel = {}; }
    // mockup "Lead ถามคุณ": option cards, nothing preselected, send enabled only once every question has an answer
    var allDone = qs.every(function (q, qi) { return (U.qsel[qi] || []).length > 0; });
    var h = '<div class="cd in2 c" role="group" aria-label="Lead ถามคุณ" style="gap:10px;border:1px solid var(--warn)"><span class="st wa">Lead ถามคุณ</span>';
    qs.forEach(function (q, qi) {
      var multi = !!q.multiSelect;
      h += '<div class="c" style="gap:6px"><div style="font-weight:600">' + esc(q.prompt) + (qs.length > 1 ? ' <span class="fa">(' + (qi + 1) + '/' + qs.length + ')</span>' : '') + (multi ? ' <span class="fa">· เลือกได้หลายข้อ</span>' : '') + '</div>';
      (q.options || []).forEach(function (o) {
        var sel = (U.qsel[qi] || []).indexOf(o.index) >= 0, rec = /recommended|แนะนำ/i.test(o.label || ''), lab = String(o.label || '').replace(/\s*\((recommended|แนะนำ)\)\s*/i, '');
        h += '<button class="qopt" data-act="qpick" data-q="' + qi + '" data-o="' + o.index + '" data-multi="' + (multi ? 1 : 0) + '" role="' + (multi ? 'checkbox' : 'radio') + '" aria-checked="' + sel + '" style="display:flex;align-items:flex-start;gap:10px;width:100%;text-align:left;color:inherit;padding:10px 12px;border-radius:10px;cursor:pointer;border:1px solid ' + (sel ? 'var(--sel)' : 'var(--bd)') + ';background:' + (sel ? 'var(--selbg)' : 'var(--panel2)') + '"><span class="cb' + (sel ? ' on' : '') + (multi ? '' : ' rd') + '">' + (sel && multi ? I('check', 11) : '') + '</span><span class="c sp" style="gap:0"><span class="r" style="font-weight:600;gap:6px">' + esc(lab) + (rec ? '<span class="ch">Lead แนะนำ</span>' : '') + '</span>' + (o.description ? '<span class="fa">' + esc(o.description) + '</span>' : '') + '</span></button>';
      });
      h += '</div>';
    });
    h += '<div class="r"><span class="me sp">' + (allDone ? '' : 'เลือกคำตอบก่อนจึงส่งได้') + '</span><button class="b s" data-act="answerInTerminal">ตอบใน terminal แทน</button><button class="b s p' + (allDone ? '' : ' off') + '" data-act="answerSend"' + (allDone ? '' : ' disabled') + '>ส่งคำตอบ</button></div></div>';
    put('qcard', h);
  }

  // ── tasks panel ───────────────────────────────────────────────────
  function tasksVisible() { return mode().drawer ? U.drawer : S.tasksOpen; }

  function renderTasks() {
    var el = $('tasks'), m = mode();
    var vis = tasksVisible();
    el.style.display = vis ? 'flex' : 'none';
    el.className = m.drawer ? 'drawer' : '';
    el.style.width = clampW('tasks', U.tasksW || (S && S.tasksW) || 300) + 'px';
    el.style.padding = '12px';
    el.style.gap = '10px';
    if (m.drawer) el.setAttribute('data-hole', ''); else el.removeAttribute('data-hole');
    if (!vis) { cache.tasks = ''; return; }
    var T = S.tasks, tab = S.tasksTab, h = '';
    h += '<div class="r"><span class="h2 sp">Tasks</span><button class="ic" data-act="tasksClose" aria-label="ปิดแผง Tasks" title="ปิดแผง Tasks (Ctrl+Shift+T)">' + I('x') + '</button></div>';
    h += '<div class="sg" style="align-self:flex-start">' + [['backlog', 'Backlog'], ['git', 'Git'], ['logs', 'Logs']].map(function (t) {
      return '<button data-act="tasksTab" data-tab="' + t[0] + '" class="' + (tab === t[0] ? 'on' : '') + '">' + t[1] + '</button>';
    }).join('') + '</div><div class="c scroll sp" style="gap:10px">';
    if (tab === 'backlog') {
      var qs = T.questions || [];
      if (qs.length) {
        h += '<span class="lb" style="color:var(--warn)">ต้องตอบ · ' + qs.length + '</span>';
        qs.forEach(function (q) {
          h += '<div class="cd in2 c" style="gap:8px;border:1px solid var(--warn)"><div class="r">' + role(q.label, q.color) + '<span class="sp"></span><span class="st wa">รอคำตอบ</span></div><div class="ttl q6">' + esc(q.text) + '</div><div class="r"><span class="sp"></span><button class="b s" data-act="goPane" data-role="' + esc(q.role) + '">ไปที่ pane</button>' + (q.inCard ? '<button class="b s p" data-act="answerFocus" data-role="' + esc(q.role) + '">ตอบ</button>' : '') + '</div></div>';
        });
      }
      (T.groups || []).forEach(function (g) {
        h += '<span class="lb">' + esc(g.label) + ' · ' + g.count + '</span>';
        g.items.forEach(function (it) {
          h += '<button class="cd in2 c' + (g.cls ? ' k-' + g.cls : '') + '" data-act="backlogDialog"' + (g.key === 'done' ? '' : ' draggable="true" data-task="' + esc(it.title) + '"') + ' style="gap:8px;text-align:left;color:inherit;cursor:pointer"><div class="ttl" style="font-weight:500">' + esc(it.title) + '</div><div class="r w"><span class="ch ' + g.cls + '">' + esc(g.label) + '</span><span class="sp"></span>' + (it.who ? '<span class="who ellip" style="max-width:60%">' + (it.whoColor ? role(it.who.charAt(0).toUpperCase() + it.who.slice(1), it.whoColor) : '<span class="me">' + esc(it.who) + '</span>') + '</span>' : '') + '</div></button>';
        });
      });
      if (!qs.length && !(T.groups || []).length) {
        h += '<div class="c" style="flex:1;align-items:center;justify-content:center;gap:8px;text-align:center"><span style="color:var(--tx3)">' + I('list', 26) + '</span><span class="h2">ยังไม่มีงานใน Backlog</span><span class="fa">งานที่สั่งให้ทีมทำจะมาอยู่ที่นี่</span></div>';
      }
    } else if (tab === 'git') {
      var g = T.git || {};
      if (!g.repos) h += '<div class="c" style="gap:14px;padding-top:6px"><span class="sk"></span><span class="sk" style="width:70%"></span><span class="sk" style="width:50%"></span><span class="me">กำลังอ่าน git…</span></div>';
      else if (g.error) h += '<div class="cd in2 r" style="border:1px solid var(--err)"><span style="color:var(--err)">' + I('warn') + '</span><div class="c sp" style="gap:0"><span style="font-weight:600">อ่าน git ไม่ได้</span><span class="fa">' + esc(g.error) + '</span></div><button class="b s" data-act="tasksTab" data-tab="git">ลองอีกครั้ง</button></div>';
      else if (!g.repos.length) h += '<div class="c" style="flex:1;align-items:center;justify-content:center;gap:8px;text-align:center"><span class="h2">ไม่พบ repo ของโปรเจคนี้</span></div>';
      else g.repos.forEach(function (r) {
        h += '<div class="cd in2 c" style="gap:6px"><div class="r"><span style="font-weight:600">' + esc(r.key) + '</span><span class="sp"></span><span class="me mo">' + esc(r.branch) + '</span></div><div class="r w"><span class="ch' + (r.dirty ? ' wa' : ' ok') + '">' + (r.dirty ? 'แก้ ' + r.dirty : 'สะอาด') + '</span>' + (r.ahead ? '<span class="ch">↑' + r.ahead + '</span>' : '') + (r.behind ? '<span class="ch">↓' + r.behind + '</span>' : '') + '</div>' + (r.error ? '<span class="fa" style="color:var(--err)">' + esc(r.error) + '</span>' : '') + (r.commits || []).map(function (c) { return '<span class="me mo ellip">' + esc(c) + '</span>'; }).join('') + '</div>';
      });
    } else {
      var lines = T.logs || [];
      h += lines.length ? lines.map(function (l) { return '<div class="logline">' + esc(l) + '</div>'; }).join('') : '<span class="me">ยังไม่มี event</span>';
    }
    h += '</div><button class="b" data-act="backlogDialog" style="justify-content:center">' + I('plus') + 'เพิ่มงาน</button>';
    var changed = put('tasks', h);
    if (changed && tab === 'logs') { var sc = el.querySelector('.scroll'); if (sc) sc.scrollTop = sc.scrollHeight; }
  }

  // ── bottom bar ────────────────────────────────────────────────────
  function renderFoot() {
    var b = S.bottom || {};
    var dot = b.health === 'warn' ? 'wa' : 'ok';
    var u = S.usage, plan = b.plan ? b.plan.replace(/^Plan:?\s*/, 'Plan ') : '';
    var usageBtn = u ? '<button class="b s" data-act="usageMenu" aria-haspopup="dialog" title="โควตาการใช้งานแยกตาม provider">' + (plan ? esc(plan) + ' · ' : '') + '<span style="font-weight:600;color:' + ((/(\d+)%/.exec(u.chip)) ? pctVar(+/(\d+)%/.exec(u.chip)[1]) : esc(u.color)) + '">' + esc(u.chip) + '</span>' + I('down', 12) + '</button>' : '';
    if (!u && plan) usageBtn = '<span class="me">' + esc(plan) + '</span>';
    var le = '';
    if (b.localEdits) { var n = (b.localEdits.match(/\d+/) || [''])[0]; le = '<button class="ch wa" data-act="sysAction" data-id="update" title="มีไฟล์แก้ค้างใน repo ของ cockpit — คลิกดูสถานะอัปเดต" style="background:transparent;cursor:pointer">' + I('warn', 12) + 'Local edits ' + n + '</button>'; }
    var over = b.overage ? '<button class="ch wa" data-act="usageMenu" title="โควตา 5 ชั่วโมงหมดแล้ว — prompt cache สั้นลง (~1h → ~5min) จนกว่าจะ reset" style="background:transparent;cursor:pointer">' + I('warn', 12) + 'Usage overage</button>' : '';
    // the old SYS/CPU/RAM chip is the label itself; short form when there is no room
    var sys = (window.innerWidth >= 1500 && b.perf) ? b.perf : (b.health === 'warn' ? 'ระบบหนัก' : 'ระบบปกติ');
    var tasksOn = tasksVisible();
    // always outside: the version, which turns into a filled button when a newer one exists
    var us = b.updateState, up = '';
    if (us && us.kind === 'busy') up = '<button class="b s" disabled>' + I('down', 12) + 'กำลังอัปเดต…</button>';
    else if (us) up = '<button class="b s p" data-act="sysAction" data-id="update" title="มีเวอร์ชันใหม่ (ตอนนี้ v' + esc(b.version) + ') — คลิกเพื่ออัปเดต">' + I('down', 12) + (/^v/.test(us.to) ? 'อัปเดตเป็น ' + esc(us.to) : 'มีอัปเดตใหม่') + '</button>';
    else if (b.version && !b.localEdits) up = '<button class="b s g" data-act="sysAction" data-id="update" style="padding:0 6px" title="เวอร์ชันที่ใช้อยู่ — คลิกเพื่อตรวจหาอัปเดต">v' + esc(b.version) + '</button>';
    put('foot',
      '<button class="b s g" data-act="sysMenu" style="padding:0 6px" title="สถานะระบบ"><span class="dt ' + dot + '"></span>' + esc(sys) + I('down', 12) + '</button>' + usageBtn + over + '<span class="sp"></span>' + le + up +
      '<button class="b s g ib" data-act="shell" aria-label="เปิด Shell pane" title="เปิด Shell pane">' + ico('term', 'teal', 15) + '</button>' +
      '<button class="b s g ib" data-act="tasksBtn" aria-pressed="' + tasksOn + '" aria-label="แผง Tasks" title="แผง Tasks (Ctrl+Shift+T)">' + ico('list', 'violet', 15) + '</button>' +
      '<button class="b s g ib" data-act="doctor" data-anchor="doctor" aria-label="Doctor" title="Doctor — ตรวจความพร้อมของ cockpit">' + ico('pulse', 'green', 15) + '</button>' +
      '<button class="b s g ib" data-act="settings" data-anchor="settings" aria-label="Settings" title="Settings (Ctrl+,)">' + ico('gear', 'blue', 15) + '</button>');
  }

  // ── popups ────────────────────────────────────────────────────────
  function menuItem(label, act, data, key) {
    var d = ''; for (var k in (data || {})) d += ' data-' + k + '="' + esc(data[k]) + '"';
    return '<button class="mi" role="menuitem" data-act="' + act + '"' + d + '>' + esc(label) + (key ? '<span class="k">' + esc(key) + '</span>' : '') + '</button>';
  }
  function usageRow(r) {
    if (r[0] !== 'bar') return '<div class="fa" style="color:' + esc(r[2]) + '">' + esc(r[1]) + '</div>';
    var label = r[1], pct = Math.max(0, Math.min(100, r[2])), color = esc(r[3]), long = label.length > 12;
    color = pctVar(pct);
    var fill = r[4] ? 'repeating-linear-gradient(45deg,' + color + ' 0 3px,transparent 3px 6px)' : color;
    var bar = '<span class="r" style="gap:8px">' + (label && !long ? '<span class="me" style="flex:none;width:72px">' + esc(label) + '</span>' : '') +
      '<span class="bar sp" role="progressbar" aria-label="' + esc(label || 'ใช้ไป') + '" aria-valuenow="' + Math.round(pct) + '" aria-valuemin="0" aria-valuemax="100"><i style="display:block;height:100%;width:' + pct + '%;background:' + fill + '"></i></span>' +
      (r[5] ? '<span class="me" style="flex:none;min-width:34px;text-align:right;color:' + color + '">' + esc(r[5]) + '</span>' : '') + '</span>';
    return (long ? '<span class="me">' + esc(label) + '</span>' : '') + bar + (r[6] ? '<span class="me">' + esc(r[6]) + '</span>' : '');
  }
  function usagePanel(u, p) {
    var h = '<div class="menu usage" data-hole role="dialog" aria-label="โควตาการใช้งาน" style="left:' + p.left + 'px;bottom:' + p.bottom + 'px;max-height:' + (window.innerHeight - p.bottom - 8) + 'px">';
    u.zones.forEach(function (z) {
      h += '<div class="cd in2 c" style="gap:4px"><div class="r"><span class="h2 sp">' + esc(z.title) + '</span><span class="me">' + esc(z.side) + '</span></div>';
      z.accounts.forEach(function (a, i) {
        h += (i ? '<span class="hr" style="flex:none"></span>' : '') + (a.who ? '<span style="font-weight:600">' + esc(a.who) + '</span>' : '') + a.rows.map(usageRow).join('');
      });
      h += '</div>';
    });
    if (!u.zones.length) h += '<div class="me" style="padding:8px">ยังไม่มีข้อมูลโควตา</div>';
    h += '<button class="mi" role="menuitemcheckbox" aria-checked="' + u.auto + '" data-act="usageAuto" style="flex:none"><span class="cb' + (u.auto ? ' on' : '') + '">' + (u.auto ? I('check', 11) : '') + '</span>ดึงข้อมูลโควตาอัตโนมัติ</button>' +
      '<span class="fa" style="padding:0 10px 4px">' + esc(u.status) + '</span>';
    return h + '</div>';
  }
  function renderPop() {
    var h = '', p = U.pop, hd = S.header, b = S.bottom || {};
    if (U.pal) {
      var q = (U.pal.q || '').toLowerCase();
      var items = [];
      S.projects.forEach(function (x) { items.push({ l: 'โปรเจค · ' + x.name, a: 'switchProject', d: { index: x.index } }); });
      S.panes.forEach(function (x) { items.push({ l: 'Pane · ' + x.label, a: 'switchPane', d: { role: x.role } }); });
      [['การตั้งค่า (Settings)', 'settings'], ['Doctor', 'doctor'], ['Shell', 'shell'], ['ภาพรวมทุกโปรเจค', 'overview'], ['โปรเจคใหม่', 'newProject']].forEach(function (x) { items.push({ l: x[0], a: x[1], d: {} }); });
      items = items.filter(function (x) { return !q || x.l.toLowerCase().indexOf(q) >= 0; }).slice(0, 12);
      U.pal.items = items;
      h += '<div class="pal" data-hole><div class="in" style="border:2px solid var(--sel);padding:0 10px">' + I('search', 13) + '<input id="palq" class="sp" value="' + esc(U.pal.q || '') + '" placeholder="ค้นหา โปรเจค · pane · การตั้งค่า" style="background:transparent;border:0;outline:0;height:30px;user-select:text"></div>';
      h += items.length ? items.map(function (x, i) { return menuItem(x.l, 'palPick', { i: i }); }).join('') : '<div class="c" style="align-items:center;gap:6px;padding:14px"><span class="h2">ไม่พบผลค้นหา</span><span class="fa">ลองคำอื่น</span></div>';
      h += '</div>';
    } else if (p && p.id === 'usage' && S.usage) {
      h += usagePanel(S.usage, p);
    } else if (p && p.id === 'more' && hd) {
      h += '<div class="menu" data-hole style="right:' + p.right + 'px;top:' + p.top + 'px" role="menu">' +
        menuItem('ส่งออกข้อความ pane', 'paneAction', { action: 'export' }) +
        menuItem('ล้างหน้าจอ', 'paneAction', { action: 'clear' }) + '<hr>' +
        '<div class="ml">ขนาดตัวอักษร</div>' +
        menuItem('เล็กลง (A−)', 'paneAction', { action: 'zoomOut' }) + menuItem('ใหญ่ขึ้น (A+)', 'paneAction', { action: 'zoomIn' }) + menuItem('คืนค่าเริ่มต้น', 'paneAction', { action: 'zoomReset' }) +
        (hd.isLead && S.composer ? '<hr><div class="ml">ขนาดตัวอักษรช่องพิมพ์</div>' + menuItem('เล็กลง (A−)', 'composerFont', { d: -1 }) + menuItem('ใหญ่ขึ้น (A+)', 'composerFont', { d: 1 }) + menuItem('คืนค่าเริ่มต้น', 'composerFont', { d: 0 }) : '') +
        (hd.canLock ? '<hr>' + menuItem(hd.locked ? 'ปลดล็อกการพิมพ์ใน pane' : 'ล็อกการพิมพ์ใน pane', 'paneAction', { action: 'lock' }) : '') +
        (!hd.hasSession ? '<hr>' + menuItem('เริ่ม pane (Spawn)', 'paneAction', { action: 'spawn' }) : '') + '</div>';
    } else if (p && p.id === 'sys') {
      h += '<div class="menu" data-hole style="left:' + p.left + 'px;bottom:' + p.bottom + 'px;min-width:290px" role="menu">' +
        '<div class="ml">ทรัพยากร</div><div class="mrow"><span>' + esc(b.perf || '—') + '</span></div><div class="mrow"><span>PID</span><span class="mo">' + esc(b.pid) + '</span></div>' +
        (b.message ? '<div class="mrow"><span class="ellip" style="max-width:260px">' + esc(b.message) + '</span></div>' : '') + '<hr>' +
        menuItem('รายละเอียดประสิทธิภาพ', 'sysAction', { id: 'performance' }) +
        (b.update ? menuItem(b.update.replace(/^[^\wก-๙]+/, ''), 'sysAction', { id: 'update' }) : '') +
        (b.remote ? menuItem(b.remote.replace(/^🌐\s*/, 'Remote · '), 'sysAction', { id: 'remote' }) : '') +
        (b.team ? menuItem(b.team.replace(/^ตั้งค่า:?\s*/, 'ทีม · '), 'sysAction', { id: 'team' }) : '') +
        menuItem('บัญชี / provider', 'sysAction', { id: 'accounts' }) + '<hr>' +
        menuItem('Log ของระบบ', 'logsDock', {}, 'Ctrl+Shift+L') + menuItem('Editor', 'editorDock', {}) + menuItem('วิธีใช้', 'help', {}, 'F1') + menuItem('ทัวร์แนะนำ', 'tutorial', {}) + '<hr>' +
        menuItem('รีสตาร์ท cockpit', 'sysAction', { id: 'restart' }) + '</div>';
    }
    var old = document.querySelector('#pop .usage'), top = old ? old.scrollTop : 0;
    if (put('pop', h) && top) { var nu = document.querySelector('#pop .usage'); if (nu) nu.scrollTop = top; }
    var q = $('palq'); if (q && U.pal && !U.pal.focused) { q.focus(); U.pal.focused = true; q.setSelectionRange(q.value.length, q.value.length); }
  }

  // ── slot reporting ────────────────────────────────────────────────
  var lastSlot = '';
  function reportSlot() {
    if (!bridge) return;
    var r = $('slot').getBoundingClientRect(), holes = [];
    document.querySelectorAll('[data-hole]').forEach(function (e) {
      var b = e.getBoundingClientRect();
      if (b.width > 0 && b.height > 0) holes.push([Math.round(b.left), Math.round(b.top), Math.round(b.width), Math.round(b.height)]);
    });
    var anchors = {};
    document.querySelectorAll('[data-anchor]').forEach(function (e) {
      var b = e.getBoundingClientRect();
      if (b.width > 0 && b.height > 0) anchors[e.getAttribute('data-anchor')] = [Math.round(b.left), Math.round(b.top), Math.round(b.width), Math.round(b.height)];
    });
    var ablob = JSON.stringify(anchors);
    var blob = [r.left, r.top, r.width, r.height, JSON.stringify(holes), ablob].join('|');
    if (blob === lastSlot) return;
    lastSlot = blob;
    bridge.setSlot(r.left, r.top, r.width, r.height, JSON.stringify(holes));
    bridge.setAnchors(ablob);
  }

  function renderAll() {
    if (!S) return;
    document.documentElement.className = S.theme === 'light' ? 'light' : '';
    document.body.className = S.theme === 'light' ? 'light' : '';
    $('root').className = 'cp' + (S.theme === 'light' ? ' light' : '');
    $('slot').style.background = S.termBg || '';
    renderOffice();
    renderRail(); renderTabs(); renderHdr(); renderComposer(); renderTasks(); renderFoot(); renderPop(); renderWebscan(); placeGutters();
    requestAnimationFrame(reportSlot);
  }

  // ── web scan panel (all engines) ────────────────────────────────────────
  function wsShell(w) {
    var opt = function (v, label) {
      return '<option value="' + v + '"' + (w.profile === v ? ' selected' : '') + '>' + label + '</option>';
    };
    var sz = U.wsSize && !U.wsMax ? ' style="width:' + U.wsSize.w + 'px;height:' + U.wsSize.h + 'px"' : '';
    var maxIc = '<svg aria-hidden="true" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="' +
      (U.wsMax ? 'M6.5 2v4.5H2M9.5 14V9.5H14M6.5 6.5L2 2M9.5 9.5L14 14' : 'M6 2H2v4M10 14h4v-4M2 2l4.5 4.5M14 14l-4.5-4.5') + '"/></svg>';
    return '<div class="wsbox' + (U.wsMax ? ' max' : '') + '" id="wsBox" data-hole' + sz + '>' +
      '<div class="wshead"><b>' + I('search') + ' สแกนความปลอดภัยแบบลึก</b>' +
      '<button class="ic" data-act="webscanMax" aria-label="' + (U.wsMax ? 'ย่อหน้าต่าง' : 'ขยายเต็มจอ') + '" title="' + (U.wsMax ? 'ย่อหน้าต่าง' : 'ขยายเต็มจอ') + ' (ลากมุมขวาล่างเพื่อปรับขนาดเองได้)">' + maxIc + '</button>' +
      '<button class="ic" data-act="webscanClose" aria-label="ปิด" title="ปิด">' + I('x', 14) + '</button></div>' +
      '<div class="wsform">' +
      '<input id="wsUrl" class="in" placeholder="https://เว็บของคุณ.com (หลายโดเมนคั่นด้วยเว้นวรรค)" value="' + esc(w.url || '') + '" autocomplete="off" spellcheck="false">' +
      '<select id="wsProfile" class="in" style="flex:none;width:auto">' + opt('safe', 'safe — ดูและไล่หน้า ไม่โจมตี (ใช้กับ prod ได้)') + opt('full', 'full — โจมตีฟอร์มจริง (local/UAT เท่านั้น)') + '</select>' +
      '<button class="b pri" data-act="webscanStart">' + I('search') + 'สแกน</button>' +
      '</div>' +
      '<div class="wsform wsopt">' +
      ((w.projects || []).length ? '<select id="wsProj" class="in" style="flex:none;width:auto;max-width:240px" title="เลือกโปรเจค แล้วระบบใส่โฟลเดอร์ให้">' +
        '<option value="">เลือกโปรเจค…</option>' + w.projects.map(function (p) {
          return '<option value="' + esc(p.path) + '"' + (w.source && w.source === p.path ? ' selected' : '') + '>' + esc(p.label) + '</option>';
        }).join('') + '</select>' : '') +
      '<input id="wsSrc" class="in" placeholder="โฟลเดอร์ซอร์สโค้ด (ไม่ใส่ก็ได้) เลือกโปรเจคทางซ้าย หรือพิมพ์ path เอง" value="' + esc(w.source || '') + '" autocomplete="off" spellcheck="false">' +
      '</div>' +
      '<div class="wsform wsopt">' +
      '<input id="wsAuthH" class="in" style="flex:0 1 190px;min-width:150px" placeholder="header ล็อกอิน เช่น Cookie" value="' + esc(w.authHeader || '') + '" autocomplete="off" spellcheck="false">' +
      '<input id="wsAuthV" class="in" type="password" placeholder="ค่าของ header (ไม่ใส่ = สแกนแบบไม่ล็อกอิน)" autocomplete="off">' +
      '</div>' +
      '<div class="wsform wsopt">' +
      '<input id="wsLogin" class="in" placeholder="URL หน้า login (ใช้กับ full · ไม่ใส่ = หาเอง) ตรวจว่าใส่รหัสผิดซ้ำได้ไม่จำกัดไหม" value="' + esc(w.loginUrl || '') + '" autocomplete="off" spellcheck="false">' +
      '</div>' +
      '<div class="wsform wsopt"><button class="b s" data-act="webscanAudit" title="วางคำสั่งให้ Lead ใช้สกิล security-audit ไล่ซอร์สโค้ด: สิทธิ์ข้ามผู้ใช้ และ logic ธุรกิจ ที่เครื่องมือสแกนจับไม่ได้">' + I('list') + 'ตรวจ logic และสิทธิ์จากซอร์ส (security-audit)</button></div>' +
      '<div class="wshint">รัน Nikto + Nuclei + testssl + OWASP ZAP กับทุก URL (full เพิ่มตรวจหน้า login ว่าจำกัดจำนวนครั้งที่ใส่รหัสผิดไหม) และ Semgrep + OSV + Gitleaks กับซอร์ส · รอบเต็มใช้เวลา 15–40 นาที</div>' +
      '<label class="wschk"><input id="wsConfirm" type="checkbox"> ยืนยันว่าเป็นระบบของเรา/UAT (ต้องติ๊กถ้าใช้ full กับเว็บภายนอก — ห้ามยิง prod คนอื่น)</label>' +
      '<div id="wsLive"></div></div>';
  }
  function wsLiveHtml(w) {
    var st = w.status, h = '';
    var badge = { running: ['กำลังสแกน…', 'var(--warn)'], done: ['เสร็จ', 'var(--ok)'], error: ['ผิดพลาด', 'var(--err)'], idle: ['', ''] }[st] || ['', ''];
    if (st === 'running' || st === 'done' || st === 'error') {
      h += '<div class="wsstatus"><span class="wspill" style="background:' + badge[1] + '">' + badge[0] + '</span>' + (w.msg ? '<span class="wsmsg">' + esc(w.msg) + '</span>' : '') + '</div>';
    }
    var r = w.result;
    if (r) {
      var gc = (r.grade === 'A' || r.grade === 'B') ? 'var(--ok)' : r.grade === 'C' ? 'var(--warn)' : 'var(--err)';
      h += '<div class="wsgrade"><span class="wsg" style="color:' + gc + '">' + esc(r.grade) + '</span><span>คะแนน ' + r.score + '/100</span>' +
        (r.counts || []).map(function (c) { return '<span class="wspill" style="background:' + c.color + '">' + esc(c.sevTh) + ' ' + c.n + '</span>'; }).join('') +
        '<span class="sp"></span>' +
        ((r.items || []).some(function (it) { return it.sev !== 'info'; }) ? '<button class="b pri" data-act="webscanCopyFix">' + I('copy') + 'คัดลอกสิ่งที่ต้องแก้</button>' : '') +
        (w.reportPath ? '<button class="b s" data-act="webscanOpenReport">เปิดรายงานเต็ม</button>' : '') + '</div>';
      var stTh = { ok: 'สำเร็จ', partial: 'ไม่ครบ', failed: 'ล้มเหลว', skipped: 'ข้าม' };
      var stCls = { ok: 'ok', partial: 'wa', failed: 'er', skipped: '' };
      if ((r.coverage || []).length) {
        h += '<div class="wscov">' + r.coverage.map(function (c) {
          return '<span class="ch ' + (stCls[c.status] || '') + '" title="' + esc((c.target || '') + (c.note ? ' — ' + c.note : '')) + '">' + esc(c.label) + ' · ' + (stTh[c.status] || '-') + ' · ' + c.count + '</span>';
        }).join('') + '</div>';
      }
      h += '<div class="wsitems">' + (r.items || []).map(function (it) {
        return '<div class="wsitem"><span class="wspill" style="background:' + it.color + '">' + esc(it.sevTh) + '</span>' +
          '<div class="wsitemc"><div class="wswhere">' + esc(it.engine || '') + ' · ' + esc(it.where) + '</div><div>' + esc(it.msg) + '</div>' +
          '<div class="wsrisk">⚠ เสี่ยง: ' + esc(it.impact) + '</div><div class="wsfix">✔ แก้: ' + esc(it.fix) + '</div></div></div>';
      }).join('') + '</div>';
    }
    // live log (always, so the user sees progress before results land)
    var log = (w.log || []);
    h += '<div class="wslog" id="wsLog">' + log.map(function (l) { return esc(l); }).join('\n') + '</div>';
    return h;
  }
  function renderWebscan() {
    var w = (S && S.webscan) || {};
    var el = $('ws');
    if (!w.open) { el.hidden = true; if (U.wsBuilt) { el.innerHTML = ''; U.wsBuilt = false; cache.wsLive = undefined; } return; }
    el.hidden = false;
    if (!U.wsBuilt) {
      el.innerHTML = wsShell(w); U.wsBuilt = true; cache.wsLive = undefined;
      var u = document.getElementById('wsUrl'); if (u) { u.focus(); }
      // the user drags the corner: remember the size and tell Qt where the panel now is
      var bx = document.getElementById('wsBox');
      if (bx && window.ResizeObserver) {
        new ResizeObserver(function () {
          if (!U.wsMax && bx.style.width) U.wsSize = { w: bx.offsetWidth, h: bx.offsetHeight };
          requestAnimationFrame(reportSlot);
        }).observe(bx);
      }
    }
    var live = wsLiveHtml(w);
    if (cache.wsLive !== live) {
      cache.wsLive = live;
      var box = document.getElementById('wsLive'); if (box) box.innerHTML = live;
      var lg = document.getElementById('wsLog'); if (lg) lg.scrollTop = lg.scrollHeight;
    }
  }

  window.setState = function (s) {
    var t = performance.now();
    S = s; renderAll();
    if (window.Office) Office.chromeRender(performance.now() - t);
  };
  window.toast = function (t) {
    var e = $('toast'); e.textContent = t; e.style.display = 'block';
    clearTimeout(window._tt); window._tt = setTimeout(function () { e.style.display = 'none'; }, 3500);
  };
  window.focusComposer = function () { $('ta').focus(); };
  window.clearDraft = function () { $('ta').value = ''; fit(); };
  window.keepDraft = function () { $('ta').focus(); };
  // #1109: the first key after a keyboard-language switch can vanish before it
  // reaches the page. Qt arms on the switch, then asks here whether that key
  // produced any input; if it did not, the character is put in.
  // #1114: Qt passes the wall-clock time it saw the key; no input event at or
  // after that time means the key never arrived.
  var taInputAt = 0;
  window.composerRecoverAt = function (keyMs, text) {
    requestAnimationFrame(function () {
      setTimeout(function () {
        var ta = $('ta');
        if (taInputAt >= keyMs - 5 || document.activeElement !== ta) return;
        ta.setRangeText(text, ta.selectionStart, ta.selectionEnd, 'end');
        taInputAt = Date.now(); fit();
        send('composerKeyRecovered', {});
      }, 0);
    });
  };
  // a file is being dragged over the composer (the drop itself is handled in Qt)
  window.dropHint = function (on) { $('comp').classList.toggle('drop', !!on); };

  // ── actions ───────────────────────────────────────────────────────
  function closePop() { U.pop = null; U.pal = null; renderPop(); requestAnimationFrame(reportSlot); }
  function anchor(el) { return el.getBoundingClientRect(); }

  function act(name, el) {
    var d = el.dataset || {};
    switch (name) {
      case 'switchProject': send('switchProject', { index: +d.index }); closePop(); break;
      case 'switchPane': send('switchPane', { role: d.role }); closePop(); break;
      case 'goPane': send('switchPane', { role: d.role }); if (mode().drawer) { U.drawer = false; renderAll(); } break;
      case 'answerFocus':
        send('switchPane', { role: d.role }); if (mode().drawer) { U.drawer = false; renderAll(); }
        var o = document.querySelector('#qcard .qopt'); if (o) o.focus(); break;
      case 'viewMode': send('viewMode', { mode: d.mode }); break;
      case 'filesToggle': U.files = !U.files; renderAll(); break;
      case 'railToggle': send('railCollapse', { on: !S.railCollapsed }); S.railCollapsed = !S.railCollapsed; renderAll(); break;
      case 'tasksBtn':
        if (mode().drawer) { U.drawer = !U.drawer; renderAll(); } else send('tasksToggle', {}); break;
      case 'drawerToggle': U.drawer = !U.drawer; renderAll(); break;
      case 'tasksClose':
        if (mode().drawer) { U.drawer = false; renderAll(); } else send('tasksOpen', { on: false }); break;
      case 'tasksTab': S.tasksTab = d.tab; send('tasksTab', { tab: d.tab }); renderAll(); break;
      case 'moreMenu': var r = anchor(el); U.pop = { id: 'more', right: Math.round(window.innerWidth - r.right), top: Math.round(r.bottom + 4) }; renderPop(); requestAnimationFrame(reportSlot); break;
      case 'sysMenu': var r2 = anchor(el); U.pop = { id: 'sys', left: Math.round(r2.left), bottom: Math.round(window.innerHeight - r2.top + 4) }; renderPop(); requestAnimationFrame(reportSlot); break;
      case 'usageMenu':
        if (U.pop && U.pop.id === 'usage') { closePop(); break; }
        var r3 = anchor(el); U.pal = null; U.pop = { id: 'usage', left: Math.max(8, Math.min(Math.round(r3.left), window.innerWidth - 388)), bottom: Math.round(window.innerHeight - r3.top + 4) }; renderPop(); requestAnimationFrame(reportSlot); break;
      case 'usageAuto': send('usageAutoFetch', { on: !S.usage.auto }); break;
      case 'pending': send('pending', { i: +d.i }); break;
      case 'pmClose': send('pmClose', {}); break;
      case 'composerFont': send('composerFont', { d: +d.d }); break;
      case 'palette': openPalette(); break;
      case 'fnode':
        if (d.kind === 'file' || d.kind === 'change') {
          document.querySelectorAll('#fslot .sel').forEach(function (x) { x.classList.remove('sel'); }); el.classList.add('sel');
          send(U.clicks > 1 ? 'fileOpen' : 'fileClick', { id: d.id, path: d.path });
        } else send('fileToggle', { id: d.id });
        break;
      case 'palPick': var it = U.pal && U.pal.items[+d.i]; closePop(); if (it) act(it.a, { dataset: Object.keys(it.d).reduce(function (m, k) { m[k] = String(it.d[k]); return m; }, {}) }); break;
      case 'paneAction': send('paneAction', { role: S.header ? S.header.role : 'lead', action: d.action }); closePop(); break;
      case 'closePane': send('closePane', { role: d.role }); break;
      case 'removeAttachment': send('removeAttachment', { path: d.path }); break;
      case 'attach': send('attach', {}); break;
      case 'keysMode': send('keysMode', { on: !(S.composer && S.composer.keysOn) }); break;
      case 'sendNow': sendText(); break;
      case 'qpick': pickOption(+d.q, +d.o, d.multi === '1'); break;
      case 'answerSend': send('answer', { answers: (S.composer.question || []).map(function (q, i) { return U.qsel[i] || []; }) }); break;
      case 'sysAction': send('sysAction', { id: d.id }); closePop(); break;
      case 'webscanOpen': send('webscanOpen', {}); break;
      case 'webscanClose': send('webscanClose', {}); break;
      case 'webscanMax':
        U.wsMax = !U.wsMax;
        var mb = document.getElementById('wsBox');
        if (mb) { mb.classList.toggle('max', U.wsMax); el.title = U.wsMax ? 'ย่อหน้าต่าง' : 'ขยายเต็มจอ'; }
        requestAnimationFrame(reportSlot);
        break;
      case 'webscanOpenReport': send('webscanOpenReport', {}); break;
      case 'webscanCopyFix': send('webscanCopyFix', {}); break;
      case 'webscanAudit':
        var asrc = (document.getElementById('wsSrc') || {}).value || '';
        asrc = asrc.trim();
        if (!asrc) { window.toast('ใส่โฟลเดอร์ซอร์สโค้ดก่อน'); var se = document.getElementById('wsSrc'); if (se) se.focus(); break; }
        var aw = (S && S.webscan) || {};
        var prompt = 'ใช้สกิล security-audit ตรวจซอร์สโค้ดที่ "' + asrc + '"\n' +
          'เน้นสิ่งที่เครื่องมือสแกนอัตโนมัติจับไม่ได้:\n' +
          '- สิทธิ์ข้ามผู้ใช้: ผู้ใช้ A อ่านหรือแก้ข้อมูลของผู้ใช้ B ผ่าน API ได้ไหม (ตรวจทุก endpoint ที่รับ id)\n' +
          '- endpoint ที่ไม่ตรวจสิทธิ์หรือ role ฝั่งเซิร์ฟเวอร์\n' +
          '- logic ธุรกิจ: ราคา ส่วนลด การจอง การจ่ายเงิน และลำดับขั้นตอนที่ข้ามได้\n' +
          '- การจัดการ session และ token\n' +
          (aw.fixPath ? 'ผลสแกนอัตโนมัติรอบล่าสุดอยู่ที่ "' + aw.fixPath + '" ใช้เป็นข้อมูลประกอบ ไม่ต้องรายงานซ้ำ\n' : '') +
          'รายงานแต่ละข้อ: ระดับความรุนแรง ไฟล์และบรรทัด วิธีโจมตี และวิธีแก้ ห้ามแก้โค้ดจนกว่าจะสั่ง';
        send('webscanClose', {});
        $('ta').value = prompt; fit(); $('ta').focus();
        window.toast('วางคำสั่งไว้ในช่องพิมพ์แล้ว ตรวจแล้วกดส่งให้ Lead');
        break;
      case 'webscanStart':
        var wu = document.getElementById('wsUrl'), wp = document.getElementById('wsProfile'), wc = document.getElementById('wsConfirm');
        var url = wu ? wu.value.trim() : '';
        if (!url && !(document.getElementById('wsSrc') || {}).value) { window.toast('ใส่ URL หรือโฟลเดอร์ซอร์สก่อน'); if (wu) wu.focus(); break; }
        var wsv = function (id) { var e = document.getElementById(id); return e ? e.value.trim() : ''; };
        if (wsv('wsAuthV') && !wsv('wsAuthH')) { window.toast('ใส่ชื่อ header ล็อกอินด้วย เช่น Cookie'); break; }
        send('webscanStart', { url: url, profile: wp ? wp.value : 'safe', confirmRemoteFull: !!(wc && wc.checked), source: wsv('wsSrc'), loginUrl: wsv('wsLogin'), authHeader: wsv('wsAuthH'), authValue: wsv('wsAuthV') });
        break;
      case 'overview': case 'newProject': case 'newPane': case 'jumpWaiting': case 'shell': case 'doctor': case 'settings':
      case 'backlogDialog': case 'help': case 'tutorial': case 'logsDock': case 'editorDock': case 'answerInTerminal':
        send(name, {}); closePop(); break;
      default: break;
    }
  }

  function pickOption(qi, oi, multi) {
    var cur = U.qsel[qi] || [], at = cur.indexOf(oi);
    if (multi) { if (at >= 0) cur.splice(at, 1); else cur.push(oi); } else cur = [oi];
    U.qsel[qi] = cur;
    cache.qcard = ''; renderQuestion(S.composer.question);
  }

  function openPalette() { U.pop = null; U.pal = { q: '', items: [], focused: false }; renderPop(); requestAnimationFrame(reportSlot); }

  function sendText() {
    var t = $('ta').value;
    var has = t.trim().length || (S.composer && S.composer.attachments && S.composer.attachments.length);
    if (!has) return;
    send('send', { text: t });
  }

  function fit() {
    var ta = $('ta'); ta.style.height = 'auto';
    ta.style.height = Math.min(160, Math.max(56, ta.scrollHeight + 2)) + 'px';
    requestAnimationFrame(reportSlot);
  }

  // ── wiring ────────────────────────────────────────────────────────
  document.addEventListener('click', function (e) {
    var el = e.target.closest('[data-act]');
    if (el) { U.clicks = e.detail; act(el.dataset.act, el); return; }
    if (U.pop || U.pal) { if (!e.target.closest('#pop > *')) closePop(); }
  });
  // a task card dragged onto a character in the office
  document.addEventListener('dragstart', function (e) {
    var card = e.target.closest && e.target.closest('[data-task]');
    if (card) e.dataTransfer.setData('application/x-takkub-task', card.getAttribute('data-task'));
  });
  // never let a dropped file navigate the page away
  document.addEventListener('dragover', function (e) { e.preventDefault(); });
  document.addEventListener('drop', function (e) { e.preventDefault(); });
  document.addEventListener('contextmenu', function (e) {
    var f = e.target.closest('#fslot [data-id]');
    if (f) { e.preventDefault(); send('fileMenu', { id: f.dataset.id, path: f.dataset.path }); return; }
    var el = e.target.closest('[data-ctx]');
    if (el) { e.preventDefault(); send('projectMenu', { index: +el.dataset.ctx }); }
  });
  document.addEventListener('keydown', function (e) {
    var ctrl = e.ctrlKey || e.metaKey;
    if (ctrl && !e.shiftKey && (e.key === 'k' || e.key === 'K')) { e.preventDefault(); openPalette(); return; }
    if (ctrl && !e.shiftKey && e.key === ',') { e.preventDefault(); send('settings', {}); return; }
    if (e.key === 'Escape') { if (U.pop || U.pal) { closePop(); } else if (mode().drawer && U.drawer) { U.drawer = false; renderAll(); } return; }
    if (U.pal && e.target.id === 'palq' && e.key === 'Enter') {
      e.preventDefault(); var it = U.pal.items[0]; if (it) { var x = U.pal; closePop(); act(it.a, { dataset: Object.keys(it.d).reduce(function (m, k) { m[k] = String(it.d[k]); return m; }, {}) }); }
    }
  });
  document.addEventListener('input', function (e) {
    if (e.target.id === 'palq' && U.pal) { U.pal.q = e.target.value; U.pal.focused = true; cache.pop = ''; var v = e.target.value; renderPop(); var q = $('palq'); q.focus(); q.setSelectionRange(v.length, v.length); requestAnimationFrame(reportSlot); }
  });
  document.addEventListener('change', function (e) {
    if (e.target.id !== 'wsProj') return;
    var src = document.getElementById('wsSrc');
    if (src && e.target.value) { src.value = e.target.value; }
  });
  var ta = $('ta');
  ta.addEventListener('input', function () { taInputAt = Date.now(); fit(); });
  ta.addEventListener('compositionstart', function () { taInputAt = Date.now(); });
  ta.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); sendText(); }
  });
  ta.addEventListener('paste', function (e) {
    var items = (e.clipboardData && e.clipboardData.items) || [];
    for (var i = 0; i < items.length; i++) {
      if (items[i].kind === 'file' && items[i].type.indexOf('image/') === 0) {
        e.preventDefault();
        var fr = new FileReader();
        fr.onload = function () { send('pasteImage', { b64: String(fr.result).split(',')[1] || '' }); };
        fr.readAsDataURL(items[i].getAsFile());
        return;
      }
    }
  });
  window.addEventListener('resize', function () { if (S) renderAll(); else reportSlot(); });
  if (window.ResizeObserver) new ResizeObserver(function () { reportSlot(); }).observe($('slot'));

  new QWebChannel(qt.webChannelTransport, function (ch) {
    bridge = ch.objects.Cockpit;
    bridge.ready();
    reportSlot();
  });
})();
