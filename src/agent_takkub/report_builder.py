"""Central report builder for 4 report types: customer/dev/boss/runbook.

Usage:
    from agent_takkub.report_builder import build_report

    html = build_report(
        report_type='customer',
        content_dir='./report-content',
        title='My Report'
    )

Reports support all providers (claude/codex/gemini-agy/opencode/cursor)
and work on both Windows ConPTY and macOS.
"""

import base64
import contextlib
import hashlib
import html
import io
import os
import re
import sys
from pathlib import Path

try:
    from PIL import Image
except ImportError:
    Image = None


# Forbidden words for customer reports
CUSTOMER_FORBIDDEN = {
    "commit",
    ".ts",
    ".py",
    ".js",
    ".html",
    ".css",
    "/api/",
    "/path/",
    "./",
    "../",
    "error",
    "bug",
    "бага",
    "バグ",
    "บั๊ก",
    "migration",
    "qa-gate",
    "qa-test",
    "endpoint",
    "database",
    "response",
    "request",
    "status code",
    "codex",
    "claude",
    "gemini",
    "opencode",
    "cursor",
    "anthropic",
}

# (#676) Warn-level patterns for customer reports — things that slipped into
# real customer manuals and had to be chased down by hand. Warnings never
# block the build (unlike CUSTOMER_FORBIDDEN): each needs human judgement.
CUSTOMER_WARN_PATTERNS: tuple[tuple[str, "re.Pattern[str]"], ...] = (
    (
        "การรับประกันเวลา (ระบบไม่ได้การันตี)",
        re.compile(r"(?:ภายใน|ไม่เกิน)\s*\d+(?:\s*[-–]\s*\d+)?\s*(?:วินาที|นาที|ชั่วโมง|ชม\.?)"),
    ),
    (
        "อ้างว่าอัตโนมัติ (ตรวจว่าจริงไหม — หลายขั้นตอนมีคนกดอนุมัติ)",
        re.compile(r"อัตโนมัติ|ระบบจะ(?:ดำเนินการ)?(?:โอน|จ่าย|เติม)"),
    ),
    (
        "อีเมล/โดเมนภายใน",
        re.compile(r"@[\w.-]*\.local\b|@admin\.com\b", re.I),
    ),
    (
        "ชื่อบัญชีทดสอบ",
        re.compile(r"\b(?:QA|UAT|Regress(?:ion)?|Zero\s*Balance)\b|บัญชีทดสอบ", re.I),
    ),
    (
        "host:port ภายใน",
        re.compile(r"\b(?:localhost|127\.0\.0\.1|(?:\d{1,3}\.){3}\d{1,3}):\d{2,5}\b", re.I),
    ),
)

# (#676) lint reads TEXT only — it cannot see pixels. A pane once reported
# "no internal data leaked" off a clean grep while the screenshots showed 8
# internal e-mail accounts. Every lint result must carry this line.
LINT_TEXT_ONLY_DISCLAIMER = (
    "⚠ lint ตรวจเฉพาะข้อความ ไม่ได้ตรวจเนื้อหาในภาพ — "
    "ข้อมูลจริง/อีเมล/ชื่อทดสอบที่อยู่ในพิกเซลของรูปต้องเปิดดูด้วยตาเองทุกรูป"
)

# Extra CSS for all report types (mobile fixes, status badges, KPIs)
EXTRA_CSS = """
  .status{display:inline-block;border-radius:999px;padding:1px 10px;font-size:.82rem;font-weight:700;white-space:nowrap}
  .status.ok{background:var(--member-soft);color:var(--member)}
  .status.bad{background:#f8e1dc;color:#a2331b}
  .status.skip{background:var(--accent-soft);color:var(--accent)}
  @media (prefers-color-scheme: dark){:root:not([data-theme="light"]) .status.bad{background:#3b1d16;color:#f0a58f}}
  :root[data-theme="dark"] .status.bad{background:#3b1d16;color:#f0a58f}
  .kpis{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));margin:6px 0 4px}
  .kpi{background:var(--bg);border:1px solid var(--line);border-radius:14px;padding:12px 14px}
  .kpi b{display:block;font-size:1.6rem;line-height:1.2}
  .kpi span{color:var(--muted);font-size:.9rem}
  code{font-family:ui-monospace,Consolas,monospace;font-size:.88em;background:var(--bg);border:1px solid var(--line);border-radius:5px;padding:0 5px;word-break:break-all}
  pre.ev{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:10px 12px;overflow-x:auto;font-size:.85rem;line-height:1.5;margin:10px 0 0}
  section.sys>*{min-width:0}
  .shots{grid-template-columns:repeat(auto-fit,minmax(min(260px,100%),1fr))}
  pre.ev{white-space:pre-wrap;overflow-wrap:break-word}
  @media (max-width:900px){section.sys{grid-template-columns:minmax(0,1fr)}}
  @media (max-width:640px){table{min-width:0}th,td{overflow-wrap:break-word;padding:10px 8px}td:first-child,.status{white-space:normal}.status{border-radius:8px;padding:2px 8px;line-height:1.4}}
  figure img{cursor:zoom-in}
  figcaption{padding:8px 12px;font-size:.88rem;color:var(--muted);line-height:1.5}
  .imgpair{display:grid;gap:14px;grid-template-columns:repeat(2,minmax(0,1fr));align-items:start;margin:10px 0}
  .imgpair .device{display:inline-block;background:var(--accent-soft);color:var(--accent);border-radius:999px;padding:1px 10px;font-size:.78rem;font-weight:700}
  .imgpair .pair-cap{grid-column:1/-1;margin:0;color:var(--muted);font-size:.92rem;line-height:1.55}
  @media (max-width:640px){.imgpair{grid-template-columns:minmax(0,1fr)}.imgpair .pair-cap{grid-column:auto}}
"""

# (#927) The customer kit: hero, styled tables (accent head, zebra, rounded),
# tables that turn into cards on phones, and the components a customer-facing
# document needs — so no content has to ship its own <style> block.
REPORT_KIT_CSS = """
  :root{--zebra:#faf9f6;--on-accent:#fff;--warn-bg:#fffbeb;--warn-ink:#92400e;--warn-line:#fde68a;
    --info-bg:#eff6ff;--info-ink:#1e40af;--info-line:#bfdbfe;--red-bg:#fef2f2;--red-ink:#b91c1c}
  @media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--zebra:#22221f;--on-accent:#131311;
    --warn-bg:#2d2410;--warn-ink:#f5c56b;--warn-line:#5c4818;--info-bg:#15213a;--info-ink:#9ec1f5;
    --info-line:#2a3f66;--red-bg:#3b1d16;--red-ink:#f0a58f}}
  :root[data-theme="dark"]{--zebra:#22221f;--on-accent:#131311;--warn-bg:#2d2410;--warn-ink:#f5c56b;
    --warn-line:#5c4818;--info-bg:#15213a;--info-ink:#9ec1f5;--info-line:#2a3f66;--red-bg:#3b1d16;--red-ink:#f0a58f}
  .hero{background:linear-gradient(135deg,var(--accent),color-mix(in srgb,var(--accent) 72%,#000));
    color:var(--on-accent);border-radius:16px;padding:clamp(18px,3vw,32px);margin:0 0 clamp(20px,3vw,32px)}
  .hero h1{margin:0 0 6px;font-size:clamp(1.4rem,3vw,2.1rem);line-height:1.3;color:inherit}
  .hero p{margin:0;opacity:.92;color:inherit}
  table{border-collapse:separate;border-spacing:0;border:1px solid var(--line);border-radius:12px;
    overflow:hidden;background:var(--paper)}
  th{background:var(--accent);color:var(--on-accent);font-weight:600;font-size:.9rem;padding:12px}
  td{padding:12px;line-height:1.55}
  tbody tr:nth-child(even) td{background:var(--zebra)}
  tr:last-child td{border-bottom:0}
  td.hl{background:var(--member-soft)!important;color:var(--member);font-weight:600}
  .ref{color:var(--muted);font-size:.8em}
  .callout{border:1px solid var(--info-line);background:var(--info-bg);color:var(--info-ink);
    border-radius:12px;padding:12px 16px;margin:12px 0}
  .callout.warn{border-color:var(--warn-line);background:var(--warn-bg);color:var(--warn-ink)}
  .callout.ok{border-color:var(--member);background:var(--member-soft);color:var(--member)}
  .pill{display:inline-block;border-radius:999px;padding:1px 10px;font-size:.8rem;font-weight:600;white-space:nowrap}
  .pill.red{background:var(--red-bg);color:var(--red-ink)}
  .pill.green{background:var(--member-soft);color:var(--member)}
  .pill.amber{background:var(--warn-bg);color:var(--warn-ink)}
  .pill.gray{background:var(--bg);color:var(--muted);border:1px solid var(--line)}
  @media (max-width:640px){
    table.cards,table.cards tbody,table.cards tr,table.cards td{display:block;width:auto;min-width:0}
    table.cards{border:0;border-radius:0;background:transparent;overflow:visible}
    table.cards thead,table.cards tr.head-row{display:none}
    table.cards tr{border:1px solid var(--line);border-radius:12px;margin:0 0 12px;overflow:hidden;background:var(--paper)}
    table.cards tbody tr:nth-child(even) td{background:var(--paper)}
    table.cards td{border-bottom:0;border-top:1px solid var(--line);white-space:normal}
    table.cards td:first-child{border-top:0}
    table.cards td[data-l]::before{content:attr(data-l);display:block;font-size:.78rem;font-weight:600;
      color:var(--muted);margin-bottom:2px}
    .table-wrap{overflow-x:visible}
  }
  @media print{
    body{background:#fff;color:#000}
    .hero{background:none;color:#000;border:2px solid var(--accent)}
    tr,figure,.callout{break-inside:avoid}
    .lb{display:none}
  }
"""

# Interactive kit, every report type: copy button on code blocks, print
# button, tick-able checklists with a progress meter, collapsible numbered
# steps — plus the full-screen multi-page layout of `--type runbook`.
# Colours come from the template's variables only (dark mode and --accent
# follow for free). `overflow-wrap:anywhere` stays banned: it cuts Thai words.
INTERACTIVE_CSS = """
  pre.cmd,pre.tpl{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:10px 12px;
    font:.85rem/1.5 ui-monospace,Consolas,monospace;margin:10px 0 0;white-space:pre-wrap;overflow-wrap:break-word}
  .rk-code{margin:10px 0 0}
  .rk-code-bar{display:flex;justify-content:space-between;align-items:center;gap:8px;background:var(--line);
    color:var(--muted);font-size:.78rem;padding:4px 6px 4px 12px;border-radius:10px 10px 0 0}
  .rk-code>pre{margin:0;border-top:0;border-radius:0 0 10px 10px}
  .rk-btn{font:inherit;font-size:.88rem;color:var(--ink);background:var(--paper);border:1px solid var(--line);
    border-radius:9px;padding:5px 12px;cursor:pointer}
  .rk-btn:hover{border-color:var(--accent);color:var(--accent)}
  .rk-code-bar .rk-btn{font-size:.78rem;padding:2px 10px}
  .rk-bar{display:flex;gap:8px;justify-content:flex-end;align-items:center;flex-wrap:wrap;margin:0 0 14px}
  .rk-menu{display:none;margin-right:auto}
  ul.checklist{list-style:none;padding:0;margin:8px 0}
  label.check{display:flex;gap:10px;align-items:flex-start;padding:6px 0;cursor:pointer}
  label.check input{width:18px;height:18px;margin:5px 0 0;flex:none;accent-color:var(--member)}
  label.check:has(:checked){color:var(--member)}
  .rk-meter{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px 14px;
    margin:16px 0 6px;font-size:.95rem}
  .rk-meter small{flex-basis:100%;color:var(--muted)}
  .rk-track{height:7px;background:var(--line);border-radius:8px;margin:0 0 16px;overflow:hidden}
  .rk-track div{height:100%;background:var(--member);border-radius:inherit}
  section.page{counter-reset:step;margin-bottom:32px}
  details.step{background:var(--paper);border:1px solid var(--line);border-radius:14px;margin:12px 0;
    counter-increment:step;padding-bottom:1px}
  details.step>summary{display:grid;grid-template-columns:auto minmax(0,1fr) auto auto;align-items:center;
    gap:12px;padding:14px 18px;font-weight:700;font-size:1.05rem;cursor:pointer;list-style:none}
  details.step>summary::-webkit-details-marker{display:none}
  details.step>summary::before{content:counter(step,decimal-leading-zero);background:var(--accent-soft);
    color:var(--accent);border-radius:10px;min-width:38px;line-height:38px;text-align:center;font-size:.95rem}
  details.step.done>summary::before{background:var(--member);color:var(--paper)}
  details.step>summary::after{content:"⌄";color:var(--muted)}
  details.step[open]>summary::after{transform:rotate(180deg)}
  details.step[open]>summary{border-bottom:1px solid var(--line);margin-bottom:12px}
  details.step>:not(summary){margin-left:18px;margin-right:18px}
  details.step>:last-child:not(summary){margin-bottom:16px}
  .at{font-size:.76rem;font-weight:600;background:var(--bg);border:1px solid var(--line);color:var(--muted);
    border-radius:7px;padding:2px 9px}
  .rk-next{display:inline-block;margin-top:14px;background:var(--accent);color:var(--on-accent);
    border-radius:10px;padding:9px 18px;text-decoration:none;font-weight:600}
  body:has(.rb){padding:0}
  .rb{display:grid;grid-template-columns:272px minmax(0,1fr);min-height:100vh}
  .rb-nav{background:var(--paper);border-right:1px solid var(--line);padding:22px 14px;position:sticky;top:0;
    height:100vh;overflow:auto}
  .rb-brand{font-weight:700;font-size:1.1rem;line-height:1.35;padding:0 10px 14px;
    border-bottom:1px solid var(--line);margin-bottom:10px}
  .rb-brand small{display:block;font-weight:400;color:var(--muted);font-size:.85rem;margin-top:4px}
  .rb-group{font-size:.76rem;font-weight:700;color:var(--muted);margin:16px 10px 6px}
  .rb-nav a{display:flex;gap:10px;align-items:baseline;padding:9px 10px;border-radius:10px;color:inherit;
    text-decoration:none;font-size:.97rem}
  .rb-nav a i{font-style:normal;font-size:.78rem;font-weight:700;color:var(--muted);min-width:1.6em}
  .rb-nav a:hover{background:var(--bg)}
  .rb-nav a[aria-current="true"]{background:var(--accent-soft);color:var(--accent);font-weight:600}
  .rb-main{padding:clamp(14px,2.4vw,36px);min-width:0}
  .rb.js section.page:not(.on){display:none}
  @media (max-width:850px){
    .rb{display:block;min-height:0}
    .rb-nav{position:static;height:auto;border-right:0;border-bottom:1px solid var(--line)}
    .rb.js .rb-nav{display:none}
    .rb.js .rb-nav.show{display:block}
    .rk-menu{display:inline-block}
    details.step>summary{grid-template-columns:auto minmax(0,1fr) auto;padding:12px 14px}
    details.step>summary .at{grid-column:2;grid-row:2;justify-self:start}
    details.step>:not(summary){margin-left:14px;margin-right:14px}
  }
  @media print{
    .rb{display:block}
    .rb-nav,.rk-bar,.rk-btn,.rk-meter,.rk-track,.rk-next{display:none!important}
    .rb.js section.page:not(.on){display:block}
    section.page{break-before:page}
    section.page:first-of-type{break-before:auto}
    pre,label.check{break-inside:avoid}
  }
"""

INTERACTIVE_JS = """<script>
(function(){
  var d=document, rb=d.querySelector('.rb'), main=d.querySelector('.rb-main')||d.body;
  function all(s,r){return [].slice.call((r||d).querySelectorAll(s));}
  function el(tag,cls,text){var e=d.createElement(tag); if(cls)e.className=cls; if(text)e.textContent=text; return e;}
  function btn(text,fn,cls){var b=el('button','rk-btn'+(cls?' '+cls:''),text); b.type='button';
    b.addEventListener('click',function(){fn(b);}); return b;}

  /* code blocks: copy button; a template (pre.tpl) is labelled and never copyable */
  all('pre.cmd,pre.ev,pre.tpl').forEach(function(p){
    var tpl=p.classList.contains('tpl'), w=el('div','rk-code'), bar=el('div','rk-code-bar');
    bar.appendChild(el('span','',tpl?'ตัวอย่าง · ต้องแทนค่าก่อนใช้':(p.getAttribute('data-shell')||'')));
    if(!tpl) bar.appendChild(btn('คัดลอก',function(b){
      function done(t){b.textContent=t; setTimeout(function(){b.textContent='คัดลอก';},2200);}
      function select(){var r=d.createRange(); r.selectNodeContents(p); var s=getSelection();
        s.removeAllRanges(); s.addRange(r); done('กด Ctrl+C');}
      try{navigator.clipboard.writeText(p.textContent).then(function(){done('คัดลอกแล้ว');},select);}
      catch(e){select();}
    }));
    p.parentNode.insertBefore(w,p); w.appendChild(bar); w.appendChild(p);
  });

  /* checklists */
  all('ul.checklist>li').forEach(function(li){
    var l=el('label','check'), c=el('input'), s=el('span'); c.type='checkbox';
    while(li.firstChild) s.appendChild(li.firstChild);
    l.appendChild(c); l.appendChild(s); li.appendChild(l);
  });
  var boxes=all('label.check input'), pages=all('section.page'), scopes=pages.length?pages:[main];
  var key='rk-check:'+location.pathname+':'+d.title+':'+boxes.length, canStore=false;
  try{var saved=localStorage.getItem(key)||''; canStore=true;
    boxes.forEach(function(c,i){c.checked=saved.charAt(i)==='1';});}catch(e){}
  var meters=[];
  scopes.forEach(function(sc){
    if(!sc.querySelector('label.check input')) return;
    var m=el('div','rk-meter'), b=el('b'), t=el('div','rk-track'), bar=el('div');
    b.setAttribute('aria-live','polite'); t.appendChild(bar); m.appendChild(b);
    m.appendChild(btn('เริ่มเช็กลิสต์ใหม่',function(){
      if(!confirm('ล้างรายการที่ติ๊กไว้ในหน้านี้?')) return;
      all('label.check input',sc).forEach(function(c){c.checked=false;}); count();
    }));
    m.appendChild(el('small','',canStore?'รายการที่ติ๊กเก็บในเบราว์เซอร์นี้เท่านั้น':'รายการที่ติ๊กจะหายเมื่อปิดหน้านี้'));
    var hero=sc.querySelector('.hero');
    var anchor=(sc.classList.contains('page')&&hero)?hero.nextSibling:sc.querySelector('ul.checklist,details.step');
    var host=anchor?anchor.parentNode:sc;
    host.insertBefore(m,anchor); host.insertBefore(t,anchor);
    meters.push({sc:sc,b:b,bar:bar});
  });
  function count(){
    meters.forEach(function(m){
      var n=all('label.check input',m.sc), k=n.filter(function(c){return c.checked;}).length;
      m.b.textContent='ตรวจแล้ว '+k+' / '+n.length+' ข้อ'; m.bar.style.width=(100*k/n.length)+'%';
    });
    all('details.step').forEach(function(s){
      var n=all('label.check input',s);
      s.classList.toggle('done',n.length>0&&n.every(function(c){return c.checked;}));
    });
    if(canStore) try{localStorage.setItem(key,boxes.map(function(c){return c.checked?'1':'0';}).join(''));}catch(e){}
  }
  d.addEventListener('change',function(e){ if(e.target&&e.target.type==='checkbox') count(); });
  count();

  /* runbook pages */
  var cur=0, nav=d.querySelector('.rb-nav'), links=all('.rb-nav a');
  function go(i){
    cur=i;
    pages.forEach(function(p,k){p.classList.toggle('on',k===i);});
    links.forEach(function(a,k){a.setAttribute('aria-current',k===i?'true':'false');});
    if(nav) nav.classList.remove('show');
  }
  function fromHash(){
    var t=location.hash.length>1?d.getElementById(decodeURIComponent(location.hash.slice(1))):null;
    var pg=t&&t.closest?t.closest('section.page'):null, i=pg?pages.indexOf(pg):0;
    go(i<0?0:i);
    if(t&&t!==pg) t.scrollIntoView(); else window.scrollTo(0,0);
  }
  if(rb&&pages.length){
    rb.classList.add('js');
    pages.forEach(function(p,k){
      if(!p.querySelector('details.step[open]')){var f=p.querySelector('details.step'); if(f) f.open=true;}
      if(k<pages.length-1){
        var a=el('a','rk-next','ถัดไป: '+(pages[k+1].getAttribute('data-title')||'')+' →');
        a.href='#'+pages[k+1].id; p.appendChild(a);
      }
    });
    window.addEventListener('hashchange',fromHash); fromHash();
  }

  /* toolbar */
  var tools=el('div','rk-bar');
  if(rb) tools.appendChild(btn('☰ เมนู',function(){nav.classList.toggle('show'); window.scrollTo(0,0);},'rk-menu'));
  if(d.querySelector('details.step')) tools.appendChild(btn('เปิดทุกข้อ',function(b){
    var open=b.textContent==='เปิดทุกข้อ';
    all('details.step',pages.length?pages[cur]:d).forEach(function(s){s.open=open;});
    b.textContent=open?'พับทุกข้อ':'เปิดทุกข้อ';
  }));
  var scale=1;
  function setScale(v,save){
    scale=Math.min(1.6,Math.max(0.8,Math.round(v*10)/10));
    d.documentElement.style.fontSize=(scale*100)+'%'; d.body.style.fontSize=(scale*16)+'px';
    if(save) try{localStorage.setItem('rk-font',String(scale));}catch(e){}
  }
  try{var f=parseFloat(localStorage.getItem('rk-font')); if(f) setScale(f,false);}catch(e){}
  var minus=btn('ก−',function(){setScale(scale-0.1,true);}), plus=btn('ก+',function(){setScale(scale+0.1,true);});
  minus.setAttribute('aria-label','ลดขนาดตัวอักษร'); plus.setAttribute('aria-label','เพิ่มขนาดตัวอักษร');
  tools.appendChild(minus); tools.appendChild(plus);
  tools.appendChild(btn('พิมพ์ / PDF',function(){window.print();}));
  main.insertBefore(tools,main.firstChild);
  var closed=[];
  window.addEventListener('beforeprint',function(){closed=all('details:not([open])'); closed.forEach(function(s){s.open=true;});});
  window.addEventListener('afterprint',function(){closed.forEach(function(s){s.open=false;});});
})();
</script>"""

REPORT_TYPES = ("customer", "dev", "boss", "runbook")

_PAGE_RE = re.compile(r'<section\b([^>]*\bclass="[^"]*(?<![\w-])page(?![\w-])[^"]*"[^>]*)>', re.I)


def build_runbook_shell(body: str, title: str, subtitle: str | None) -> str:
    """Wrap ``<section class="page" data-title="…">`` blocks in the full-screen
    runbook layout: a left menu built from the pages (``data-group`` starts a
    menu heading) and a hero per page from ``data-title`` / ``data-desc``.
    Attribute values are the author's HTML and are inserted unchanged."""
    nav: list[str] = []
    last_group = [""]

    def one_page(m: re.Match) -> str:
        attrs = m.group(1)

        def attr(name: str) -> str:
            found = re.search(rf'(?<![\w-]){name}="([^"]*)"', attrs)
            return found.group(1) if found else ""

        n = sum(1 for item in nav if item.startswith("<a ")) + 1
        page_id = attr("id") or f"p{n}"
        page_title = attr("data-title") or f"หน้า {n}"
        group, desc = attr("data-group"), attr("data-desc")
        if group and group != last_group[0]:
            nav.append(f'<div class="rb-group">{group}</div>')
            last_group[0] = group
        nav.append(f'<a href="#{page_id}"><i>{n:02d}</i><span>{page_title}</span></a>')
        tag = m.group(0) if attr("id") else f'<section id="{page_id}"{attrs}>'
        desc_html = f"<p>{desc}</p>" if desc else ""
        return f'{tag}<header class="hero"><h1>{page_title}</h1>{desc_html}</header>'

    body = _PAGE_RE.sub(one_page, body)
    if not nav:
        raise ValueError(
            'runbook ต้องมีอย่างน้อย 1 หน้า: <section class="page" data-title="ชื่อหน้า">…</section>'
        )
    sub = f"<small>{html.escape(subtitle)}</small>" if subtitle else ""
    return (
        '<div class="rb"><aside class="rb-nav">'
        f'<div class="rb-brand">{html.escape(title)}{sub}</div>'
        f"<nav>{''.join(nav)}</nav></aside>\n"
        f'<main class="rb-main">\n{body}\n</main></div>'
    )


_ACCENT_RE = re.compile(r"^(?:#[0-9a-fA-F]{3,8}|[a-zA-Z]{3,20})$")


def _strip_tags(fragment: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", fragment).split())


def label_table_cells(body: str) -> str:
    """(#927) Give every header-led table phone card mode: class ``cards`` on
    the table, ``head-row`` on a header row outside <thead>, and each cell
    a ``data-l`` copied from its column's <th> (author-set ``data-l`` wins).
    Tables without a <th> header are left untouched."""

    def one_table(m: re.Match) -> str:
        table = m.group(0)
        rows = re.findall(r"<tr\b[^>]*>.*?</tr>", table, flags=re.S | re.I)
        head = next((r for r in rows if re.search(r"<th\b", r, re.I)), None)
        if head is None:
            return table
        labels = [
            html.escape(_strip_tags(t), quote=True)
            for t in re.findall(r"<th\b[^>]*>(.*?)</th>", head, re.S | re.I)
        ]

        def one_row(rm: re.Match) -> str:
            row = rm.group(0)
            if row == head:
                return row
            col = [-1]

            def one_cell(cm: re.Match) -> str:
                col[0] += 1
                i = col[0]
                attrs = cm.group(1)
                if "data-l=" in attrs or i >= len(labels) or not labels[i]:
                    return cm.group(0)
                return f'<td{attrs} data-l="{labels[i]}">'

            return re.sub(r"<td\b([^>]*)>", one_cell, row, flags=re.I)

        out = re.sub(r"<tr\b[^>]*>.*?</tr>", one_row, table, flags=re.S | re.I)
        if not re.search(r"<thead\b", table, re.I):
            out = out.replace(head, re.sub(r"^<tr\b", '<tr class="head-row"', head, count=1), 1)
        return re.sub(
            r"^<table\b([^>]*)>",
            lambda t: (
                t.group(0)
                if re.search(r"\bcards\b", t.group(1))
                else re.sub(r'class="', 'class="cards ', t.group(0), count=1)
                if 'class="' in t.group(1)
                else f'<table class="cards"{t.group(1)}>'
            ),
            out,
            count=1,
        )

    return re.sub(r"<table\b.*?</table>", one_table, body, flags=re.S | re.I)


class ReportBuilder:
    def __init__(
        self,
        report_type: str,
        content_dir: str,
        max_width: int = 1440,
        content_html: str | None = None,
    ):
        """Initialize report builder.

        Args:
            report_type: 'customer', 'dev', or 'boss'
            content_dir: directory containing content.html, images.txt, and other files
            max_width: maximum image width in pixels
        """
        if report_type not in REPORT_TYPES:
            raise ValueError(f"Invalid report_type: {report_type}")

        self.report_type = report_type
        self.content_dir = Path(content_dir)
        self.max_width = max_width
        self.content_html = content_html  # generated pages: body given, no content.html
        self.images: dict[str, str] = {}  # name -> data URI
        self.image_md5s: set[str] = set()  # track duplicate images
        self._load_images()

    def _load_images(self) -> None:
        """Load images from images.txt and convert to data URIs."""
        images_file = self.content_dir / "images.txt"
        if not images_file.exists():
            return

        with open(images_file, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "|" not in line:
                    continue

                name, path = line.split("|", 1)
                name = name.strip()
                path = path.strip()

                if os.path.exists(path):
                    data_uri = self._image_to_data_uri(path)
                    self.images[name] = data_uri

                    # Check for duplicate images by MD5
                    md5 = hashlib.md5(Path(path).read_bytes()).hexdigest()
                    if md5 in self.image_md5s:
                        print(f"WARNING: duplicate image hash found for {name}", file=sys.stderr)
                    self.image_md5s.add(md5)
                else:
                    print(f"WARNING: image not found: {path}", file=sys.stderr)

    def _image_to_data_uri(self, path: str) -> str:
        """Convert image to JPEG data URI."""
        if Image is None:
            # Fallback: read as base64 if PIL not available
            data = Path(path).read_bytes()
            return f"data:image/png;base64,{base64.b64encode(data).decode()}"

        im = Image.open(path)

        # Convert RGBA/palette images to RGB
        if im.mode in ("RGBA", "P", "LA"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            im = im.convert("RGBA")
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")

        # Resize if wider than max_width
        if im.width > self.max_width:
            new_height = round(im.height * self.max_width / im.width)
            im = im.resize((self.max_width, new_height), Image.LANCZOS)

        # Save as JPEG to BytesIO
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=80, optimize=True)

        return f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode()}"

    def build(
        self, title: str | None = None, subtitle: str | None = None, accent: str | None = None
    ) -> str:
        """Build the complete HTML report.

        Args:
            title: HTML title, also shown as the hero heading (default: based
                on report type)
            subtitle: hero's second line, e.g. "project · date" (#927)
            accent: theme colour (``#0f766e``) for hero, table heads, KPIs (#927)

        Returns:
            Complete HTML document as string
        """
        template_html = self._get_template()
        content_html = self._get_content()

        # Get title
        if not title:
            title = {
                "customer": "User Manual",
                "dev": "Technical Report",
                "boss": "Executive Summary",
                "runbook": "Runbook",
            }[self.report_type]
        accent_css = ""
        if accent:
            if not _ACCENT_RE.match(accent):
                raise ValueError(f"--accent ต้องเป็นสี เช่น #0f766e (ได้ {accent!r})")
            accent_css = (
                f'\n  :root,:root[data-theme="dark"]{{--accent:{accent};--on-accent:#fff}}'
                '\n  @media (prefers-color-scheme: dark){:root:not([data-theme="light"])'
                f"{{--accent:{accent};--on-accent:#fff}}}}\n"
            )

        # Split template
        style_end = template_html.index("</style>")
        head = (
            template_html[:style_end]
            + EXTRA_CSS
            + REPORT_KIT_CSS
            + INTERACTIVE_CSS
            + accent_css
            + template_html[style_end : template_html.index("<body>") + len("<body>")]
        )
        tail = template_html[template_html.index('<div class="lb" id="lb"') :]

        # Update title
        head = re.sub(
            r"<title>.*?</title>", lambda _m: f"<title>{html.escape(title)}</title>", head
        )

        # Replace image placeholders and handle special sections
        body = content_html

        # Handle conditional sections for report type
        if self.report_type == "customer":
            # Remove dev/boss-only sections
            body = re.sub(r"<!--DEV-ONLY-->.*?<!--/DEV-ONLY-->", "", body, flags=re.DOTALL)
            body = re.sub(r"<!--BOSS-ONLY-->.*?<!--/BOSS-ONLY-->", "", body, flags=re.DOTALL)
        elif self.report_type == "dev":
            body = re.sub(
                r"<!--CUSTOMER-ONLY-->.*?<!--/CUSTOMER-ONLY-->", "", body, flags=re.DOTALL
            )
            body = re.sub(r"<!--BOSS-ONLY-->.*?<!--/BOSS-ONLY-->", "", body, flags=re.DOTALL)
        elif self.report_type == "boss":
            body = re.sub(
                r"<!--CUSTOMER-ONLY-->.*?<!--/CUSTOMER-ONLY-->", "", body, flags=re.DOTALL
            )
            body = re.sub(r"<!--DEV-ONLY-->.*?<!--/DEV-ONLY-->", "", body, flags=re.DOTALL)

        # Replace image placeholders
        missing = []

        def _src(name: str) -> str:
            if name not in self.images:
                missing.append(name)
                return ""
            return self.images[name]

        def replace_img(m: re.Match) -> str:
            return _src(m.group(1))

        # (#676) `{{figure:name|คำบรรยาย}}` — a full figure with a real
        # caption slot (a good caption says what is happening on screen, not
        # the file name), and `{{imgpair:desk|mobile|คำบรรยาย}}` — the
        # desktop/mobile pair every customer manual needs, laid out side by
        # side with device chips and stacked on narrow screens. Both expand
        # BEFORE the plain `{{img:}}` pass; `{{img:}}` stays byte-compatible.
        def replace_figure(m: re.Match) -> str:
            name, caption = m.group(1), (m.group(2) or "").strip()
            cap_html = f"<figcaption>{caption}</figcaption>" if caption else ""
            return f'<figure><img src="{_src(name)}" alt="{caption}" loading="lazy">{cap_html}</figure>'

        def replace_imgpair(m: re.Match) -> str:
            desk, mobile, caption = m.group(1), m.group(2), (m.group(3) or "").strip()
            cap_html = f'<p class="pair-cap">{caption}</p>' if caption else ""
            return (
                '<div class="imgpair">'
                f'<figure><img src="{_src(desk)}" alt="{caption} (จอคอมพิวเตอร์)" loading="lazy">'
                '<figcaption><span class="device">💻 คอมพิวเตอร์</span></figcaption></figure>'
                f'<figure><img src="{_src(mobile)}" alt="{caption} (จอมือถือ)" loading="lazy">'
                '<figcaption><span class="device">📱 มือถือ</span></figcaption></figure>'
                f"{cap_html}</div>"
            )

        body = re.sub(r"\{\{figure:([\w-]+)(?:\|([^}]*))?\}\}", replace_figure, body)
        body = re.sub(r"\{\{imgpair:([\w-]+)\|([\w-]+)(?:\|([^}]*))?\}\}", replace_imgpair, body)
        body = re.sub(r"\{\{img:([\w-]+)\}\}", replace_img, body)

        if missing:
            # ValueError (not sys.exit) so cli.py's build wrapper reports it
            # as an ordinary "build failed: ..." instead of a bare SystemExit
            # escaping the except.
            raise ValueError(f"Missing images: {', '.join(sorted(set(missing)))}")

        body = label_table_cells(body)
        # (#927) --title used to reach <title> only; the page opened on its
        # first <h2>. A hero from it, unless the content brings its own heading.
        if self.report_type == "runbook":
            body = build_runbook_shell(body, title, subtitle)
        elif not re.search(r'<h1\b|class="[^"]*\bhero\b', body, re.I):
            sub = f"<p>{html.escape(subtitle)}</p>" if subtitle else ""
            body = f'<header class="hero"><h1>{html.escape(title)}</h1>{sub}</header>\n{body}'

        # Combine and return
        return head + "\n" + body + "\n" + INTERACTIVE_JS + "\n" + tail

    def _get_template(self) -> str:
        """Get the base template HTML."""
        # Source of truth: repo-root `assets/report/template.html` (dev
        # checkout) or the packaged `_assets/report/` copy (installed build,
        # staged by setup.py from the same repo-root source). The per-content
        # template override takes precedence so a user
        # explicitly dropping `template.html` into their content dir always
        # wins over the shipped kit.
        content_template = self.content_dir / "template.html"
        if content_template.exists():
            return content_template.read_text(encoding="utf-8")

        asset_template = report_asset_root() / "template.html"
        if asset_template.exists():
            return asset_template.read_text(encoding="utf-8")

        # Fallback to a minimal template if nothing is found
        return self._get_fallback_template()

    def _get_content(self) -> str:
        """Get the content.html file."""
        if self.content_html is not None:
            return self.content_html
        content_file = self.content_dir / "content.html"
        if content_file.exists():
            return content_file.read_text(encoding="utf-8")
        return ""

    def _get_fallback_template(self) -> str:
        """Return a minimal HTML template."""
        return """<!doctype html>
<html lang="th">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Report</title>
<style>
  :root{
    --bg:#f5f4f0; --paper:#ffffff; --ink:#1c1b19; --muted:#63615b; --line:#e2dfd6;
    --accent:#a86a00; --accent-soft:#f6ead2; --admin:#3c5a8a; --admin-soft:#e6ecf5;
    --member:#2f7a55; --member-soft:#e3f1e9; --shot-bg:#ebe8e0;
  }
  @media (prefers-color-scheme: dark){
    :root:not([data-theme="light"]){
      --bg:#131311; --paper:#1c1c19; --ink:#eceae4; --muted:#a29f97; --line:#34332e;
      --accent:#e0a53a; --accent-soft:#3a2d15; --admin:#8fb0e0; --admin-soft:#1e2a3b;
      --member:#76c79c; --member-soft:#18301f; --shot-bg:#0d0d0c;
    }
  }
  :root[data-theme="dark"]{
    --bg:#131311; --paper:#1c1c19; --ink:#eceae4; --muted:#a29f97; --line:#34332e;
    --accent:#e0a53a; --accent-soft:#3a2d15; --admin:#8fb0e0; --admin-soft:#1e2a3b;
    --member:#76c79c; --member-soft:#18301f; --shot-bg:#0d0d0c;
  }
  *{box-sizing:border-box}
  html,body{margin:0}
  body{background:var(--bg);color:var(--ink);
    font:16px/1.7 "Noto Sans Thai","Leelawadee UI","Sukhumvit Set",system-ui,sans-serif;
    padding-inline:clamp(16px,3vw,48px);padding-block:clamp(24px,4vw,56px)}
  header.top{margin-bottom:clamp(24px,3vw,40px)}
  header.top h1{font-size:clamp(1.7rem,3.2vw,2.6rem);line-height:1.25;margin:0 0 8px;letter-spacing:-.01em}
  header.top p{margin:0;color:var(--muted);font-size:1.05rem;max-width:70ch}
  .overview{background:var(--paper);border:1px solid var(--line);border-radius:18px;padding:clamp(16px,2vw,28px);margin-bottom:clamp(28px,3vw,44px)}
  .overview h2{margin:0 0 14px;font-size:1.25rem}
  .table-wrap{overflow-x:auto}
  table{border-collapse:collapse;width:100%;min-width:640px;font-size:.98rem}
  th,td{text-align:left;padding:12px 14px;border-bottom:1px solid var(--line);vertical-align:top}
  th{font-size:.85rem;color:var(--muted);font-weight:600}
  section.sys{background:var(--paper);border:1px solid var(--line);border-radius:18px;
    padding:clamp(18px,2.4vw,36px);margin-bottom:clamp(18px,2vw,28px);
    display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.25fr);gap:clamp(20px,3vw,48px);align-items:start}
  section.sys h2{margin:0 0 8px;font-size:clamp(1.3rem,2vw,1.7rem);line-height:1.3}
  .shots{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(260px,1fr))}
  figure{margin:0;background:var(--shot-bg);border:1px solid var(--line);border-radius:14px;overflow:hidden;display:flex;flex-direction:column}
  figure img{display:block;width:100%;height:auto;max-height:620px;object-fit:contain}
  footer{color:var(--muted);font-size:.88rem;margin-top:28px}
  .lb{position:fixed;inset:0;background:rgba(0,0,0,.88);z-index:50;display:flex;flex-direction:column}
  .lb[hidden]{display:none}
  .lb-bar{display:flex;justify-content:flex-end;padding:10px 14px}
  .lb-bar button{background:#2a2a28;color:#eee;border:1px solid #444;border-radius:8px;padding:6px 14px;font:inherit;cursor:pointer}
  .lb-stage{flex:1;overflow:auto;display:flex;align-items:flex-start;justify-content:center;touch-action:pan-x pan-y pinch-zoom}
  .lb-stage img{max-width:100%;height:auto;margin:auto}
</style>
</head>
<body>
</body>
<div class="lb" id="lb" hidden role="dialog" aria-modal="true" aria-label="ภาพขยาย">
  <div class="lb-bar"><button type="button" id="lb-close" aria-label="ปิด">ปิด ✕</button></div>
  <div class="lb-stage" id="lb-stage"><img id="lb-img" alt=""></div>
</div>
<script>
(function(){
  var lb=document.getElementById('lb'), img=document.getElementById('lb-img');
  function close(){ lb.hidden=true; document.body.style.overflow=''; img.removeAttribute('src'); }
  document.addEventListener('click',function(e){
    var t=e.target;
    if(t && t.tagName==='IMG' && t.id!=='lb-img' && t.closest('figure')){
      img.src=t.src; img.alt=t.alt||''; lb.hidden=false; document.body.style.overflow='hidden';
    }
  });
  document.getElementById('lb-close').addEventListener('click',close);
  document.getElementById('lb-stage').addEventListener('click',function(e){ if(e.target===e.currentTarget) close(); });
  document.addEventListener('keydown',function(e){ if(!lb.hidden && e.key==='Escape') close(); });
})();
</script>
</html>
"""

    def lint_customer(self) -> list[str]:
        """Check for forbidden words in customer report (blockers only)."""
        return self.lint_customer_full()[0]

    def lint_customer_full(self) -> tuple[list[str], list[str]]:
        """(#676) Full customer lint: `(blockers, warnings)`.

        Blockers are the CUSTOMER_FORBIDDEN word hits (unchanged contract —
        they abort the build). Warnings are the CUSTOMER_WARN_PATTERNS hits:
        time guarantees, "automatic" claims, internal e-mails/test accounts/
        host:port — real leaks from real manuals, but each needs a human
        call, so they never block. Non-customer types return ([], [])."""
        if self.report_type != "customer":
            return [], []

        content = self._get_content()
        blockers: list[str] = []
        warnings: list[str] = []

        content_lower = content.lower()
        for word in sorted(CUSTOMER_FORBIDDEN):
            if word.lower() in content_lower:
                blockers.append(f"Found forbidden word/phrase: '{word}'")

        for label, pattern in CUSTOMER_WARN_PATTERNS:
            hits = pattern.findall(content)
            if hits:
                sample = str(hits[0]).strip()
                warnings.append(f"{label}: พบ {len(hits)} จุด เช่น '{sample[:60]}'")

        return blockers, warnings


# (#676) Default size ceiling for a built report. When a build crossed the
# team's 4 MB line before, the only "signal" was a pane silently DELETING a
# whole section to squeeze under it — warn out loud instead, with the two
# legitimate levers named.
REPORT_SIZE_WARN_BYTES = 4 * 1024 * 1024


def size_warning(html: str, max_bytes: int = REPORT_SIZE_WARN_BYTES) -> str:
    """Return a loud advisory when the built HTML exceeds `max_bytes`, else ''.

    Never blocks the build — the right response (lower JPEG quality, split
    the manual, drop images) is the author's call, not the builder's, and
    silently truncating content is exactly the failure this exists to stop.
    """
    if max_bytes <= 0:
        return ""
    size = len(html.encode("utf-8"))
    if size <= max_bytes:
        return ""
    return (
        f"⚠ ไฟล์ใหญ่ {size / (1024 * 1024):.2f} MB เกินเพดาน {max_bytes / (1024 * 1024):.2f} MB — "
        "ลดคุณภาพ JPEG (--max-width ให้แคบลง) หรือแยกคู่มือเป็นหลายไฟล์ · "
        "**ห้ามตัดหัวข้อทิ้งเงียบๆ เพื่อให้ไฟล์เล็กลง**"
    )


MOBILE_CHECK_SKIPPED = (
    "mobile-check: SKIPPED (playwright not installed in this Python) — NOT verified; "
    "pass `--playwright <node_modules/playwright>` or install Node Playwright (npx playwright install chromium)"
)


def check_mobile(html: str, viewports: list[int] | None = None) -> list[str]:
    """Check HTML for mobile viewport issues using playwright.

    Args:
        html: HTML content to check
        viewports: list of viewport widths to test (default: 360, 390, 768)

    Returns:
        list of issues found — empty ONLY when every viewport was really
        checked. Without playwright the single entry is
        ``MOBILE_CHECK_SKIPPED`` (#805: an empty list there read as "passed").
    """
    if viewports is None:
        viewports = [360, 390, 768]

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return [MOBILE_CHECK_SKIPPED]

    issues = []

    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            for width in viewports:
                page = browser.new_page(viewport={"width": width, "height": 800})
                try:
                    page.set_content(html)
                    page.wait_for_load_state("networkidle")

                    scroll_width = page.evaluate("document.documentElement.scrollWidth")
                    viewport_width = width
                    if scroll_width > viewport_width:
                        issues.append(
                            f"viewport {width}px: content width {scroll_width}px > viewport {viewport_width}px"
                        )

                    tables = page.query_selector_all("table")
                    for table_idx, table in enumerate(tables):
                        table_box = table.bounding_box()
                        table_width = table_box["width"] if table_box else 0
                        if table_width > viewport_width:
                            issues.append(
                                f"viewport {width}px: table {table_idx} width {table_width}px > viewport {viewport_width}px"
                            )
                finally:
                    page.close()
        finally:
            browser.close()

    return issues


CHECK_WIDTHS = (360, 390, 768, 1440)


def check_report_file(
    html_path: str, out_dir: str, playwright: str | None = None
) -> tuple[bool, list[str]]:
    """(#927) `takkub report check`: open a built report at 360/390/768/1440,
    save a full-page screenshot of each into *out_dir* and report the page's
    scrollWidth — works on any report (no hardcoded section like `#retest`).

    Python Playwright first; without it, the shipped Node script
    `mobile-check.cjs`; with neither, one SKIPPED line (never a pass).
    *playwright* (#975) names a Node ``node_modules/playwright`` explicitly
    and skips the Python path."""
    src = Path(html_path).resolve()
    if not src.is_file():
        return False, [f"ไม่พบไฟล์ {html_path}"]
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    # #1030: opened through the same CSP as the published link; an uncaught
    # script error or a CSP refusal fails the check.
    with _served_like_remote(src) as url:
        if playwright:
            return _check_with_node(src, out, playwright, url=url)
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return _check_with_node(src, out, url=url)

        lines: list[str] = []
        ok = True
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                for width in CHECK_WIDTHS:
                    page = browser.new_page(viewport={"width": width, "height": 900})
                    errors: list[str] = []
                    page.on("pageerror", lambda exc, _e=errors: _e.append(str(exc)))
                    page.on(
                        "console",
                        lambda msg, _e=errors: (
                            _e.append(msg.text)
                            if msg.type == "error" and "Content Security Policy" in msg.text
                            else None
                        ),
                    )
                    try:
                        page.goto(url, wait_until="load")
                        page.wait_for_timeout(300)
                        scroll = int(page.evaluate("document.documentElement.scrollWidth"))
                        shot = out / f"report-{width}.png"
                        page.screenshot(path=str(shot), full_page=True)
                    finally:
                        page.close()
                    verdict = "OK" if scroll <= width else "ล้นจอ"
                    ok = ok and scroll <= width and not errors
                    lines.append(f"{width}px: scrollWidth {scroll} — {verdict} · {shot}")
                    lines += _script_error_lines(width, errors)
            finally:
                browser.close()
        return ok, lines


def _report_csp() -> str:
    """The header the `/r/` route sends (`report_csp`, shared with it)."""
    from .report_csp import REPORT_CSP_HEADER

    return REPORT_CSP_HEADER


@contextlib.contextmanager
def _served_like_remote(src: Path):
    """#1030: serve *src* on a loopback port with the same CSP as the `/r/`
    route and yield its URL. Opening the file straight from disk has no CSP,
    so a report whose script the real route blocks (Worker, WebAssembly, a
    fetch) used to pass the check and fail for the reader."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    body = src.read_bytes()
    csp = _report_csp()
    ctype = "image/svg+xml" if src.suffix.lower() == ".svg" else "text/html; charset=utf-8"

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path.split("?", 1)[0] != "/report":
                self.send_response(204)  # favicon & co: not this report's fault
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            if csp:
                self.send_header("Content-Security-Policy", csp)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/report"
    finally:
        server.shutdown()
        server.server_close()


def _script_error_lines(width: int | str, errors: list[str]) -> list[str]:
    seen = list(dict.fromkeys(e.strip().splitlines()[0][:300] for e in errors if e.strip()))
    return [f"{width}px: สคริปต์ในหน้าพัง (เปิดผ่านลิงก์จริงจะพังแบบเดียวกัน) — {e}" for e in seen[:5]]


def _npm_cache_dirs() -> list[Path]:
    """Where npm keeps its cache on this machine — npx installs land in
    ``<cache>/_npx/<hash>/node_modules`` (#975). Env/OS defaults only: no
    `npm config` subprocess (slow on Windows, and absent npm is fine)."""
    dirs: list[Path] = []
    env_cache = os.environ.get("npm_config_cache") or os.environ.get("NPM_CONFIG_CACHE")
    if env_cache:
        dirs.append(Path(env_cache))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        dirs.append(Path(local) / "npm-cache")
    appdata = os.environ.get("APPDATA")
    if appdata:
        dirs.append(Path(appdata) / "npm-cache")
    dirs.append(Path.home() / ".npm")
    return dirs


def _npm_global_roots() -> list[Path]:
    """Global ``node_modules`` dirs for the usual installs (no subprocess)."""
    roots: list[Path] = []
    prefix = os.environ.get("npm_config_prefix") or os.environ.get("NPM_CONFIG_PREFIX")
    if prefix:
        roots += [Path(prefix) / "node_modules", Path(prefix) / "lib" / "node_modules"]
    appdata = os.environ.get("APPDATA")
    if appdata:
        roots.append(Path(appdata) / "npm" / "node_modules")
    roots += [Path("/opt/homebrew/lib/node_modules"), Path("/usr/local/lib/node_modules")]
    return roots


def find_node_playwright() -> Path | None:
    """A Node ``node_modules/playwright`` on this machine, or None (#975).

    `takkub report check` said SKIPPED while an npx-installed Playwright sat
    in ``%LOCALAPPDATA%/npm-cache/_npx/*/node_modules/playwright`` and
    worked when passed by hand. Search order: global npm roots, then npx
    cache entries newest first. Only a dir that has ``package.json`` counts.
    """
    for root in _npm_global_roots():
        for name in ("playwright", "@playwright/test"):
            cand = root / name
            if (cand / "package.json").is_file():
                return cand
    hits: list[tuple[float, Path]] = []
    for cache in _npm_cache_dirs():
        npx = cache / "_npx"
        try:
            entries = list(npx.iterdir())
        except OSError:
            continue
        for ent in entries:
            for name in ("playwright", "@playwright/test"):
                cand = ent / "node_modules" / name
                try:
                    if (cand / "package.json").is_file():
                        hits.append((cand.stat().st_mtime, cand))
                except OSError:
                    continue
    if hits:
        # Newest first, but an install whose browser build was never
        # downloaded cannot launch — the newest npx entry is often exactly
        # that, and the check then said SKIPPED beside a dozen that work.
        hits.sort(key=lambda h: (_has_chromium(h[1]), h[0]), reverse=True)
        return hits[0][1]
    return None


def _has_chromium(playwright_dir: Path) -> bool:
    """True when the Chromium build this Playwright wants is on disk."""
    import json

    try:
        spec = json.loads(
            (playwright_dir.parent / "playwright-core" / "browsers.json").read_text("utf-8")
        )
        revision = next(b["revision"] for b in spec["browsers"] if b["name"] == "chromium")
    except (OSError, ValueError, KeyError, StopIteration, TypeError):
        return False
    custom = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if custom and custom != "0":
        roots = [Path(custom)]
    elif sys.platform == "win32":
        roots = [Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "ms-playwright"]
    elif sys.platform == "darwin":
        roots = [Path.home() / "Library" / "Caches" / "ms-playwright"]
    else:
        roots = [Path.home() / ".cache" / "ms-playwright"]
    return any(
        (root / f"{name}-{revision}").is_dir()
        for root in roots
        for name in ("chromium_headless_shell", "chromium")
    )


def _check_with_node(
    src: Path, out: Path, playwright: str | None = None, url: str | None = None
) -> tuple[bool, list[str]]:
    import json
    import shutil
    import subprocess

    from ._win_console import SUBPROCESS_NO_WINDOW

    node = shutil.which("node")
    script = report_asset_root() / "mobile-check.cjs"
    if not node or not script.is_file():
        return False, [MOBILE_CHECK_SKIPPED]
    cmd = [node, str(script), str(src), "--out", str(out)]
    pw = playwright or (str(find_node_playwright() or "") or None)
    if pw:
        cmd += ["--playwright", str(Path(pw).resolve())]
    if url:
        cmd += ["--url", url]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        creationflags=SUBPROCESS_NO_WINDOW,
    )
    try:
        data = json.loads(res.stdout)
    except ValueError:
        detail = (res.stderr or res.stdout).strip().splitlines()
        return False, [f"{MOBILE_CHECK_SKIPPED} ({detail[-1] if detail else res.returncode})"]
    lines = []
    for width, row in data.items():
        verdict = "OK" if row["scrollWidth"] <= int(width) else "ล้นจอ"
        lines.append(
            f"{width}px: scrollWidth {row['scrollWidth']} — {verdict} · {row['screenshot']}"
        )
        lines += _script_error_lines(width, list(row.get("errors") or []))
    return res.returncode == 0, lines


def report_asset_root() -> Path:
    """Where the report kit (template + mobile-check scripts) lives.

    Mirrors ``config.ASSETS_ROOT``'s dev-vs-installed split for the other
    shipped assets (CLAUDE.md, docs/lead/*, skills): a dev checkout reads the
    committed repo-root source ``assets/report/``, an installed build reads
    the copy that setup.py stages from it into ``_assets/report/`` at wheel
    build time (and that pyproject package_data ships). Shipping the template
    inside the wheel is what stops an installed ``takkub report build`` from
    silently falling back to the minimal template.
    """
    from agent_takkub.config import DATA_HOME, REPO_ROOT

    if DATA_HOME == REPO_ROOT:
        return REPO_ROOT / "assets" / "report"
    return Path(__file__).resolve().parent / "_assets" / "report"


def build_reports_index(rows: list[dict], *, remote_up: bool, generated: str) -> str:
    """The "what is published" page of `takkub report index`: every published
    report of every project with its state, link and the command that takes
    it offline. *rows* are plain dicts (project, name, label, created,
    expires, url, expired, stale) so this module stays free of `remote/`."""
    esc = html.escape
    online = sum(1 for r in rows if remote_up and not r["expired"] and r["url"])
    expired = sum(1 for r in rows if r["expired"])

    def state(r: dict) -> str:
        if r["expired"]:
            return '<span class="pill gray">หมดอายุแล้ว</span>'
        if not remote_up or not r["url"]:
            pill = '<span class="pill amber">Remote ปิด เปิดจากนอกเครื่องไม่ได้</span>'
        else:
            pill = '<span class="pill green">ออนไลน์</span>'
        if r["stale"]:
            pill += ' <span class="pill red">ลิงก์อาจใช้ไม่ได้แล้ว</span>'
        return pill

    def row(r: dict) -> str:
        link = (
            f'<a href="{esc(r["url"], quote=True)}" target="_blank" rel="noopener">เปิดรายงาน</a>'
            f'<pre class="cmd">{esc(r["url"])}</pre>'
            if r["url"]
            else '<span class="ref">ยังไม่มีลิงก์ (Remote ยังไม่เคยตั้งค่า)</span>'
        )
        label = f"<b>{esc(r['label'])}</b><br>" if r["label"] else ""
        return (
            f"<tr><td>{esc(r['project'])}</td>"
            f"<td>{label}<code>{esc(r['name'])}</code></td>"
            f"<td>{state(r)}</td>"
            f"<td>{esc(r['created'])}</td>"
            f"<td>{esc(r['expires'])}</td>"
            f"<td>{link}</td>"
            f'<td><pre class="cmd">takkub report revoke {esc(r["name"])} '
            f"--project {esc(r['project'])}</pre></td></tr>"
        )

    if remote_up:
        banner = '<div class="callout ok">Remote เปิดอยู่ ลิงก์ที่ยังไม่หมดอายุเปิดจากนอกเครื่องได้</div>'
    else:
        banner = (
            '<div class="callout warn">Remote ปิดอยู่ ตอนนี้ไม่มีลิงก์ใดเปิดจากนอกเครื่องได้ '
            "ลิงก์จะกลับมาใช้ได้เมื่อเปิด Remote (Settings → Remote)</div>"
        )
    if rows:
        table = (
            '<div class="table-wrap"><table><thead><tr><th>โปรเจค</th><th>รายงาน</th>'
            "<th>สถานะ</th><th>เผยแพร่เมื่อ</th><th>หมดอายุ</th><th>ลิงก์</th>"
            "<th>คำสั่งปิดลิงก์</th></tr></thead><tbody>"
            + "".join(row(r) for r in rows)
            + "</tbody></table></div>"
        )
    else:
        table = "<p>ยังไม่มีรายงานที่เผยแพร่</p>"
    body = (
        f"{banner}\n"
        f'<div class="kpis"><div class="kpi"><b>{len(rows)}</b><span>รายงานที่เผยแพร่ทั้งหมด</span></div>'
        f'<div class="kpi"><b>{online}</b><span>เปิดจากนอกเครื่องได้ตอนนี้</span></div>'
        f'<div class="kpi"><b>{expired}</b><span>หมดอายุแล้ว</span></div></div>\n'
        f'<section class="sys text-only"><div><h2>รายการ</h2>{table}'
        '<p class="ref">"ลิงก์อาจใช้ไม่ได้แล้ว" = เผยแพร่ก่อนการตั้งค่า Remote ครั้งล่าสุด '
        "ออกลิงก์ใหม่ด้วย <code>takkub report relink</code> · "
        "หน้านี้มีกุญแจของทุกลิงก์ อย่าส่งไฟล์นี้ให้คนอื่น</p></div></section>"
    )
    # A directory that never exists: no images.txt and no template override.
    no_dir = str(Path(__file__).resolve().parent / "_no_content_dir")
    builder = ReportBuilder("dev", no_dir, content_html=body)
    return builder.build("รายงานที่เผยแพร่อยู่", subtitle=f"สร้างหน้านี้เมื่อ {generated}")


def build_report(
    report_type: str,
    content_dir: str,
    out_file: str | None = None,
    title: str | None = None,
    max_width: int = 1440,
    subtitle: str | None = None,
    accent: str | None = None,
) -> str:
    """Build a report and optionally write to file.

    Args:
        report_type: 'customer', 'dev', or 'boss'
        content_dir: directory with content.html, images.txt, etc.
        out_file: optional output file path
        title: optional HTML title
        max_width: maximum embedded-image width in pixels (#676)

    Returns:
        HTML content as string
    """
    builder = ReportBuilder(report_type, content_dir, max_width=max_width)
    html = builder.build(title, subtitle=subtitle, accent=accent)

    if out_file:
        Path(out_file).write_text(html, encoding="utf-8")
        print(f"Wrote {out_file}")

    return html
