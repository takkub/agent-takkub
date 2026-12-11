/* Office 3D, part 1: talking to the team and showing what is really going on.
   A plugin of office3d.js: window.OfficePlugins holds factories that get the
   scene context and return hooks {apply, mode, step, frame, key, click, destroy}.
   Everything shown comes from the state push; commands go back via ctx.send. */
(function () {
'use strict';
var NOTE_COLOR = { todo: '#fde68a', waiting: '#fdba74', blocked: '#fca5a5', doing: '#93c5fd', review: '#c4b5fd', done: '#86efac' };
var FONT = '"Noto Sans Thai", Inter, sans-serif';

(window.OfficePlugins = window.OfficePlugins || []).push(function live(ctx) {
  var T = window.THREE, host = ctx.container.parentNode, data = null, prev = {}, nowMs = Date.now();
  var made = [];                 // DOM nodes to remove on destroy
  function el(tag, cls, parent) {
    var e = document.createElement(tag);
    e.className = cls;
    (parent || host).appendChild(e);
    made.push(e);
    return e;
  }
  var v = new T.Vector3();
  // pin an HTML element above a world point
  function pin(node, x, y, z) {
    v.set(x, y, z).project(ctx.camera);
    var on = v.z < 1 && Math.abs(v.x) < 1.05 && Math.abs(v.y) < 1.05;
    node.hidden = !on;
    if (!on) return;
    var d = ctx.renderer.domElement;
    var to = 'translate(-50%,-100%) translate(' + Math.round((v.x + 1) / 2 * d.clientWidth) + 'px,' + Math.round((1 - v.y) / 2 * d.clientHeight) + 'px)';
    if (node.style.transform !== to) node.style.transform = to;
  }
  function box(w, h, d, color, x, y, z, parent, rough) { return ctx.mesh(new T.BoxGeometry(w, h, d), ctx.mat(color, rough), x, y, z, parent); }
  function drop(obj) { if (obj.parent) obj.parent.remove(obj); ctx.disposeTree(obj); }

  // ── shared helpers for the other parts ────────────────────────────
  ctx.el = el; ctx.pin = pin; ctx.box = box; ctx.drop = drop;
  ctx.data = function () { return data; };
  ctx.look = { roles: {}, weapon: 'staff', pet: 'cat', follow: false, sound: false };
  ctx.saveLook = function () { ctx.send('officeLook', ctx.look); };
  ctx.interactions = [];         // each returns {text, run} when it applies to the Lead
  ctx.focusScene = function () { ctx.renderer.domElement.focus({ preventScroll: true }); };
  var dock = host.querySelector('.o3-dock');
  ctx.dock = function (icon, title, onClick) {
    if (!dock) return null;
    var b = el('button', 'b s', dock);
    b.type = 'button';
    b.textContent = icon;
    b.title = title;
    b.setAttribute('aria-label', title);
    b.setAttribute('data-fx', '1');
    b.addEventListener('click', function (e) { e.stopPropagation(); onClick(b); });
    return b;
  };
  var hintEl = ctx.pip ? null : el('div', 'o3-ehint'), hintUntil = 0, hintText = '';
  ctx.hint = function (text, ms) {
    if (!hintEl) return;
    hintUntil = Date.now() + (ms || 0);
    if (text !== hintText) hintEl.textContent = hintText = text;
    hintEl.hidden = !text;
  };
  ctx.hint('');

  // ── 1: walk up to someone, press E, type, Enter ───────────────────
  var say = null;                // {role, input}
  function driving() { return nowMs < ctx.play.until; }
  function nearest() {
    var lead = ctx.leadActor(), best = null, bd = 1.2;
    if (!lead || !driving()) return null;
    Object.keys(ctx.actors).forEach(function (id) {
      var a = ctx.actors[id], d = a === lead ? 99 : a.root.position.distanceTo(lead.root.position);
      if (d < bd) { bd = d; best = a; }
    });
    return best;
  }
  function closeSay() {
    if (!say) return;
    say.input.remove();
    say = null;
    ctx.focusScene();
  }
  function openSay(a) {
    closeSay();
    var input = el('input', 'o3-say');
    input.type = 'text';
    input.maxLength = 1000;
    input.placeholder = 'พิมพ์ถึง ' + ctx.tagName(a) + ' · Enter ส่ง · Esc ปิด';
    input.setAttribute('aria-label', 'ข้อความถึง ' + ctx.tagName(a));
    say = { role: a.id, input: input };
    input.addEventListener('keydown', function (e) {
      e.stopPropagation();
      if (e.key === 'Escape') closeSay();
      else if (e.key === 'Enter' && !e.isComposing && e.keyCode !== 229) {
        var text = input.value.trim();
        if (text) ctx.send('officeSay', { role: say.role, text: text });
        closeSay();
      }
    });
    ctx.play.keys = {};
    setTimeout(function () { input.focus(); }, 0);
  }
  ctx.interactions.push(function () {
    var a = nearest();
    if (!a) return null;
    return { text: 'E คุยกับ ' + ctx.tagName(a), run: function () {
      if (a.data) openSay(a);
      else ctx.hint('ยังไม่มี pane — สั่งงานผ่าน Lead', 2600);
    } };
  });
  function interaction() {
    for (var i = 0; i < ctx.interactions.length; i++) { var hit = ctx.interactions[i](); if (hit) return hit; }
    return null;
  }

  // ── 3: a question above whoever is waiting ────────────────────────
  var bubbles = {}, ask = ctx.pip ? null : el('div', 'o3-ask cd');
  if (ask) ask.hidden = true;
  function showAsk(role) {
    var a = ctx.actors[role];
    if (!a || !a.data) return;
    if (a.data.inCard && ctx.hooks.onAnswer) { ctx.hooks.onAnswer(); return; }
    ask.textContent = '';
    var t = document.createElement('div');
    t.textContent = ctx.tagName(a) + ' ถาม: ' + a.data.question;
    var go = document.createElement('button'), no = document.createElement('button');
    go.className = 'b s p'; go.textContent = 'ไปตอบที่ terminal';
    no.className = 'b s'; no.textContent = 'ปิด';
    go.onclick = function () { ask.hidden = true; if (ctx.hooks.onTerminal) ctx.hooks.onTerminal(role); };
    no.onclick = function () { ask.hidden = true; };
    ask.appendChild(t); ask.appendChild(go); ask.appendChild(no);
    ask.hidden = false;
  }
  function syncBubbles() {
    if (ctx.pip) return;
    var seen = {};
    data.panes.forEach(function (p) {
      if (!p.question || !ctx.actors[p.role]) return;
      seen[p.role] = 1;
      var b = bubbles[p.role];
      if (!b) {
        b = bubbles[p.role] = el('button', 'o3-bubble');
        b.type = 'button';
        b.addEventListener('click', function (e) { e.stopPropagation(); showAsk(p.role); });
      }
      if (b.textContent !== p.question) b.textContent = p.question;
    });
    Object.keys(bubbles).forEach(function (r) { if (!seen[r]) { bubbles[r].remove(); delete bubbles[r]; } });
  }

  // ── 9: a stalled pane sleeps at its desk ──────────────────────────
  // Picture only: the cockpit has no "wake this pane" handler to call.
  var zzz = {};
  function asleep(a) { return a.mode === 'work' && a.data && a.data.stalled && !a.knock; }
  function sleepStep(a, dt, el_) {
    if (!ctx.walk(a, a.seat, dt, el_)) return;
    ctx.sit(a);
    ctx.turn(a, Math.PI, dt);
    a.body.rotation.x = 0.38;
    a.head.rotation.x = 0.7 + Math.sin(el_ * 1.4 + a.phase) * 0.05;
    a.la.rotation.x = a.ra.rotation.x = Math.PI / 2.1;
  }

  // ── 10: a checker stands behind the desk it is checking ───────────
  function reviewTarget(a) {
    var role = a.data && a.data.status === 'running' && data && data.reviews[a.id];
    return role ? ctx.desks[role.split('#')[0]] : null;
  }
  function reviewStep(a, desk, dt, el_) {
    v.set(desk.seat.x + 0.6, 0, desk.seat.z + 0.55);
    if (!ctx.walk(a, v.clone(), dt, el_)) return;
    ctx.stand(a, el_);
    ctx.turn(a, Math.atan2(desk.spot.x - a.root.position.x, desk.spot.z - a.root.position.z), dt);
    a.head.rotation.set(0.22, Math.sin(el_ * 1.1) * 0.25, 0);
  }

  // ── 11: floor lines for work that is still open ───────────────────
  var lines = new T.Group(), lineKey = '';
  ctx.scene.add(lines);
  function line(from, to, color, y) {
    var dx = to.x - from.x, dz = to.z - from.z, len = Math.hypot(dx, dz);
    if (len < 0.2) return;
    var m = new T.Mesh(new T.PlaneGeometry(0.07, len), new T.MeshBasicMaterial({ color: color, transparent: true, opacity: 0.6, depthWrite: false }));
    m.rotation.set(-Math.PI / 2, 0, Math.atan2(dx, dz));
    m.position.set((from.x + to.x) / 2, y, (from.z + to.z) / 2);
    lines.add(m);
  }
  function syncLines() {
    var lead = ctx.desks.lead;
    var open = data.openTasks.filter(function (r) { var d = ctx.desks[r.split('#')[0]]; return r !== 'lead' && d && ctx.actors[r]; });
    var reviews = Object.keys(data.reviews).filter(function (r) { return ctx.actors[r] && ctx.desks[data.reviews[r].split('#')[0]]; });
    var key = open.join(',') + '|' + reviews.map(function (r) { return r + '>' + data.reviews[r]; }).join(',') + '|' + !!lead;
    if (key === lineKey) return;
    lineKey = key;
    lines.children.slice().forEach(drop);
    if (!lead) return;
    open.forEach(function (r) {
      var d = ctx.desks[r.split('#')[0]];
      line(lead.spot, d.spot, d.pos.color, 0.016);
    });
    reviews.forEach(function (r) {
      var from = ctx.desks[data.reviews[r].split('#')[0]], to = ctx.desks[r.split('#')[0]];
      if (from && to) line(from.spot, to.spot, to.pos.color, 0.022);
    });
  }

  // ── 12: the fuller the context, the taller the paper pile ─────────
  var piles = {};
  function syncPiles() {
    var open = {};
    data.panes.forEach(function (p) { open[p.role] = 1; });
    Object.keys(piles).forEach(function (r) { if (!open[r]) { drop(piles[r]); delete piles[r]; } });
    data.panes.forEach(function (p) {
      var desk = ctx.desks[p.role];
      if (!desk) return;
      var n = p.ctx == null ? 0 : Math.max(0, Math.min(5, Math.ceil(p.ctx / 20)));
      var old = piles[p.role];
      if (old && old.userData.n === n) return;
      if (old) drop(old);
      var g = piles[p.role] = new T.Group();
      g.userData.n = n;
      for (var i = 0; i < n; i++) box(0.2, 0.045, 0.27, i === 4 ? '#fca5a5' : '#f8fafc', 0, 0.79 + i * 0.05, 0, g, 0.9).rotation.y = (i % 2 ? 0.12 : -0.1);
      g.position.set(desk.spot.x + 0.82, 0, desk.spot.z - 0.2);
      desk.group.add(g);
    });
  }

  // ── 5: the whiteboard is the real backlog ─────────────────────────
  var boardCanvas = document.createElement('canvas');
  boardCanvas.width = 768; boardCanvas.height = 432;
  var boardTex = new T.CanvasTexture(boardCanvas), boardKey = '';
  boardTex.colorSpace = T.SRGBColorSpace;
  var board = new T.Group();
  board.position.set(3.55, 0, -4.45);
  ctx.group.add(board);
  box(2.4, 1.4, 0.05, '#94a3b8', 0, 1.4, -0.03, board, 0.4);
  [-1.0, 1.0].forEach(function (x) { box(0.06, 0.75, 0.06, '#475569', x, 0.37, -0.03, board); });
  var face = new T.Mesh(new T.PlaneGeometry(2.3, 1.3), new T.MeshBasicMaterial({ map: boardTex }));
  face.position.set(0, 1.4, 0.001);
  board.add(face);
  function drawBoard() {
    var key = JSON.stringify(data.board);
    if (key === boardKey) return;
    boardKey = key;
    var g = boardCanvas.getContext('2d');
    g.fillStyle = '#f8fafc'; g.fillRect(0, 0, 768, 432);
    g.textBaseline = 'top';
    [['todo', 'รอ'], ['doing', 'กำลังทำ'], ['done', 'เสร็จ']].forEach(function (col, i) {
      var x = 14 + i * 252;
      g.fillStyle = '#0f172a'; g.font = '600 30px ' + FONT;
      g.fillText(col[1] + ' · ' + data.board.counts[col[0]], x, 14);
      data.board.columns[col[0]].forEach(function (note, k) {
        var y = 62 + k * 92;
        g.fillStyle = NOTE_COLOR[note.status] || '#e2e8f0'; g.fillRect(x, y, 236, 82);
        g.fillStyle = '#0f172a'; g.font = '22px ' + FONT;
        var rows = [''];
        Array.from(note.title).forEach(function (ch) {
          if (g.measureText(rows[rows.length - 1] + ch).width > 216) rows.push('');
          rows[rows.length - 1] += ch;
        });
        rows.slice(0, 2).forEach(function (r, n) { g.fillText(n === 1 && rows.length > 2 ? r.slice(0, -1) + '…' : r, x + 10, y + 12 + n * 30); });
      });
    });
    boardTex.needsUpdate = true;
  }

  // ── 6: the wall TV turns pages ────────────────────────────────────
  var page = 0, pageAt = Date.now(), tvKey = '', tv = ctx.tv();
  function pages() {
    var list = ['summary'];
    if (data && Object.keys(data.quota).length) list.push('quota');
    if (data && (data.board.counts.todo || data.board.counts.doing)) list.push('work');
    return list;
  }
  function nextPage() { page++; pageAt = Date.now(); }
  function drawTv() {
    if (!data) return;
    var list = pages(), kind = list[page % list.length];
    var content = kind === 'quota' ? data.quota : kind === 'work' ? data.board : data.tv;
    var key = kind + JSON.stringify(content) + list.length;
    if (key === tvKey) return;
    tvKey = key;
    var g = tv.g;
    g.fillStyle = '#16202f'; g.fillRect(0, 0, 512, 288);
    g.textBaseline = 'top';
    function text(s, x, y, font, color, width) { g.font = font + ' ' + FONT; g.fillStyle = color; g.fillText(String(s), x, y, width); }
    if (kind === 'quota') {
      text('โควตาที่ใช้ไปต่อ provider', 28, 20, '22px', '#9fb0c8');
      Object.keys(data.quota).slice(0, 5).forEach(function (p, i) {
        var y = 66 + i * 42, q = data.quota[p];
        text(p, 28, y, '600 24px', '#e8eef7', 130);
        g.fillStyle = '#2a3750'; g.fillRect(170, y + 4, 240, 18);
        g.fillStyle = q > 85 ? '#ef4444' : q >= 60 ? '#f59e0b' : '#22c55e'; g.fillRect(170, y + 4, 2.4 * Math.min(100, q), 18);
        text(q + '%', 424, y, '600 24px', '#e8eef7', 70);
      });
    } else if (kind === 'work') {
      text('งานค้าง · รอ ' + data.board.counts.todo + ' · กำลังทำ ' + data.board.counts.doing, 28, 20, '22px', '#9fb0c8', 456);
      data.board.columns.doing.concat(data.board.columns.todo).slice(0, 5).forEach(function (n, i) {
        g.fillStyle = NOTE_COLOR[n.status] || '#e2e8f0'; g.fillRect(28, 72 + i * 40, 10, 24);
        text(n.title, 52, 70 + i * 40, '22px', '#e8eef7', 432);
      });
    } else {
      [['pane ที่เปิด', data.tv.panes], ['กำลังทำ', data.tv.running], ['งานค้าง', data.tv.pending], ['โควตา', data.tv.quota]].forEach(function (c, i) {
        var x = 28 + (i % 2) * 240, y = 32 + Math.floor(i / 2) * 124;
        text(c[0], x, y, '22px', '#9fb0c8');
        text(c[1], x, y + 36, '600 44px', '#e8eef7', 220);
      });
    }
    for (var d = 0; list.length > 1 && d < list.length; d++) {
      g.fillStyle = d === page % list.length ? '#e8eef7' : '#475569';
      g.fillRect(256 - list.length * 10 + d * 20, 276, 10, 5);
    }
    tv.texture.needsUpdate = true;
  }
  tv.update = drawTv;

  // ── 7: energy bar and tired pose near the provider's quota ────────
  var bars = {};
  ctx.showBars = function (on) { Object.keys(bars).forEach(function (id) { bars[id].visible = on; }); };
  function quotaOf(a) { return data ? data.quota[a.pos.provider] : null; }
  function syncBars() {
    Object.keys(bars).forEach(function (id) {
      var a = ctx.actors[id], b = bars[id];
      if (!a || b.userData.a !== a || !(quotaOf(a) >= 60) || b.userData.q !== quotaOf(a)) { drop(b); delete bars[id]; }
    });
    Object.keys(ctx.actors).forEach(function (id) {
      var a = ctx.actors[id], q = quotaOf(a);
      if (bars[id] || !(q >= 60) || !a.data) return;
      var g = bars[id] = new T.Group(), left = Math.max(0.03, (100 - Math.min(100, q)) / 100);
      g.userData = { a: a, q: q };
      var back = new T.Mesh(new T.PlaneGeometry(0.66, 0.13), new T.MeshBasicMaterial({ color: '#1e293b', depthTest: false }));
      var fill = new T.Mesh(new T.PlaneGeometry(0.6 * left, 0.085), new T.MeshBasicMaterial({ color: q > 85 ? '#ef4444' : '#f59e0b', depthTest: false }));
      back.renderOrder = 5; fill.renderOrder = 6;
      fill.position.x = -0.3 * (1 - left);
      g.add(back); g.add(fill);
      a.root.add(g);
    });
  }

  // ── 8: smoke and head in hands on failure; high five on success ───
  var smoke = {}, confetti = [], puff = null;
  var CONFETTI = ['#f87171', '#fbbf24', '#34d399', '#60a5fa', '#c084fc'];
  function syncSmoke() {
    Object.keys(ctx.actors).forEach(function (id) {
      var a = ctx.actors[id], failed = a.mode === 'error', desk = ctx.desks[a.pos.role];
      if (failed && !smoke[id] && desk) {
        var g = smoke[id] = new T.Group();
        puff = new T.SphereGeometry(0.14, 8, 8);
        for (var i = 0; i < 5; i++) g.add(new T.Mesh(puff, new T.MeshBasicMaterial({ color: '#334155', transparent: true, opacity: 0.6, depthWrite: false })));
        g.position.set(desk.spot.x + 0.3, 1.2, desk.spot.z - 0.22);
        ctx.scene.add(g);
      } else if (!failed && smoke[id]) { drop(smoke[id]); delete smoke[id]; }
    });
    Object.keys(smoke).forEach(function (id) { if (!ctx.actors[id]) { drop(smoke[id]); delete smoke[id]; } });
  }
  function burst(at) {
    var g = new T.Group(), geo = new T.PlaneGeometry(0.07, 0.07);
    for (var i = 0; i < 36; i++) {
      var m = new T.Mesh(geo, new T.MeshBasicMaterial({ color: CONFETTI[i % 5], side: T.DoubleSide }));
      m.position.set(at.x, 1.7, at.z);
      m.userData.v = new T.Vector3((Math.random() - 0.5) * 2.4, 1 + Math.random() * 1.8, (Math.random() - 0.5) * 2.4);
      g.add(m);
    }
    ctx.scene.add(g);
    confetti.push({ g: g, t: 0 });
  }

  // ── 24: follow the team's events, then come back ──────────────────
  var fly = null, followBtn = null;
  function follow(role) {
    var a = ctx.actors[role];
    if (!ctx.look.follow || !a || ctx.pip || ctx.play.fp || driving() || fly) return;
    var target = ctx.controls.target.clone(), cam = ctx.camera.position.clone();
    var goal = a.root.position.clone().setY(0.9);
    fly = { at: Date.now(), target: target, cam: cam, goal: goal, near: goal.clone().add(cam.clone().sub(target).multiplyScalar(0.65)) };
  }
  function flyStep() {
    if (!fly) return;
    var t = (Date.now() - fly.at) / 1000;   // wall time: a slow frame rate must not strand the camera
    var k = t < 0.8 ? t / 0.8 : t < 3 ? 1 : Math.max(0, 1 - (t - 3) / 0.8);
    k = k * k * (3 - 2 * k);
    ctx.controls.target.lerpVectors(fly.target, fly.goal, k);
    ctx.camera.position.lerpVectors(fly.cam, fly.near, k);
    ctx.camera.lookAt(ctx.controls.target);
    if (t >= 3.8) fly = null;
  }
  function land() {   // put a camera in flight back where it started
    if (!fly) return;
    ctx.camera.position.copy(fly.cam);
    ctx.controls.target.copy(fly.target);
    fly = null;
  }
  function onGrab() { fly = null; }
  ctx.renderer.domElement.addEventListener('pointerdown', onGrab);
  followBtn = ctx.dock('◎', 'กล้องตามเหตุการณ์', function () {
    ctx.look.follow = !ctx.look.follow;
    if (!ctx.look.follow) land();
    syncDock();
    ctx.saveLook();
    ctx.hint(ctx.look.follow ? 'กล้องตามเหตุการณ์: เปิด' : 'กล้องตามเหตุการณ์: ปิด', 1800);
  });
  function syncDock() { if (followBtn) followBtn.setAttribute('aria-pressed', ctx.look.follow); }

  // ── 23: the Lead's own eyes ───────────────────────────────────────
  var saved = null;
  function firstPerson(on) {
    var lead = ctx.leadActor();
    if (on === !!ctx.play.fp || (on && !lead)) return;
    ctx.play.fp = on;
    ctx.play.keys = {};
    ctx.controls.enabled = !on;
    if (lead) lead.head.visible = !on;
    if (on) {
      land();
      saved = { cam: ctx.camera.position.clone(), target: ctx.controls.target.clone() };
      ctx.play.until = Date.now() + 20000;
      ctx.hint('มุมมอง Lead · W/S เดิน · A/D หัน · V ออก', 3000);
    } else {
      ctx.camera.position.copy(saved.cam);
      ctx.controls.target.copy(saved.target);
      ctx.camera.fov = 46;
      ctx.camera.updateProjectionMatrix();
    }
  }
  ctx.firstPerson = firstPerson;
  function eyes() {
    var lead = ctx.leadActor();
    if (!lead) { firstPerson(false); return; }
    var r = lead.root.rotation.y, p = lead.root.position;
    if (lead.staff) lead.staff.visible = ctx.play.swing > 0;   // held up, it hides the view
    if (ctx.camera.fov !== 68) { ctx.camera.fov = 68; ctx.camera.updateProjectionMatrix(); }
    ctx.camera.position.set(p.x + Math.sin(r) * 0.1, 1.5, p.z + Math.cos(r) * 0.1);
    ctx.camera.lookAt(p.x + Math.sin(r) * 3, 0.9, p.z + Math.cos(r) * 3);
  }

  // ── events between two pushes ─────────────────────────────────────
  function changes() {
    var seen = {};
    var asking = {};
    data.panes.forEach(function (p) { if (p.question) asking[p.role] = 1; });
    Object.keys(data.last).forEach(function (role) {
      var row = data.last[role], was = prev.last && prev.last[role];
      seen[role] = row;
      if (!prev.last || (was && was.id === row.id && was.status === row.status)) return;
      var a = ctx.actors[role];
      if (row.status === 'ok' && a) a.five = Date.now() + 9000;
      follow(role);
    });
    Object.keys(asking).forEach(function (role) { if (prev.asking && !prev.asking[role]) follow(role); });
    prev = { last: seen, asking: asking, project: data.project };
  }

  return {
    apply: function (d) {
      data = d;
      ctx.look = d.look;
      if (prev.project !== d.project) { prev = {}; closeSay(); } // the box was typed to the old project's pane
      changes();
      syncBubbles();
      syncLines();
      syncPiles();
      syncBars();
      syncSmoke();
      drawBoard();
      syncDock();
    },
    // a failed row keeps its owner in the dumps until it is given new work
    mode: function (a, pane, mode, d) {
      var row = d.last[a.id];
      if (row && row.status === 'fail' && !(pane && pane.status === 'running')) return 'error';
      return mode;
    },
    step: function (a, dt, el_) {
      if (asleep(a)) { sleepStep(a, dt, el_); return true; }
      var desk = reviewTarget(a);
      if (desk) { reviewStep(a, desk, dt, el_); return true; }
      return false;
    },
    frame: function (dt, el_) {
      nowMs = Date.now();
      if (Date.now() - pageAt > 20000) nextPage();
      var lead = ctx.leadActor();
      Object.keys(ctx.actors).forEach(function (id) {
        var a = ctx.actors[id], still = !a.knock && !(a === lead && driving());
        if (still && a.mode === 'error' && a.root.position.distanceTo(a.seat) < 0.2) {
          a.la.rotation.set(Math.PI * 0.85, 0, 0.45);
          a.ra.rotation.set(Math.PI * 0.85, 0, -0.45);
          a.head.rotation.x = 0.55;
        } else if (still && quotaOf(a) > 85 && a.mode === 'work' && !asleep(a)) {
          a.body.rotation.x = 0.16;
          a.head.rotation.x = 0.35 + Math.sin(el_ * 2 + a.phase) * 0.12;
        }
        if (a.five && lead && a !== lead) {
          if (nowMs > a.five) a.five = 0;
          else if (a.mode === 'report' && a.root.position.distanceTo(lead.root.position) < 2) {
            a.ra.rotation.set(Math.PI * 0.92, 0, 0);
            if (!lead.knock) lead.ra.rotation.set(Math.PI * 0.92, 0, 0);
            if (!a.cheered) { a.cheered = true; burst(a.root.position); ctx.floatText(a.root.position, '🙌 ไฮไฟว์!'); if (ctx.sound) ctx.sound('cheer'); }
          }
        } else a.cheered = false;
        var bar = bars[id];
        if (bar) {
          bar.position.set(0, a.tag.sprite.position.y - 0.3, 0);
          bar.quaternion.copy(a.root.quaternion).invert().multiply(ctx.camera.quaternion);
        }
        if (!ctx.pip) {
          if (asleep(a)) {
            if (!zzz[id]) { zzz[id] = el('span', 'o3-zzz'); zzz[id].textContent = 'Zzz'; }
            pin(zzz[id], a.root.position.x + 0.28, 1.55 + Math.sin(el_ * 1.5) * 0.08, a.root.position.z);
          } else if (zzz[id]) { zzz[id].remove(); delete zzz[id]; }
        }
      });
      Object.keys(zzz).forEach(function (id) { if (!ctx.actors[id]) { zzz[id].remove(); delete zzz[id]; } });
      Object.keys(bubbles).forEach(function (id) {
        var a = ctx.actors[id];
        if (a) pin(bubbles[id], a.root.position.x, a.tag.sprite.position.y + 0.42, a.root.position.z);
        else bubbles[id].hidden = true;
      });
      Object.keys(smoke).forEach(function (id) {
        smoke[id].children.forEach(function (m, i) {
          var p = (el_ * 0.45 + i / 5) % 1;
          m.position.set(Math.sin(i * 2.4 + el_) * 0.18 * p, p * 1.3, 0);
          m.scale.setScalar(0.6 + p * 1.4);
          m.material.opacity = 0.55 * (1 - p);
        });
      });
      for (var i = confetti.length - 1; i >= 0; i--) {
        var c = confetti[i];
        c.t += dt;
        if (c.t > 1.4) { drop(c.g); confetti.splice(i, 1); continue; }
        c.g.children.forEach(function (m) {
          m.userData.v.y -= 4.5 * dt;
          m.position.addScaledVector(m.userData.v, dt);
          m.rotation.x += dt * 9; m.rotation.y += dt * 6;
        });
      }
      if (say) {
        var who = ctx.actors[say.role];
        if (!who) closeSay();
        else { ctx.play.until = nowMs + 20000; pin(say.input, who.root.position.x, who.tag.sprite.position.y + 0.3, who.root.position.z); }
      }
      if (hintEl && nowMs > hintUntil) {
        var hit = say ? null : interaction();
        var text = hit ? hit.text : '';
        if (text !== hintText) { hintEl.textContent = hintText = text; hintEl.hidden = !text; }
      }
      flyStep();
      if (ctx.play.fp) eyes();
    },
    key: function (e) {
      var down = e.type === 'keydown' && !e.repeat;
      if (e.code === 'KeyV') { if (down) firstPerson(!ctx.play.fp); return true; }
      if (e.code === 'Escape' && ctx.play.fp) { if (down) firstPerson(false); return true; }
      if (e.code === 'KeyE') {
        var hit = down && interaction();
        if (hit) { hintUntil = 0; hit.run(); }
        return true;
      }
      return false;
    },
    click: function (ray) {
      if (ctx.pip) return false;
      if (ray.intersectObject(face, false).length) { ctx.send('backlogDialog'); return true; }
      if (tv.mesh && ray.intersectObject(tv.mesh, false).length) { nextPage(); return true; }
      return false;
    },
    destroy: function () {
      ctx.renderer.domElement.removeEventListener('pointerdown', onGrab);
      made.forEach(function (n) { n.remove(); });
    }
  };
});
})();
