// Usage page — read-only report. Every control writes through Python `act`
// (nothing is staged, so the footer never shows). Custom field types:
// usage_ctl / usage_totals / usage_trend / usage_table / usage_quota / usage_decide.
(function () {
  var API = window.SettingsAPI, T = API.types, esc = API.esc;
  var pollTimer = null, keyDraft = '', keyShow = false, diagOpen = false;
  var PAGE = 'usage';

  function nf(n) { return Number(n || 0).toLocaleString('en-US'); }
  function loading() { return '<div class="c" style="gap:8px"><span class="sk" style="width:60%"></span><span class="sk" style="width:40%"></span><span class="fa">กำลังโหลด…</span></div>'; }
  function empty(t) { return '<p class="fa">' + esc(t) + '</p>'; }

  // re-read from Python while a background job (import / key test) runs
  function armPoll(v) {
    if (v && v.busy && !pollTimer) {
      pollTimer = setTimeout(function () { pollTimer = null; API.act(PAGE, 'poll', {}); }, 900);
    }
  }

  T.usage_ctl = {
    render: function (page, f, v) {
      if (!v || v.loading) return loading();
      armPoll(v);
      var h = '<div class="r w" style="gap:12px">' +
        '<div class="frow"><button class="tg' + (v.autofetch ? ' on' : '') + '" role="switch" aria-checked="' + !!v.autofetch + '" aria-label="ดึงข้อมูลโควตาอัตโนมัติ" data-us="autofetch"></button><span>ดึงข้อมูลโควตาอัตโนมัติ</span></div>' +
        '<span class="sp"></span>' +
        '<select class="in" aria-label="ช่วงเวลา" data-usel="range" style="width:170px">' + v.ranges.map(function (o) {
          return '<option value="' + esc(o[0]) + '"' + (o[0] === v.range ? ' selected' : '') + '>' + esc(o[1]) + '</option>';
        }).join('') + '</select>' +
        '<button class="b' + (v.busy ? ' off' : '') + '" data-us="refresh"' + (v.busy ? ' disabled' : '') + '>' + API.icon('sync', 15) + (v.busy ? 'กำลัง import…' : 'Refresh') + '</button></div>' +
        '<p class="fa">ปิด = cockpit ตัวนี้ไม่เรียก API/CLI ดึงโควตาเลย (แสดงจากแคชร่วมที่ cockpit อื่นดึงไว้) · ตั้งแยกต่อ instance (dev/prod) · มีผลทันที ไม่ต้องกดบันทึก</p>' +
        '<p class="fa" role="status">' + esc(v.status) + '</p>' +
        (v.rtk ? '<p class="fa">' + esc(v.rtk) + '</p>' : '');
      return '<div class="c" style="gap:8px">' + h + '</div>';
    }
  };

  T.usage_totals = {
    render: function (page, f, v) {
      if (!v || v.loading) return loading();
      if (!v.items.length) return empty('ยังไม่มีข้อมูลการใช้งาน (ยังไม่เคย import หรือยังไม่มี turn ในช่วงนี้)');
      return '<div class="r w" style="gap:10px">' + v.items.map(function (i) {
        return '<div class="cd in2 c" style="gap:2px;min-width:130px"><span class="lb en">' + esc(i.provider.toUpperCase()) + '</span><span class="mo" style="font-size:20px;font-weight:700">' + esc(i.total) + '</span></div>';
      }).join('') + '</div>';
    }
  };

  T.usage_trend = {
    render: function (page, f, v) {
      if (!v || v.loading) return loading();
      var pts = v.points || [], max = 0;
      pts.forEach(function (p) { if (p[1] > max) max = p[1]; });
      if (pts.length < 2 || max <= 0) return empty('ยังไม่มีข้อมูลพอวาดกราฟ');
      var bars = pts.map(function (p) {
        var pct = Math.max(2, Math.round(p[1] / max * 100));
        return '<span title="' + esc(p[0]) + ' · ' + esc(nf(p[1])) + ' tokens" style="flex:1;height:' + pct + '%;background:var(--tx2);border-radius:3px 3px 0 0"></span>';
      }).join('');
      return '<div style="display:flex;align-items:flex-end;gap:6px;height:110px" role="img" aria-label="กราฟแท่งการใช้ token 14 วัน">' + bars + '</div>' +
        '<div class="r fa"><span>' + esc(pts[0][0]) + '</span><span class="sp"></span><span>' + esc(pts[pts.length - 1][0]) + '</span></div>';
    }
  };

  var COLS = ['Provider', 'Account', 'Model', 'Turns', 'Input', 'Cache wr', 'Cache rd', 'Output', 'Total'];
  T.usage_table = {
    render: function (page, f, v) {
      if (!v || v.loading) return loading();
      var h = '';
      if (!v.rows.length) {
        h += empty('ยังไม่มีข้อมูลการใช้งาน (ไม่มีข้อมูลที่นับได้ในช่วงนี้)');
      } else {
        h += '<div style="overflow-x:auto"><div style="min-width:640px"><div class="r" style="height:30px;padding:0 4px">' + COLS.map(function (c, i) {
          return '<span class="lb en' + (i < 3 ? '' : '') + '" style="' + (i < 3 ? 'flex:1;min-width:70px' : 'width:78px;text-align:right') + '">' + c + '</span>';
        }).join('') + '</div>' + v.rows.map(function (r) {
          return '<div class="row" style="min-height:32px;padding:0 4px">' + r.map(function (c, i) {
            return i < 3 ? '<span style="flex:1;min-width:70px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="' + esc(c) + '">' + esc(c) + '</span>'
              : '<span class="mo" style="width:78px;text-align:right">' + esc(nf(c)) + '</span>';
          }).join('') + '</div>';
        }).join('') + '</div></div>';
      }
      if (v.unc.length) h += '<p class="fa">' + esc(v.unc.join(' · ')) + '</p>';
      if (v.diag) {
        h += '<div class="c" style="gap:6px"><div class="r"><button class="b s" data-us="diag" aria-expanded="' + diagOpen + '">Diagnostics</button></div>' +
          (diagOpen ? '<pre class="mo fa" style="white-space:pre-wrap;margin:0">' + esc(v.diag) + '</pre>' : '') + '</div>';
      }
      return '<div class="c" style="gap:8px">' + h + '</div>';
    }
  };

  T.usage_quota = {
    render: function (page, f, v) {
      if (!v || v.loading) return loading();
      var h = '';
      if (!v.rows.length) h += empty('ไม่มีตัวอย่าง quota ในช่วงนี้');
      else h += '<div class="c" style="gap:8px">' + v.rows.map(function (q) {
        var d = q[3], pct = d == null ? 0 : Math.max(0, Math.min(100, d));
        return '<div class="r"><span style="width:230px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="' + esc(q[0] + ' · ' + q[1] + ' · ' + q[2]) + '">' + esc(q[0] + ' · ' + q[1] + ' · ' + q[2]) + '</span>' +
          '<span class="bar sp" role="progressbar" aria-valuenow="' + Math.round(pct) + '" aria-valuemin="0" aria-valuemax="100"><i style="width:' + pct + '%"></i></span>' +
          '<span class="mo fa" style="width:110px;text-align:right">' + (d == null ? '—' : '+' + d.toFixed(1) + '%') + ' · ' + esc(q[4]) + ' ตัวอย่าง</span></div>';
      }).join('') + '</div>';
      if (v.unc.length) h += '<p class="fa">' + esc(v.unc.join(' · ')) + '</p>';
      return h;
    }
  };

  T.usage_decide = {
    render: function (page, f, v) {
      if (!v || v.loading) return loading();
      armPoll(v);
      var h = '<div class="c" style="gap:4px"><span class="mu">โหมด</span><select class="in" data-usel="decide_mode" aria-label="โหมด Scope sizing" style="align-self:flex-start;min-width:380px">' + v.modes.map(function (o) {
        return '<option value="' + esc(o[0]) + '"' + (o[0] === v.mode ? ' selected' : '') + '>' + esc(o[1]) + '</option>';
      }).join('') + '</select></div>';
      h += '<div class="c" style="gap:4px"><span class="mu">API key</span><div class="r w">' +
        '<label class="in" style="flex:1;min-width:240px"><input id="us-key" type="' + (keyShow ? 'text' : 'password') + '" autocomplete="off" aria-label="API key" placeholder="' + (v.key_set ? 'ตั้งค่าแล้ว — พิมพ์เพื่อเปลี่ยน' : 'apikey_… (เก็บใน v2/config — env TAKKUB_TYPESAFE_API_KEY ชนะค่านี้)') + '" value="' + esc(keyDraft) + '"></label>' +
        '<button class="b s" data-us="keyshow" aria-pressed="' + keyShow + '">' + (keyShow ? 'ซ่อน' : 'แสดง') + '</button>' +
        '<button class="b s" data-us="keysave">บันทึก key</button>' +
        (v.key_set ? '<button class="b s g" data-us="keyclear">ล้าง key</button>' : '') +
        '<button class="b s' + (v.busy ? ' off' : '') + '" data-us="test"' + (v.busy ? ' disabled' : '') + '>' + (v.busy ? 'กำลังทดสอบ…' : 'ทดสอบ') + '</button></div>' +
        '<p class="fa">สถานะ key: ' + (v.key_set ? '<span style="color:var(--ok)">ตั้งค่าแล้ว</span>' : 'ยังไม่มี') + ' · บันทึกทันที ไม่ต้องกด “บันทึกและใช้”</p></div>';
      h += '<p class="fa" role="status">' + esc(v.status) + '</p>';
      return '<div class="c" style="gap:10px">' + h + '</div>';
    }
  };

  document.addEventListener('input', function (e) { if (e.target.id === 'us-key') keyDraft = e.target.value; });
  document.addEventListener('change', function (e) {
    var s = e.target.dataset && e.target.dataset.usel; if (!s) return;
    API.act(PAGE, s, { value: e.target.value });
  });
  document.addEventListener('click', function (e) {
    var t = e.target.closest('button'); if (!t || !t.dataset.us) return;
    var k = t.dataset.us;
    if (k === 'autofetch') API.act(PAGE, 'autofetch', { value: !t.classList.contains('on') });
    else if (k === 'refresh') API.act(PAGE, 'refresh', {});
    else if (k === 'test') API.act(PAGE, 'decide_test', {});
    else if (k === 'keyshow') { keyShow = !keyShow; API.render(); }
    else if (k === 'diag') { diagOpen = !diagOpen; API.render(); }
    else if (k === 'keysave') { var kk = keyDraft; keyDraft = ''; API.act(PAGE, 'decide_key_save', { key: kk }); }
    else if (k === 'keyclear') { keyDraft = ''; API.act(PAGE, 'decide_key_clear', {}); }
  });
})();
