// Tools page: role x MCP / role x plugin allow-matrix (tabs), plugin boot-cost
// header line, inline "Add MCP server". Toggles are staged with
// SettingsAPI.setVal('tools','matrix',…); the Qt SettingsWindow writes the
// tools policy on "บันทึกและใช้". Add MCP server runs via act().
(function () {
  var A = window.SettingsAPI, esc = A.esc, P = 'tools';
  var st = document.createElement('style');
  st.textContent =
    '.t-scroll{overflow-x:auto;padding-bottom:4px}' +
    '.t-grid{display:grid;align-items:center;min-width:max-content}' +
    '.t-h{padding:4px 6px;text-align:center;font-size:12px;font-weight:600;border-bottom:1px solid var(--bd);min-width:92px;max-width:140px}' +
    '.t-h .n{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}' +
    '.t-r{padding:7px 6px 7px 0;border-bottom:1px solid var(--bd);display:flex;align-items:center;gap:7px;font-weight:600;position:sticky;left:0;background:var(--panel)}' +
    '.t-c{padding:6px 0;border-bottom:1px solid var(--bd);display:flex;justify-content:center}' +
    '.t-empty{padding:16px;border:1px dashed var(--bd2);border-radius:10px;text-align:center}' +
    '.t-form{display:grid;grid-template-columns:90px minmax(0,1fr);gap:8px;align-items:center}';
  document.head.appendChild(st);

  var UI = { tab: 'mcp', q: '', add: { name: '', command: '', args: '' }, open: false, polls: 0 };
  function clone(o) { return JSON.parse(JSON.stringify(o == null ? {} : o)); }
  function dot(c) { return '<span class="rl" style="background:' + esc(c) + '"></span>'; }

  function addForm(f, msg) {
    // a successful add closes + clears the form once; a failure keeps what was typed
    if (msg && msg.ok && msg.msg && msg.msg !== UI.seen) { UI.seen = msg.msg; UI.open = false; UI.add = { name: '', command: '', args: '' }; }
    var L = f.add_labels, h = '<div class="r" style="margin-bottom:8px"><button class="b s" data-t-addopen="1" aria-expanded="' + UI.open + '">' + A.icon('plus', 13) + 'Add MCP server</button>';
    if (msg && msg.msg) h += '<span class="fa' + (msg.ok ? '' : ' err') + '" role="status">' + esc(msg.msg) + '</span>';
    h += '</div>';
    if (!UI.open) return h;
    h += '<div class="cd in2 c" style="gap:10px;margin-bottom:10px"><div class="t-form">' +
      '<span class="mu">' + esc(L.name) + '</span><input class="in" data-t-f="name" value="' + esc(UI.add.name) + '" aria-label="' + esc(L.name) + '">' +
      '<span class="mu">' + esc(L.command) + '</span><input class="in" data-t-f="command" value="' + esc(UI.add.command) + '" aria-label="' + esc(L.command) + '">' +
      '<span class="mu">' + esc(L.args) + '</span><input class="in" data-t-f="args" placeholder="' + esc(f.args_placeholder) + '" value="' + esc(UI.add.args) + '" aria-label="' + esc(L.args) + '"></div>' +
      '<div class="r"><button class="b s p" data-t-addgo="1">เพิ่ม</button><button class="b s g" data-t-addcancel="1">ยกเลิก</button></div></div>';
    return h;
  }

  function grid(f, v, kind, costs) {
    var items = kind === 'mcp' ? f.mcp_items : f.plugin_items;
    var q = UI.q.trim().toLowerCase();
    var roles = f.roles.filter(function (r) { return !q || (r.label + ' ' + r.role).toLowerCase().indexOf(q) >= 0; });
    if (!items.length) return '<div class="t-empty"><span class="h2">' + esc(kind === 'mcp' ? f.mcp_empty : f.plugin_empty) + '</span></div>';
    var on = ((v && v[kind]) || {});
    var h = '<div class="t-scroll"><div class="t-grid" role="table" style="grid-template-columns:150px repeat(' + items.length + ',minmax(92px,1fr))">';
    h += '<div class="t-h" style="text-align:left">Role</div>';
    items.forEach(function (it) {
      h += '<div class="t-h" role="columnheader" title="' + esc(it) + '"><div class="n">' + esc(it) + '</div>';
      if (kind === 'plugins') h += '<div class="fa" style="font-size:11px" title="Estimated boot-context cost — every pane of a role with this enabled loads it at spawn (#516)">' + (costs ? esc(costs[it] != null ? costs[it] : '0') : '…') + '</div>';
      h += '<div class="fa" style="font-size:11px">' + (kind === 'mcp' ? 'MCP' : 'Plugin') + '</div></div>';
    });
    roles.forEach(function (r) {
      h += '<div class="t-r">' + dot(r.color) + esc(r.label) + '</div>';
      var set = on[r.role] || [];
      items.forEach(function (it) {
        var c = set.indexOf(it) >= 0;
        h += '<div class="t-c"><button class="tg' + (c ? ' on' : '') + '" role="switch" aria-checked="' + c + '" aria-label="' + esc(r.label) + ' — ' + esc(it) + '" data-t-cell="' + esc(kind + '|' + r.role + '|' + it) + '"></button></div>';
      });
    });
    h += '</div></div>';
    if (q && !roles.length) h += '<div class="t-empty" style="margin-top:8px"><span class="h2">ไม่พบ role ที่ตรงกับ “' + esc(UI.q) + '”</span></div>';
    h += '<div class="r fa" style="margin-top:8px;gap:6px"><span class="rl" style="background:var(--sel)"></span>Allowed<span class="rl" style="background:var(--tx3);margin-left:10px"></span>Blocked<span class="sp"></span>Security policy จะถูก validate ก่อน Apply</div>';
    return h;
  }

  A.types.t_matrix = {
    render: function (page, f, v) {
      var vals = A.base(P) || {}, costs = vals.costs;
      var h = '<div class="r" style="gap:12px"><div class="tb" role="tablist">' +
        ['mcp', 'plugins'].map(function (k) { return '<button role="tab" aria-selected="' + (UI.tab === k) + '" class="' + (UI.tab === k ? 'on' : '') + '" data-t-tab="' + k + '">' + (k === 'mcp' ? 'MCP' : 'Plugins') + '</button>'; }).join('') +
        '</div><span class="sp"></span><label class="in" style="width:200px">' + A.icon('search', 13) + '<input data-t-q="1" placeholder="ค้นหา role…" aria-label="ค้นหา role" value="' + esc(UI.q) + '"></label></div>';
      if (UI.tab === 'mcp') h += '<div style="height:10px"></div>' + addForm(f, vals.msg);
      else {
        h += '<div class="c" style="gap:6px;margin:10px 0"><p class="fa" style="border:1px solid var(--bd);border-radius:10px;padding:8px 10px">' + esc(f.plugin_banner) + '</p><p class="fa">' + esc(f.plugin_cost_hint) + '</p></div>';
        if (costs === null && f.plugin_items.length && UI.polls < 12) {
          UI.polls++;
          setTimeout(function () { A.act(P, 'costs_poll', {}); }, 1200);
        }
      }
      return h + grid(f, v, UI.tab, costs);
    }
  };

  function refocusQ(pos) {
    var q = document.querySelector('[data-t-q]');
    if (q) { q.focus(); try { q.setSelectionRange(pos, pos); } catch (_) { } }
  }
  document.addEventListener('click', function (e) {
    var t = e.target.closest('button'); if (!t) return;
    var d = t.dataset;
    if (d.tTab) { UI.tab = d.tTab; UI.polls = 0; A.render(); }
    else if (d.tAddopen) { UI.open = !UI.open; A.render(); }
    else if (d.tAddcancel) { UI.open = false; A.render(); }
    else if (d.tAddgo) { A.act(P, 'add_mcp', { name: UI.add.name, command: UI.add.command, args: UI.add.args }); }
    else if (d.tCell) {
      var a = d.tCell.split('|'), nv = clone(A.cur(P, 'matrix')), list = (nv[a[0]] && nv[a[0]][a[1]]) || [], i = list.indexOf(a[2]);
      if (i >= 0) list.splice(i, 1); else list.push(a[2]);
      nv[a[0]] = nv[a[0]] || {}; nv[a[0]][a[1]] = list.sort();
      A.setVal(P, 'matrix', nv);
    }
  });
  document.addEventListener('input', function (e) {
    var el = e.target, d = el.dataset; if (!d) return;
    if (d.tF) UI.add[d.tF] = el.value;
    else if (d.tQ) { UI.q = el.value; var pos = el.selectionStart; A.render(); refocusQ(pos); }
  });
})();
