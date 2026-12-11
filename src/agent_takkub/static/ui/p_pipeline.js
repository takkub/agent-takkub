// Pipeline page: template list (select / duplicate / delete) + hop builder.
// Hop edits are staged with SettingsAPI.setVal('pipeline','builder',…); the Qt
// SettingsWindow writes them on "บันทึกและใช้". Duplicate / Delete run the
// original handlers via act().
(function () {
  var A = window.SettingsAPI, esc = A.esc, P = 'pipeline';
  var st = document.createElement('style');
  st.textContent =
    '.p-wrap{display:grid;grid-template-columns:200px minmax(0,1fr);gap:14px;align-items:start}' +
    '.p-list{display:flex;flex-direction:column;gap:4px}' +
    '.p-tpl{display:flex;align-items:center;gap:6px;height:34px;padding:0 10px;border-radius:10px;border:1px solid transparent;background:transparent;color:var(--tx);cursor:pointer;text-align:left;font:inherit}' +
    '.p-tpl:hover{background:var(--hov)}.p-tpl.on{background:var(--selbg);border-color:var(--sel);font-weight:600}' +
    '.p-tpl .nm{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}' +
    '.p-pal{display:flex;flex-wrap:wrap;gap:6px;align-items:center}' +
    '.p-chip{height:24px;padding:0 10px;border-radius:12px;border:1px solid var(--bd2);background:transparent;color:var(--tx);cursor:pointer;font:inherit;font-size:12px;font-weight:600;display:inline-flex;align-items:center;gap:6px}' +
    '.p-chip:hover{background:var(--hov)}.p-chip.dim{color:var(--tx3);border-style:dashed}' +
    '.p-pill{display:inline-flex;align-items:center;gap:6px;height:26px;padding:0 4px 0 10px;border-radius:13px;background:var(--panel2);border:1px solid var(--bd)}' +
    '.p-pill.dim{opacity:.6}.p-pill button{border:0;background:transparent;color:var(--tx3);cursor:pointer;width:18px;height:18px;padding:0;display:inline-flex;align-items:center;justify-content:center;border-radius:9px}' +
    '.p-pill button:hover{color:var(--err);background:var(--hov)}' +
    '.p-add{border:1px dashed var(--bd2);background:transparent;color:var(--tx2);border-radius:10px;height:34px;cursor:pointer;font:inherit}.p-add:hover{color:var(--tx);border-color:var(--sel)}' +
    '.p-empty{padding:16px;border:1px dashed var(--bd2);border-radius:10px;text-align:center}' +
    '@media (max-width:900px){.p-wrap{grid-template-columns:minmax(0,1fr)}}';
  document.head.appendChild(st);

  var sel = '', seenFocus = 0;
  function clone(o) { return JSON.parse(JSON.stringify(o == null ? {} : o)); }
  function dot(c) { return '<span class="rl" style="background:' + esc(c) + '"></span>'; }
  function roleOn(f, role) {
    var rp = A.cur('roles', 'team_preset'), bp = (A.base('roles') || {}).team_preset;
    if (rp && bp && rp !== bp && f.en_preset[role] && rp in f.en_preset[role]) return !!f.en_preset[role][rp];
    return f.en_base[role] !== false;
  }
  function curField() {
    var S = A.state(), d = S && S.pages[P], out = null;
    if (d && d.schema) d.schema.forEach(function (c) { c.fields.forEach(function (x) { if (x.type === 'p_builder') out = x; }); });
    return out;
  }
  function edit(fn) {
    var nv = clone(A.cur(P, 'builder')); if (!nv.templates || !nv.templates[sel]) return;
    fn(nv.templates[sel]); A.setVal(P, 'builder', nv);
    var hops = nv.templates[sel], key = JSON.stringify(hops);
    if (!A.same(hops, (A.base(P).builder.templates || {})[sel])) A.act(P, 'summary', { tid: sel, key: key, hops: hops, preset: A.cur('roles', 'team_preset') });
  }
  function entry(role) { return { role: role, cwd: '', requiresCommit: false, autoChain: false }; }

  A.types.p_noop = { render: function () { return ''; } };

  A.types.p_builder = {
    render: function (page, f, v) {
      var tpls = f.templates, T = (v && v.templates) || {};
      var vals = A.base(P) || {}, focus = vals.focus || {};
      if (focus.n && focus.n !== seenFocus) { seenFocus = focus.n; if (focus.tid) sel = focus.tid; }
      if (!tpls.some(function (t) { return t.id === sel; })) sel = (vals.selected && T[vals.selected]) ? vals.selected : (tpls[0] ? tpls[0].id : '');
      if (!tpls.length) return '<div class="p-empty"><span class="h2">ยังไม่มี template</span><p class="fa">Duplicate จาก template ที่มีอยู่เพื่อเริ่ม</p></div>';
      var cur = tpls.filter(function (t) { return t.id === sel; })[0];
      var hops = T[sel] || [];
      var h = '<div class="p-wrap"><div class="c" style="gap:8px"><div class="p-list" role="listbox" aria-label="template ที่บันทึกไว้">';
      tpls.forEach(function (t) {
        h += '<button class="p-tpl' + (t.id === sel ? ' on' : '') + '" role="option" aria-selected="' + (t.id === sel) + '" data-p-sel="' + esc(t.id) + '" title="' + esc(t.name) + '"><span class="nm">' + esc(t.name) + '</span>' + (t.builtin ? '<span class="ch fl" style="height:18px;font-size:10.5px">BUILT-IN</span>' : '') + '</button>';
      });
      h += '</div><div class="r"><button class="b s" data-p-dup="1">' + A.icon('copy', 13) + 'Duplicate</button><button class="b s' + (cur && cur.builtin ? ' off' : '') + '" data-p-del="1"' + (cur && cur.builtin ? ' disabled title="template ที่มากับระบบลบไม่ได้"' : '') + '>' + A.icon('trash', 13) + 'Delete</button></div></div>';

      h += '<div class="c" style="gap:12px;min-width:0"><div class="cd in2 p-pal"><span class="fa">+ hop เดี่ยวจาก role:</span>';
      f.palette.forEach(function (role) {
        var on = roleOn(f, role);
        h += '<button class="p-chip' + (on ? '' : ' dim') + '" data-p-pal="' + esc(role) + '"' + (on ? '' : ' title="ปิดอยู่ — จะถูกข้ามตอนรัน"') + '>' + dot(on ? f.colors[role] : 'var(--tx3)') + esc(f.labels[role] || role) + '</button>';
      });
      h += '</div>';

      var live = ((vals.summary || {})[sel]) || null, key = JSON.stringify(hops), lines;
      if (A.same(hops, (A.base(P).builder.templates || {})[sel])) lines = f.summaries[sel] || [];
      else lines = (live && live.key === key) ? live.lines : null;
      if (hops.length) h += '<p class="fa" style="white-space:pre-line">' + (lines ? esc(lines.join('\n')) : 'กำลังสรุป…') + '</p>';

      if (!hops.length) h += '<div class="p-empty"><span class="h2">ยังไม่มี hop</span><p class="fa">กดชื่อ role ด้านบน หรือ “Add hop” เพื่อเริ่ม</p></div>';
      hops.forEach(function (hop, i) {
        var used = {};
        hop.forEach(function (e) { used[e.role] = 1; });
        h += '<div class="cd in2 c" style="gap:8px"><div class="r"><span class="h2">HOP ' + (i + 1) + '</span>' + (hop.length > 1 ? '<span class="ch wa">parallel</span>' : '') + '<span class="sp"></span><button class="ic" data-p-rmhop="' + i + '" aria-label="ลบ hop ' + (i + 1) + '" title="ลบ hop นี้">' + A.icon('x', 13) + '</button></div><div class="r w">';
        hop.forEach(function (e) {
          var on = roleOn(f, e.role);
          h += '<span class="p-pill' + (on ? '' : ' dim') + '"' + (on ? '' : ' title="ปิดอยู่ — จะถูกข้ามตอนรัน"') + '>' + dot(on ? (f.colors[e.role] || 'var(--tx3)') : 'var(--tx3)') + esc(f.labels[e.role] || e.role) +
            (f.brains.indexOf(e.role) >= 0 ? '<span class="ch" title="ความเห็นที่สอง — ไม่ใช่ตำแหน่งในทีม" style="height:18px;font-size:10.5px">สมองเสริม</span>' : '') +
            '<button data-p-rmrole="' + i + '|' + esc(e.role) + '" aria-label="เอา ' + esc(f.labels[e.role] || e.role) + ' ออกจาก hop ' + (i + 1) + '">' + A.icon('x', 11) + '</button></span>';
        });
        h += '<select class="in" style="height:26px;width:132px;font-size:12px" data-p-addrole="' + i + '" aria-label="เพิ่ม role ใน hop ' + (i + 1) + '"><option value="">+ เพิ่ม role</option>';
        f.sections.forEach(function (s) {
          var av = s.roles.filter(function (r) { return !used[r]; });
          if (!av.length) return;
          h += '<optgroup label="' + esc(s.label) + '">' + av.map(function (r) { return '<option value="' + esc(r) + '">' + esc(f.labels[r] || r) + '</option>'; }).join('') + '</optgroup>';
        });
        h += '</select></div></div>';
        if (i < hops.length - 1) h += '<p class="fa" style="text-align:center">↓ รอครบทุกตำแหน่ง</p>';
      });
      h += '<button class="p-add" data-p-addhop="1">+ Add hop</button></div></div>';
      return h;
    }
  };

  document.addEventListener('click', function (e) {
    var t = e.target.closest('button'); if (!t) return;
    var d = t.dataset;
    if (d.pSel) { sel = d.pSel; A.render(); }
    else if (d.pDup) A.act(P, 'duplicate', { tid: sel });
    else if (d.pDel) A.act(P, 'delete', { tid: sel });
    else if (d.pPal) edit(function (hops) { hops.push([entry(d.pPal)]); });
    else if (d.pAddhop) edit(function (hops) { hops.push([]); });
    else if (d.pRmhop !== undefined) edit(function (hops) { hops.splice(parseInt(d.pRmhop, 10), 1); });
    else if (d.pRmrole) {
      var a = d.pRmrole.split('|'), i = parseInt(a[0], 10);
      edit(function (hops) { if (hops[i]) hops[i] = hops[i].filter(function (x) { return x.role !== a[1]; }); });
    }
  });
  document.addEventListener('change', function (e) {
    var el = e.target, d = el.dataset;
    if (!d || d.pAddrole === undefined || !el.value) return;
    var i = parseInt(d.pAddrole, 10);
    edit(function (hops) { if (hops[i]) hops[i].push(entry(el.value)); });
  });
})();
