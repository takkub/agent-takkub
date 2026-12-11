// Knowledge Settings page: tab "Knowledge" (Context Strategy, Skill Learning, Brain)
// and tab "Design Tools" (status, credential, test, role permissions).
// Segmented values are staged (SettingsAPI.setVal) and applied on "บันทึกและใช้";
// buttons (refresh / test / save credential / permission toggles) run via act().
(function () {
  var PAGE = 'knowledge';
  var tab = 'knowledge', timer = 0;
  var cred = { tool: '', token: '', base: '', sent: false };

  function chip(ok, onTxt, offTxt) {
    return ok === true ? '<span class="ch ok">' + onTxt + '</span>' : ok === false ? '<span class="ch wa">' + offTxt + '</span>' : '<span class="ch">ยังไม่ได้ตรวจ</span>';
  }
  function dot(ok) { return '<span class="dt' + (ok === true ? ' ok' : ok === false ? ' wa' : '') + '"></span>'; }

  function seg(api, id, options, value, locked) {
    return '<div class="sg" role="radiogroup" style="align-self:flex-start' + (locked ? ';opacity:.55' : '') + '">' + options.map(function (o) {
      var on = o[0] === value;
      return '<button role="radio" aria-checked="' + on + '" class="' + (on ? 'on' : '') + '" data-kd="seg|' + id + '|' + api.esc(o[0]) + '"' + (locked ? ' disabled' : '') + '>' + api.esc(o[1]) + '</button>';
    }).join('') + '</div>';
  }

  function render(page, f, v, api) {
    var h = '<div class="c" style="gap:12px"><div class="tb"><button class="' + (tab === 'knowledge' ? 'on' : '') + '" data-kd="tab|knowledge">Knowledge</button><button class="' + (tab === 'design' ? 'on' : '') + '" data-kd="tab|design">Design Tools</button></div>';
    h += tab === 'knowledge' ? knowledge(f, api) : design(f, api);
    h += '</div>';
    if (f.brain_busy || f.design_busy || f.test_busy) {
      if (!timer) timer = setTimeout(function () { timer = 0; api.act(PAGE, 'refresh', {}); }, 1500);
    }
    return h;
  }

  function knowledge(f, api) {
    var e = api.esc, h = '';
    var ctx = api.cur(PAGE, 'ctx_strategy');
    h += '<div class="cd in2 c" style="gap:9px"><span class="h2">Context Strategy</span>';
    if (f.ctx_locked && f.ctx_env) h += '<p class="fa wa">TAKKUB_CONTEXT_STRATEGY=' + e(f.ctx_env) + ' (env) — ตัวเลือกด้านล่างถูกปิดไว้ชั่วคราว</p>';
    h += seg(api, 'ctx_strategy', f.ctx_options.map(function (o) { return [o[0], o[1]]; }), ctx, f.ctx_locked) +
      '<p class="fa">' + f.ctx_options.map(function (o) { return e(o[1] + ' = ' + o[2]); }).join(' · ') + '</p></div>';

    h += '<div class="cd in2 c" style="gap:10px"><span class="h2">เรียนรู้ skill จากงานจริง</span>';
    if (f.sl_mode_locked) h += '<p class="fa wa">TAKKUB_SKILL_LEARNING (env) — โหมดด้านล่างถูกปิดไว้ชั่วคราว</p>';
    h += '<div class="r"><span class="mu" style="width:64px">โหมด</span>' + seg(api, 'sl_mode', f.sl_mode_options, api.cur(PAGE, 'sl_mode'), f.sl_mode_locked) + '</div>' +
      '<div class="r w"><span class="mu" style="width:64px">ผู้กลั่น</span>' + seg(api, 'sl_provider', f.sl_provider_options, api.cur(PAGE, 'sl_provider'), false) + '</div>' +
      '<p class="fa">' + e(f.sl_status || '') + '</p>' +
      '<p class="fa">ทุกครั้งที่ pane รายงาน done ระบบอ่านงานนั้น (ทุก provider) แล้วกลั่นบทเรียนที่ใช้ซ้ำได้เป็น skill · Auto = ตรวจผ่านแล้วบันทึกเลย · Propose = รอ `takkub skills learned approve` · Off = หยุดกลั่น · skill ที่ไม่มีใครใช้จะถูก archive เอง (ไม่ลบ)</p></div>';

    h += '<div class="cd in2 c" style="gap:6px"><div class="r"><span class="h2 sp">แหล่งความรู้ · Sources</span><button class="b s' + (f.brain_busy ? ' off' : '') + '" data-kd="act|brain_refresh"' + (f.brain_busy ? ' disabled' : '') + '>Refresh</button></div>';
    f.brain.forEach(function (r) {
      h += '<div class="row">' + dot(r.ok) + '<span style="font-weight:600;width:90px">' + e(r.name) + '</span><span class="mu sp" style="word-break:break-word">' + e(r.text) + '</span>' + chip(r.ok, 'พร้อม', 'มีปัญหา') + '</div>';
    });
    return h + '</div>';
  }

  function design(f, api) {
    var e = api.esc, h = '';
    h += '<div class="cd in2 c" style="gap:6px"><div class="r"><span class="h2 sp">Design Integrations</span><button class="b s' + (f.design_busy ? ' off' : '') + '" data-kd="act|design_refresh"' + (f.design_busy ? ' disabled' : '') + '>Refresh</button></div>';
    f.design.forEach(function (r) {
      h += '<div class="row">' + dot(r.ok) + '<span style="font-weight:600;width:90px">' + e(r.name) + '</span><span class="mu sp" style="word-break:break-word">' + e(r.text) + '</span>' + chip(r.ok, 'พร้อม', 'ยังไม่พร้อม') + '</div>';
    });
    h += '</div>';

    var tools = f.cred_tools || [];
    if (!cred.tool && tools.length) cred.tool = tools[0][0];
    if (cred.sent) { cred.sent = false; if (/แล้ว/.test(f.cred_status || '')) cred.base = ''; }
    h += '<div class="cd in2 c" style="gap:9px"><span class="h2">Set credential</span>' +
      '<p class="fa">ไม่แสดง credential ที่บันทึกไว้แล้ว — กรอกเพื่อบันทึกค่าใหม่ทับเท่านั้น (Base URL ต้องกรอกสำหรับ Penpot, เว้นว่างได้สำหรับ 21st.dev)</p>' +
      '<div class="r w"><span class="mu" style="width:64px">Tool</span><select class="in" data-kd-f="tool" style="min-width:200px">' + tools.map(function (t) { return '<option value="' + e(t[0]) + '"' + (t[0] === cred.tool ? ' selected' : '') + '>' + e(t[1]) + '</option>'; }).join('') + '</select></div>' +
      '<div class="r"><span class="mu" style="width:64px">Token</span><label class="in sp"><input type="password" autocomplete="off" data-kd-f="token" placeholder="token / API key ใหม่" aria-label="Token" value="' + e(cred.token) + '"></label></div>' +
      '<div class="r"><span class="mu" style="width:64px">Base URL</span><label class="in sp"><input data-kd-f="base" placeholder="https://... (Penpot ต้องกรอก)" aria-label="Base URL" value="' + e(cred.base) + '"></label></div>' +
      '<div class="r"><button class="b p" data-kd="save"> Save credential</button>' + (f.cred_status ? '<span class="fa">' + e(f.cred_status) + '</span>' : '') + '</div></div>';

    h += '<div class="r"><button class="b' + (f.test_busy ? ' off' : '') + '" data-kd="act|design_test"' + (f.test_busy ? ' disabled' : '') + '>Test</button><span class="fa">ตรวจว่า credential ตั้งไว้แล้ว (Penpot ลองเชื่อมต่อจริง)</span></div>';
    if (f.test_result) h += '<pre class="in ta mo" style="white-space:pre-wrap;margin:0;height:auto;user-select:text">' + e(f.test_result) + '</pre>';

    var P = f.perms || { tools: [], roles: [], granted: {} };
    h += '<div class="cd in2 c" style="gap:8px"><span class="h2">Permissions</span><p class="fa">role ที่ติ๊ก = อนุญาตให้ pane ของ role นั้นใช้ design MCP นี้ได้ (เขียนทันที)</p>';
    if (!P.roles.length) h += '<p class="fa">ยังไม่มี role ให้ตั้งสิทธิ์</p>';
    else {
      h += '<div style="overflow:auto;max-height:320px"><table style="border-collapse:collapse;min-width:100%"><thead><tr><th style="text-align:left;padding:4px 8px" class="fa">Role</th>' + P.tools.map(function (t) { return '<th class="fa mo" style="padding:4px 8px">' + e(t[1]) + '</th>'; }).join('') + '</tr></thead><tbody>';
      P.roles.forEach(function (r) {
        h += '<tr style="border-top:1px solid var(--bd)"><td style="padding:5px 8px">' + e(r.label) + '</td>' + P.tools.map(function (t) {
          var on = (P.granted[r.id] || []).indexOf(t[0]) >= 0;
          return '<td style="text-align:center;padding:5px 8px"><button class="tg' + (on ? ' on' : '') + '" role="switch" aria-checked="' + on + '" aria-label="' + e(r.label + ' · ' + t[1]) + '" data-kd="perm|' + e(r.id) + '|' + e(t[0]) + '|' + (on ? 0 : 1) + '"></button></td>';
        }).join('') + '</tr>';
      });
      h += '</tbody></table></div>';
    }
    return h + '</div>';
  }

  document.addEventListener('click', function (ev) {
    var t = ev.target.closest('button[data-kd]'); if (!t) return;
    var A = window.SettingsAPI, p = t.dataset.kd.split('|'), k = p[0];
    if (k === 'tab') { tab = p[1]; A.render(); }
    else if (k === 'seg') A.setVal(PAGE, p[1], p[2]);
    else if (k === 'act') A.act(PAGE, p[1], {});
    else if (k === 'save') { var tok = cred.token; cred.token = ''; cred.sent = true; A.act(PAGE, 'save_cred', { tool: cred.tool, token: tok, base_url: cred.base }); }
    else if (k === 'perm') A.act(PAGE, 'perm', { role: p[1], tool: p[2], on: p[3] === '1' });
  });
  document.addEventListener('input', function (ev) {
    var t = ev.target; if (t.dataset && t.dataset.kdF && t.tagName === 'INPUT') cred[t.dataset.kdF] = t.value;
  });
  document.addEventListener('change', function (ev) {
    var t = ev.target; if (t.dataset && t.dataset.kdF === 'tool') cred.tool = t.value;
  });

  window.SettingsAPI.types.knowledge_ui = { render: render };
})();
