// Accounts page — provider panels + account cards, and the advanced per-profile
// Claude API tab. Writes through immediately (Python `act` → the model's own
// handlers); nothing is staged, so the footer never shows. Secrets never come
// from Python: API key / token / secret-looking env values are only "ตั้งค่าแล้ว"
// and an untouched field is sent back as null = keep the stored value.
// One custom type: accounts_root.
(function () {
  var API = window.SettingsAPI, T = API.types, esc = API.esc;
  var PAGE = 'accounts';
  var ui = { tab: 'accounts', addFor: null, add: { name: '', dir: '', share: true, adv: false }, confirm: null, api: null, apiSig: '' };
  var pollTimer = null;

  var STYLE = '<style>.cd:has(> .acc-root){background:none!important;border:0!important;padding:0!important;max-width:none!important;gap:0!important}' +
    '.cd:has(> .acc-root) > .h2{display:none}.acc-root .tb button{padding:0 2px}.acc-root .row{padding:8px 0}' +
    '.acc-root .ac-note{padding:8px 10px;border-radius:10px;background:var(--panel2)}</style>';
  var styled = false;

  function ph(t) { return '<p class="fa">' + esc(t) + '</p>'; }
  function skeleton() { return '<div class="cd c" style="gap:8px"><span class="sk" style="width:35%"></span><span class="sk" style="width:70%"></span><span class="fa">กำลังโหลดบัญชี…</span></div>'; }
  function initials(p) { return esc(String(p || '?').slice(0, 2).toUpperCase()); }

  function armPoll(v) {
    if (v && v.watch && !pollTimer) {
      pollTimer = setTimeout(function () { pollTimer = null; API.act(PAGE, 'poll', {}); }, 1500);
    }
  }

  function addForm(p) {
    var a = ui.add, home = '';
    if (p.home_pattern) home = p.home_pattern.replace('{name}', a.name.trim() || '<ชื่อ>');
    return '<div class="cd in2 c" style="gap:10px;margin:6px 0">' +
      '<span class="h2">เพิ่มบัญชี ' + esc(p.name) + '</span>' +
      '<label class="c" style="gap:4px"><span class="mu">ชื่อบัญชี</span><span class="in"><input id="ac-add-name" data-ai="name" aria-label="ชื่อบัญชี" placeholder="เช่น work, office, personal" value="' + esc(a.name) + '"></span></label>' +
      '<p class="fa">' + (home ? 'บ้านของบัญชี: ' + esc(home) : 'บ้านของบัญชีจะถูกสร้างให้อัตโนมัติเมื่อตั้งชื่อ') + '</p>' +
      '<div class="r"><button class="b s g" data-ac="adv" aria-expanded="' + a.adv + '">' + (a.adv ? 'ซ่อนตัวเลือกขั้นสูง' : 'แสดงตัวเลือกขั้นสูง…') + '</button></div>' +
      (a.adv ? '<div class="c" style="gap:8px">' +
        '<label class="c" style="gap:4px"><span class="mu">ใช้โฟลเดอร์ที่มีอยู่</span><span class="in"><input data-ai="dir" aria-label="โฟลเดอร์ config ที่มีอยู่" placeholder="ว่างไว้ = สร้างโฟลเดอร์ใหม่ให้อัตโนมัติ" value="' + esc(a.dir) + '"></span></label>' +
        '<p class="fa">ใช้โฟลเดอร์ config ที่เคย login ไว้ — ค่านี้จะกลายเป็น ' + (p.provider === 'codex' ? 'CODEX_HOME' : 'CLAUDE_CONFIG_DIR') + ' ของ pane ที่ใช้บัญชีนี้ (พิมพ์ path ได้เลย)</p>' +
        '<button class="chk" role="checkbox" aria-checked="' + a.share + '" data-ac="share"><span class="cb' + (a.share ? ' on' : '') + '">' + (a.share ? API.icon('check', 11) : '') + '</span>แชร์ session/plugins กับบัญชี default (สลับเฉพาะการ login)</button>' +
        '<p class="fa">แนะนำ: บัญชีใหม่ใช้ประวัติงาน/plugins ร่วมกับ default — สลับบัญชีแล้วทุกอย่างอยู่ครบ เปลี่ยนแค่การเข้าสู่ระบบ · เอาติ๊กออก = แยกทุกอย่างเป็นอิสระ</p></div>' : '') +
      '<div class="r"><span class="sp"></span><button class="b" data-ac="addcancel">ยกเลิก</button><button class="b p' + (a.name.trim() ? '' : ' off') + '" data-ac="addgo" data-p="' + esc(p.provider) + '"' + (a.name.trim() ? '' : ' disabled') + '>สร้างบัญชี</button></div></div>';
  }

  function key(p, a) { return p.provider + '|' + a.origin + '|' + a.name; }

  function accountRow(p, a) {
    var k = key(p, a), at = ' data-p="' + esc(p.provider) + '" data-n="' + esc(a.name) + '" data-o="' + esc(a.origin) + '"';
    var chipCls = a.state === 'ok' ? 'ok' : a.state === 'wa' ? 'wa' : '';
    var dot = a.state === 'ok' ? 'ok' : a.state === 'wa' ? 'wa' : '';
    var h = '<div class="row" style="min-height:52px" title="' + esc(a.dir ? 'โฟลเดอร์ของบัญชีนี้: ' + a.dir : '') + '"><span class="av">' + initials(p.provider) + '</span>' +
      '<div class="c sp" style="gap:2px;min-width:0"><span class="r w" style="gap:6px"><span style="font-weight:600">' + esc(a.name) + '</span>' +
      (a.is_default ? '<span class="ch fl">บัญชีหลัก</span>' : '') +
      (a.plan ? '<span class="ch mo" title="' + esc(a.plan_note || 'แผนการใช้งานของบัญชีนี้ (อ่านจาก credential ของ provider)') + '">' + esc(a.plan) + '</span>' : '') +
      (a.origin === 'v2' ? '<span class="ch fl">V2 registry</span>' : '') + '</span>' +
      '<span class="fa">' + esc(a.usage) + '</span></div>' +
      '<span class="ch ' + chipCls + '" style="max-width:260px"><span class="dt ' + dot + '"></span><span style="overflow:hidden;text-overflow:ellipsis">' + esc(a.status) + '</span></span>' +
      (a.can_login ? '<button class="b s" data-ac="login"' + at + ' title="เปิดหน้าต่าง ' + esc(p.provider) + ' ของบัญชีนี้เพื่อ login ตามปกติ">เข้าสู่ระบบ</button>' : '') +
      (a.can_share ? '<button class="b s" data-ac="shareask"' + at + ' title="แปลงบัญชีนี้เป็นโหมดแชร์ session/plugins กับ default">แชร์ session</button>' : '') +
      (a.can_remove ? '<button class="b s g" data-ac="rmask"' + at + '>ลบ</button>' : '') + '</div>';
    if (ui.confirm && ui.confirm.k === k) {
      var c = ui.confirm;
      h += '<div class="ac-note c" style="gap:8px;margin-bottom:8px" role="alertdialog">' + (c.kind === 'rm'
        ? '<span>เอาบัญชี \'' + esc(a.name) + '\' ออกจากรายการ?' + (a.dir ? ' โฟลเดอร์ข้อมูล (' + esc(a.dir) + ') จะยังอยู่ ไม่ถูกลบ' : '') + '</span>'
        : '<span>แปลงบัญชี \'' + esc(a.name) + '\' (' + esc(a.dir) + ') เป็นโหมดแชร์ session? session/todos/plugins/skills เดิมถูกรวมเข้า default — ไม่มีอะไรถูกเขียนทับ ของเดิมเก็บเป็น *.pre-share-backup · การเข้าสู่ระบบยังแยกกัน · pane ที่เปิดอยู่จะเห็นผลเมื่อ respawn</span>') +
        '<div class="r"><span class="sp"></span><button class="b s" data-ac="cfcancel">ยกเลิก</button><button class="b s ' + (c.kind === 'rm' ? 'd' : 'p') + '" data-ac="cfgo" data-kind="' + c.kind + '"' + at + '>' + (c.kind === 'rm' ? 'ลบบัญชี' : 'แชร์ session') + '</button></div></div>';
    }
    return h;
  }

  function providerPanel(p) {
    var h = '<div class="cd c" style="gap:0"><div class="r" style="margin-bottom:8px">' +
      '<span class="dt ' + (p.gap ? '' : 'ok') + '"></span><span class="h2">' + esc(p.name) + '</span><span class="ch fl">' + p.accounts.length + ' บัญชี</span><span class="sp"></span>' +
      (p.can_add ? '<button class="b s" data-ac="addopen" data-p="' + esc(p.provider) + '">' + API.icon('plus', 13) + 'เพิ่มบัญชี</button>' : '') + '</div>';
    if (p.note) h += '<p class="fa" title="' + esc(p.note_tip) + '" style="margin-bottom:6px">' + esc(p.note) + '</p>';
    if (ui.addFor === p.provider) h += addForm(p);
    h += p.accounts.map(function (a) { return accountRow(p, a); }).join('');
    if (!p.accounts.length) h += '<div class="row"><span class="fa">ยังไม่มีบัญชี</span></div>';
    if (p.accounts.length > 1) h += '<p class="fa" style="margin-top:6px">เลือกว่าโปรเจคไหนใช้บัญชีไหน: กดปุ่ม 🤖 บนแถบด้านบนของหน้าต่างหลัก</p>';
    return h + '</div>';
  }

  function accountsTab(v) {
    var A = v.accounts, h = '';
    armPoll(A);
    h += '<div class="r"><p class="mu sp">บัญชีของแต่ละ provider — ใครเข้าสู่ระบบอยู่ และโปรเจคไหนใช้บัญชีไหน · เพิ่มบัญชีใหม่แค่ตั้งชื่อ แล้วกด “เข้าสู่ระบบ” บนการ์ด</p>' +
      '<button class="b s" data-ac="refresh"' + (A.busy ? ' disabled' : '') + '>' + API.icon('sync', 13) + (A.busy ? 'กำลังโหลด…' : 'รีเฟรช') + '</button></div>';
    if (A.loading) return h + skeleton();
    if (!A.providers.length) return h + '<div class="cd c"><span class="h2">ยังไม่มีข้อมูลบัญชี</span><p class="fa">โหลดรายการบัญชีไม่สำเร็จ — กดรีเฟรชเพื่อลองใหม่</p></div>';
    return h + A.providers.map(providerPanel).join('');
  }

  // ── API tab ─────────────────────────────────────────────────────────
  function syncApi(a) {
    var sig = JSON.stringify([a.profile, a.base_url, a.api_key_set, a.auth_token_set, a.env]);
    if (ui.api && ui.apiSig === sig) return;
    ui.apiSig = sig;
    ui.api = {
      profile: a.profile, base_url: a.base_url, api_key: null, auth_token: null,
      env: a.env.map(function (e) { return { name: e.name, value: e.secret && e.set ? null : e.value, secret: e.secret, set: e.set }; })
    };
    if (!ui.api.env.length) ui.api.env.push({ name: '', value: '', secret: false, set: false });
  }

  function secretField(label, id, isSet, draft) {
    var cleared = draft === '';
    return '<label class="c" style="gap:4px"><span class="mu">' + label + '</span><span class="r"><span class="in" style="flex:1"><input type="password" autocomplete="off" data-aa="' + id + '" aria-label="' + label + '" placeholder="' +
      (cleared ? 'จะล้างค่านี้เมื่อกดบันทึก' : isSet ? 'ตั้งค่าแล้ว — พิมพ์เพื่อเปลี่ยน' : 'ว่าง = ไม่ใช้') + '" value="' + esc(draft || '') + '"></span>' +
      (isSet && !cleared ? '<button class="b s g" data-ac="apiclear" data-f="' + id + '">ล้าง</button>' : '') + '</span></label>';
  }

  function apiTab(v) {
    var a = v.api;
    syncApi(a);
    var d = ui.api;
    var h = '<p class="mu">ชี้ pane Claude Code ของโปรไฟล์หนึ่งไปที่ backend อื่น — DeepSeek, OpenRouter, โมเดลในเครื่อง — แทน Anthropic · ตั้งค่า<b>แยกต่อโปรไฟล์</b>: ปล่อยว่างไว้ = ใช้ login Claude ตามปกติ, ใส่ Base URL แล้วเฉพาะ pane ของโปรไฟล์นั้นจะใช้ API · มีผลกับ pane ที่ spawn ครั้งต่อไป (ต้อง restart pane ที่เปิดอยู่)</p>';
    h += '<div class="cd c" style="gap:12px"><label class="c" style="gap:4px"><span class="mu">ตั้งค่าสำหรับโปรไฟล์</span><select class="in" data-acsel="profile" style="align-self:flex-start;min-width:260px" aria-label="โปรไฟล์">' + a.profiles.map(function (n) {
      return '<option value="' + esc(n) + '"' + (n === a.profile ? ' selected' : '') + '>' + esc(n) + '</option>';
    }).join('') + '</select><span class="fa">แต่ละโปรไฟล์มี auth ของตัวเอง — เปลี่ยนโปรไฟล์จะโหลดค่าที่บันทึกไว้ของโปรไฟล์นั้น (บันทึกก่อนสลับถ้าไม่อยากเสียที่แก้)</span></label>' +
      '<label class="c" style="gap:4px"><span class="mu">Base URL</span><span class="in"><input data-aa="base_url" aria-label="Base URL" placeholder="ว่าง = Anthropic · เช่น https://api.deepseek.com/anthropic" value="' + esc(d.base_url) + '"></span></label>' +
      secretField('API key', 'api_key', a.api_key_set, d.api_key) +
      secretField('Auth token', 'auth_token', a.auth_token_set, d.auth_token) +
      '<p class="fa">ตัวอย่าง: DeepSeek — Base URL: https://api.deepseek.com/anthropic + API key: key ของ DeepSeek · OpenRouter — Base URL: https://openrouter.ai/api + Auth token: key ของ OpenRouter (แล้วเพิ่ม ANTHROPIC_DEFAULT_SONNET_MODEL ด้านล่างเพื่อเลือกโมเดล) · Auth token มักปล่อยว่าง — ระบบใช้ API key เป็น bearer token ให้</p>' +
      '<div class="c" style="gap:6px"><span class="mu">ตัวแปร environment เพิ่มเติม — ส่งให้ทุก pane ใช้กับ key ของ provider หรือเลือกโมเดล (เช่น ANTHROPIC_DEFAULT_SONNET_MODEL = qwen/qwen3-coder:free)</span>' +
      d.env.map(function (e, i) {
        return '<div class="r"><span class="in" style="flex:2"><input data-ae="name|' + i + '" aria-label="ชื่อตัวแปร" placeholder="NAME — เช่น ANTHROPIC_DEFAULT_SONNET_MODEL" value="' + esc(e.name) + '"></span>' +
          '<span class="in" style="flex:3"><input data-ae="value|' + i + '"' + (e.secret ? ' type="password" autocomplete="off"' : '') + ' aria-label="ค่าตัวแปร" placeholder="' + (e.value === null ? 'ตั้งค่าแล้ว — พิมพ์เพื่อเปลี่ยน' : 'ค่า — เช่น qwen/qwen3-coder:free') + '" value="' + esc(e.value === null ? '' : e.value) + '"></span>' +
          '<button class="ic bd" data-ac="envrm" data-i="' + i + '" aria-label="ลบตัวแปรนี้" title="ลบตัวแปรนี้">' + API.icon('x', 13) + '</button></div>';
      }).join('') +
      '<div class="r"><button class="b s" data-ac="envadd">' + API.icon('plus', 13) + 'เพิ่มตัวแปร</button></div></div>' +
      '<div class="r"><button class="b p" data-ac="apisave">บันทึก</button><span class="fa">บันทึกทันทีของโปรไฟล์นี้ (ไม่ต้องกด “บันทึกและใช้”)</span></div></div>';
    return h;
  }

  T.accounts_root = {
    render: function (page, f, v) {
      var h = '';
      if (!styled) { styled = true; }
      h += STYLE;  // idempotent: the browser dedupes identical rules
      h += '<div class="acc-root c" style="gap:14px"><p class="mu">บัญชีของทุก provider — ใครเข้าสู่ระบบอยู่ ใช้กับโปรเจคไหน</p>' +
        '<div class="tb" role="tablist"><button role="tab" aria-selected="' + (ui.tab === 'accounts') + '" class="' + (ui.tab === 'accounts' ? 'on' : '') + '" data-ac="tab" data-t="accounts">บัญชี</button>' +
        '<button role="tab" aria-selected="' + (ui.tab === 'api') + '" class="' + (ui.tab === 'api' ? 'on' : '') + '" data-ac="tab" data-t="api">การเชื่อมต่อ API (ขั้นสูง)</button></div>';
      if (v.status) h += '<p class="ac-note" role="status">' + esc(v.status) + '</p>';
      h += ui.tab === 'api' ? apiTab(v) : accountsTab(v);
      return h + '</div>';
    }
  };

  // ── events (one delegated listener per kind) ─────────────────────────
  document.addEventListener('input', function (e) {
    var t = e.target, ds = t.dataset || {};
    if (ds.ai) { ui.add[ds.ai] = t.value; if (ds.ai === 'name') { /* enable/disable create + home preview */ var go = document.querySelector('[data-ac="addgo"]'); if (go) { var on = !!t.value.trim(); go.disabled = !on; go.classList.toggle('off', !on); } } }
    else if (ds.aa && ui.api) ui.api[ds.aa] = t.value;
    else if (ds.ae && ui.api) { var s = ds.ae.split('|'); ui.api.env[+s[1]][s[0]] = t.value; }
  });
  document.addEventListener('change', function (e) {
    var ds = e.target.dataset || {};
    if (ds.acsel === 'profile') { ui.api = null; API.act(PAGE, 'api_select', { profile: e.target.value }); }
  });
  document.addEventListener('click', function (e) {
    var t = e.target.closest('button'); if (!t || !t.dataset.ac) return;
    var k = t.dataset.ac, ds = t.dataset;
    var acct = { provider: ds.p, name: ds.n, origin: ds.o };
    if (k === 'tab') { ui.tab = ds.t; API.render(); }
    else if (k === 'refresh') API.act(PAGE, 'refresh', {});
    else if (k === 'addopen') { ui.addFor = ds.p; ui.add = { name: '', dir: '', share: true, adv: false }; ui.confirm = null; API.render(); }
    else if (k === 'addcancel') { ui.addFor = null; API.render(); }
    else if (k === 'adv') { ui.add.adv = !ui.add.adv; API.render(); }
    else if (k === 'share') { ui.add.share = !ui.add.share; API.render(); }
    else if (k === 'addgo') {
      var a = ui.add; ui.addFor = null;
      API.act(PAGE, 'add', { provider: ds.p, name: a.name.trim(), dir: a.dir.trim(), share: a.share });
    }
    else if (k === 'login') API.act(PAGE, 'login', acct);
    else if (k === 'rmask' || k === 'shareask') { ui.confirm = { k: ds.p + '|' + ds.o + '|' + ds.n, kind: k === 'rmask' ? 'rm' : 'share' }; API.render(); }
    else if (k === 'cfcancel') { ui.confirm = null; API.render(); }
    else if (k === 'cfgo') { ui.confirm = null; API.act(PAGE, ds.kind === 'rm' ? 'remove' : 'share', acct); }
    else if (k === 'apiclear' && ui.api) { ui.api[ds.f] = ''; API.render(); }
    else if (k === 'envadd' && ui.api) { ui.api.env.push({ name: '', value: '', secret: false, set: false }); API.render(); }
    else if (k === 'envrm' && ui.api) { ui.api.env.splice(+ds.i, 1); API.render(); }
    else if (k === 'apisave' && ui.api) {
      var d = ui.api;
      API.act(PAGE, 'api_save', { profile: d.profile, base_url: d.base_url, api_key: d.api_key, auth_token: d.auth_token,
        env: d.env.filter(function (x) { return x.name.trim(); }).map(function (x) { return { name: x.name.trim(), value: x.value }; }) });
    }
  });
})();
