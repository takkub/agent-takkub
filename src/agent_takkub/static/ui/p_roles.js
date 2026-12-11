// Roles & ตำแหน่ง page controls: team-size cards, roster rows (provider / model /
// effort / on-off), reviewers + extras groups, providers, secondary brains.
// Display layer only — values staged via SettingsAPI.setVal, saved by the Qt
// SettingsWindow (settings_web_pages/roles.py drives its widgets on Save).
(function () {
  var A = window.SettingsAPI, esc = A.esc, P = 'roles';
  var st = document.createElement('style');
  st.textContent =
    '.r-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}' +
    '.r-pc{gap:6px;text-align:left;padding:12px;cursor:pointer;color:inherit;font:inherit}' +
    '.r-pc:hover{border-color:var(--bd2)}.r-pc.on{border-color:var(--sel);background:var(--selbg)}' +
    '.r-rd{width:6px;height:6px;border-radius:3px;background:var(--onsel);display:block}' +
    '.r-row{padding:6px 4px;flex-wrap:wrap;gap:8px}.r-nm{width:112px;flex:none;font-weight:600}' +
    '.r-desc{flex:1 1 80px;min-width:80px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.r-tgs{width:34px;flex:none}' +
    '.r-row select.in,.r-row input.in,.r-bulk select.in,.r-bulk input.in{height:30px;font-size:12.5px}' +
    '.r-bulk{padding:8px 10px;flex-wrap:wrap}.r-x{color:var(--tx3)}.r-x:hover{color:var(--err)}' +
    '.r-empty{padding:16px;border:1px dashed var(--bd2);border-radius:10px;text-align:center}';
  document.head.appendChild(st);

  var UI = { bulk: { provider: '', model: '' }, open: {} };
  var EF = {}, PROVS = [];
  function clone(o) { return JSON.parse(JSON.stringify(o == null ? {} : o)); }
  function dot(c) { return '<span class="rl" style="background:' + esc(c) + '"></span>'; }
  function eff(prov, model) {
    var t = EF[prov] || {};
    return t[model] || t[''] || { levels: [], reason: 'provider' };
  }
  function provOn(p) { var v = (A.cur(P, 'providers') || {})[p]; return v ? !!v.on : true; }
  function installed(p) { for (var i = 0; i < PROVS.length; i++) if (PROVS[i][0] === p) return PROVS[i][2]; return true; }
  function effEnabled(role, e, preset, f) {
    if (e.en_set) return !!e.enabled;
    if (preset !== A.base(P).team_preset && f.switch && f.switch[preset] && role in f.switch[preset]) return !!f.switch[preset][role];
    return e.enabled !== false;
  }
  // provider change keeps the typed model; effort survives only if still offered (same as the Qt combos)
  function setProvider(e, p) {
    e.provider = p;
    var lv = eff(p, e.model || '').levels;
    if (lv.indexOf(e.effort) < 0) e.effort = '';
  }
  function setModel(e, m) {
    e.model = m;
    var lv = eff(e.provider, m).levels;
    if (lv.indexOf(e.effort) < 0) e.effort = '';
  }

  // ── team size ──
  A.types.r_presets = {
    render: function (page, f, v) {
      var h = '<div class="r-grid" role="radiogroup" aria-label="ขนาดทีม">';
      f.options.forEach(function (o) {
        var on = o.id === v;
        h += '<button class="cd c r-pc' + (on ? ' on' : '') + '" role="radio" aria-checked="' + on + '" data-r-preset="' + esc(o.id) + '">' +
          '<span class="r"><span class="h2 sp">' + esc(o.label) + '</span><span class="cb rd' + (on ? ' on' : '') + '">' + (on ? '<span class="r-rd"></span>' : '') + '</span></span>' +
          '<span class="fa">' + esc(o.desc) + '</span><span class="fa mo" style="font-size:11px">' + esc(o.note) + '</span></button>';
      });
      h += '</div><div class="r" style="gap:10px">';
      var known = f.options.some(function (o) { return o.id === v; });
      if (!known) h += '<span class="ch wa">ตอนนี้: ' + esc(f.standing_label) + ' (เลือกเอง)</span>';
      if (f.exec && f.exec[v]) h += '<span class="fa mo" style="font-size:11px">โหมดทำงาน: ' + esc(f.exec[v]) + '</span>';
      return h + '</div>';
    }
  };

  // ── roster rows ──
  function bulkRow(f) {
    var b = UI.bulk, ok = !!b.provider;
    var h = '<div class="cd in2 r r-bulk"><span style="font-weight:600">ทุกตำแหน่ง</span><span class="fa sp">เปลี่ยน provider และ model พร้อมกัน</span>';
    h += '<select class="in" style="width:140px" data-r-bp aria-label="Provider สำหรับทุกตำแหน่ง"><option value="">เลือก provider…</option>' +
      f.providers.map(function (p) { return '<option value="' + esc(p[0]) + '"' + (p[0] === b.provider ? ' selected' : '') + '>' + esc(p[1]) + '</option>'; }).join('') + '</select>';
    var dl = 'r-dl-bulk';
    h += '<input class="in" style="width:170px" data-r-bm list="' + dl + '" placeholder="(default)" aria-label="Model สำหรับทุกตำแหน่ง" value="' + esc(b.model) + '"' + (ok ? '' : ' disabled') + '>' +
      '<datalist id="' + dl + '">' + ((f.models[b.provider] || []).map(function (m) { return '<option value="' + esc(m) + '">'; }).join('')) + '</datalist>';
    h += '<button class="b s' + (ok ? '' : ' off') + '" data-r-bulk' + (ok ? '' : ' disabled') + '>Apply to all</button></div>';
    return h;
  }

  function rowHtml(f, r, e, preset) {
    var role = r.role, prov = e.provider, en = r.toggle ? effEnabled(role, e, preset, f) : true;
    var h = '<div class="row r-row"><span class="r-nm r" style="gap:7px">' + dot(r.color) + esc(r.label) + '</span><span class="fa sp r-desc" title="' + esc(r.desc) + '">' + esc(r.desc) + '</span>';
    h += '<select class="in" style="width:112px" data-r-prov="' + esc(role) + '" aria-label="' + esc(r.label) + ' provider">' + f.providers.map(function (p) {
      return '<option value="' + esc(p[0]) + '"' + (p[0] === prov ? ' selected' : '') + '>' + esc(p[1]) + '</option>';
    }).join('') + '</select>';
    var dl = 'r-dl-' + role;
    var mdef = ((f.mdef[role] || {})[prov]) || '(default)';
    h += '<input class="in" style="width:170px" data-r-model="' + esc(role) + '" list="' + esc(dl) + '" placeholder="' + esc(mdef) + '" title="model ที่ role นี้ใช้ — ว่าง = ตาม provider default" aria-label="' + esc(r.label) + ' model" value="' + esc(e.model || '') + '">' +
      '<datalist id="' + esc(dl) + '">' + (f.models[prov] || []).map(function (m) { return '<option value="' + esc(m) + '">'; }).join('') + '</datalist>';
    var ef = eff(prov, e.model || ''), L = f.effort_labels;
    if (ef.levels.length) {
      var tier = (f.tiers || {})[role], dlabel = L['default'] + (tier ? ' → ' + tier : '');
      h += '<select class="in" style="width:128px" data-r-eff="' + esc(role) + '" aria-label="' + esc(r.label) + ' effort"><option value="">' + esc(dlabel) + '</option>' +
        ef.levels.map(function (l) { return '<option value="' + esc(l) + '"' + (l === e.effort ? ' selected' : '') + '>' + esc(l) + '</option>'; }).join('') + '</select>';
    } else {
      h += '<select class="in off" style="width:128px" disabled aria-label="' + esc(r.label) + ' effort"><option>' + esc(L[ef.reason] || L.model) + '</option></select>';
    }
    if (prov !== 'claude' && (!installed(prov) || !provOn(prov))) h += '<span class="ch wa" title="provider นี้ปิดหรือยังไม่ติดตั้ง — provider ถัดไปที่เปิดอยู่รับตำแหน่งแทน">→ แทนด้วย provider อื่น</span>';
    if (r.lead && prov !== 'claude') h += '<span class="ch er" title="Lead ที่ไม่ใช่ Claude เสีย: mobile mirror · --resume · remote-control history · token/limit meter (claude-only features)">! ไม่ใช่ Claude</span>';
    if (r.toggle) h += '<button class="tg' + (en ? ' on' : '') + '" role="switch" aria-checked="' + en + '" aria-label="เปิด/ปิดตำแหน่ง ' + esc(r.label) + '" title="เปิด/ปิด role ' + esc(r.label) + ' ในทีม — ปิดแล้ว assign จะถูกปฏิเสธ" data-r-tog="' + esc(role) + '"></button>';
    if (!r.toggle) h += '<span class="r-tgs" aria-hidden="true"></span>'; // keep the Lead row's controls in the same columns as the toggle rows
    if (r.deletable) h += '<button class="ic r-x" data-r-del="' + esc(role) + '" aria-label="ลบ custom role ' + esc(r.label) + '" title="ลบ custom role \'' + esc(role) + '\'">' + A.icon('trash', 14) + '</button>';
    return h + '</div>';
  }

  A.types.r_roster = {
    render: function (page, f, v) {
      EF = f.efforts || EF; PROVS = f.providers || PROVS;
      v = v || {};
      var preset = A.cur(P, 'team_preset'), g = f.group;
      var rows = f.rows.filter(function (r) { return v[r.role]; });
      var h = '';
      if (f.collapsible) {
        var open = !!UI.open[g];
        h += '<div class="r"><span class="ch">' + rows.length + ' ตำแหน่ง</span><span class="sp"></span><button class="b s" data-r-open="' + esc(g) + '" aria-expanded="' + open + '">' + (open ? 'ซ่อน' : 'แสดง') + '</button></div>';
        if (!open) return h;
      } else if (g === 'positions') {
        var act = (f.active || {})[preset], n = rows.filter(function (r) { return !r.lead; }).length;
        if (act != null) h += '<div class="r"><span class="ch">' + act + '/' + n + ' active</span></div>';
      }
      if (f.bulk) h += bulkRow(f);
      if (!rows.length) return h + '<div class="r-empty"><span class="h2">ยังไม่มีตำแหน่ง</span><p class="fa">สร้างตำแหน่งเฉพาะโปรเจคได้จากปุ่มด้านบน</p></div>';
      return h + rows.map(function (r) { return rowHtml(f, r, v[r.role], preset); }).join('');
    }
  };

  // ── secondary brains / providers ──
  A.types.r_brains = {
    render: function (page, f) {
      var h = '<div class="r w" style="gap:10px">';
      f.providers.filter(function (p) { return p.provider !== 'claude'; }).forEach(function (p) {
        var on = provOn(p.provider), ok = on && p.installed;
        var tip = !on ? 'ปิดอยู่ที่ Providers ด้านล่าง' : (!p.installed ? 'CLI ยังไม่ติดตั้ง' : 'พร้อมใช้');
        h += '<span class="ch' + (ok ? '' : ' fa') + '" title="' + esc(tip) + '">' + (ok ? dot(p.color) : '<span class="rl" style="background:var(--tx3)"></span>') + esc(p.label) + (p.installed ? '' : ' (ยังไม่ติดตั้ง)') + '</span>';
      });
      h += '<span class="ch fa" title="เทอร์มินัลเปล่า ไม่ใช่ตำแหน่งในทีม — เปิดได้เสมอผ่านปุ่ม Open Shell"><span class="rl" style="background:var(--tx3)"></span>Shell</span></div>';
      return h;
    }
  };

  A.types.r_providers = {
    render: function (page, f, v) {
      v = v || {};
      var n = f.providers.filter(function (p) { return v[p.provider] && v[p.provider].on; }).length;
      var h = '<div class="r"><span class="ch">' + n + ' enabled</span></div>';
      f.providers.forEach(function (p) {
        var e = v[p.provider]; if (!e) return;
        var dl = 'r-dlp-' + p.provider;
        h += '<div class="row r-row"><span class="r-nm r" style="gap:7px">' + dot(p.color) + esc(p.label) + '</span><span class="fa sp r-desc" title="' + esc(p.desc) + '">' + esc(p.desc) + '</span>' +
          '<input class="in" style="width:200px" data-r-pm="' + esc(p.provider) + '" list="' + esc(dl) + '" placeholder="' + esc(p.mdefault) + '" aria-label="' + esc(p.label) + ' model" value="' + esc(e.model || '') + '">' +
          '<datalist id="' + esc(dl) + '">' + p.models.map(function (m) { return '<option value="' + esc(m) + '">'; }).join('') + '</datalist>' +
          '<button class="tg' + (e.on ? ' on' : '') + '" role="switch" aria-checked="' + !!e.on + '" aria-label="เปิด/ปิด provider ' + esc(p.label) + '" data-r-ptog="' + esc(p.provider) + '"></button></div>';
      });
      return h;
    }
  };

  // ── events ──
  function editRole(role, fn) {
    var nv = clone(A.cur(P, 'roles')); if (!nv[role]) return;
    fn(nv[role]); A.setVal(P, 'roles', nv);
  }
  document.addEventListener('click', function (e) {
    var t = e.target.closest('button'); if (!t) return;
    var d = t.dataset;
    if (d.rPreset) {
      var nv = clone(A.cur(P, 'roles')), base = A.base(P).roles || {};
      Object.keys(nv).forEach(function (r) { delete nv[r].en_set; if (base[r] && 'enabled' in base[r]) nv[r].enabled = base[r].enabled; });
      A.setVal(P, 'roles', nv); A.setVal(P, 'team_preset', d.rPreset);
    } else if (d.rTog) {
      var f = findField('roles'); var preset = A.cur(P, 'team_preset');
      editRole(d.rTog, function (en) {
        var now = effEnabled(d.rTog, en, preset, f), b = (A.base(P).roles || {})[d.rTog] || {};
        en.enabled = !now; en.en_set = true;
        if (preset === A.base(P).team_preset && en.enabled === b.enabled) { delete en.en_set; }
      });
    } else if (d.rDel) A.act(P, 'delete_role', { role: d.rDel });
    else if (d.rOpen) { UI.open[d.rOpen] = !UI.open[d.rOpen]; A.render(); }
    else if (d.rPtog) {
      var pv = clone(A.cur(P, 'providers')); if (pv[d.rPtog]) { pv[d.rPtog].on = !pv[d.rPtog].on; A.setVal(P, 'providers', pv); }
    } else if (d.rBulk !== undefined) {
      var b = UI.bulk; if (!b.provider) return;
      var rv = clone(A.cur(P, 'roles'));
      Object.keys(rv).forEach(function (r) { setProvider(rv[r], b.provider); setModel(rv[r], b.model || ''); });
      A.setVal(P, 'roles', rv);
    }
  });
  function findField(id) {
    var S = A.state(), d = S && S.pages[P], out = null;
    if (d && d.schema) d.schema.forEach(function (c) { c.fields.forEach(function (x) { if (x.id === id && x.type === 'r_roster' && !out) out = x; }); });
    return out || {};
  }
  document.addEventListener('change', function (e) {
    var el = e.target, d = el.dataset; if (!d) return;
    if (d.rProv) editRole(d.rProv, function (en) { setProvider(en, el.value); });
    else if (d.rModel) editRole(d.rModel, function (en) { setModel(en, el.value.trim()); });
    else if (d.rEff) editRole(d.rEff, function (en) { en.effort = el.value; });
    else if (d.rPm !== undefined) {
      var pv = clone(A.cur(P, 'providers')); if (pv[d.rPm]) { pv[d.rPm].model = el.value.trim(); A.setVal(P, 'providers', pv); }
    } else if (d.rBp !== undefined) { UI.bulk.provider = el.value; UI.bulk.model = ''; A.render(); }
    else if (d.rBm !== undefined) UI.bulk.model = el.value.trim();
  });
})();
