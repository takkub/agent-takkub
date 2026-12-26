# รายงานที่ต้องแชร์ให้ user (#367) — takkub report publish + build (#626)

## publish — แชร์ report ที่สร้างเสร็จแล้ว

เมื่อ user ต้องการลิงก์รายงาน/dashboard ที่แชร์ต่อได้ **แต่ไม่ต้องการให้ผู้รับเห็น URL claude** (เช่น `claude.ai/code/artifact/...`) → ใช้ `takkub report publish <file.html> [--name n] [--project p] [--expires 30d] [--label "..."]` แทน Claude Artifact (Lead-only mutation) รายละเอียด flag ทั้งหมด + `list`/`revoke`/`rotate` → `docs/lead/cli-reference.md`

**ข้อจำกัด (บอก user ทุกครั้งที่ publish):** ลิงก์เปิดจากนอกเครื่องได้เฉพาะตอน Remote เปิดอยู่จริง (Settings → Remote enabled + tunnel connect) — คำสั่งนี้ไม่เปิด Remote ให้อัตโนมัติ, publish/list จะพิมพ์บรรทัดสถานะ Remote ให้เสมอ (เปิด/ปิดอยู่)

**ดูว่าเปิดอะไรไว้บ้าง:** `takkub report index --open` สร้างหน้าเดียวที่รวม report ที่ publish ของ**ทุกโปรเจค**ใน cockpit ตัวนี้ (สถานะ ออนไลน์ / Remote ปิด / หมดอายุ, วันที่, ลิงก์, คำสั่งปิดลิงก์) ไฟล์อยู่ในเครื่องเท่านั้นและมีกุญแจของทุกลิงก์ ห้ามส่งต่อ · ผู้ใช้ถามว่า "เปิด report อะไรไว้บ้าง" ให้ใช้คำสั่งนี้

**ลิงก์เดิมคงเดิม:** publish ด้วย `--name` เดิมซ้ำแล้วจะได้ URL เดิมเสมอ — ใช้ได้เมื่อ rebuild + republish ใหม่

---

# Report builder — `takkub report build` (#626)

ตัวออกรายงาน HTML **ส่วนกลาง ใช้ได้ทุก provider** (claude/codex/gemini-agy/opencode/cursor) ทั้ง Windows ConPTY และ macOS — ไม่ใช่ Claude skill ที่ provider อื่นมองไม่เห็น template/CSS/lightbox + mobile-check ออกมาจากชุดเดียวกัน (`assets/report/` → ship ใน wheel เป็น `_assets/report/`)

## Command

```bash
takkub report build --type customer|dev|boss|runbook \
  --content ./report-content \
  [--out report.html] \
  [--title "My Report Title"] \
  [--subtitle "โปรเจกต์ · วันที่"] [--accent "<สี hex>"] \
  [--lint]        # customer เท่านั้น: เตือนคำต้องห้ามก่อน publish
takkub report check report.html [--out <dir>]   # จับภาพ 360/390/768/1440 + เช็กล้นจอ (#927)
```

**สไตล์มาให้ครบ — ห้ามเขียน `<style>` เองใน content (#927):** `--title` กลายเป็น hero (+`--subtitle`) เว้นแต่ content มี `<h1>` เอง · ตารางทุกตัวที่มี `<th>` ได้หัวสี accent/zebra/ขอบมน และ **กลายเป็นการ์ดบนมือถือ ≤640px** (builder เติม `data-l` จาก `<th>` ให้เอง) · component: `<div class="callout warn|info|ok">` · `<span class="pill red|green|amber|gray">` · `<td class="hl">` (ช่องเน้นคำตอบตั้งต้น) · `<span class="ref">` · dark mode + `@media print` มาในชุด

**ของที่กดได้ มาให้ทุกประเภท (ไม่ต้องเขียน JS เอง):** แถบเครื่องมือบนสุดมีปุ่ม `ก−` / `ก+` (ปรับขนาดตัวอักษร จำค่าในเบราว์เซอร์) และ `พิมพ์ / PDF` · `<pre class="cmd">` กับ `<pre class="ev">` ได้ปุ่ม "คัดลอก" (`data-shell="BASH"` = ป้ายมุมซ้าย) · `<pre class="tpl">` = ตัวอย่างที่ต้องแทนค่าก่อนใช้ **ไม่มีปุ่มคัดลอก** · `<ul class="checklist"><li>…</li></ul>` = ช่องติ๊ก พร้อมแถบ "ตรวจแล้ว k / n ข้อ" และปุ่มเริ่มใหม่ (ค่าที่ติ๊กเก็บในเบราว์เซอร์ของผู้อ่านเท่านั้น หน้าจะบอกผู้อ่านเอง) · `<details class="step"><summary>หัวข้อ <span class="at">เครื่องไหน</span></summary>…</details>` = ขั้นตอนพับได้ มีเลขขั้นให้เอง

### โครงสร้าง content dir

```
report-content/
  content.html          # เนื้อหาส่วน body (sections)
  images.txt            # mapping รูป: name|path
  template.html         # (optional) template ส่วนตัว — ชนะ template ที่ ship มา
```

### รูปภาพ
- รองรับ PNG/JPG/GIF/WebP → แปลงเป็น **JPEG q80 กว้างสุด 1440px** ฝังเป็น base64 data URI (25 รูป ≈ 2.4MB) · ปรับได้ด้วย `--max-width <px>` (#676)
- `images.txt` รูปแบบ `name|path` หนึ่งบรรทัดต่อรูป (`#` = comment)
- **placeholder ใน content.html (#675/#676):** `{{img:name}}` = ค่า src เปล่าๆ (แบบเดิม) · `{{figure:name|คำบรรยาย}}` = figure พร้อม figcaption (คำบรรยายที่ดีบอกว่าในภาพกำลังเกิดอะไร ไม่ใช่ชื่อไฟล์) · `{{imgpair:desk|mobile|คำบรรยาย}}` = ภาพคู่คอม/มือถือ ป้ายกำกับ+เรียงลงแนวตั้งบนจอแคบให้เอง
- **lightbox ได้ฟรีทุกรูปใน `<figure>`** — กดขยายเต็มจอ พื้นหลังมืด ปิดด้วย Esc/กดที่ว่าง ซูมนิ้วบนมือถือได้ ไม่ต้องเขียน JS เอง (#675)
- **ไฟล์เกิน 4MB (หรือ `--max-bytes`) = เตือนดังๆ** ให้ลดคุณภาพ/แยกไฟล์ — **ห้ามตัดหัวข้อทิ้งเงียบๆ** (#676)
- **`--lint` ตรวจได้แต่ข้อความ มองไม่เห็นในพิกเซลของรูป** — ภาพทุกใบต้องเปิดดูด้วยตาเองก่อนส่งลูกค้า (เตือนเพิ่ม: การันตีเวลา, คำว่า "อัตโนมัติ", อีเมล/บัญชีทดสอบ/host:port ภายใน — เป็น warn ไม่ block)
- **กันภาพซ้ำ/ภาพเก่า:** check MD5 — ถ้ารูปเดิมมาอ้างอิงซ้ำเป็นชื่อใหม่ จะเตือน warning ว่า duplicate hash (หลักฐานเก่ามาใช้ซ้ำจะจับได้)
- ภาพที่หายไป → build **ไม่ผ่าน** (error + รายชื่อรูป) กัน report เดินหน้าด้วยหลักฐานเปล่า
- ห้ามใส่ secret/token/URL ที่มี key ลงรายงาน
- ภาษาไทยเป็นค่าเริ่มต้น

### Mobile check (360/390/768 + dark/light)
- ต้องผ่านเช็กมือถือ: viewport 360 (เล็ก)/390 (ปกติ)/768 (แท็บเล็ต) → ไม่มี element ล้น viewport, ตารางไม่ต้องเลื่อนข้าง
- ใช้ **`takkub report check <file.html>`** (#927) — ใช้ได้กับรายงานใดก็ได้ จับภาพเต็มหน้าลง `$TAKKUB_ARTIFACTS_DIR/report-check/` แล้วพิมพ์ `scrollWidth` ต่อความกว้าง · ใช้ Python playwright ก่อน ถ้าไม่มีจะเรียก `assets/report/mobile-check.cjs` ด้วย Node (`node mobile-check.cjs <html> [--out dir] [--playwright <path>]` หา playwright จาก cwd/`NODE_PATH` เอง) · ไม่มีทั้งคู่ = `MOBILE_CHECK_SKIPPED` = **ยังไม่ได้ตรวจ** ห้ามรายงานว่าผ่าน (#805)
- template ที่ ship มากันทะลุไว้แล้ว ≤900px → `grid-template-columns:1fr`, `minmax(0,1fr)`, `.shots` เป็น `minmax(min(260px,100%),1fr)`, `pre` → `white-space:pre-wrap`; ≤640px → ถอด `nowrap` จาก `td:first-child`/`.status`, `overflow-wrap:break-word` (**ห้าม `anywhere`** — ตัดคำไทยกลางคำ)

---

## กฎเนื้อหา 4 ประเภท

### 1. customer — คู่มือ/ประกาศให้ลูกค้า
- เขียนแบบ user manual: ฟีเจอร์ทำอะไร, ขั้นตอนกดทีละข้อ, ภาพหน้าจอฝั่ง user, tips, ตัวอย่างผลลัพธ์
- **ห้ามมี (lint เตือนก่อน publish นอกเหนือจากนี้ให้ตรวจเอง):** รายละเอียดเทคนิค/โค้ด/`commit`/`.ts`/`/api/`/`endpoint`/`error`/`บั๊ก`/`migration`/`qa-gate`/`database`/`response`, ตัวเลขการเงินภายใน, ชื่อ role ทีม dev/provider (`codex`/`claude`/`gemini`/`opencode`/`cursor`/`anthropic`)
- ตัวอย่างอ้างอิง: `guide/example-user-manual.html` (คู่มือระบบโบนัสและกิจกรรม)

### 2. dev — รายงานเทคนิค
- สิ่งที่แก้ (`path:line`, commit, migration, API/error code), สาเหตุ bug + วิธีแก้, ผลเทส/qa-gate พร้อมตัวเลข, หลักฐาน (ภาพ + response), behavior change, ความเสี่ยง/สิ่งที่ยังไม่ได้ทดสอบ, ขั้นตอน deploy
- ไม่มีคำต้องห้าม (ระบุ path/โค้ดได้) — แต่อย่าลงการเงิน/กลยุทธ์ภายใน/ชื่อคน
- ตัวอย่างอ้างอิง: `rbac-report/example-dev-report.html` (รายงาน RBAC + แรงค์ฝากถอน)

### 3. boss — รายงานหัวหน้า (กลางๆ)
- ทำอะไรไปบ้าง ภาษาธุรกิจ, สถานะแต่ละเรื่อง (เสร็จ/ทดสอบ/รอขึ้นระบบ), KPI สั้น, สิ่งที่กระทบผู้ใช้, ความเสี่ยง + สิ่งที่ต้องตัดสินใจ, ขั้นต่อไป
- เล่าบั๊กได้ระดับสรุป (จำนวน/แก้แล้ว) แต่**ไม่ลง** path/โค้ด/commit/error code/runtime ค่าลึก

### 4. runbook — คู่มือทำตามทีละขั้น (deploy / ส่งต่องาน / งานปฏิบัติการ)
- หน้าตาเต็มจอ: เมนูซ้าย + แสดงทีละหน้า (มือถือเป็นปุ่ม ☰ เมนู) · พิมพ์ออกครบทุกหน้าและกางทุกขั้น
- `content.html` = หลาย `<section class="page" data-title="ชื่อหน้า" data-group="หัวข้อเมนู" data-desc="คำอธิบายสั้น">` (ต้องมีอย่างน้อย 1 หน้า ไม่งั้น build ไม่ผ่าน) · builder สร้างเมนู, หัวหน้า และปุ่ม "ถัดไป" ให้ · ลิงก์ข้ามหน้าใช้ `<a href="#id-ของหน้า">` (ไม่ใส่ `id` = `p1`, `p2`, …)
- จัดหน้าตามเป้าหมายผู้อ่าน แยก ซ้อม / ขึ้นจริง / ย้อนกลับ / แก้ปัญหา · คำเตือนของสภาพแวดล้อมจริงอยู่บนสุด และอยู่**ก่อน**ขั้นที่มันเตือน
- แต่ละขั้นบอก: ทำอะไร, บนเครื่อง/shell ไหน (`<span class="at">`), ต้องมีอะไรก่อน, คำสั่ง, และ**เห็นอะไรจึงถือว่าผ่าน** (`<div class="callout ok">`)
- คำสั่งที่ย้อนกลับไม่ได้ คำสั่งต้องห้าม และตัวอย่างที่ต้องแทนค่า → ใช้ `pre.tpl` (ไม่มีปุ่มคัดลอก) · คงลำดับ, quote, path และ exit code ตามต้นฉบับ
- **ห้ามแต่งคำสั่งกู้คืนที่ต้นฉบับไม่มี** — เขียนว่ายังไม่มีข้อมูลและชี้ไปที่แหล่งอ้างอิง · ห้ามใส่ credential · แยกข้อเท็จจริงที่มีวันที่ออกจากสิ่งที่ต้องตรวจตอนลงมือ
- การสร้างคู่มือไม่ใช่การอนุญาตให้ลงมือกับระบบที่คู่มือพูดถึง และการทดสอบหน้า UI ของคู่มือไม่ใช่หลักฐานว่า deploy สำเร็จ

### ภาษาโดยรวม
- ค่าเริ่มต้นภาษาไทย; ทุกประเภท: ไม่งด put secret/credentials; ก่อน publish ตรวจอีกครั้งว่าไม่มีข้อมูลในภาพด้วย (ภาพ screenshot ก็เป็นหลักฐาน — กันของเก่ามาอ้างใหม่ด้วย hash)

---

## Content blocks & special tags

```html
<!--CUSTOMER-ONLY-->…<!--/CUSTOMER-ONLY-->   <!-- เฉพาะ customer -->
<!--DEV-ONLY-->…<!--/DEV-ONLY-->             <!-- เฉพาะ dev -->
<!--BOSS-ONLY-->…<!--/BOSS-ONLY-->           <!-- เฉพาะ boss -->

<!-- รูปฝัง: maps กับ images.txt -->
<img src="{{img:my-screenshot-name}}" alt="…">

<!-- status badge -->
<span class="status ok">Pass</span> / <span class="status bad">Fail</span> / <span class="status skip">Skip</span>

<!-- KPI tiles -->
<div class="kpis"><div class="kpi"><b>30/33</b><span>tests passed</span></div></div>

<!-- code/response block -->
<pre class="ev">GET /api/user/123 …</pre>

<!-- role badges (customer) -->
<div class="role member"><h3>ลูกค้า</h3>…</div>
<div class="role admin"><h3>แอดมิน</h3>…</div>
```

ไฟล์อ้างอิงสำเนาถาวร (template, ตัวอย่าง 3 ประเภท, build.py, mobile-check) อยู่ที่ `~/.agent-takkub/runtime/exports/2026-09-15/saas_admin_amb/report-kit-reference/`