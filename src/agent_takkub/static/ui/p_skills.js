// Skills Settings page: Catalog (list + detail, auto-detect, new skill, delete) and
// Matrix (skill x role toggles). Matrix edits are staged (SettingsAPI.setVal) and
// saved by "บันทึกและใช้"; catalog create/delete/autoskills run through act().
(function () {
  var PAGE = 'skills';
  var tab = 'catalog', sel = '', filter = '', confirmDel = '';
  var draft = { nm: '', ds: '', ins: '', gl: false, sent: false };
  var asSel = {}, asKey = '', timer = 0;

  var css = document.createElement('style');
  css.textContent =
    '.sk-ta{height:auto;padding:9px 11px;align-items:flex-start}.sk-ta textarea{background:transparent;border:0;outline:0;flex:1;min-width:0;min-height:64px;resize:vertical;user-select:text;font-family:inherit}' +
    '.sk-row{min-width:0;max-width:100%;width:100%;align-self:stretch}#smain .sk-row>.sk-side{flex:0 0 280px;min-width:0}#smain .sk-row>.sp{flex:1 1 0;min-width:0;overflow-wrap:anywhere}.sk-list{max-height:300px;overflow:auto}.sk-list .nv{flex:none;height:30px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;display:block;line-height:30px}' +
    '.sk-mx{overflow:auto;max-height:420px;border:1px solid var(--bd);border-radius:10px}.sk-mx table{border-collapse:collapse;min-width:100%}' +
    '.sk-mx th,.sk-mx td{padding:5px 8px;border-bottom:1px solid var(--bd);text-align:center;white-space:nowrap}.sk-mx th{font-size:11.5px;color:var(--tx2);font-weight:600;position:sticky;top:0;background:var(--panel2);z-index:1}' +
    '.sk-mx td:first-child,.sk-mx th:first-child{text-align:left;position:sticky;left:0;background:var(--panel2);z-index:2}.sk-pre{white-space:pre-wrap;word-break:break-word}';
  document.head.appendChild(css);

  function render(page, f, v, api) {
    var h = '<div class="c" style="gap:12px">';
    h += '<div class="tb"><button class="' + (tab === 'catalog' ? 'on' : '') + '" data-sk="tab|catalog">Catalog</button><button class="' + (tab === 'matrix' ? 'on' : '') + '" data-sk="tab|matrix">Matrix</button></div>';
    h += tab === 'catalog' ? catalog(f, api) : matrix(f, v, api);
    h += '</div>';
    pollIfBusy(f);
    return h;
  }

  function pollIfBusy(f) {
    var a = f.autoskills || {};
    var busy = a.state === 'scanning' || a.state === 'installing' || a.reload;
    if (busy && !timer) timer = setTimeout(function () { timer = 0; window.SettingsAPI.act(PAGE, 'refresh', {}); }, 1500);
  }

  // ── Catalog ────────────────────────────────────────────────────────
  function catalog(f, api) {
    var e = api.esc, skills = f.skills || [];
    if (!sel || !skills.some(function (s) { return s.name === sel; })) sel = skills.length ? skills[0].name : '';
    var h = '';
    if (!skills.length) {
      h += '<div class="cd in2 c" style="gap:4px"><span class="h2">ยังไม่มี skill</span><p class="fa">ยังไม่มี .claude/skills/*/SKILL.md ในโปรเจคนี้หรือ cockpit checkout — สร้างใหม่ด้านล่าง หรือดึงตาม stack ของโปรเจค</p></div>';
    } else {
      var cur = skills.filter(function (s) { return s.name === sel; })[0];
      h += '<div class="sk-row" style="display:flex;gap:14px;align-items:flex-start"><div class="cd in2 c sk-side" style="gap:6px;padding:8px">' +
        '<label class="in">' + api.icon('search', 13) + '<input data-sk-filter placeholder="ค้นหา skill…" aria-label="ค้นหา skill" value="' + e(filter) + '"></label><div class="sk-list c" style="gap:2px">' +
        skills.map(function (s) {
          var hide = filter && (s.name + ' ' + s.desc).toLowerCase().indexOf(filter.toLowerCase()) < 0;
          return '<button class="nv' + (s.name === sel ? ' on' : '') + '" data-sk="pick|' + e(s.name) + '" data-nm="' + e((s.name + ' ' + s.desc).toLowerCase()) + '" title="' + e(s.desc || s.name) + '"' + (hide ? ' style="display:none"' : '') + '>' + e(s.name) + '</button>';
        }).join('') + '</div></div>';
      h += '<div class="cd in2 c sp" style="gap:8px;min-width:0"><div class="r"><span class="h2 sp" style="word-break:break-all">' + e(cur.name) + '</span><span class="ch mo">' + e(cur.tokens) + '</span></div>' +
        '<p class="mu">' + e(cur.desc || '(ไม่มี description ใน frontmatter)') + '</p>' +
        '<p class="fa mo" style="word-break:break-all">' + e(cur.path) + '</p>' +
        '<div class="r w">' + (cur.roles.length ? '<span class="fa">อ้างถึงโดย role:</span>' + cur.roles.map(function (r) { return '<span class="ch">' + e(r) + '</span>'; }).join('') : '<span class="fa">ยังไม่มี role ไหนอ้างถึง skill นี้</span>') + '</div>';
      if (cur.deletable) {
        h += '<div class="r">' + (confirmDel === cur.name
          ? '<span class="fa er">ลบทั้งโฟลเดอร์ — undo ไม่ได้</span><button class="b s d" data-sk="del|' + e(cur.name) + '">ยืนยันลบ</button><button class="b s g" data-sk="delcancel|">ยกเลิก</button>'
          : '<button class="b s d" data-sk="delask|' + e(cur.name) + '">' + api.icon('trash', 13) + 'ลบ skill นี้</button>') + '</div>';
      } else {
        h += '<p class="fa">skill ที่มากับ cockpit ลบจากหน้านี้ไม่ได้</p>';
      }
      h += '</div></div>';
    }
    h += autoskills(f, api) + newSkill(f, api);
    return h;
  }

  function autoskills(f, api) {
    var e = api.esc, a = f.autoskills || {}, st = a.state || 'idle', noproj = !f.writable;
    var h = '<div class="cd in2 c" style="gap:9px"><div class="r"><div class="c sp" style="gap:3px"><span class="h2">Auto-detect skills</span><p class="fa">สแกน stack ของโปรเจคด้วย autoskills CLI แล้วเสนอ skill ที่เข้ากัน ไม่เขียนไฟล์จนกว่าจะเลือกและกดยืนยัน</p></div>';
    var busy = st === 'scanning' || st === 'installing';
    if (st === 'idle' || st === 'done' || st === 'error' || busy)
      h += '<button class="b' + ((noproj || busy) ? ' off' : '') + '" data-sk="asscan|"' + ((noproj || busy) ? ' disabled' : '') + '>ดึง skill ตาม stack</button>';
    h += '</div>';
    if (noproj) h += '<p class="fa">! ไม่มี active project ให้สแกน — เปิดผ่านโปรเจคเพื่อใช้ส่วนนี้</p>';
    if (busy) h += '<p class="mu r"><span class="dt wa"></span>' + e(a.message || '') + '</p>';
    if (st === 'preview') {
      var key = (a.candidates || []).map(function (c) { return c.name; }).join('|');
      if (key !== asKey) { asKey = key; asSel = {}; (a.candidates || []).forEach(function (c) { asSel[c.name] = !!c.checked; }); }
      if ((a.stack || []).length) h += '<div class="r w"><span class="fa">Stack ที่ตรวจพบ:</span>' + a.stack.map(function (s) { return '<span class="ch">' + e(s) + '</span>'; }).join('') + '</div>';
      h += '<p class="fa wa">skill ที่ติดตั้งคือ instruction ที่ทุก pane ในโปรเจคนี้อ่านอัตโนมัติ = เนื้อหาจากภายนอก (skills.sh registry) เข้าสู่ context ของทีม — เลือกเฉพาะที่ต้องการจริง</p>';
      h += a.candidates.map(function (c) {
        var on = !!asSel[c.name];
        return '<div class="c" style="gap:2px"><button class="chk" role="checkbox" aria-checked="' + on + '" data-sk="aspick|' + e(c.name) + '"><span class="cb' + (on ? ' on' : '') + '">' + (on ? api.icon('check', 11) : '') + '</span>' + e(c.name) + '</button>' +
          (c.source ? '<p class="fa" style="margin-left:23px;word-break:break-all">' + e(c.source) + '</p>' : '') +
          (c.notes ? '<p class="fa er" style="margin-left:23px">⚠ ' + e(c.notes) + '</p>' : '') + '</div>';
      }).join('');
      var n = Object.keys(asSel).filter(function (k) { return asSel[k]; }).length;
      h += '<div class="r"><button class="b p' + (n ? '' : ' off') + '" data-sk="asinstall|"' + (n ? '' : ' disabled') + '>ติดตั้ง skill ที่เลือก (' + n + ')</button><button class="b g" data-sk="asdismiss|">ยกเลิก</button></div>';
    }
    if ((st === 'done' || st === 'error') && a.message) {
      h += '<p class="sk-pre ' + (st === 'error' ? 'er' : 'mu') + '">' + e(a.message) + '</p><div class="r"><button class="b s g" data-sk="asdismiss|">ปิดข้อความ</button></div>';
    }
    return h + '</div>';
  }

  function newSkill(f, api) {
    var e = api.esc, ok = /^OK/.test(f.create_status || '');
    if (draft.sent) { if (ok) { draft.nm = draft.ds = draft.ins = ''; } draft.sent = false; }
    var dis = f.writable ? '' : ' disabled';
    return '<div class="cd in2 c" style="gap:9px"><span class="h2">+ สร้าง skill ใหม่</span>' +
      (f.writable ? '' : '<p class="fa">! ไม่มี active project ให้เขียน skill ลงไป — เปิดผ่านโปรเจคเพื่อสร้าง</p>') +
      '<div class="r"><label class="in" style="width:240px"><input data-sk-f="nm" placeholder="my-new-skill (a-z0-9-_)" aria-label="ชื่อ skill" value="' + e(draft.nm) + '"' + dis + '></label>' +
      '<label class="in sp"><input data-sk-f="ds" placeholder="คำอธิบาย 1 บรรทัด — ใช้ตัดสินว่าเมื่อไรควรเปิด" aria-label="คำอธิบาย" value="' + e(draft.ds) + '"' + dis + '></label></div>' +
      '<label class="in sk-ta"><textarea data-sk-f="ins" placeholder="เนื้อหา skill (markdown) ที่ role จะอ่านตอนใช้ skill นี้…" aria-label="เนื้อหา skill"' + dis + '>' + e(draft.ins) + '</textarea></label>' +
      '<div class="r"><button class="chk" role="checkbox" aria-checked="' + draft.gl + '" data-sk="glob|" title="' + e(f.global_hint || '') + '"><span class="cb' + (draft.gl ? ' on' : '') + '">' + (draft.gl ? api.icon('check', 11) : '') + '</span>Global skill (ทุกโปรเจค ทุก provider)</button><span class="sp"></span>' +
      '<button class="b p' + (f.writable ? '' : ' off') + '" data-sk="create|"' + dis + '>สร้าง skill</button></div>' +
      (f.create_status ? '<p class="fa ' + (ok ? 'ok' : 'er') + '">' + e(f.create_status) + '</p>' : '') + '</div>';
  }

  // ── Matrix ─────────────────────────────────────────────────────────
  function matrix(f, v, api) {
    var e = api.esc, roles = f.roles || [], names = f.matrix_skills || [], m = v || {};
    if (!names.length) return '<div class="cd in2 c" style="gap:4px"><span class="h2">ยังไม่มี skill ให้เลือก</span><p class="fa">ไม่พบ .claude/skills/*/SKILL.md ในโปรเจคนี้หรือ cockpit checkout</p></div>';
    var h = '<p class="fa">ติ๊ก = spawn ครั้งหน้า role นั้นเห็น reference ของ skill นี้ใน context ทันที · แถว = skill, คอลัมน์ = role (ตัวเลข ~tok = ต้นทุน boot ต่อ pane)</p>';
    h += '<div class="sk-mx"><table><thead><tr><th>Skill</th>' + roles.map(function (r) { return '<th>' + e(r.label) + '</th>'; }).join('') + '</tr></thead><tbody>';
    names.forEach(function (n) {
      h += '<tr><td title="' + e(n) + '"><span style="font-weight:500">' + e(n) + '</span> <span class="fa mo">' + e((f.costs || {})[n] || '') + '</span></td>';
      roles.forEach(function (r) {
        var on = (m[r.id] || []).indexOf(n) >= 0;
        h += '<td><button class="tg' + (on ? ' on' : '') + '" role="switch" aria-checked="' + on + '" aria-label="' + e(r.label + ' · ' + n) + '" data-sk="tog|' + e(r.id) + '|' + e(n) + '"></button></td>';
      });
      h += '</tr>';
    });
    return h + '</tbody></table></div>';
  }

  // ── events ─────────────────────────────────────────────────────────
  document.addEventListener('click', function (ev) {
    var t = ev.target.closest('button[data-sk]'); if (!t) return;
    var A = window.SettingsAPI, p = t.dataset.sk.split('|'), k = p[0];
    if (k === 'tab') { tab = p[1]; A.render(); }
    else if (k === 'pick') { sel = p[1]; confirmDel = ''; A.render(); }
    else if (k === 'delask') { confirmDel = p[1]; A.render(); }
    else if (k === 'delcancel') { confirmDel = ''; A.render(); }
    else if (k === 'del') { confirmDel = ''; A.act(PAGE, 'delete', { name: p[1] }); }
    else if (k === 'glob') { draft.gl = !draft.gl; A.render(); }
    else if (k === 'create') { draft.sent = true; A.act(PAGE, 'create', { name: draft.nm, desc: draft.ds, instructions: draft.ins, is_global: draft.gl }); }
    else if (k === 'asscan') A.act(PAGE, 'as_scan', {});
    else if (k === 'aspick') { asSel[p[1]] = !asSel[p[1]]; A.render(); }
    else if (k === 'asinstall') A.act(PAGE, 'as_install', { names: Object.keys(asSel).filter(function (n) { return asSel[n]; }) });
    else if (k === 'asdismiss') { asKey = ''; A.act(PAGE, 'as_dismiss', {}); }
    else if (k === 'tog') {
      var cur = A.cur(PAGE, 'matrix') || {}, next = {};
      Object.keys(cur).forEach(function (r) { next[r] = (cur[r] || []).slice(); });
      var list = next[p[1]] || (next[p[1]] = []), i = list.indexOf(p[2]);
      if (i >= 0) list.splice(i, 1); else list.push(p[2]);
      list.sort();
      A.setVal(PAGE, 'matrix', next);
    }
  });
  document.addEventListener('input', function (ev) {
    var t = ev.target;
    if (t.dataset && t.dataset.skF) draft[t.dataset.skF] = t.value;
    else if (t.dataset && 'skFilter' in t.dataset) {
      filter = t.value;
      var q = filter.toLowerCase();
      document.querySelectorAll('.sk-list [data-nm]').forEach(function (b) { b.style.display = !q || b.dataset.nm.indexOf(q) >= 0 ? '' : 'none'; });
    }
  });

  window.SettingsAPI.types.skills_ui = { render: render };
})();
