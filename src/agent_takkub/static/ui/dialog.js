// Central web dialog (dialog_web.py). Display layer only: schema in, button id + values out.
(function () {
  var bridge = null, S = null, V = {}, $r = document.getElementById('root'), reported = 0, liveT = 0;
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function I(n, sz) { return '<svg aria-hidden="true" width="' + (sz || 15) + '" height="' + (sz || 15) + '" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">' + (window.ICON_PATHS[n] || '') + '</svg>'; }
  var ICO = { info: 'info', warn: 'warn', err: 'x' };

  function shown(b) { // b.when = [[fieldId, value], ...] — every pair must match (display only)
    return !b.when || b.when.every(function (w) { return (V[w[0]] != null ? V[w[0]] : '') === w[1]; });
  }
  function block(b) {
    var h = '', v, dis;
    if (!shown(b)) return '';
    switch (b.type) {
      case 'text': return '<p' + (b.tone ? ' class="tn-' + esc(b.tone) + '"' : b.muted ? ' class="mu"' : '') + '>' + esc(b.text) + '</p>';
      case 'check':
        v = V[b.id] != null ? !!V[b.id] : !!b.value; dis = b.disabled ? ' disabled' : '';
        return '<div class="c" style="gap:3px"><button class="chk' + (b.disabled ? ' off' : '') + '" role="checkbox" aria-checked="' + v + '" data-chk="' + esc(b.id) + '"' + dis + '><span class="cb' + (v ? ' on' : '') + '">' + (v ? I('check', 12) : '') + '</span><span>' + esc(b.label) + '</span></button>' + (b.hint ? '<span class="fa" style="padding-left:23px">' + esc(b.hint) + '</span>' : '') + '</div>';
      case 'actions':
        return '<div class="r w">' + b.items.map(function (o) {
          return '<button class="b' + (o.kind === 'primary' ? ' p' : o.kind === 'danger' ? ' dlg-d' : o.kind === 'ghost' ? ' g' : '') + (o.disabled ? ' off' : '') + '" data-act="' + esc(o.id) + '"' + (o.disabled ? ' disabled' : '') + '>' + (o.icon ? I(o.icon) : '') + esc(o.text) + '</button>';
        }).join('') + '</div>';
      case 'field':
        v = V[b.id] != null ? V[b.id] : (b.value || ''); dis = b.disabled ? ' disabled' : '';
        return '<label class="c" style="gap:5px">' + (b.label ? '<span class="mu">' + esc(b.label) + '</span>' : '') +
          '<span class="r"><input class="in' + (b.mono ? ' mo' : '') + '" data-f="' + esc(b.id) + '" value="' + esc(v) + '" placeholder="' + esc(b.placeholder || '') + '"' + ((b.password && !(b.reveal && V[b.reveal])) ? ' type="password"' : b.number ? ' type="number" min="' + esc(b.min == null ? '' : b.min) + '" max="' + esc(b.max == null ? '' : b.max) + '"' : '') + (b.readonly ? ' readonly' : '') + dis + '>' +
          (b.browse ? '<button class="b" data-act="' + esc(b.browse) + '" data-f="' + esc(b.id) + '"' + dis + '>' + I('folder') + ' Browse</button>' : '') + '</span>' +
          (b.hint ? '<span class="fa">' + esc(b.hint) + '</span>' : '') + '</label>';
      case 'segmented':
        v = V[b.id] != null ? V[b.id] : b.value; dis = b.disabled ? ' disabled' : '';
        return '<div class="c" style="gap:5px">' + (b.label ? '<span class="mu">' + esc(b.label) + '</span>' : '') + '<div class="sg" role="radiogroup" style="align-self:flex-start">' + b.options.map(function (o) {
          return '<button role="radio" aria-checked="' + (o[0] === v) + '" class="' + (o[0] === v ? 'on' : '') + '" data-seg="' + esc(b.id) + '" data-v="' + esc(o[0]) + '"' + dis + '>' + esc(o[1]) + '</button>';
        }).join('') + '</div></div>';
      case 'radio':
        v = V[b.id];
        h = b.options.map(function (o) {
          return '<button class="rdo' + (v === o.id ? ' on' : '') + '" role="radio" aria-checked="' + (v === o.id) + '" data-rad="' + esc(b.id) + '" data-v="' + esc(o.id) + '"><span class="dot"></span><span class="c sp" style="gap:0"><span class="r" style="font-weight:600">' + esc(o.title) + (o.badge ? '<span class="ch">' + esc(o.badge) + '</span>' : '') + '</span>' + (o.desc ? '<span class="fa">' + esc(o.desc) + '</span>' : '') + '</span></button>';
        }).join('');
        if (b.other) h += '<input class="in" data-f="' + esc(b.id + '_other') + '" value="' + esc(V[b.id + '_other'] || '') + '" placeholder="' + esc(b.other) + '">';
        return h;
      case 'progress':
        return '<div class="pr"><div class="bar"><i style="width:' + Math.max(0, Math.min(100, b.value || 0)) + '%"></i></div><span class="fa">' + esc(b.label || '') + (b.value != null ? ' ' + Math.round(b.value) + '%' : '') + '</span></div>';
      case 'rows':
        return '<div class="c" style="gap:0">' + b.rows.map(function (r) {
          var st = r.status || '';
          return '<div class="row2"><span class="st-' + esc(st) + '" style="width:16px;flex:none">' + (st === 'ok' ? I('check') : st === 'warn' ? I('warn') : st === 'err' ? I('x') : '') + '</span><span class="nm">' + esc(r.name) + '</span><span class="dt2">' + esc(r.detail) + '</span></div>';
        }).join('') + '</div>';
      case 'list':
        return '<ul style="margin:0;padding-left:18px">' + b.items.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('') + '</ul>';
      case 'chips': return chips(b);
      case 'tree':
        return '<div class="c" style="gap:5px">' + (b.title ? '<span class="mu" style="font-weight:600">' + esc(b.title) + '</span>' : '') +
          '<div class="tree mo" tabindex="0"' + (b.height ? ' style="max-height:' + (b.height | 0) + 'px"' : '') + '>' +
          ((b.lines || []).length ? b.lines.map(function (l) {
            if (typeof l === 'string') return '<div>' + esc(l) + '</div>';
            return '<div' + (l.k === 'dir' ? ' class="td"' : '') + '>' + esc(l.t) + (l.c ? '<span class="tc">  # ' + esc(l.c) + '</span>' : '') + '</div>';
          }).join('') : '<div class="tc">' + esc(b.empty || '') + '</div>') + '</div></div>';
      case 'multiline':
        v = V[b.id] != null ? V[b.id] : (b.value || ''); dis = b.disabled ? ' disabled' : '';
        return '<label class="c" style="gap:5px">' + (b.label ? '<span class="mu">' + esc(b.label) + '</span>' : '') +
          '<textarea class="in ta' + (b.mono ? ' mo' : '') + '" data-f="' + esc(b.id) + '" rows="' + (b.rows || 8) + '" placeholder="' + esc(b.placeholder || '') + '"' + (b.readonly ? ' readonly' : '') + dis + '>\n' + esc(v) + '</textarea></label>';
      case 'skeleton':
        return '<div class="c" style="gap:10px">' + [70, 90, 55].map(function (w) { return '<div class="sk" style="width:' + w + '%"></div>'; }).join('') + '</div>';
    }
    return '';
  }

  function chips(b) { // {id,label,dir,hint,options:[{id,text,desc,dot,none}],multi,dim}
    var cur = V[b.id], m = !!b.multi;
    function on(id) { return m ? (cur || []).indexOf(id) >= 0 : (cur == null ? '' : cur) === id; }
    var head = (b.label || b.dir || b.hint) ? '<div class="r cch"><span class="h2">' + esc(b.label || '') + '</span>' + (b.dir ? '<span class="cdir mo">' + esc(b.dir) + '</span>' : '') + '<span class="gap"></span>' + (b.hint ? '<span class="fa">' + esc(b.hint) + '</span>' : '') + '</div>' : '';
    return '<div class="cc' + (b.dim ? ' dim' : '') + '" role="' + (m ? 'group' : 'radiogroup') + '">' + head + '<div class="chs">' + (b.options || []).map(function (o) {
      var a = on(o.id);
      return '<button class="chp' + (a ? ' on' : '') + (o.none ? ' none' : '') + '" role="' + (m ? 'checkbox' : 'radio') + '" aria-checked="' + a + '" data-chip="' + esc(b.id) + '" data-v="' + esc(o.id) + '"' + (m ? ' data-m="1"' : '') + '>' +
        (o.dot && /^#[0-9a-fA-F]{3,8}$/.test(o.dot) ? '<i class="cdot" style="background:' + o.dot + '"></i>' : '') + esc(o.text) + (o.desc ? '<small>' + esc(o.desc) + '</small>' : '') + '</button>';
    }).join('') + '</div></div>';
  }

  function ready(btn) { // needs: 'selection' → every radio group chosen or "other" typed
    if (!btn.needs) return true;
    var ok = false;
    S.schema.blocks.forEach(function (b) { if (b.type === 'radio') ok = ok || !!V[b.id] || !!(V[b.id + '_other'] || '').trim(); });
    return ok;
  }

  function body(bl) { // blocks with col:'r' go to a sticky right-hand column (live preview)
    var L = bl.filter(function (b) { return b.col !== 'r'; }), R = bl.filter(function (b) { return b.col === 'r'; });
    if (!R.length) return '<div class="dlg-b">' + L.map(block).join('') + '</div>';
    return '<div class="dlg-b two"><div class="colL">' + L.map(block).join('') + '</div><div class="colR">' + R.map(block).join('') + '</div></div>';
  }

  function render() {
    var sc = S.schema, sv = [];
    Array.prototype.forEach.call($r.querySelectorAll('.tree,textarea,.dlg-b'), function (e) { sv.push(e.scrollTop); });
    var act = document.activeElement, keep = act && act.getAttribute ? act.getAttribute('data-f') : null, pos = act && act.selectionStart;
    $r.className = 'cp' + (S.theme === 'light' ? ' light' : '');
    var left = (sc.buttons || []).filter(function (b) { return b.side === 'left'; }), right = (sc.buttons || []).filter(function (b) { return b.side !== 'left'; });
    function btn(b) {
      var off = !ready(b), cls = 'b' + (b.kind === 'primary' ? ' p' : b.kind === 'danger' ? ' dlg-d' : b.kind === 'ghost' ? ' g' : '') + (off ? ' off' : '') + (sc['default'] === b.id && b.kind !== 'primary' ? ' fc' : '');
      return '<button class="' + cls + '" data-btn="' + esc(b.id) + '"' + (off ? ' disabled' : '') + (sc['default'] === b.id ? ' data-default="1"' : '') + '>' + (b.icon ? I(b.icon) : '') + esc(b.text) + '</button>';
    }
    $r.innerHTML = '<div class="dlg" role="dialog" aria-modal="true" aria-label="' + esc(sc.title) + '"><div class="dlg-h" id="hd">' + (sc.icon ? '<span class="dlg-ic ' + esc(sc.icon) + '">' + I(ICO[sc.icon] || sc.icon, 18) + '</span>' : '') + '<span class="h2">' + esc(sc.title) + '</span><button class="ic" aria-label="ปิด" data-btn="' + esc(sc.cancel || '') + '">' + I('x') + '</button></div>' +
      body(sc.blocks || []) +
      '<div class="dlg-f">' + left.map(btn).join('') + '<span class="note">' + esc(sc.foot || '') + '</span>' + right.map(btn).join('') + '</div></div>';
    Array.prototype.forEach.call($r.querySelectorAll('.tree,textarea,.dlg-b'), function (e, i) { if (sv[i]) e.scrollTop = sv[i]; });
    if (watch) { watch.disconnect(); watch.observe($r.firstChild); }
    var d = $r.querySelector('[data-default]');
    if (keep) { var e = $r.querySelector('[data-f="' + keep + '"]'); if (e) { e.focus(); try { e.setSelectionRange(pos, pos); } catch (x) { } } }
    else if (!act || act === document.body) { var first = $r.querySelector('input.in:not([readonly]):not([disabled]),textarea.in:not([readonly]):not([disabled])'); (first || d) && (first || d).focus(); }
    report();
  }
  // border box, rounded up: scrollHeight drops the borders and fractions
  function report() { var h = $r.firstChild ? Math.ceil($r.firstChild.getBoundingClientRect().height) : 0; if (h && h !== reported) { reported = h; bridge && bridge.size(h); } }
  // the height changes after the first render too: web font arrives, window width settles, text wraps
  var watch = window.ResizeObserver ? new ResizeObserver(report) : null;
  if (document.fonts) { document.fonts.ready.then(report); document.fonts.addEventListener('loadingdone', report); }
  function values() { var o = {}; for (var k in V) o[k] = V[k]; return o; }
  function press(id) {
    var b = (S.schema.buttons || []).filter(function (x) { return x.id === id; })[0];
    if (b && !ready(b)) return;
    bridge.result(id, JSON.stringify(values()));
  }

  document.addEventListener('click', function (e) {
    var t = e.target.closest('[data-btn],[data-seg],[data-rad],[data-act],[data-chk],[data-chip]'); if (!t) return;
    if (t.disabled) return;
    if (t.hasAttribute('data-chip')) {
      var cid = t.getAttribute('data-chip'), cv = t.getAttribute('data-v');
      if (t.hasAttribute('data-m')) { var a = (V[cid] || []).slice(), ix = a.indexOf(cv); if (ix >= 0) a.splice(ix, 1); else a.push(cv); V[cid] = a; } else V[cid] = cv;
      render(); bridge.action('chip', JSON.stringify({ field: cid, value: cv, values: values() })); return;
    }
    if (t.hasAttribute('data-chk')) { var ck = t.getAttribute('data-chk'); V[ck] = !V[ck]; render(); }
    else if (t.hasAttribute('data-btn')) { if (e.target.closest('[disabled]')) return; press(t.getAttribute('data-btn')); }
    else if (t.hasAttribute('data-seg')) { V[t.getAttribute('data-seg')] = t.getAttribute('data-v'); render(); }
    else if (t.hasAttribute('data-rad')) { V[t.getAttribute('data-rad')] = t.getAttribute('data-v'); V[t.getAttribute('data-rad') + '_other'] = ''; render(); }
    else if (t.hasAttribute('data-act')) bridge.action(t.getAttribute('data-act'), JSON.stringify({ field: t.getAttribute('data-f'), values: values() }));
  });
  document.addEventListener('input', function (e) {
    var f = e.target.getAttribute && e.target.getAttribute('data-f'); if (!f) return;
    V[f] = e.target.value;
    var fb = (S.schema.blocks || []).filter(function (b) { return b.id === f; })[0];
    if (fb && fb.live) { clearTimeout(liveT); liveT = setTimeout(function () { bridge.action('input', JSON.stringify({ field: f, values: values() })); }, 180); }
    if (e.target.tagName === 'TEXTAREA') return; // no re-render per keystroke (IME, caret, cost)
    if (/_other$/.test(f)) { V[f.replace(/_other$/, '')] = ''; }
    render();
  });
  document.addEventListener('keydown', function (e) {
    if (!S) return;
    if (e.key === 'Escape') { e.preventDefault(); press(S.schema.cancel || ''); }
    else if (e.key === 'Enter' && e.target.tagName !== 'BUTTON' && e.target.tagName !== 'TEXTAREA') { var d = $r.querySelector('[data-default]:not([disabled])'); if (d) { e.preventDefault(); press(d.getAttribute('data-btn')); } }
  });
  // never let a dropped link/file navigate the page away
  document.addEventListener('dragover', function (e) { e.preventDefault(); });
  document.addEventListener('drop', function (e) { e.preventDefault(); });
  document.addEventListener('mousedown', function (e) { if (e.target.closest('#hd') && !e.target.closest('button') && bridge) bridge.drag(); });

  function init(sc) { (sc.blocks || []).forEach(function (b) { if (b.id && V[b.id] == null) { if (b.value != null) V[b.id] = b.value; else if (b.type === 'chips') V[b.id] = b.multi ? [] : ''; } }); }
  window.__set = function (st) { S = st; V = {}; reported = 0; init(st.schema); render(); };
  window.__reset = function () { S = null; V = {}; reported = 0; $r.innerHTML = ''; };
  window.__patch = function (p) { for (var k in p) { if (k === 'values') { for (var f in p.values) V[f] = p.values[f]; } else S.schema[k] = p[k]; } init(S.schema); render(); };
  new QWebChannel(qt.webChannelTransport, function (ch) { bridge = ch.objects.Dialog; bridge.ready(); });
})();
