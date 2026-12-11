/* Office 3D, part 2: other projects, dressing up, the pet, the clock, medals,
   ping pong, the team photo, sound and dragging a task onto someone.
   Same plugin shape as office3d_live.js, which loads first and provides
   ctx.el / pin / box / drop / dock / hint / look / interactions. */
(function () {
'use strict';
// index order is what office.json stores (web_office.SHIRTS / HAIR_STYLES / HATS)
var SHIRTS = [['#2563eb', 'น้ำเงิน'], ['#dc2626', 'แดง'], ['#16a34a', 'เขียว'], ['#9333ea', 'ม่วง'], ['#ea580c', 'ส้ม'], ['#0891b2', 'ฟ้าคราม'], ['#db2777', 'ชมพู'], ['#334155', 'เทาเข้ม']];
var HAIRS = ['สั้น', 'มวยผม', 'ตั้งแหลม', 'ยาว'];
var HATS = [['none', 'ไม่ใส่'], ['cap', 'แก๊ป'], ['beanie', 'ไหมพรม'], ['headset', 'หูฟัง'], ['crown', 'มงกุฎ']];
var WEAPONS = [['staff', 'ไม้ไล่'], ['paper', 'หนังสือพิมพ์ม้วน'], ['chicken', 'ไก่ยาง']];
var PETS = [['cat', 'แมว'], ['dog', 'หมา']];
var PHRASES = {
  paper: ['📰 ป้าบ! อ่านข่าวหรือยัง', '📰 แปะ! งานค้างอยู่นะ', '📰 พั่บ! ตื่นได้แล้ว'],
  chicken: ['🐔 ก๊าบบบ!', '🐔 เอ้กอีเอ้กเอ้ก! เช้าแล้ว', '🐔 จิ๊บ! กลับโต๊ะ']
};

(window.OfficePlugins = window.OfficePlugins || []).push(function fun(ctx) {
  var T = window.THREE, host = ctx.container.parentNode, data = null;
  function box(w, h, d, color, x, y, z, parent) { return ctx.box(w, h, d, color, x, y, z, parent, 0.6); }
  function mesh(geo, color, x, y, z, parent) { return ctx.mesh(geo, ctx.mat(color, 0.55), x, y, z, parent); }

  // ── one popup panel at a time ─────────────────────────────────────
  var panel = ctx.pip ? null : ctx.el('div', 'o3-panel cd'), panelKind = '';
  if (panel) panel.hidden = true;
  function closePanel() { if (panel) { panel.hidden = true; panelKind = ''; } }
  function openPanel(kind, title) {
    panel.textContent = '';
    panelKind = kind;
    panel.hidden = false;
    var head = document.createElement('strong');
    head.textContent = title;
    panel.appendChild(head);
  }
  function button(text, cls, onClick, parent) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = cls;
    b.textContent = text;
    b.addEventListener('click', function (e) { e.stopPropagation(); onClick(); });
    (parent || panel).appendChild(b);
    return b;
  }

  // ── 13: the lift to the other projects ────────────────────────────
  var door = new T.Group();
  door.position.set(-5.4, 0, -4.55);
  ctx.group.add(door);
  box(1.5, 2.3, 0.14, '#475569', 0, 1.15, -0.04, door);
  box(0.62, 2.05, 0.05, '#cbd5e1', -0.33, 1.03, 0.06, door);
  box(0.62, 2.05, 0.05, '#cbd5e1', 0.33, 1.03, 0.06, door);
  box(0.5, 0.14, 0.06, '#38bdf8', 0, 2.2, 0.06, door);
  function pickProject() {
    openPanel('lift', 'ไปโปรเจคไหน');
    data.projects.forEach(function (p) {
      button(p.name + (p.running ? ' · ' + p.running + ' กำลังรัน' : '') + (p.active ? ' (อยู่ที่นี่)' : ''), 'b s' + (p.active ? ' off' : ''), function () {
        closePanel();
        if (!p.active) ctx.send('officeProject', { index: p.index });
      });
    });
    button('ปิด', 'b s g', closePanel);
  }
  function leadNear(x, z, d) {
    var lead = ctx.leadActor();
    return lead && Date.now() < ctx.play.until && Math.hypot(lead.root.position.x - x, lead.root.position.z - z) < d;
  }
  ctx.interactions.push(function () {
    if (!data || !leadNear(-5.4, -4.0, 1.4)) return null;
    return { text: 'E เลือกโปรเจค', run: pickProject };
  });

  // ── 14: the building, one floor per project ───────────────────────
  var tower = null, towerKey = '', towerOn = false, floors = [], savedCam = null, towerBtn;
  function nameSprite(text) {
    var c = document.createElement('canvas');
    c.width = 512; c.height = 64;
    var g = c.getContext('2d');
    g.font = '600 38px "Noto Sans Thai", Inter, sans-serif';
    g.fillStyle = ctx.dark() ? '#f8fafc' : '#0f172a';
    g.textBaseline = 'middle';
    g.fillText(text, 4, 32, 504);
    var tex = new T.CanvasTexture(c);
    tex.colorSpace = T.SRGBColorSpace;
    var m = new T.Mesh(new T.PlaneGeometry(4, 0.5), new T.MeshBasicMaterial({ map: tex, transparent: true }));
    return m;
  }
  function buildTower() {
    var key = JSON.stringify(data.projects) + ctx.dark();
    if (key === towerKey) return;
    towerKey = key;
    if (tower) ctx.disposeTree(tower);
    tower = new T.Scene();
    tower.background = new T.Color(ctx.dark() ? '#0f172a' : '#dbeafe');
    tower.add(new T.HemisphereLight('#ffffff', '#64748b', 1.4));
    floors = [];
    data.projects.forEach(function (p, i) {
      var y = i * 1.2 + 0.6, floor = box(5, 1.1, 2.4, p.active ? '#64748b' : '#475569', 0, y, 0, tower);
      floor.userData.index = p.index;
      floors.push(floor);
      for (var w = 0; w < 6; w++) {
        var lit = p.running > 0 || (p.alive > 0 && w < 2);
        var pane = new T.Mesh(new T.PlaneGeometry(0.55, 0.6), new T.MeshBasicMaterial({ color: lit ? '#fde68a' : '#1e293b' }));
        pane.position.set(-1.95 + w * 0.78, y, 1.21);
        tower.add(pane);
      }
      var label = nameSprite(p.name + (p.running ? ' · ' + p.running + ' กำลังรัน' : ''));
      label.position.set(4.7, y, 1.2);
      tower.add(label);
    });
    box(5.6, 0.2, 3, '#334155', 0, 0, 0, tower);
    box(5.4, 0.25, 2.8, '#1e293b', 0, floors.length * 1.2 + 0.1, 0, tower);
  }
  function showTower(on) {
    if (on === towerOn || (on && (!data || !data.projects.length))) return;
    towerOn = on;
    ctx.controls.enabled = !on;
    if (towerBtn) towerBtn.setAttribute('aria-pressed', on);
    if (on) {
      ctx.firstPerson(false);
      closePanel();
      savedCam = { cam: ctx.camera.position.clone(), target: ctx.controls.target.clone() };
      buildTower();
      var mid = data.projects.length * 0.6;
      ctx.controls.target.set(1.4, mid, 0);
      ctx.camera.position.set(1.4, mid + 1, 11 + data.projects.length);
      ctx.camera.lookAt(ctx.controls.target);
      ctx.hint('คลิกชั้นเพื่อเข้าโปรเจค · Esc กลับ', 3000);
    } else {
      ctx.camera.position.copy(savedCam.cam);
      ctx.controls.target.copy(savedCam.target);
      ctx.camera.lookAt(ctx.controls.target);
    }
  }
  towerBtn = ctx.dock('🏢', 'มุมมองตึก', function () { showTower(!towerOn); ctx.focusScene(); });

  // ── 15: dressing up ───────────────────────────────────────────────
  function lookOf(role) { return ctx.look.roles[role] || { hat: 'none', hair: -1, shirt: -1, nick: '' }; }
  function dress(a) {
    var l = lookOf(a.pos.role), key = JSON.stringify(l) + a.pos.color;
    if (a.lookKey === key) return;
    a.lookKey = key;
    a.shirt.color.set(l.shirt >= 0 ? SHIRTS[l.shirt][0] : a.pos.color);
    var extra = a.extra;
    if (extra) ctx.drop(extra);
    extra = a.extra = new T.Group();
    a.head.add(extra);
    var hair = '#' + a.hair.color.getHexString();
    a.cap.visible = true;
    if (l.hair === 1) mesh(new T.SphereGeometry(0.065, 10, 10), hair, 0, 0.16, -0.04, extra);
    if (l.hair === 2) [-0.06, 0, 0.06].forEach(function (x) { mesh(new T.ConeGeometry(0.035, 0.12, 6), hair, x, 0.17, 0, extra); });
    if (l.hair === 3) box(0.24, 0.24, 0.07, hair, 0, -0.06, -0.11, extra);
    if (l.hat === 'cap') {
      mesh(new T.SphereGeometry(0.15, 14, 8, 0, Math.PI * 2, 0, Math.PI * 0.45), '#dc2626', 0, 0.035, 0, extra);
      box(0.16, 0.02, 0.1, '#dc2626', 0, 0.07, 0.17, extra);
    } else if (l.hat === 'beanie') {
      mesh(new T.SphereGeometry(0.148, 14, 10, 0, Math.PI * 2, 0, Math.PI * 0.5), '#0f766e', 0, 0.04, 0, extra);
      mesh(new T.SphereGeometry(0.04, 8, 8), '#f8fafc', 0, 0.2, 0, extra);
    } else if (l.hat === 'headset') {
      mesh(new T.TorusGeometry(0.15, 0.016, 8, 24, Math.PI), '#0f172a', 0, 0.01, 0, extra);
      [-0.15, 0.15].forEach(function (x) { box(0.045, 0.09, 0.07, '#38bdf8', x, 0, 0, extra); });
    } else if (l.hat === 'crown') {
      mesh(new T.CylinderGeometry(0.1, 0.1, 0.05, 14), '#facc15', 0, 0.15, 0, extra);
      for (var i = 0; i < 5; i++) mesh(new T.ConeGeometry(0.025, 0.07, 5), '#facc15', Math.cos(i * 1.257) * 0.085, 0.205, Math.sin(i * 1.257) * 0.085, extra);
    }
    a.nick = l.nick;
    if (!a.knock) ctx.retag(a);
  }

  var dressRole = 'lead';
  function field(label, node) {
    var wrap = document.createElement('label');
    wrap.appendChild(document.createTextNode(label));
    wrap.appendChild(node);
    panel.appendChild(wrap);
    return node;
  }
  function select(options, value, onChange) {
    var s = document.createElement('select');
    options.forEach(function (o) { s.add(new Option(o[1], o[0])); });
    s.value = value;
    s.addEventListener('change', function () { onChange(s.value); });
    return s;
  }
  function save() {
    Object.keys(ctx.actors).forEach(function (id) { dress(ctx.actors[id]); });
    arm();
    pet.build(ctx.look.pet);
    ctx.saveLook();
  }
  function openDress() {
    openPanel('dress', 'แต่งตัวทีม');
    var l = lookOf(dressRole);
    function set(k, v) { var next = Object.assign({}, lookOf(dressRole)); next[k] = v; ctx.look.roles[dressRole] = next; save(); }
    field('ตำแหน่ง', select(data.positions.map(function (p) { return [p.role, p.label]; }), dressRole, function (v) { dressRole = v; openDress(); }));
    var nick = document.createElement('input');
    nick.type = 'text'; nick.maxLength = 16; nick.value = l.nick; nick.placeholder = 'ชื่อเล่น';
    nick.addEventListener('change', function () { set('nick', nick.value.trim()); });
    nick.addEventListener('keydown', function (e) { e.stopPropagation(); });
    field('ชื่อเล่น', nick);
    field('หมวก', select(HATS, l.hat, function (v) { set('hat', v); }));
    field('ทรงผม', select([[-1, 'ค่าเริ่มต้น']].concat(HAIRS.map(function (h, i) { return [i, h]; })), l.hair, function (v) { set('hair', +v); }));
    field('สีเสื้อ', select([[-1, 'สีประจำ role']].concat(SHIRTS.map(function (s, i) { return [i, s[1]]; })), l.shirt, function (v) { set('shirt', +v); }));
    field('อาวุธ Lead', select(WEAPONS, ctx.look.weapon, function (v) { ctx.look.weapon = v; save(); }));
    field('สัตว์เลี้ยง', select(PETS, ctx.look.pet, function (v) { ctx.look.pet = v; save(); }));
    button('ปิด', 'b s', closePanel);
  }
  ctx.dock('👕', 'แต่งตัว', function () { if (panelKind === 'dress') closePanel(); else if (data) openDress(); });

  // ── 16: the Lead's weapon ─────────────────────────────────────────
  function arm() {
    var lead = ctx.leadActor();
    if (!lead || !lead.staff) return;
    var staff = lead.staff, kind = ctx.look.weapon;
    if (!staff.userData.made) {
      staff.userData.made = {
        staff: staff.children.slice(),
        paper: (function () {
          var g = new T.Group();
          mesh(new T.CylinderGeometry(0.07, 0.07, 1.2, 12), '#e2e8f0', 0, 0.12, 0.75, g).rotation.x = Math.PI / 2.2;
          mesh(new T.CylinderGeometry(0.073, 0.073, 0.2, 12), '#64748b', 0, 0.16, 1.0, g).rotation.x = Math.PI / 2.2;
          staff.add(g);
          return [g];
        })(),
        chicken: (function () {
          var g = new T.Group();
          mesh(new T.SphereGeometry(0.18, 14, 12), '#fde047', 0, 0.14, 0.85, g).scale.set(0.8, 0.8, 1.4);
          mesh(new T.SphereGeometry(0.1, 12, 10), '#fde047', 0, 0.28, 1.12, g);
          mesh(new T.ConeGeometry(0.035, 0.1, 6), '#f97316', 0, 0.27, 1.24, g).rotation.x = Math.PI / 2;
          box(0.025, 0.08, 0.09, '#dc2626', 0, 0.39, 1.12, g);
          mesh(new T.CylinderGeometry(0.02, 0.02, 0.5, 8), '#f97316', 0, 0.1, 0.4, g).rotation.x = Math.PI / 2.2;
          staff.add(g);
          return [g];
        })()
      };
    }
    Object.keys(staff.userData.made).forEach(function (k) {
      staff.userData.made[k].forEach(function (o) { o.visible = k === kind; });
    });
    ctx.play.phrases = PHRASES[kind] || null;
  }

  // ── 17: the office pet ────────────────────────────────────────────
  var STROLL = [[3.4, 3.2], [-5.6, 4.4], [-5.2, -2.4], [3.2, -2.6], [7.4, 0.8], [0.2, 7.6], [-3.2, 2.9]];
  var pet = {
    kind: '', g: new T.Group(), body: null, tail: null, goal: 0, wait: 0,
    build: function (kind) {
      if (kind === pet.kind) return;
      pet.kind = kind;
      pet.g.children.slice().forEach(ctx.drop);
      var fur = kind === 'dog' ? '#a16207' : '#9ca3af', dark = kind === 'dog' ? '#713f12' : '#4b5563';
      var b = pet.body = new T.Group();
      pet.g.add(b);
      box(0.22, 0.2, 0.44, fur, 0, 0.26, 0, b);
      box(0.2, 0.19, 0.19, fur, 0, 0.4, 0.27, b);
      [-0.065, 0.065].forEach(function (x) {
        if (kind === 'cat') mesh(new T.ConeGeometry(0.045, 0.1, 4), dark, x, 0.54, 0.27, b);
        else box(0.05, 0.13, 0.07, dark, x * 1.9, 0.38, 0.27, b);
        mesh(new T.SphereGeometry(0.018, 6, 6), '#0f172a', x * 0.8, 0.42, 0.37, b);
        [-0.15, 0.15].forEach(function (z) { box(0.06, 0.17, 0.06, dark, x * 1.2, 0.085, z, b); });
      });
      if (kind === 'dog') box(0.1, 0.07, 0.09, dark, 0, 0.37, 0.4, b);
      pet.tail = box(0.045, 0.045, kind === 'cat' ? 0.32 : 0.18, dark, 0, 0.36, -0.28, b);
      pet.tail.rotation.x = kind === 'cat' ? 0.9 : 0.5;
    },
    // lie down beside whoever has been working longest (over a minute), else stroll
    frame: function (dt, el, now) {
      var best = null;
      Object.keys(ctx.actors).forEach(function (id) {
        var a = ctx.actors[id];
        if (a.mode !== 'work' || id === 'lead') { a.workSince = 0; return; }
        if (!a.workSince) a.workSince = now;
        if (now - a.workSince > 60000 && (!best || a.workSince < best.workSince)) best = a;
      });
      var to = best ? [best.seat.x - 0.7, best.seat.z + 0.2] : STROLL[pet.goal % STROLL.length];
      var p = pet.g.position, dx = to[0] - p.x, dz = to[1] - p.z, d = Math.hypot(dx, dz);
      var moving = d > 0.12 && (best || pet.wait <= 0);
      if (moving) {
        var k = Math.min(1, dt * 1.1 / d);
        p.x += dx * k; p.z += dz * k;
        pet.g.rotation.y = Math.atan2(dx, dz);
        pet.body.position.y = Math.abs(Math.sin(el * 11)) * 0.025;
      } else if (best) {
        pet.body.position.y = -0.14 + Math.sin(el * 1.6) * 0.008;   // asleep on the floor
      } else {
        pet.body.position.y = 0;
        if (pet.wait <= 0) { pet.wait = 3 + Math.random() * 5; }
        pet.wait -= dt;
        if (pet.wait <= 0) pet.goal = Math.floor(Math.random() * STROLL.length);
      }
      pet.tail.rotation.y = Math.sin(el * (moving ? 7 : 2)) * 0.5;
    }
  };
  pet.g.position.set(3.4, 0, 3.2);
  ctx.scene.add(pet.g);
  pet.build('cat');

  // ── 18: the light of the hour ─────────────────────────────────────
  var phase = '', checkedAt = 0;
  function phaseOf(h) { return h >= 19 || h < 6 ? 'night' : h >= 17 ? 'evening' : 'day'; }
  function daylight(force) {
    var next = phaseOf(new Date().getHours());
    if (next === phase && !force) return;
    phase = next;
    ctx.retheme();   // theme values first, then this hour on top
    var tint = { day: null, evening: ['#fdba74', 0.4, 0.85, '#ffb066'], night: ['#0b1330', 0.65, 0.55, '#93a5ff'] }[phase];
    ctx.lights.sun.color.set(tint ? tint[3] : '#fffdf5');
    if (!tint) return;
    ctx.lights.sun.intensity *= tint[2];
    ctx.lights.ambient.intensity *= tint[2] + 0.1;
    ctx.scene.background.lerp(new T.Color(tint[0]), tint[1]);
    ctx.scene.fog.color.copy(ctx.scene.background);
  }
  function yawn(a, el) {
    var t = (el + a.phase * 7) % 18;
    if (t > 1.6 || (a.mode !== 'rest' && a.mode !== 'away') || a.knock) return;
    var k = Math.sin(t / 1.6 * Math.PI);
    a.la.rotation.set(0, 0, -2.4 * k);
    a.ra.rotation.set(0, 0, 2.4 * k);
    a.head.rotation.x = -0.4 * k;
  }

  // ── 19: today's coins and cup, from the ledger ────────────────────
  var medals = {};
  function syncMedals() {
    Object.keys(medals).forEach(function (r) {
      var m = data.medals[r];
      if (!m || !ctx.desks[r] || medals[r].userData.key !== m.closed + ':' + m.first) { ctx.drop(medals[r]); delete medals[r]; }
    });
    Object.keys(data.medals).forEach(function (r) {
      var m = data.medals[r], desk = ctx.desks[r];
      if (!desk || medals[r]) return;
      var g = medals[r] = new T.Group();
      g.userData = { key: m.closed + ':' + m.first, text: desk.pos.label + ': ปิด ' + m.closed + ' ใบวันนี้' + (m.first ? ' · ผ่านรอบแรก ' + m.first : '') };
      for (var i = 0; i < Math.min(5, m.closed); i++) mesh(new T.CylinderGeometry(0.06, 0.06, 0.022, 14), '#fbbf24', -0.78, 0.78 + i * 0.026, 0.02, g);
      if (m.first) {
        box(0.1, 0.04, 0.1, '#475569', -0.78, 0.79, -0.24, g);
        mesh(new T.CylinderGeometry(0.075, 0.03, 0.12, 12), '#facc15', -0.78, 0.9, -0.24, g);
      }
      g.position.set(desk.spot.x, 0, desk.spot.z);
      desk.group.add(g);
    });
  }

  // ── 20: ping pong with whoever is free (Space hits, Esc leaves) ───
  var TABLE = { x: -7.1, z: 1.4, left: -8.25, right: -5.95 };
  var game = null;
  var ball = new T.Mesh(new T.SphereGeometry(0.06, 10, 10), new T.MeshBasicMaterial({ color: '#ffffff' }));
  ball.visible = false;
  ctx.group.add(ball);
  function freeActor() {
    return Object.keys(ctx.actors).map(function (id) { return ctx.actors[id]; }).filter(function (a) {
      return a.id !== 'lead' && !a.knock && (a.mode === 'away' || a.mode === 'rest');
    })[0];
  }
  function score() { ctx.hint('คุณ ' + game.me + ' : ' + game.them + ' ' + ctx.tagName(game.rival) + ' · Space ตี · Esc ออก', 600000); }
  function startGame() {
    var rival = freeActor();
    if (!rival) { ctx.hint('ไม่มีตัวว่าง', 2000); return; }
    game = { rival: rival, me: 0, them: 0, x: TABLE.left, dir: 1, speed: 1.6, wait: 1.2, swung: 0, lane: 0 };
    ctx.play.until = 0;   // the Lead stands at the table, not under the keys
    ctx.play.keys = {};
    closePanel();
    score();
  }
  function endGame() {
    if (!game) return;
    game = null;
    ball.visible = false;
    ctx.hint('');
    ctx.play.until = Date.now() + 5000;
  }
  function serve(from) {
    game.x = from; game.dir = from === TABLE.left ? 1 : -1;
    game.speed = 1.6; game.wait = 1; game.lane = (Math.random() - 0.5) * 0.7;
  }
  function gameFrame(dt, el) {
    var lead = ctx.leadActor();
    if (!lead || !ctx.actors[game.rival.id]) { endGame(); return; }
    ball.visible = true;
    game.swung = Math.max(0, game.swung - dt);
    if (game.wait > 0) game.wait -= dt;
    else game.x += game.dir * game.speed * dt;
    if (game.dir < 0 && game.x <= TABLE.left) {
      if (Math.random() < 0.15) { game.me++; score(); serve(TABLE.left); }
      else { game.dir = 1; game.rival.swing = 0.25; if (ctx.sound) ctx.sound('pong'); }
    } else if (game.dir > 0 && game.x >= TABLE.right) {
      if (game.swung > 0) { game.dir = -1; game.speed = Math.min(3.4, game.speed + 0.15); if (ctx.sound) ctx.sound('pong'); }
      else if (game.x > TABLE.right + 0.35) { game.them++; score(); serve(TABLE.left); }
    }
    var t = (game.x - TABLE.left) / (TABLE.right - TABLE.left);
    ball.position.set(game.x, 0.86 + Math.abs(Math.sin(t * Math.PI * 1.5)) * 0.32, TABLE.z + game.lane * (t - 0.5));
  }
  function gameStep(a, dt, el, spotX, face, swinging) {
    if (!ctx.walk(a, new T.Vector3(spotX, 0, TABLE.z), dt, el)) return;
    ctx.stand(a, el);
    ctx.turn(a, face, dt);
    a.ra.rotation.x = swinging > 0 ? Math.PI * 0.65 : Math.PI / 3;
  }
  ctx.interactions.push(function () {
    if (game || !leadNear(TABLE.right + 0.4, TABLE.z, 1.6)) return null;
    return { text: 'E เล่นปิงปอง', run: startGame };
  });

  // ── 21: team photo ────────────────────────────────────────────────
  var shoot = null, count = ctx.pip ? null : ctx.el('div', 'o3-count');
  if (count) count.hidden = true;
  function startPhoto() {
    if (shoot) return;
    endGame(); showTower(false); ctx.firstPerson(false); closePanel();
    ctx.play.until = 0;
    var ids = Object.keys(ctx.actors), spots = {};
    ids.forEach(function (id, i) {
      var row = Math.floor(i / 9), n = Math.min(9, ids.length - row * 9);
      spots[id] = new T.Vector3(-1 + (i % 9 - (n - 1) / 2) * 0.62 + (row % 2) * 0.31, 0, 10.2 - row * 0.5);
    });
    shoot = { spots: spots, t: 0, count: 0, saved: { cam: ctx.camera.position.clone(), target: ctx.controls.target.clone() } };
    ctx.controls.enabled = false;
    ctx.hint('เข้าแถวถ่ายรูป…', 4000);
  }
  function aim() {
    ctx.camera.position.set(-1, 2.5, 15.2);
    ctx.camera.lookAt(-1, 0.9, 9.8);
  }
  function endPhoto() {
    ctx.camera.position.copy(shoot.saved.cam);
    ctx.controls.target.copy(shoot.saved.target);
    ctx.controls.enabled = true;
    shoot = null;
    count.hidden = true;
  }
  function photoFrame(dt) {
    aim();
    shoot.t += dt;
    var there = Object.keys(shoot.spots).every(function (id) {
      var a = ctx.actors[id];
      return !a || a.root.position.distanceTo(shoot.spots[id]) < 0.2;
    });
    if (!shoot.count && (there || shoot.t > 9)) shoot.count = Date.now();
    if (!shoot.count) return;
    var left = 3 - Math.floor((Date.now() - shoot.count) / 1000);
    count.hidden = false;
    count.textContent = left > 0 ? left : '📸';
    if (left > 0) return;
    ctx.showBars(false);
    ctx.renderer.render(ctx.scene, ctx.camera);   // read the canvas right after drawing it
    var url = ctx.renderer.domElement.toDataURL('image/png');
    ctx.showBars(true);
    ctx.send('officePhoto', { b64: url.slice(url.indexOf(',') + 1) });
    endPhoto();
  }
  ctx.dock('📷', 'ถ่ายภาพหมู่', function () { startPhoto(); ctx.focusScene(); });

  // ── 22: sounds, synthesised, off unless asked for ─────────────────
  var audio = null, nextType = 0, nextCoffee = 0, swung = false, soundBtn;
  function tone(freq, dur, gain, type, delay) {
    var o = audio.createOscillator(), g = audio.createGain(), t = audio.currentTime + (delay || 0);
    o.type = type || 'sine';
    o.frequency.setValueAtTime(freq, t);
    g.gain.setValueAtTime(gain, t);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    o.connect(g); g.connect(audio.destination);
    o.start(t); o.stop(t + dur);
  }
  function play(name) {
    if (!audio || audio.state !== 'running' || !ctx.look.sound || ctx.pip) return;
    if (name === 'type') tone(1700 + Math.random() * 900, 0.025, 0.02, 'square');
    else if (name === 'coffee') for (var i = 0; i < 6; i++) tone(220 + Math.random() * 140, 0.09, 0.035, 'sine', i * 0.11);
    else if (name === 'hit') { tone(140, 0.16, 0.18, 'triangle'); tone(70, 0.2, 0.18); }
    else if (name === 'pong') tone(900, 0.05, 0.08, 'triangle');
    else if (name === 'cheer') [523, 659, 784].forEach(function (f, i) { tone(f, 0.18, 0.07, 'triangle', i * 0.08); });
  }
  ctx.sound = play;
  function wake() {
    var Ctor = window.AudioContext || window.webkitAudioContext;
    if (!audio && Ctor) audio = new Ctor();
    if (audio && audio.state === 'suspended') audio.resume();
  }
  function gesture() { if (ctx.look.sound && !ctx.pip) wake(); }
  host.addEventListener('pointerdown', gesture);
  function syncSound() {
    if (!soundBtn) return;
    soundBtn.textContent = ctx.look.sound ? '🔊' : '🔈';
    soundBtn.setAttribute('aria-pressed', ctx.look.sound);
  }
  soundBtn = ctx.dock('🔈', 'เสียงบรรยากาศ', function () {
    ctx.look.sound = !ctx.look.sound;
    if (ctx.look.sound) wake();
    syncSound();
    ctx.saveLook();
  });
  function soundFrame(now) {
    if (!ctx.look.sound || ctx.pip) return;
    if (ctx.play.swing > 0 && !swung) play('hit');
    swung = ctx.play.swing > 0;
    if (now > nextType) {
      nextType = now + 90 + Math.random() * 260;
      if (Object.keys(ctx.actors).some(function (id) { return ctx.actors[id].mode === 'work'; })) play('type');
    }
    if (now > nextCoffee) { if (nextCoffee) play('coffee'); nextCoffee = now + 20000 + Math.random() * 20000; }
  }

  // ── 2: a task card dropped on someone ─────────────────────────────
  // The UI has no "assign" handler, so this drafts the request to the Lead.
  var TASK = 'application/x-takkub-task';
  function onOver(e) { if (Array.prototype.indexOf.call(e.dataTransfer.types, TASK) >= 0) e.preventDefault(); }
  function onDrop(e) {
    var title = e.dataTransfer.getData(TASK);
    if (!title) return;
    e.preventDefault();
    var hit = ctx.ray(e).intersectObjects(ctx.clickable, false)[0];
    var id = hit && (hit.object.userData.actor || hit.object.userData.screen), a = id && ctx.actors[id];
    if (!a) { ctx.hint('วางบนตัวละครหรือจอของเขา', 2200); return; }
    var role = a.pos.role;
    openPanel('assign', 'มอบ "' + title + '" ให้ ' + ctx.tagName(a) + '?');
    button('ร่างข้อความถึง Lead', 'b s p', function () {
      closePanel();
      if (ctx.hooks.onDraft) ctx.hooks.onDraft('มอบงาน "' + title + '" ให้ ' + role + ' หน่อย');
    });
    button('ยกเลิก', 'b s', closePanel);
  }
  if (!ctx.pip) {
    host.addEventListener('dragover', onOver);
    host.addEventListener('drop', onDrop);
  }

  return {
    apply: function (d, retint) {
      data = d;
      Object.keys(ctx.actors).forEach(function (id) { dress(ctx.actors[id]); });
      arm();
      pet.build(ctx.look.pet);
      daylight(retint);
      syncMedals();
      syncSound();
      if (towerOn) buildTower();
    },
    step: function (a, dt, el) {
      if (shoot && shoot.spots[a.id]) {
        if (ctx.walk(a, shoot.spots[a.id], dt, el)) { ctx.stand(a, el); ctx.turn(a, 0, dt); a.head.rotation.set(0, 0, 0); }
        return true;
      }
      if (game && a.id === 'lead') { gameStep(a, dt, el, TABLE.right + 0.4, -Math.PI / 2, game.swung); return true; }
      if (game && a === game.rival) {
        a.swing = Math.max(0, (a.swing || 0) - dt);
        a.activity = null;
        gameStep(a, dt, el, TABLE.left - 0.4, Math.PI / 2, a.swing);
        return true;
      }
      return false;
    },
    frame: function (dt, el, now) {
      if (now - checkedAt > 60000) { checkedAt = now; daylight(false); }
      if (new Date(now).getHours() < 5) Object.keys(ctx.actors).forEach(function (id) { yawn(ctx.actors[id], el); });
      pet.frame(dt, el, now);
      if (game) gameFrame(dt, el);
      if (shoot) photoFrame(dt);
      soundFrame(now);
    },
    view: function () { return towerOn ? tower : null; },
    key: function (e) {
      var down = e.type === 'keydown' && !e.repeat;
      if (e.code === 'Escape' && (game || towerOn || shoot || panelKind)) {
        if (down) { if (shoot) endPhoto(); else if (game) endGame(); else if (towerOn) showTower(false); else closePanel(); }
        return true;
      }
      if (towerOn || shoot) return true;
      if (!game) return false;
      if (e.code === 'Space') { if (down) game.swung = 0.3; return true; }
      return /^(Key[WASDFJ]|Arrow)/.test(e.code);
    },
    click: function (ray) {
      if (towerOn) {
        var floor = ray.intersectObjects(floors, false)[0];
        if (floor) { showTower(false); ctx.send('officeProject', { index: floor.object.userData.index }); }
        return true;
      }
      var keys = Object.keys(medals);
      for (var i = 0; i < keys.length; i++) {
        if (ray.intersectObject(medals[keys[i]], true).length) { ctx.hint(medals[keys[i]].userData.text, 3000); return true; }
      }
      return false;
    },
    destroy: function () {
      host.removeEventListener('dragover', onOver);
      host.removeEventListener('drop', onDrop);
      host.removeEventListener('pointerdown', gesture);
      if (tower) ctx.disposeTree(tower);
      if (audio) audio.close();
    }
  };
});
})();
