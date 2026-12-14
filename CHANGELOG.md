# Changelog

All notable changes to agent-takkub. Format loosely follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [SemVer](https://semver.org/).

## [vNEXT]

## [v2.3.7] - 2026-12-14

### แก้ไข

- ตรวจหา CLI ของ provider เบื้องหลังและใช้ provider ของ pane ที่กำลังรันใน watchdog ลด UI ค้างระหว่างค้นหา Codex บน Windows (#1103)
- Remote Notify หา rollout ของ Codex เบื้องหลังและผูกผลกับเซสชันเดิม ป้องกันผลจากการค้นหาครั้งก่อนถูกใช้หลัง resume (#1104)
- บันทึกผลจบของ Qt event loop และ Windows exit code ของโปรเซสเดิมเมื่อจับได้ระหว่างรีสตาร์ท ช่วยแยก COM exception ที่ถูกจัดการแล้วออกจากการออกผิดปกติ (#1105)
- ส่งใบงานตามงบเดิม 300 ms และแนบ project context ที่สร้างเสร็จภายหลังเป็นไฟล์เฉพาะใบงาน (#1106)

## [v2.3.6] - 2026-12-14

### แก้ไข

- Claude `secret_guard` แยกตรวจคำสั่งย่อยใน compound command: ข้อความ denial ระบุคำสั่งย่อยที่ถูกบล็อกและวิธี validate ที่รองรับโดยไม่โชว์ค่าลับหรือ argument อ่อนไหว · อนุญาตเฉพาะ `docker compose config` แบบไม่แสดงค่าลับ (`--quiet`/`-q`, `--images`, `--services`, `--profiles`, `--volumes`, `--networks`) และยังบล็อกคำสั่งที่เปิดเผยค่าลับ รวมถึง bypass ผ่าน comment, escaped quote และ `-f -` (#1102)
- คู่มือ `cli-reference` ระบุวิธี validate Compose ที่รองรับ และหมายเหตุว่า guard นี้ทำงานเฉพาะ Claude Code

## [v2.3.5] - 2026-12-14

### แก้ไข

- ถอด PreToolUse secret-guard hook ของ Codex, Antigravity, OpenCode และ Cursor ที่เพิ่มใน v2.3.3 และตัวตรวจจับหน้า Codex hook review ที่เพิ่มใน v2.3.4
- คง `takkub _secret-guard` ไว้เป็น no-op ที่ allow เสมอ และล้าง hook ค้างจากทุก Codex home, Gemini, Cursor และ OpenCode อัตโนมัติตอนเปิด cockpit โดยคง user hooks เดิมไว้
- ข้อจำกัด multi-provider: provider ที่ไม่ใช่ Claude ไม่มี PreToolUse hook กันการอ่านไฟล์ลับแล้ว (กลับไปเทียบเท่า v2.3.2) ส่วน `secret_redact` และ `cmd_guard` ของ Claude ยังทำงานตามเดิม

## [v2.3.4] - 2026-12-14

### แก้ไข

- Codex pane อนุมัติเฉพาะ hook ตรวจไฟล์ลับของ Takkub ที่ตรงทั้งตำแหน่งและ fingerprint เมื่อ Codex เปิดหน้าตรวจ hook อื่น cockpit จะแสดงว่ารอคำตอบและพักการส่งงานจนกว่าจะออกจากหน้าตรวจ (#1101)

## [v2.3.3] - 2026-12-14

### แก้ไข

- งานจากคิวที่ยังส่งไม่ถึง pane จะถูกส่งต่อเมื่อกู้ session เดิม และยังเรียกดูงานเดิมได้หากกู้คืนจนครบจำนวนครั้ง การเปลี่ยน provider เก็บเวลาที่รับงานจากคิวและข้อมูลอ้างอิงของงานไว้ (#1083)
- เพิ่ม hook ตรวจการอ่านไฟล์ลับและคำสั่ง shell สำหรับ Codex, Antigravity, OpenCode และ Cursor โดยใช้ `secret_paths` เดียวกับ Claude สำหรับ Codex ต้องตรวจและ trust hook ของ Takkub ผ่าน `/hooks` ก่อน hook จะเริ่มทำงาน (#1097)
- ปิดบังค่าลับแบบมีเครื่องหมายคำพูดที่มีช่องว่างใน transcript และรายงานของ cockpit (#1097)
- รายงาน UI ค้างแนบตำแหน่งโค้ดของ worker ที่ watchdog จับได้ โดยตัดชื่อ thread ออก เพื่อใช้วิเคราะห์เหตุการณ์ครั้งถัดไป (#1100)
- ส่ง dependency snapshot จาก `uv.lock` ให้ GitHub เมื่อ lockfile เปลี่ยน เพื่อให้ Dependabot ใช้เวอร์ชันที่ resolve จริง

## [v2.3.2] - 2026-12-13

### เพิ่ม

- `takkub secrets scrub --date YYYY-MM-DD` ตรวจ transcript ย้อนหลังและบอกจำนวนไฟล์ที่พบค่าเข้าข่ายข้อมูลลับ ใช้ `--apply` เมื่อ cockpit หยุดเพื่อแทนค่าที่พบ (#1097)
- Claude ปฏิเสธการอ่านไฟล์ลับผ่านเครื่องมืออ่านไฟล์และคำสั่ง shell ที่รองรับ รวมถึง path ที่ระบุใน `secret_paths` ของโปรเจกต์ ตัวปิดบังค่าใน transcript และบันทึกของ cockpit รองรับค่าแบบ PowerShell เพิ่มเติม (#1097)

### แก้ไข

- ตรวจ model ID กับ provider ที่ใช้จริงก่อนเปิด pane และให้ Codex ที่กำลังทำงานมีสถานะไม่พร้อมรับงานใหม่ แม้ช่องป้อนข้อความยังแสดงอยู่ (#1095, #1096)
- เก็บงานเดิมไว้รอเมื่อหา provider พร้อมรับงานไม่ได้หลังการกู้คืน และแจ้ง Lead เมื่อส่งต่อไม่ได้ (#1083)
- `takkub ma` อ่านสถานะจาก workflow `ci` โดยตรง คู่มือ Lead ระบุให้ตรวจ ลงมือแก้ และยืนยันผลในรอบเดียวกันเมื่อผู้ใช้สั่ง
- แก้การแสดงชื่อ provider ที่ CodeQL แจ้ง เตรียม Dependabot ให้ติดตาม `uv.lock` และกำหนด `filelock>=4.3.2` สำหรับชุดพัฒนา

## [v2.3.1] - 2026-12-11

popup แจ้งเตือนบอกชื่อโปรแกรมและโปรเจค · เพดานรอบ verify เต็มต่อ batch (#1094) · แก้ `codex_early_crash` ที่ไม่ถูกบันทึกใน 2.3.0 · #1083 บางส่วน

### เพดานรอบ verify เต็มต่อ batch (#1094)

- หลัง batch ผ่าน gate/QA แล้ว ระดับ verify มาจาก diff ตั้งแต่ตอนผ่าน: `visual` (เฉพาะนามสกุล css/รูป/ฟอนต์/md และไฟล์ i18n — component ทุกไฟล์ไม่นับ) · `targeted` (โค้ดแอป, จัดไม่ได้) · `full` (schema/migration/auth/token/payment/guard/middleware/manifest ของ dependency/lockfile/script/env/CI/infra/Docker หรือใบเขียนว่าก่อน deploy) · คำสั่งใหม่ `takkub verify-level [--summary]`
- `assign`/`e2e`/`backlog assign` ไป checker ตัวเดิมซ้ำโดย diff ไม่ถึง full ถูกปฏิเสธพร้อมคำสั่งทางสั้น (รอบแรกของแต่ละตัวไม่ถูกปฏิเสธ) · devops ไม่ถูกปฏิเสธเลย แต่หลังผ่านแล้วและ diff ต่ำกว่า full ทุกใบถูกฝังข้อบังคับ (ห้ามรันเทสทั้งชุด · จำกัดรายชื่อ service เฉพาะเมื่อมีบันทึก build ที่ผ่านให้เทียบ — ตอนนี้ยังไม่มีตัวบันทึก จึงยังไม่จำกัด) · diff เทียบกับสถานะตอน assign checker ครอบทุก repo ของโปรเจค · `qa-gate` ซ้ำถูกลดเป็น `--targeted` ตามไฟล์เทสที่ตรงชื่อเอง (diff visual = ข้าม · มีไฟล์โค้ดที่ไม่มีเทสตรงชื่อ = ไม่ลดระดับ) · ข้ามได้ด้วย `--full-reason` (≥12 ตัวอักษร, เก็บใน ledger) · ไม่มีหน้าต่างถาม
- รายงาน checker แยก `MUST-FIX` / `BACKLOG` · ข้อ low ลงการ์ดเดียว ไม่เปิดรอบแก้ · `--fail` นับเป็นผ่านเฉพาะรายงานตามรูปแบบที่ MUST-FIX เป็น "ไม่มี" และมีแต่ BACKLOG (อ่านไม่ออก = ไม่ผ่าน)
- งานเงิน / โครงสร้างตารางฐานข้อมูล / ลบข้อมูล จัดเป็น `deep` (ไม่นับเฉพาะเมื่อคำเงินเป็นของที่ถูกแสดง เช่น สี/ป้ายของยอดเงิน และใบไม่มีคำเชิง logic) · crash dump ของ pane ปิดค่าความลับก่อนเขียนไฟล์
- done notice ของงานแก้บอกระดับ verify + เหตุผล + ทางสั้น
- ตัวจัดขนาดงาน: คำตอบจาก model ยกงานเป็น `deep` ได้เฉพาะเมื่อใบมีคำหมวดเสี่ยงจริงและมั่นใจ ≥60% · `tiny`/`normal` ที่เขียนไว้ในหัวใบชนะ
- `[bg-wait]` ไม่เตือนถ้า process ลูกของ pane ยังใช้ CPU
- ข้อจำกัด: เพดานทำงานที่คำสั่ง `takkub` และข้อบังคับในใบงาน — ไม่ขวางคำสั่ง `docker` ที่ pane พิมพ์เอง

### คำสั่ง verify ใหม่ (#1094 ข้อ D)

- `takkub qa-gate --only <step>[,<step>]` รันเฉพาะ step ที่ระบุ · `--list-steps` ดูชื่อ step · โปรเจค Node เลือกราย workspace (`web`, `test:apps/web`) หรือราย script (`test:vitest`) ได้ · ผลขึ้น `PARTIAL: ran X of Y` ไม่ขึ้น `GATE: PASS` [no-ui] [no-impact: เพิ่ม flag ไม่ได้ปรับ flow เดิม]
- `takkub compose-changed [--since <ref>] [--file <compose>]` บอก service ที่ต้อง build จากไฟล์ที่เปลี่ยน พร้อมคำสั่ง `docker compose build` / `up -d --no-deps` · อ่านอย่างเดียว ไม่รัน docker [no-ui] [no-impact: คำสั่งใหม่แบบอ่านอย่างเดียว]
- รอบ qa-gate ที่ไม่ใช่ชุดเต็ม (targeted, auto-tier, ถูกเพดานลดระดับ) ขึ้น `REDUCED (not a full gate)` ทั้งตาราง บรรทัดสรุป ข้อความจบ และไฟล์รายงาน · ข้ามรอบ (SKIPPED) ออกด้วย exit 4 · ไม่ลดระดับถ้ามีไฟล์โค้ดที่ไม่มีเทสตรงชื่อ [no-ui] [no-impact: ข้อความรายงานชัดขึ้น]
- `takkub compose-changed` เมื่อไม่แน่ใจ (override/extends/include, lockfile หรือไฟล์ราก, ไม่มี git, ไม่ได้ใส่ `--since` และไม่มีบันทึก build ที่ผ่านให้เทียบ) สั่ง build ทุก service พร้อมเหตุผล [no-ui] [no-impact: กติกา build ระวังขึ้น]

### แจ้งเตือนมุมจอ

- หัว popup เป็น `agent-takkub` (dev = `agent-takkub [dev]`) พร้อมไอคอนของเรา ไม่ใช่ `Python` — Windows ตั้ง AppUserModelID ของแต่ละ instance (เขียนเฉพาะ key ของตัวเองใต้ `HKCU\Software\Classes\AppUserModelId`)
- หัวข้อบอก โปรเจค · ตำแหน่ง · เหตุการณ์ (ภาษาไทย) · เนื้อหาเป็นประโยคผลลัพธ์จากรายงาน + provider · model · งานที่ `--fail` ขึ้นไอคอนเตือน "ทำไม่สำเร็จ"
- คลิก popup → ดึงหน้าต่างขึ้นมาและสลับไปโปรเจค/pane นั้น (ถ้าคลิกอันเก่า จะไปที่เป้าของอันล่าสุด)
- ข้อจำกัด: macOS ยังขึ้นชื่อ/ไอคอนของ Python (ต้องมี app bundle จริง) · ยังไม่ได้ทดสอบบน macOS

### แก้บั๊ก

- **#1083 (บางส่วน)** pane ใหม่ได้เลข session generation ซ้ำกับ pane ที่เพิ่งปิด (นับใหม่จาก 1 ทุก pane object) → exit ที่มาช้าของ session เก่าผ่าน guard ได้ · เลขนับรวมทั้ง process แล้ว
- `codex_early_crash` ไม่ถูกบันทึกเลยใน 2.3.0 — handler ของ pane เรียก `terminate()` ก่อน ทำให้การตายเองถูกอ่านว่าเราสั่ง kill · อ่านธงที่จดก่อน handler ทุกตัว (`exit_was_requested`)
- **#1083 หลักฐานครั้งหน้า** — pane (ทุก provider) exit ≠0 โดยไม่มี done ภายใน 60 วิหลังรับงานจากคิว → event `queued_handoff_exit` + จอสุดท้ายใน `runtime/pane_crash_dumps/` (เก็บ 30 ไฟล์) · ยังไม่รู้สาเหตุที่ exit 1 — issue ยังเปิด

### อื่น ๆ

- เทส failover ของ #1083 ไม่อ่านสถานะล็อกอิน claude/codex จริงของเครื่องที่รันอีกแล้ว

## [v2.3.0] - 2026-12-11

หน้าจอ cockpit ใหม่ทั้งชุด (HTML) มืด/สว่าง · ออฟฟิศ 3D · ถอด Graft และตัวเขียนลง Obsidian vault · แก้ issue #1080 #1081 #1082 #1083 (บางส่วน) #1084 #1085 #1086 #1087 #1088 #1090 #1091 #1092 #1093 · เตรียมการในชื่อ 2.2.72 ซึ่งไม่ได้ปล่อย

### UI ใหม่

- **หน้าต่างหลัก, Settings, กล่องข้อความ/dialog และ Backlog วาดด้วย HTML** — rail โปรเจค, แถบ pane, หัว pane, ช่องพิมพ์ถึง Lead, แผง Tasks (Backlog / Git / Logs), แถบล่าง, ป๊อปอัปโควตา และค้นหา (Ctrl+K) · ตัว terminal ยังเป็นตัวเดิม และการกดทุกปุ่มเรียก handler เดิม
- โหลดหน้าไม่สำเร็จ, renderer ตาย หรือหน้าไม่ตอบ → กลับไปใช้หน้าจอ Qt เดิมเอง · ปิดเองได้ด้วย `TAKKUB_WEB_CHROME=0` (หน้าต่างหลัก), `TAKKUB_WEB_SETTINGS=0` (Settings), `TAKKUB_WEB_DIALOGS=0` (dialog + Backlog)
- **หน้าตา cockpit ใหม่** (`cockpit_theme`) — พื้นหลังโทนกลางไม่อมฟ้า (โหมดมืด = ดำกลาง, โหมดสว่าง = ขาว/เทากลาง), สีเน้นจากม่วงคราม → ขาวดำ (ปุ่มหลักขาวบนพื้นมืด / ดำบนพื้นสว่าง), มุมโค้งขึ้น (10/14/18), ปุ่มและช่องเลือกเป็นทรงมน, เมนูซ้ายเป็นแถวมนไม่เต็มขอบ, scrollbar บางลง · badge ที่เขียน `border-radius: 999px` ไว้เดิม Qt วาดเป็นมุมเหลี่ยม แก้เป็นรัศมีจริงทุกจุด
- ข้อจำกัด: ยังไม่ได้ทดสอบบน macOS · ข้อความบนหน้าจอเป็นภาษาไทย (ยังไม่มีให้เลือกภาษา)

### ออฟฟิศ 3D

- สลับมุมมองต่อโปรเจคได้ 3 แบบ: ข้อความ · 3D · ย่อ (terminal พร้อมออฟฟิศกรอบเล็ก) — ปุ่มบนแถบ pane หรือ Ctrl+Shift+O · จำค่าแยกตามเครื่องที่ติดตั้ง (dev / prod ไม่ใช้ค่าร่วมกัน)
- ตัวละครแทนแต่ละตำแหน่ง แสดงงานจริง: กำลังทำ / ล้มเหลว / รอคำตอบ, ชื่องานบนจอโต๊ะ, ไวท์บอร์ดจาก Backlog, โควตา, % context
- ปุ่มควบคุม: WASD หรือลูกศร = เดิน · Space = ตี · E = คุยกับ pane ใกล้ๆ (ส่งทางเดียวกับ `takkub send`) · V = มุมมองบุคคลที่หนึ่ง · Esc = ออก
- มุมมองตึก (สลับโปรเจค), แต่งตัว/ชื่อเล่น, สัตว์เลี้ยง, ปิงปอง, ถ่ายภาพหมู่, เสียงบรรยากาศ (ปิดเป็นค่าเริ่มต้น)

### แก้บั๊ก

- **หน้าจอค้างตอนปิด/restart cockpit (เจอ 9.5 วิ ตอนเครื่อง CPU 95%)** — การ kill process tree ของ pane, tunnel ของ remote และ Chrome ของ cockpit ไม่รันบน thread หลักแล้ว · ตอนปิดแอป kill ทุก pane พร้อมกันแล้วรอรวมครั้งเดียวไม่เกิน 5 วิ (เดิม kill ทีละ pane ต่อกัน) · ลดงานบน thread หลักตอนเปิดหลาย pane: ไม่อ่านไฟล์ hook ของ plugin ซ้ำเมื่อไฟล์ไม่เปลี่ยน, ตรวจข้อความค้างในช่องพิมพ์โดยวาดใหม่เฉพาะแถวที่มีตัวอักษรจาง · codex ที่เราสั่งปิดเอง หรือจบ exit 0 หลังรายงาน done ไม่ถูกบันทึกเป็น `codex_early_crash` อีก · ยังไม่ได้ทดสอบบน macOS จริง
- **pane codex ตายทันทีตอน spawn เมื่อ path โปรเจคมีจุด (#1092 #1090)** — codex 0.177 แยก key ของ `-c` ที่ทุกจุดแม้อยู่ในเครื่องหมายคำพูด · ย้าย path ไปอยู่ใน value (`-c projects={ ... }` ครั้งเดียว) · แบบเดิมไม่เคยทำให้ trust มีผลจริงบน codex 0.156.1/0.173.0/0.177.0 · path ที่มี `'` ยังข้ามเหมือนเดิม
- **หน้าจอค้างตอน spawn pane เพราะ sync project memory (#1091, เจอ 11.7 วิ)** — การคัดลอกย้ายไปทำเบื้องหลัง, spawn รอไม่เกิน 0.5 วิ · ถ้ายังคัดลอกครั้งแรกไม่เสร็จ pane จะได้ path MEMORY.md ของ claude เดิมไปก่อน · ไฟล์ถูกคัดลอกแบบ atomic (เขียนไฟล์พักแล้ว rename)
- **#1093** `takkub qa-gate` ขึ้น `GATE: PASS` ทั้งที่ step test แดง — ตั้ง `bail=false` ไว้ (env / `.npmrc` / `pnpm-workspace.yaml`) แล้ว `pnpm run` คืน exit 0 แม้สคริปต์ล้ม → qa-gate, `takkub verify` และ smoke gate บังคับ bail เปิดตอนรัน step · ข้อจำกัด: `bail: false` ใน `pnpm-workspace.yaml` ร่วมกับสคริปต์ที่เรียก `pnpm run` ซ้อนอีกชั้นโดยไม่มี `-r` ยังหลุดได้ → ถ้าโปรเจคตั้ง `bail: false` (`pnpm-workspace.yaml` / `.npmrc`) จะมีคำเตือนในบรรทัดสรุป และ log ที่มี `ERR_PNPM_RECURSIVE_FAIL` / `ELIFECYCLE` / `Tests: N failed` นับเป็น FAIL แม้ exit 0 (log ไม่มีลายเซ็นเหล่านี้ = มีแค่คำเตือน)
- **#1085** หน้าจอค้าง 14.7 วิ เพราะอ่านไฟล์ตั้งค่า auto-resume บน thread หลัก → อ่านผ่าน cache และอุ่น cache ตอนเปิดโปรแกรม · แก้ด้วย: การตั้งค่าแบบรายโปรเจคเรียกฟังก์ชันที่ไม่มีจริง (`save_projects`) จึงไม่ถูกบันทึก
- **#1083** failover และงานในคิวไม่เลือก provider ที่พิสูจน์ได้ว่ายังไม่ login (claude/codex/gemini) หรือเพิ่งขึ้นหน้า login (opencode/cursor ตรวจก่อนเปิดไม่ได้) · task id / backlog / worktree ตามงานไปยัง pane ที่เปิดใหม่ · เพิ่ม event `pane_exit_diagnostic` ใน events.log · ยังไม่รู้สาเหตุที่ pane exit 1 ตอนส่งงานในคิว — issue ยังเปิดอยู่
- macOS: อ่าน Keychain ไม่ได้ (ล็อก / ถูกปฏิเสธ / หมดเวลา) ไม่ถูกตีว่า "ยังไม่ login" อีก — gemini และ claude ถือว่าไม่ได้ login เฉพาะเมื่อ `security` ยืนยันว่าไม่มีรายการ (exit 44) กรณีอื่นเป็น "ไม่ทราบสถานะ" และยังอยู่ใน failover (#1083)
- นโยบายโควตา (`park`) และ park-fallback ไม่ตกกลับเป็นค่าเริ่มต้นบน thread หลักเมื่อ cache ล้นหรืออ่านไฟล์ซ้ำไม่สำเร็จ — ใช้ค่าล่าสุดที่อ่านได้ จนกว่าไฟล์จะถูกลบ (#1085)
- **#1092** pane ที่ตายแล้วมีบรรทัด error บนจอ แจ้ง Lead ด้วยข้อความ error นั้น แทน "process ตายกลางงาน"
- **#1080** โน้ตที่ขึ้นต้น `STATUS: PASS` (เช่น "PASS พร้อมข้อสังเกต") แต่ส่งมาด้วย `--fail` ถูกนับเป็น FAILED และกินรอบ fix-loop → ตอนนี้นับเป็นผ่าน ข้อสังเกตอยู่ในโน้ตตามเดิม ("PASS → FAIL", "PASS บางส่วน ไม่ผ่าน…" ยังเป็น FAILED)
- **#1081** `takkub doctor` เตือนให้ติดตั้ง ripgrep ทั้งที่ rtk 1.3.0 ทำงานได้เงียบๆ โดยไม่มี rg (ตรวจกับตัวจริงแล้ว) → เตือนเฉพาะ rtk รุ่นก่อน 1.3.0 · ส่วน `rtk <cmd> | head` exit 101 เป็นบั๊กของ rtk เอง cockpit แก้ไม่ได้
- **#1082** pane หลัก (`frontend`) ปิดงานไม่ได้เพราะ check ที่ pane พี่น้อง (`frontend#2`) ผ่านไปแล้วบน plan เดียวกัน → รายงานเป็น `pending` + `limitation` ได้
- **#1084** `takkub done` รัน `git diff`/`git status` บน thread หลักเพื่อเก็บสถิติอย่างเดียว (ค้าง 12 วิบน repo ใหญ่) → ย้ายไปทำเบื้องหลัง
- **#1086** failover ไปลง Cursor ที่ยังไม่ login แล้วค้างที่ "Press any key to log in" → ระบบรู้จักหน้านี้แล้วย้ายงานต่อ
- **#1087** `takkub task impact` คืน revision ว่างเมื่อโฟลเดอร์แม่มี repo ย่อยที่ยังไม่มี commit → นับไฟล์ของ repo นั้นแทน (แก้ไฟล์แล้ว revision ยังขยับ)
- **#1088** `takkub spawn-service -- pwsh -File x.ps1` บน Windows แจ้ง started แต่สคริปต์ไม่รัน — process ถูกเปิดแบบไม่มี console เลย PowerShell จึงจบทันที → เปิดด้วย console ซ่อนของตัวเอง (ทำซ้ำอาการและยืนยันหลังแก้บนเครื่องจริง)
- หน้า Settings แบบ Qt บนเครื่องที่ติดตั้งจาก npm ไม่มีไอคอนเมนูซ้าย — `static/icons/nav/*.svg` ไม่ได้ถูกแพ็กไปด้วย

### ถอดออก (Graft, Obsidian)

- **Graft (code graph) ถูกถอดทั้งหมด** — วัดจากการใช้งานจริง 30 วัน: เรียกเครื่องมือ 25 ครั้งจาก 15 session (จาก ~2,400) และเพดานที่ประหยัดได้ ≈ 0.5% ของ token จึงไม่คุ้มค่าดูแล · ลบ chip 🧠 บนแถบสถานะ, ตัวสร้างกราฟอัตโนมัติ, MCP `graft`, แถว Graft ใน Settings → Knowledge, ข้อตรวจใน doctor · เครื่องที่เคยเปิดใช้: ตอนเปิดโปรแกรมครั้งแรกระบบลบรายการ MCP และสิทธิ์ของ role ให้เอง (สำรองไว้ใน `backups/`) · โฟลเดอร์กราฟเก่า `graft-graphs/` `graft-staging/` ไม่ถูกลบเอง — ดูขนาดด้วย `takkub disk` แล้วลบด้วย `takkub prune --category graft-graphs` · รายละเอียดการวัด: `docs/audit/2026-12-09-graft-removal.md`
- **ตัวเขียน/อ่าน Obsidian vault ถูกถอด** — โค้ดหา vault ที่ `~/second-brain` ซึ่งไม่มีอยู่ (vault จริงอยู่ที่อื่น) จึงไม่ได้เขียนอะไรลง vault ตั้งแต่ 2026-08-18 และ agent อ่าน vault 11 ครั้งใน 30 วัน
  - ถอด: สำเนา session log ลง vault, `hot.md` ทุก 60 วิ, resume brief ตอนปิดโปรแกรม, daily digest, หน้าโปรเจค/MOC, `takkub doctor --obsidian`, แถว Obsidian ใน Settings → Knowledge, `docs/lead/vault.md`
  - **ยังอยู่เหมือนเดิม:** session log ใน `runtime/sessions/`, knowledge base ใน `runtime/knowledge/<project>.md`, Brain
  - โฟลเดอร์ vault ที่มีอยู่ไม่ถูกแตะหรือลบ · ตัวแปร `TAKKUB_VAULT_DIR` ไม่มีผลแล้ว
- ลบรูป `static/sprites/` ที่ไม่มีโค้ดใช้

### ความปลอดภัย

- `filelock` 4.2.1 → 4.3.2 (ปิด Dependabot 30 รายการ; ใช้เฉพาะตอนพัฒนาผ่าน pre-commit) — เลือก 4.3.2 ที่ออกมา 12 วัน ไม่ใช้ 4.4.1 ที่เพิ่งออกวันเดียวกัน

### อื่น ๆ

- **`takkub ma` จาก dev อ่าน log ของ cockpit ตัวติดตั้งด้วย** (อ่านอย่างเดียว) — เดิมอ่านแค่ log ของตัวเอง: 2026-12-09 dev เห็น UI ค้าง 2 ครั้ง ขณะที่ตัวติดตั้งมี 300 ครั้งใน 2.6 ชม.
- คำสั่งบอก qa/reviewer ชัดขึ้น: **ผ่านแต่มีข้อสังเกต = `takkub done` ปกติ** ไม่ใช้ `--fail`

## [v2.2.71] - 2026-12-03

เทสหน้าจอแบบผู้ใช้จริงเป็นกติกาของทุกโปรเจค · หน้าต่างเบราว์เซอร์ของ pane ไม่ค้างบนจออีก · รายงาน FAIL ไม่ถูกตีเป็น "ขาด credential"

### Added (เพิ่ม)

- **skill `real-user-ux-qa` ติดมากับ cockpit ทุกโปรเจค** — กติกาเทสหน้าจอแบบผู้ใช้: เดินงานจากหน้าแรกโดยใช้แค่สิ่งที่เห็นบนจอก่อนอ่านโค้ด, เลือก persona (มือใหม่ / คนรีบ / มือถือ 390px / คีย์บอร์ดอย่างเดียว / คนกรอกผิด), ทุก finding ต้องมีขั้นตอนทำซ้ำ ผลที่คาดกับผลที่เห็น ประเภท ระดับ ความมั่นใจ และ path หลักฐาน, ทำซ้ำได้ 2 ครั้งจึงนับว่ายืนยัน, ห้ามแต่งความรู้สึกผู้ใช้และต้องบอกว่าเป็น AI จำลอง, เทสเฉพาะ local/staging · cockpit คัดลอกลง global skill store เอง (`GLOBAL_SHIPPED_SKILLS`) จึงขึ้นในรายการ skill ของทุก pane ทุก provider · ปิดรายโปรเจคได้ด้วย `skills_exclude`
- **แนบกติกานี้เข้าใบงานเอง** (`real_user_test.py`) — `assign` ที่เป็นงานเทสหน้าจอหรือ flow จะได้บล็อก `━━ REAL-USER TEST ━━` ต่อท้ายโดยไม่ต้องสั่ง · qa / critic / tester: ทุกงานเทสหน้าจอหรืองาน browser · frontend / mobile / designer: เฉพาะเมื่อการเทสคืองาน (ไม่แนบให้งาน implement ที่แค่ screenshot ยืนยันตอนจบ) · role ที่ไม่มีเบราว์เซอร์ไม่ถูกแนบ · ข้ามได้ด้วย `[no-real-user-test]` ในใบงาน
- **`takkub e2e "<หน้า/flow ที่จะเทส>" [--url U] [--persona P]`** — ทางสั่งตรง = `assign --role reviewer --mode e2e` พร้อมใบงานเทสแบบผู้ใช้จริง รับ option เดียวกับ assign · preset "ทำเอง"/"คู่" (ไม่มี pane เทส) คืนใบงานให้ Lead เทสเอง
- ไฟล์บทบาท qa / critic / frontend / mobile ชี้ไปที่ skill นี้

### Fixed (แก้)

- **#1079 หน้าต่าง Chrome ของ pane ค้างบนจอผู้ใช้** — ต้นเหตุคือ Playwright MCP และ chrome-devtools MCP ที่ cockpit เปิดให้ pane ไม่ได้ใส่ `--headless` จึงเปิดหน้าต่างจริง (agent-browser เป็น headless อยู่แล้ว) · ตอนนี้ทั้งสองตัวรัน headless เป็นค่าเริ่มต้นทุก provider · ต้องการเห็นหน้าต่าง หรือต้อง login ด้วยมือใน profile ของ cockpit → เปิด cockpit ด้วย `TAKKUB_BROWSER_HEADED=1`
  - **session ที่ pane ตั้งชื่อเองไม่ถูกปิด:** pane ใช้ `agent-browser --session adm/cust/…` สำหรับหลายบัญชี แต่ cockpit ปิดเฉพาะ session ชื่อของ pane ตอนจบงาน · ตอนนี้แต่ละ pane มี namespace ของตัวเอง และจบงานปิดทุก session ใน namespace นั้น (`close --all`) · ผลพลอยได้: สอง pane ที่ตั้งชื่อ session ซ้ำกันไม่ใช้เบราว์เซอร์ร่วมกันอีก
  - session ที่ไม่ถูกใช้ปิดเองใน 5 นาที (เดิม 10)
  - กติกาในไฟล์บทบาทและ AGENTS.md ของ provider อื่น: จบ flow ไหนปิดเบราว์เซอร์ของ flow นั้นทันที, หนึ่ง session ต่อ flow, `--session` เพิ่มเฉพาะเมื่อต้อง login สองบัญชีพร้อมกัน, Playwright MCP อยู่แท็บเดียวและ `browser_close` เมื่อจบ flow
  - ยังไม่ได้ทำ: เพดานจำนวน session ต่อ pane และการเตือนเมื่อเกิน · macOS ยังไม่ได้วัดจริง (ใช้ flag เดียวกัน)
- **#1078 รายงาน FAIL ของ qa ถูกส่งเป็น `[qa BLOCKED]` "ขาด credential" และส่งซ้ำ 2 ครั้ง** — สามจุด:
  - ตัวจับ blocker ภาษาไทยจับ `รอ` ในคำว่า "ตัวก**รอ**ง … สิทธิ์" และ `ขอ` ใน "**ขอ**ง token" · ตอนนี้ต้องเป็นคำนั้นจริง (ไม่ใช่ส่วนของ กรอง/รอง/รอบ/รอย/ของ/ขอบ) และรายงานที่มี `verdict 2/5` ขึ้นไปถือว่างานรันแล้ว ไม่ใช่ blocker
  - notice `[role BLOCKED]` ไม่ถูกนับว่าส่งถึง Lead แล้ว จึงถูกส่งซ้ำหลัง 120 วิ
  - โน้ตบรรทัดเดียวที่คั่นด้วย `·` และไม่มี `:` หลังหัวข้อ (`· EVIDENCE report <path>`) ถูกติดป้าย "missing EVIDENCE"

## [v2.2.70] - 2026-12-02

agent-browser เป็นเครื่องมือคลิกเทสตัวที่สอง ใช้คู่กับ Playwright MCP

### Added (เพิ่ม)

- **agent-browser สำหรับงานคลิกเทส** — CLI ของ vercel-labs ที่ขับ Chrome ผ่าน CDP · วัดเทียบกับ Playwright MCP 0.0.75 บนหน้าทดสอบเดียวกัน 19 ขั้น (Windows, headless, 3 รอบ): คลิกถูกเป้า 8/8 เท่ากัน, เวลา 3.7–4.9 วิ เทียบ 10.6–11.3 วิ, ข้อความที่คืน 49,989 เทียบ 92,795 ตัวอักษร · รันขนาน 4 ชุดเวลาใกล้กัน (13.6–18.1 เทียบ 14.6 วิ) · ยังไม่ได้วัดบน macOS และยังไม่ได้ให้ agent จริงขับ
  - **cockpit ติดตั้งให้เอง:** ตอนบูตลง agent-browser 0.45.0 (pin เวอร์ชัน) ไว้ที่ `runtime/agent-browser/<version>` ใน background · ต้องมี `npm` ใน PATH · ใช้ Chrome ที่มีในเครื่อง ไม่โหลดเบราว์เซอร์เพิ่ม
  - **ใครได้ใช้:** qa, critic, designer, frontend, mobile และ Lead ได้ `agent-browser` ใน PATH พร้อม `TAKKUB_AGENT_BROWSER=1` · role อื่นถูก pane guard ปฏิเสธแบบเดียวกับ `npx playwright` (guard เป็น hook ของ claude — provider อื่นมีแต่ข้อความกติกา เหมือน guard ข้ออื่น)
  - **ไม่ชนกัน:** แต่ละ pane/shard มี session และเบราว์เซอร์ของตัวเอง · cockpit แต่ละตัว (dev/prod) แยก namespace · session ถูกปิดเมื่อ pane รายงานงานจบ และ daemon ปิดเองเมื่อว่าง 10 นาที
  - **เงื่อนไขเลือกเครื่องมือ:** ใช้ agent-browser เป็นหลัก · ใช้ Playwright MCP เมื่อ (1) ตัวแปรไม่มีหรือคำสั่งพัง 2 ครั้ง (2) ต้องรันสคริปต์ Playwright หลายขั้นในคำสั่งเดียวหรือสอง browser context (3) ต้องคง login ใน browser profile ของ cockpit (4) ต้องใช้ Firefox/WebKit (5) agent-browser บอกว่าสำเร็จแต่หน้าไม่เปลี่ยน · ห้ามใช้สองตัวใน flow เดียว · ข้อความเดียวกันอยู่ใน role file ทั้ง 5 และ AGENTS.md ของ provider ที่ไม่ใช่ claude · ฉบับเต็ม `docs/lead/browser-tools.md`
  - **เมื่อไม่พร้อม:** ไม่มี npm, ไม่มี Chrome หรือติดตั้งไม่สำเร็จ → ตัวแปรไม่ถูกตั้ง pane ใช้ Playwright MCP ตามเดิม · ผลการติดตั้งอยู่ใน event `agent_browser_init` · ปิดทั้งระบบด้วย `TAKKUB_AGENT_BROWSER=0` ตอนเปิด cockpit
  - **ข้อควรรู้:** 0.45.0 ออกเมื่อ 2026-11-25 (7 วัน) เจ้าของรับความเสี่ยงเรื่องอายุรุ่นแล้ว · ยังไม่มีปุ่มใน Settings และยังไม่มีบรรทัดตรวจใน `takkub doctor`

## [v2.2.69] - 2026-12-01

UI ค้างเมื่อ pane ทำงาน (3 ต้นเหตุ) + Graft ที่ติดมากับ override เก่าถูกปิดจริง + prompt ของ Lead ไม่ซ้ำ 3 ก้อน

### Fixed (แก้ไข)

- **UI ค้างเมื่อมี pane ทำงาน** — เครื่องจริง 24 ชม. ค้าง 395 ครั้ง รวม 555 วินาที · ดูจาก process จริงด้วย py-spy แล้วแก้ 3 จุด:
  - **Qt thread รอคิวนานหลังแตะไฟล์ทุกครั้ง:** ทุกครั้งที่อ่าน/stat ไฟล์ Qt thread ต้องรอ thread อื่นปล่อยคิวก่อนทำงานต่อ และบน Windows การรอถูกปัดขึ้นเป็นรอบ timer 15.6 ms — ตั้ง timer ของ process เป็น 1 ms และช่วงสลับ thread 1 ms · วัด (thread อื่น 3 ตัวทำงานตลอด, งาน 40 ครั้งบน thread หลัก): 1,997 ms → 189 ms, CPU เท่าเดิม · ไม่ใช้ค่าต่ำกว่า 1 ms เพราะวัดแล้ว CPU พุ่ง 2–3.7 เท่า · ปิดได้ด้วย `TAKKUB_GIL_HANDOFF=0` · macOS ตั้งเฉพาะช่วงสลับ thread
  - **render จอ pane ทั้งจอทุกครั้งที่มี output:** ทุก batch ของ output วนทุกช่องของจอด้วย Python (ตัวที่ถือคิวบ่อยสุดในตัวอย่างจาก process จริง) — ตอนนี้ render เฉพาะบรรทัดที่เปลี่ยน และ render ทั้งจอซ้ำทุก 64 batch เป็นตัวกันพลาด · วัดบน session จริงขนาด 180×50: 1.72 → 0.12 ms ต่อ batch · เทสสุ่มลำดับ output 12 ชุด × 400 ขั้น ผลตรงกับ render ทั้งจอทุกขั้น
  - **Qt thread stat ไฟล์ตั้งค่าซ้ำเองทุกไม่กี่วินาที** (35 ครั้ง, 41 วินาทีใน 24 ชม.): ตอนนี้ใช้ค่าที่อ่านไว้แล้ว และให้ thread เบื้องหลังเช็คไฟล์แทน · สิ่งที่ process นี้เขียนเองยังอ่านใหม่ทันที และเส้นทาง spawn ยังอ่านไฟล์จริงเสมอ · การแก้จาก process อื่นจะเห็นช้าลงหนึ่งรอบการอ่าน
  - รวมกับ 2.2.68 (บันทึก session, skill ของ plugin) และการปิด Graft ด้านล่าง · **ยังไม่ได้ยืนยันบนเครื่องจริง** — ตัวชี้วัดคือจำนวน `main_thread_stall` ต่อชั่วโมงใน log หลังอัปเดต (ก่อนแก้: 6–115 ครั้ง/ชม.) · จุดอ่านไฟล์อื่นบน Qt thread (วัด usage, เช็ค pane ค้าง, อ่าน skill store) ยังอยู่ ได้ประโยชน์จากข้อแรกเท่านั้น

- **Graft ยังเปิดอยู่หลัง 2.2.67 ในเครื่องที่เคยปรับ MCP ของ role (#1077):** การ allow/deny ครั้งแรกของ role คัดลอกค่าเริ่มต้นตอนนั้น (ซึ่งมี graft) ลงไฟล์ override — เครื่องจริงจึงยังเปิด frontend พร้อม graft และยัง build graph ทุกโปรเจค · ตอนนี้ override รุ่นเก่า (version 1) ไม่นับ graft · สิทธิ์ที่ให้หลังจากนี้ด้วย `takkub mcp allow --role <role> graft` ถูกบันทึกเป็น version 2 และคงอยู่ · ไฟล์ override ไม่ถูกแก้จนกว่าจะมีการ allow/deny ครั้งถัดไป · ใครที่ตั้งใจเปิด graft ไว้ก่อนหน้านี้ต้องสั่ง allow อีกครั้ง

### Changed (เปลี่ยน)

- **prompt ของ Lead (claude) ไม่ซ้ำ 3 ก้อน** — พบจาก Lead บนเครื่องจริงที่เริ่มที่ 83–90k token:
  - `CLAUDE.md` ของโปรเจคเองไม่ถูกฝังซ้ำ (Claude Code โหลดจาก cwd ให้อยู่แล้ว) — ซ้ำอยู่ 2,651 ถึง ~6,200 token ต่อ Lead · ไฟล์ยังอยู่ใน revision ของ policy การแก้ไฟล์จึงยังนับเป็น policy เปลี่ยน · provider อื่นที่ไม่โหลด `CLAUDE.md` เองยังได้รับเหมือนเดิม
  - หัวข้อ "กฎสำหรับคนพัฒนาตัว cockpit (repo นี้เท่านั้น)" ไม่ถูกส่งให้ Lead ของโปรเจคอื่น (1,147 token)
  - รายการ skill ที่เรียนรู้สำหรับ claude เหลือชื่อแยกหมวด เพราะคำอธิบายเต็มอยู่ในรายการ skill ของ Claude Code อยู่แล้ว (เช็คบนเครื่องจริง: 43 จาก 43 ตัว) — 2,873 → ~790 token ทั้ง Lead และ pane · provider อื่นได้รายการเต็มเหมือนเดิม
  - วัดด้วยคำขอจริง (โปรเจคที่ไม่มี skill ที่เรียนรู้): คำขอแรกของ Lead 69,228 → 64,044 token
  - ที่ยังไม่ได้ลด: ชุดกฎของ Lead เอง (~26k token) และตัว Claude Code (~28k) Lead จึงยังเริ่มราว 75–82k

## [v2.2.68] - 2026-12-01

UI ค้างที่เกิดซ้ำ 2 จุดบน main thread (พบจาก `takkub ma`)

### Fixed (แก้ไข)

- **UI ค้างตอนบันทึก session ทุก 60 วินาที:** การเขียน `last-session.json` ทำบน main thread — เมื่อดิสก์ไม่ว่างค้าง 0.9–9.8 วินาที (5 ครั้งใน 30 วัน) · ตอนนี้เก็บสถานะบน main thread แล้วเขียนไฟล์บน thread เบื้องหลัง · การเขียนตอนปิด/restart ยังรอจนเสร็จเหมือนเดิม และการเขียนเบื้องหลังที่ช้าจะไม่ทับของที่ใหม่กว่า
- **UI ค้างตอนอ่าน skill ของ plugin:** ทุก 5 นาที cache หมดอายุแล้วเปิดอ่าน `SKILL.md` ของ plugin ทุกไฟล์ใหม่บน main thread (0.8–2.8 วินาที, 9 ครั้งใน 30 วัน) · ตอนนี้เช็คแค่วันแก้ไข/ขนาดไฟล์ ถ้าไม่เปลี่ยนใช้ค่าเดิม — วัดกับ plugin จริง 788 ไฟล์: 330 ms → 46 ms · การอ่านครั้งแรกหลังเปิดโปรแกรมยังต้องอ่านไฟล์จริง

## [v2.2.67] - 2026-12-01

Graft ปิดเป็นค่าเริ่มต้น (#1077) + เทส flaky จาก thread วัด usage ที่ค้าง

### Changed (เปลี่ยน)

- **`graft` ปิดสำหรับทุก role เป็นค่าเริ่มต้น (#1077):** 30 วันถูกเรียก 25 ครั้งใน 15 จาก 1,810 session ของ Claude ที่อ่านโค้ด และ 0 ครั้งใน 274 session ของ codex ขณะที่ทุก pane จ่าย process ของ MCP server, prompt ~1,200 token ต่อ turn (วัดจริง: ตัว server +500, ข้อความกำกับ +714 — backend 36,534→35,820), การ build graph ของทุกโปรเจค และการติดตั้ง CLI อัตโนมัติ · ตอนนี้ไม่มี role ไหนได้ graft และ build/sync/ติดตั้ง ไม่ทำงานจนกว่าจะเปิดให้ role ใด role หนึ่ง: `takkub mcp allow --role <role> graft` · graph ที่ build ไว้แล้วไม่ถูกลบ (`takkub prune` คืนพื้นที่ได้) · มีผลหลัง restart cockpit (ไฟล์ MCP ต่อ role ถูกสร้างใหม่ตอนบูต) · ทุก provider (claude/codex ใช้ policy เดียวกัน; agy/opencode/cursor ไม่เคยได้ graft ผ่านทางนี้) · ข้อจำกัด: ตัดสินจากการใช้งานและต้นทุน ไม่ได้ทดสอบเทียบคุณภาพคำตอบกับ Grep/Read

### Fixed (แก้ไข)

- **ลบ/เพิ่มบัญชีแล้วรายการยังแสดงค่าเก่าเป็นบางครั้ง:** การอ่านไฟล์ตั้งค่าเบื้องหลังที่เริ่มก่อนการบันทึก เอาเนื้อหาเก่ากลับเข้า cache หลังจากที่การบันทึกล้าง cache ไปแล้ว ผู้อ่านคนถัดไปจึงได้ค่าเก่า (เช่น บัญชีที่ลบแล้วยังอยู่ใน dropdown ของ Settings) · ตอนนี้การอ่านที่เริ่มก่อนการล้าง cache จะไม่เขียนผลกลับ · ครอบทุกไฟล์ที่อ่านผ่าน cache นี้ (ทะเบียนบัญชี, โปรไฟล์ต่อโปรเจค ฯลฯ) · พบจากเทสที่ล้มบน CI ubuntu
- **เทสล้มสุ่มบน CI จาก thread วัด usage ที่ค้าง:** `provider_usage.get_store()` เปิด thread วนวัด usage ครั้งแรกที่ถูกเรียกและไม่มีใครหยุด — ในชุดเทส thread นี้อยู่ต่อจนจบ session แล้วไปวิ่งผ่านของที่เทสอื่น patch ไว้ · ตอนนี้ชุดเทสหยุด thread หลังจบแต่ละเทส และการเขียน usage ledger ไม่ throw เมื่อ fetcher คืนค่าว่าง (ออกไปใน 2.2.66 แล้ว)

### Docs

- **รายการ skill ต่อ pane (7.7k token): วัดแล้ว ไม่เปลี่ยน** — ตัวแปรจำกัดขนาดของ Claude Code ตัดคำอธิบายของ skill ท้ายรายการทิ้งทั้งก้อน, กฎ deny ซ่อน skill ในตัว 15 ตัวไม่ได้, คำอธิบาย skill ที่เรียนรู้สั้นอยู่แล้ว — `docs/audit/2026-12-01-token-audit-1074-1077.md`

## [v2.2.66] - 2026-12-01

prompt ที่ cockpit ต่อท้ายให้ทุก pane สั้นลง 43–53% — กฎครบทุกข้อ

### Changed (เปลี่ยน)

- **prompt ของ pane สั้นลง (ทุกโปรเจค ทุก role):** ย่อ 7 ก้อนที่ถูกต่อท้ายตอน spawn (กฎไฟล์ใหญ่/รูปภาพ, "File has been modified", graft, dev server, shell ไม่รอ y/N, วินัย token, ตัวชี้ memory โปรเจค) และส่วนที่ใช้ร่วมกันในไฟล์ role ทั้ง 16 ไฟล์ — ตัดเรื่องเล่าเหตุการณ์และรายการคำสั่งที่ `docs/roles/common.md` มีอยู่แล้ว และเปลี่ยนข้อความไทยเป็นอังกฤษกระชับ (วัดได้ว่าไทยกิน token ~1.4 เท่า) · ภาษาที่ pane ตอบไม่เปลี่ยน · วัดด้วยคำขอจริง: backend 7,314→4,181 token, frontend 8,062→4,506, designer 11,107→5,261 = ลด ~3,100–3,600 token ทุก turn ของ pane (~5% ของ prompt เริ่ม session) · กฎไฟล์ใหญ่ใช้ร่วมกับ Lead จึงลดให้ Lead ด้วย · ทดสอบกับ session จริงที่ใช้ prompt ใหม่: ไฟล์ 356KB ถูกเช็คขนาด→Grep→อ่าน 40 บรรทัด และตอบตามกฎครบ 9 สถานการณ์ (git commit/push, kill ตามชื่อ, netsh, `pip install -e`, `git restore`, เทสงาน UI, วน retry เขียนไฟล์, คำสั่งในผลลัพธ์ tool, graft "no callers") · ข้อจำกัด: ทดสอบแบบ one-shot ไม่ใช่ pane ใน cockpit ที่รันอยู่ และไม่ได้รัน provider อื่นนอกจาก Claude

### Docs

- **prompt เริ่ม session 68k token ประกอบด้วยอะไร:** ตัว Claude Code 28k (42%), prompt role ของ cockpit ~13.6k (20%), `CLAUDE.md` ของโปรเจค, รายการ skill 107 ตัว 7.7k (11%) · MCP เพิ่มแค่ 500–1,400 token (schema ถูก defer) — `docs/audit/2026-12-01-token-audit-1074-1077.md`

## [v2.2.65] - 2026-12-01

ใบงานยาวได้ memory ที่เกี่ยวกับงานจริง แทน record ยักษ์ตัวเดิมทุกครั้ง (#1074)

### Fixed (แก้ไข)

- **ใบงานยาวได้ memory ผิดตัว (#1074):** กับ task ที่ยาวเกิน 40 คำ (ใบงานจริงเกือบทุกใบ) การจัดอันดับกลายเป็นการแข่งความยาว — record ยักษ์ 2–3 พัน token ตัวเดิมถูกฉีดเข้าเกือบทุกใบงาน (ตัวเดียวกัน 109 จาก 150 ใบ, ~5,000 จาก budget 6,000 token) และ record สั้นที่พูดเรื่องเดียวกับงานไม่เคยติด · ตอนนี้ task ยาววัดว่า "record นี้พูดเรื่องที่งานพูดถึงมากแค่ไหน" โดยถ่วงน้ำหนักคำที่หายาก · วัดบนสำเนา store จริง 2 โปรเจค: memory ต่อใบงาน 5,043→379 และ 4,836→102 token, record ที่ใบงานพูดถึงถูกหาเจอ 1/81→59/81 และ 0/90→83/90, ความเร็วเท่าเดิม · query สั้น (≤40 คำ) ไม่เปลี่ยน · ข้อจำกัด: ใบงานจริงส่วนใหญ่ตอนนี้ไม่ได้ memory เลย (ไม่มี record ที่ตรงพอ) และ recall บนใบงานจริงยังไม่มีชุดคำตอบให้วัด — `docs/audit/2026-12-01-token-audit-1074-1077.md`

### Docs

- **ผลวัด token 30 วัน (#1075 #1076 #1077):** session เกิน 150 turn กิน 47% ของ token (ไม่ใช่ 98%); prompt ตอนเริ่ม session 68k token ที่อ่านซ้ำทุก turn กิน 35% · Bash เป็น 57% ของผลลัพธ์ tool แต่เกือบครึ่งคือ `sed`/`cat`/`grep` อ่านไฟล์ ไม่มีผลลัพธ์ใหญ่ให้ย่อ · Graft ถูกเปิดให้ pane แต่ถูกเรียก 25 ครั้ง — ไม่มีการเปลี่ยนพฤติกรรมจากสามข้อนี้

## [v2.2.64] - 2026-12-01

ปุ่มฟังข้อความบนมือถือ + ใบงานยาวได้ context ทันเวลา + `task impact` บอกเหตุผลเมื่ออ่าน revision ไม่ได้ (#1071)

### Added (เพิ่ม)

- **Remote (มือถือ): ปุ่ม "🔊 ฟัง" ใต้ข้อความของ Lead** — อ่านออกเสียงด้วยเสียงอ่านของ browser เอง (`speechSynthesis`): ฟรี ทำงานในเครื่อง ไม่ส่งข้อความออกไปไหน · อ่านเฉพาะเนื้อความ ข้าม code block/ตาราง และแทน URL/พาธไฟล์ด้วยคำสั้นๆ · กดซ้ำเพื่อหยุด กดข้อความอื่นเพื่อสลับ · browser ที่ไม่มีเสียงอ่านจะไม่แสดงปุ่ม · ทุก provider (ปุ่มอยู่ที่ข้อความ ไม่ขึ้นกับ provider)

### Fixed (แก้ไข)

- **ใบงานยาวยังเริ่มโดยไม่มี context (#1072, ต่อจาก #1069):** หลัง 2.2.63 ยัง timeout ~25% ของ assign และกระจุกที่โปรเจคที่ store ใหญ่ — สาเหตุไม่ใช่ index เย็น แต่การให้คะแนน BM25 เดินทุก record × ทุกคำของ task (task 9k ตัวอักษร × 3,972 records = 15.8 ล้าน lookup, ~700 ms ทั้งที่ index อุ่น) · ตอนนี้คิดน้ำหนักต่อ (คำ, record) ครั้งเดียวแล้วบวกตามลำดับคำเดิม: คะแนนเท่าเดิมทุกบิต, วัดบนสำเนา store จริง 678→178 ms และ 980→165 ms, task สั้นไม่ช้าลง
- **`takkub task impact` คืน revision null โดยไม่บอกเหตุผล (#1071):** เมื่อ git อ่าน repo ไม่ได้ (repo ย่อยยังไม่มี commit, git timeout, ไม่มี git บน PATH, cwd ไม่มีอยู่) ตอนนี้มี `revision_note` บอก repo และขั้นตอน git ที่ล้ม · ข้อความ reject ของ `done` บอกว่าอ่าน revision ไม่ได้ แทน "revision differs" · ค่า revision ของ repo ที่อ่านได้ไม่เปลี่ยน และ `done` ยัง reject เหมือนเดิมเมื่ออ่านไม่ได้

## [v2.2.63] - 2026-11-28

เก็บเคสที่เคยพลาดไว้รันซ้ำ (`takkub eval`) + สถานะ "ยกเลิก" แยกจาก FAILED + issue ที่เปิดอยู่ 9 ใบ (#1055 #1058 #1061 #1065–#1070) + README ใหม่

### Added (เพิ่ม)

- **`takkub eval` — เคสที่เคยพลาด รันซ้ำได้:** `eval add / list / show / set / run / retire` เก็บเคสพร้อมคำสั่งตรวจต่อโปรเจค ผลแต่ละรอบถูกบันทึกพร้อม git revision และเคสที่เปลี่ยนจากผ่านเป็นไม่ผ่านขึ้นก่อน · งานที่ล้มแล้วแก้ผ่านใน fix-loop ถูกสร้างเป็นร่างเคสให้เอง (ไม่เด้งหาผู้ใช้) · `eval run` พิมพ์แผน (คำสั่ง + โฟลเดอร์ทุกเคส) พร้อมรหัสแล้วยังไม่รัน ต้อง `eval run --confirm <รหัส>` และรหัสใช้ไม่ได้ถ้าไฟล์เคสถูกแก้หลังดูแผน · โฟลเดอร์ของเคสต้องอยู่ใต้ path ที่โปรเจคลงทะเบียน · ข้อจำกัด: คำสั่งตรวจใช้ shell ของเครื่อง (cmd.exe / sh) และบน macOS `kill -9` ที่ `eval run` ยังทิ้ง process ของคำสั่งตรวจไว้ได้ — `docs/architecture/eval-loop.md`
- **สถานะ "ยกเลิก" (#1068):** `takkub done --cancelled "<เหตุผล>"` และ `takkub close --role X --cancel --reason "…"` — ledger `[/]`, report `outcome: cancelled`, การ์ด backlog ปิดเป็น "ยกเลิก", ไม่นับรอบ fix-loop, `pm summary` และ `takkub wait` แยกจาก FAILED/done · ระบบบันทึกเองว่าใครยกเลิก: pane ยกเลิกเอง → Lead ได้แจ้งทันทีพร้อมเตือนถ้ามีไฟล์ถูกแก้/มี commit/งานเคยล้มมาก่อน และไม่มีการเสนอ merge หรือส่งตรวจต่อ
- **`takkub ma` เตือนเมื่อใบงานไม่ได้ context เกิน 10% ของ assign (#1069)**

### Fixed (แก้ไข)

- **impact gate: cwd เป็นโฟลเดอร์แม่ที่มีหลาย git repo ส่ง done ไม่ได้ (#1070):** `git_revision` ของ cwd ที่ไม่อยู่ใน git tree รวม revision ของ repo ย่อยเป็น `repos:<hash>` (เรียงตาม path แบบ posix · ใช้ `paths` ใน projects.json ใต้ cwd ก่อน ไม่งั้นสแกนลึก 3 ชั้น ข้าม hidden/symlink/node_modules/worktrees) — แก้ repo ย่อยไหน revision ก็เปลี่ยน · single repo ได้ค่าเดิมทุกไบต์ · ไม่เจอ repo เลย = `no-git` พร้อม `revision_note` บอกว่าหาที่ไหน · `subagent-done` อ่าน revision นอก Qt thread เหมือน `done`
- **pane ไม่เปิดแบบเงียบเมื่อมีหน้าต่างค้าง (#1066, #1055):** หน้าต่างตั้งค่า Remote ไม่บล็อกทั้งแอปแล้ว · spawn ที่ถูกพักเกิน 60 วินาทีแจ้ง Lead พร้อมชื่อหน้าต่างที่ต้องปิด และคำตอบของ `assign`/`spawn` บอกเหตุทันที
- **ใบงานเริ่มโดยไม่มี context ของโปรเจค (#1069):** ดัชนี recall อ่านเฉพาะส่วนที่ต่อท้ายเพิ่มแทนอ่านทั้งไฟล์ (คลัง 5 MB: 567 ms → 21 ms) และอุ่นไว้ตอนเปิดแท็บ · การเขียนคลังบน Windows ลองซ้ำเมื่อไฟล์ถูกเปิดอ่านอยู่ · ยังหลุดได้ตอนเครื่องหนักมาก
- **UI ค้าง (#1061):** การอ่าน profile บน main thread ใช้ค่าล่าสุดไปก่อน (อายุไม่เกิน 10 วินาที, เส้นทาง spawn อ่านตรง) และ graft resync ใช้ worker ของตัวเองตัวเดียว · จุดรับข้อมูลจากจอ pane ยังไม่ได้แก้
- **ส่วน Note ในรายงานว่าง (#1065):** หัวข้อ `##` ในโน้ต (นอกบล็อกโค้ด) ไม่ตัดส่วน Note อีก รวมโน้ตปิด session ของ Lead
- **ใช้ slot ของ provider ที่ปิดเป็นมือเพิ่ม (#1058):** `assign` งาน implement ไป slot ที่จะถูกแทน ขณะที่ role เจ้าของงานเปิดอยู่ ถูกปฏิเสธพร้อมคำสั่งที่ถูก · งานตรวจ/วิเคราะห์ และ `--provider` ที่ระบุเองยังผ่าน · pipeline ไม่ครอบ (ขั้นนั้นไม่มีข้อความงาน)
- **preset "ทำเอง"/"คู่" กับ provider pane (#1067):** เอกสารแก้ให้ตรงกับโค้ด (ปฏิเสธตั้งแต่ #633) และข้อความ error ชี้ `takkub team set` แทนคำสั่งที่ใช้จาก Lead ไม่ได้

### Changed (เปลี่ยน)

- **README เขียนใหม่เป็นหน้าเดียว** — เนื้อหาเดิมย้ายไป `docs/FEATURES.md`

## [v2.2.62] - 2026-11-26

### Fixed (แก้ไข)

- **pane ของ Lead ไม่ได้รับงบ worker (#1064 ต่อ):** 2.2.61 ส่ง `TAKKUB_WORKER_BUDGET` และตัวแปรจำกัด worker ของ vitest / pytest-xdist / cargo ให้เฉพาะ pane ของ teammate — env ของ Lead ถูกประกอบคนละฟังก์ชันจึงตกไป เจอจากการลองบน cockpit จริงหลังปล่อย ตอนนี้ทั้งสองทางใช้ตัวเดียวกัน

## [v2.2.61] - 2026-11-26

เปิดโปรแกรมเองเมื่อเปิดเครื่อง (สวิตช์ใน Settings) + issue ที่เปิดอยู่ 16 ใบ (#1048–#1064), CodeQL alert #67 และความปลอดภัย 2 เรื่อง (ชื่อผู้ใช้ใน issue สาธารณะ, พอร์ต Docker)

### Changed (เปลี่ยน)

- **Plugin พื้นฐานเหลือ pordee ตัวเดียว เหมือนกันทุกเครื่อง:** เลิกติดตั้งและเลิกส่งเข้า pane — superpowers, frontend-design, code-review, security-guidance, remember, UI/UX Pro Max, agent-skills
  - เหตุผล: ตรวจ prod จากประวัติทั้งหมดบนเครื่อง (transcript ของ Claude 2,890 ไฟล์, session ของ codex 834 ไฟล์, done note 7,153 ไฟล์) พบว่าใน ~25 skill ของชุดนี้ถูกใช้จริงตัวเดียว (`systematic-debugging` 19 ครั้ง) ขณะที่ hook ของ superpowers รันทุกครั้งที่ pane เปิด (7,877 ครั้ง) และรายชื่อ skill ของแต่ละ plugin ติดไปใน prompt ทุก pane
  - เครื่องที่ติดตั้งไว้แล้ว: ตอนบูตครั้งแรกหลังอัปเดต ระบบถอนให้ครั้งเดียว (ตรง id เท่านั้น) และย้ายของเดิมไปไว้ที่ `backups/retired-plugins-<วันที่>/` — ไม่ลบทิ้ง · plugin อื่นที่ผู้ใช้ติดตั้งเองจาก marketplace เดียวกันไม่ถูกแตะ · dev checkout (`~/.claude`) ไม่ถูกแตะ
  - ยังติดตั้งเองและเปิดให้ role ใน Settings → Tools ได้ (superpowers, official marketplace, UI/UX Pro Max) — เป็นตัวเลือก ไม่ใช่ค่าเริ่มต้น

### Security (ความปลอดภัย)

- **ชื่อบัญชีผู้ใช้หลุดใน issue ที่ระบบเปิดเอง:** เดิมปิดบังได้เฉพาะ home ของคนที่รันแอป — ตอนนี้ชื่อในพาธ `C:\Users\<ชื่อ>`, `c:/users/<ชื่อ>`, `/home/<ชื่อ>`, `/Users/<ชื่อ>` ทุกตัวถูกแทนเป็น `<user>` ทั้ง title และ body (ทาง crash และทางสัญญาณจาก events.log) · issue template เตือนให้แทนชื่อผู้ใช้ก่อนวาง log
- **Docker base image:** `node:20-bookworm-slim` (Node 20 หมดอายุซัพพอร์ต, tag ลอย) → `node:24.22.3-bookworm-slim` (LTS, pin ถึง patch)
- **Docker:** `docker-compose.yml` ผูกพอร์ต remote-control กับ `127.0.0.1` ทั้งสอง service · sandbox (`--profile sim`) ไม่มีรหัสเริ่มต้น `sandbox` อีก — ต้องตั้ง `TAKKUB_SIM_PASSWORD` เอง (ค่าที่รู้กันทั่วไปและค่าสั้นกว่า 8 ตัวถูกปฏิเสธ) · จะเข้าจากเครื่องอื่นให้ใช้ reverse proxy ที่มีการยืนยันตัวตนหรือ VPN (README, SECURITY.md)

### Added (เพิ่ม)

- **เปิด cockpit อัตโนมัติเมื่อเปิดเครื่อง:** สวิตช์ใน Settings → ทั่วไป (ปิดเป็นค่าเริ่มต้น มีผลทันที) · Windows ลงทะเบียนที่ Run key ของผู้ใช้ (ไม่ต้อง admin, `pythonw.exe`) และตามสวิตช์ใน Task Manager → Startup apps · macOS เขียน LaunchAgent · dev กับตัวติดตั้งใช้ชื่อคนละรายการ · ย้าย/ติดตั้งใหม่แล้วรายการชี้ตัวปัจจุบันเองตอนบูต

### Fixed (แก้ไข)

- **หลาย pane รันงานหนักพร้อมกันจนเครื่องเต็มแล้ว cockpit แครช (#1064, #1063):**
  - ตัวกันคำสั่งหนักรู้จักทุกรูปแบบการเรียก runner — `npx --no-install jest --silent --ci` (คำสั่งที่เปิด 15 worker จน RAM 40 GB เต็ม) เคยหลุดทั้งกฎ full-suite และด่านเครื่องไม่ว่างเพราะมี flag คั่น · ครอบ `npx|bunx|pnpx [flags]`, `<pm> exec|dlx`, `pnpm|yarn <tool>`, `node …/bin/<tool>.js`, `.bin/<tool>` และ redirect (`pytest > out.txt`) · เพิ่ม docker build, turbo, nx, cargo, go, gradle/maven, dotnet, `vitest` เปล่า
  - งบ worker ต่อ pane คิดจากสเปกเครื่อง × โหมดเครื่อง (ไม่ใช่ตัวเลขตายตัว): ส่งเป็น `TAKKUB_WORKER_BUDGET` + ตัวแปรของ vitest / pytest-xdist / cargo ให้ทุก pane ทุก provider · jest/vitest ทั้งชุดที่ไม่ระบุจำนวน worker ถูกปฏิเสธพร้อมบอก flag ที่ต้องใส่ (Lead และ tester)
  - RAM ว่างต่ำกว่าครึ่งของเส้น pause: ไม่รับ pane ใหม่ทุกชนิด (เดิมกันแค่งานที่ถูกจัดเป็น heavy) — เข้าคิวแล้วส่งเองเมื่อเครื่องฟื้น
  - `takkub status` ขึ้นบรรทัด `[machine]`: RAM/CPU, pane ที่ทำงานอยู่ของทุกโปรเจกต์, งบ worker
  - ตัวอ่านจอของ pane ทน error ทรัพยากรหมด (`WinError 1450/1455/8/14`, `MemoryError`) — เดิม thread ของ pywinpty ตายแล้ว pane หายพร้อมงาน · error กลุ่มนี้ไม่ถูกเปิดเป็น issue บั๊กของ cockpit อีก
  - ยังไม่ได้ทำ: กู้งานที่ค้างให้อัตโนมัติหลัง cockpit ตายจริง
- **UI ค้างถี่บน 2.2.60 (#1061, regression ของ #1044):** idle tick ไม่รอผลจาก background pool อีก (`_reap_role_messages`, ตัวอ่าน transcript ของ Remote = poll อย่างเดียว) · สถานะ overage ของบัญชีอ่านนอก main thread และจำไว้ 60 วิ · `_input_lines` (อ่านจอ pane) จำผลต่อ output generation แทนการ render ใหม่ทุกครั้ง · ลิงก์ skill หลัง Skill Learning ทำบน pool — ยังไม่ได้วัดผลบนเครื่องที่รายงาน
- **assign ที่ยิงตอน pane กำลังปิดหายเงียบ (#1055):** การ dispatch ซ้ำหลัง close→respawn ที่ตั้งไว้บน timer ลองอีกครั้งเมื่อล้ม แล้วแจ้ง Lead ถ้ายังไม่สำเร็จ (เดิม exception/การปฏิเสธใน timer ไม่มีใครเห็น)
- **คำเตือน `[spawn-failed]` เท็จ 1 วิหลังส่งต่องานคิว (#1060):** นาฬิกา "ไม่มี session" เริ่มนับใหม่เมื่อ pane ถูกปิดระหว่างรอ ไม่เอาเวลาที่รอ pane เดิมมานับ
- **เพดานเวลา task นับรวมช่วงเครื่อง sleep (#1059):** นับเฉพาะเวลาที่เครื่องตื่น
- **pane ที่ถูกหยุดด้วยเพดานเวลาถูก restart วนทุก ~10 นาที (#1048):** watchdog/idle reminder ข้าม pane ที่เพดานหยุดไว้จนกว่าผู้ใช้จะตัดสินใจ
- **boot update ของ OpenCode (#1049 #1050 #1051):** ติดตั้ง/อัปเดตจาก `@opencode/cli` และถอน `opencode-ai` ตัวเก่าก่อน · `parse_version("opencode v2.3.2")` ได้ `2.3.2` (เดิม `3.2`) · ป้าย "มีอัพเดต" ใช้ผลเทียบเวอร์ชันชุดเดียวกับ logic จึงไม่เสนอดาวน์เกรด
- **opencode 2.x: model ต่อ role ไม่มีผล (#1056):** 2.x ใช้ background server ตัวเดียวทั้งเครื่อง config ของ pane (model และ instructions ของ role) จึงไม่ถูกอ่าน — pane บน 2.x เปิดด้วย `--standalone` · model id ที่ไม่มี `provider/` ไม่ถูกส่งต่อ (หลักฐาน: `docs/audit/2026-11-26-opencode-2x-model-effort.md`)
- **Settings: ป้าย effort (#1053, #1052):** แยก "provider นี้ยังไม่รองรับ effort" ออกจาก "model นี้ไม่มี effort" · opencode ยังไม่มีช่องรับ effort ที่ยืนยันได้ (ไม่มี model ไหนมี `#variant`) — อัปเดตหมายเหตุ GAP ให้อ้าง 2.4.2
- **`issue list` เตือน unreconciled ไม่หายหลัง `close --local` (#1054):** record ในเครื่องที่ปิดแล้วแสดงได้แต่ไม่เตือน
- **events.log (#1062):** การคลิกลิงก์/ไฟล์เขียนเป็น JSON event และตัด query string (`?k=…`) ออก
- **Lead ใช้ slot ของ provider ที่ปิดเป็นมือเพิ่ม (#1058):** นโยบายระบุชัดว่าห้าม พร้อมทางเลือกเมื่อ role ไม่ว่าง · คำเตือนสลับ provider แจ้งครั้งเดียวต่อคู่ provider ต่อ session — ยังไม่ได้ทำ guard ที่ปฏิเสธ assign และการให้ pane ทดแทน self-verify งาน UI
- **CodeQL #67:** เทส redact ไม่ใช้การเช็ก URL แบบ substring อีก

## [v2.2.60] - 2026-11-21

ปิด issue ที่เปิดอยู่ทั้ง 13 ใบ (#1035–#1047) — รายงานถึง Codex Lead ค้างใน queue ท้ายเทิร์น, UI ค้างจาก I/O บน main thread, ใบงานส่วนใหญ่ไม่ได้ project context, impact plan ทำให้งานที่เสร็จถูกบันทึกเป็น FAILED, opencode 3 ใบ

### Fixed (แก้ไข)

- **รายงานถึง Lead ค้างใน "Queued follow-up inputs" จนจบเทิร์น (#1041, regression):** done / FAILED / handoff และข้อความที่ specialist ส่งตรงถึง Lead ถูกกด Tab (คิวท้ายเทิร์นของ codex) เพราะมีแค่ข้อความจากคนที่ได้ steer — Lead ที่ทำงาน 25 นาทีจึงได้รายงาน 5 ใบย้อนหลังทีละเทิร์น
  - รายงานที่ต้องลงมือทุกชนิดเข้าเทิร์นที่กำลังทำงาน (codex: Enter = steer) รวมทาง force-deliver ของรายงานค้าง
  - progress ล้วนไม่ถูกส่งเข้า queue ท้ายเทิร์นของ Lead ที่กำลังทำงานอีก (codex, agy): เก็บไว้ใน cockpit รุ่นล่าสุดต่อ role, done ของ role เดียวกันแทนที่มัน, ส่งเมื่อ Lead ว่าง · รายงานที่ต้องลงมือแซง progress ที่รออยู่ได้
  - event `lead_notify_settled` แยก `submitted` / `turn_end_queue` / `stuck_in_composer`
  - ยังไม่ได้ทดสอบสดกับ Codex Lead จริง (ทดสอบด้วย unit test ของ pump) — provider อื่นพฤติกรรมเดิม
- **UI ค้างถี่จาก I/O แบบ sync บน main thread (#1044, #1037, #1039):** วัดจาก events.log ของ prod 2 วัน 709 ครั้ง
  - `done()` ไม่รอการสแกนรูปหลักฐานเกิน 3 วิ (เคยค้าง 17.7 วิที่ `stat` ตัวเดียว) — เกินงบรายงานออกไปก่อนพร้อมบรรทัดบอกว่าสแกนไม่ทัน
  - idle tick อ่าน `role_messages` แบบจำกัด 250 ms ต่อโปรเจค (เคยค้าง 18.8 วิ) รอบที่ไม่ทันถูกเก็บผลไว้ให้ tick ถัดไป
  - Task dock ไม่ rebuild การ์ดกลาง `done()`/`close()`/`assign()` แล้ว — รวมเป็นรอบเดียวหลังกลับ event loop (65 วิใน 2 วัน)
  - graft live-resync: ออกก่อนแตะดิสก์เมื่อยังอยู่ในช่วง throttle, cache ผล `which git`/`graft` (thread นี้ถูกจับได้ใน 32 ครั้งที่ค้าง)
  - Chrome CDP: ไม่ probe `[::1]:9222` ระหว่างที่ Chrome ของ cockpit เองกำลัง boot
  - stall record เก็บ frame ของ cockpit 3 ชั้นแทน 1 (25 ครั้งชี้แค่ `worktree_manager._default_runner` ไม่รู้ว่าใครเรียก) · auto-issue ของ stall ≥10 วิ ระบุจุดเรียก แนบ stack และ dedup ต่อจุดเรียก (วันที่ 20 ค้าง ≥10 วิ 3 ครั้งแต่ไม่มีใบ เพราะใบของวันที่ 18 ยังเปิดอยู่)
  - ยังไม่ได้แก้: git subprocess ที่รอผลบน main thread ผ่าน `worktree_manager` (ต้องรอ stack ชุดใหม่ระบุผู้เรียก), `spawn_pty_bounded`, การสแกน plugin skills
- **ใบงาน 64% ไม่ได้ project context (#1045):** recall อ่าน store 2 รอบและนับคำของทุก record ใหม่ทุกครั้ง — ตอนนี้เก็บ index ต่อไฟล์ store จนไฟล์เปลี่ยน (warm 100 ms → 10 ms) · ใบงานที่ context ไม่ทันมีบรรทัดบอก · event `context_builder_late` บอกเวลาที่ใช้จริง · auto-issue เมื่อหมดเวลา ≥30 ครั้ง/6 ชม.
- **impact plan ทำให้งานที่เสร็จเป็น FAILED (#1047):** gate ตรวจเฉพาะ check ที่ `owner` ตรงกับ role ของ pane (`takkub task impact` แสดง `your_checks`; qa/critic/tester/reviewer นับเป็นตำแหน่งเดียว) check ของ owner อื่นเว้นได้หรือใส่ `pending` · shard ใส่ `pending` + `limitation` ให้ check ที่ shard อื่นรับ · done notice และ INDEX บอกว่า plan ยังค้าง check ไหนของใคร · checker ที่ตรวจเสร็จแล้วผลไม่ผ่าน ledger แสดง "ตรวจเสร็จ — ผลไม่ผ่าน" แยกจาก FAILED
- **คำเตือน `[lead closing]` ของ session เก่าเด้งเข้า Lead ใหม่ 30 ชม.ให้หลัง (#1046):** ปิด Lead เองไม่ส่งคำเตือน subprocess ถึงใคร (ลง log) · notice แบบ `[role closing]` ที่เก่ากว่า 1 ชม. ถูกทิ้งตอนส่ง
- **opencode 2.3.2 crash ด้วย `--model` (#1036):** model ของ pane ส่งผ่าน `OPENCODE_CONFIG_CONTENT` (`model`) แทน argv — ยืนยันบน 1.19.5 ว่า config ถูก merge; ยังไม่ได้ทดสอบสดบน 2.3.2
- **ใบงานบอก model เก่าของ pane ก่อน (#1040):** บรรทัดนั้นคือสรุปงานก่อนหน้าของ role เดียวกันที่ติดป้าย `current:` — เปลี่ยนเป็น `last finished:` ใต้หัวข้อที่บอกว่าเป็นประวัติ ไม่ใช่สถานะ/model ของ pane นี้
- **opencode pane บน Windows ไม่มี `ls`/`wc`/`head` และ shim `takkub` หา `sh` ไม่เจอ (#1035):** ต่อ `Git\usr\bin` ไว้ท้าย PATH ของทุก pane (ท้ายสุด — คำสั่ง Windows ที่ชื่อซ้ำยังชนะ)
- **Skill learning กลั่น skill จากงานที่ยังไม่ผ่านตรวจ (#1038):** done ปกติของ role ที่ไม่ใช่ checker ถูกพักไว้ — checker PASS ปล่อย, checker FAILED ทิ้ง, ไม่มี checker ทำงานอยู่เรียนรู้หลัง 20 นาที (เพดาน 3 ชม.) · พักในหน่วยความจำ: restart cockpit ในช่วงนั้นงานที่พักหาย · ยังไม่มี `--no-skills` ต่อ assign และไม่ revoke skill ที่ลงไปก่อนหน้า
- **Lead ขยายงานเองเมื่อคำสั่งกำกวม (#1042):** policy ของ Lead ทุก provider — คำสั่งล่าสุดคือขอบเขต, "เปิด issue/รายงาน" ไม่ใช่สิทธิ์แก้โค้ดหรือ assign, กำกวมให้ทำส่วนที่ชัดแล้วถามและรอ · เป็นการแก้ที่ข้อความ policy ไม่มีตัวบังคับในโค้ด
- **การ์ดคำถามของ Lead เด้งสลับกับ composer จนคลิกไม่ทัน (#1043):** การอ่าน transcript ที่ว่างรอบเดียวเคยซ่อนการ์ดแล้ววาดใหม่พร้อมล้างตัวเลือก — การ์ดที่แสดงอยู่ทนการอ่านว่างได้ 3 รอบ (~4.5 วิ) · แก้ตามสาเหตุที่พบในโค้ด ยังไม่ได้ทำซ้ำบน macOS

## [v2.2.59] - 2026-11-17

ปิด issue ที่เปิดอยู่ทั้ง 10 ใบ (#1023–#1033) — UI ค้าง, รุ่นโมเดลตกไปตัวเก่า, Lead เสียรอบแรกทุก session, pane ที่ park รอโควตาถูกเตือนว่าค้าง

### Fixed (แก้ไข)

- **Lead เสีย tool call แรกทุก session (#1028):** guard `lead_context` บังคับให้รัน `takkub context read` ก่อนทำอย่างอื่น แต่ Lead claude มี policy ทั้งชุดอยู่ใน system prompt ตั้งแต่ spawn อยู่แล้ว — ตอนนี้ system prompt ที่ถือ policy revision ปัจจุบันนับเป็น "อ่านแล้ว" (รวมหลัง compaction/resume) ต้อง read เฉพาะเมื่อ policy เปลี่ยนจริง · guard ยอมรับ `rtk takkub context read` / `rtk proxy takkub context read` (โปรเจคที่ CLAUDE.md สั่ง prefix `rtk` โดนบล็อกทั้ง batch แรก) · dev checkout ที่ root ของโปรเจคคือ data home ได้ Lead context ใน system prompt เหมือน prod (เดิมถูกข้าม) · provider อื่นที่ฝัง system prompt ไม่ได้ยังต้อง read ตามเดิม
- **pane ถูกสลับไปรุ่นเก่ากลางงานโดยไม่มีใครรู้ (#1031):** ต้นเหตุคือ cockpit ส่ง `--fallback-model claude-haiku-4-5` / `claude-sonnet-5` ที่ฝังตายตัวไว้ — pane บน Sonnet 5.5 จึงตกไป Haiku 4.5 (context 1M → 200K)
  - ค่าเริ่มต้นของ tier และ fallback เป็นรุ่นล่าสุดของแต่ละตระกูล (`claude-sonnet-5-5`, `claude-haiku-5-5`) · fallback ที่เท่ากับรุ่นหลักของ pane ไม่ถูกส่ง
  - ตั้งเองได้: `takkub provider model claude --fallback <model>` (`""` = กลับค่าเริ่มต้น) · ลำดับ: env `TAKKUB_TEAMMATE_FALLBACK`/`TAKKUB_LEAD_FALLBACK` > ค่าที่ตั้ง > ค่าเริ่มต้น
  - ตรวจจับบรรทัด "Switched to … due to high demand …" บนจอ pane → แจ้ง Lead 1 บรรทัดต่อการสลับ 1 ครั้ง (จากรุ่นไหน → รุ่นไหน, เหตุผล, context), ลงใน task ledger/INDEX.md ว่าสลับตั้งแต่กี่โมง และ done digest แสดงรุ่นที่รันจริง
  - **gap ที่ยังเหลือ:** ตรวจจับได้เฉพาะ claude (มีข้อความจริงให้จับ) · gemini (agy) อ่านรุ่นจาก footer ตามเดิม (#301) · codex/opencode/cursor ยังไม่มีข้อความที่ยืนยันแล้ว และ CLI เหล่านั้นไม่มี flag กำหนด fallback
- **UI ค้างนานเกิน 10 วิ (#1023):** ไล่ stack ของ stall จริงบน prod ได้ 3 ต้นเหตุ
  - Task dock สร้างต้นไม้ใหม่ทั้งก้อนบน GUI thread ทุกครั้งที่ ledger เปลี่ยน — ledger โตไม่มีเพดาน (โปรเจคหนึ่ง 1,580 แถว / 1.3 MB) และวาดไอคอนสถานะใหม่ทุกแถว ตอนนี้สร้างเฉพาะกลุ่มล่าสุดไม่เกิน ~200 แถว (กลุ่มที่ยังมีงานเปิดแสดงเสมอ) ที่เหลือเป็นบรรทัดเดียวชี้ไป INDEX.md และไอคอน cache ตาม (glyph, สี)
  - ทุก spawn ไล่ซ่อม skill link ของทุก path บน GUI thread และสำหรับ worktree คือ stat ทุกไฟล์ของทุก skill + `copytree` — ตอนนี้รอบที่ไม่มีอะไรเปลี่ยนจบด้วย directory listing 3 ครั้ง และการคัดลอก skill เข้า worktree ใหม่ย้ายไปทำบน worker ที่สร้าง worktree
  - recall ความจำ (V2 context) tokenize ทุก record ใหม่ทุกครั้งบน worker ที่ GUI thread รออยู่ — 11 จาก 15 assign หมดเวลา 300 ms โดยไม่ได้อะไรกลับมา ตอนนี้เก็บ token ของ record ไว้ และรอบแรกคาย GIL เป็นระยะ
- **pane ที่ park รอโควตาถูกเตือนว่า "อาจค้าง" (#1033):** ตรวจ log แล้ว cockpit จับโควตาและ park ถูกต้องตั้งแต่วินาทีที่ 2 (โปรเจคตั้งนโยบาย park) แต่ช่วง 3 นาทีระหว่างเวลา reset กับเวลาปลุก ตัวเฝ้า "ไม่มีความคืบหน้า 20 นาที" (#570) มองว่า pane ค้าง Lead จึงปิดทิ้งก่อนปลุก 1 นาที — pane ที่ยัง park ถูกข้ามและแสดง `stalled:quota` จนถึงเวลาปลุก, นาฬิกา no-progress เริ่มใหม่ตอนปลุก, และข้อความ park บอกเวลาปลุกพร้อมว่าไม่ต้องปิด/assign ซ้ำ
- **Codex Lead ล้มตอน bootstrap แล้ววนจนหมดโควตา respawn (#1032):** การย้าย provider เมื่อ CLI ตายตอน bootstrap (#991) ไม่ครอบคลุม Lead — ตอนนี้ Lead ลอง respawn 1 ครั้ง ถ้าตายแบบเดิมอีกจึงย้ายไป provider ถัดไป พร้อม brief ที่บอกเหตุจริง (ไม่ใช่ "ชนโควตา") · จับข้อความ "workspace routing discovery failed" เพิ่ม และเทียบแบบไม่สนการตัดบรรทัดของจอแคบ
- **รายงานที่มี Worker/WebAssembly ในหน้าใช้ไม่ได้เมื่อเปิดผ่านลิงก์ (#1030):** CSP ของ `/r/` อนุญาต `worker-src blob:`, `'wasm-unsafe-eval'`, `connect-src 'self' blob: data:` (ยังห้ามออกนอก origin ทุกทาง) · `takkub report check` เปิดหน้าด้วย CSP เดียวกับลิงก์จริง และนับ script error / CSP ปฏิเสธเป็นไม่ผ่าน (เดิมเปิดจากไฟล์ ไม่มี CSP จึงผ่านปลอม) · เลือก Playwright ตัวที่มี browser ติดตั้งแล้ว (เดิมเลือกตัวใหม่สุดที่ยังไม่มี browser แล้วรายงาน SKIPPED)
- **`assign --isolation worktree` ถูกปฏิเสธเมื่อ pane ของ role นั้นกำลังทำงาน (#1029):** เปิด instance ถัดไปที่ว่างให้เอง (`reviewer#2` …) และบอกใน ack
- **`--shards N` กับงานที่แค่มี screenshot ยืนยันท้ายงาน เปิด N pane ที่ได้ใบงานเดียวกัน (#1026):** งานแก้โค้ดที่ระบุว่า browser ใช้ self-verify เท่านั้น → 1 pane + N subagent ตาม #641 (งานที่ browser คือเนื้องาน — e2e, UI audit, ทุกหน้า — ยังเป็นหลาย pane ตาม #848) · shard ที่ Lead ปิดเองนับว่าจบ ไม่รอ timeout 45 นาทีแล้วรายงาน "NO RESPONSE" · pane ที่ถูกปิดไม่ถูกเรียกว่า "done" ในข้อความ worktree และ shard ที่ปิดโดยยังไม่แตะ worktree ไม่เตือน "ไม่มี commit"
- **`takkub worktree clean` เงียบเกิน 2 นาที (#1027):** พิมพ์ผลทีละ worktree ทันที · `--branch` ใส่ซ้ำได้หลายตัว และ branch ที่ระบุชื่อไม่ติดเงื่อนไข "เพิ่งสร้าง"
- **วัดต้นทุนของ Skill Learning ไม่ได้หลัง 2.2.56:** reflection รันโดยไม่เขียน session file จึงไม่อยู่ใน transcript ใด — ตอนนี้ทุกครั้งที่รันลง event `skill_learning_reflect_run` ใน `events.log` (provider, model, สำเร็จหรือไม่, ขนาด bundle, เวลา และสำหรับ claude: input / cache write / cache read / output token + cost) · provider อื่นยังไม่มีตัวเลข token (CLI ไม่พิมพ์ในโหมดที่ใช้ — gap)
- **crash `wrapped C/C++ object of type _GitStatusSignals has been deleted` (#1024):** ผล git status ที่กลับมาหลัง view ถูกปิดถูกทิ้งแทนการโยน exception

## [v2.2.58] - 2026-11-15

### Fixed (แก้ไข)

- **npm update ติดตั้ง Cockpit ไม่สำเร็จ (#1025):** เพิ่ม `dist/.npmignore` เพื่อให้ npm บรรจุ Python wheel แม้ `dist/.gitignore` จะซ่อนไฟล์ที่ build ไว้ และให้ publish preflight ตรวจรายชื่อไฟล์ใน npm package จริงก่อนเผยแพร่

## [v2.2.57] - 2026-11-15

### Security (ความปลอดภัย)

- **รหัสผ่านที่เขียนอยู่กลางประโยคถูกตัดออกก่อนส่งต่อ:** ตัวกรอง secret เดิมจับได้เฉพาะบรรทัดรูปแบบ `KEY=value` — ข้อความแบบ "creds prod … Username: x  Password: <ค่า>" ที่ส่งผ่าน `takkub send` จึงค้างเป็นข้อความธรรมดาใน message log, ไฟล์ handoff และ transcript (เจอจริงใน prod 2026-11-12) · ตอนนี้ค่าที่ตามหลัง `password` / `pwd` / `secret` / `token` / `api key` / `รหัสผ่าน` และมีหน้าตาเป็นรหัส (มีทั้งตัวอักษรและตัวเลข ยาว 6 ตัวขึ้นไป) ถูกแทนด้วย `<redacted:credential>` ที่ทุกจุดที่ cockpit ส่งต่อข้อความ (`send`, done note, digest, transcript ที่ cockpit เขียน, remote mirror) · ผู้ส่งได้รับแจ้งทันทีว่าค่าถูกตัดและ pane ปลายทางไม่ได้รับ พร้อมวิธีส่งที่ถูก (ใส่ใน `.env` ที่ gitignore แล้วบอกชื่อตัวแปร) · ข้อความทั่วไปอย่าง "password: required" หรือ "token: res.data.token" ไม่ถูกแตะ · **ข้อยกเว้น:** ข้อความที่เจ้าของพิมพ์ถึง Lead ของตัวเอง (จาก pane หรือ Remote) ไม่ถูกตัด · **ข้อจำกัด:** รหัสผ่านที่เป็นตัวอักษรล้วนไม่มีตัวเลขจับไม่ได้ และค่าที่เคยค้างใน transcript เก่าไม่ถูกลบย้อนหลัง — ต้องเปลี่ยนรหัสนั้นเอง

## [v2.2.56] - 2026-11-15

### Fixed (แก้ไข)

- **Skill Learning กิน token เกินเหตุ:** วัดจาก prod 60 วัน — reflection รัน 35–65 รอบต่อวัน แต่ละรอบเขียน context ใหม่ ~126k token บนโมเดลตัวบนสุดของบัญชี (Opus/Fable) คิดเป็น ~8% ของ token ทั้งหมดของ Claude และโตขึ้นทุกครั้งที่เรียน skill เพิ่ม · สามสาเหตุ แก้ครบ:
  - **ส่งห้องสมุด skill ทั้งก้อนทุกรอบ:** bundle 460 KB เป็นเนื้อหา skill ที่ไม่เกี่ยวกับงานนั้นไปแล้ว ~400 KB — ตอนนี้ส่ง **สารบัญ** ของทุก skill (กันตั้งชื่อ/หัวข้อซ้ำ) กับ **เนื้อหาเต็มเฉพาะ skill ที่เกี่ยวกับงานนั้น** (สูงสุด 10 ตัว / 30,000 ตัวอักษร) · สร้าง bundle ของ 25 รอบล่าสุดใน prod ใหม่: median 463,884 → 98,102 ตัวอักษร (เล็กลง 79%) · reflection แก้/รวม/archive ได้เฉพาะ skill ที่ได้อ่านเนื้อหาเต็ม คำสั่งแก้ skill ที่ไม่ได้อ่านถูกทิ้ง (ลง log `skill_learning_blind_edit_dropped`) · รอบ curator ยังอ่านทั้งห้องสมุดเหมือนเดิม
  - **ไม่ได้ระบุโมเดล = ใช้ตัวแพงสุดของบัญชี:** ตอนนี้ claude reflector ใช้ `sonnet` เป็นค่าเริ่มต้น · ตั้งเองได้ที่ Settings → Skill Learning (ต้องเลือก provider คู่กับ model)
  - **ส่ง tool schema / skill catalog / MCP ที่ไม่ได้ใช้:** งานนี้รับเอกสารทาง stdin แล้วตอบ JSON ก้อนเดียว — เปลี่ยนจาก `--disallowedTools` (แค่ห้ามใช้ schema ยังถูกส่ง) เป็น `--tools ""` + `--disable-slash-commands` + `--strict-mcp-config` · วัดจริง prompt พื้นฐาน 37.3k → 10.2k token · และไม่เขียนไฟล์ session แล้ว (`--no-session-persistence` — เดิมมี session ของ reflection ค้างในบัญชี 800+ ไฟล์)
  - **ผลรวม (ลองจริง 1 รอบกับห้องสมุดของ prod):** ~126k token บน Opus/Fable → 56.7k token บน Sonnet คำตอบ parse ได้ปกติ · provider อื่น (codex/opencode/cursor) ได้ส่วน bundle ที่เล็กลงเหมือนกัน ส่วนโมเดล/flag ยังเป็นค่าเดิมของ CLI นั้น

## [v2.2.55] - 2026-11-15

รอบ `takkub ma`: ปิด issue ที่เปิดอยู่ทั้ง 16 ใบ (#1007–#1022) — ตัวตรวจโควตา, ข้อความที่ปลุก Lead โดยไม่จำเป็น, Lead ถูกดึงกลับ provider เดิม, auto-commit/auto-down ที่ไปแตะของที่ไม่ควรแตะ

### Fixed (แก้ไข)

- **ตัวตรวจโควตาตัดสินผิดทั้งสองทาง (#1008, #1009, #1010, #1020):** เมื่อ probe การใช้งานตอบไม่ได้ (opencode free tier ไม่มี meter, โควตา agy เป็นรายโมเดล, fetch พลาด) ระบบเคยตีว่า "น่าจะเป็นข้อความที่ถูก quote" แล้วยกเลิกสถานะทันที — pane agy ที่ขึ้น `Individual quota reached` และ pane opencode ที่วน `Retrying in 279s · Free usage limit reached` จึงไม่ถูกย้าย provider (ค้าง 40 นาที งานเป็นศูนย์) · ตอนนี้ดูจากจอของ pane เอง: banner เป็นสิ่งสุดท้ายที่พิมพ์และ pane หยุดนิ่ง หรือเป็นบรรทัด retry ของ CLI เอง = ชนจริง ย้ายงานทันที · pane พิมพ์ต่อเลย banner ไปแล้ว (agy เปลี่ยนโมเดลแล้วทำต่อ) = ไม่ได้ชน เคลียร์เงียบ ๆ · **ไม่ประกาศ "hit quota" ก่อนยืนยันอีกแล้ว** — เดิมประกาศแล้วถอนในวินาทีเดียวกัน ทำให้ผู้ใช้สลับ provider ของ pane ที่ยังทำงานได้ · claude ยังรอ probe ของตัวเองเหมือนเดิม (fallback 3 นาทีดูจอก่อนตัดสิน) · **ข้อจำกัด:** cursor ยังไม่มีข้อความโควตาที่ยืนยันจากจอจริง จึงยังตรวจไม่ได้
- **ข้อความสถานะไม่ปลุก Lead อีกแล้ว (#1021, #1016, #1013):** quota-hit / ย้าย provider / park / resume / quota reset, Skill Learning, "Cleaned up N child subprocess" และประกาศสลับ provider ของ pane — ระบบจัดการเองเสร็จแล้วและไม่ได้ขอให้ Lead ทำอะไร แต่เดิมถูกยิงเข้า pane ของ Lead เป็นเทิร์นใหม่ทุกครั้ง (อ่าน context ทั้ง session เพื่อตอบว่า "ไม่มีอะไรต้องทำ") · ตอนนี้ลง `events.log` (`lead_notice` พร้อม preview) อย่างเดียว ไม่เข้า pane, ไม่เข้า digest, ไม่ถูกเก็บไว้ replay หลัง restart · การกู้ที่ **ล้มเหลว** (`quota-reroute-failed`, auto-resume หยุด) ยังแจ้ง Lead ครั้งเดียวเหมือนเดิม · ใช้กับ Lead ทุก provider
- **`takkub progress` รวมเป็นข้อความเดียว (#1016):** pane ที่รายงานถี่ ๆ (8 ครั้งใน 7 นาที = 8 เทิร์นของ Lead) — ตอนนี้ต่อ role ส่งถึง Lead ได้ไม่เกิน 1 ครั้งต่อ 3 นาที อัปเดตระหว่างนั้นถูกพักไว้ (เอาอันล่าสุด) แล้วส่งรวมเมื่อครบเวลา หรือทิ้งถ้า done มาก่อน · ข้อความที่ถาม/ขออะไร/แจ้ง blocker ส่งทันทีไม่พัก
- **Lead ที่ยังใช้งานได้ไม่ถูกปิดเพื่อย้ายกลับ provider เดิม (#1012):** เมื่อโควตาของ provider ที่ตั้งไว้กลับมา ระบบเคย force-close Lead ตัวสำรองที่ผู้ใช้กำลังคุยอยู่ (กลางบทสนทนา งานที่กำลังส่งหาย) แล้วเปิด provider เดิม — ตอนนี้ Lead ที่ยังมีชีวิตอยู่ต่อไปตามเดิม provider ที่ตั้งไว้จะถูกใช้อีกครั้งตอนเปิด Lead ครั้งถัดไป
- **quota reset ตอนแท็บโปรเจคปิดอยู่ไม่พยายาม spawn Lead (#1022):** เดิมล้มด้วย `registry desync` แล้วแจ้ง Lead unavailable ของโปรเจคที่ไม่มีใครเปิด
- **`assign --role lead --provider X` ไม่วนประกาศซ้ำ (#1013):** Lead ปิดไม่ได้ (protected) สาขา "ปิดแล้วเปิดใหม่" จึงไม่ได้ปิดอะไร แล้ววนกลับมาประกาศข้อความเดิมทุก 2 วินาที (11 ครั้งใน 20 วินาที) — ตอนนี้ Lead ที่รันอยู่คง provider เดิม งานถูกส่งเข้าไปตามปกติ
- **`takkub done` ไม่ commit ให้เมื่องานสั่งห้าม commit (#1014):** ใบงานที่เขียนว่า "ห้าม commit" / "no commit" / "don't commit" — snapshot อัตโนมัติตอน done และตอนปิด pane จะไม่ commit แทน worktree ถูกเก็บไว้แบบ uncommitted และ Lead ได้รับแจ้งตามนั้น · และ digest อ่านสถานะ git **หลัง** snapshot เสมอ (เดิมรายงาน "0 commit / 10 uncommitted" ทั้งที่ worktree สะอาดอยู่ที่ auto-commit ไปแล้ว)
- **compose auto-down ไม่ดับ stack ที่รันอยู่ก่อนงานเริ่ม (#1015):** devops done ของงาน deploy Cloudflare (ไม่ได้แตะ docker) เคยทำให้ container ที่เสิร์ฟ production ผ่าน tunnel ดับ 3 นาที — ตอนนี้ down เฉพาะ stack ที่ container **ทุกตัว** เริ่มรันหลังงานนั้นถูก assign (กรณี prod-deploy) หรือหลังเปิดแท็บโปรเจครอบนี้ (กรณี end-session / ปิดแท็บ) · stack ที่รันอยู่ก่อนถูกข้ามเงียบ ๆ (ลง log `kept_preexisting`) · ไม่รู้เวลาเริ่ม = ไม่ down อะไรเลย
- **QA plan fan-out หลัง quota reroute (#1017):** planner ที่ถูกย้าย provider กลางทางเคยเสียค่า fan-out ไป (done แล้วไม่มี shard เปิด) — ตอนนี้ค่าตามไปกับ pane ตัวใหม่ · planner done ไม่ปิดการ์ด backlog ของงาน verify แล้ว (เดิมการ์ดถูกปิดทั้งที่ยังไม่ได้รันเทสสักเคส) shard ที่แตกออกมารันใต้การ์ดเดิม · shard ที่ส่งงานไม่ได้แจ้ง Lead พร้อมเหตุผล และ `takkub assign --shards N` บอกสาเหตุของ shard ที่ไม่ผ่าน (เดิมขึ้นแค่ `queued 0/2 shards`)
- **pane ที่รอ background job ไม่ถูก restart ซ้ำ (#1018):** pane (claude) ที่รอ job บนเครื่อง remote ด้วย loop เบื้องหลังเคยถูกปิดแล้วเปิดใหม่ทุก ~40 นาทีเมื่อ grace หมด watcher หายทุกรอบ — ตอนนี้ pane ที่ CLI บอกเองว่ามี background shell/agent อยู่จะไม่ถูก auto-recover (Lead ได้ notice `bg-wait` ครั้งเดียวตามเดิมและเป็นคนตัดสิน) · **ข้อจำกัด:** provider อื่นไม่มีตัวบอก background work บนจอ ยังใช้ grace แบบมีเพดานเหมือนเดิม
- **shim `takkub` ชี้ python ของ venv เสมอ (#1019, macOS/Linux):** `bin/python` ของ venv เป็น symlink ไป python ตัวฐาน (uv/pyenv) — โค้ด resolve symlink นั้นหนึ่งครั้งแล้วเขียน path ตัวฐานลง shim ทุกคำสั่ง `takkub` จึงพังด้วย `No module named agent_takkub` · ตอนนี้ทั้ง spawn และ `doctor` ใช้ตัวหา interpreter ตัวเดียวกันที่ไม่ตาม symlink ของไฟล์ · shim ที่เสียอยู่ถูกเขียนใหม่เองตอน spawn pane ครั้งถัดไป
- **`takkub send` ยืนยันว่าถึงจริง (#1007):** เดิมตอบ `queued to …` แล้วให้ไปเช็คเอง — ที่จริงข้อความถูกเขียนเข้า session ทันที (แทรกเข้า turn ที่กำลังทำงานได้) สิ่งที่ยังไม่รู้คือ pane รับหรือยัง · ตอนนี้คำสั่งรอผลยืนยันสูงสุด 8 วินาที (`--wait N` / `--no-wait`) แล้วตอบตามที่เห็นจริง: `delivered` (pane รับแล้ว), ส่งไม่ถึง + เหตุผล (exit 1), หรือ "เขียนแล้วแต่ยังไม่ยืนยัน" — ไม่อ้างว่าถึงถ้ายังไม่เห็น · pane ที่ park รอโควตาหรือกำลังย้าย provider ปฏิเสธข้อความพร้อมเหตุผลทันที แทนที่จะรับไว้เงียบ ๆ · ใช้ได้ทุก provider (ไม่เฉพาะ codex)
- **browser ที่เปิดทดสอบถูกปิดเมื่องานจบ (#1011):** pane อยู่ต่อหลัง done (pane reuse) browser ที่ test/Playwright MCP เปิดไว้จึงค้างสะสมจนกว่า pane จะปิด — ตอนนี้เมื่อ done/FAILED ระบบปิด process browser (Chrome/Chromium/Edge/Firefox/WebKit) ที่อยู่ **ใต้ process tree ของ pane นั้นเท่านั้น** browser ของ pane อื่นและของผู้ใช้ไม่ถูกแตะ (ลองจริงบน Windows: 13 process ใต้ pane ปิดหมด, 62 process ของเครื่องอยู่ครบ) · Chrome กลางของ cockpit (mb) ถูกปล่อยเมื่อไม่มี pane browser ที่ยังทำงานอยู่ และถูกเปิดกลับเมื่อมีงานใหม่เข้า pane เดิม

## [v2.2.54] - 2026-11-10

### Added (เพิ่ม)

- **cockpit ลง graft CLI ให้เองตอน boot:** เครื่องที่ยังไม่มี `graft` เดิมจะไม่ได้ code graph เลยจนกว่าจะรัน `takkub doctor --fix` เอง — ตอนนี้ boot ลงให้ใน background แล้ว build graph ต่อทันที (วัดจริงบน Windows: 5 วินาที, 87 MB)
  - **ลงแบบล็อกทั้งต้นไม้:** `npm ci` กับ `package-lock.json` ที่มากับ cockpit (graft 0.8.2 + 28 package ใต้มัน ล็อกทั้งเวอร์ชันและ integrity hash) ลงในโฟลเดอร์ของ cockpit เอง (`graft-graphs/_cli/`) ไม่แตะ global npm — `takkub doctor --fix` เปลี่ยนมาใช้ตัวติดตั้งเดียวกัน (เดิม `npm install -g` ซึ่งล็อกแค่ตัว graft ส่วน package ใต้มันลอยตาม registry)
  - **เงื่อนไข:** ต้องมี npm และ Node >= 20 · ถ้าลงไม่สำเร็จจะลองใหม่ไม่เกินวันละครั้ง · ผลลัพธ์อยู่ใน `events.log` (`graft_cli_auto_install`) · ปิดได้ด้วย `TAKKUB_SKIP_GRAFT_BUILD=1` · เครื่องที่มี `graft` ใน PATH อยู่แล้วใช้ตัวนั้นต่อ ไม่ลงซ้ำ

## [v2.2.53] - 2026-11-10

รอบเก็บกวาดจาก audit การใช้งานจริง 90 วัน (prod): ถอดของที่ไม่มีใครใช้ ทำให้ของที่ควรใช้ถูกใช้ได้จริง

### Removed (ถอดออก)

- **ccc (cocoindex-code semantic search) ถอดออกทั้งระบบ:** 90 วัน MCP ถูกเรียก 0 ครั้ง แต่เปิดทุก boot และกิน token ของ tool schema ในทุก pane ของโปรเจคที่ index ไว้ — ลบ `ccc_store`, `takkub ccc`, MCP `ccc`, กฎ/คำเตือนใน prompt ของ pane และเอกสาร pilot · **ตอนอัปเดต** boot cleanup ทำครั้งเดียว: เอา `ccc` ออกจาก `shared-mcp*.json` / `~/.cursor/mcp.json` และย้าย `cocoindex-db` (index ต่อโปรเจค — บางเครื่อง 15 GB) กับ `~/.cocoindex_code` ไป `backups/ccc-removed-<วันที่>/` (ย้าย ไม่ลบ — `takkub backups prune --yes` ลบให้เมื่อเก่ากว่า 14 วัน หรือลบโฟลเดอร์นั้นเองได้เลย) · ตัวโปรแกรม `cocoindex-code` ที่ลงผ่าน uv ไม่ได้ถูกถอนให้: `uv tool uninstall cocoindex-code`
- **`takkub gemini` (ถาม one-shot):** ไม่เคยได้คำตอบจริง — `agy -p` ต้องมี TTY และคืนค่าว่างเมื่อถูก capture · งาน gemini ใช้ pane เท่านั้น (`takkub assign --role gemini`) — ลบคำสั่ง, `gemini_exec` และเทส
- **Figma ที่ยังค้าง:** ลิงก์ skill `figma-*` 8 ตัวใน `codex-home/skills` (ชี้ไป skill ที่ถูกย้ายออกตั้งแต่ 2.2.27) จะหายเองตอน spawn codex ครั้งถัดไป (ดูข้อ dangling link ด้านล่าง) · ลบการอ้างถึง Figma ที่เหลือใน comment/docstring/เทส

### Fixed (แก้)

- **ลิงก์ skill ที่ปลายทางหายแล้วไม่เคยถูกลบบน Windows:** junction ที่ปลายทางหาย `is_symlink/is_file/is_dir` ตอบ False ทั้งหมด `_remove_link` จึงข้าม — skill ที่ถูกลบ/ย้ายออกจาก store ทิ้งลิงก์ตายไว้ใน `codex-home/skills` ตลอดไป · ตอนนี้ลบ reparse point ได้ (ยังไม่มีทาง recurse เข้าโฟลเดอร์จริง)
- **มือถือ (Remote/PWA) ใช้ทุกวันแต่ log บอกว่าไม่มีใครใช้:** request ที่สำเร็จไม่เคยถูกบันทึก (มีแต่ตัวที่ถูกปฏิเสธ) — ทุก request ที่ผ่าน auth ทิ้ง `remote_use` ใน `events.log`: POST ทุกครั้ง, GET ไม่เกิน 1 ครั้ง/route/5 นาที, เพดาน 120 บรรทัด/นาที, เก็บแค่ method + route (ไม่มี query string/secret)
- **Graft แทบไม่ถูกใช้ (13 ครั้งใน 90 วัน):** สองสาเหตุ — (1) pane ที่ทำงานใน worktree (คือ pane ที่เขียนโค้ดเกือบทั้งหมด) ถูกตัด graft ออกเสมอ: ตอนนี้ได้ graph ของ checkout หลักที่ worktree แตกออกมา (อ่านจากไฟล์ `.git` ของ worktree ไม่เรียก git) ถ้า checkout หลักยังไม่ build ก็ตัดออกเหมือนเดิม (2) prompt มีแต่ "ข้อห้าม" ไม่มีบอกว่าใช้ตอนไหน: เพิ่มบรรทัดบอกเครื่องมือ + จังหวะที่ควรใช้ · Graft ไม่มีค่าใช้จ่าย (ไม่ใช้ LLM/API key)
- **`uv.lock` ยังล็อก ruff 0.17.1** ขณะที่ `pyproject.toml` ปัก 0.17.4 — lock ใหม่เฉพาะ ruff

### Changed (เปลี่ยน)

- docstring ของ `pipeline_config`: ระบุที่เก็บจริง (`SETTINGS_HOME/projects/<slug>/pipelines.json`) และว่าไฟล์นี้เก็บสวิตช์เปิด/ปิดตำแหน่ง + team template ด้วย จึงถูกอ่านทุก assign แม้ไม่เคยรัน pipeline

## [v2.2.52] - 2026-11-10

### Fixed (แก้)

- **#1006 boot sweep ของ orphan worktree ใช้ 11–25 นาทีแต่ลบ 0:** `classify_worktree` เรียก `list_isolated(root)` ทุก dir ซึ่งรัน `rev-list` + `git status` ให้ worktree ทุกตัวของ repo ซ้ำทุกรอบ (O(N²)) · ตอนนี้ `git worktree list` ครั้งเดียวต่อ repo (`list_isolated(..., with_status=False)` + registry cache) และ prune ไม่อ่านสถานะ worktree ที่ยัง registered (ข้ามอยู่แล้ว) · วัดบนเครื่องจริง 225 dir: 10.8 วิ / 382 git call
- **#998 worktree ที่ merge แล้วไม่ถูกลบ (สะสม 190 GB):** boot sweep ลบ `wt/*` worktree ที่ registered แต่ **สะอาด + ไม่มี commit ที่ main checkout ยังไม่มี** (merge ทางไหนก็ได้) ด้วยกติกาเดียวกับ `takkub worktree clean` (grace 5 นาที, ลบ branch หลัง remove สำเร็จเท่านั้น) · เทียบกับ HEAD ของ **main checkout** (`WorktreeManager.main_root` — `--show-toplevel` ใน linked worktree คืนตัว worktree เอง) · ไม่แตะ worktree ที่ pane state ใดถืออยู่หรืออยู่ใน last-session snapshot · บนเครื่อง dev: 113/177 ตัวเข้าเกณฑ์
- **#1005 UI ค้าง 80 ครั้ง/วัน (นานสุด 8 วิ):** remote notify อ่าน transcript (`open("rb")`) บน Qt main thread → ย้ายไป I/O pool รอได้ไม่เกิน 50ms/tick ที่เหลือรับ tick ถัดไป · `_bind_codex_session_by_marker` (glob rollout + `lead_cwd().resolve()`) ย้ายไป worker thread
- **#1001 impact gate: project root ที่ไม่ใช่ git ส่ง done ไม่ได้เลย:** `git_revision` คืน `no-git` (ตรวจจาก `.git` บนดิสก์ ไม่ใช่ข้อความ error ของ git) เมื่อ cwd ไม่อยู่ใน git tree ใดเลย · evidence ของ root แบบนี้ใส่ `no-git` หรือ null ได้ · git อ่านไม่ได้ (timeout/ไม่มี git) ยัง reject เหมือนเดิม
- **#989 guard บล็อก commit ใน worktree ของ pane เอง:** คำว่า "for" ใน commit message ("audit for business…") ถูกนับเป็น shell loop → ปิด cd chaining ของ #972 → `cd <wt>/apps/api …; cd ../.. && git commit` ถูก deny · ข้อความใน `-m`/`--message` ไม่นับในการตรวจ loop แล้ว
- **#997/#1000 `takkub done` รายงาน timeout 15 วิ ทั้งที่ done ถึง Lead แล้ว:** done รอคำตอบได้ 90 วิ (cockpit คำนวณ git facts + hash impact revision ก่อนตอบ) — กัน pane retry ซ้ำไปชน session ที่ retire แล้ว
- **#988 opencode "Free usage limit reached" ไม่ถูกจับเป็น quota-hit:** เพิ่ม marker ที่ capture จากจอจริง + รองรับรูปแบบ `⚠ Retrying in 310s · attempt 4 · Free usage limit reached.`
- **#990 codex รับ Enter ของ task ไปกด "Update now" แล้วปิดตัว:** spawn codex ด้วย `-c check_for_update_on_startup=false` (session-scoped, ไม่แตะ config.toml ของ user)
- **#992 done ค้าง "queued — not yet delivered" 12 นาทีทั้งที่ Lead ว่าง:** notice อัตโนมัติ (`[role done]`, digest) รอ Lead "ready prompt" แบบไม่มีเพดาน ไม่มี log — ถ้าจออ่าน Lead ว่างผิดเป็นไม่ว่าง ก็ค้างตลอด · ตอนนี้รอได้ไม่เกิน 120 วิ (`TAKKUB_DIGEST_MAX_HOLD_S`) แล้วเข้าเส้นทาง busy-deliver เดิม (ยังไม่วางทับ permission prompt หรือ draft) + log `lead_notify_auto_hold_ceiling`
- **#987 เปลี่ยน provider ของ Lead จากเมนูแล้ว teammate ถูกปิดหมด:** เมนูเรียก restart ที่ออกแบบไว้สำหรับเปลี่ยนโปรเจค (ปิดทุก pane) → เปลี่ยน provider/account ของ Lead restart เฉพาะ Lead แล้ว teammate ทำงานต่อและส่ง done ถึง Lead ตัวใหม่
- **#995 digest บอก "branch:master · shared tree" กับงานที่ `--cwd` เป็น linked worktree:** baseline ตอน assign ใช้ cwd ของ session (main tree) แทน `--cwd` ของงาน → ใช้ `--cwd` และ digest บอก `linked worktree <path> @ <HEAD>` แทนคำว่า shared tree
- **#991 codex crash-loop ตอน bootstrap (`account/read failed during TUI bootstrap`) จน respawn-capped:** exit แบบนี้ย้ายงานไป provider ถัดไปเหมือน quota-hit (marker เฉพาะ codex ที่ capture จริง — provider อื่นยังเป็น gap ใช้ crash-respawn เดิม)
- **#994 pane รอ background shell ที่ค้าง (ssh ไม่คืน) เงียบ 30 นาที:** pane ที่อยู่ที่ prompt + มีแค่ background job + จอไม่ขยับ 10 นาที (`TAKKUB_BG_WAIT_NOTICE_S`) → แจ้ง Lead ครั้งเดียว `[bg-wait]` (แจ้งเท่านั้น ไม่ restart — #968)
- **#996 pane kill Docker Desktop ได้:** guard ปฏิเสธการ kill Docker Desktop / `com.docker.*` / dockerd / vpnkit / vmmem / wsl ทั้งด้วยชื่อ, PID, และ "เจ้าของ port N" (`Get-NetTCPConnection -LocalPort` / `lsof -ti:` / `kill-port`) — ใช้กับทุก role รวม Lead (ยกเว้น shell ของ user)
- **#985 compose auto-down ปิด staging (`evcstg`):** stack ที่ชื่อเป็น staging/prod/uat ไม่ถูก down อัตโนมัติ (แจ้งว่าข้าม)
- **#986 `provider probe` บอก "ยังติดโควตา" ทั้งที่ used=0%:** 0% คือ window 5 ชม. ของ codex — window รายสัปดาห์ยังเต็ม จึงถูกต้องที่ไม่ปลด · ตอนนี้บอกด้วยว่า window ไหนกันไว้
- **#993 skill-learning: reflect ที่ล้มเพราะไม่มี provider ทำให้บทเรียนหายถาวร:** เก็บ episode ไว้ (`parked`) พร้อมเหตุผลย่อย (quota/toggle/park policy/ไม่ได้ติดตั้ง) แล้ว retry ใน done ถัดไปของโปรเจคเมื่อมี provider ใช้ได้ (เก็บสูงสุด 3 วัน)
- **#999 UI ค้าง 11 วิ ตอนมือถือขอรายการ Lead session:** สแกน transcript ย้ายออกจาก Qt thread (resolve project/provider บน Qt thread แล้วสแกนใน worker)
- **#1002 พิมพ์ไทยเบิ้ล/กระตุกบน macOS:** dedup ของ helper textarea เทียบกับ onData ก้อนสุดท้ายใน 50ms เท่านั้น ("ก"+"า", "ก่") → ใช้ log ที่ xterm ส่งจริงแบบหักออก · เพิ่ม SF Mono/Menlo/Thonburi/Sukhumvit Set ใน font stack · heartbeat 250ms redraw เฉพาะหลังมี output · `.claude.json` (80–95 KB) ไม่ parse ใหม่ทุก 2 วิ (cache ตาม mtime/size)

### Changed (เปลี่ยน)

- deps: ruff 0.17.3 → 0.17.4 (#1004), github/codeql-action 4.39.1 → 4.39.3 (#1003) — รวมใน push นี้แทนการ merge PR แยก

## [v2.2.51] - 2026-11-05

### Changed (เปลี่ยน)

- **โปรเจคใหม่: เลือก template แทนการให้ AI เขียน rules:** ปุ่ม "✨ โปรเจคใหม่ (AI rules)" เดิมรัน `claude -p` headless นานสูงสุด 2 นาทีเพื่อเขียน `CLAUDE.md` จากข้อความที่พิมพ์อธิบาย ซึ่งผูกการสร้างโปรเจคไว้กับ claude ตัวเดียว · ปุ่มนี้กลายเป็น **"✨ โปรเจคใหม่ (เลือก template)"** หน้าตาตามที่อนุมัติใน `docs/mockups/2026-11-05-new-project-template.html`
  - **เลือกทีละชั้น:** แต่ละชั้นเลือก framework ได้หนึ่งตัวหรือ "ไม่ใช้"
    - web: Next.js, React+Vite, Nuxt, SvelteKit, Angular, Astro, Remix, HTML
    - admin: Next.js, React+Vite, Refine, React-Admin, Nuxt
    - API: NestJS, ElysiaJS, Hono, Express, Fastify, FastAPI, Django, Laravel, Go Fiber/Gin, .NET, Spring Boot พร้อม ORM และรูปแบบ API
    - ฐานข้อมูล: PostgreSQL, MySQL, MariaDB, MongoDB, SQLite, SQL Server
    - มือถือ: Expo, Flutter, LINE LIFF, Ionic, Kotlin, Swift
    - งานเบื้องหลัง: BullMQ, Celery, Temporal, cron
  - **style ของ web/admin/มือถือ:** CSS (Tailwind, CSS Modules, Sass, styled-components, …), UI kit (shadcn/ui, MUI, Ant Design, Mantine, …), ไอคอน, state
  - **ธีม:** แนวดีไซน์ 9 แบบ, โหมดมืด/สว่าง, สีหลัก 9 สี, ฟอนต์ไทย 7 แบบ, ความโค้งมุม
  - **อื่นๆ:** ภาษา, ตัวจัดการแพ็กเกจ, บริการเสริม 10 ตัว, เครื่องมือ 8 ตัว และ preset 7 แบบให้กดครั้งเดียวแล้วติ๊กให้ครบ
  - ฝั่งขวาแสดงโครง folder, service ใน compose และสรุป rules ตามที่เลือกทันที
- **สิ่งที่ระบบสร้างให้:**
  - folder ของแต่ละส่วนพร้อม README บอกคำสั่งสร้างโค้ดเริ่มต้นของ framework นั้น
  - `docker-compose.yml` ที่มีฐานข้อมูลและบริการเสริมที่เลือก ส่วน service ของแอปอยู่ใน profile `app` จนกว่าจะมี Dockerfile
  - `.env.example`, `.gitignore`, `AGENTS.md`, `CLAUDE.md`
  - ลงทะเบียน path ให้เองโดยไม่ต้องผ่าน dialog map paths และไม่ทับไฟล์ที่มีอยู่แล้ว
  - ทดสอบจริงแล้ว: `docker compose config` ผ่านทุก preset, ลอง `up` stack ที่สร้างให้แล้ว Postgres รับ connection และ Redis ขึ้น, service ของแอปไม่ถูกเปิด
- **rules ใช้กับทุก provider:** rules อยู่ใน `AGENTS.md` ซึ่ง codex, agy, opencode และ cursor อ่านเอง ส่วน `CLAUDE.md` มีแค่ `@AGENTS.md`
  - ปุ่ม ✏ Rules แก้ `AGENTS.md` (หรือ `CLAUDE.md` เดิมของโปรเจครุ่นเก่า) และไม่มีปุ่ม Regenerate ด้วย AI แล้ว
  - Lead ทุก provider ได้ rules ของโปรเจค เดิมระบบอ่านแค่ `CLAUDE.md` ทำให้ Lead ที่ใช้ codex/agy/opencode/cursor ไม่เห็น rules ของโปรเจครุ่นเก่า
  - ระบบไม่ใส่ rules ซ้ำเมื่อ CLI ของ Lead อ่านไฟล์นั้นเองจาก cwd อยู่แล้ว
  - `AGENTS.md` ที่ cockpit วางให้ pane เอง (มี marker) ไม่ถูกนับเป็น rules ของโปรเจค
  - ไล่เช็คแล้วว่าโปรเจคที่มี `AGENTS.md` ของตัวเองไม่ทำให้ pane ที่ไม่ใช่ claude พลาดคำสั่งของ cockpit เพราะทั้ง 4 provider รับคำสั่งผ่านช่องของตัวเองอยู่แล้ว
- ลบโค้ดของระบบเดิมทิ้งหมด ได้แก่ `_RulesGeneratorThread`, `generate_project_rules_proc`, dialog อธิบายโปรเจค และ dialog รอ generate

### Fixed (แก้)

- **`takkub ma` หัวข้อ Lead noise เตือนรายงาน `done` ผิด:** วันที่งานเยอะ ระบบขึ้น `done ×50 (8.3/ชม.) ⚠ บ่อย` ทั้งที่มีงาน assign 68 ใบ ซึ่งคือรายงานหนึ่งใบต่องานตามปกติ ไม่ใช่ noise · ตอนนี้ `done`/`failed` นับเทียบกับจำนวนงานที่ assign ในช่วงเดียวกัน และเตือนเฉพาะเมื่อรายงานเยอะกว่างาน (รายงานซ้ำ) · kind อื่นยังใช้เกณฑ์ครั้งต่อชั่วโมงเหมือนเดิม
- **Code scanning #66 (high): ชื่อโปรเจคถูกแปลงเป็น HTML ใน mockup:** `docs/mockups/2026-11-05-new-project-template.html` ใส่ชื่อที่พิมพ์ลง `innerHTML` ตรงๆ ตอนนี้ escape ก่อนแล้ว · ทดสอบด้วย browser จริงโดยพิมพ์ `<img src=x onerror=…>` ข้อความแสดงเป็นตัวอักษร ไม่มี element `<img>` เกิดขึ้น และ handler ไม่ทำงาน · dialog จริงใน cockpit ก็ escape ชื่อในโครง folder ด้วย (Qt ไม่รัน script แต่ถ้าไม่ escape ชื่อที่มี `<b>` จะถูกแสดงเป็นตัวหนา)

## [v2.2.50] - 2026-11-05

### Changed (เปลี่ยน)

- **compose auto-down (#984) ทำงานอัตโนมัติล้วน ไม่มีค่าให้ตั้ง:** เอา `services.auto_down` ใน projects.json ออก ผู้ใช้ไม่ต้องเข้าไปแก้ไฟล์ config เอง ระบบตัดสินเองจากกฎความปลอดภัยเดิม คือ ต้องไม่มี pane ของโปรเจคทำงานอยู่, ข้าม stack ที่แท็บอื่นที่เปิดอยู่ใช้ร่วม, และเก็บ volume กับ image ไว้เสมอ · ถ้าอยากให้ stack ของโปรเจคไหนรันต่อ ให้บอก Lead แล้ว Lead จะสั่ง `takkub compose-keep` (ยกเลิกด้วย `--off`) ค่านี้อยู่ในหน่วยความจำของ cockpit จนกว่าจะ `--off` หรือ restart ไม่เขียนลงไฟล์

## [v2.2.49] - 2026-11-05

### Fixed (แก้)

- **pane codex ที่ assign ใหม่ไปโผล่ในห้องแชทของ pane อื่นใน cwd เดียวกัน (#983):** devops ที่ spawn ใหม่ได้ใบงานพร้อมประวัติของ backend แล้วหยุดทำงานเพราะสับสนว่าตัวเองเป็นใคร · ต้นเหตุมีสามต่อ:
  1. ตอน done ระบบเดา session codex ของ pane จาก "rollout ล่าสุดใน cwd" แต่ codex pane ที่เปิดใหม่ไม่เคยรายงาน id ของตัวเอง list กันชน (#824) จึงไม่รู้จัก id ของ backend และ rollout ที่ backend เพิ่งเริ่มก็ผ่านเงื่อนไขเวลา
  2. รอบถัดไป devops จึงสั่ง `codex resume <id ของ backend>` แล้วค้างที่ modal "open in another app"
  3. พอปิด pane เอง ระบบเก็บ PaneState ไว้เพราะ task ยังส่งไม่ถึง (#484) แต่เก็บ id นั้นไว้ด้วย assign ใหม่จึงเข้าห้องของ backend อีกรอบ

  ที่แก้:
  - ตอน done ผูก session codex เฉพาะ rollout ที่มี marker ของ pane ตัวเอง (#964) ถ้าหาไม่เจอ pane ใหม่จะเริ่ม session ใหม่แทนการเดา
  - ปิด pane เองที่ไม่ได้มาจาก done จะล้าง session id ที่เก็บไว้
  - ตอน spawn จะไม่ resume session ที่ pane อื่นถืออยู่

### Added (เพิ่ม)

- **cockpit ปิด docker compose stack ของโปรเจคบน local เองเมื่องานจบ (#984):** container ที่ pane เปิดไว้ (stack staging, DB, e2e) เคยรันค้างเป็นวันๆ และกิน RAM ใน VM ของ Docker ไปเรื่อยๆ · ตอนนี้ cockpit สั่ง `docker compose -p <stack> down` ให้ทุก stack ที่ label `working_dir` อยู่ใน path หรือ worktree ของโปรเจค เมื่อ:
  - `takkub end-session` และไม่มี teammate pane เหลืออยู่
  - ปิดแท็บโปรเจค
  - devops ส่ง done ที่ระบุว่า deploy prod แล้ว health ผ่าน และไม่มี pane อื่นของโปรเจคกำลังทำงาน

  container ที่ Exited ถูกลบไปด้วย ส่วน volume กับ image เก็บไว้ (ไม่ใช้ `-v`) · ข้าม stack ที่แท็บอื่นที่เปิดอยู่อ้าง path เดียวกัน · Lead ได้รายงานว่าปิด container ไหน คืน RAM ประมาณเท่าไร หรือ down ไม่สำเร็จเพราะอะไร · ทดสอบกับ docker จริงแล้ว: stack ทดลอง A (container รันอยู่หนึ่งตัวกับ Exited หนึ่งตัว) ถูก down, volume ยังอยู่, stack B และ container อื่นบนเครื่องไม่ถูกแตะ, และกรณีที่แท็บอื่นแชร์ path ถูกข้าม

## [v2.2.48] - 2026-11-05

### Fixed (แก้)

- **UI ค้าง 2 วินาทีเป็นระยะ (Windows) จาก thread `console-sweeper`:** `takkub ma` จับได้ว่าตอน UI ค้าง (สูงสุด 2.3 วินาที) thread ที่ค้างอยู่คือ `_win_console.py:_cb` · คำสั่ง snapshot หา console window ใช้ `EnumWindows` ที่ส่ง callback ภาษา Python ทุก top-level window (เครื่องปกติมีประมาณ 376 ตัว) และรันทุก 250 ms ทุก callback ต้องจับ GIL ใหม่ พอเครื่องยุ่ง แต่ละครั้งต้องรอนานจนเป็น GIL convoy · ตอนนี้ใช้ `FindWindowExW` ตามชื่อ class ให้ user32 กรองเอง Python จึงทำงานเฉพาะ window ที่ตรง · วัดจริงตอนมี thread อื่นกิน CPU: sweep หนึ่งครั้งจากเฉลี่ย 1834 ms (สูงสุด 2059 ms) เหลือ 96 ms ได้ window ชุดเดิมทุกตัว

## [v2.2.47] - 2026-11-05

### Fixed (แก้)

- **Docker Desktop ที่ pane เปิดตายตอน pane ปิดหรือส่ง done (Windows, #980 regression ของ #720):** สาเหตุจริงคือ Job Object ของ pane ตั้ง `KILL_ON_JOB_CLOSE` ไว้ และ process ทุกตัวที่ pane เปิดจะอยู่ใน job นี้ด้วย รวมถึงตัวที่เปิดแบบ detached ด้วย `start`/`Start-Process` ซึ่ง shell ที่สั่งเปิดปิดไปแล้ว ตอน teardown โค้ดปิด job ก่อน `_tree_kill` แล้ว Windows ก็ฆ่าทุกตัวในนั้นไปด้วย list ที่ปกป้อง Docker ไว้ (#720) อยู่ใน `_tree_kill` ซึ่งรันทีหลัง จึงไม่เคยได้ทำงาน · ตอนนี้ก่อนปิดจะไล่ดูสมาชิกใน job ถ้าเจอ process ของ Docker หรือลูกหลานของมัน จะปิด kill-on-close แล้วฆ่าเฉพาะตัวอื่นทีละ pid แล้วค่อยปิด handle · เพิ่ม helper ของ Docker 4.x (`com.docker.build`, `vpnkit`, `dev-envs`) เข้า list · ทดสอบกับ process จริงทั้งสองทาง: ปิด job แบบเดิม process ที่ detach ไว้ตาย ส่วนแบบใหม่รอด และตัวอื่นใน job ยังถูกเก็บครบ · ถ้า cockpit crash ไปเลยโดยไม่ได้ teardown handle จะถูกปิดโดย OS และ Docker ยังตายตาม (gap ที่เหลือ)
- **`takkub mcp add/allow` ไปไม่ถึง pane ของ gemini (agy) (#978):** agy อ่าน MCP จาก `~/.gemini/config/mcp_config.json` ไฟล์เดียวของทั้งเครื่อง และไม่มี flag ราย session (probe agy 1.5.0 แล้ว: ใส่ `plugins:` ใน agent.md ก็ไม่ start MCP ของ plugin) · ตอนนี้ตอน spawn pane agy จะ merge MCP ที่ผู้ใช้เพิ่มเองและ role นั้นได้ allow ลงไฟล์ของ agy (HTTP แปลงเป็น `serverUrl`/`headers`) · ไม่แตะ entry ที่ผู้ใช้เขียนเอง เพราะจดไว้ว่าเขียนอะไรลงไปบ้าง · ลบตัวที่เคยเขียนออกเมื่อ `takkub mcp remove` · ไม่ push MCP ที่ cockpit จัดการเอง (browser/graft/ccc) · ไฟล์ที่ parse แบบ JSON ล้วนไม่ได้จะไม่ถูกเขียนทับ · ข้อจำกัดที่บอกไว้ใน `takkub mcp allow/deny`: ไฟล์นี้ใช้ร่วมทั้งเครื่อง จึง deny ราย role สำหรับ agy ไม่ได้

- **`takkub worktree clean` ลบไฟล์ไปแล้วแต่รายงาน FAILED "is not a working tree" (#982):** `clean` ลบโฟลเดอร์ทุกใบพร้อมกันก่อน แล้วจึงลบ metadata ทีละใบ คำสั่ง `git worktree prune` ของใบแรกล้าง metadata ของใบอื่นที่ลบโฟลเดอร์แล้วไปด้วย `worktree remove` ของใบที่เหลือจึงล้มเหลว ทั้งที่จริงลบสำเร็จแล้ว และ branch ที่ merge แล้วถูกทิ้งไว้ (repro กับ git จริง: 4 ใบได้ REMOVED 1 ใบ FAILED 3 ใบ) · ตอนนี้ถ้า `remove` ล้มเหลวจะเช็คจาก `git worktree list` ถ้า git ไม่รู้จัก path นั้นแล้วถือว่าสำเร็จ แล้วลบ branch ต่อ ใช้กับทั้ง clean, merge, safe_remove และ force_remove
- **`--shards N` แล้ว shard หนึ่งทำงานทั้งชุดซ้ำกับ shard อื่น (#981):** ข้อความ shard บอกแค่ว่า "เนื้อหา task เหมือนกันทุก shard" แต่ไม่บอกว่าให้ทำส่วนไหน · ตอนนี้ถ้า task แบ่งเป็นส่วน `(A) (B) (C)` หรือ `1. 2. 3.` และจำนวนเท่ากับ shard แต่ละ shard จะได้ "ทำเฉพาะส่วน (X)" พร้อมระบุว่าส่วนอื่นเป็นของ shard ไหน ถ้าแบ่งแบบนั้นไม่ได้ จะบอก "ส่วนที่ i จาก N เท่านั้น ห้ามทำทั้งหมด" · ป้ายใน digest ใช้ชื่อ role จริง (เช่น `[frontend fan-out complete`) แทนคำว่า `qa` ที่เขียนตายไว้ · ส่วนที่ไปเปิดเป็น pane แทน subagent เป็นไปตามที่ออกแบบไว้เมื่อ task เข้าข่ายงานเบราว์เซอร์ (#848) และ cockpit แจ้งเหตุผลไว้ตอน assign

### Added (เพิ่ม)

- **`takkub mcp add <name> --url <URL>` ลงทะเบียน HTTP MCP server ได้โดยไม่ต้องผ่าน stdio bridge (#979):** ใส่ header ได้ด้วย `--header "K: V"` (ถ้ามีค่าต้องใส่ `--force`), `--header-env K=ENV_VAR` หรือ `--header-file K=PATH` สองแบบหลังทำให้ secret ไม่ไปอยู่บน argv · ส่งถึง claude (`--mcp-config`), codex (`url`/`http_headers`) และ agy (ข้อด้านบน) ส่วน opencode/cursor ไม่ใช้ชุด MCP ของ cockpit ซึ่งข้อความตอน add บอกไว้

## [v2.2.46] - 2026-11-04

### Fixed (แก้)

- **cockpit ตายเพราะ GPU driver (`d3d11.dll` access violation) แล้วเปิดกลับมาด้วย GPU แบบเดิม พร้อม Lead ทุกแท็บที่เริ่มใหม่หมด (#977):**
  - **ถ้ารอบก่อนตายใน GPU module บน Windows จะสลับไปเรนเดอร์แบบ software เอง 7 วัน:** ตอนบูต ถ้ารอบก่อนจบด้วย native crash จะดู Windows Event 1000 ของ process นั้น ถ้า module ที่ crash เป็นของ GPU (d3d11/dxgi/ไดรเวอร์ NVIDIA·Intel·AMD) จะเรนเดอร์แบบ software ต่อเนื่อง 7 วัน ทั้ง Chromium (`--disable-gpu`) และ Qt ฝั่ง main process ที่ crash จริง ฝั่ง Qt ใช้ software OpenGL (`opengl32sw.dll`) ซึ่งวัดแล้วว่าออกจาก `Direct3D11Rhi` และยังเรนเดอร์ได้ถูก (`QT_QUICK_BACKEND=software` ใช้ไม่ได้กับ WebEngine) · ใช้ `TAKKUB_FORCE_SOFTWARE_GPU=1/0` บังคับได้ทั้งสองทาง · `takkub ma` แสดง `native_crash_detected` และ `gpu_software_fallback` · macOS ยังไม่สลับเอง เพราะไม่มี event log ให้ดูว่า module ไหน crash
  - **Lead ทุกแท็บกลับมาคุยต่อจาก conversation เดิมหลัง crash:** snapshot ที่เขียนทุก 60 วินาทีเก็บ session ของ Lead ไว้ด้วย และทุกทางปิดปกติ (ปิดหน้าต่าง/restart/update) จะประทับ `clean_shutdown` ถ้าบูตครั้งถัดไปไม่เห็นค่านี้ (และ snapshot อายุไม่เกิน 1 ชม.) Lead แต่ละแท็บจะ `--resume` ได้ครั้งเดียว ถ้า resume ไม่ได้ (เช่น transcript หาย หรือเปลี่ยน provider) จะเปิด Lead ใหม่แทน ไม่ปล่อยแท็บว่าง · การปิดปกติยังเปิด Lead ใหม่เหมือนเดิม
  - **UI ค้างเกิน 30 วินาทีถูกบันทึกลง events.log ตั้งแต่ตอนที่ยังค้าง (`main_thread_wedged`):** เดิมบันทึกเฉพาะตอนฟื้นแล้ว การค้าง 3 นาทีก่อน crash จึงไม่เหลือร่องรอยเลย · ไม่บันทึกกรณีที่ watchdog เองก็หยุดไปด้วย (เครื่อง sleep)
- **`takkub worktree clean --path <dir>` ลบ worktree ที่สร้างเองนอก `wt/*` ได้แล้ว (#976):** เช่น `git worktree add --detach` ใต้ TEMP · เดิม guard ห้ามใช้ `git worktree remove` แต่ `clean` ก็มองไม่เห็น worktree แบบนี้ จึงลบไม่ได้ทั้งสองทาง · ใช้กฎความปลอดภัยชุดเดิม (pane ที่ยังใช้อยู่, dirty, commit ที่ยังไม่ merge, unlink junction ก่อนลบ) ไม่ลบ main worktree และข้อความ guard บอกทางนี้แล้ว
- **`takkub report check` ขึ้น SKIPPED ทั้งที่เครื่องมี Node Playwright (#975):** ตอนนี้หาใน global npm root และ npx cache (`%LOCALAPPDATA%/npm-cache/_npx/*` และ `~/.npm/_npx/*`) ก่อนจะ skip และรับ `--playwright <path>` เพิ่ม · ทดสอบกับ npx cache จริงในเครื่อง: ตรวจครบ 360/390/768/1440 และจับเคสล้นจอได้ถูก
- **UI ค้าง 14.5 วินาทีจาก GIL convoy กับ graft autobuild (#973):** loop ที่ stat ไฟล์ทีละพันใน thread `graft-build-*`/`graft-live-resync-*` ตอนนี้พักสั้นๆ ทุก 48 ไฟล์ · วัดจริง: main thread stat 1000 ไฟล์ข้าง thread pathlib ที่กิน CPU ใช้ 11.3 วินาที ใส่ yield แล้วเหลือ 0.105 วินาที
- **watchdog respawn pane ซ้ำ 3 รอบทั้งที่ค้างที่จอเดิมทุกรอบ (#970):** ถ้า respawn แล้วกลับไปค้างที่จอเดิมทุกบรรทัด จะส่งให้ Lead ดูแทนการ respawn อีกรอบ (เพราะ respawn เริ่มงานใหม่จากต้น) · `stuck_pane_recover` บันทึก provider, scope, รอบที่, `at_ready_prompt` และ `busy_marker` เพิ่ม เพื่อให้รอบหน้าแยกได้ว่าค้างแบบไหน

## [v2.2.45] - 2026-11-04

### Added (เพิ่ม)

- **แท็บ PM สั่งงานถึง Lead ของแต่ละโปรเจคได้แล้ว (`takkub pm send --project <ชื่อ> "<งาน>"`):** เดิม PM อ่านได้อย่างเดียว เวลาจะให้โปรเจคไหนลงมือ เจ้าของต้อง copy ข้อความไปวางเองที่ Lead ทีละแท็บ · ตอนนี้บอก PM ได้เลยว่า "สั่งเลย" PM จะส่งงานเข้า Lead ของโปรเจคนั้น และ Lead เห็นเป็น `[PM → lead] สั่งงาน (เจ้าของสั่งผ่านแท็บ PM …): <งาน>` ถ้าแท็บโปรเจคนั้นยังไม่เปิด งานจะรอไว้ แล้วส่งให้ทันทีที่ Lead ของแท็บนั้นเปิด · cockpit รับคำสั่งนี้เฉพาะจาก Lead ของแท็บ PM ที่มี Lead token เท่านั้น และไม่ส่งเข้าโปรเจคที่ไม่รู้จักหรือเข้าแท็บ PM เอง · ข้อจำกัด: Lead token เป็นของทั้ง cockpit ไม่ได้แยกต่อโปรเจค จึงเชื่อชื่อโปรเจคที่ผู้ส่งแจ้งมา เหมือนคำสั่ง Lead อื่นๆ

## [v2.2.44] - 2026-11-04

### Fixed (แก้)

- **ป๊อปอัป "WARNING: Claude Code running in Bypass Permissions mode" เด้งทุก pane ทุกครั้งที่เปิด claude:** Claude Code 2.1.3xx จำการกด "Yes, I accept" ไว้ใน `~/.claude/settings.json` (`skipDangerousModePermissionPrompt`) แต่ cockpit เปิด claude ทุก pane ด้วย `--setting-sources project,local` ซึ่งข้ามไฟล์ settings ระดับ user จึงถามใหม่ทุกครั้ง · ตอนนี้ไฟล์ `--settings` ที่ cockpit ส่งให้ทุก pane (Lead + teammate ทุกแบบ) ใส่ค่านี้ไว้เอง · ทดสอบกับ claude 2.1.316 จริงผ่าน PTY ด้วย flag ชุดเดียวกับ pane: ข้ามป๊อปอัปแล้วถึงหน้าพิมพ์ทันที

## [v2.2.43] - 2026-11-03

### Fixed (แก้)

- **pane ของ agy (gemini) ไม่มี shell เลยรัน `takkub done` ไม่ได้ (#969):** ตั้งแต่ 2.2.40 (#961) cockpit ส่ง instruction ให้ agy ผ่าน `--agent <custom>` ซึ่งใน TUI ของ agy ถ้า custom agent ไม่ประกาศ `tools:` จะได้แค่ tool พื้นฐาน (view_file/manage_task/send_message …) ไม่มี `run_command` ทำให้ pane ทำงานเสร็จแต่ค้าง stalled (ตอนทดสอบใน `agy -p` มี tool ครบ เลยดูเหมือนไม่มีปัญหา) · ตอนนี้ agent.md ประกาศรายชื่อ tool ที่ทดสอบกับ agy 1.4.12 TUI แล้วว่าใช้ได้ทุกตัว (ใส่ชื่อที่ agy ไม่รู้จักแม้แต่ตัวเดียว executor จะพังทั้งตัว) · ทดสอบกับ agy TUI จริงโดยใช้ instruction ของ qa ชุดเดิม: shell รันได้ · ข้อจำกัด: tool กลุ่ม browser_* ใช้กับ custom agent ไม่ได้ (registry ไม่มี)
- **guard บล็อก commit ใน pane ที่ใช้ `--isolation worktree` (#972):** คำสั่งอย่าง `cd <worktree> && … && cd apps/api && … && git commit` ถูกปฏิเสธ `git_lead_only:commit` เพราะ guard เอา `cd apps/api` (path relative) ไปต่อกับ cwd ของ session ซึ่งเป็น shared tree แทน worktree · ตอนนี้ `cd`/`-C` แบบ relative จะต่อจาก `cd` ก่อนหน้า ถ้าออกไปนอก worktree (`cd ..`, `../<role อื่น>`, `~`, path ของ shared tree) ยังถูกบล็อกเหมือนเดิม และใน loop ก็ยังตัดสินแบบเดิม
- **`takkub worktree clean` มองไม่เห็น worktree แบบ detached (#974):** worktree สำหรับ verify ที่ pane สร้างด้วย `git worktree add --detach` ไว้ใต้ managed root ไม่ถูกนับ clean จึงตอบว่า "nothing to clean" แต่ guard ก็ห้ามใช้ `git worktree remove` เอง (กิน disk ค้าง 2.4 GB) · ตอนนี้ `list`/`clean` เห็น worktree พวกนี้ด้วย และลบเฉพาะตัวที่ merge แล้ว + tree สะอาด + อายุเกิน 30 นาที ถ้ามี commit ที่ยังไม่ merge จะเก็บไว้เสมอแม้ใส่ `--force` (detached ไม่มี branch ไว้เก็บ commit) และไม่ลบ branch ใดๆ
- **watchdog ฆ่า pane งาน deep ที่กำลังรอ background poll ของตัวเอง (#968):** devops ที่กำลังรอ idle window ของ prod ส่ง `takkub progress` เป็นระยะ ทำให้ตัวนับ "ไม่มี progress" ถูก reset ไปเรื่อยๆ ซึ่งไปปิด gate งาน deep (#731) พอเลยระยะผ่อนผันของ child process แล้ว เส้นทาง content_static ก็ฆ่า pane พร้อม poll ทิ้ง · ตอนนี้ pane งาน deep จะไม่ถูกฆ่าอัตโนมัติไม่ว่าจะเข้าเส้นทางไหน Lead จะได้แจ้งเตือนไม่เกินทุก 30 นาที พร้อมบอกว่าเป็นกรณีจอนิ่งหรือไม่มี progress · pane ที่ไม่ใช่งาน deep ยังกู้คืนอัตโนมัติเหมือนเดิม

### Changed (เปลี่ยน)

- ruff 0.17.2 → 0.17.3 (dev, #971)

## [v2.2.42] - 2026-11-02

### Fixed (แก้)

- **Resume บน desktop แล้ว PWA ไม่ตาม (#967):** cockpit จำ session ของ codex Lead ไว้ตั้งแต่ตอน spawn แต่การ `/resume` ใน codex บน desktop สลับไปใช้ไฟล์ rollout อื่นโดยที่ cockpit ไม่รู้ และตอน resume codex ก็ไม่บันทึก developer_instructions (รหัสจาก #964) ลงไฟล์ด้วย · ตอนนี้ cockpit ดูว่า process ของ codex Lead เปิดไฟล์ rollout ไหนอยู่จริง (เช็กบน background thread ทุก 3 วิ) แล้วผูก session ตามนั้น ไม่ว่าจะ resume จากมือถือ, desktop หรือ `/resume` ใน codex ก็เห็นตรงกันทั้งสองฝั่ง รวมถึง session ที่เก่ากว่า 1 วัน · ทดสอบกับ codex TUI จริงแล้ว: หลัง `/resume` cockpit เปลี่ยน session เองและ mirror อ่านข้อความใหม่ได้
- **ข้อความใหม่ไม่ขึ้นบนมือถือจนกว่าจะกด Refresh (#967):** Cloudflare quick tunnel (`*.trycloudflare.com`) กัก SSE ไว้ทั้ง stream (วัดแล้ว: เปิด stream ได้แต่ไม่ได้ event เลยสักตัว) ข้อความเลยไปขึ้นแค่ตอนครบ 30 วิแล้ว PWA โหลด history ใหม่ · ตอนนี้ server ส่ง `hello` ทันทีที่ต่อ SSE ถ้า PWA ไม่ได้รับภายใน 6 วิจะสลับไปใช้ long-poll (`/api/lead/poll` ซึ่งผ่าน tunnel ได้) โดยใช้ handler เดิมทั้งหมด · ผ่าน quick tunnel จริงข้อความขึ้นเองใน 3.7–6.3 วิ (เดิม 30 วิ) รวมถึงข้อความที่เริ่มจากที่อื่นขณะมือถือเปิดค้างไว้ · localhost/tunnel ที่ส่ง SSE ได้จะยังใช้ SSE เหมือนเดิม · bump `sw.js` CACHE_NAME → v49

## [v2.2.41] - 2026-11-02

### Fixed (แก้)

- **pane แบบ `--isolation worktree` stage/commit บน branch wt/* ไม่ได้ (#966):** ใน linked worktree คำสั่ง `git add/commit` เขียน index ที่ `<main>/.git/worktrees/<id>/` และ objects/refs ที่ `<main>/.git` ซึ่งอยู่นอก workspace พอ sandbox ของ claude เปิดอยู่ (macOS) ก็สร้าง `index.lock` ไม่ได้ · ตอนนี้ claude ได้ `--add-dir <main .git>` แบบเดียวกับที่ codex ได้ตั้งแต่ #947 (เอกสารของ Claude Code ยืนยันว่า path จาก `--add-dir` เขียนได้จาก Bash ที่อยู่ใน sandbox) และ agy ได้ `--add-dir` ด้วย · ทดสอบใน worktree จริงแล้ว: ตรวจหา gitdir ถูกต้อง และ claude ที่ใส่ `--add-dir` commit บน branch wt/ ได้ · opencode ไม่มี sandbox สำหรับการเขียนไฟล์ · cursor ยังทดสอบไม่ได้เพราะเครื่องนี้ไม่ได้ติดตั้ง

## [v2.2.40] - 2026-11-02

### Fixed (แก้)

- **agy และ cursor ไม่วาง `AGENTS.md` ลง repo แล้วเหมือนกัน (#961 ส่วนสุดท้าย):** agy ใช้ custom agent ต่อ pane (`--agent`, ไฟล์อยู่ที่ `~/.gemini/config/agents/takkub-<cockpit>-<project>-<role>/`) ซึ่งทำงานเฉพาะ process ที่เลือกมันเท่านั้น และถูกลบตอนปิด pane/ปิด cockpit (ชื่อมี hash ของ cockpit ตัว dev กับ prod เลยไม่ลบของกันและกัน) · ทดสอบกับ agy 1.4.12 TUI ของจริงแล้ว: ทำตาม cheatsheet และยังใช้ tool ได้ปกติ · cursor ส่ง cheatsheet ทั้งก้อนไปกับข้อความงานแรก · ตอนนี้ provider ที่ ship ครบทุกตัวไม่เขียนอะไรลงโฟลเดอร์โปรเจคอีกแล้ว
- **codex Lead ได้ session id ตัวจริง (#964 ต่อ):** ข้อความ developer ของ pane codex แต่ละตัวมีรหัสเฉพาะของ pane ฝังไว้ ไฟล์ rollout ที่มีรหัสนี้คือ session ของ pane นั้นจริงๆ cockpit จึงผูก `session_uuid` จากรหัสนี้แทนการเดาว่าเป็น "ไฟล์ใหม่สุดใน cwd" ทั้ง resume และ Remote mirror ใช้ id ตัวจริงแล้ว · `takkub doctor --live` แสดงไฟล์ transcript และ originator ที่ resolver เลือกจริง (claude + codex) · ทดสอบ end-to-end บน cockpit แยกบ้าน + Remote PWA (มือถือจำลองด้วย Playwright): คำตอบของ codex Lead ขึ้นบนมือถือ ทั้งตอนที่มี teammate และ `codex exec` ที่ใหม่กว่าอยู่ใน cwd เดียวกัน และรายการ resume มีแค่ session ของ Lead
- **UI ค้าง 11.4 วิตอน boot (#965):** การ probe `claude --version` บน main thread ค้างเกิน timeout 3 วิ เพราะ pipe ถูก process ลูกของลูกถือไว้ · ตอนนี้อ่านเวอร์ชันจาก `package.json` ของ claude โดยไม่ต้องรัน process, cache ไว้ต่อ binary และถ้าจำเป็นต้องรันจริงจะเขียน output ลงไฟล์ (หยุดตรง 3 วิพอดี) · Remote mirror ไม่ glob ทั้ง store ของ claude ทุก 2 วิระหว่างรอ transcript ของ Lead อีกแล้ว (เช็กโฟลเดอร์ที่คาดไว้ทั้งสองแบบก่อน แล้วค่อย glob ไม่เกินครั้งละ 30 วิ)

## [v2.2.39] - 2026-11-02

### Fixed (แก้)

- **pane codex/opencode ไม่วาง `AGENTS.md` ลง repo ของ user อีกแล้ว (#961):** คำสั่งของ pane (cheatsheet teammate และ policy ของ Lead) ส่งผ่านช่องทางของ CLI เองแทน · codex ใช้ `-c developer_instructions` (ข้อความยาวเกินบรรทัดคำสั่ง Windows จะชี้ไปที่ไฟล์แทน) · opencode ใช้ `instructions` ใน `OPENCODE_CONFIG_CONTENT` · ไฟล์จริงอยู่ที่ `runtime/pane-instructions/` ไม่ใช่ในโปรเจค · ทดสอบกับ codex-cli 0.164 และ opencode 1.19.4 ของจริงแล้ว · agy และ cursor ยังไม่มีช่องทางที่ยืนยันได้ เลยยังวาง `AGENTS.md` ระหว่างที่ pane เปิดอยู่ (ลบตอนปิดเหมือนเดิม) · บรรทัดที่เพิ่มใน `.git/info/exclude` ติดป้ายไว้แล้ว และถูกลบออกตอนเก็บกวาด

## [v2.2.38] - 2026-11-01

### Fixed (แก้)

- **Remote PWA ไม่เห็นคำตอบของ Lead ที่เป็น codex (#964):** ตอนที่ยังไม่รู้ session id ของ Lead ตัวหาไฟล์ rollout จะเลือก "ไฟล์ใหม่สุดที่ cwd ตรงกัน" แต่ pane codex ทุกตัวในโปรเจคใช้ cwd เดียวกัน มันเลยไปจับไฟล์ของ reviewer ที่เพิ่ง spawn วันนี้แทน Lead ที่รันมาตั้งแต่เมื่อวาน แล้ว cache ค้างไว้ · ตอนนี้ข้าม session ของ teammate (บรรทัดแรกเป็น `[ROLE:` / `[SESSION GOAL` / spawn opener) และ `codex exec` (review/critic แบบ headless) · ไฟล์ที่ยังไม่มีบรรทัด user จะใช้เป็นตัวสำรองเท่านั้นและไม่ cache · resume picker บนมือถือคัด teammate แบบ one-shot และ `codex exec` ออกด้วย

## [v2.2.37] - 2026-10-31

### Fixed (แก้)

- **shard ของ `--shards N --isolation worktree` ใช้ worktree อันเดียวกัน (#960):** registry ที่จำ worktree ไว้ใช้ซ้ำตอน fix-loop ใช้ key (card, role หลัก) shard 2 จึงไปหยิบ worktree ของ shard 1 · ตอนนี้ key ด้วยชื่อ instance (`frontend#2`) และไม่ reuse worktree ที่ pane อื่นถืออยู่
- **AGENTS.md ที่ cockpit วางไว้บล็อก CLI ที่ user เปิดเองในโปรเจค (#961, บางส่วน):** บรรทัดแรกของไฟล์ (ทั้ง teammate และ Lead) บอกตรงๆ ว่าถ้าไม่มี `TAKKUB_ROLE` (ไม่ได้อยู่ใน pane) ให้ข้ามไฟล์ทั้งไฟล์ · `takkub worktree clean` กวาด branch `wt/*` ที่ worktree หายไปแล้วด้วย (merge แล้ว = ลบ, ยังมี commit ไม่ merge = เก็บ เว้นแต่ `--force`) · ส่วนที่ยังค้าง: ส่ง instruction ผ่านช่องทางของ provider แทนไฟล์ใน repo
- **watchdog ปลุก Lead ที่ idle รอ user ตอบ (#962):** แจ้ง "lead เงียบ อาจค้างจริง" ยิงเข้า pane ของ Lead เองเป็น user turn · ตอนนี้ถ้า pane ที่ค้างคือ Lead จะลง event 🔴 ใน `takkub ma` อย่างเดียว ไม่ inject (teammate ยังแจ้ง Lead ตามเดิม)
- **auto-issue เปิดบั๊ก "ส่งใบงานไม่สำเร็จ" จาก respawn ปกติ (#963):** `task_delivery_failed reason=session_replaced` (session ถูกแทนระหว่างส่ง — respawn/restart/assign ทับ ซึ่ง path ใหม่รับงานต่อเอง) นับเป็น routine แบบเดียวกับ `pane_closed`
- **CodeQL file-system race 2 จุดใน validator ของ security-audit skill (#64/#65):** Windows path เปิดไฟล์ก่อนแล้วค่อย lstat + เทียบ identity กับ descriptor (ไม่มีช่อง check-then-use)

## [v2.2.36] - 2026-10-28

### Fixed (แก้)

- **skill กลางของทุกโปรเจคถูกลบเหลือแต่โฟลเดอร์ว่าง (#958) — ร้ายแรง:** บน Windows git มองทะลุ junction `.claude/skills/<name>` ที่ cockpit ทำไว้ใน worktree แล้วลบไฟล์ของ skill store กลางทิ้ง (เกิดจริง 2 ครั้ง: `git worktree remove` ล้าง 24 skill ใน 1 วินาที · `git reset --hard` หลัง commit wip ที่มีไฟล์ `.claude/` อีก 4) · แก้: worktree ได้**สำเนา** skill แทน junction · link point ทุกตัวถูกใส่ใน `.git/info/exclude` (git ไม่เห็น ไม่ add ไม่ลบ) · guard ห้ามทุก role รวม Lead รัน `git worktree remove` เอง ให้ใช้ `takkub worktree merge/clean` ที่ถอด link ก่อนลบ
- **worktree สร้างจาก HEAD เก่าของเครื่อง ไม่ใช่ upstream (#959):** ถ้า checkout หลักตามหลัง upstream ที่ fetch ไว้แล้ว (และไม่มี commit ของตัวเองที่ยังไม่ push) worktree จะเริ่มจาก upstream · `done` auto-commit ไม่เก็บไฟล์ใต้ `.claude/` อีก · guard ไม่ตัดสิน git ด้วย `cd` ที่อยู่หลังคำสั่ง git แล้ว (`cd <worktree> && git merge …; cd .. && ls` เคยโดนบล็อกเหมือนอยู่ shared tree)
- **done notice นับ "38 commit ahead" และเตือน trailer AI ของ commit ที่อยู่บน origin อยู่แล้ว (#957):** นับ/สแกนเฉพาะ commit ที่ยังไม่อยู่บน remote branch ใดๆ และไม่อยู่ใน HEAD ของ checkout หลัก

### Added (เพิ่ม)

- **Cloudflare security-audit skill มากับโปรแกรม:** audit ความปลอดภัยของ source code แบบหลาย agent (MIT, upstream c1c8a8c) ติดตั้งให้ทุกโปรเจคผ่าน global skill store อัตโนมัติ (ไม่ทับ skill ชื่อเดียวกันของ user · ปิดรายโปรเจคด้วย `skills_exclude`) · validator ใช้บน Windows ได้แล้ว · wheel รวมไฟล์ทุกไฟล์ของ skill ที่ ship (เดิมใส่แค่ `SKILL.md`)
- **`takkub doctor` เตือน MEMORY.md บวม:** index ของ memory ถูกส่งซ้ำทุก turn (วัดจริง 23.9KB ≈ 10.6k token/turn) → เตือนเมื่อเกิน 10KB

### Changed (เปลี่ยน)

- **ลด token ต่อ turn:** คำอธิบายของ skill ที่ ship 6 ตัวสั้นลง (ทุก pane แบก catalog นี้ทุก turn) · กฎ Lead เรื่องเก็บ MEMORY.md ให้สั้น

## [v2.2.35] - 2026-10-28

### Added (เพิ่ม)

- **PM — แชท project manager ดูภาพรวมทุกโปรเจค:** แถบ **🧭 PM** เหนือหัว PROJECTS ใน sidebar (PM ไม่ใช่โปรเจค จึงไม่อยู่ในรายการโปรเจค) กดเพื่อเปิด/ไปที่ PM · ปุ่ม ⏻ ปิด PM เมื่อไม่ใช้ — PM เป็นแชทแบบเดียวกับ Lead (เลือก provider claude/codex/gemini ได้ด้วยเมนู Lead provider ตอนอยู่ที่แท็บ PM) · PM อ่านอย่างเดียวและไม่มีทีม ใช้ตอบคำถามเช่น "2 วันที่ผ่านมามีโปรเจคไหนค้างอะไรบ้าง" · บทบาทอยู่ที่ `docs/pm/role.md`
- **`takkub pm summary --days N [--pending] [--project X]` / `takkub pm projects` / `takkub pm backlog --project X`:** รายงานข้ามโปรเจคแบบอ่านอย่างเดียว ดึงจาก ledger, done report (รวม REMAINING) และ backlog · ใบงานที่เป็นแค่ `อ่านไฟล์นี้: "<path>"` จะแสดงหัวข้อจริงจากไฟล์ใบงานแทน
- **issue ของ cockpit ต้องมีเลขเวอร์ชันเสมอ:** `takkub issue new` เติม `cockpit version: <ver> · <os>` ทุกครั้ง (เดิมจะข้ามถ้าเนื้อหามีคำว่า "version" อยู่แล้ว) · guard ไม่ให้ใช้ `gh issue create --repo takkub/agent-takkub` ตรงๆ · ฟอร์ม issue บน GitHub บังคับกรอกเวอร์ชันกับ OS
- **`takkub provider list` แสดง claude ด้วย (#955)** พร้อมสถานะปิด (toggle) และติดโควตาของทุก provider

### Fixed (แก้)

- **close pane ที่มีงานค้างแล้ว assign ใหม่ทันที ทำให้ได้งานซ้ำ 2 ใบ (#954):** งานที่ยังไม่ถึง pane จะรอ 10 วินาทีก่อนส่งต่อให้ pane ใหม่ ถ้า Lead assign ใหม่ภายในช่วงนั้น ใบใหม่จะใช้แทนใบเดิม
- **post-compact status ใส่ byte ดิบของ terminal ลงใน prompt ของ Lead (#956):** ใช้หน้าจอที่ render แล้ว (หรือ transcript ที่ตัด escape ออกหมด) ไม่กี่บรรทัด
- **prompt ของ Lead บอกว่า "claude ปิด → Claude รับแทน" (#955):** ไม่ใส่ claude ในรายการ provider ที่ถูกแทนแล้ว และบอกชัดว่าเป็นสถานะตอน spawn

- **โควตาหมดแล้ว pane ถูก park รอ 5 ชม./44 ชม. แทนที่จะย้าย provider (#951):** นโยบาย `park` ใช้กับการรอสั้นๆ เท่านั้น ถ้า reset ไกลกว่า `park_max_wait_min` (ค่าเริ่มต้น 30 นาที ตั้งได้ใน `quota-policy.json` หรือ `quota_reroute` ของโปรเจค · ≤0 = รอเสมอแบบเดิม) งานจะย้ายไป provider ที่ว่าง และ park ก็ต่อเมื่อไม่มี provider อื่นให้ย้ายแล้ว
- **assign ใหม่ด้วย `--provider claude` ยังติดสถานะ stalled:quota ของ gemini (#945):** assign ใหม่ล้างสถานะโควตาของงานเดิมทิ้ง จึงไม่ถูก park ซ้ำ 19 วินาทีหลัง spawn
- **Lead ได้ done digest ซ้ำ (#948):** ถ้าบรรทัด digest มีชื่อ provider (`[frontend · claude] done`) ระบบจะหา role ไม่เจอ เลยนึกว่ายังส่งไม่ถึงแล้วส่งซ้ำอีกรอบใน 2 นาทีต่อมา
- **`git worktree add` timeout แล้วถอยไปรันใน checkout หลักแบบเงียบๆ (#949):** timeout ของ `worktree add` เพิ่มเป็น 300 วินาที (`TAKKUB_GIT_WORKTREE_ADD_TIMEOUT_S`) และถ้าเป็น git repo จะปฏิเสธ assign แทน · จะถอยไปใช้ shared cwd ก็ต่อเมื่อไม่ใช่ git repo หรือ repo ยังไม่มี commit เท่านั้น
- **codex ใน `--isolation worktree` ทำ `git add/commit` ไม่ได้ (#947):** pane ได้สิทธิ์เขียน `.git` ของ repo หลักผ่าน `--add-dir` (ซึ่งเก็บ index/objects/refs ของ worktree)
- **commit จาก pane มี `Co-Authored-By: Claude` (#950):** Claude pane ปิด attribution (`attribution` + `includeCoAuthoredBy`) · ข้อความเสนอ merge จะเตือนเมื่อ branch มี trailer ของ AI ไม่ว่ามาจาก provider ไหน (codex/agy/opencode/cursor ไม่มี setting ให้ปิด จึงตรวจที่ branch แทน)
- **การ์ด backlog ที่ assign สร้างเองไม่ปิดเองหลัง done (#953):** การ์ดที่ระบบสร้างให้จะปิดเองเมื่อทุก pane ส่ง done ครบ ส่วนการ์ดที่เจ้าของเขียนเองยังรอยืนยันเหมือนเดิม · `backlog list/pending` เคลียร์การ์ดที่งานจบไปโดยไม่มี done (pane ถูกปิด/ถูกแทนที่) ไปที่ "รอยืนยัน" · ป้าย "ดอง" ขึ้นเฉพาะการ์ดที่ยังเปิดอยู่
- **auto-issue "UI ค้าง" ทั้งที่ทั้งเครื่องค้าง (#946):** stall ที่เกิดใกล้ stall แบบ whole-process ±120 วินาที ถือเป็นการค้างของเครื่องเดียวกัน (marker sleep-gap ถูกเขียนหลังจาก scan ไปแล้ว)
- **ข้อความ guard `lead_context` (#952):** บอกให้ชัดว่า `> file` ใช้ไม่ได้เหมือนกับ pipe (การอ่านจะนับก็ต่อเมื่อ output ถึง Lead)
- **CodeQL #62/#63:** เทส #928 ใช้ chmod 0o500/0o700 แทน 0o555/0o755
- deps: ruff 0.17.2 · github/codeql-action 4.39.1

## [v2.2.34] - 2026-10-26

### Added (เพิ่ม)

- **รายงานลูกค้าสวยพร้อมส่งโดยไม่ต้องเขียน `<style>` เอง (#927):** `--title` กลายเป็น hero (+`--subtitle`, ธีมสี `--accent`) · ตารางหัวสี/zebra/ขอบมน · **ตารางกลายเป็นการ์ดบนมือถือ** (builder เติมชื่อคอลัมน์ให้เอง) · component `callout` / `pill` / `td.hl` / `ref` · dark mode + พิมพ์ได้
- **`takkub report check <file.html>` (#927):** จับภาพ 360/390/768/1440 + เช็กล้นจอ ใช้ได้กับรายงานใดก็ได้ · `mobile-check.cjs` ไม่ค้าง `#retest` แล้ว หา playwright เอง
- **`takkub --version` (#939)** และ `takkub issue new` ใส่เวอร์ชัน cockpit ให้อัตโนมัติ

### Fixed (แก้)

- **cockpit crash ตอนตั้งเวลาปลุกหลังชนโควตา (#930, high):** reset ที่ไกลเกิน ~24.8 วัน (เช่นรอบรายเดือน) ทำ `QTimer` overflow ตอนนี้ตั้งเวลาเป็นช่วงๆ แทน (แก้ทั้ง 4 จุด)
- **codex pane ตายเพราะบัญชีไม่รองรับโมเดลที่ตั้งไว้ (#931):** ระบบเห็น error `model not supported` แล้วย้ายงานไป provider อื่นต่อให้ ไม่ทิ้งงาน
- **Lead ถูก park ว่าชนโควตาทั้งที่ยังทำงานได้ (#938):** มิเตอร์ 100% อย่างเดียวไม่ park pane ที่กำลังทำงานอยู่ และถ้า park ไปแล้วแต่ยังทำงานต่อ ระบบยกเลิกเอง
- **worktree snapshot ตอนปิด commit ไฟล์ skill 207 ไฟล์เข้า branch งาน (#934):** ไม่กวาดไฟล์ของ cockpit/CLI (`.claude/` ฯลฯ) แล้ว และข้อความ "พร้อม merge" เตือนเมื่อ branch มี commit `wip(...)`/ไฟล์ `.claude/`
- **assign ที่ถูกปฏิเสธทำให้ assign ใหม่ที่ถูกต้องหายเงียบ (#936):** ไม่ถูกนับเป็น "already queued" แล้ว
- **Lead ได้ done ซ้ำของเก่า 17 นาทีต่อมา + reminder backlog แนบทุก digest (#937)**
- **done แล้วไม่มีไฟล์ report (#935):** ตัวกันซ้ำเคยดูแค่บรรทัดแรก (`STATUS: done [skill: X]`) ตลอดอายุ process
- **`takkub worktree clean` ช้าเกิน 120 วินาที (#933):** ลบโฟลเดอร์ worktree แบบขนาน
- **งานหายเงียบเมื่อ pane ที่ assign ไปไม่มี session เลย (#942):** แจ้ง Lead เป็น `spawn-failed` ทันทีให้ assign ใหม่ แทนที่จะเก็บเงียบไว้ใน pane health
- **แจ้ง "⏳ <role> รอผู้ใช้ตอบคำถาม" ทั้งที่ pane กำลังทำงานอยู่ช่วง boot (#941):** pane ที่ยังส่ง output กลางเทิร์นไม่นับว่ารอผู้ใช้
- **watchdog แจ้ง Lead ซ้ำทุก 30 นาทีสำหรับ shell pane ที่ idle (#940):** footer อ่านไม่ได้ลง log อย่างเดียว
- **pane ลองคำสั่ง `rm -rf C:/x` ซ้ำ ค้าง prompt 2 นาทีทุกรอบ (#929):** guard ปฏิเสธทันทีพร้อมเหตุผลที่โมเดลอ่านได้
- **โฟลเดอร์ใน claude-config เป็นของ root ทำให้ pane เขียนไม่ได้ (#928, macOS/Linux):** ซ่อมเองโดยไม่ต้องใช้ sudo ข้อมูลเดิมเก็บไว้ข้างๆ
- กฎใหม่ทุก provider: ไฟล์ชั่วคราวต้องอยู่ใต้ `$TAKKUB_ARTIFACTS_DIR` เท่านั้น

## [v2.2.33] - 2026-10-26

### Fixed (แก้)

- **`takkub ma` ตรวจ Security tab ของ GitHub ไม่ครบ:** เดิมดูแค่ code scanning จึงบอกว่า "ไม่มี alert" ทั้งที่ GitHub ขึ้น 5 ใบ (Dependabot) ตอนนี้มีหัวข้อ **Dependabot alert** (เรียงตามความรุนแรง บอกเวอร์ชันที่แก้) และ **Secret scanning alert** (ไม่พิมพ์ตัว secret ออกมา) พร้อมขั้นตอนทำต่อในแผน
- **deps:** virtualenv 21.14.13 + filelock 4.2.1 (#925 #924) ปิด Dependabot alert 5 ใบ (high 2)

## [v2.2.32] - 2026-10-24

### Added (เพิ่ม)

- **ล้างข้อมูล Figma ที่ค้างอยู่ให้อัตโนมัติตอนบูต (ทุกเครื่อง):** ทำครั้งเดียวต่อเครื่อง ทั้งแอปปกติและ Docker headless ไม่แตะ dev checkout
  - ล้างเฉพาะในส่วน MCP/plugin (`mcpServers`, OAuth token, plugin ที่เปิดไว้, plugin cache, สิทธิ์ MCP ของ role, skill `figma*`, `secrets/figma.json`) ชื่อโปรเจกต์หรือ path ที่บังเอิญมีคำว่า figma ไม่ถูกแตะ
  - backup ทุกไฟล์ไว้ที่ `backups/figma-removed-<วันที่>/` ก่อนแก้เสมอ
  - ถ้าผู้ใช้เพิ่ม Figma MCP กลับมาเองภายหลัง ระบบจะไม่ลบซ้ำ
  - เคยทำแค่บนเครื่อง maintainer ด้วยสคริปต์แยก
- **`takkub backups list | prune [--yes]`:**
  - ดูว่าใน `DATA_HOME/backups` มีอะไร ขนาดเท่าไร อายุกี่วัน
  - ลบได้เฉพาะของที่อายุเกิน 14 วัน และ migrate เป็น V2 เสร็จแล้ว ถ้าไม่ใส่ `--yes` จะแค่บอกว่าจะลบอะไร (dry run)
  - เตือนก่อนว่าถ้าลบ `v1-archive-*` จะย้อนไปเวอร์ชันเก่าไม่ได้
  - `takkub doctor` ขึ้นเตือนเมื่อ backup เกิน 1 GB
- **กฎกลาง (`docs/lead/anti-patterns.md`):** ทุกการแก้ต้องอยู่ในตัวโปรแกรม ห้ามแก้แค่เครื่องเดียวด้วย .bat/สคริปต์

### Fixed (แก้)

- **#926 guard ล็อก Lead ทั้งระบบเมื่อ import พัง:**
  - guard `lead_context` เคยปฏิเสธทุกเครื่องมือ รวมถึง `git checkout` ที่ต้องใช้ซ่อม ตอนนี้ถ้าตัว guard เองเช็คไม่ได้ จะปล่อยผ่านพร้อมเตือน
  - `pane_guard` ที่อ่านนโยบายทีมไม่ได้ จะบอกสาเหตุจริง (`policy_unreadable`) แทนข้อความ "deep category ต้อง delegate" ที่ทำไม่ได้บน solo-lead
- **เทส agy scan cache ล้มเมื่อรันหลังไฟล์อื่น** (มีมาตั้งแต่ 2.2.31): poller ของ Remote mirror ที่ค้างจากเทสก่อนหน้าถือ lock ของการสแกนอยู่ ตอนนี้ fixture รอให้ lock ว่างก่อน

### Changed (refactor — พฤติกรรมเท่าเดิม)

- **แตก god-functions:** method ที่แยกออกมาทุกตัวมี AST เหมือนโค้ดเดิม และ parser tree ของ CLI ตรงกันทุก action
  - `cli.build_parser` จาก 1,916 บรรทัด เป็น 65 ฟังก์ชันใน `cli_parser.py`
  - `Orchestrator.done` จาก 1,322 เหลือ 713
  - `_assign_dispatch` จาก 962 เหลือ 668
  - `_spawn_once` จาก 2,213 เหลือ 753
  - ขั้นตอนหนึ่งของ `_send_when_ready` แยกออกมาเป็น method
  - อัปเดต `docs/architecture/godfile-map.md`
- **เลิกโค้ดซ้ำ:**
  - writer JSON แบบ atomic ย้ายไป `core/storage/json_io.py` เลิก import ผิดชั้น (storage ไป import migration)
  - codex/agy/cursor/opencode ใช้ตัวรัน CLI และตัวหา executable ร่วมกันใน `provider_cli_common.py`
  - Remote mirror กับ V2 ingest ใช้ parser transcript ของ codex/agy ชุดเดียวกัน ตัวใน core เคยทำรูป `local_image` หาย ตอนนี้กลับมาแล้ว

## [v2.2.31] - 2026-10-24

ผลจาก system review ทั้งระบบ 2026-10-24 (Codex × agy × Lead — `docs/reviews/2026-10-24-system-review.md`)

### Removed (เอาออก)

- **โค้ดขยะ ~3,200 บรรทัด:** โมดูลที่ไม่มีใครเรียก (`core/scheduling/{process_registry,runtime_control}`, `core/brain/sources/{decision_note,knowledge,role_memory}_source`, `core/context_sources/{brain,conversation,resource}_source`, `core/capabilities/{plugin_manager,registry}`, `core/model_catalog/`, `wincred_backend`, `lead_bash_audit`) และฟังก์ชันตาย (`limit_status.Poller`, `performance_settings.from_dict/validate/to_dict`, `pipeline_config.with_providers/provider_disabled_targets`, `generate_project_rules`, `lead_capability_gap`, `provider_models.all_models`, `eligible_providers`, `list_marketplaces` ฯลฯ)
- **เพดาน token ต่องาน:** ถอดออกทั้งเส้น (ไม่เคยทำงานจริง — อ่าน `pane.provider` ที่ไม่มีอยู่) · user สั่งไม่จำกัด token · เพดานเวลาต่องานยังอยู่เหมือนเดิม

### Fixed (แก้)

- **#918 (ข้อมูลหาย):** migration re-apply ไม่ copy ไฟล์ V1 ที่ค้างไว้ทับข้อมูลสดใน `v2/system/` อีก (copy เฉพาะไฟล์ที่ใหม่กว่า) · Brain JSONL append มี lock + tmp ไม่ชนกัน · cursor ingest ไม่หายเมื่อหลาย role done พร้อมกัน · บรรทัด JSON ที่เขียนไม่จบรอรอบหน้าแทนข้ามทิ้ง
- **#919:** ingest ตอน `done` หา transcript claude ใน `CLAUDE_CONFIG_DIR` ของ pane เอง และใช้ provider ที่ pane รันอยู่จริง
- **#920:** codex สองบัญชีที่ quota เท่ากันไม่ถูกรวมเป็นการ์ดเดียว · การ์ด gemini ไม่ error ตอนไฟล์ cache ถูกแทนที่กลางทาง
- **#921:** headless (`docker stop`) ปิด session แบบรอจบก่อน quit — ไม่เหลือ process กำพร้า · respawn ตอนสลับ provider/cwd ใช้ slot ของ ResourceGovernor เดิม · cache child-process ไม่โตไม่สิ้นสุด · assign ที่ถูกปฏิเสธไม่ทิ้ง PaneState ผี
- **#922 (security):** ไฟล์ credential (codex `auth.json`, token 21st/penpot) เขียนเป็น 0600 ตั้งแต่สร้าง (เดิม 0644 บน macOS/Linux)
- **#923:** ปุ่มปิด pane ปิดใน project ของ pane นั้น ไม่ใช่ project ที่ active · feedback-prompt auto-skip ใช้ provider จริงของ pane · language nudge ทำงานกับงานที่ไม่มี task id · ข้อยกเว้น screenshot "diff เล็ก" นับไฟล์ใหม่ที่ยังไม่ track ด้วย

### Performance (UI ไม่ค้าง)

- `done()` หาไฟล์ evidence ด้วย `os.walk` ตัด `node_modules`/`.git` ก่อนเดิน · `taskkill` ของ graft viewer มี timeout 5s · เปิดแท็บไม่เรียก `git ls-files` เมื่อ skill ทุกตัวเป็นลิงก์อยู่แล้ว · log panel ไม่ parse ทุกวินาทีตอนซ่อนอยู่

## [v2.2.30] - 2026-10-24

### Added (เพิ่ม)

- **`takkub skills exclude|include NAME... --project P`:** ปิด skill กลาง (global store) เฉพาะโปรเจกต์ — เก็บใน projects.json `skills_exclude` แล้วถอน junction ใน `<project>/.claude/skills/` ทันที (ถอนเฉพาะลิงก์ที่ชี้ไป store เท่านั้น โฟลเดอร์จริงของโปรเจกต์ไม่แตะ) · gap: codex native skill home ใช้ร่วมกันทุกโปรเจกต์
- **Role files ของ specialist ทุกตัว (claude/codex/gemini/opencode/cursor):** หัวข้อ "Surgical changes" — ทุกบรรทัดที่แก้ต้องโยงกับงาน ไม่ reformat/refactor โค้ดข้างเคียง
- **skill `debug-mantra`:** เกณฑ์ "จบ" = มีคำสั่งที่รันแล้วยืนยันอาการเดียวกับที่ user เจอ แล้วค่อยตัดขั้นตอนให้เล็กที่สุด

### Removed (เอาออก)

- skill `cockpit-ui-style` (ไม่ถูกใช้ — user ปฏิเสธตั้งแต่ 2026-09-08)

### Fixed (แก้)

- **#916:** reprobe เจอบัญชีว่างแต่ pane ยัง park ตามนโยบาย → ไม่บอก "quota reset แล้ว กลับมาใช้ปกติได้" อีก บอกว่ายัง park และจะปลุกเองตอนกี่โมงแทน
- **#915 (UI ค้าง):** spawn pane ไม่อ่าน/parse `SKILL.md` ทุกไฟล์แล้ว (list ชื่อโฟลเดอร์อย่างเดียว — เคยค้าง 15s ตอนบูต) · `claude_identity` cache 60s · mobile mirror จำ path transcript ที่หาเจอแทน glob ทุกรอบ poll
- **#917:** watchdog stale-marker ระบุ provider ที่ pane รันอยู่จริง (เคยเอาจาก config → บอก codex ทั้งที่จอเป็น agy และตรวจ transcript ผิดตัว) · notice watchdog ที่ค้างคิวถูกทิ้งเมื่อ pane ปิดไปแล้วหรือได้งานใหม่ (เคยส่ง notice 09:33 ถึง Lead ตอน 11:14 หลัง pane ปิด)

## [v2.2.29] - 2026-10-23

ออกรวมกับ 2.2.28 (2.2.28 ไม่ได้ publish แยก — ดูหัวข้อถัดไป)

### Changed (เปลี่ยน)

- **`takkub context read` จาก ~64 KB เหลือ ~1.8 KB ต่อครั้ง (#903, backlog a1ceeaae):** claude Lead ได้เอกสาร policy (`docs/lead/*`, project CLAUDE.md/AGENTS.md) ใน system prompt ตั้งแต่ spawn (คงอยู่หลัง compaction) — read ที่ revision เดียวกับตอน spawn พิมพ์แค่ Effective session policy + บรรทัดชี้ว่าเนื้อหาอยู่ใน system prompt · policy เปลี่ยน/provider ที่ไม่มี system prompt flag (codex/agy/opencode/cursor) → พิมพ์เต็มเหมือนเดิม · `takkub context read --full` บังคับพิมพ์เต็ม
- **ไฟล์ system prompt ของ Lead แยกต่อโปรเจกต์ (`runtime/lead-context/<project>.md`):** ตอนบูต Lead หลายโปรเจกต์ spawn ห่างกันไม่ถึงวินาที ไฟล์เดียวที่ใช้ร่วมกันอาจถูกโปรเจกต์ถัดไปเขียนทับก่อน claude อ่าน

## [v2.2.28] - 2026-10-23

### Fixed (แก้)

- **ccc daemon กิน CPU 7–10 core + RAM 1.9 GB (#901 #904):** ทุก provider เรียก `ccc` MCP ผ่าน cockpit runner ที่ start `cocoindex-code serve` ด้วย priority ต่ำ (Windows BELOW_NORMAL / POSIX nice 10) — daemon ที่ถูกปลุกสืบทอด priority นี้ · จำกัด thread embedding (`OMP/MKL/OPENBLAS/TORCH_NUM_THREADS=2`, user ตั้งเองได้) · วัดจริง: re-embed จาก 7–10 core เหลือ 1.69 core · `takkub ccc index` รอบแรกหลังอัปจะล้าง index ค้างของไฟล์ที่ gitignore (เคยเจอ 4,937 ไฟล์ใต้ `providers/`)
- **`takkub done` (#906 #907 #910 #911 #912 #913):** done ที่อ้าง task id เก่าตอบ error พร้อมบอก task id ที่ active แทน `ok:` (#910) · orchestrator timeout แล้วโน้ตไม่หาย บันทึกไว้ที่ `runtime/done-outbox/` พร้อมคำสั่งส่งซ้ำ `--note-file` · รับ `--screenshot PATH` ได้ (#911) · impact evidence บอก field ที่ขาดครบในรอบเดียวพร้อมค่าที่ถูก (#912) · project root ที่ไม่ใช่ git แต่มี repo ย่อย อ่าน git status จาก repo ที่ baseline มา ไม่ซ้อน "ตรวจไม่ได้" สองชั้น (#906) · รูป PNG ที่เกือบว่าง (<0.01 B/px) ติดป้าย `⚠mostly-blank` (#907 — ยังจับหน้า login ไม่ได้) · pane ใน worktree เห็น skill ของโปรเจกต์และ global (#913)
- **guard (#905 #908 #909):** `git --version`/`git init` ผ่านบน shared tree (`init --template/--separate-git-dir` ยังบล็อก) และข้อความ deny บอกว่าคำสั่งที่ต่อกันไม่ได้รันด้วย (#908) · build/typecheck เดี่ยวดู CPU/RAM สดแทน latch overloaded ที่ค้าง และทุก busy deny บอกค่าปัจจุบัน + เงื่อนไขปลด (#909) · deny ของ preset แนะนำ `--team full` เฉพาะตอนที่ช่วยได้จริง ตำแหน่งเสริมชี้ไป Settings toggle และแก้ CLAUDE.md ให้ตรงพฤติกรรม (#905)
- **auto-resume (#902):** pane ที่ park รอ quota กลับมาหลัง cockpit restart แม้ snapshot เก่ากว่า 1 ชม. (เคยหายพร้อมงานค้าง) · รอบ park/wake และการ give-up เริ่มนับใหม่เมื่อทำงานเกิน 2 ชม. หลังปลุก (Lead ไม่เคยได้ reset ตอน assign จึงหยุดตั้งแต่ limit แรกของวัน)
- **ข้อความงานขาด (#914):** idle reminder รอบ escalate แนบ path ใบงานเต็ม
- **UI ค้าง (#899):** probe usage meter ต่อ pane บน watchdog tick (stat + `Path.resolve` 0.8–1.7 วิต่อครั้ง ทุก 5 วิทุก pane) อ่านได้สูงสุดทุก 30 วิ
- **context read (#903):** `takkub context read` พิมพ์ Effective session policy ก่อน (การลดขนาดย้ายไป backlog)

## [v2.2.27] - 2026-10-22

### Fixed (แก้)

- **provider ที่ติดตั้งไม่สมบูรณ์ทำให้ Lead/pane บูตไม่ขึ้นแบบเงียบ (#898):** `opencode-ai` จาก npm ที่ postinstall ไม่ได้รันทิ้ง placeholder script ไม่มี shebang ไว้บน PATH → discovery บอกว่า "ติดตั้งแล้ว" แต่ spawn ล้มด้วย `SpawnTargetCorrupt` วน retry 5 รอบ แล้ว Lead pane ว่างเปล่าไม่มีอะไรแจ้ง · ตอนนี้ (1) `_provider_available` ทุก provider ถือว่า binary ที่ไม่ผ่าน header check = ไม่ได้ติดตั้ง → role (รวม Lead) ถูกแทนด้วย provider ที่ใช้ได้อัตโนมัติ (2) script ไม่มี shebang = `SpawnTargetCorrupt.permanent` ไม่ retry และบอกให้ติดตั้ง CLI ใหม่ (3) Lead spawn ล้ม → status bar + tray + Remote notice (`leadUnavailable`)

## [v2.2.26] - 2026-10-22

### Removed (ถอน)

- **Figma integration ทั้งหมด (user ยกเลิก 2026-10-22):** ถอน `FigmaClient` + dataclass, รายการ `figma` ใน `OPTIONAL_DESIGN_MCPS`/`build_client`, secret backend `figma.json`, resilience policy `figma`, ตัวเลือก Figma ใน Settings → Design tools, branch ของ `takkub design integrations enable figma`, และคำแนะนำ Figma ใน role designer · design integration ที่เหลือ = 21st.dev + Penpot (+ Storybook detection) · ปิด #892 #893 #894 เป็น not planned · server HTTP MCP ทั่วไปบน codex (#897) ยังรองรับเหมือนเดิม

## [v2.2.25] - 2026-10-22

### Fixed (แก้)

- **codex pane crash ตอนบูตเมื่อ role มี remote HTTP MCP (#897):** server แบบ `{"type":"http","url","headers"}` (เช่น figma) เคยถูกส่งเข้า codex เหลือแค่ `startup_timeout_sec` → codex 0.163 "invalid transport" exit 1 → respawn-capped · ตอนนี้แปลงเป็น `url` + `http_headers` (ยืนยันกับ binary จริงว่าเป็น `streamable_http`) ส่วน SSE/transport ที่ codex ไม่มีจะถูกข้ามพร้อม warning แทนการทำให้บูตล้ม
- **Lead โดน cli_server ปฏิเสธทุกคำสั่งว่า "settings changed" ทั้งที่ `context status` ready (#890):** roster ใน revision ของ readiness มาจาก custom roles ที่ลงทะเบียนในหน่วยความจำ ซึ่งมีแค่ cockpit (boot hook) — CLI process ใหม่ไม่มี จึงได้ revision คนละค่าเสมอเมื่อเครื่องมี custom role · `team_preset._custom_role_names()` รวม registry บนดิสก์ด้วย ทั้งสอง process จึงเห็น roster เดียวกัน (ยืนยันกับ cockpit ที่รันอยู่โดยไม่ restart)
- **permission prompt แบบ auto-deny บน Lead pane ไม่มีคำอธิบาย (#895):** #877 ข้าม Lead ไป · ตอนนี้ log `permission_prompt_auto_deny` และแจ้ง user ทาง status bar + Remote (SSE `notice` แสดงเป็น pill `sys`) ไม่ยัดเข้า inbox ของ Lead เอง · PWA cache v48

## [v2.2.24] - 2026-10-22

### Added (เพิ่ม)

- **`ccc` — semantic code search MCP ตัวที่สองคู่กับ graft (pilot 2026-10-22, dev trial):** cocoindex-code (AST-chunk + embedding ในเครื่อง ไม่มี API key) ตอบคำถามแบบ "โค้ดที่ทำเรื่อง X" โดยไม่ต้องรู้ชื่อ symbol — วัดจริง 12 คำถามที่คำไม่ตรงโค้ด: ติด top-3 10/12 เทียบ graft `ask` 5/12 · ราคาเป็นเครื่องไม่ใช่เงิน: ติดตั้ง 1.1 GB, daemon ค้าง ~800 MB, index ครั้งแรก 47 นาที/repo นี้บน CPU (incremental 4 วิ) → `docs/audit/2026-10-22-cocoindex-code-pilot.md` · **ไม่ index เองเด็ดขาด**: pane ได้ MCP เฉพาะโปรเจคที่ผ่าน `takkub ccc index` แล้ว (root ถูก pin, DB อยู่ `DATA_HOME/cocoindex-db/`, telemetry ปิด, worktree pane ค้น main checkout ของโปรเจค) · role เดียวกับ graft (frontend/backend/mobile/devops/reviewer/qa/critic) + caveat ในระบบ prompt ว่าเมื่อไหร่ใช้ `search` เมื่อไหร่ใช้ graft · ไม่มี `ccc` ติดตั้ง = ไม่มี entry (ถอนได้ด้วย `uv tool uninstall cocoindex-code`) · ยังไม่ทำ: auto-index, macOS, `takkub doctor` row

## [v2.2.23] - 2026-10-22

### Fixed (แก้)

- **auto-issue "UI ค้างนานเกิน 10 วิ" เปิดใบจาก process ที่ถูกเครื่องแช่ (#884 #885 #886 #887):** prod 14–18 ต.ค. มี stall ≥ 10 s 47 ครั้ง — 31 ครั้งอยู่ติดกับ `watchdog_clock_sleep_gap_absorbed` (orchestrator เห็นนาฬิกากระโดด 30–98 s) และ stack บน main thread กระจายไปทุกที่ (`pathlib.stat`, `shutil.which`, `deepcopy`, pyte …) = ทั้ง process ถูก starve ระหว่าง batch ที่มี Chrome e2e + 2–3 pane ไม่ใช่โค้ดเส้นใดติด I/O · แต่ `whole_process` ติดเฉพาะเมื่อ watchdog หลับ ≥ 80% ของ episode จึงมีแค่ 8/47 ที่ถูกจัดถูก · ตอนนี้ (1) watchdog หลับ ≥ 2 s = `whole_process` ไม่ว่าสัดส่วน (2) auto-issue ทั้ง 2 rule ของ stall และ `takkub ma` ใช้คำตัดสินเดียวกัน (`maintenance.stall_is_process_pause`: whole_process / gap ≥ 2 s ใน record เก่า / อยู่ภายใน ±120 s ของ sleep-gap marker) และ ma แยกบรรทัด "ทั้ง process หยุด (เครื่องอิ่ม/sleep/OS throttle — ไม่ใช่โค้ด cockpit)" ออกจาก 🟡 UI ค้าง ไม่นับซ้ำ
- **`tests/test_usage_shared.py::test_concurrent_writers_lose_no_updates` flaky บน CI Windows (PR #889 แดง `assert 86 == 90`):** `_file_lock` รอได้ 2 s แล้วปล่อยให้เขียนแบบ best-effort — 6 thread ใน process เดียวแย่ง O_EXCL กันเองบน runner ที่ช้าจน update หาย · เพิ่ม `threading.Lock` ระดับ process หน้า file lock ใน `update_record` (file lock ยังเป็น mutex ข้าม process)

## [v2.2.22] - 2026-10-16

### Added (เพิ่ม)

- **โปรเจคใหม่ → "🔗 Clone จาก repo":** กรอก URL ของ repo (https/ssh) เลือกโฟลเดอร์ปลายทาง (ค่าเริ่มต้น = ข้างโปรเจคที่เปิดอยู่) ชื่อโฟลเดอร์เติมให้จาก URL (แก้ได้) แล้ว `git clone --progress` บน worker thread พร้อม progress + ปุ่มยกเลิก · clone เสร็จเข้า flow เดิมของ Import (map paths → บันทึก → เปิดแท็บ) · ล้มเหลว/ยกเลิก = ลบโฟลเดอร์ที่ clone ค้างไว้ทิ้ง ไม่แตะ registry · `GIT_TERMINAL_PROMPT=0` กันค้างรอรหัสผ่าน (ใช้ credential helper/ssh key ของเครื่อง) · clipboard ที่เป็น git URL ถูกเติมให้อัตโนมัติ · desktop เท่านั้น (มือถือไม่มีหน้า new project อยู่แล้ว)

## [v2.2.21] - 2026-10-15

### Fixed (แก้)

- **เปิดโปรแกรมค้างที่ "กำลังตรวจสอบโครงสร้างข้อมูล…" 75–188 วิทุกครั้ง จน timeout 180 วิ (#883):** วัดบน prod จริง — ขั้น steady-state (`run_boot_stage` → `apply_pending`) จ่ายค่า **disk gate** ทุก boot: `_estimate_copy_bytes` (เดิน `runtime/`) 97 วิ + `_live_preimage_bytes` (เดินทุกโฟลเดอร์ที่ archive restore ได้) 34 วิ ทั้งที่ไม่มีอะไรต้องคัดลอกเลย · ตอนนี้ disk gate รันเฉพาะเมื่อ pass นั้นจะคัดลอกจริง (มี ladder step ที่เครื่องนี้ยังไม่เคย apply หรือ promote/archive ยังมี candidate) · ระเบิดลูกที่สอง: `ArchiveV1LegacyStep.validate()` re-hash ทุกไฟล์ใน archive (prod 191k ไฟล์ / 11 GB) ทุกครั้งที่ `_pending()` เป็นจริง → boot ใช้ `MigrationEngine(deep_validate=False)` เช็คแค่ไฟล์ครบ ส่วน hash เต็มยังอยู่ที่ `takkub doctor --storage-layout` / `takkub migrate validate` / rollback · event ใหม่ `auto_migrate_pending_checked` (duration, disk_gate_ms, validate_ms ต่อ step) บอกตัวช้าครั้งหน้าทันที
- **dialog boot ค้างทั้งหน้าระหว่างตรวจโครงสร้าง (#883):** การตรวจเริ่มพร้อมกับการเช็คเวอร์ชัน provider ตั้งแต่เปิดหน้าต่าง (ไม่ใช่หลังกดปุ่ม) ผลถูกเก็บไว้แล้วใช้ตอนกด · ถ้ายังไม่เสร็จตอนกด แสดงตัวนับวินาที "กำลังตรวจสอบโครงสร้างข้อมูล… (N วิ)" ให้เห็นว่าไม่ได้ค้าง · event `boot_structure_check_done`

## [v2.2.20] - 2026-10-15

### Fixed (แก้)

- **UI ค้าง 19–25 วิตอน spawn pane codex (#882, #874 ครึ่งแรก):** `_resume_uuid_matches_provider_cwd` → `resolve_codex_jsonl_for_cwd` เปิดอ่านบรรทัดแรกของ rollout **ทุกไฟล์** ใน store (หลายพันไฟล์) บน UI thread ทุกครั้งที่จะ resume codex · codex ตั้งชื่อไฟล์ `rollout-<ts>-<session uuid>.jsonl` อยู่แล้ว → เปิดเฉพาะไฟล์ที่ชื่อมี uuid ที่หา (+ ไฟล์ที่ชื่อไม่มี uuid เลย) ไม่แตะไฟล์ที่ชื่อเป็น session อื่น
- **UI ค้างถี่ 40 ครั้ง/6 ชม. (#874):** ทุกครั้งมี thread `graft-live-resync-*` เดิน `os.walk` อยู่ — fingerprint (2026-08-28) ข้ามการเดินได้เฉพาะตอน **ไม่มีอะไรเปลี่ยน** แต่ระหว่างทำงานมีไฟล์เปลี่ยนทุกรอบ จึงเดินทั้ง tree + staging mirror (stat หลายพันครั้งใน Python, แย่ง GIL กับ UI) เพื่อ relink ไฟล์ไม่กี่ไฟล์ · ตอนนี้เก็บ listing ของ `git status -z` รอบก่อนไว้ ถ้า HEAD ไม่เปลี่ยนทำเฉพาะ path ที่ entry เปลี่ยน (+ ส่วนต่าง ls-files) · ยังเดินเต็มรอบแรก/หลัง commit/mirror หาย/ทุก 5 นาที กัน rename-over-write ของไฟล์ที่ modified อยู่แล้วค้าง
- **quota policy `park` ยังสลับบัญชี (#875):** กฎ "ลองบัญชีอื่นของ provider เดิมก่อน" (2026-10-08) รันใต้ทุก policy → qa ที่ตั้ง park โดดไปบัญชี `company` · ตอนนี้ park = จอดรอ reset ของบัญชีเดิมจริง ไม่ย้าย provider ไม่สลับบัญชี (รวม spawn pane ใหม่ด้วย) · opt-in ได้ด้วย `{"policy":"park","account_failover":true}` ใน `quota-policy.json` หรือ per-project `quota_reroute.account_failover` + checkbox ใน Settings · คำอธิบายใน Settings ตรงกับพฤติกรรม
- **`assign --mode subagent` ทับงาน pane ที่กำลังทำ (#876):** pane reviewer รัน task อยู่ แล้ว Lead ลงทะเบียน subagent role เดียวกัน → แถว ledger ของ pane ถูก supersede, `takkub done` ของ pane ถูกปฏิเสธ "impact evidence does not match the active task" 3 รอบ · ตอนนี้ปฏิเสธตั้งแต่ assign ถ้า pane ของ role นั้นมี task ค้าง (บอกให้รอ done / ใช้ `role#1` / close ก่อน)
- **permission prompt ที่ auto-deny ถูกรายงานว่า "รอผู้ใช้ตอบคำถาม" (#877):** prompt ของ rm guard ("will automatically deny this request in 1:49") มี chrome "Esc to cancel" เหมือน picker · ตอนนี้แยกเป็น notice `🛡 … auto-deny เอง — ไม่ต้องมีใครตอบ` พร้อมบรรทัด countdown + ชี้ `takkub tail --role` (event `permission_prompt_auto_deny`) · gap: รู้จักเฉพาะ wording ของ Claude Code
- **ข้อความ subagent บอก `subagent_type='reviewer'` ซึ่งไม่มีจริง (#878):** `ProviderSpec.native_subagent_dispatch` ต่อ provider — claude = Agent tool `subagent_type='general-purpose'`, codex = `spawn_agent`, agy = `run_subagent`, opencode = task tool `general`, cursor = ไม่มี subagent ให้ Lead ทำเอง
- **fix-loop ชี้ backend ทั้งที่เป็น 400 validation จาก payload ของ frontend (#879):** เพิ่มกฎ "client payload validation" (400/422/bad request/should not exist/must be …/forbidNonWhitelisted/class-validator) → frontend อยู่เหนือกฎ server (5xx/auth/db) แต่ใต้กฎ infra
- **done digest นับ `.claude/` เป็นไฟล์ที่แตะ และนับ untracked เดิมเป็นยังไม่ commit (#880):** path ที่ cockpit/CLI เขียนเอง (`.claude/`, `.codex/`, `.gemini/`, `.agy/`, `.opencode/`, `.cursor/`, `.takkub/` ระดับบนสุด) ไม่นับทั้ง "ไฟล์ที่แตะ" และ "ยังไม่ commit" · แยกยอด: `⚠1 ไฟล์ยังไม่ commit (ของงานนี้) · อีก 6 ไฟล์ dirty อยู่ก่อน assign แล้ว` (ฟิลด์ใหม่ `uncommitted_own`) · gap: worktree pane ยังนับจาก `real_uncommitted_count` เดิม

### Changed (เปลี่ยน)

- deps: ruff 0.16.10 → 0.17.0 (#873, + pre-commit rev/uv.lock) · codeql-action 4.38.2 → 4.38.3 (#872)

## [v2.2.19] - 2026-10-15

### Fixed (แก้)

- **เปิดโปรเจค preset ทีมเต็มที่ Lead route ไป gemini ไม่ได้ (prod unirecon 2026-10-15):** spawn ถูกปฏิเสธ `restricted Lead cannot start with gemini` ทุกครั้งเพราะ restricted Lead รองรับแค่ claude/codex · ตอนนี้ gemini/agy, opencode, cursor เป็น restricted Lead ได้แบบเดียวกับ Codex — readiness บันทึก `policy_prompt` / `takkub context status` บอก `prompt_only` · gap: ข้อห้ามไปถึง Lead เหล่านี้ทาง policy text เท่านั้น (ไม่มี PreToolUse guard แบบ Claude)

## [v2.2.18] - 2026-10-14

### Fixed (แก้)

- **ถอด OS sandbox ของ Codex Lead ออกทั้งหมด (#842):** sandbox ที่ 2.2.15 ใส่ให้ Codex Lead ตอน preset ห้าม Lead แก้โค้ด ทำให้ใช้งานไม่ได้บนเครื่องอื่น — Windows เครื่องใหม่เด้ง popup UAC ให้กด OK (setup ของ elevated sandbox ต้องใช้สิทธิ์ admin ครั้งแรกของทุก `CODEX_HOME` และ cockpit ใช้ home ของตัวเอง) ระหว่างนั้น UI ค้าง · Mac เปิด Lead ไม่ขึ้น (spawn ถูกปฏิเสธแล้วแท็บหาย) · ตอนนี้ Codex Lead รันด้วย autonomy flag ปกติเหมือน Codex pane อื่น (`--add-dir` docs/artifacts เหมือนเดิม) ไม่มี boundary probe, ไม่มี permission profile, ไม่มี audit การถูกปฏิเสธตอนปิด session · readiness บันทึก `codex_prompt` / `takkub context status` บอก `prompt_only` · เปลี่ยน preset ระหว่าง Codex Lead รันอยู่ไม่ต้อง restart · gap: ข้อห้ามของ preset ไปถึง Codex Lead ทาง policy text เท่านั้น ถ้า Codex ไม่ทำตามก็แก้โค้ดได้
- **UI ค้างตอน spawn (#871):** สาเหตุจริงไม่ใช่ skill-learning — `skill-learning_0`/`cockpit-bg_*` ที่ถูกรายงานว่า "busy" ทุกครั้งคือ pool worker ที่ว่างอยู่ (บล็อกใน `SimpleQueue.get` ซึ่งเป็น C ไม่มี Python frame) · (1) Codex Lead แบบ restricted รัน `codex` 3 ครั้ง (mcp list + probe เขียนได้/ถูกปฏิเสธ) บน UI thread ทุก spawn = ค้าง 6 วิ → หายไปพร้อมการถอด sandbox (ด้านบน) (2) spawn frontend รอ Chrome CDP บน UI thread 1–1.5 วิทุกครั้ง → รอใน background thread ถ้า CDP ไม่ขึ้นปิด Chrome ทิ้งเหมือนเดิม และ spawn ที่มาระหว่าง Chrome กำลังบูตไม่เปิดตัวที่สอง (3) watchdog วัดว่าตัวเองหลับเกินด้วย → stall ที่ทั้ง process หยุด (sleep/OS throttle/native ถือ GIL) ติด `whole_process` ไม่ถูกนับว่า main thread ติด I/O (4) ตัด frame ที่ว่างออกจาก `busy_threads` และ stack ของ main thread ต่อ frame แรกของ cockpit เมื่อ 5 frame แรกเป็น stdlib ล้วน (เดิมเห็นแค่ `subprocess.run` ไม่รู้ใครเรียก) (5) auto-issue ใหม่ `main_thread_stall_long`: ค้าง ≥10 วิครั้งเดียวก็เปิดใบ (ไม่นับ whole_process) · gap: `user_profile` อ่าน skill บน UI thread ตอน spawn ยังไม่แก้
- **`takkub ma` นับ FAILED ปกติของ teammate เป็น 🔴 (#870):** `task_delivery_failed` ที่ `reason=agent_reported_failed`/`pane_closed` ไม่ใช่ delivery พัง · ใช้ตาราง reason เดียวกับ auto-issue (`maintenance.ROUTINE_EVENT_REASONS`) แสดงแยกเป็นบรรทัด "ปกติ"
- **impact plan บังคับผิดงาน (#869):** ตัวตรวจนับเฉพาะประโยคที่มีคำเสี่ยง**และ**คำสั่งเปลี่ยน · ไม่นับ inline code ที่เป็นค่า (`` `audio_mode:'hybrid'` ``) และข้อความในวงเล็บ · error บอกประโยคที่ trigger · opt-out `[no-impact: <เหตุผล ≥12 ตัว>]` (เหตุผลอยู่ใน ledger)
- **Dark theme: ตัวหนังสือดำบนพื้นเข้มใน dialog (#868):** `color` ที่ตั้งบน `QDialog#cockpitDialog` ไม่ cascade ไป QLabel/QRadioButton ใน Qt QSS · เพิ่ม rule ระดับ type (ไม่ทับ `QLabel#…`) และปุ่มที่ไม่มีชื่อใน `CockpitDialog` ได้สไตล์ของ theme (default = gold) · ตรวจด้วย render จริงทั้ง dark/light ของ Remote Control dialog

## [v2.2.17] - 2026-10-12

### Fixed (แก้)

- **Claude Lead ใช้งานไม่ได้บนเครื่องอื่น (#867, regression จาก 2.2.16):** 2.2.16 ให้ Claude Lead แบบ restricted รันใน `--permission-mode dontAsk` + allowlist ซึ่งบนเครื่องอื่น Lead ไม่ทำงานเลย (`verify_claude_version` ปิด Lead ทิ้งถ้า Claude Code เก่ากว่า 2.1.267 หรืออ่าน version ไม่ได้ · allowlist ปฏิเสธเครื่องมือปกติโดยไม่ถาม) · กลับไปแบบก่อน #842: Claude Lead รัน `--dangerously-skip-permissions` เหมือนทุก pane ส่วนขอบเขตเป็น PreToolUse guard ของ cockpit (`pane_guard` + Lead edit guard ที่อ่าน preset สด) → แถบ `don't ask on` หายไป, rtk กลับมา, Agent/Skill/AskUserQuestion กลับมา · `takkub context status` บอก `pretooluse_guard` (guardrail ไม่ใช่ OS sandbox) · เปลี่ยน preset ระหว่างที่ Claude Lead รันอยู่ไม่ต้อง restart เหมือนเดิม · Codex Lead sandbox ไม่เปลี่ยน
- **UI ค้างบ่อย (#865):** `get_all_account_usages` (meter + `/api/usage`) สแกนหา account ของ codex/claude (glob home + resolve + อ่าน identity) บน UI thread ทุกครั้งที่วาด — วัดบน prod ~10 นาทีสะสมใน 6 ชม. · discovery ย้ายไป background (poll loop / thread ครั้งเดียว) ส่วน reader ใช้ผลที่เก็บไว้ · `get_account_usage` เลิก resolve ทุก key ต่อการเรียก
- **Lead ค้างทั้งเทิร์นด้วย `takkub wait` หลัง assign:** คู่มือ Lead เขียนว่า "ใช้ `takkub wait` เท่านั้น" จน Lead รัน wait หลังทุก assign (เคสจริง `takkub wait --timeout 1500 2>&1 | Select-Object -Last 30`) · คู่มือแก้ให้ค่าเริ่มต้น = จบเทิร์น · `pane_guard` ปฏิเสธ `takkub wait` ของ Lead ที่ไม่มี `--hold` (`lead_wait:no-hold`) และที่ pipe เข้า filter (`lead_wait:piped` — บัฟเฟอร์จนจบ ไม่เห็น heartbeat) · `takkub wait --hold` = ตั้งใจ block จริง · gap: guard ผ่าน PreToolUse hook ของ Claude — Lead provider อื่นได้แค่คู่มือ
- **CodeQL `py/clear-text-storage-sensitive-data` (alert 61):** transcript เขียนข้อความที่ redact แล้ว แต่ชื่อ `secret_values`/`secrets` ทำให้ถูกตีเป็นความลับ · เปลี่ยนชื่อเป็น `redaction_pairs`

## [v2.2.16] - 2026-10-12

### Fixed (แก้)

- **Lead ไม่ขึ้นเลยเมื่อใช้ Claude Lead กับ preset ทีม (`full`) (#866, regression จาก 2.2.15):** #842 ปฏิเสธ Lead ทุก provider ที่ไม่ใช่ Codex เมื่อ policy ห้าม Lead แก้โค้ด เหตุผลขึ้นแค่ status bar 30 วินาที บน prod จึงไม่มี Lead และไม่มีร่องรอยใน log · ตอนนี้ Claude Lead ที่ถูกจำกัดใช้ขอบเขตที่ Claude Code บังคับเอง: `--permission-mode dontAsk` + allowlist (`takkub`, `gh issue`, ดู pr/run และแก้ไฟล์ได้เฉพาะ `$TAKKUB_DOCS_DIR`/`$TAKKUB_ARTIFACTS_DIR`) ปิด bypass/auto mode และถอด Agent tool · ไม่มี prompt ให้กด Enter แต่ปฏิเสธเงียบๆ แทน · ทดสอบจริงกับ Claude Code 2.1.296 บน Windows: Write/redirect/python/PowerShell/`git checkout`/Agent/Skill/`takkub verify` ถูกปฏิเสธ ไฟล์ sentinel ไม่เปลี่ยน ส่วน `git status`, `takkub`, `gh issue` และการเขียน docs dir ยังทำได้ · gap: ไม่มี OS sandbox สำหรับ Claude บน Windows, AskUserQuestion และ Skill ใช้ไม่ได้ใน Lead ที่ถูกจำกัด, macOS ยังไม่ได้ทดสอบ live — รายละเอียด `docs/design/2026-10-12-842-claude-lead-enforcement.md`
- **Lead spawn ล้มแบบเงียบ:** ทุกครั้งที่ spawn Lead ไม่สำเร็จจะเขียน `lead_spawn_failed` ลง events.log และขึ้นแจ้งเตือน "Lead unavailable" (status bar + tray) แทนข้อความชั่วคราว
- **เปลี่ยน preset เป็นแบบจำกัดตอน Claude Lead ที่ไม่ถูกจำกัดยังรันอยู่:** ถูกปฏิเสธเหมือน Codex (ปิด Lead → เปลี่ยน preset → เปิดใหม่) เพราะ hook ของ Claude ไม่ครอบคลุมการเขียนผ่าน shell · "ล้าง override" ที่ถูกปฏิเสธเคยโยน error เงียบๆ ใน UI (มีมาตั้งแต่ 2.2.15 กับ Codex Lead) ตอนนี้แสดงเหตุผลบน status bar

## [v2.2.15] - 2026-10-11

### Fixed (แก้)

- **pre-commit บน Windows ล้มก่อนตรวจจริง (#863):** hook ของ import-linter, pytest collect-only และ depgraph ใช้ `bash -c` ที่ quote แตกบน Windows · เปลี่ยนเป็น Python runner เดียวที่หา venv ของ main worktree และตรวจไฟล์จาก checkout ปัจจุบัน · รัน hook ทั้งสามบน Windows ผ่านแล้ว
- **cockpit กิน RAM โตไม่หยุด (#862):** pane ที่ถูก discard ตอนซ่อนแท็บเก็บ output PTY ทุก byte ไว้ใน `_pending_writes` แบบไม่มีเพดาน · จำกัด 2M ตัวอักษร เกินแล้วเก็บครึ่งหลังที่ใหม่สุดพร้อมบรรทัดแจ้ง (ยังไม่ได้วัดยืนยันบน prod)
- **transcript เก็บ secret ดิบ (#853):** ก่อนเขียน `*.transcript.log` ลบค่าของ env ที่ชื่อเป็น secret ทั้งของ pane และ `.env*` ใน cwd รวมทั้งรูปแบบ key ที่รู้จัก (เพิ่ม Google API key) · gap: ค่าที่ถูกตัดคร่อม 2 chunk ยังหลุดได้
- **guard `lead_context` ไม่รับคำสั่งที่ตัวเองสั่งให้รัน (#854):** รับ PowerShell และ `2>&1` ต่อท้ายแล้ว (pipe ยังบล็อก เพราะ `| tail` จะนับว่าอ่านแล้วทั้งที่ไม่เห็นเนื้อหา) · `context read` ไม่พิมพ์ CLAUDE.md ซ้ำ 2 รอบ (71KB → 66KB)
- **Lead โดนรบกวนด้วยข้อความ (#851 #857 #859 #861):** บรรทัด backlog รอยืนยันรวมเข้า done digest แทนการส่งแยกทุกครั้ง · digest ถึง Lead ที่ยาวไม่เกิน ~1KB ส่งตรงแทน "อ่านไฟล์นี้" (`TAKKUB_LEAD_INLINE_MAX`) · digest บอก provider/model ที่รัน pane · message ที่ค้างจากงานก่อนถูกยกเลิกตอน assign/spawn ไม่ replay ใส่ pane ใหม่และไม่ CC เข้า Lead
- **Codex Lead แก้โค้ดเองได้ทั้งที่ policy ห้าม (#842):** restricted Codex Lead ใช้ permission profile แบบ read-only และ preflight ทดสอบ sandbox จริงก่อน spawn; ปิด MCP/plugins/apps และไม่ให้เขียน event log · restricted Lead บน provider ที่ไม่มีขอบเขตบังคับสิทธิ์จะไม่ spawn · CLI ปฏิเสธการปลด preset ที่จำกัดอยู่แล้วทุก caller · Windows codex 0.162.1 ผ่านการทดสอบเขียน scratch และปฏิเสธการเขียนไฟล์นอกสิทธิ์ · ยังต้องตรวจ live TUI, macOS, audit ของทุก denied attempt และการเริ่ม session ใหม่หลังเปลี่ยน policy ก่อนปิด issue — รายละเอียด `docs/design/2026-10-11-842-codex-lead-enforcement.md`
- **ชุด #843–#860:** `takkub backlog` เปล่า = list (#860) · `backlog defer --reason` (#844) · `takkub wait --all` (#856) · pane อ่าน `takkub messages` ของ role ตัวเองได้ (#852) · ไม่เตือน "ไม่มี commit" กับงาน ops (#850) · guard-block ไม่นับเป็นรอบ fix-loop และ scope ไม่ใช่ deep แก้ต่อได้เลย (#855) · เตือนใบงานที่สั่ง commit ในโหมด shared (#858) · typecheck/build เดี่ยวไม่โดนบล็อกเพราะ pane อื่นทำงาน (#846) · งานเปิดเบราว์เซอร์ไม่แตก shard เป็น subagent (#847 #848) · impact evidence ผิด task บอก id ทั้งสองฝั่ง (#845) · snapshot ตอนปิดไม่ commit ไฟล์ที่ worktree อื่นค้างอยู่ (#849) · Codex ยืนยันข้อความเข้าคิวด้วย "edit last queued message" (#843)

## [v2.2.14] - 2026-10-11

### Fixed (แก้)

- **คำสั่งแก้งานใหม่ถูกส่งไปท้ายคิวแทนแทรกเข้า turn ที่กำลังทำ (#841):** retry ของ steering เคยเปลี่ยนจาก Enter ไป Tab หลังลองครั้งแรก ทำให้ Codex รอจนจบงานเก่า · ตอนนี้ใช้ Enter ต่อทุก retry, แยกข้อความค้างใน composer ออกจากข้อความเก่าที่แสดงในคิว และส่งคำสั่งจากผู้ใช้ถึง Lead ที่กำลังทำงานโดยไม่รอช่วง prefer-idle พร้อมรักษาลำดับข้อความและ draft/modal guards
- **สลับ account/provider แล้ว task ledger ปิดทั้งที่งานยังทำต่อ (#840):** recovery close เคยปิด assignment และทิ้ง task ID/ใบงาน/scope/backlog/budget · ตอนนี้รักษา assignment เดิมไว้ตลอด close/spawn gap และคำสั่งใหม่ที่เข้าระหว่างสลับยังผูกกับ task เดิม
- **ตัวใหม่หลัง quota handover หลุดจากนโยบาย cockpit (#841):** direct handover ส่ง fallback context ที่เกิดตอน spawn ด้วย และล้าง pending policy เฉพาะเมื่อยืนยันการรับแล้ว · Lead takeover ต้องอ่าน `takkub context read`, ตรวจ context/team status และรักษาโหมด solo-lead/auto/full ก่อนทำงานต่อ · เก็บคำสั่งจากผู้ใช้ไว้หาก session เปลี่ยนก่อนยืนยันการรับ
- **ข้อจำกัดของ provider แสดงชัดเจน:** Gemini/agy ยังใช้ข้อความใหม่หลังจบ turn และ Cursor ยังไม่ได้ยืนยัน steering แบบ live; `takkub send` แจ้งข้อจำกัดขณะ pane busy · การรับเข้า CLI ไม่ใช่หลักฐานว่า model ใช้คำสั่งแล้ว
- **boot migration deadline ชนกับ worker completion แล้ว QTimer รั่ว (CI macOS 2.2.14):** deadline ของ boot gate (#640) ออกจากลูปได้ทั้งที่ `resultReady` ของ migration worker ยังค้างในคิว ทำให้ `_on_migration_done` — จุดเดียวที่หยุด `_migrate_throttle` (120 ms) — ไม่ได้รัน และ timer ค้างยิงใส่ wizard ที่ไม่มีเจ้าของ · `release_workers` (hook "เลิกฟัง" เดียวของ gate) เรียก `shutdown_timers()` (#344/#345) เพื่อปลดอาวุธ throttle ก่อน disconnect worker พร้อม regression test

## [v2.2.13] - 2026-10-10

### Added (เพิ่ม)

- **ความพร้อมและนโยบาย Lead ข้ามทุก Provider (#838):** มีระบบ session-bound readiness (`TAKKUB_LEAD_READINESS_FILE`) บังคับให้ Lead อ่านนโยบายฉบับเต็มและกติกา team preset ด้วย `takkub context read` ก่อนเริ่มงานสำคัญ; คุมความพร้อมทั้งบน CLI server และ tool guard พร้อมคำสั่ง `takkub context status`
- **Clean JSON stdout สำหรับคำสั่งโครงสร้าง (#839):** คำสั่งที่ส่งออก JSON (`takkub task impact`, `verify --json`, `disk --json`, `doctor --json`, `audit-skills --json`) ส่งข้อความสถานะมนุษย์ (`ok:`/`err:`) ไปที่ stderr ทำให้ stdout มีเฉพาะ JSON ล้วน สามารถ parse ด้วย `ConvertFrom-Json` หรือ `json.loads` ได้ทันทีโดยไม่ต้องตัดข้อความต่อท้าย

### Fixed (แก้)

- **Impact Plan สำหรับงาน Read-only และประวัติเก่า (#836):** การตรวจสอบสถานะ read-only และข้อความประวัติเก่า/คำวินิจฉัยไม่ถูกจัดประเภทผิดเป็นงานเสี่ยงที่ต้องมี impact plan เว้นแต่มีการระบุคำสั่งแก้ state จริง หรือมีแท็ก `[impact-required]`; และไม่บังคับแผนย้อนหลังตอนจบงานหากใบงานเดิมไม่มี
- **สรุป Lead Inbox และลำดับความสำคัญของ User (#837):** เมื่อ Lead กำลังยุ่ง ระบบจะรวม inbox digest โดยเก็บเฉพาะ progress ล่าสุดของแต่ละ role, ตัดการแจ้งเตือน failure เก่าที่แก้ไขผ่านแล้ว, ป้องกัน notice `send-stuck` ที่ตกค้างไม่ให้เปิด pane ที่เสร็จแล้วซ้ำ และคงคำสั่งจาก User ไว้หัวคิวเสมอ
- **ลำดับความสำคัญของ Custom Report Template CSS (#835):** `template.html` ที่อยู่ใน content directory ของผู้ใช้จะถูกโหลดก่อน template ที่มากับตัวติดตั้งเสมอ

## [v2.2.11] - 2026-10-10

### Added (เพิ่ม)

- **ตรวจผลกระทบข้าม flow ก่อนปิดงาน (#833):** งานที่เปลี่ยน mode, identity หรือ shared state ต้องมี impact plan ก่อน assign โดยระบุพฤติกรรมเดิม/ใหม่, source of truth, upstream/downstream และ check พร้อมผู้รับผิดชอบ; task ledger เก็บแผนต่อเมื่อสลับ provider หรือ resume และ `done` ตรวจหลักฐานที่ตรง task, scope และ Git revision ปัจจุบันก่อนปิดงาน

### Fixed (แก้)

- **สลับบัญชี Codex เมื่อชน quota จริง:** ตัวตรวจ limit ใช้ meter ของบัญชีที่ pane กำลังรันและข้อมูลสดหลังเกิดเหตุ ไม่ตีความค่า 90% เก่าของบัญชีอื่นว่าเป็นการชน limit; footer ที่แสดง `5h 0% left` ใช้เป็นหลักฐานได้ทันที
- **Lead กลับ provider ที่ตั้งไว้หลัง quota reset (#834):** เมื่อ Codex ฟื้นและ Lead เคย fallback ไป Gemini ระบบย้าย Lead กลับอัตโนมัติ; เมนูเลือก provider ตรวจ provider ของ pane จริง จึงสั่งกลับได้แม้ค่าที่ตั้งไว้เดิมเป็น Codex อยู่แล้ว
- **ความผิดพลาดของ cockpit (#827–#832):** แก้ git snapshot บน Windows, inbox digest ที่เตือนผิด, Codex ที่ resume sub-agent thread แทน pane หลัก, Lead ที่พลาดนโยบาย cockpit เมื่อโปรเจกต์มี AGENTS.md, QA assignment ที่ทับสถานะข้อความ reviewer และ PWA ที่ปนประวัติ/สถานะข้าม provider หรือบัญชี พร้อม regression tests
- **ความเสถียรของ full QA gate:** แยก state ของ usage store ในเทสบัญชี และตรวจสี fallback ตาม theme ที่ใช้งานจริง เพื่อไม่ให้ผลเทสขึ้นกับลำดับหรือ state จากเทสอื่น

## [v2.2.10] - 2026-10-08

### Fixed (แก้)

- **สลับบัญชีตอนติด limit แล้วกลับมาเปิดบนบัญชีเดิมที่ติดอยู่ และวนซ้ำทุก ~40 วินาที (#826):** prod เปิด V2 router (`core-v2-settings.json` `router: true`) ซึ่งเลือกบัญชีของโปรเจคแล้วเขียน `CODEX_HOME` / `CLAUDE_CONFIG_DIR` ทับบัญชีที่เพิ่งสลับไป pane ใหม่จึงรันบนบัญชีที่ติด limit (unirecon: สลับ monchai500 → sabuytube แต่จอยังขึ้น `5h 0% left · try again at 12:39`) · และหลัง respawn PaneState ถูกสร้างใหม่โดยไม่มีบัญชีที่สลับ ตัวตรวจ meter จึงไปเช็คบัญชีของโปรเจค (ที่ยังติด) แล้วสลับซ้ำวนไป · ตอนนี้บัญชีที่สลับมีผลเหนือ V2 router และ pane จำบัญชีที่ spawn จริงไว้กับตัว (`_spawn_account`) ตัวตรวจ meter, ขั้นยืนยัน และการเลือกบัญชีถัดไปอ่านจากตรงนั้น
- **แจ้ง "codex quota reset แล้ว" ทั้งที่บัญชีที่ติดยังติดอยู่:** ระบบบันทึกว่า "ทั้ง provider ติด" ทันทีที่ pane ชน limit ทั้งที่ยังมีบัญชีอื่นให้สลับ แล้วตัว reprobe ไปเช็คแค่บัญชี default (ที่ไม่เคยติด) เลยประกาศว่า reset · ตอนนี้บันทึกว่า provider ติดก็ต่อเมื่อไม่มีบัญชีไหนของ provider นั้นรับงานได้แล้ว และ reprobe ของ Claude/Codex ดูทุกบัญชีจาก usage meter — บอกว่ากลับมาใช้ได้เฉพาะเมื่อมีบัญชีที่ login อยู่ ตัวเลขสด (≤15 นาที) และยังต่ำกว่า 95%

## [v2.2.9] - 2026-10-08

### Added (เพิ่ม)

- **ชน limit แล้วสลับไปบัญชีอื่นของ provider เดิมอัตโนมัติ:** เมื่อ pane ของ Claude หรือ Codex ชน usage limit ทั้งที่งานยังไม่เสร็จ cockpit จะเลือกบัญชีอื่นของ provider เดิมที่ login ไว้ (Settings → Accounts) ที่ยังไม่ติด limit ทั้งตามที่จำไว้และตาม telemetry ของบัญชีนั้น แล้ว respawn ตำแหน่งเดิมบนบัญชีนั้น ส่งใบงานเดิม + output ล่าสุด + path transcript ไปด้วย (flow เดียวกับ reroute ข้าม provider) · ถ้าทุกบัญชีติดหมดถึงจะย้ายไป provider อื่นตาม policy เดิม · ทำงานในโหมด "หยุดรอ" ด้วย เพราะไม่ได้เปลี่ยน provider · สลับเฉพาะ pane นั้น (`PaneState.account_override`) บัญชีที่ตั้งให้ทั้งโปรเจคไม่เปลี่ยน · Claude ได้ curated config dir แยกต่อบัญชี จึงไม่ทับ credentials ของ pane อื่นที่ยังรันอยู่ · งานถัดไปที่ spawn ระหว่างบัญชีของโปรเจคยังติด limit จะเริ่มบนบัญชีที่ว่างเลย · ข้ามโปรไฟล์ที่เป็นบัญชีเดียวกันแต่ตั้งชื่อต่างกัน · gap: agy/opencode/cursor ยังไม่มีวิธีชี้ pane ไปที่บัญชีอื่น จึงยังใช้ reroute ข้าม provider อย่างเดียว

- **ใช้ usage meter เป็นสัญญาณหลักว่าบัญชีติด limit (ข้อความบนจอเป็นทางสำรอง):** meter มีทั้ง % ที่ใช้ไปและเวลา reset ของแต่ละบัญชีอยู่แล้ว ไม่ต้องรอให้ CLI พิมพ์ข้อความ (ซึ่งแต่ละเจ้าเขียนไม่เหมือนกัน) · **ระหว่างทำงาน:** watchdog เช็คบัญชีที่ pane ใช้จริงทุกรอบ ถ้า window ไหนถึง 100% ถือว่าติด limit แล้วเข้า flow สลับบัญชี/provider ทันที เวลา reset มาจาก meter · **ก่อนเริ่มงาน:** ถ้าบัญชีของโปรเจคใช้ไปแล้ว ≥95% จะเริ่ม pane บนบัญชีอื่นที่ยังว่างเลย และไม่เลือกบัญชีที่ meter บอกว่าใกล้หมด · อ่านเฉพาะตัวเลขที่ meter ดึงมาเก็บไว้แล้ว ไม่ยิงขอใหม่บน UI thread · ไม่เชื่อ snapshot ที่เก่ากว่า 15 นาที หรือ window ที่เวลา reset ผ่านไปแล้ว · window เฉพาะรุ่น (Claude `seven_day_sonnet`) ไม่นับว่าบัญชีหมด · ขั้นยืนยัน (#704) ตรวจกับบัญชีที่ pane ใช้จริง (เดิมตรวจบัญชีของโปรเจค/บัญชี default ของ codex เสมอ)

### Fixed (แก้)

- **ตรวจไม่เจอว่า Codex ชน usage limit เลย จึงไม่สลับอะไรให้ แม้จะเปิดโหมดสลับไว้:** codex แสดง `■ You’ve hit your usage limit … try again at 12:39 PM.` มี bullet `■`, apostrophe แบบโค้ง และขึ้นบรรทัดใหม่ก่อนเวลา reset ซึ่งตัวตรวจที่ทำมาตามหน้าจอของ Claude ไม่รู้จักสักอย่าง (prod ai-vdo: ไม่มี event `rate_limit_detected` ของ backend เลย) · ตอนนี้รองรับทั้งสามแบบ และอ่านเวลา reset จาก "try again at" ได้

- **pane ที่ใช้ repo เดียวกันไป resume conversation ของอีก pane (#824, #822):** ตอนปิด pane หลัง done cockpit หา session ของ codex ด้วย "rollout ใหม่สุดใน cwd" ถ้า 2 pane ใช้ repo เดียวกันก็จะได้ session ของอีกคน (prod ai-vdo: frontend กับ backend ได้ `01a118f3` ทั้งคู่ แล้ว frontend ไปทำงานเสียงของ backend ซ้ำบนไฟล์ชุดเดียวกัน · `Fork created` คือ codex เปิด session ที่อีก process ใช้อยู่) · ตอนนี้จะข้าม session ID ที่ pane อื่นใช้หรือจะ resume อยู่ (ทุก provider) และ codex จะรับเฉพาะ rollout ที่เริ่มหลัง pane นี้ spawn ถ้าไม่แน่ใจให้ spawn ใหม่ ไม่ resume ของคนอื่น · ถ้า pane รายงาน done ด้วย task ID ของ role อื่นที่ยังเปิดอยู่ Lead จะได้คำเตือน 🚨 ว่าอาจทำงานซ้อนกัน แทนข้อความ "task เก่า"
- **ใบงานค้างในช่องพิมพ์ของ codex ไม่ถูก submit (#819):** ทางส่งงานที่ปิด repaste ส่ง `payload=None` ซึ่งทำให้ตัวตรวจหลัง Enter มองไม่เห็นข้อความที่ค้างในช่องพิมพ์ด้วย พอ pane ยังไม่ ready (codex เพิ่ง resume) ก็สรุปภายใน 1 วินาทีโดยไม่กด Enter ซ้ำเลย · ตอนนี้แยก flag `repaste` ออกจาก payload: ยังตรวจช่องพิมพ์และกด Enter ซ้ำตามงบเดิม แต่ไม่ paste ซ้ำ (#134 ยังเหมือนเดิม) ใช้ทั้งการส่งใบงานและ `takkub send` · เพิ่มคำสั่ง `takkub submit --role X` (Lead) กด Enter ให้ข้อความที่ค้างในช่องพิมพ์ ถ้าช่องว่างจะไม่ทำอะไร
- **แจ้ง "forwarded when pane ready" ซ้ำทุกนาทีขณะ pane ยัง busy (#820):** ตัวส่งงานในคิวตอน pane ว่างเรียก dispatch ที่ busy-guard ใส่งานกลับเข้าคิวแต่ตอบ ok · ตอนนี้ถ้างานกลับเข้าคิวจะไม่แจ้ง Lead (log `queued_assignment_still_busy`) แจ้งครั้งเดียวตอนส่งจริง
- **งานเดียวมี task ID 3 ตัว (#821):** delivery สร้าง uuid ใหม่แทน task ID ของ pane → ตอนนี้ใช้ task ID เดียวกันตลอดทาง (assign → คิว → delivery-unconfirmed) และข้อความคิว/forwarded แสดง backlog ID คู่กัน · งานที่ค้างในคิวเกิน 2 นาทีเคยหลุดจาก backlog card (stash หมดอายุ) ตอนนี้ card ติดไปกับงานในคิว
- **`takkub tail` ภาษาไทยตกสระ (#823):** pyte หยุดวาดทั้งก้อนเมื่อเจอสระ/เครื่องหมายไทยที่ combining class = 0 (ึ ์ ี ั ...) ข้อความที่เหลือทั้งบรรทัดหายไป (`ข้อความถึง backend` → `ข้อความถ`) · screen ของ cockpit ต่อเครื่องหมายเหล่านี้เข้ากับตัวอักษรก่อนหน้าแล้ว — ตัวตรวจ prompt/draft ทุกตัวที่อ่านหน้าจอก็ได้ข้อความไทยครบด้วย
- **คำเตือน "Lead follow-ups require review" ซ้ำทุก done (#823):** เตือนเฉพาะข้อความที่ยังไม่ยืนยันว่าถึง หรือเพิ่งถึงไม่เกิน 60 วินาทีก่อน done · ข้าม ID ที่ note อ้างถึงแล้ว และเตือนแต่ละ ID ครั้งเดียว · ข้อความ attribution บน shared tree เปลี่ยนเป็นภาษาที่อ่านเข้าใจ (ยอดอาจรวมไฟล์ของ pane อื่น ใช้ `--isolation worktree`)
- **หน้า usage แยกโซนต่อเจ้า และ PWA เห็นทุกบัญชี:** popup บน desktop เคยเรียงทุกการ์ดตามสถานะ/% ทำให้ Codex 2 บัญชีแยกกันคนละที่ (มี Gemini คั่น) และพิมพ์ชื่อ window กับ % ซ้ำสองบรรทัด · ตอนนี้แต่ละเจ้ามีโซนของตัวเอง (หัวโซน + "N บัญชี") บัญชีอยู่ในโซนเดียวกันคั่นด้วยเส้น แต่ละ window เป็นแถว `ป้าย | บาร์ | %` และบรรทัด reset เล็กๆ ใต้บาร์ · `/api/usage` ของ PWA เคยส่งแค่ 1 แถวต่อเจ้า (บัญชีที่ 2 ไม่ถึงมือถือเลย) ตอนนี้ใช้ตัวประกอบรายการเดียวกับ desktop (`provider_usage.display_rows`) และ PWA จัดโซนแบบเดียวกัน (sw cache v46)
- **MemoryError ใน Logs panel (#818):** อ่านท้าย log ด้วย `read()` แบบไม่จำกัด ถ้า log โตระหว่าง `stat()` กับ `read()` ก็อ่านเกินไปเรื่อยๆ · จำกัดที่ `tail_bytes`

## [v2.2.8] - 2026-10-07

### Fixed (แก้)

- **compact อัตโนมัติทำงานกับ codex teammate และ opencode ด้วย (เดิมมีแค่ Claude):** ProviderSpec มีฟิลด์ใหม่ `compact_command` ที่ใส่เฉพาะคำสั่งที่ทดสอบกับ CLI จริงแล้ว (claude/codex/opencode = `/compact`) · watchdog ใช้กฎ "ว่างนานพอแล้ว compact" กับทุก provider ที่มีคำสั่งนี้ และ log `provider` ใน event · codex Lead ใช้กฎนี้ด้วยถ้ากฎเดิม (cached input) ไม่ยิง · agy 1.3.1 ไม่มีคำสั่ง compact เอง (`/compact` และ `/compress` = Unknown command) แต่ compact ตัวเองเมื่อถึงเกณฑ์ cockpit จึงไม่พิมพ์อะไรใส่ · cursor ยังไม่ได้ทดสอบ (เครื่องนี้ไม่มี CLI) จึงยังไม่เปิด · ทดสอบ watchdog ตัวจริงกับ CLI จริงแล้ว: claude 50k → 4k tokens, opencode 16K → 2.7K
- **ตัวเช็ค draft มองไม่เห็นข้อความที่พิมพ์ค้างใน opencode:** ช่องพิมพ์เป็นกรอบ `┃` ไม่มีสัญลักษณ์ prompt จึงอ่านเป็น "ว่าง" เสมอ · ตอนนี้ดูจากตำแหน่ง cursor ของ terminal (ทดสอบกับ opencode 1.18.35 ตัวจริง) cockpit จึงไม่พิมพ์ `/compact` หรือข้อความอื่นทับสิ่งที่ user พิมพ์ค้างไว้

## [v2.2.7] - 2026-10-07

### Fixed (แก้)

- **pane ของ codex crash-loop ตอนเริ่มงานใหม่ เพราะ resume session ที่ไม่มีอยู่จริง (#817):** role ที่เคยรันด้วย Claude แล้วสลับไปใช้ codex ยังจำ session ID ของ Claude ไว้ ตอน `done()` ID นี้ถูกจับคู่กับ provider=codex แล้วงานถัดไปถูกสั่ง `codex resume <ID ของ Claude>` → codex ตอบ "No saved session found" แล้วปิดตัว (exit 1) วน respawn จนโดน cap และใบงานค้างเป็นข้อความขยะ (พบบน prod ai-vdo) · ตอนนี้ก่อน auto-resume จะเช็คว่า session นั้นมีอยู่จริงในที่เก็บของ provider ตัวนั้น ถ้าไม่มีให้ spawn session ใหม่และลืม ID เก่า (log `auto_resume_session_missing`) ทั้งเส้นทางของ Claude และ provider อื่น · spawn ใหม่ที่ไม่ resume จะทิ้ง ID ที่ role เคยรายงานไว้ด้วย ID ของ provider ก่อนหน้าจึงไม่ติดข้ามมาอีก

## [v2.2.6] - 2026-10-07

### Docs (เอกสาร)

- **ส่งข้อความตอน provider กำลังทำงาน: steer หรือรอคิว (ต่อจาก #809):** ทดสอบกับ CLI จริงด้วย `tools/steer_probe.py` · claude 2.1.292 และ opencode 1.18.34 รับเข้าคิวแล้วแทรกเข้า turn ที่รันอยู่หลัง tool call ถัดไป · agy 1.3.1 รับเข้าคิว แต่ใช้ข้อความหลัง turn จบ (ถ้าต้องให้มีผลทันทีต้อง Esc ก่อน) · ไม่มีตัวไหนทิ้งข้อความค้างเป็น draft · cursor ยังไม่ได้ทดสอบเพราะเครื่องนี้ไม่มี CLI · ตารางอยู่ใน `docs/audit/2026-10-07-busy-input-steer-vs-queue.md`

### Fixed (แก้)

- **compact อัตโนมัติไม่เคยยิงกับ Lead/pane ของ Claude ที่ว่างอยู่:** Claude Code แสดงคำแนะนำสีเทา (ตัวจาง SGR 2 เช่น `❯ เอาแบบนี้ เริ่มเลย`) ในช่องพิมพ์ แต่ pyte ทิ้ง attribute ตัวจาง ตัวเช็ค draft จึงนับเป็นข้อความค้าง แล้ว watchdog ข้าม `/compact` ไปตลอดโดยไม่ log อะไร (พบบน prod wash-locker 2026-10-07) · ตอนนี้หน้าจอเก็บ attribute ตัวจางต่อช่อง และตัวเช็ค draft ไม่นับข้อความตัวจาง (ข้อความที่พิมพ์จริงยังนับเป็น draft) · ถ้าข้ามเพราะเจอ draft จริง จะ log `proactive_idle_compact_skipped reason=draft` ครั้งละรอบที่ว่าง
- **qa-gate full lock ค้างบน Windows:** `release()` ลบโฟลเดอร์ slot ไม่สำเร็จเมื่อ waiter กำลังอ่านไฟล์ `pid`/`heartbeat` อยู่ (Windows ไม่ยอมลบไฟล์ที่เปิดค้าง) แต่ error ถูกกลืนเงียบ โฟลเดอร์จึงค้าง และคิวถัดไปต้องรอ stale 90s · ตอนนี้ลองลบซ้ำจนสำเร็จ (stress 300 รอบ: ค้าง 5 → 500 รอบ: ค้าง 0)
- **ติดตั้งครั้งแรกผ่าน npm:** `npm install -g agent-takkub` ติดตั้ง Claude และ Codex CLIs ที่ยังไม่มีให้อัตโนมัติ พร้อมตรวจว่ารันได้ และแสดงขั้นตอน login ทั้งสองตัว · แก้ Windows ที่เรียก `npm.cmd` ตรงๆ แล้วได้ `EINVAL` โดยรัน npm ผ่าน Node · ใช้ global prefix เดียวกับการติดตั้ง cockpit และใช้ provider เดิมเมื่อมีแล้ว

## [v2.2.5] - 2026-10-06

### Added (เพิ่ม)

- **`takkub assign --isolation worktree --branch <name>` (#813 ต่อ):** ตั้งชื่อ branch ของ worktree ตาม flow ของโปรเจค (เช่น `feature/recon-export` คู่กับ `--base origin/main`) งานลง branch จริงเลย ไม่ต้อง cherry-pick จาก `wt/<role>-<ts>` · ชื่อต้องถูกต้องและยังไม่มีอยู่ (ไม่ทับ branch เดิม) · ใช้คู่ `--shards` ไม่ได้

### Fixed (แก้)

- **cleanup ของ worktree ลบได้เฉพาะ branch `wt/*` ที่ cockpit ตั้งเอง:** `clean --force` / force_remove / finalize ถอดแค่ worktree ของ branch ชื่ออื่น — branch และ commit ของ user อยู่ครบ (ทดสอบกับ git จริง) · worktree ของ cockpit ระบุจาก path ใต้โฟลเดอร์ worktrees ด้วย ไม่ใช่แค่ชื่อ `wt/` (list / merge / หาคืนหลัง restart / แผง git status เห็นครบ)

## [v2.2.4] - 2026-10-06

### Fixed (แก้)

- **done ที่มี id ข้อมูลโปรเจค ถูกปัดเป็น "task เก่า" (#811):** ตัวจับ task id อ่าน `task 08baf710-…` (UUID ของงาน reconcile) เป็น id ของ cockpit แล้วไม่ปิดใบ — ตอนนี้นับเฉพาะ `[task <id>]` ที่ระบบสั่งให้ขึ้นต้นโน้ต
- **pane ค้าง busy หลัง done → ใบใหม่เข้าคิวตลอด (#812):** done ที่อ้าง task อื่นถูกจดไว้ · pane ที่ว่างอยู่ที่ prompt หลัง done แบบนั้นรับใบใหม่ทันที (และ drain คิวเดิมได้) ไม่ต้อง `close` แล้ว assign ซ้ำ
- **Inbox digest เตือน "note incomplete" ผิด (#814):** โน้ตย่อหน้าเดียว `STATUS: … CHANGED: … EVIDENCE: … REMOVED: …` นับว่าครบแล้ว · ป้าย `merge:` วัดจาก branch ที่ HEAD ของ worktree อยู่จริง (ไม่ใช่ `wt/<role>-<ts>` ตอนสร้าง)
- **fix-loop ชวน route แก้ของนอก scope (#815):** FAIL ที่โน้ตบอกว่านอก scope / ของที่ user พักไว้ → แจ้งให้รายงาน user ไม่เสนอ role และไม่นับรอบ fix-loop · prompt ปกติมีขั้นเช็ค scope ก่อน route
- **Codex: ข้อความแก้ทิศกลางงานไปรอท้ายคิว (#809):** พิสูจน์บน codex 0.160 — Enter ระหว่างทำงาน = steer (เข้า turn ที่กำลังรันหลัง tool call ถัดไป) ส่วน Tab = รอจบ turn · `takkub send` ถึง teammate กด Enter ก่อน (ถ้าไม่ยืนยันค่อยถอยไป Tab แบบ #721) · notice เข้า Lead ยังเข้าคิว
- **UI ค้าง 2.7s ตอน spawn gemini (#808):** registry `~/.gemini/config/projects/*.json` cache ต่อไฟล์ด้วย mtime+size ไม่ read/parse ใหม่บน main thread ทุก spawn
- **Chrome ของ cockpit ซ้อน 9222 กับ CDP Chrome ของ user (#807):** ถ้ามีคนถือ `[::1]:9222` อยู่แล้ว cockpit ไม่ launch ตัวที่สองบน 127.0.0.1 และแจ้ง Lead · tab เริ่มต้นของ Chrome cockpit ตั้งชื่อว่าเป็นของ cockpit (เห็นใน `/json/list`)
- **skill ที่ learn แล้วเรียกผ่าน Skill tool ไม่ได้ (#816):** link skill เข้า `.claude/skills` ของ**ทุก path** ของโปรเจค (เดิมแค่ path แรก) และ link ทันทีหลัง Skill Learning รายงาน ไม่ต้องรอ spawn ใหม่
- **worktree แตกจาก HEAD ผิด base + ไม่มี node_modules เงียบๆ (#813):** `.takkub/worktree.json` รับ `"base": "origin/main"` เป็นค่า default ของโปรเจค · เตือนตอนสร้างเมื่อ main tree มี node_modules แต่ worktree ไม่มี
- **mobile check คืน "ผ่าน" ทั้งที่ไม่ได้ตรวจ (#805):** ไม่มี playwright → คืน `MOBILE_CHECK_SKIPPED` แทน list ว่าง
- **ใบงานยาว+ไทยเข้า codex ตัวอักษรหาย (#806):** แก้แล้วตั้งแต่ v2.2.1 (ทุก assign ส่งผ่านไฟล์ .md) — prod ที่เจอยังรัน 2.1.47

## [v2.2.3] - 2026-10-03

### Fixed (แก้)

- **Skill Learning: reflect Lead/pane ได้ transcript จริงแทนหน้าจอ terminal ที่เพี้ยน (#804):** ตัวหา session ของ claude ไม่ได้มองไปที่ `CLAUDE_CONFIG_DIR` + โฟลเดอร์ `takkub-project-<ns>` ของ pane เลยหา JSONL ไม่เจอแล้วตกไปใช้ PTY เงียบๆ (worth 0 ทุกครั้ง) — ตอนนี้ใช้ dir ที่ pane ถูก spawn จริง (หรือคำนวณจาก profile ถ้า pane ปิดไปแล้ว) และเลือกไฟล์ที่ session id ตรงก่อนไฟล์ใหม่สุด · PTY fallback ตัดแถว spinner/status ออก
- **PTY render ทิ้งข้อความหลังสระบน/วรรณยุกต์ไทย (#804):** pyte `break` เมื่อเจอ zero-width char ที่ combining class = 0 (ั ิ ี ์ …) ทำให้ `ไฟล์ settings ที่ map` เหลือ `ไฟล` — แก้ใน `_render_pty_tail` (ใช้ทั้ง `takkub tail`/`status` และ Skill Learning)
- **Skill Learning: reflector fallback เคารพ quota policy (#803):** โหมด auto ไม่ลอง provider ที่อยู่ใน `exclude_providers` และถ้า policy = `park` ใช้แค่ provider ของ pane เอง · ถ้าล้ม summary บอกทุกตัวที่ลองพร้อมเหตุผล (`claude: unrecognized_model · codex: quota`) · `status` แสดงลำดับที่จะลองจริงทั้งหมด

## [v2.2.2] - 2026-10-02

### Added (เพิ่ม)

- **Skill Learning — cockpit เรียนรู้ skill เองจากงานจริง ทุก provider:** ทุกครั้งที่ pane รายงาน done ระบบอ่านงานนั้น (transcript ของ claude/codex/gemini/opencode/cursor หรือ terminal transcript) แล้วกลั่นบทเรียนที่ใช้ซ้ำได้เป็น skill ลง skill store กลาง — ตรวจก่อนบันทึก (หลักฐานต้องเป็นข้อความจริงในงาน, ไม่มี secret, บอกว่าใช้เมื่อไหร่), รวม skill ซ้ำแทนการสร้างใหม่, archive skill ที่ไม่มีใครใช้เอง (ย้าย ไม่ลบ), ไม่แตะ skill ที่ user เขียนเอง · ทุก pane เห็น index ใน boot context และใส่ `[skill: <name>]` ใน done note เมื่อทำตาม · ตัวกลั่นเลือก provider ที่ใช้ได้บนเครื่องนั้นเอง (ลองตามลำดับ, ตัวที่ล้มพักไว้ 30 นาที) และใช้ env/บัญชีเดียวกับ pane จริง · ตั้งค่าที่ Settings → Knowledge หรือ `takkub skills learned mode auto|propose|off` · คำสั่ง `takkub skills learned status|list|show|runs|reflect|archive|revive|curate` (แรงบันดาลใจจาก tigerless-labs/autoharness, design: `docs/architecture/skill-learning.md`)

### Fixed (แก้)

- skill store: ไม่ link โฟลเดอร์ภายใน (`.archive`, `.tmp-*`) เข้า `.claude/skills/` ของโปรเจกต์ และลบ link ที่ปลายทางหายไปแล้ว — เดิม junction บน Windows ที่ค้างไว้ลบไม่ได้

## [v2.2.1] - 2026-10-02

### Added (เพิ่ม)

- **นโยบายเมื่อโควตาหมด (#791 #798):** เลือกได้ว่าจะสลับ provider อัตโนมัติหรือพักรอจน reset (ตั้งต่อโปรเจกต์/ทั้งระบบ) และกำหนด provider ที่ห้ามสลับไปได้
- **Settings:** Reviewer, QA และ Design Critic ตั้ง provider/model/effort แยกกันได้; PWA แสดงรูปในข้อความครบทุกภาพ

### Fixed (แก้)

- **ส่งงานผ่านไฟล์ `.md` เสมอ:** ใบงานทุกความยาวรวมถึง Codex และ notice ยาวที่ส่งถึง Lead จะถูกบันทึกเป็น `.md` แล้วส่งแค่ path; ถ้าเขียนไฟล์ไม่ได้จะรายงาน failure แทนการ paste เนื้อหาเต็ม
- Codex: ตรวจเจอหน้าต่าง "session ถูก lock โดยแอปอื่น" ไม่ส่งงานแบบไม่รู้ตัว (#787) · assign เข้า pane ที่ปิด/ว่างได้ไม่ชนชื่อ role (#788) · `takkub.ps1` เลี่ยง cmd ตัดอักขระ `|` (#789) · ตัวตรวจ done-note รับหัวข้อมี qualifier และ evidence แบบ bullet (#790)
- กันงาน browser/e2e ไม่ให้ใช้ `--mode subagent` (#792) · ทิ้ง notice backlog ที่ปิดแล้วตอนส่ง (#793) · `takkub close|kill|tail <role>` แบบ positional (#794) · คิวผูก task id ไม่ให้ pane รันงานเก่าแทน (#795)
- worktree: กัน junction ที่ไม่ได้ track ลบ repo หลัก (#796) · `kill --pid` ปิด process ลูกทั้งต้นไม้ (#797) · reaper ไม่เตือนผิดเมื่อ pane done แล้ว (#799) · multi-repo หา git repo ย่อยในโฟลเดอร์ที่ไม่ใช่ git (#800) · Windows PTY transcript ขึ้นบรรทัดใหม่ถูกต้อง (#801)
- migration rollback: คืนไฟล์จาก backup แล้วล้าง read cache ด้วย — เดิมอาจอ่านได้ค่าที่ step เขียนทับไว้ต่ออีก ~3 วินาที (CI Windows แดงเป็นพักๆ)
- อัปเดต `virtualenv` 21.7.13 ปิด Dependabot alert 4 ใบ (#802)

## [v2.2.0] - 2026-10-01

### Added (เพิ่ม)

- **เปลี่ยน Lead จากปุ่ม ×:** ยืนยันก่อนปิดเฉพาะ Lead แล้วเปิดตัวแทนพร้อมบริบทงานเดิม โดย pane ของเพื่อนร่วมทีมทำงานต่อ; เลือก provider สำรองเมื่อ provider เดิมติดโควตา

### Fixed (แก้)

- **หน้าต่างยืนยัน spec (#785):** งานยาวเลื่อนได้ในหน้าต่างที่ไม่สูงเกินจอและมีปุ่มยืนยันอยู่ด้านล่าง; CLI บอกว่ารอผู้ใช้ยืนยันก่อนส่งงาน และคำขอที่ปฏิเสธส่งซ้ำได้ทันที
- **การ์ด backlog ค้าง (#786):** ผูก task กับการ์ดที่ถูกต้องแม้มอบหมาย role เดียวกันหลายงานหรือใช้ reviewer alias; งานสำเร็จย้ายไป review ส่วน FAILED คงไว้สำหรับแก้ต่อ; เตือน Lead ตอน done/close และแสดงการ์ดค้างเกิน 24 ชั่วโมงใน digest; เพิ่มการตรวจ stdout ของ `backlog list`
- **สลับ provider เมื่อโควตาหมด:** ลอง provider ที่ใช้ได้ครบก่อนหยุดรอบ reroute, จับ quota banner ที่ซ้อนในผลลัพธ์ CLI และไม่ส่ง model/effort ของ provider เดิมไปยังตัวแทนคนละ provider
- **ความเสถียรของชุดทดสอบ:** ตรวจไฟล์ usage ตามเดือนของข้อมูลจริงและตรวจสีปุ่มอัปเดตตาม theme ปัจจุบัน เพื่อให้รันข้ามเดือนและข้าม theme ได้

## [v2.1.48] - 2026-09-30

### Fixed (แก้)

- **assign/cancel (#775):** ยกเลิก queued assignment พร้อม task และบอกชัดเมื่อ git advisory ยังอนุญาตให้ assign; ข้อความเล่าเหตุการณ์เก่าไม่ trigger warning
- **quota handoff (#776):** ไม่ตีความ usage limit เป็นคำถามผู้ใช้ และส่ง transcript path กับ output ล่าสุดให้ pane ที่รับงานต่อ
- **done/multi-provider (#777 #778):** ตรวจ CHANGED/EVIDENCE/REMOVED ทุก provider, แสดงงานค้างของ Lead inbox, ใช้ provider ที่รันจริงใน fix-loop และ route ตามเจ้าของไฟล์/role ก่อน keyword ทั่วไป
- **QA/typecheck (#780 #781):** เก็บ Node QA report และชื่อ suite ที่ล้มเหลว; lint fail ไม่ข้าม typecheck/test อิสระ และ pane อื่นทำงานไม่บล็อก tsc เมื่อทรัพยากรเครื่องยังพอ
- **closed pane status (#782):** ใช้ Note จาก done report ของ transcript เดียวกันแทน terminal preview ที่เสียหลัง pane ปิด รองรับทุก provider
- **Claude model picker (#783):** discover model ผ่าน CLI initialize ตอน boot/เปิด Settings โดยไม่ส่ง generation และใช้ auth ของ CLI; normalize dotted model ID ตอน Save; ตรวจ model_fallback แล้วแสดง model จริงพร้อม warning และ event ก่อนมี token usage
- **Codex artifacts (#784):** เพิ่ม writable directories เฉพาะ artifacts/docs ของโปรเจกต์ให้ session รวม Lead; central path ที่สร้างไม่ได้ fallback ไป temporary directory ที่สร้างสำเร็จ
- **Windows CI:** ทดสอบ lease expiry ด้วยเวลาที่ควบคุมได้ เพื่อไม่ให้ disk I/O ช้าทำ assertion ก่อน expiry ล้มเหลว

## [v2.1.47] - 2026-09-30

### Added (เพิ่ม)

- **ปรับขนาดตัวอักษรช่องพิมพ์ Lead (#766):** ปุ่มลด/เพิ่ม/คืนค่าเริ่มต้น ปรับความสูงตามขนาดและจำค่าข้ามการเปิด cockpit

### Fixed (แก้)

- **Codex Lead compact วนซ้ำ:** นับ cached input เพิ่มจากครั้งก่อนให้ครบ threshold ก่อน compact อีกครั้ง และเริ่มนับใหม่เมื่อ session reset
- **ลิงก์ terminal (#767):** เปิด plain URL และ OSC 8 ผ่านเบราว์เซอร์ระบบ คลิกขวาคัดลอก URL พร้อมแจ้งเมื่อ opener ล้มเหลว
- **AskUserQuestion (#768) และ done→assign (#769):** กัน notice แทรก picker ของ Lead และส่ง brief ใหม่ผ่านเส้นทาง paste เมื่อ resume เก็บ system prompt เดิม
- **สถานะ/guard (#770 #771):** เรนเดอร์ transcript tail ผ่าน terminal emulator; ไม่ตีความข้อความใน quote หรือ `> (` เป็น process substitution และไม่ส่ง guard deny ทุกครั้งไปกวน Lead
- **UI stall (#772 #773):** ย้ายการประเมิน token ของ plugin และการอ่าน SQLite คำถาม Antigravity ออกจาก Qt main thread
- **issue local (#774):** แสดงพาธ V2 จริง จับคู่ title กับ GitHub issue ที่มีอยู่ และเพิ่ม `issue close --local`

## [v2.1.46] - 2026-09-29

### Added (เพิ่ม)

- **บังคับวินัยงานทุก provider (backlog 655512b2):** งานที่มีกฎธุรกิจเป็นตัวเลข (ค่าคอม/%/บาท/ภาษี ฯลฯ) ต้องให้ผู้ใช้กดยืนยัน spec ในหน้าต่าง cockpit ก่อน assign · ทุก task มีเพดานเวลาและ token (tiny 30 นาที/100k · normal 120 นาที/1M · deep 360 นาที/5M ปรับได้ใน `work-discipline.json` ใต้ SETTINGS_HOME) เกินแล้ว Ctrl+C + แจ้งผู้ใช้ + assign ซ้ำต้องให้ผู้ใช้ยืนยัน · นับ token เฉพาะเทิร์นที่เกิดหลัง assign (ไม่นับ cache read) · Codex Lead compact เมื่อ cached input เกินเกณฑ์ · assign ที่ถูกปฏิเสธหลัง CLI ตอบรับคิวแจ้ง Lead ทันที · gap ของ gemini/cursor (ไม่มี token meter) แสดงใน capability matrix
- **เพดานรอบแก้ถูกบังคับจริง (#762):** ledger ถาวรต่อใบงาน นับต่อข้าม role/provider · ครบเพดาน `takkub assign` ปฏิเสธจนกว่าจะใส่ `--ack-ceiling "<เหตุผล>"` · re-assign ที่ไม่ใส่ `--backlog` ผูกกลับใบเดิม · ประวัติความพยายามแนบไปกับใบงานของ pane ใหม่
- **skill กลางเรียกใช้แบบ native ใน codex (backlog 82a5bb37):** global skills link เข้า `CODEX_HOME/skills` ที่แยกใต้ DATA_HOME (codex auto-trigger ได้เอง) · project skills ยังเป็น AGENTS.md appendix กันรั่วข้ามโปรเจค · provider ที่ยังไม่รองรับแสดง GAP ใน `takkub skills effective`
- **fix-loop ใช้ worktree เดิม:** assign `--isolation worktree` ของใบงานเดิมกลับไปใช้ worktree เดิมแทนสร้างใหม่ว่างเปล่า (`--fresh-worktree` บังคับสร้างใหม่)

### Fixed (แก้)

- **ใบงานยาวภาษาไทยค้างในช่องพิมพ์ codex แต่สถานะบอก working (#763):** ตรวจ draft ได้ถูกแม้ตัวแสดงผลตัดสระบน/วรรณยุกต์ · สถานะใหม่ `stuck:composer` · ระบบกด submit ให้เองเมื่อค้าง
- **Lead ได้ done ซ้ำหลัง ~2 นาที (#764):** digest line ที่มีช่องว่างหลัง timestamp ถูกนับว่าอ่านแล้ว
- **ย้าย provider ตอนโควตาหมดแล้วได้ผลงานเก่าของ task อื่นติดไป (#765):** Recent summary ของ role แนบเฉพาะบรรทัดที่เกี่ยวกับงานปัจจุบัน
- **assign role เดียวกันซ้อนกันแล้วใบ backlog สลับ:** ผูกใบตามข้อความงานของแต่ละ request
- **ตรวจจับกฎธุรกิจทศนิยมได้ถูกต้อง:** ค่าอย่าง `2.5%` และ `3.75 percent` ต้องขอยืนยัน spec ขณะที่เลขเวอร์ชัน `2.1.46` และเลขประกอบในบันทึกงานเทคนิคไม่ทำให้ขึ้นหน้าต่างยืนยัน
- **ส่ง task/report contract ให้ทุก provider:** pane ได้รูปแบบรายงาน STATUS/CHANGED/EVIDENCE/REMAINING และเมื่อ `AGENTS.md` เป็นของผู้ใช้ กติกานี้ส่งผ่าน task paste โดยไม่เขียนทับไฟล์
- **deps:** codeql-action 4.38.2 (#759), ruff 0.16.9 (#760)

## [v2.1.45] - 2026-09-28

### Fixed (แก้)

- **done report ไม่ขึ้น Lead inbox (#755):** digest ที่รวมหลาย role หรือถูกย้ายไปคิวสำรองยังแสดงใต้ role ที่ถูกต้อง; รายงานที่อ่านจาก inbox ก่อน digest ส่งไม่ถูกแจ้งว่า missing ผิดพลาด; หาก notice หลุดจากทุกคิวจะกู้ข้อความเดิมกลับเข้าคิวสำรองอัตโนมัติ และรอการยืนยัน submit ก่อนนับว่าส่งถึง Lead
- **อัปเดต Cockpit ผ่านหน้าบูตแล้วเจอ AttributeError (#754):** ปิด boot gate ด้วย API ที่มีจริงหลังเปิดโปรเซสเวอร์ชันใหม่
- **Claude model catalog ค้าง (#756):** เพิ่ม Opus 5.5 และ Fable 5.1 ใน Settings และ context meter, อัปเดตค่าเริ่มต้นของ Lead Pro กับ role ที่ใช้ Opus, และเก็บ model ID ที่ Claude pane รายงานจริงเข้ารายการเลือกอัตโนมัติ
- **macOS Dock launcher หลุดหลังอัปเดต (#757):** อัปเดตไฟล์ใน `~/Applications/Takkub Cockpit.app` โดยคง bundle เดิมไว้ให้ Dock pin อ้าง path เดิมได้
- **OpenCode pane ว่างบน macOS (#758):** เมื่อโปรเซสรันแต่ไม่แสดงเนื้อหานาน 45 วินาที แสดงคำแนะนำวินิจฉัยบน pane และบันทึก event แทนการค้างเงียบ

## [v2.1.44] - 2026-09-27

### Fixed (แก้)

- **`takkub close --role reviewer` ปิด pane qa ที่กำลังทำงาน (#751):** close ชื่อ reviewer / reviewer#N ปิดเฉพาะ pane ชื่อนั้น ไม่ไหลตาม alias chain ไป pane qa
- **deny `instance_guard:dynamic_write_target` บอกทางออก (#752):** ข้อความบอกให้ใช้ Edit/Write tool หรือเขียนเป้าเป็น literal path ใต้ cwd (guard ยัง default-deny เหมือนเดิม)
- **done-report แนบภาพของ pane อื่นเป็น evidence (#753):** ภาพจาก shared dir นับเป็น `📸 evidence` เฉพาะที่ note อ้างชื่อ · ที่เหลือแยกบรรทัด "ไม่ยืนยันว่าเป็นของ pane นี้" · รายงาน FAILED ไม่แนบ

## [v2.1.43] - 2026-09-27

### Removed (ถอด)

- **ถอด kimi provider ทั้งสาย (#725):** ProviderSpec, helper, ingest adapter, usage/token meter, Settings, role file, docs, tests · `takkub assign --role kimi` / `--provider kimi` ตอบข้อความชัดเจนแทน traceback
- **migrate ค่าที่ค้าง:** ตอนเปิดโปรแกรม ค่าใน role-models / routing ที่ยังชี้ kimi จะถูกเปลี่ยนเป็น claude (เขียนทับเฉพาะค่า ไม่ลบไฟล์ รันซ้ำได้)

### Fixed (แก้)

- **usage meter พังใน 2.1.42 (#749 #750):** แถว Claude แบบหลายบัญชีเก็บ `windows` เป็น list แต่ chip/popup อ่านเป็น dict → AttributeError ทุก 2 วินาทีและตอนคลิก — รับได้ทั้งสองแบบแล้ว
- **release checklist:** ก่อน bump ต้องให้ทั้ง issue เปิดและ backlog ค้างเป็นศูนย์

## [v2.1.42] - 2026-09-27

### Added (เพิ่ม)

- **สวิตช์ "ดึงข้อมูลโควตาอัตโนมัติ":** ตั้งแยกต่อ instance (dev/prod) ใน Settings → Usage และใน popup ของ usage meter · ปิด = cockpit ตัวนั้นไม่ดึงโควตาทุก provider (แสดงจากแคชร่วม พร้อมบอกอายุข้อมูล) · เปิด/ปิดมีผลทันที

### Fixed (แก้)

- **usage meter dev/prod ตีกัน:** แคชโควตาย้ายไปที่เดียวทั้งเครื่อง (`%LOCALAPPDATA%\agent-takkub\usage-cache` · mac `~/Library/Caches` · linux XDG) แยกตามบัญชี (Claude accountUuid / Codex account_id) แทนแยกตาม config dir — หลาย instance ยิง API จริง ~1 ครั้ง/รอบ/บัญชี และเคารพ 429 backoff ร่วมกัน
- **multi-account แสดงมั่ว:** plan ของ Claude มาจากเซิร์ฟเวอร์ (บัญชีเดียว = plan เดียวทุก instance) · Claude แสดง 1 การ์ดต่อบัญชี label เป็น email เหมือนกันทุก instance · Codex รวมการ์ดตาม account_id · ข้อมูลเก่าเกิน 20 นาทีแสดงป้ายพร้อมอายุ · บันทึกสาเหตุ fetch ล้มเหลวลงแคช
- **Codex task ค้างใน composer แต่ถูกนับว่าส่งแล้ว (#748):** ตรวจ composer สูง (brief ยาว) ได้ · re-probe composer ทุกครั้งก่อนยอมรับ delivery · ข้อความใน composer ไม่ถูกนับเป็น `takkub done` · /compact และ nudge ไม่พิมพ์ทับ draft
- **tab ของ qa/critic (#747):** แสดง `QA · e2e` / `Critic · ui` ตาม role ที่สั่ง แทน `Reviewer · …`

## [v2.1.41] - 2026-09-26

### Fixed (แก้)

- **Quota false positive (#743):** จำกัดการตรวจ quota ตาม provider และข้อความแบนเนอร์จริง ไม่ตีความข้อความที่ agent ยกมาอ้างว่าเป็นการชน quota; ล้างสถานะ stall เมื่อยืนยันแล้วว่าไม่ชน quota
- **Native subagent guard (#744):** ใช้ role ของ subagent ที่ลงทะเบียนใน task ledger เมื่อ hook ส่ง `agent_id` มา แทน role ของ Lead ที่สืบทอดทาง environment
- **Turbo qa-gate (#745):** ส่ง flags ให้ Turbo โดยตรงสำหรับ script ปกติ และใช้ environment สำหรับ script ที่มีคำสั่งต่อเนื่อง ป้องกัน flags หลุดไปถึง Vitest/Jest
- **Queued follow-up (#746):** ไม่รับ `done` หรือปิด pane ขณะที่ข้อความ follow-up ยังรอทำงานในคิว พร้อมแจ้ง Lead ให้ทราบ
- **CI ข้ามระบบ:** ปรับเทส pane ที่จงใจทดสอบโหมดคง pane ให้ระบุโหมดนั้น และให้เทส Codex trust path รองรับ path ตัวพิมพ์เล็กบน Linux

## [v2.1.40] - 2026-09-25

### Fixed (แก้)

- **หน้าเปิดโปรแกรมไม่ถามอัพเดตอีกเลยหลังเคยติ๊ก "จำตัวเลือกนี้ไว้" + ข้าม (#726):** ค่าที่จำไว้ใช้กับ provider เท่านั้น — ถ้ามี Cockpit เวอร์ชันใหม่จะแสดงหน้าถามอัพเดตเสมอ (เดิมถูกกลืนเงียบ), เพิ่มช่อง "ตอนเปิดโปรแกรม: อัพเดต provider" ใน Settings → Providers ให้เปลี่ยน ถามทุกครั้ง/ข้าม/อัพเดตทั้งหมด ได้จริงตามที่หน้าบูตบอกไว้, และ terminal boot flow แจ้งเมื่อมี Cockpit เวอร์ชันใหม่

## [v2.1.39] - 2026-09-25

### Added (เพิ่ม)

- **Cockpit self-update alert on boot:** เพิ่มการตรวจสอบเวอร์ชันล่าสุดของ agent-takkub (Cockpit) บน npm ในจังหวะเปิดโปรแกรม (`BootFlowWindow`) หากมีเวอร์ชันใหม่จะแจ้งเตือนพร้อมแสดงความต่างของเวอร์ชัน และให้ผู้ใช้เลือกว่าจะ "อัพเดตทันที" เพื่อรีสตาร์ตเข้าเวอร์ชันใหม่ หรือ "ข้าม — ใช้เวอร์ชันเดิม" เพื่อเข้าสู่ระบบได้ทันที
- **Bulk provider & model selection ("All roles"):** เพิ่ม dropdown ให้เลือก model ควบคู่กับ provider ในแถว "All roles" ของหน้า Settings (Roles Roster) เพื่อให้กดปุ่ม "Apply to all" ครั้งเดียวสามารถเปลี่ยนทั้ง provider และ model ให้กับทุกตำแหน่งในทีมพร้อมกันได้ทันที

### Fixed (แก้)

- **Prod & Dev DATA_HOME isolation:** ป้องกันโปรแกรม Cockpit ฝั่ง Prod (`npm install -g agent-takkub` หรือ `~/.agent-takkub/venv`) ชนกับ Dev checkout โดยตรวจจับ path ของ Python venv (`sys.prefix`) แยกออกจาก `REPO_ROOT` เพื่อให้ Prod ชี้ `DATA_HOME` ไปที่ `~/.agent-takkub` เสมอแม้จะมีการติดตั้งแบบ editable ทำให้ Prod และ Dev สามารถเปิดใช้งานพร้อมกันได้โดยไม่แย่ง lock หรือ port กัน
- **Boot flow UI & provider check:** เพิ่มข้อความสถานะกำลังตรวจสอบอัพเดต provider & cockpit บนการ์ด ไม่ให้แสดงกล่องว่างเปล่า, ปิดปุ่มและเปลี่ยนข้อความเป็น "กำลังดำเนินการ…" ทันทีที่คลิก "ข้าม" ป้องกันการกดซ้ำหรือ UI ค้าง และละเว้นผลตรวจ provider ที่ตอบกลับช้ากว่าการตัดสินใจของผู้ใช้
- **Migration freeze on boot:** ข้ามการ hash SHA-256 ซ้ำซ้อนของไฟล์ใน archive v1 เก่า (191,304 ไฟล์) ในจังหวะบูทเมื่อขั้นตอนเคยสำเร็จแล้วและไม่มีข้อมูล V1 ค้างอยู่ ลดเวลาบูทจาก ~10 นาที เหลือ 0.11 วินาที
- **Windows read-only cleanup & promote validation:** ปลดสิทธิ์ read-only อัตโนมัติบน Windows เมื่อลบไดเรกทอรีตกค้าง (เช่น pack files ใน `.git`) ไม่ให้เกิด WinError 5 Access is denied, บันทึก event เมื่อเกิดข้อผิดพลาดแทนการกลืน error (bare except pass) และข้ามการตรวจสอบไฟล์ ephemeral session ใน `state/sessions/` ที่ถูกเก็บกวาดตามรอบปกติ

## [v2.1.38] - 2026-09-25

### Fixed (แก้)

- **delivery blocked prompt warning (#724):** หน่วงเวลาแจ้งเตือน prompt ถูกบล็อกด้วย grace period 20 วินาที เพื่อไม่ให้เตือนซ้ำซ้อนขณะประมวลผล
- **Docker Desktop tree cleanup (#720):** ปกป้องโปรเซส Docker Desktop และเดมอนที่เกี่ยวข้องจากการถูก terminate ในจังหวะที่ปิด pane (`_tree_kill`) ป้องกัน instance และ scratch DB ดับ
- **Generic provider session resume (#723):** รองรับการ auto-resume เซสชันข้ามการปิด pane (close-on-done) สำหรับ non-Claude providers ทั้ง Codex (`resume <id>`), Gemini/agy (`--conversation`), และ OpenCode (`--session`) พร้อมเก็บ native session id ลง `_recent_exits`

## [v2.1.37] - 2026-09-24

### Fixed (แก้)

- **Lead composer (#715):** อ่านและตอบการ์ดคำถามของ OpenCode และ agy เพิ่ม พร้อมตรวจจาก CLI จริง; ช่องพิมพ์ยังรับไฟล์แนบและสลับไปพิมพ์ใน CLI ได้
- **watchdog (#719):** รักษา pane ที่ค้างรอคำตอบ และคง provider ที่ระบุเมื่อ recover
- **Codex ระหว่างทำงาน (#721):** ส่งข้อความเข้าคิวด้วย Tab และรายงานเมื่อส่งไม่ถึงจริง; callback รับผลการส่งเพียงครั้งเดียว
- **Claude resume (#722):** เก็บ session ขณะเลื่อนปิด pane เพราะมีงานลูก และตรวจ provider ก่อนใช้ session เดิม
- **Backlog และ shell:** แก้ลำดับการ์ดใน popup, prefix คำสั่ง shell และงาน harvest ที่บล็อก UI
- **assign:** แจ้ง Lead เมื่อเปิด pane ไม่สำเร็จโดยไม่ retry ข้าม provider

## [v2.1.36] - 2026-09-24

### Changed (เปลี่ยน)

- **แถบพิมพ์ของ Lead: ปุ่ม ⌨ เป็นสวิตช์โหมด input ↔ CLI (#715, user สั่งจาก live test)** — กด = ปลดล็อก terminal ของ Lead
  แล้วย้าย focus ไปพิมพ์ใน CLI ได้ทันที (แถบพิมพ์จางลงบอกว่าอยู่โหมด CLI) · กดอีกครั้ง = ล็อกกลับ focus กลับแถบพิมพ์ ·
  ถอดแถวแป้นกดสำรอง (1-9 ลูกศร Enter Esc Tab Shift+Tab Ctrl+C) และปุ่ม "🔓 พิมพ์ใน terminal" ออกทั้งสาย (`rawKeys`,
  `KEYPAD_KEYS`) · ปุ่ม "ตอบใน terminal แทน" บนการ์ดคำถามพาเข้าโหมด CLI

### Fixed (แก้)

- **เมนู "Lead ใช้ provider" มีแค่ Claude/Codex/Gemini — ตั้ง opencode/kimi/cursor เป็น Lead ไม่ได้เลย** — รายการเขียนตายตัวตั้งแต่
  1.0.50 ก่อนมี provider อื่น (`user_actions.py`) · ตอนนี้แสดงทุก provider ใน `PROVIDER_REGISTRY` · ตัวที่ปิดใน Settings
  หรือยังไม่ติดตั้งแสดงเป็นสีจางพร้อมเหตุผล แทนที่จะหายไปเงียบๆ
- **shim ของ `takkub` ชวน agent รัน `npm install -g agent-takkub --force` เอง (#718)** — pane codex ทำตามจริงจนอัปเกรด prod
  ขณะ cockpit รันอยู่ · ข้อความเปลี่ยนเป็น "ห้ามติดตั้งใหม่จาก pane ให้แจ้ง Lead/เจ้าของ" (`cli_shim.py` ทั้ง sh และ cmd) ·
  ต้นเหตุหลักของ #718 (shim ใน WSL ตรวจ path `C:/` ไม่เจอ) แก้แล้วใน #716 v2.1.34 — prod ที่ยังรันโค้ด 2.1.33 อยู่ในหน่วยความจำ
  จะเขียน shim เก่าทับจนกว่าจะรีสตาร์ต

## [v2.1.35] - 2026-09-24

### Changed (เปลี่ยน)

- **หน้า Backlog popup ออกแบบใหม่ (แบบ A ที่ user อนุมัติ, mockup `docs/mockups/2026-09-24-backlog-popup.html`)** — เดิมแต่ละใบ
  เป็นข้อความบรรทัดเดียวโดนตัด มี scrollbar แนวนอน และพาเนลขวาว่าง · ตอนนี้: การ์ดต่อใบ (pill สถานะสี · severity · ดอง Nd ·
  ชื่อ wrap ไม่ตัด), chip กรองมีตัวเลข, ช่องค้นหาชื่อ/#id, แถบความคืบหน้า, พาเนลรายละเอียดเป็นบล็อก (ผลกระทบ/ที่มา/ไฟล์/ลิงก์ +
  รายละเอียด) และหน้าว่างตอนยังไม่เลือกใบ · ทั้งธีมมืดและสว่าง (token ใหม่ใน `cockpit_theme`) · พฤติกรรมเดิมครบ (โหมดเลือกลำดับงาน,
  พักไว้/เสร็จแล้ว/สั่งทำ)

### Fixed (แก้)

- **แถบพิมพ์ของ Lead: พิมพ์ใส่ terminal ของ Lead (ที่ล็อกอยู่) แล้วตัวอักษรหายเงียบ (#715, live test)** — prompt ของ CLI ในจอ
  หน้าตาเหมือนช่องพิมพ์ user จึงคลิกผิดบ่อย · `terminal.html` ส่ง input ตอนล็อกต่อให้ Python (ซึ่งยังไม่ส่งเข้า PTY) →
  `TerminalWidget.lockedInput` → pane Lead ย้าย focus และตัวอักษร (รวมไทย/IME) ไปที่แถบพิมพ์ · แถบเว้นห่างจาก terminal 10px

## [v2.1.34] - 2026-09-24

### Added (เพิ่ม)

- **แถบพิมพ์ของ cockpit ใต้ pane Lead แทนช่องแชทของ provider (#715)** — terminal ของ Lead ถูก lock แบบ pane อื่น
  แถบนี้เป็นทางเดียวที่พิมพ์เข้า (`lead_composer.py`):
  - ช่องพิมพ์หลายบรรทัด (Enter ส่ง · Shift+Enter ขึ้นบรรทัด) · แนบไฟล์/รูปด้วย 📎, ลากวาง หรือ Ctrl+V รูป → chip ลบได้
    · ส่งเป็น path ธรรมดาให้ทุก provider (แบบเดียวกับรูปจาก Remote) · รูปที่วางเก็บใน `runtime/attachments/<วันที่>/` (ลบเองหลัง 14 วัน)
  - เขียนเข้า PTY ทางเดียวกับการพิมพ์จริง (paste+Enter แยกจังหวะเหมือน task) — ปลุก `takkub wait` ได้ และข้อความระบบ
    ไม่ชนกับสิ่งที่กำลังพิมพ์อีกต่อไป (ร่างอยู่ในแถบ ไม่ได้อยู่ใน TUI) · Lead ยังไม่รัน → เตือนและเก็บร่างไว้
  - Lead ถามแบบเลือกข้อ → แถบกลายเป็นการ์ด (radio/checkbox หลายคำถาม ตรวจว่าตอบครบ) ส่งเป็นปุ่มกดแบบเว้นจังหวะ (#660)
    · ใช้ตัวอ่านคำถามของ Remote ผ่าน importlib (ลบ `remote/` แล้วการ์ดหาย แต่ส่วนอื่นยังทำงาน)
  - แป้นสำรอง ⌨ (1-9 ลูกศร Enter Esc Tab Shift+Tab Ctrl+C) สำหรับเมนูที่การ์ดอ่านไม่ออก + "พิมพ์ใน terminal" ปลดล็อกชั่วคราว
    (lock กลับเองเมื่อส่งจากแถบ) · ปิดทั้งฟีเจอร์ได้ด้วย `TAKKUB_LEAD_COMPOSER=0`
  - gap: การ์ดคำถามรองรับ claude ก่อน — kimi (`QuestionRequest` ใน wire.jsonl) / opencode (`question.asked`) / codex
    (`request_user_input`, Plan mode) / agy (protobuf) ยังใช้แป้นสำรอง · สำรวจครบใน #715

### Fixed (แก้)

- **`takkub done` จาก pane codex บน Windows ไม่ถึง Lead (#716)** — เครื่องที่ไม่มี Git Bash `bash` คือ WSL: shim `sh` เจอ
  `C:/.../python.exe` ที่ไม่ใช่ path ใน WSL ("cockpit interpreter missing") และตัวแปร TAKKUB_* ของ pane ไม่ข้ามเข้า WSL เลย ·
  shim แปลง path ด้วย `wslpath`/`cygpath` ก่อนตรวจ และ env ของ pane บน Windows ใส่ตัวแปร cockpit ทั้งหมดลง `WSLENV`
- **การ์ดคำถามของ Lead ค้างหลังกด Esc ปฏิเสธ แล้วคำตอบหล่นเป็นข้อความ "111"/"1121" ส่งหา Lead (#717, live test #715)** —
  `remote/notify.current_ask_state` หยุดไล่ transcript แค่ตอน Lead ตอบ/ใช้ tool อื่น จึงนับคำถามที่ถูกปฏิเสธ (tool_result
  rejected, "[Request interrupted…]", ข้อความใหม่) ว่ายังค้าง → การ์ดยิงคีย์ picker ใส่ช่องพิมพ์ปกติ · แก้: scanner hook ใหม่
  `live_ask_closed` (claude: record `type=="user"` ใดๆ หลังคำถาม = จบแล้ว) ใช้ทั้งการ์ดและตัวแจ้งเตือนมือถือ + การ์ดส่งคีย์เฉพาะเมื่อเห็น
  เมนู picker บนจอ Lead จริง (`lead_composer_answer_refused`) + 2 เทส

### Changed (เปลี่ยน)

- **backlog เป็นกฎบังคับก่อนเริ่มงาน (#714)** — #684 ออกไปเป็นแค่บรรทัดแนะนำในคู่มือ Lead
  ไม่มีด่านในระบบ จึงไม่มีใครใช้เลย (dev มี 5 ใบทั้งหมดจาก live-test) · ตอนนี้บังคับที่ระบบ:
  - `takkub assign` ทุกครั้งวิ่งใต้ใบ backlog — `--backlog <id>` หรือระบบสร้างใบจากเนื้องานให้เอง (shard ของงานเดียวกันใช้ใบเดียว)
    แล้วผูก task id ที่ assign สร้าง (`bind_task_id`) → done ครบทุก shard ใบเปลี่ยนเป็น "รอยืนยัน" · quota reroute ย้ายลิงก์ตามให้
  - Lead แก้ไฟล์โปรเจคเองไม่ได้จนกว่าจะมีใบ `doing` (`takkub backlog start --title …` / `start <id>`) — guard
    `lead_direct_edit:no_backlog_card` ใช้กับ preset ทำเองด้วย · ไฟล์ note/scratchpad/runtime ยกเว้นเหมือนเดิม
  - งานค้างไม่เด้งเตือนทุกครั้งที่เริ่มงาน (live test: เจ้าของบอกว่ารำคาญ — ถอด popup/tray/status bar และคำสั่งให้ Lead
    แจ้งออกทั้งสาย) · ดูเองได้ที่ปุ่ม 📋 Tasks หรือ `takkub backlog pending` / `list --status pending` (รวม deferred)
  - gap: ด่านแก้ไฟล์ของ Lead ใช้ PreToolUse hook ซึ่งมีแค่ claude — Lead provider อื่นยังโดนแค่ด่านฝั่ง assign

- **หน้าต่าง Remote ไม่มีช่อง "cloudflared executable" แล้ว** (`remote/settings_dialog.py`) — ทั้งโหมด Named (มี domain) และ Quick
  หา cloudflared เองตอนกด Enable: path ที่เคยเซฟไว้ (ถ้ายังมีไฟล์อยู่) → ไฟล์ข้าง credentials → PATH → `DATA_HOME/bin` →
  ดาวน์โหลดตัว official เข้า `DATA_HOME/bin` (#710 เดิมทำให้แค่ Quick) · dev ignore `bin/cloudflared*` ที่ดาวน์โหลดมา

## [v2.1.33] - 2026-09-24

รอบนี้มาจาก **system review ทั้งระบบ** (2026-09-22/23): 26 ทีมอ่านโค้ดทุก subsystem (170k LOC) ได้ 335 ข้อ →
คัด 39 ข้อ severity high → ให้ 2 ทีมอิสระค้านทุกข้อ (tracer ไล่ path จริง + skeptic พยายามหักล้าง หลายข้อ repro
จริงบน venv) → **ยืนยัน 38 ข้อ แก้ครบทั้ง 38 ข้อในรอบนี้** · รายละเอียด/repro ต่อข้อ:
`docs/audit/2026-09-23-system-review-batch2-verified.md` · รายการดิบทั้ง 335 ข้อ (med/low ยังไม่ verify):
`docs/audit/2026-09-22-system-review-batch1-findings.md`

### Fixed (แก้) — ข้อมูลหาย / เขียนทับ

- **Writer ที่ไม่ล้าง read cache ทำข้อมูลหายจริง 6 จุด** (คลาสเดียวกับ #685-#687 ที่เคยเจอใน backlog) — `takkub send`
  สองข้อความในช่วง 3 วิ ข้อความแรกหายและ `mark_delivered` กลายเป็น no-op ทำให้ replay ซ้ำหลัง respawn
  (`role_messages.py`) · assign ใบที่สองภายใน 3 วิ ทับใบแรกทั้งแถวและ open pointer (`task_ledger.py`) ·
  สร้าง custom role ตัวที่ 2 ล้มทุกครั้ง/ลบแล้วไม่หาย (`custom_roles.py`) · `takkub mcp allow/deny` อ่าน policy เก่า
  แล้วรายงานว่า "นี่คือบั๊ก" (`pane_tools_policy.py`) · migration validate→apply→validate อ่านข้อมูลก่อนเขียน
  (`core/migration/registry_copy_step.py` — เป็น writer กลางที่ทุก registry ใช้ร่วมกัน) · เลขที่ issue ซ้ำ/ใบหาย
  เมื่อ CLI คนละ process เขียนพร้อมกัน (`core/storage/v2_target.py` + `issues.py` read-modify-write ใช้ `fresh=True`)
- **`ArchiveV1LegacyStep` กวาดไฟล์ที่แอปยังใช้เข้า archive ทุกรอบ apply** (`core/migration/promote_v1.py`) — กติกาเดิมเป็น
  "ทุกอย่างที่ไม่อยู่ใน skip list" บน installed build (`SETTINGS_HOME == DATA_HOME`) จึงกวาด `remote.json` (secret จับคู่มือถือ),
  `theme-settings.json`, `performance-settings.json`, `provider-quota.json`, `bin/` (#710 cloudflared), `context/`,
  `graft-graphs/` แล้วลบต้นฉบับ — และ live writer ใหม่ทุกตัวที่เพิ่มทีหลังก็โดนกวาดตามเงียบๆ · เปลี่ยนเป็น **allow-list**
  ของไฟล์ V1 ที่ ladder step อ่านจริงเท่านั้น (prod มีร่องรอยการกวาดนี้อยู่แล้วใน v1-archive)
- **`agents/*.md` ถูก archive ทั้งที่เป็นไฟล์ที่ยังใช้** (`core/migration/promote_v1.py`) — `CUSTOM_AGENTS_DIR/<role>.md`
  คือไฟล์ที่ `custom_roles.create_role()` เขียนและ spawn อ่านทุกครั้ง การ archive ทิ้งทำให้เหลือ registry entry
  ที่ไม่มีคำสั่งอยู่ข้างหลัง
- **WAL ที่ manifest COMPLETE แล้วไม่เคยถูกล้าง** (`core/migration/promote_v1.py`) — ทุก apply รอบถัดไป resume จาก WAL เก่า
  แทนที่จะ scan ใหม่ (V1 leftover ใหม่ไม่เคยถูกนับ validate แดงค้าง) และ retry ทับไฟล์ที่แอปสร้างใหม่ไปแล้ว หรือ copy
  ทับ snapshot ก่อน migrate ซึ่งเป็นสำเนาเดียวที่ `restore-v1` จะเอากลับมาได้ · prod มี WAL ค้างแบบนี้อยู่ 29 รายการ
- **อ่าน registry พลาดครั้งเดียว = โปรเจคหายทั้งหมด** (`config.py`) — `load_projects()` fail-open เป็น dict ว่าง แล้ว
  writer ตัวถัดไป (`set_open_tabs`/`clear_active_project`) เซฟทับทันที · ตอนนี้ความล้มเหลวในการอ่านแยกจาก "ไม่มีโปรเจค" ชัดเจน
  และ writer ปฏิเสธที่จะเซฟทับ
- **เปิดไฟล์ที่เปิดอยู่แล้วทิ้งงานที่ยังไม่เซฟ** + **ไฟล์ BOM ได้ BOM เพิ่มทุกครั้งที่ Ctrl+S** (`editor_widget.py`)

### Fixed (แก้) — crash / ค้าง

- **QThread ผูกกับหน้าต่างที่ปิดได้ = ทั้ง cockpit ดับ (คลาส #688) 3 จุด** — boot wizard (`boot_flow_window.py`),
  autoskills preview และ autoskills install (`settings_window.py`) · ปิดหน้าต่างระหว่างงานยังไม่จบ → Qt fatal abort
  (0xC0000409) ฆ่าทุก pane พร้อมกัน จับด้วย faulthandler/excepthook ไม่ได้
- **กด Refresh/Test รอบสองใน Settings → Knowledge/Design พัง** (`settings_knowledge_design.py`) — ใช้ `_CallableThread`
  ที่ถูกลบไปแล้ว ปุ่มตายจนกว่าจะปิด-เปิด Settings ใหม่ (และ excepthook เปิด issue ผีให้ด้วย)
- **Lead ไม่ยอม spawn ถ้า cockpit ไม่ใช่หน้าต่างที่โฟกัสอยู่** (`main_window.py`) — gate poll ทุก 50 ms ตลอดไป
  (เช้านี้ 845 event) boot แบบ unattended/remote จึงได้ Lead ว่างเปล่า
- **ปิด tab โปรเจคแล้ว role นั้น spawn ไม่ได้อีกจน restart** (`main_window.py`) — pane ถูกล้างจาก dict ก่อน close
  จึงไม่มีการ unregister เหลือ object ที่ถูกลบค้างใน orchestrator (`wrapped C/C++ object deleted`)
- **preset role spawn เข้าโปรเจคผิด** เมื่อมี ≥2 tab (`main_window.py` — tab restore สลับ active ก่อน timer 15 วิ) ·
  **Lead spawn ล้มบน tab เดียวทำ usage corner พัง** status tick throw ทุก 2 วิ (`main_window.py`)
- **respawn แปะ task ซ้ำ** เมื่อ spawn แค่ถูก queue/defer (`orchestrator.py`, `spawn_engine.py`) — งานถูกทำซ้ำใน
  session ที่ `--resume` กลับมา

### Fixed (แก้) — guard / quota / remote

- **`pane_guard` ตัดสินข้อความใน payload เป็นคำสั่ง** (`pane_guard.py`) — `strip_takkub_text_payload` แยกบรรทัด
  ก่อนลบเนื้อหาใน quote (#649 regression) และกฎ full_suite/scope_tiny/browser/git ยังรันบน command ดิบ → done note
  ที่มีคำว่า `pytest`/`git push` ถูก deny จบงานไม่ได้ · แก้ให้ข้อความใน payload เป็น inert กับทุกกฎ โดยคำสั่งจริงยังถูกกันเหมือนเดิม
- **ชนโควตารายสัปดาห์ถูกตีเป็น false positive** (`limit_autoresume.py`) — โค้ด #704 ที่เพิ่งเพิ่มใน 2.1.32 ดูแค่ window
  `five_hour` (claude) / `primary` (codex) ทำให้ weekly 100% อ่านว่า "ยังไม่เต็ม" ยกเลิก episode แล้ว pane ค้างได้ถึง 7 วัน ·
  ตอนนี้ deny ต้องผ่าน **ทุก** window ที่รู้ค่า ถ้ามี window ไหนไม่รู้ค่า = unknown (ไม่ยกเลิก)
- **banner โควตาที่ค้างบนจอหลัง reset ถูก detect ซ้ำแล้วเลื่อนไป +24 ชม.** (`orchestrator.py`) — สร้าง episode ผีและ
  กด watchdog เงียบไปทั้งวัน
- **remote ที่ start ตอน boot ตอบ 504 ทุก endpoint** (`remote/__init__.py`) — Qt bridge ถูกสร้างบน worker thread ที่จบไปแล้ว
  signal จึงไม่เคยส่งถึง · และ boot path ไม่เคยอ่าน `captured_url` กลับมา ทำให้ `public_url`/pairing URL/report link ค้างของเก่า
- **quick tunnel หลัง restart ได้ URL ตาย** (`remote/tunnel.py`) — `captured_url` ถูก seed ด้วย public_url เก่า hostname ใหม่
  จึงถูกทิ้ง (มือถือเจอ Cloudflare 530) · เพิ่มการเช็ค `proc.poll()` ให้ quick/ngrok ที่ตายทันทีไม่ถูกนับว่าเปิดสำเร็จ
- **`takkub service-stop` ฆ่า process อื่นได้** (`service_spawner.py`) — เชื่อ PID เปล่าๆ หลัง reboot PID ถูก reuse ·
  ตอนนี้จำ `create_time`+cmdline แล้วตรวจก่อนฆ่า
- **MCP ที่ user เพิ่มเองถูกลบทิ้งตอน boot** (`shared_dev_tools.py`) — `ensure_user_mcps()` prune ทุกตัวที่ไม่มีใน
  `~/.claude.json` เมื่อมี entry ที่ไม่มี credential แม้แต่ตัวเดียว
- **account override ทับ CLAUDE_CONFIG_DIR ที่ skill gate (#563) เตรียมไว้** (`core/accounts/facade.py`) ทำให้ gate
  ไม่มีผลเงียบๆ · แก้คู่กับ `claude_auth_config.py` ที่ override ต้องยังมีผลบน dir ที่ curate แล้ว

### Fixed (แก้) — gate / boot อื่นๆ

- **migration ที่ถูก "skip" แสดงผลเป็นย้ายข้อมูลสำเร็จ** (`boot_flow.py`) — หน้า D โชว์ตัวเลขจาก plan ที่ยังไม่ได้ทำ ·
  ตอนนี้บอกตรงๆ ว่า "ยังไม่ได้ย้ายข้อมูล" พร้อมเหตุผล และซ่อนปุ่มลองใหม่เมื่อ retry เป็น no-op เชิงโครงสร้าง
- **GUI boot ไม่เคยรัน migration บนเครื่องที่ migrate ครบแล้ว** (`boot_flow_window.py`) — version marker ค้างที่ 2.1.0
  ตั้งแต่ 11 ก.ย. เพราะ `_on_plan_ready(None)` accept ทันทีโดยไม่เรียก `apply_pending`
- **`takkub qa-gate` (Node) ล้มเมื่อไฟล์ที่แก้ไม่มี spec** (`qa_gate.py`) — vitest related ขาด `--passWithNoTests`
  (ฝั่ง jest มีอยู่แล้ว)
- **release rollback ทิ้ง annotated tag ไว้** (`release.py`) — ปล่อยเวอร์ชันเดิมซ้ำถูกปฏิเสธทุกครั้งพร้อมข้อความชวนเข้าใจผิด
- **เพดานจำนวน pane จาก RAM วัดครั้งเดียวตอน boot** (`core/scheduling/facade.py`) — RAM ที่ว่างคืนมาไม่เคยยกเพดานจนกว่าจะ restart
- **feedback prompt auto-skip เขียนคีย์ทุก 150 ms ไม่มี cooldown/cap** (`lead_inbox.py`)

### Fixed (แก้) — เจอตอน live test ก่อนออก

- **pane claude ต้อง /login ใหม่ทุกครั้งที่ restart** (regression จาก fix review `core/accounts/facade.py`) — ตัด `config_dir`
  ออกจาก legacy account ทำให้ pane ใช้ curated copy (#563) เป็น `CLAUDE_CONFIG_DIR` แล้ว `ensure_curated_claude_config_dir`
  mirror `.credentials.json` จาก base ทับ refresh token ที่ Claude Code หมุนไปแล้วทุก spawn · ถอยกลับให้ pane อยู่บน base
  config dir ของ profile (skill gate แบบ curated กลับไปไม่มีผลเหมือนก่อน — ต้องแชร์ creds แบบ link แยกทำอีกใบ)
- **เลือก preset ทีมแล้วสวิตช์ยังปิดหมด** (`settings`) — `pipelines.json` ที่เซฟตอน solo-lead ก่อน fix มี `rolesEnabled=False`
  ค้างทุกตำแหน่ง กด "ทีมเต็ม" แล้ว Save กลายเป็น custom preset ปิดหมด assign ถูกปฏิเสธทุก role · ตอนนี้คลิกการ์ด preset
  = preset ตัดสินสวิตช์เอง และ Save เขียน True ทับ False เก่าให้ทุก role ที่ preset เปิด
- **กดอัปเดต provider ในหน้า boot แล้วเหมือนไม่เกิดอะไร** (`boot_flow`) — npm install รันบน worker โดย UI ไม่เปลี่ยน
  (Skip แข่งกับ install ได้) ผลถูกทิ้งใน lambda ความล้มเหลว (เช่น EBUSY) หายเงียบ · ตอนนี้ล็อกปุ่ม บอกว่ากำลังอัปเดตอะไร
  โชว์เหตุผลเมื่อพัง และ log `boot_provider_update` ทุกผลลง events.log
- **dev กับ prod bind พอร์ต remote 9999 ซ้อนกันบน Windows** (`remote`) — `SO_REUSEADDR` บน Windows ให้ process ที่สอง
  bind พอร์ตที่มีคนฟังอยู่ได้เงียบๆ ลิงก์จับคู่ของ dev ไปโผล่ที่ prod (404/`bad_secret_path`) · Windows ใช้
  `SO_EXCLUSIVEADDRUSE` แล้ว instance ที่สองจึง scan ไปพอร์ตถัดไปตามดีไซน์ (POSIX คงเดิม)
- **migration มองว่า dedup store ของ auto-issue เสีย** (`core/migration/*`, `auto_issue_capture.py`) — target
  `state/issues/dedup.json` แบบเก่า (`{"fired","signatures"}` ไม่มี envelope) ถูกนับเป็น missing key / ไม่มีข้อมูล ·
  ตอนนี้รับรูปแบบนั้นเป็น store ที่ยังใช้อยู่ และ validate ข้าม mapping ที่ retired แล้ว

## [v2.1.32] - 2026-09-22

### Fixed (แก้)

- **#704/#702: cockpit วางยา quota detector ของตัวเอง — Lead ถูก force-close + respawn 3 รอบใน 10 นาที
  (prod marnop 17:46/17:49/17:52)** — `_notify_quota_hit` quote คำ marker (`"hit your usage limit"`)
  ลง pane Lead → detector สแกนจอ Lead เจอคำเดียวกัน 6 วิต่อมา → `rate_limit_detected role=lead` ปลอม ·
  probe ยืนยัน 3% หกครั้งแต่ fallback #595 (3 นาที) reroute ทับ → takeover brief quote จอเก่า (มี marker)
  เข้า Lead ใหม่ → โดนซ้ำทุกรอบจนครบ cap 3 · แก้ 4 ชั้น: (1) `pty_session._strip_cockpit_notice_lines`
  ตัดบรรทัดที่เป็นข้อความ cockpit/log (`[system]`, `[auto-resume]`, `"event":`, `takkub …`) ก่อนสแกน
  marker ทุก provider (2) `defang_quota_markers` แทน marker ด้วย `[usage-limit banner]` ในทุกข้อความที่
  cockpit เขียนเข้า pane (notice quota-hit, takeover brief, give-up dump) (3) probe เป็น tri-state:
  `limitUsageDenied` — provider ยืนยันว่า**ไม่**เต็ม → ยกเลิกสถานะทันที (`rate_limit_false_positive`,
  แจ้ง Lead 1 ครั้ง, latch `quota_false_positive_armed` กัน re-detect จนข้อความเลื่อนพ้นจอ) แทนรอ fallback
  (4) codex/gemini ผ่าน probe ของ provider ตัวเอง (`fetch_provider_usage`) และใช้ provider ที่ชนจริง
  (`ps.quota_provider`) ไม่ใช่ `effective_provider_for("lead")` · #702 (loop 549 รอบบน 2.1.28)
  คือ #699 ที่ปิดใน 2.1.30 แล้ว — ใบนี้ปิดส่วนที่เหลือ
- **#703: `takkub inbox` โชว์ `missing (#678)` 4 role ทั้งที่ digest ส่งถึง Lead แล้ว** — `_mark_done_notices_delivered`
  รู้จักแค่ tag ดิบ `[role done]` แต่ digest render เป็น `• [stamp][role] done: …` / `[role] PASS …` →
  `_done_unread` ไม่เคยถูกล้างสำหรับ done ที่ผ่าน digest (= ทุก clean done) → 120 วิต่อมา inbox ตีเป็น missing ·
  เพิ่ม `done_roles_in_notice` อ่าน bullet ของ digest ด้วย
- **#705: assign เตือน "message ค้าง 1" แต่จริง 9 และ replay ข้อความงานเก่าใส่ pane ใหม่** — assign ใหม่ =
  งานใหม่: record `sent` ที่ยังไม่ยืนยันของ pane เดิมถูก abandon (`superseded_by_assign`) ทันที ไม่ให้
  `_reap_role_messages` replay · assign บอกจำนวนที่ยกเลิก+จำนวน stale ที่จะส่งจริง · `takkub messages --role <r> --drop`
  (lead) ยกเลิกทุกข้อความที่ยังไม่ถึง pane
- **#706: false "idle-at-prompt stalled 5m" ตอน pane รัน native subagent ยาวๆ** — ระหว่างเทิร์น footer ของ claude
  ยุบเหลือ `← for agents · ↓ to manage` (ไม่มี esc to interrupt) แม้มี `✻ Waiting for 1 background agent`
  อยู่บนจอ → `has_background_work()` ตอบ False · เพิ่ม evidence แบบชัดเจนไม่ต้องผ่าน footer gate
  (`· N shell|agent`, `waiting for N background agent`, `/tasks to see subagents`) + ก่อน escalate
  idle-at-prompt เช็ค child process จริงของ pane (`idle_at_prompt_deferred_live_children`)
- **#707: assign ไม่เตือนเมื่อ task สั่ง git ที่ guard บล็อค** — `_git_lead_only_task_warning` สแกน
  `git commit/push/merge/rebase/stash/checkout/switch/restore/reset/cherry-pick/worktree/tag` (เว้นประโยคห้าม
  รวม "ห้าม git commit เอง") แล้วบอกตอน assign ว่า Lead ทำส่วนไหนให้ · pane_guard carve-out ใหม่:
  `git worktree add --detach <path ใต้ temp dir> [commit]` บน shared tree (snapshot สำหรับ build) — รูปแบบอื่นยัง deny
- **#708: `takkub tail` เละ (ANSI ดิบ + เกาหลีปนไทยไม่มีช่องว่าง)** — pane ที่ยังเปิดคืนจอที่ render แล้ว
  (`display_lines`), pane ที่ปิดแล้ว render transcript ผ่าน `pyte.HistoryScreen` (LNM) แทน split `\n` ดิบ
- **#709: การ์ด Codex ซ้ำกลับมาบน 2.1.31 (#700 regression)** — fingerprint byte-equal ไม่เคยตรงเพราะ `resets_at`
  ของ window ที่ยังไม่เริ่ม (0%) เป็น now+5h ต่างกันทีละวินาทีต่อ fetch · เทียบ per-window (name, utilization)
  + resets_at tolerance 120 วิ แทน
- **#710: Remote Quick tunnel (trycloudflare.com) ล้มเงียบเมื่อไม่มี cloudflared** — เลือก "Quick tunnel (no domain)"
  แล้วเครื่องไม่มี binary → cockpit ดาวน์โหลด release ทางการ (GitHub) ลง `DATA_HOME/bin/` (win/mac/linux
  amd64+arm64, verify `--version`, `.part` แล้วค่อย rename) พร้อม progress dialog · `Tunnel._cloudflared_bin`
  หาใน config → PATH → DATA_HOME/bin

## [v2.1.31] - 2026-09-22

### Fixed (แก้)

- **#701: pane gemini (agy) ทำ UI prod ค้างเป็นช่วงๆ 2-13 วินาที (events.log: `main_thread_stall` 51 ครั้ง
  รวม ~216s ใน 35 นาที)** — ทุก history poll จากมือถือถูก marshal ขึ้น Qt main thread แล้วไปเรียก
  `find_antigravity_sessions` ซึ่งเปิด sqlite + อ่าน protobuf blob + realpath ของ conversation db
  **ทุกใบ ทุกครั้ง** (prod มี 500 db / 2.2GB) และเคสแย่สุดคือ pane เพิ่งเกิดยังไม่มี db → สแกนครบ 500
  ซ้ำทุกรอบ → แก้ 3 ชั้นใน `gemini_helper.py`: cache db→workspace ถาวร (workspace ของ db ไม่เปลี่ยน)
  + miss re-probe เฉพาะเมื่อไฟล์ db เปลี่ยน · empty-scan cache ต่อ cwd (dir signature + TTL 5s
  เป็น backstop กัน blank chat ค้าง) · cold walk ครั้งแรกเป็น single-flight — thread ที่มาซ้อนได้
  "ยังไม่เจอ" กลับไปทันทีแทนที่จะแช่แข็ง GUI รอ lock หรือสแกนซ้ำแย่งดิสก์ + 3 เทส

### Security (CodeQL sweep — เคลียร์ alert เปิดค้างทั้ง 4)

- chmod `0o755` → `0o700` 3 จุด (`cli_shim.py` launcher, `venv_integrity.py` restore,
  test fixture) — ไฟล์พวกนี้อยู่ใน venv ส่วนตัวของ cockpit ไม่มีใครอื่นต้องอ่าน/รัน (alert #55/#56/#57)
- alert #54 (clear-text password ใน `_write_json_atomic`) dismiss เป็น false positive —
  ค่าที่ผ่าน writer คือ `password_hash` (PBKDF2-HMAC-SHA256 + salt, hash ก่อน save เสมอ)
  CodeQL taint จากชื่อ key เฉยๆ

### Deps

- dependabot: ruff 0.16.7→0.16.8 (#694) · github/codeql-action 4.38.0→4.38.1 (#693)

## [v2.1.30] - 2026-09-22

### Fixed (แก้ด่วน — prod วนไม่หยุด)

- **#699: Lead ชนโควตาแล้ว reroute วนทุก 5 วินาที paste `[system] Lead provider takeover` ซ้อนกันไม่จบ
  (regression จาก #691 ใน 2.1.28, prod unirecon 2026-09-22 วน 312+ รอบใน 25 นาที)** —
  `_reroute_pane_to_provider` เรียก `close()` โดยไม่มี `force` แต่ `close()` protect Lead → pane codex เดิม
  ยังอยู่ → `spawn` ตอบ "already running" ถูกนับว่าสำเร็จ → takeover brief ถูกส่งลง pane เดิม → tick ถัดไป
  เห็น banner เดิม → วนใหม่ (ไม่มี latch/เพดาน) และ brief ดึง tail ของจอที่มี brief เก่า → ซ้อนกัน
  → แก้ 5 จุด: Lead reroute ปิดด้วย `force=True` · latch `quota_reroute_pending` กัน watchdog เข้าซ้ำ
  ระหว่างรอ respawn · spawn ตอบ "already running" = reroute ไม่เกิด → `quota_reroute_respawn_noop`
  + give up (`respawn_noop`) ห้ามส่ง brief · เพดาน `MAX_REROUTE_ROUNDS=3` ต่อ task (`reroute_round_cap`)
  · `_strip_takeover_briefs` ตัด brief เก่าออกจาก tail ก่อนสร้างใบใหม่ + 5 เทส
- **#700: popup โควตาแสดงการ์ด "Codex · default · plus" ซ้ำ 2 ใบ** — `codex_usage_targets` (#692) ติดป้าย
  "default" ให้ทั้ง `~/.codex` และ `codex-home` ของ cockpit ซึ่งเป็นคนละโฟลเดอร์ที่ login บัญชีเดียวกัน
  → `~/.codex` ได้ป้าย `local (~/.codex)` เว้นแต่เป็น active home เอง + แถว codex ที่โควตาเหมือนกันทุกช่อง
  ถูกรวมเป็นการ์ดเดียว `default + local (~/.codex)` + 2 เทส

## [v2.1.29] - 2026-09-22

### Fixed (แก้)

- **#341 (เกิดซ้ำ) / #695 / #696: `venv/Scripts/python.exe` ของ cockpit ถูก pane เขียนทับเป็นไฟล์ข้อความ
  29 byte → `takkub done/send` ทุก pane ตายเงียบ "(no output)" + Windows เด้ง "Unsupported 16-Bit
  Application" + idle reminder วนไม่หยุด** — ต้นเหตุครั้งนี้: backend pane (codex) รัน
  `Set-Content -NoNewline 'graphify-out\.graphify_python' $py` แล้ว PowerShell bind `$py` เป็น -Path
  (วัดจริงด้วย `-WhatIf`: มี `-NoNewline` นำ positional → -Path/-Value สลับกัน) และ `$py` =
  `(Get-Command python).Source` ชี้ venv ของ cockpit เพราะ `venv/Scripts` ถูก prepend เข้า PATH ของทุก pane
  → แก้ 3 ชั้นแบบ default-deny (`venv_integrity.py` ใหม่ + threat model ใน docstring):
  1. **Prevention — PATH (#696):** pane ได้ `<DATA_HOME>/bin` ที่มีแค่ shim `takkub`/`takkub.cmd`
     (`cli_shim.py`, สร้าง/refresh ตอน spawn) แทน `venv/Scripts` — `python` บน PATH ไม่ใช่ของ cockpit อีก
     และ shim เช็คขนาด+PE/ELF/Mach-O header ของ interpreter ก่อนรัน ล้มดังๆ `[takkub] cockpit
     interpreter broken …` exit 1 (npm launcher guard เดิมถูก bypass เพราะ pane เรียก distlib `takkub.exe`
     ตรง) · dev checkout ใช้ `REPO_ROOT/bin` เดิม · เขียน shim dir ไม่ได้ → fallback เดิม + event
     `cli_shim_write_failed` · `takkub doctor` เพิ่ม finding `pane-bin`
  2. **Guard (#695):** `pane_guard` deny **ทุก role รวม Lead** — เขียน/redirect/ลบ/ย้าย/copy/Python
     inline write/Edit/Write เข้า venv ของ cockpit, base interpreter, `.venv` ของ dev checkout, shim dir
     (`instance_guard:cockpit_executable` — #633 ยกเว้น own home จึงไม่เคยจับเคสนี้) · `Set-Content/
     Add-Content/Out-File` ที่ positional เป็น `$var`/`$(…)`/`(…)` และ `> $(…)`/`cp x $(…)`/`tee $(…)` →
     `instance_guard:dynamic_write_target` พร้อม hint `-LiteralPath … -Value …` · log `pane_guard_denied`
     ระบุ role/command/target เหมือนเดิม
  3. **Self-heal (#696):** cockpit ที่รันอยู่ตรวจไฟล์ interpreter ทุก 30 วิ (`_maybe_check_venv_integrity`
     บน idle tick) → เจอเสีย = ย้ายไฟล์เสียเป็น `.clobbered-<ts>.bak` แล้ว copy คืนจาก base python
     (`pyvenv.cfg home`, Windows: `Lib/venv/scripts/nt/python.exe`; POSIX: symlink) → event
     `venv_python_clobbered/repaired/repair_failed` + แจ้ง Lead ทุกโปรเจคครั้งเดียว · ระหว่างซ่อมไม่ได้
     หยุด idle reminder (`idle_reminder_skipped reason=cli_interpreter_broken`) · `doctor` ใช้ตัวตรวจ
     เดียวกัน (ย้าย `_python_executable_problem` ไป `venv_integrity`)
  + 5 ไฟล์เทสใหม่ (`test_venv_integrity.py`, `test_venv_integrity_monitor.py`, `test_cli_shim.py`
  รัน shim จริงทั้ง cmd/bash, `test_instance_guard_cockpit_exec.py` รวม command ต้นเหตุตัวจริง)
- **#697: `takkub harvest` ปิด role ด้วย artifact ของ role อื่นเมื่อหลาย pane ใช้ project root เดียวกัน** —
  scan mtime ทั้ง root ตั้งแต่ pane spawn แยกเจ้าของไม่ได้ (backend ถูก mark done ด้วย screenshot/source
  ของ frontend 23 ไฟล์) → `harvest_info` รายงาน `other_active` + `attribution: unattributed` เมื่อมี role
  อื่น working บน root เดียวกัน · `--auto-confirm` บน unattributed ถูกปฏิเสธ (exit 4) เว้นแต่ใส่ `--note`
  หลักฐานของ role นั้นเอง (option ใหม่) หรือยืนยัน interactive · note ที่สังเคราะห์ใส่ path ของ artifact
  (ไม่ใช่แค่ตัวเลข) จึงผ่าน gate screenshot #433 ได้เมื่อมีภาพจริง · **gap ที่ยังเปิด:** harvest ยัง resolve
  git repo จาก project root ไม่ใช่ cwd/ไฟล์ของ assignment (`merge:N/A` เมื่อ root เป็น parent ของหลาย repo)
  + `test_harvest_attribution.py`
- **#698: "Lead ใช้ provider → Claude" ไม่มีผล Lead restart แล้วกลับมาเป็น codex** —
  `save_role_overrides` ทิ้งค่า `claude` ทุกครั้งในฐานะ "default โดยนัย" แต่ตั้งแต่ #338
  default จริงของ `provider_for` คือ pin ใน role-models (`aliases-projects.json`) — lead ที่
  ถูก pin เป็น codex ผ่าน model picker จึง fallback กลับไป codex ทุกครั้งที่เลือก Claude จากเมนู
  ตอนนี้ claude ถูกเก็บเป็น override จริงเมื่อ fallback ไม่ตรง (project scope → routing bucket,
  global scope → ถอด pin เก่าทิ้งพร้อม model/effort ของ CLI ที่ย้ายออก) + regression test 2 ชั้น

### Docs

- `docs/lead/role-and-workflow.md` ข้อ 6 Long-run mode: **backlog (#684) คือคิวงานถัดไป** — Lead ต้อง
  `takkub backlog list --status open` ก่อนถาม user ว่าทำอะไรต่อ (ก่อนหน้านี้ไม่มีเอกสาร Lead ฉบับไหน
  พูดถึง backlog เลย → ไม่มี Lead คนไหนหยิบใบ backlog มาทำ) · `cli-reference.md` เพิ่ม `takkub backlog …`
  ทุก verb + `harvest --note` · `anti-patterns.md` บันทึกบทเรียน #341/#695/#696/#697

## [v2.1.28] - 2026-09-21

### Fixed

- **#691:** Let an actively coordinating Lead enter the normal quota
  reroute/park flow even without a teammate-style assigned task. Cross-provider
  takeover now carries the previous Lead's live output, transcript location,
  and in-flight role roster so coordination can continue after respawn.
- **#692:** Poll and render every authenticated local Codex account as a
  separate usage card, while keeping the legacy provider-level cache intact.
  Gemini panes now label their unavailable per-session context explicitly
  instead of showing an ambiguous `tokens n/a` badge.

## [v2.1.27] - 2026-09-21

### Fixed

- **#689:** Deduplicate Codex historical usage independently of a transient
  account label, preventing one transcript from being counted for both
  `default` and the resolved account.
- **#690:** Give every non-Claude teammate the same project-memory and
  role-memory pointers as Claude teammates.

## [v2.1.26] - 2026-09-20

### Fixed (แก้ด่วน — prod crash)

- **#688: เปิด Settings แล้วกด Cancel เร็วๆ ทำ cockpit ดับทั้งโปรแกรม** — `SettingsWindow` เป็น
  `WA_DeleteOnClose` แต่ spawn `_ModelCatalogRefreshThread` แบบ parent กับตัว dialog เอง
  (`run()` shell ออกไปถาม provider CLI ใช้เวลาหลายวินาทีเมื่อ catalog หมดอายุ) — Cancel/Esc
  ระหว่างที่ thread ยังวิ่ง → `deleteLater` ทำลาย dialog พร้อม QThread ลูกที่ยังทำงาน →
  Qt6 qFatal "QThread: Destroyed while thread is still running" → fail-fast `0xc0000409`
  ใน Qt6Core.dll ดับทั้งโปรเซสแบบไร้ traceback (fail-fast ข้าม SEH — faulthandler/excepthook
  จับไม่ได้เลย) · อาการเป็นๆ หายๆ เพราะตอน catalog ยังสด `refresh_stale()` คืนทันที thread จบ
  ก่อนคนกด Cancel ทัน · CI ไม่เคยจับได้เพราะ conftest ตั้ง `TAKKUB_SKIP_MODEL_CATALOG_REFRESH`
  ทำให้ thread นี้ไม่เคยถูก start ใน suite · แก้: เลิก parent กับ dialog + keep-alive ใน
  module-level `_CATALOG_THREADS` (idiom เดียวกับ `_NPM_THREADS` ของ update_panel) —
  connection ไปยัง dialog ที่ถูกทำลายแล้ว Qt ตัดให้เอง · เทสกันถอยรันเป็น subprocess จริง
  (`TestCancelWhileCatalogThreadRuns688`) พิสูจน์แล้วว่าแดงบนโค้ดก่อนแก้/เขียวหลังแก้

## [v2.1.25] - 2026-09-20

### Fixed (แก้ — เจอจาก live test v2.1.24 บน dev)

- **backlog: read-after-write stale ในโปรเซสเดียวกัน** — `backlog block` แล้ว `backlog list --status blocked`
  ทันทีคืน 0 รายการ ทั้งที่ store บนดิสก์ถูกต้อง: fast-path ≤3s ของ `cached_read` (#658) เสิร์ฟ parse เก่า
  โดยไม่ stat และ contract ของมันระบุว่า in-process writer ต้องเรียก `invalidate()` เอง — `backlog._save`
  ไม่ได้เรียก (บทเรียนเดิม "facade cache = writer ต้อง invalidate" ซ้ำรอย) → เรียกแล้ว + เทสจำลองหน้าต่าง
  stale แบบ deterministic
- **backlog list: บรรทัดผี `[?] · ?` งอกท้ายผลลัพธ์** — `cli.main()` มี generic renderer ที่จับ payload
  ทุกตัวที่มี key `items` ไปพิมพ์ผ่าน printer ของ `takkub inbox` (แถม list ว่างพิมพ์ "(nothing pending —
  every report has been delivered)") — เปลี่ยน key เป็น `backlog_items` + เทสกันถอยห้ามใช้ key `items`

### Notes จาก live test (บันทึกเข้า backlog บน dev แล้ว — ของเดิมก่อน batch นี้ ไม่ใช่ regression)

- `takkub harvest` รัน `scan_artifacts` sync บน Qt main thread → repo ใหญ่ค้าง ~60s CLI timeout ทั้งระบบ
  (เห็น `main_thread_stall` ใน events.log) — backlog id f08162bc
- `takkub send` เติม prefix `[lead → role]` → PowerShell ใน shell pane ตีเป็น type literal ParserError
  ส่งคำสั่ง runnable เข้า shell pane ไม่ได้ — backlog id 9124dbac
- ยืนยันจากจอจริง: #686 preview สะอาด (Lead + shell pane) · #685 ack โชว์ scope+เหตุผล · guard
  `pane_poll_loop` ทำงาน · team-preset 'ทำเอง' บล็อก assign role อื่นตามดีไซน์

## [v2.1.24] - 2026-09-20

### Changed (เปลี่ยนพฤติกรรม)

- **#683 — pane ไม่ถูกถือค้างหลังงานจบอีกต่อไป (default flip)**: ตามที่เจ้าของสั่ง "ยังไงก็ได้ ต้องไม่เปิดค้างไว้
  ทุกทาง" — `TAKKUB_CLOSE_ON_DONE` เปลี่ยน default เป็นปิด (เดิม keep-alive 2.1.17 ถือ pane ค้าง 30 นาที
  กิน ~360MB โดยไม่ได้อุ่น prompt cache จริง เพราะ cache อยู่ฝั่ง API ไม่ใช่ในโปรเซส) การปิดถูกขับด้วย timer
  ของ pane เอง **ไม่ผูกกับการที่ Lead ได้รับรายงาน done** — จึงปิดครบแม้รายงานหลุดคิวส่ง (#678 เคสที่เจ้าของ
  เจอสด) · ค่า boot ที่ keep-alive เคยประหยัดถูกแทนด้วย **resume ด้วย session id**: `close()` แบบ done-driven
  (`preserve_resume=True`) เก็บ session uuid ไว้ข้าม pop + arm `_recent_exits` → assign ถัดไปของ role เดิม
  ภายใน `TAKKUB_RESUME_WINDOW_S` (default 5 นาที = prompt-cache TTL) rejoin conversation เดิมด้วย `--resume`
  แทน cold boot · การปิดแบบ manual/user, provider-switch, quota-reroute ยังได้ session ใหม่ (preserve_resume
  ไม่ตั้ง) · ตั้ง `TAKKUB_CLOSE_ON_DONE=0` เพื่อกลับไป keep-alive สำหรับเครื่องแรมเยอะ · pane ที่หมดรอบ
  auto-respawn (ship ใน 2.1.23) ยัง close ตามเดิม

### Added (เพิ่ม)

- **#684 — Project Backlog (popup กลางจอ)**: ที่เก็บงานที่ "เจอแล้วยังไม่ได้สั่งทำ" ข้ามเซสชัน แยกจาก Task
  Ledger (ledger = งานที่วิ่งอยู่ · backlog = ของที่ยังไม่ได้ทำ) เก็บที่ `runtime/backlog/<project>/backlog.json`
  · **ปุ่ม 📋 Tasks เปิด popup กลางจอ** (แทน dock เดิม ที่ย้ายไป Ctrl+Shift+T): การ์ดรายการทางซ้าย +
  รายละเอียดทางขวา + แถบชิปกรองตามสถานะ + แถบความคืบหน้า · **โหมดเลือกลำดับงาน**: ติ๊ก
  checkbox แล้วคลิกการ์ดเพื่อเรียงลำดับ (โชว์เลข ⟨1⟩⟨2⟩) → กด **ตกลง** ส่งรายการตามลำดับเข้า **Lead ให้
  ประเมิน+เลือก role เอง** (เจ้าของสั่งตรงๆ: ไม่มี role picker — "เดี๋ยว lead จัดการ รู้เองว่างานนี้จะสั่งใครทำ")
  Lead สั่งต่อด้วย `takkub backlog assign <id> --role <role>` ซึ่งผูกการ์ดกับ ledger ให้อัตโนมัติ · Lead ยังไม่เปิด
  → คิวไว้ส่งตอน Lead spawn ถัดไป · สถานะครบ: ยังไม่ทำ/กำลังทำ/รอยืนยัน/รอเจ้าของ/ติดอยู่/พักไว้/เสร็จ/ตั้งใจไม่ทำ · เมื่อ pane
  รายงาน done งานที่สั่งจากการ์ดเด้งเป็น "รอยืนยัน" อัตโนมัติ (ไม่ปิดเงียบ) · **CLI ครบ**: `takkub backlog
  add/list/show/done/block/defer/status/assign/import` — `import` ดูดตาราง markdown (คอลัมน์ไทย+อังกฤษ)
  จากรายงานตรวจเข้ามาทีเดียว ไม่ต้องพิมพ์ซ้ำ · เพิ่ม `Ctrl+Shift+B` เปิด popup จากคีย์บอร์ด

## [v2.1.23] - 2026-09-20

### Fixed (แก้)

- **#685 — `takkub assign` จัด scope ผิดจากคำที่บังเอิญอยู่ในเนื้อ task**: 3 เคสจริงพลาดทั้งสองทิศ —
  "เอาแค่ตัวกงล้อมาใช้" (ขอบเขตของสิ่งที่หยิบมา) ถูกอ่านเป็น `explicit_small` แล้วลดงานเขียนคอมโพเนนต์ใหม่
  400+ บรรทัดเป็น `tiny`; "ระวังเคส 2 บรรทัด (wedgeLines คืน 2 ค่า)" (บรรยายข้อมูล) ถูกอ่านเป็น `line_budget`;
  "ต้องล็อกอินสมาชิกก่อน" (บอกวิธีเข้าถึงหน้า) ถูกอ่านเป็น deep signal `auth` — ทั้งสามคำ trigger อยู่ใน
  ประโยคที่กำลังบรรยายอย่างอื่น ไม่ใช่ประโยคสั่งงาน แก้โดย (1) จำกัด `แค่`/`line_budget` ให้ต้องผูกกับ verb
  แก้ไข/budget ที่ชัดเจนแทนการจับคำลอยๆ (2) เพิ่มกลไก access-context (ต้อง…ก่อน / เข้าไปดู) ที่ทำให้ deep
  keyword ในประโยคบอกวิธีเข้าถึงไม่ escalate — คู่กับกลไก read-context เดิม (3) ทุก reason ของ tiny โชว์
  ตำแหน่งที่ trigger จับได้ ("พบที่: ...") ให้ตรวจย้อนได้ว่าเดาถูกหรือผิด — เทสกันถอย 6 เคส
  (`tests/test_task_scope.py::TestIncidentalWordMisscope685`)
- **#686 — บรรทัดพรีวิว pane ใน `takkub status` มีเศษ ANSI หลุด + ตัวอักษรต่อกันผิดลำดับ**: root cause คือ
  พรีวิวอ่านจาก raw transcript byte stream ที่ตัดที่ offset ใดก็ได้ (มักตัดกลาง escape sequence เหลือ
  `49h;3H` เป็นตัวอักษรโผล่มา) บวกกับ transcript writer ทิ้ง chunk ที่ซ้ำ (dedupe) ทำให้ ESC หายไปจาก
  chunk หนึ่งขณะที่หางของ sequence ไปโผล่ chunk ถัดไป แก้โดยให้ pane ที่ยังมีชีวิตอ่านพรีวิวจาก
  pyte-rendered screen (`pane.session.display_lines()`) แทน — เป็น terminal-emulated อยู่แล้ว หนึ่งบรรทัด
  ต่อหนึ่ง row จริง ไม่มี escape sequence หลงเหลือ; pane ที่ exited แล้ว (ไม่มี live screen ให้อ่าน) ยัง fallback
  ไปอ่าน transcript file เหมือนเดิม แต่ตัดบรรทัดแรกที่โดน capped-read ตัดกลางทางทิ้งก่อนเสมอ — เทสกันถอย 2 เคส
  (`tests/test_orchestrator_stall.py`)
- **#687 — memory ของ Lead ถูกกั๊กใน `claude-config` (provider claude เท่านั้น) สลับ provider แล้วความจำหาย
  เงียบๆ**: เพิ่มโมดูลกลาง `project_memory.py` — home ใหม่ provider-neutral ที่
  `runtime/memory/<project>/` แชร์ร่วมกันทุก provider พร้อม two-way newest-wins sync (ไม่ลบไฟล์ ตาม
  invariant #504) กับ claude's native `<CLAUDE_CONFIG_DIR>/projects/<dir>/memory/` — sync รันตอน resolve
  ทุกครั้ง ครั้งแรกที่รันคือการ migrate ของเดิมไปในตัว ไม่ต้องมี migration step แยก · Lead ที่ไม่ใช่ claude
  (codex/gemini-agy/opencode/kimi/cursor) ได้รับ block ความจำนี้แทรกเข้า AGENTS.md ที่ spawn — ชี้ไปที่
  index กลาง พร้อมสอนวิธีจดบทเรียนใหม่เป็นไฟล์ตรงๆ (provider พวกนี้ไม่มี auto-memory ของตัวเอง) · เพิ่ม
  `ProviderSpec.supports_auto_memory` เข้า capability-gap warning ที่มีอยู่แล้ว (Settings Roles page) —
  สลับ Lead ไปยัง provider ที่ไม่มี auto-memory ตอนนี้เห็นคำเตือนแทนความเงียบ — เทสใหม่
  `tests/test_project_memory_central.py`
- **#683 (บางส่วน) — pane ที่หมดรอบ auto-respawn (`AUTO_RESPAWN_MAX`) ค้างเป็น zombie ถาวร**: session ตายแล้ว
  ไม่ respawn ต่อ แต่ไม่เคยถูกถอดออกจาก layout/`takkub status` เลย — แก้ให้ `close()` เมื่อหมดรอบ (pipeline/
  auto-chain ยังจัดการเหมือนเดิม ไม่ยิงซ้ำ) เทสกันถอย `tests/test_lifecycle_recovery.py`. ส่วนที่เหลือของ
  #683 (เปลี่ยน default ให้ปิด pane ทุกเส้นทางหลัง done + resume ด้วย session id) เป็นการเปลี่ยนพฤติกรรม
  default ที่กระทบเทส/ฟีเจอร์ pane-reuse (2.1.17) เป็นวงกว้าง และเจ้าของ issue เองเตือนว่าเสี่ยง "พาระบบพัง"
  ถ้าทำไม่รอบคอบ — ต้องแยกรอบทำพร้อม live-verify บน dev ก่อน ไม่รวมในรอบนี้
- **#684 ยังไม่เริ่ม (UI ใหม่ ต้อง live-verify)** — เจ้าของปรับสเปคระหว่างคุย: ปุ่ม Tasks เปิด popup กลางจอ
  การ์ดรายการทางซ้าย + รายละเอียดทางขวา + โหมดคลิกเลือกลำดับงานที่จะทำ + ปุ่มตกลงยิง assign ตามลำดับที่เลือก —
  บันทึกสเปคไว้แล้ว รอรอบทำ UI ที่ตรวจภาพจริงได้

## [v2.1.22] - 2026-09-19

### Fixed (แก้)

- **#677 — pane ตายเงียบกลางงาน หายจาก `takkub status` ไม่มีสัญญาณถึง Lead**: หลักฐานจาก events.log ของ prod —
  ไม่ใช่ pane ตายเอง แต่ **cockpit ฆ่าเอง**: `done_pane_ttl_closed idle_s=1803` นับ TTL จาก done ฉบับเก่า (10:10)
  ทั้งที่ Lead `takkub send` งานใหม่ให้ 2 ใบ (10:18, 10:28) และ pane กำลังทำงานอยู่จริง → โดนปิดกลางงานตอน 10:40
  · แก้ 3 ชั้น: (1) `send()` เข้า done-kept pane = งานใหม่ → flip state กลับ `working` + ล้าง `done_kept_since`
  (event `done_pane_reactivated_by_send`) (2) `_reap_done_panes` นับ TTL จากสัญญาณชีวิตล่าสุด
  (`last_send_ts` / `last_content_change_ts`) ไม่ใช่จาก done เดิม (3) pane ที่เพิ่งปิด/exit เหลือแถว tombstone
  `closed (HH:MM)` ใน status 30 นาที ไม่หายเงียบเหมือนไม่เคยมี · (`takkub wait` คืน "gone"/terminal เมื่อ pane
  ตายอยู่แล้ว — #249/#524; crash แจ้ง Lead อยู่แล้ว #397)
- **#678 — done report เขียนไฟล์สำเร็จแต่ไม่ถึง Lead, inbox บอก "0 pending"**: root cause พิสูจน์จาก log —
  `done_notice_deduped` ×18: notice_id คำนวณจาก (project, role, task_id, generation) เท่านั้น — งานที่ส่งต่อผ่าน
  `send` ไม่มี task_id ใหม่ → fallback ไป id เก่า/`pane-<id>` + generation เดิม → รายงานใหม่ 3 ฉบับ (12:43/12:52/13:12)
  hash ชนกันแล้วโดน deduper กินเงียบ · แก้: `make_notice_id` รับ **content fingerprint** (ชื่อไฟล์ decision note
  ซึ่ง unique ต่อ done — replay ของจริงยัง dedupe ได้, รายงานใหม่ไม่โดนกิน) · `takkub inbox` เพิ่มคิว `missing`:
  role ที่ done-unread เกิน 2 นาทีแต่ไม่อยู่ในคิวส่งใดๆ = delivery หลุด บอกตรงๆ พร้อม path รายงาน ไม่โกหกว่า 0 pending
- **#680 — `takkub status` เชื่อไม่ได้**: (1) ขึ้น done ทั้งที่ทำงานอยู่ = ปัญหาเดียวกับ #677 (send ไม่ flip state) —
  แก้แล้วข้างบน (2) `last progress: unknown (unknown)` ตลอด — `last_progress_ts` เคยคำนวณเฉพาะ pane state
  `working` → ตอนนี้คำนวณทุก pane (stall detection ยังจำกัดที่ working เหมือนเดิม) (3) แยก **`done (unread — รายงาน
  ยังไม่ถึง Lead pane)`** กับ done ธรรมดา: done() ตั้ง marker, pump ล้างตอนข้อความถูกเขียนเข้า pane Lead จริง
  (`_mark_done_notices_delivered` อ่านทุก `[role done]`/`[role FAILED]` ใน digest รวม) (4) pane ที่หาย = tombstone (#677)
- **#681 — assign เดา scope ผิดเพราะคำว่า 'แค่' ในประโยคปฏิเสธ**: "ทดสอบเฉพาะ... **ไม่ใช่แค่**..." เคยทำงานระบบ
  สำรองข้อมูลถูกจัด tiny · `explicit_small` เพิ่ม negation lookbehind (ไม่ใช่แค่/ไม่ได้แค่/ไม่แค่/มากกว่าแค่/ห้ามแค่)
  · ส่วน `--scope tiny|normal|deep` ระบุเองชนะ auto และ read-only intent ถ่วงน้ำหนัก ship แล้วตั้งแต่ 2.1.20/2.1.21
  (prod ที่รายงานใบนี้ยัง 2.1.18)
- **#682 — assign ขึ้นคำเตือน "task สั่งให้ pane commit เอง" ทุกครั้ง 100%**: `_SELF_COMMIT_TASK_RE` match
  boilerplate "**ห้าม** commit เอง"/"อย่า commit เอง"/"Lead commit เอง" โดยไม่ดูบริบท (คำเตือนที่ขึ้นเสมอ = ไม่มีใครอ่าน)
  · ตอนนี้ดู 24 ตัวอักษรก่อน match ในบรรทัดเดียวกัน เจอ negation/ประธานเป็น Lead = ข้าม, เตือนเฉพาะคำสั่งจริง
- **#674 — `report relink` เป็น no-op เงียบแต่รายงาน ok เมื่อ Remote ปิด**: relink ที่ออกลิงก์ได้ 0 ฉบับทั้งที่มี
  report ค้าง → `ok: False` + บอกจำนวนที่รอ + วิธีแก้ (เปิด Remote ก่อนแล้วรันซ้ำ) · notice ตอนปิด Remote เลิกสั่งให้รัน
  relink ทันที (รันตอนนั้นไม่มีทางได้ลิงก์) — บอกลำดับที่ถูก: เปิด Remote ก่อน ค่อย relink
- **#673 — watchdog เตือน Lead "provider ค้าง/ล่มเงียบ ไม่ใช่แค่ idle ปกติ" ทั้งที่แค่รอ user ตอบ** (#588 กลับมา): ข้อยกเว้น
  #588 เทียบ turn-end stamp กับ **PTY output ล่าสุด** — แต่จอ repaint ก็นับเป็น output (user เลื่อนอ่าน pane จนขึ้น
  "jump to bottom", สลับ tab, statusline tick) ข้อยกเว้นเลยหลุดหลัง turn จบไปนานแล้ว · หลักฐานจริงบน dev 2026-09-18:
  turn จบ 1900 วิก่อน, "output" ล่าสุด 1225 วิก่อน ไม่มีอะไรคั่นนอกจากการเลื่อนจอ · ตอนนี้ก่อน page จะดู transcript:
  ถ้า**ไม่ถูกเขียนเพิ่มตั้งแต่ turn จบ** (+slack 30 วิ) = ไม่เคยเริ่ม turn ใหม่ = idle รอ input → log เงียบ
  `watchdog_idle_after_turn_end` ไม่ page (repaint เขียน transcript ไม่ได้ จึงหลอกไม่ได้) · transcript ขยับหลัง turn จบ
  แล้วเงียบ = ทรงค้างจริง ยัง page เหมือนเดิม · footer ที่มีแต่เส้นกรอบ/ว่าง เปลี่ยนคำเป็น "ตรวจไม่ได้ ≠ ค้าง" แทน
  "อาจค้างจริง" · เทส 3 ตัวใน `test_stale_marker_detector.py`

### Added (เพิ่ม)

- **#675 — lightbox ใน `report build --type customer`**: template มี lightbox ครบอยู่แล้ว (ซูมนิ้ว/ปิด Esc/กดที่ว่าง)
  แต่ JS bind เฉพาะ `figure button` ซึ่ง content ที่ pane เขียนไม่มี → เพิ่ม delegation: **ทุกรูปใน `<figure>` กดขยาย
  เต็มจอได้** โดยไม่ต้องแก้ content · fallback template ได้ lightbox ขั้นต่ำด้วย · cursor zoom-in บอกว่ากดได้
- **#676 — report builder ทำคู่มือลูกค้าครบจบในตัว**: `{{figure:name|คำบรรยาย}}` (figcaption จริง),
  `{{imgpair:desk|mobile|คำบรรยาย}}` (ภาพคู่คอม/มือถือ ป้ายกำกับ + เรียงแนวตั้งบนจอแคบ), `--max-width <px>`
  (เดิม hardcode 1440), เตือนดังๆ เมื่อไฟล์เกิน `--max-bytes` (default 4MB — ห้ามตัดหัวข้อทิ้งเงียบๆ),
  lint เพิ่ม warn-tier 3 กลุ่มที่หลุดจริง (การันตีเวลา / อ้าง "อัตโนมัติ" / อีเมล-บัญชีทดสอบ-host:port ภายใน — warn
  ไม่ block) + ทุกผล lint ประกาศชัด "ตรวจเฉพาะข้อความ ไม่เห็นเนื้อหาในภาพ" · ภาพหาย = ValueError ปกติ
  (เดิม `sys.exit(1)` ทะลุ error handler ของ cli) · เทสชุดแรกของ report_builder ใน `test_issue_batch_673_682.py`
- **#679 — `takkub issue new --body-file <path|->`**: ส่ง body ผ่านไฟล์/stdin เลี่ยง shell ตีความ backtick
  (สัญญาเดียวกับ `assign --task-file`/`send --from-file` #491 ที่มีอยู่แล้วแต่ไม่มีใครรู้ — เพิ่มลง
  `docs/lead/cli-reference.md` เป็นกฎ: ข้อความมี backtick ต้องใช้ file/stdin เสมอ)

## [v2.1.21] - 2026-09-18

### Fixed (แก้)

- **#672 — done digest เตือน `⚠️ ไฟล์ที่แตะ:0` กับงาน investigate-only ที่สั่งห้ามแก้โค้ด** (#651/#470/#601 ต่อเนื่อง):
  การกดคำเตือนเดิมดูแค่ ops side-effect (#470) ไม่เคยดูเจตนาของ task เลย — งานตรวจที่ไม่ start อะไรนอก repo จึงโดนเตือน
  ปลอมทุกใบ · เพิ่ม `detect_investigate_task`: อ่าน**เนื้อ assignment จริง** (`PaneState.last_assigned_task` — fallback
  ไป done note) หา marker ห้ามเขียน (read-only / ห้ามแก้โค้ด / ห้ามลงมือแก้ / อ่านอย่างเดียว ฯลฯ นับทุกที่ในข้อความ) และ
  คำบอกประเภทงาน (INVESTIGATE / audit / review — นับเฉพาะบรรทัดแรก กัน "แก้ตาม review" ในงาน implementation ไป
  ปิด alarm #278) · เจอแล้ว `ไฟล์ที่แตะ: 0` วาดเป็น "(งานตรวจสอบ/read-only — 0 คือผลลัพธ์ที่ถูกต้อง)" · เจตนาชนะ
  side-effect guess (เช็คก่อน ops branch) · งาน implementation ที่แตะ 0 ไฟล์ยังเตือนดังเหมือนเดิม

## [v2.1.20] - 2026-09-18

### Fixed (แก้)

- **#671 — pane viewport วาดเป็น 'empty slot' ทั้งที่ pane ยังอยู่และ buffer มีเนื้อหา** (regression จาก pane-reuse
  2.1.17): `AgentPane.set_state` สลับ body ไป placeholder ทุก state ที่ไม่ใช่ active/working — รวม `done` ด้วย ซึ่งสมัย
  pane ปิดใน 2.5 วิไม่มีใครทันเห็น แต่โหมด reuse เก็บ pane ไว้ทั้ง TTL ทำให้ done pane โชว์ "empty slot" ค้างทั้งที่
  CLI เห็น buffer จริง (user แยกไม่ออกว่า pane ตายหรือ UI ไม่วาด) · ตอนนี้ `done` ที่ session ยังอยู่วาด terminal ต่อ
  (export/zoom ใช้ได้ ปุ่ม spawn ซ่อน) · placeholder เหลือเฉพาะช่องที่ไม่มี session จริง (ยังไม่เคย spawn / ปิดแล้ว /
  crash) · เทส `test_agent_pane_done_viewport.py`
- **#670 — auto scope จัด deep เพราะเจอ keyword คำเดียว ทับ signal read-only/งานเล็กทั้งหมด** (#650/#602 กลับมาบน
  2.1.19): `task_scope.classify` ถ่วงน้ำหนักแทนให้ deep ชนะเดี่ยวๆ — (1) งานที่ประกาศ read-only/ห้ามแก้โค้ด ชัดๆ
  ไม่ escalate เป็น deep จาก keyword (คำว่า schema เป็นสิ่งที่จะไปอ่าน ไม่ใช่แก้) → normal · (2) แยกบริบทอ่าน/เขียน
  ด้วยกริยารอบ keyword (query/ดู/อ่าน vs แก้/migrate/drop) — deep keyword ในบริบทอ่าน + มี signal งานเล็กแข่ง → normal
  · (3) ทิศกลับกัน: งานตรวจ read-only ไม่จัด tiny จากคำ 'แค่' โดดๆ (เคส prod audit 12 นาทีโดนจัด tiny) → normal ·
  (4) reason บอก signal ที่แข่งกันทุกตัว ไม่ใช่บอกแค่ตัวชนะ · ข้อห้ามเฉพาะจุด ("ห้ามแก้ไฟล์ config", "ห้าม commit เอง")
  ไม่นับเป็น read-only — งานเขียนโค้ดจริงยังจัด deep ตามเดิม
- **#669 — pane ลืม `takkub done` → ledger ค้าง working + `takkub wait` รอเก้อ (detection มีแล้วแต่ไม่มี auto-recovery)**:
  reminder เดิมโดน 2 อย่างกดจนไม่เคยยิงในเคสจริง — content-hash "progress" ที่ footer repaint ทำให้สดตลอด + 3 รอบแรก
  เป็น UI notice ที่ไม่ถึง pane/Lead · ตอนนี้ใช้นาฬิกา classification ของ #661 (`ready_since_ts` = ready prompt ต่อเนื่อง
  ไม่มี background work) เป็น fast path: idle-at-prompt ครบ `TAKKUB_IDLE_AT_PROMPT_NUDGE_S` (default 60s) → เตือน pane
  ทาง PTY ทันที (ข้าม progress gate) · retry ตาม cooldown สูงสุด `TAKKUB_IDLE_AT_PROMPT_PTY_NUDGES` (default 2) ·
  เงียบครบ → notice `[idle-at-prompt] <role>` เข้า Lead ครั้งเดียว ซึ่ง **ปลุก `takkub wait`** ที่ block รอ role นั้นอยู่
  (ผ่าน `_pending_system_notice_for_watched`) แทนที่จะนั่งรอจน timeout · `wait` ที่ยัง pending รายงาน "น่าจะลืม takkub
  done" แทน "ยังทำงานอยู่" เมื่อ display_state เป็น idle-at-prompt · event: `idle_at_prompt_lead_escalation`

## [v2.1.19] - 2026-09-18

### Fixed (แก้)

- **จอดำหลัง done ทั้งที่ pane ยังอยู่ (พิสูจน์บน prod 2.1.18)** — auto clear-view ตัวเก่า (ล้างจอ 5 วิหลัง done + ส่ง Ctrl+L
  เข้า pane) ถูกออกแบบสมัย pane ปิดตามใน 2.5 วิ พอ 2.1.17 เก็บ pane ไว้ reuse เลยเหลือจอดำค้างดูเหมือนตาย และ Ctrl+L ล้าง
  footer จน watchdog มองไม่เห็น prompt (event จริง 13:14:25 `ready_marker_possibly_stale footer:""` unirecon/backend) ·
  โหมด reuse (default) เลิก clear — transcript อ่านย้อนได้ตลอดช่วงเก็บ · `TAKKUB_CLOSE_ON_DONE=1` ยัง clear แบบเดิม ·
  `_reap_done_panes` ปิด pane เก็บไว้ที่ session ตายจริงทันที ไม่รอครบ TTL (tab ผี)
- **#665 — UI ค้างชุด 3 (spawn path)**: `_extract_plugin_skills` memoize ต่อ plugin dir TTL 300s (เดิมเดิน stat ทั้ง tree
  ทุก spawn — 1.8s บน main thread) · `describe_mcp_handshake` อ่าน config ผ่าน `cached_read` (เดิม read_text ดิบ 891ms) ·
  ก้อน Qt exec loop ที่เหลือรอวัดบน 2.1.19 ด้วย `takkub ma` (จุด Python แก้หมดแล้ว)
- **#666 — ลด prefix ตอน boot**: วัดจริงจาก JSONL 5,739 sessions: first-turn prefix p50 **50,306 tok/boot** (min 30.1k
  max 87.6k) · pane ที่ curated config ไม่มี skill และไม่มี --plugin-dir → ตัด `Skill` ออกจาก `--tools` (−6,819 tok/turn วัดแล้ว
  2026-09-12; event `spawn_skill_tool_dropped`) · คู่กับ pane-reuse (2.1.17 ตัด ~24 boot/วัน ≈ 1.2M tok/วัน ที่ p50 จริง)
- **#667 — ledger close + คิวหาย (ต่อจาก #664 ข้อ 4-5)**: `takkub task close --role X` เช็คจาก pane ที่ busy จริง
  (`_busy_roles` = live ลบ idle-at-prompt/done) — pane ว่างที่ยัง live ปิด row ได้แล้ว ไม่ต้องฆ่า pane · `close` ที่ทิ้งคิว
  เขียนข้อความครบทุกใบลง `runtime/tasks/<project>/dropped-<role>-<ts>.md` แล้วบอก path ใน notice (เดิมใบ 2+ หายถาวร)
- **#668 — cursor เหลืองเด้งขึ้นลงใน codex pane ตอน idle**: cursor คือของ xterm ตาม escape ของ codex TUI ที่ repark
  cursor ทุก repaint ของ status bar (สี #facc15 คือ theme cockpit เอง) · ตั้ง `cursorInactiveStyle: 'none'` — pane ที่ไม่ได้
  focus ไม่วาด cursor เลย โฟกัสเมื่อไหร่ค่อยกลับมา

## [v2.1.18] - 2026-09-18

### Fixed (แก้)

- **#658 (ชุดที่ 2) — UI ค้าง: prod 2.1.15 (3 pane) วัดจริง 09:45-12:15 stall 378 ครั้ง สูงสุด 14 วิ · dev ที่รันชุดแรก 10 ครั้ง ≤1.2 วิ**
  ไล่จาก stack ของจริง 3 ก้อนที่เหลือ: (1) **psutil scan process ลูก** (`_live_non_scaffolding_child_procs` → `children(recursive)` +
  `status/name/cmdline/parent` ต่อตัว = เดิน process snapshot ของ Windows ×101 stall 0.9-3 วิ) — watchdog หลายทางถามต้นไม้เดียวกันทุก
  tick 5 วิ · ตอนนี้ cache ต่อ pid 6 วิ ครั้งแรกสแกน inline ครั้งถัดไป serve จาก cache แล้ว refresh บน `bg_pool` (thread pool
  ส่วนกลางใหม่) · จุด close/done ที่ต้องรู้ของสดใช้ `sync=True` (2) **อ่านไฟล์ config ซ้ำบน main thread** (`routing.json`,
  `role-models` projects bucket, `user-profiles.json` — ×80 stall แม้ `cached_read` มี stat-cache แล้ว เพราะบนดิสก์ที่ AV/OneDrive ค้าง
  ตัว `stat` เองก็บล็อก ~1 วิ) — `cached_read` เพิ่ม `_STAT_TTL_S` 3 วิ: ไฟล์ที่ stat ล่าสุดไม่ใช่ "เพิ่งเขียน" ไม่แตะ filesystem เลยใน 3 วิ ·
  writer ในโปรเซส (`v2_target.write_data`, `provider_config._write_routing`, `user_profile._atomic_write`) เรียก `invalidate()` เห็นทันที ·
  `read_data` เลิก `exists()` ซ้อน (stat ที่สอง) · `_load_registry` เข้า cache (3) **`threading.Thread.start()` บน Qt thread**
  (`agent_pane._refresh_token_meter` ×9 ~1 วิ — start() รอ thread ใหม่ตื่นภายใต้ GIL convoy) → `bg_pool.submit` · ที่ยังเหลือและแก้จาก
  Python ไม่ได้: stall ที่ main stack จบใน Qt exec loop เอง (82 บน prod = QtWebEngine/compositor) · เกณฑ์ผ่านวัดบน dev หลัง restart ด้วย
  `takkub ma --since-hours 24`
- **#659 — หลักฐานชั้น PTY:** harness ของจริง (ConPTY + cmd.exe, 25 คีย์) คีย์เดี่ยวถึง `display_lines()` p50 0ms สูงสุด 16ms ไม่มี timeout
  → reader tail-flush (`_flush_timer`, 2.1.16) ใช้ได้ ส่วน xterm/webview (`_arm_flush` + `termPoke`) ต้องยืนยันด้วยตาบน codex pane

## [v2.1.17] - 2026-09-18

### Changed (เปลี่ยน)

- **pane ไม่ปิดเองหลัง `takkub done` แล้ว — งานถัดไปของ role เดิมส่งเข้า session เดิม ไม่ boot ใหม่**
  วัดจาก prod 2026-09-18: teammate spawn 24 ครั้ง/วัน ทุกครั้ง `resumed: false` และ close/spawn เท่ากัน 1:1 —
  `done()` ปิด pane เองหลัง 2.5 วิ (`orchestrator.py` `_close_if_same_session`) แล้ว assign ถัดไป boot ใหม่จ่าย prefix
  ~35k token (Claude Code base 22.9k + skill catalog 6.8k + CLAUDE.md/role/task) ≈ 0.8M token/วันแค่ค่าเปิด ทั้งที่ทาง
  reuse (`spawn()` short-circuit "already running" → `_send_when_ready`) มีอยู่แล้วแต่ไม่เคยได้ใช้ · ตอนนี้ pane อยู่ในสถานะ
  done รอ `DONE_PANE_TTL_S` (`TAKKUB_DONE_PANE_TTL_S` default 1800) แล้ว watchdog tick ปิดให้ (`done_pane_ttl_closed`) ·
  `TAKKUB_CLOSE_ON_DONE=1` = พฤติกรรมเดิม · slot governor/worktree ถูกคืน/finalize ใน done() อยู่แล้วจึงไม่ค้าง cap ·
  **worktree ต่อ assign**: pane ว่างที่ยังอยู่ใน worktree เก่า → ปิดแล้วเปิดใหม่ที่ cwd ใหม่ให้เอง (`assign_cwd_switch_idle`
  รูปเดียวกับ #603 provider switch) แทนที่จะ paste เข้า checkout ผิด (#162) · pane ที่ยัง busy อยู่ cwd อื่น = ปฏิเสธพร้อมบอก
  (`assign_cwd_switch_refused_busy`) · `_worktree_bare_role_collision` ไม่นับ pane ว่างเป็นชน
- **provider substitute เป็น "วงแหวน" ไม่มีตัวหลัก** — เดิม `_REROUTE_PRIORITY = (claude, …)` เดินจากหัวลิสต์ทุกครั้ง
  claude จึงเป็น fallback สากล (assign ตอน provider ติดโควตา/ปิด, reroute กลางงาน #514, ข้อความ "[system] X DISABLED.
  Claude will substitute") · ตอนนี้ `provider_config.PROVIDER_RING` + `pick_substitute_provider(exclude, after=)` เดินจาก
  "ตัวถัดจากตัวที่ติด/ล้ม" วนรอบ ข้ามตัวที่ปิด/ไม่ได้ติดตั้ง/ยังติดโควตา — เครื่องไม่มี claude ก็วน codex→gemini→… ได้เอง ·
  ทุกจุดเรียก (`effective_provider_for`, `provider_quota_skip_info`, `provider_unavailable_substitution_info`,
  `_pick_reroute_provider`, system notice ตอน toggle provider, Settings badge) ใช้ ring เดียวกัน · role ที่ชื่อเป็น CLI
  (codex/gemini/opencode/kimi/cursor) ยังไม่สลับตามเดิม
- **spawn ล้ม → กระโดดไป provider ถัดไป 1 hop** (`_spawn_failure_provider_hop`): เดิม `spawn_native_failed` แค่รายงานล้ม
  ตอนนี้ assign ทั้งใบรันใหม่บน provider ถัดไปในวง (task file/ledger/delivery ทำใหม่ครบ) + แจ้ง Lead (`spawn-provider-hop`)
  hop ครั้งเดียวต่อ assign (`PaneState.spawn_provider_hops`) ล้มซ้ำ = ดังเหมือนเดิม · Lead ไม่ hop

### Fixed (แก้)

- **#664 — assign บอก queued แต่งานไม่เคยถึง pane แล้วถูกทิ้งตอนปิด** ต้นเหตุ: busy-guard ใน `_assign_dispatch` ตัดสินจาก
  `last_assigned_task` (done() ไม่เคยเคลียร์) + `pane.state == "working"` (ไม่มีใคร demote) → pane ที่จบด้วย `progress`
  หรือตายกลาง response อ่านเป็น busy ตลอด งานใหม่เข้าคิว `_pending_assignments` ซึ่งระบายได้แค่ใน done()/close() เท่านั้น ·
  แก้ 3 ชั้น: (1) busy-guard ปล่อยผ่านเมื่อ pane นั่งที่ ready prompt จริง (`_pane_idle_at_prompt` = classification #661)
  → งานใหม่ paste เข้า pane เลย (2) watchdog tick ระบายคิวเองเมื่อ pane ว่างที่ prompt ≥ `TAKKUB_QUEUE_DRAIN_IDLE_S` (10s)
  (`queued_assignment_idle_drain`, ลองซ้ำทุก 60s) (3) ตอนเข้าคิวจริง (pane busy) แจ้ง Lead ทันที
  (`assign_queued_behind_busy_pane` / kind `queued-assignment`) พร้อมวิธีแทนที่ ไม่ใช่เงียบจน close · ยังไม่ทำ: ข้อ 4-5
  ในใบ (`task close` บน pane live, ถามก่อนทิ้งคิวตอน close)

## [v2.1.16] - 2026-09-18

### Fixed (แก้)

- **#660 — มือถือตอบ AskUserQuestion แบบ multiSelect ได้แล้ว + picker ที่มาหลังข้อความในรอบ poll เดียวกันไม่หายอีก + ถอนปุ่ม quick-reply**
  เคสจริง 2026-09-18: Lead ถาม 4 ข้อแบบเลือกได้หลายข้อ มือถือไม่มีตัวเลือกให้กด (ไม่มีแม้ banner)
  · (1) `notify.py` เดิม push `blocked_on_picker` เฉพาะเมื่อไม่มีข้อความใน batch — Lead ที่พูดก่อนแล้วค่อยเปิด picker
  ในเทิร์นเดียวเลยโดนกลืน ตอนนี้ push เมื่อ picker เป็นสถานะล่าสุดของ batch
  · (2) พิสูจน์คีย์ของ multiSelect ด้วย PTY จริง (Claude Code 2.1.268, 5 รอบ): เลข = toggle, ลูกศรขวา = ไป tab ถัดไป/หน้า Review,
  Enter = ยืนยัน — `api._build_picker_key_sequence` คืน list คีย์ทีละตัว รองรับ multiSelect (≥1 ข้อ ห้ามซ้ำ)
  · (3) ส่งคีย์รวดเดียวใน write เดียว **คีย์หายสลับตัว** (พิสูจน์แล้ว) — `Orchestrator.answer_picker` ส่งทีละคีย์ห่าง 100ms
  บน QTimer chain (ครอบ path multi-question เดิมด้วย) หยุดเองถ้า session ตาย
  · `app.js` ชิป multiSelect กด toggle ได้ มีป้าย "(เลือกได้หลายข้อ)" · **ถอนแถว quick-reply** ("ok ลุยเลย"/เดาเลขข้อ)
  ทั้ง handler/markup/CSS — ไม่เคยถูกใช้และบังอาการ picker หาย · `sw.js` v43
  · รายละเอียด `docs/audit/2026-08-20-remote-askuserquestion.md` (addendum 2026-09-18)
- **#661 — `takkub status` บอก working ทั้งที่ pane ตายแล้ว** เคสจริง 2026-09-18: claude pane ขึ้น
  "API Error: Connection lost mid-response" กลับไปนั่ง `>` ว่าง 7 นาที แต่ status ยังบอก working · last progress 3s ago —
  เพราะ "last progress" มาจาก hash ของจอ ซึ่ง Claude Code วาด hint bar ใหม่เรื่อยๆ ตอน idle · เพิ่มนาฬิกา
  `PaneState.ready_since_ts` (นับตั้งแต่ tick แรกที่จอเป็น ready prompt + ไม่มี background work ต่อเนื่อง — repaint
  ไม่รีเซ็ตเพราะเป็น classification ไม่ใช่ hash) · `_derive_display_state` เพิ่ม tier `idle-at-prompt` เมื่อ working
  แต่นั่ง prompt ≥ `TAKKUB_IDLE_AT_PROMPT_S` (default 120s; waiting-lead ยังชนะ) · status พิมพ์คำเตือนใต้บรรทัด
  · ทุก provider (ใช้ ready marker ของ ProviderSpec) · ยังไม่ทำ: auto-resume งานเดิมหลัง connection error (ข้อ 4 ในใบ)
- **#662 — TAKKUB_MAX_BROWSER_GLOBAL / HEAVY_PER_PROJECT / HEAVY_GLOBAL มีผลทันทีไม่ต้อง restart** เดิม
  `GovernorLimits.from_environment()` อ่านครั้งเดียวตอน boot แล้ว cache ใน `ResourceGovernor.limits` — เจ้าของสั่ง "ขอ browser 5"
  ระหว่างงานเดิน ค่าเงียบหายทั้งวัน · ตอนนี้ `_denial_reason` (ทุก admit decision) และ `snapshot()["resource_limits"]` อ่านผ่าน
  `_live_limits()` ที่ทาบ env 3 ตัวนี้ทับทุกครั้ง (ค่าพิมพ์ผิด fallback เหมือน boot) และ bump `_capacity_epoch` เมื่อเพดานเปลี่ยน
  เพื่อให้คิวที่ backoff อยู่ลองใหม่ทันที · CPU/RAM threshold ยังเป็น boot-time (ป้อน hysteresis latch) · เทส env 2 ตัว (เดิมไม่มีเลย)
- **#663 — provider ติดโควตาถูก re-probe ทุก 20 นาที ไม่รอครบ "resets in Xh" ของ banner** เคสจริง 2026-09-17: codex กลับมาใช้ได้กลางวัน
  แต่ cockpit substitute เป็น claude ทั้งวันเพราะมีแค่ QTimer เดียวยิงตอนครบเวลา · เพิ่ม `_maybe_reprobe_quota_stalls` บน idle tick 5s
  (probe = `fetch_provider_usage` ใน thread เบื้องหลัง ไม่ใช่ model turn) → `quota_reprobe_verdict` clear/extend/keep →
  signal `quotaReprobed` กลับ Qt thread → ปลด stall + แจ้ง Lead ผ่าน `_clear_provider_quota_stall` (tail เดียวกับ timer เดิม) ·
  provider ที่ probe ไม่ได้ (error/unsupported) ไม่มีวันปลดเอง · ทำงานหลัง restart cockpit ด้วย (timer เดิมหายไปกับ process) ·
  CLI ใหม่ `takkub provider probe <name>` ปลดสถานะเองได้ทันที (pure-local อ่าน/เขียน provider-quota.json) · เทส 7 ตัว
- **#658 (ชุดแรก) — UI ค้าง ~23 ครั้ง/วัน** 5 จุดจาก stall dump จริง: (1) `PtySession.display_lines()` fast path ไม่ต้องรอ
  `_screen_lock` เมื่อ generation ตรง (main thread เคยรอ 828ms หลัง N reader thread ที่ถือ lock ระหว่าง render) (2) watchdog เลิกนับ
  thread ที่ค้างใน `ptyprocess.py` (native read/sleep ไม่มี Python frame) เป็น busy — ก่อนหน้านี้ dump ชี้ pywinpty ผิดตัวทุกครั้ง
  (3) `_write_json_atomic` fsync เป็น opt-in `durable=` (rename ให้ atomic อยู่แล้ว; FlushFileBuffers บน Windows ติด AV ~1s ×2)
  (4) `pane_guard` memo TTL foreign-cockpit 2s→30s (socket probe 1.5s ×3 บน main thread) (5) `SkillInfo.tokens` จากไฟล์ที่
  `scan_skills` อ่านแล้ว — Settings skill matrix เลิกอ่าน SKILL.md ซ้ำรอบสอง (3.4s ×2) · ที่ยังไม่ทำ: `_extract_plugin_skills` ต่อ spawn
- **#659 — จอ terminal ไม่ repaint จนกว่าจะพิมพ์/คลิกครั้งถัดไป / ท่อนท้ายพ่นออกมาไม่หมด** ปิดใบสมบูรณ์ 3 จุด:
  (1) `TerminalWidget._flush_writes` ไม่ re-arm timer เมื่อกัก OSC 52 ที่ยังไม่จบ / decoder กัก multi-byte ค้าง (ตอนนี้ `_arm_flush` ทุกทาง)
  (2) heartbeat 250ms ที่ยิง `void 0` ไม่ทำให้ Chromium วาดจริง → เปลี่ยนเป็น `termPoke()` = `term.refresh` ทั้ง viewport
  (3) `_ReaderThread` ใน `pty_session.py`: batching กัก chunk ท้าย (tail) ไว้ใน `pending` เพราะไม่ครบ `PTY_BATCH_BYTES` (64KB) และยังไม่ครบ `PTY_BATCH_MS` (50ms) แล้วลูปถัดไปเรียก `proc.read()` ซึ่งเป็น blocking read — เมื่อ child process จบ turn และรอรับ user input `proc.read()` จะบล็อกค้าง ทำให้ tail bytes (รวมถึง escape code ล้าง spinner และ reset footer) ค้างอยู่ใน memory จนกว่าจะเคาะคีย์บอร์ด → เพิ่ม background timer (`_flush_timer`) สั่ง flush ทันทีเมื่อครบ `_batch_sec` (50ms) แม้ reader thread จะติดบล็อกอยู่ใน `proc.read()` ก็ตาม


## [v2.1.15] - 2026-09-17

### Added (เพิ่ม)

- **#657 — model/effort ต่อ role แยกตามโปรเจคแล้ว** (provider แยกได้อยู่แล้วผ่าน `routing.json`)
  หน้า Settings → Roles & ตำแหน่ง ของโปรเจคไหน เซฟ provider+model+effort ลงของโปรเจคนั้นทั้งแถว
  (bucket ใหม่ `v2/models/aliases-projects.json`) — โปรเจคที่ไม่เคยเซฟหน้านี้ใช้ค่ากลางเหมือนเดิม,
  เซฟครั้งแรก seed จากค่ากลาง ณ ตอนนั้น (สัญญาเดียวกับ provider ใน `save_role_overrides`) ·
  จุด resolve ตอน spawn (model ผ่าน `effective_model_for_v2`, effort ผ่าน
  `_resolve_teammate_effort`) รับ project ครบ · stale-pin bump ตอน boot กวาด bucket
  ทุกโปรเจคด้วย · หัวข้อหน้า Roles บอก scope ตรงๆ แล้ว · ทุก provider ได้เหมือนกัน
  (เก็บ per-(role,provider) เหมือนเดิม ไม่มี gap)

### Fixed (แก้)

- **#655 — watchdog ฆ่า pane ที่กำลังคิดยาว (extended thinking) ทิ้งตอนครบ 40 นาทีพอดี**
  เคสจริง 2026-09-17: kill-event ของตัวเองยังแนบ snapshot "✶ Philosophising… (40m 0s · ↓ 109.5k
  tokens · thinking)" อยู่เลย — คิดยาวไม่มี tool marker/ไฟล์/child process ให้ `_real_progress_ts`
  เห็น เลยโดนตัดสินว่า idle_no_progress · แก้ 2 ชั้น: (1) ตัวเลข token counter บนจอที่**ขยับ**
  (`_STREAM_TOKENS_RE` + `PaneState.last_stream_tokens_ts`) นับเป็น progress จริง — marquee #570
  เลขไม่ขยับจึงยังโดนจับตามเดิม (2) ก่อน kill สาย idle-no-progress ให้ recheck
  `_idle_no_progress_real_activity` (#599 เดิมกันแค่ notice 20 นาที ไม่กัน kill 40 นาที) —
  pane ที่ยังเขียนไฟล์ใน cwd ได้ defer + log `stuck_recover_deferred_real_activity`
  · **gap ที่รู้**: provider ที่ busy-UI ไม่มีเลข token (gemini-agy/opencode/cursor spinner เปล่า)
  ไม่ได้ประโยชน์จากชั้น (1) — พฤติกรรมเดิมทุกอย่าง ยังพึ่ง tool marker/children/file writes
- **#656 — Settings crash `AttributeError: _provider_model_combos`** เปิด Settings หน้าอื่น
  (ไม่ใช่ Providers & Roles ที่เป็น lazy-build) แล้ว background model-catalog refresh เสร็จก่อน —
  handler `_on_model_catalog_refreshed` แตะ combo dicts ที่ยังไม่ถูกสร้าง · แก้เป็น
  `getattr(..., {})` ตาม contract เดียวกับ `_collect_pending_from_widgets` (หน้า build ทีหลัง
  อ่าน catalog สดเองอยู่แล้ว)
- **`__init__.__version__` ค้างที่ 2.1.13** — release 2.1.14 bump แค่ pyproject/package.json
  ทำให้ auto-issue จากเครื่อง 2.1.14 รายงาน version ผิด · เพิ่มเทส sync สามไฟล์กันลืมรอบหน้า

## [v2.1.14] - 2026-09-17

### Added (เพิ่ม)

- **#505 stage 2 — บัญชี codex ที่สอง end-to-end** เพิ่มบัญชี codex จากหน้า Accounts ได้แล้ว
  (home แยกต่อบัญชี + `CODEX_HOME` ฉีดตอน spawn ต่อโปรเจค — `pane_env.inject_provider_home_env`)
  · แชร์ sessions/skills/plugins กลับหาบ้าน default ผ่าน link, seed `config.toml`/`AGENTS.md` ครั้งแรก,
  auth.json แยกของใครของมัน (`codex login` เขียนเอง ไม่ copy) · ทดสอบสลับบัญชีจริงบน dev ผ่าน
- **เมนู 🤖 Accounts แยกสองเรื่องที่เคยปนกัน**: เลือก "บัญชีที่โปรเจคนี้ใช้" ต่อ provider (เปลี่ยนแค่บัญชี —
  restart เฉพาะ pane ที่ใช้ provider นั้น) กับ submenu "Lead ใช้ provider" (สลับ CLI ของ Lead) —
  เดิมคลิกบัญชี codex แล้ว Lead โดนย้ายไป codex ทั้งตัว
- **Gemini แสดงสถานะ login จริง** — probe จาก OS keyring `gemini:antigravity` (credential ตัวเดียว
  กับที่ live-quota RPC ใช้ ยืนยันแล้ว) แทนป้าย "ไม่ทราบสถานะ" · token หมดอายุไม่นับ logout (agy ต่ออายุเอง)
  · หลายบัญชี gemini ยังไม่ได้: re-sweep agy 1.2.4 (2026-09-17) ยืนยันยังไม่มี home knob เหมือน 1.1.27

### Fixed (แก้)

- **Lead เป็น codex แล้วมีข้อความ `]10;rgb:…` โผล่ในช่องพิมพ์** — คือคำตอบ OSC 10/11 (query สี fg/bg
  ที่ codex ยิงถาม terminal ตอน boot) ซึ่ง crossterm/ratatui ของ codex บน ConPTY **parse ไม่ได้ไม่ว่าตอบ
  เร็วแค่ไหน** (พิสูจน์ live: ตอบทันทีจาก Python ก็ยังโดนพิมพ์ใส่ composer) · ทางแก้: reply ช้าจาก xterm.js
  โดน drop เสมอที่ `_on_input_data`, ฝั่ง Python ตอบทันทีเฉพาะ TUI ที่ยืนยันว่า parse ได้
  (`ProviderSpec.handles_osc_color_reply` — claude/gemini = Ink) ส่วน codex และตัวที่ยังไม่ยืนยัน
  ไม่ได้รับ reply เลย → fallback ธีม default ของตัวเอง ไม่มีขยะ · ยืนยันบน dev: query มา ขยะ = 0

## [v2.1.13] - 2026-09-16

### Fixed (แก้)

- **#640 — boot หลังอัปเดตช้า ~50 วิจนดูเหมือน "เปิดไม่ติด" + UI ค้างเป็นพักๆ**
  prod 2.1.12 หลังอัปเดต: boot เริ่ม 16:14:48 → ผ่าน gate +17s → prune +19s → แล้วเงียบไป 30 วิ
  เจ้าของเห็นหน้าต่างไม่ขึ้นเลยเปิดซ้ำตอน +51s ซึ่ง **ฆ่า boot ที่อีกราว 1 วิจะขึ้นแล้ว** (boot ที่ดีของ
  2.1.11 ก็ใช้ 44 วิแบบเดียวกัน)
  · **ต้นเหตุ 30 วิ (วัดบนข้อมูล prod แบบอ่านอย่างเดียว):** `prune_orphan_worktrees_boot` รันแบบ sync ใน
  `Orchestrator.__init__` ตรวจ worktree 52 โฟลเดอร์ด้วย git หลายรอบต่อโฟลเดอร์ = **25 วิทุก boot** และลบได้
  0 รายการ · เกิดก่อนหน้าต่างขึ้นและก่อน watchdog เริ่ม เลยไม่มี log ไหนเห็น → ย้ายไป thread เบื้องหลัง
  (ปลอดภัย: ลบเฉพาะ checkout ที่ git ไม่รู้จักแล้ว worktree ใหม่ลงทะเบียนทันทีที่สร้าง)
  · **เห็น boot ทุกขั้นแล้ว:** event `boot_phase` ใหม่ (`gate_start/gate_end`, `mw_orchestrator_start/built`,
  `orch_prune_start/end`, `orch_worktree_sweep_scheduled`, `mw_init_end`, `main_window_built`,
  `window_shown`, `mw_boot_start`, `mw_boot_lead_scheduled`, `lead_spawn_ready`) พร้อม `t_ms` นับจากเริ่ม
  process — boot ครั้งหน้าบอกเองว่าเวลาหายไปไหน
  · **ย้ายงานที่ watchdog จับได้ว่าถือ main thread ออกไป thread อื่น** (ทุกตัวมี stack เต็มจาก boot.log):
  remote control ตอน boot (sweep process + bind server + probe HTTP + spawn cloudflared + sleep — 1.6s ทุก
  boot ที่เปิด remote; ส่วน Qt ยังอยู่ main thread) · git snapshot/finalize ของ worktree ตอน `close()` (1.6s)
  · git baseline ของ shared tree ตอน `assign` (0.86s, ใส่ผลกลับเฉพาะ task เดิม) · เขียน `INDEX.md` ของ
  ledger (1.6s, รวมรอบเหลือไฟล์ล่าสุด) · เขียน `events.log` ทุก event (1.7s, writer ตัวเดียวรักษาลำดับ +
  flush ตอนปิด) · remote notify ที่ glob หา transcript ที่ยังไม่มีทุก 200ms (ลดเหลือทุก 2 วิ)
  · `_notify_lead` เรียกจาก thread อื่นได้แล้ว (post กลับ Qt thread เอง)
  · เทส: สวิตช์ `TAKKUB_*_SYNC=1` ใน conftest คงจังหวะเดิมให้เทสเก่า และมีเทสเฉพาะของเส้นทาง async ทุกตัว

## [v2.1.12] - 2026-09-16

### Fixed (แก้)

- **#646 busy_machine guard อ้าง pane ที่ไม่มีอยู่จริง** — gate นับ pane ทั้งเครื่องทุกโปรเจค (ตั้งใจ เพราะ CPU/ดิสก์
  มีชุดเดียว) แต่พิมพ์ชื่อ role เปล่าๆ → Lead ในโปรเจค easy-ui ถูกบอกว่า "backend, backend#2 กำลังทำงาน"
  ทั้งที่โปรเจคนั้นไม่เคยมี backend และ `takkub list` (scope ต่อโปรเจค) เห็นแค่ lead · ตอนนี้ทุก pane ที่อ้าง
  มีชื่อโปรเจคติดมาด้วย (`backend@pms`) + บอกว่านับทั้งเครื่อง
- **#649 guard อ่าน task text ของ assign เป็นคำสั่ง** — `_CMD_START` anchor ที่ `^` ใต้ `re.M` ทำให้ task spec
  ที่มีบรรทัด "ทดสอบ: npm run build ต้องผ่าน" ทำให้ `takkub assign` **ทั้งคำสั่ง** ถูกบล็อกเป็น heavy build
  (Lead ต้องเขียน spec ลงไฟล์ทุกครั้งเพื่อเลี่ยง) · เพิ่ม `strip_takkub_text_payload()` ล้าง argument ที่เป็น
  ข้อความของ `takkub assign|send|done|progress|goal|issue|end-session` ก่อน classify — `bash -c "npm run build"`
  ยังจับได้เหมือนเดิม (ไม่เปิดช่อง bypass)
- **#654 `assign --role qa` ไม่เตือน deprecated** — warn ไปอยู่ stderr อย่างเดียว และ assign เป็นเส้นทางเดียว
  ที่ Lead ใช้จริง → เสีย 3 รอบกว่าจะรู้ · ย้ายคำเตือนเข้า ack body ของ assign ด้วย (ทุก path รวม fan-out/shard)
- **#643 `takkub issue new` ค้างเงียบใน pane** — pane เป็น ConPTY ที่ `isatty()` เป็น True ทำให้เปิด notepad
  รอคนที่ไม่มีอยู่ · pane (มี `TAKKUB_ROLE`) ถือเป็น non-interactive เสมอ → error ทันทีพร้อมบอกให้ใส่ `--body`
  · `--severity medium` ใช้ได้แล้ว (alias ของ `med`)
- **#652 delivery-stale-reap เด้งซ้ำ 4-5 รอบ** — pane ที่ถูก re-queue สร้าง delivery ใบใหม่ทุกครั้ง แต่ละใบ
  ปลุก Lead ด้วยข้อความเดิม · เหลือ 1 notice ต่อ pane ต่อ 10 นาที ที่เหลือลง events.log
- **#648 task capsule หายหลัง respawn** — recovery เรียก `close()` ซึ่ง pop PaneState ทิ้ง ทำให้ `takkub task show`
  หาไม่เจอ (pane ที่เขียนไป 13 ไฟล์ต้องขอ task ใหม่เอง) · snapshot task/scope/fanout ข้าม close แล้วคืนตอน respawn
  · ถ้า respawn แล้วไม่มี task ให้ replay จริงๆ แจ้ง Lead เองพร้อมบอกว่างานใน worktree ยังอยู่ อย่าสั่งทำใหม่ทับ
- **#650 auto scope ตีความชื่อ identifier เป็น signal** — `pricing/toggle-billing` → payment, `blocks/auth` → auth,
  `role=menu` (ARIA) → auth, `dependencies: []` (schema field) → dependency · ล้าง token ที่เป็น "ชื่อของสิ่งของ"
  (attribute pair, slug path ที่ไม่มีจุด, schema field + literal) ก่อน classify — path ที่มีนามสกุลจริง
  (`pnpm-lock.yaml`, `.github/workflows/ci.yml`) ยังเป็น signal เหมือนเดิม · ตัดตัวอย่างใน reason ให้สั้นอ่านออก
- **#644 `takkub wait` ถูก digest ของ cockpit ตัดจบ** — chunk ที่ไม่มีข้อความจริง (terminal chrome / digest artifact)
  เคย interrupt wait ว่า "user input" ทั้งที่ไม่มีใครพิมพ์ → Lead ต้องเรียก wait ใหม่ 4-5 รอบต่อ session
  · ตอนนี้ consume เงียบแล้วรอต่อ (log `wait_user_input_ignored_non_printable`) · การพิมพ์จริงยัง interrupt เหมือนเดิม
- **#647 pane รอ browser slot แต่ `wait` บอกว่า "never spawned"** — role ที่คิวอยู่ใน resource governor ยังไม่มี pane
  เหมือนกัน → `takkub wait` ตอบ "gone/never spawned" ทำให้เข้าใจว่า provider พัง (เสียไป 15 นาที + assign ซ้ำ 4 รอบ
  ทั้งที่คนถือ slot คือแท็บ settings ที่เปิดค้าง) · ตอนนี้ตอบ pending พร้อมเหตุผลจริงจาก governor (ชุดเดียวกับที่
  `takkub list`/`status` แสดง)
- **#651 done digest บอก "ไฟล์ที่แตะ: 0" ทั้งที่แก้จริง** — บน shared tree ชุดไฟล์ "ของ pane อื่น" คำนวณจาก baseline
  ของแต่ละ pane เอง พอหลาย pane แก้พร้อมกันจึงหักไฟล์ของเจ้าตัวออกจนเหลือ 0 (ชวนให้ Lead สั่งทำซ้ำ) · ถ้าหักแล้ว
  เหลือ 0 ทั้งที่ pane มี dirty-delta ของตัวเอง ให้รายงานยอดของตัวเองพร้อมบอกว่าแยกเจ้าของไม่ได้ · เคส #601
  (reviewer read-only ที่ไม่ได้แก้อะไร) ยังรายงาน 0 เหมือนเดิม
- **#653 กติกา report ประกาศช้าเกินไป** — pane ทำรายงานเสร็จแล้วเพิ่งรู้ว่า `takkub report` เป็นคำสั่ง Lead
  เท่านั้น แล้ว Lead เพิ่งรู้ว่าไฟล์ต้อง standalone ตอนโดนปฏิเสธเพราะ Google Fonts 3 บรรทัด · task ที่พูดถึง
  `takkub report` จะได้บล็อกกติกา 2 ข้อติดไปกับใบงานตั้งแต่ต้น + error ตอน publish บอกวิธีแก้
- **#642 codex pane รัน takkub ไม่ได้ (`node: not found` ใต้ /mnt/c)** — pane ทุกตัวได้ `TAKKUB_CLI_BIN_DIR`
  (path เต็มของ CLI) แล้ว และ AGENTS.md ของ codex มีวิธีแก้พร้อมคำเตือนว่าอย่าวน `takkub done --fail`
- **#645 spawn-service โดน MSYS path mangling** — เพิ่ม `--cmd-file <file>` (1 บรรทัด 1 argv) เลี่ยง shell
  ทั้งหมด + เตือนอัตโนมัติเมื่อรันจาก git-bash + บันทึกใน `docs/lead/cli-reference.md`

- **#639 — Lead ที่ตั้งเป็น codex ถูก degrade ไป claude ตลอด (เครื่องที่ไม่มี Claude subscription)**
  `_provider_available()` เคย `return True` ให้ claude แบบไม่มีเงื่อนไข และ claude เป็นตัวแรกใน
  `_REROUTE_PRIORITY` → ทุกการ degrade ลงที่ claude เสมอ แม้ผู้ใช้ไม่ได้ติดตั้ง/ไม่ได้ใช้
  → ตอนนี้ claude ผ่านเกณฑ์เดียวกับทุก provider (toggle ใน Settings + ตรวจว่า CLI ติดตั้งจริง)
  · `effective_provider_for` เลิก hardcode `return CLAUDE` ตอน provider เป้าหมายใช้ไม่ได้ —
  เลือกตัวที่ **ใช้ได้จริง** แทน และถ้าไม่มีเลยจะ **คง provider เดิมไว้ให้ spawn fail ดังๆ**
  ไม่ใช่สลับเงียบไป CLI ที่ผู้ใช้ไม่ได้เลือก · role ที่ตั้งเป็น claude ตรงๆ ยัง spawn claude เหมือนเดิม
  · **claude toggle ปิดได้แล้วใน Settings** (เดิมเป็น required ปิดไม่ได้) = ทางออกของเครื่องที่ไม่มี
  subscription · การสลับ provider เพราะ "ใช้ไม่ได้" ไม่เงียบอีกต่อไป — แจ้ง Lead 1 ครั้งต่อ assign
  (`provider_unavailable_substitution_info` + event `provider_unavailable_substitution`)

- **#640 (บางส่วน) — boot gate ไม่มีเพดานเวลา + updater ซ้ำข้าม instance**
  ทุก stage ของ boot รันบน worker อยู่แล้ว แต่ `run_boot_flow_gate` รอ `loop.exec()` แบบไม่มี deadline
  → worker ที่ไม่ตอบทำให้ cockpit ไม่ขึ้นเลย (อาการ "ค้าง 5 นาที" และมี boot หนึ่งที่ abort คาใน gate)
  → ใส่เพดาน `TAKKUB_BOOT_GATE_TIMEOUT_S` (default 180 วิ, ตั้ง 0 = ปิดเพดาน) ครบเวลาแล้ว log
  `boot_gate_timeout` พร้อมข้อความ stage ที่ค้าง แล้ว **เปิด cockpit ต่อ** (fail-open — อัปเดตที่ข้ามไป
  เป็นเรื่องน่ารำคาญ แต่ cockpit ที่ไม่ขึ้นเลยใช้งานไม่ได้) · `_NPM_LOCK` เดิมกันได้แค่ใน process เดียว
  เพิ่ม **machine-wide file lock** (`resource_lock` ใน temp dir) ครอบทุก `npm install -g` ทั้งใน
  `_run_update_command` และ `_update_claude` → dev + prod cockpit ไม่ลง npm ทับกันอีก
  · **ยังไม่ปิดใบ** — เกณฑ์ข้อ "event loop ตอบสนองระหว่าง scan/psutil ช้า" ยังไม่ทำ มีหลักฐานสด
  บน prod 2.1.11 ว่า stall 0.8–1.5 วิ มาจาก 7 จุดที่บล็อก main thread (spawn_pty_bounded join,
  http `_send_output`, pathlib glob, `snapshot_console_hwnds`, tunnel `_verify_named_started`,
  `subprocess.run`, `worktree_manager._expand_dir_entries`) — บันทึกไว้ในใบแล้ว

- **#641 รอบ 2 — `role#N` แยก pane ถูกปฏิเสธที่ระบบแล้ว (fan-out ไม่เคยถูกใช้จริงใน 2.1.11)**
  2.1.11 ทำกลไกครบและอัปคู่มือ Lead แล้ว แต่ **ไม่มีอะไรบังคับให้ Lead ใช้ `--shards`** —
  หลักฐานจาก prod: ติดตั้ง 2.1.11 เวลา 13:44 · Lead spawn ใหม่ 13:45 (ได้ prompt ใหม่แล้ว) ·
  14:12 Lead ยัง assign `frontend#2` และ `frontend#3` เป็น pane แยก (`shard_total=0`) ·
  `assign_subagent_fanout` ใน events.log = 0 ครั้ง · ผู้ใช้เห็น 3 pane เหมือนเดิม
  → เพิ่ม `shard_fanout.direct_instance_assign_error()` เป็น gate ที่ **assign (CLI + orchestrator)
  และ spawn (CLI + cli_server)** ทั้ง 4 ทาง: `role#N` ที่พิมพ์เองถูกปฏิเสธพร้อมคำสั่งที่ถูกต้อง
  (`--role <r> --shards N` ใบเดียว) · ปล่อยผ่านเฉพาะรูปที่ subagent ทำแทนไม่ได้จริง — shard ของ
  `--shards … --fanout pane` และ `--plan` (`shard_total>0`), `--mode subagent` ของ Lead,
  browser-QA (`qa#N`/`critic#N`/`designer#N` รวม ad-hoc #167), `--isolation worktree`
  (ต้องการ branch แยกต่อชิ้น), และ provider ที่ไม่มี native subagent
  · คู่มือ `worktree-isolation.md` + PARALLEL mode ใน `lead_context.py` เลิกสอน `role#1..#K`
  · บทเรียน: feature ที่เป็น opt-in = feature ที่ไม่ถูกใช้ — ต้อง default-deny ทางเก่าเสมอ

## [v2.1.11] - 2026-09-16

### Changed (เปลี่ยน)

- **fan-out ใหม่: `--shards N` = pane เดียว + N native subagent (#641)** — `takkub assign --role frontend --shards 5`
  เคยเปิด `frontend#1…#5` 5 pane (จ่ายค่า boot CLI + role prompt + MCP init + ~0.5 GB RAM + PTY ซ้ำ 5 รอบ
  แล้วรอ ShardGroup/timeout 45 นาที) ตอนนี้เปิด pane เดียว แล้ว task ลงท้ายด้วยบล็อก `━━ SUBAGENT FAN-OUT N ━━`
  สั่งให้ pane แบ่งงานเป็นชิ้นอิสระ ยิง native subagent ของ CLI ตัวเองคู่ขนาน รวมผล แล้ว `takkub done` ครั้งเดียว
  · รองรับ claude (`Agent`), codex (`spawn_agent`/`wait_agent` — `multi_agent` stable ใน 0.154), gemini-agy
  (`run_subagent`), opencode (`task` subagent `general`) — `ProviderSpec.native_subagent_hint` ใหม่
  · fallback เป็น N pane อัตโนมัติ + note: reviewer `--mode e2e|ui` (browser profile ต่อ shard pane), `--plan`,
  kimi/cursor (ไม่มี subagent) · `--fanout pane|subagent` บังคับได้ (subagent = error แทน fallback เงียบ)
  · ใช้ร่วม `--auto-chain` และ `--isolation worktree` ได้ (done เดียว/branch เดียว) · pane claude ที่เปิดอยู่แล้ว
  ไม่มี Agent tool → เตือน Lead แล้ว pane ทำทีละชิ้นเอง (บล็อกมี fallback "ห้ามค้าง ห้ามถาม") · `--mode subagent`
  ของ Lead ไม่เปลี่ยน · module ใหม่ `shard_fanout.py` + env `TAKKUB_SUBAGENT_FANOUT=N` บน pane fan-out
  · คู่มือ Lead (`role-and-workflow.md` routing row, `patterns.md`, `cli-reference.md`, PARALLEL mode ใน
  `lead_context.py`) เลิกสอน `frontend#1..#K` · role prompt ทุกตัว (`.claude/agents/*.md`, custom role,
  codex AGENTS.md/preamble) เพิ่มข้อยกเว้น "spawn subagent ได้เมื่อ task มีบล็อก SUBAGENT FAN-OUT"

- **ชื่อ subagent tool ของ claude → `Agent` ทั้งระบบ (#641)** — Claude Code 2.1.x เปลี่ยนชื่อจาก `Task`
  (2.1.268 มีแต่ `AgentInput` ใน sdk-tools.d.ts) · `--disallowedTools`/`--disallowed-tools` และ
  `TEAMMATE_CUT_TOOLS` ใช้ชื่อใหม่ · **ไม่ใช่ bug fix** — probe บน 2.1.268 ยืนยันว่า CLI ยังรับ `Task`
  เป็น alias (deny เดิมยังบล็อกได้จริง) แต่ allowlist ของ pane fan-out ต้องเติมชื่อจริงกลับเข้าไป
  จึงรวมให้เหลือสะกดเดียว · deny ใช้กับ teammate เท่านั้น (Lead ต้องมี `Agent` ไว้ใช้ `--mode subagent`)

## [v2.1.10] - 2026-09-15

### Added (เพิ่ม)

- **ตัวออกรายงานส่วนกลาง 3 แบบ (#626)** — `takkub report build --type customer|dev|boss --content <dir> [--out]`
  ใช้ได้ทุก provider · template/lightbox/เช็กมือถืออยู่ที่ `assets/report/` แล้ว stage เข้า wheel เป็น `_assets/report/`
  · customer มี lint คำเทคนิค/บั๊ก · ภาพ JPEG ≤1440px ฝัง base64 + กันภาพซ้ำ · กฎเนื้อหาอยู่ใน `docs/lead/report-publish.md`

- **โหมดทีม "ทำเอง" / "คู่" บังคับจริง** — preset solo-lead บอก Lead ว่าไม่ spawn teammate แต่ `can_spawn`
  ปล่อย role นอก roster (codex/gemini/opencode/kimi/cursor/critic) ผ่านเสมอ · ตอนนี้ solo-lead และ pair
  บล็อกทุก role ยกเว้น Lead และ `shell` ของ user (pair ยังเปิดตัวตรวจ reviewer) · full/custom/auto เหมือนเดิม

### Fixed (แก้)

- **guard กันแก้ข้าม cockpit instance (#633)** — ทุก role รวม Lead: ห้ามเขียน/ย้าย/ลบใน DATA_HOME ของ cockpit
  ตัวอื่น (prod ↔ dev) · ห้าม kill process ของ instance อื่น · ห้ามบูต app/`npm -g` ที่ไม่ได้ชี้ AGENT_TAKKUB_HOME ชั่วคราว
  · คัดกรองก่อนด้วย regex คำสั่งทั่วไปไม่ช้าลง · ทำงานกับ path POSIX (`/…`, `\` คั่น) และ Windows
  · เนื้อ heredoc ที่เป็นข้อมูลไม่ถูกอ่านเป็นคำสั่ง แต่สคริปต์ที่ส่งเข้า python ผ่าน heredoc ยังถูกตรวจการเขียนไฟล์
- **guard ของ Lead บล็อกผิดใน scratchpad (#637/#638)** — ไฟล์ .html/.md นอก project root ที่เนื้อหามีคำ auth/permission
  หรือชื่อไฟล์มี schema/migration เขียนได้แล้ว · package.json/lockfile ยัง deny ทุกที่
- **pane ค้างหลังรับงานแล้ว watchdog ไม่แจ้ง + transcript บวม (#627)** — บันทึกเวลาตอนงานถึง pane จริง · tool marker นับ
  เฉพาะจังหวะที่เพิ่งขึ้น (จอวาดซ้ำไม่นับเป็น progress) · transcript ตัด frame ซ้ำ + เพดาน 32MB พร้อม event
- **watchdog เตือนผิดตอน pane ใช้ MCP (#617)** — claude pane: การเรียก `mcp__*` บันทึกกิจกรรมแบบเงียบผ่าน hook
  `takkub _activity` (provider อื่นที่ไม่มี hook = gap ระบุในโค้ด) · opencode: `pwsh` นับเป็น scaffolding
- **notice ซ้ำ / digest กลืนรายงาน done / screenshot ข้าม role (#635)** — MCP helper แยกจาก cmdline ไม่ใช่ชื่อ process
  (`npm test`/vitest ยังนับเป็นงานจริง) · wait ภายในไม่ mark รายงานว่าอ่านแล้ว · done-close เหลือข้อความเดียว
  · status แสดงเฉพาะภาพที่ pane อ้างในบรรทัด evidence
- **กด Ctrl+C แล้วถูกเปิดเป็น auto-issue และโปรแกรมไม่ปิด (#631)** — KeyboardInterrupt/SystemExit ไม่ auto-capture ·
  SIGINT/SIGTERM ช่วง boot flow ปิดโปรแกรมเรียบร้อยก่อนสร้างหน้าต่างหลัก
- **`python -m agent_takkub <คำสั่ง>` บูต cockpit ซ้อนแล้วฆ่า instance ที่รันอยู่ (#632)** — เหตุจริง: pane ใน dev รันด้วย
  Python ที่มี agent-takkub เก่าค้าง → บูตชี้ข้อมูล prod → single-instance auto-kill ฆ่า prod · ตอนนี้ `__main__`
  เปิด app เป็นค่าเริ่มต้นและส่งไป CLI เฉพาะ subcommand ที่ parser รู้จัก · instance ใหม่เช็คว่า owner เดิมยังตอบ
  ping ก่อน auto-kill/เขียน port file (ยังตอบ = ปฏิเสธการบูต) · specialist ถูก guard ห้ามรัน `python -m agent_takkub`
- **migrate เอาไฟล์ V1 ว่างที่โผล่มาทีหลังไปทับ V2 registry/routing ได้ (#634)** — ไฟล์ V1 ที่กลับมาหลัง archive ถูกย้าย
  เข้า `backups/stray-v1-sources/` + บันทึก journal · ย้ายไม่สำเร็จ = ไม่ re-apply step นั้น
- **Lead guard (#628/#625)** — ชื่อแบบ snake_case/camelCase/kebab (`check_auth_token`, `isAdminUser`) ถูกจัดเป็น deep ถูกต้อง
  · ไฟล์นอก project root (scratchpad/temp) ไม่ถูก deny เพราะคำในเนื้อหา · lockfile/manifest ยัง deny ทุกที่
- **notice ผิดตอนระบบปิด-เปิด pane เอง (#630)** — auth-degrade/recovery ไม่ยิง `close-undelivered` และ "done แต่ไม่มี commit"
  อีก · แจ้ง Lead ข้อความเดียวหลัง pane ใหม่รับงานแล้ว
- **ปิด pane หลัง done เจอ "ยังมี subprocess" ทุกครั้ง (#619)** — process ของ CLI เอง (claude/codex+codex-code-mode-host/
  agy/opencode/kimi/cursor) นับเป็น scaffolding · ใช้ provider ที่ pane spawn จริงแทนค่าตอนปิด
- **idle `/compact` ไม่เคยทำงานเพราะ notice ของ cockpit รีเซ็ตนาฬิกา (#614)** · **`takkub status` แสดง screenshot ของ role อื่น (#629)**
  — นับเฉพาะภาพหลังเวลา assign ของ pane นั้น

### Changed (เปลี่ยน)

- ruff 0.16.6 → 0.16.7 ทั้ง pyproject และ pre-commit (#623)

### Tests

- เทส end-to-end ของ #634 (#636): `projects.json` ว่าง, role-agent, ย้ายไฟล์ไม่สำเร็จ, fresh install ผ่าน `apply_pending`

## [v2.1.9] - 2026-09-15

### Added (เพิ่ม)

- **ภาษาที่ให้ทีมตอบ (#621)** — Settings → General เลือก ไทย / English / ตามที่ผู้ใช้พิมพ์ (default ไทย)
  ฉีดเป็นประโยคเดียวเข้า prompt ของ Lead และ specialist ทุก provider ตอน spawn (คง identifier/คำสั่ง/
  path/log เป็นอังกฤษ) · done/progress note ที่เป็นอังกฤษล้วนขณะตั้งไทยได้คำเตือน 1 ครั้งต่อ task ไม่ reject
- **done ไม่รับภาพหลักฐานซ้ำ/เก่า (#610)** — ภาพ byte-identical กันเองหรือซ้ำกับที่ pane เดิมส่งมาก่อน
  (คนละชื่อไฟล์) หรือ mtime เก่ากว่าเวลา assign → reject พร้อมบอกคู่ไฟล์ · บรรทัด evidence มี `#<8hex>` digest

### Fixed (แก้)

- **qa-gate บน Windows แดงหลอกจาก vitest/jest worker timeout (#607) + fail-fast ฆ่า test อื่นทำ test DB ค้าง (#608)** —
  จำกัด concurrency ของ node test เมื่อเป็น Windows หรือมี gate อื่นรันอยู่ (`turbo --concurrency=1` /
  `--pool=forks --maxForks=2` / `--maxWorkers=50%` เว้นแต่ script ตั้งเอง), เจอ signature worker-timeout ทั้งที่
  `N passed` ครบ → retry serial 1 ครั้ง (assertion fail จริงไม่ retry), turbo ได้ `--continue` เสมอ, รอบที่ถูกฆ่า
  กลางคันทิ้ง marker → รอบถัดไปรัน `db:test:reset`-shaped script หรือเตือน
- **pane รัน `git stash`/`restore`/`clean -f` บน shared tree ที่มีงานคนอื่นค้าง (#609)** — เปลี่ยนเป็น **default-deny**:
  บน shared tree (target หลัง realpath ไม่ใช่ worktree ของ role) git ผ่านได้เฉพาะ allow-list อ่าน/เพิ่ม
  (status/diff/log/show/add/fetch/branch list/stash list…) ที่เหลือ deny · wrapper (`cmd /c`, `pwsh -c`, `rtk`), chain,
  quoted/relative path, `--git-dir`/`--work-tree`/`GIT_DIR=` env, junction ถูก normalize ก่อนตรวจ · shared refs
  (stash pop/drop/clear, branch/tag -f, worktree admin, fetch refspec) Lead-only · `-c <key>=`/`git config` write/
  `GIT_EXTERNAL_DIFF`/`GIT_SSH_COMMAND`/`GIT_CONFIG_*` ฯลฯ deny ทุก cwd ยกเว้น key แสดงผล (color/log/pager=cat) ·
  prose ใน role file + AGENTS.md template ตรงกับกติกา · reviewer เจาะ 5 รอบ (`docs/audit/2026-09-15-batch-2.1.9-review.md`)
- **คู่มือ Lead (ทุกเครื่อง):** กฎ "หารูให้ครบก่อนแล้วแก้ทีเดียว ห้ามเจอ 1 แก้ 1", เพดาน fix-loop 2 รอบรวม review,
  และ user directive 9 ข้อที่เคยอยู่แค่ memory (dead code, จำลองเป็น user, mockup, อย่าเชื่อ done note, เช็คสด…)
  ย้ายลง `docs/lead/` · กฎพัฒนา cockpit (release/test) ลง `CLAUDE.md`
- **Lead tiny-fix guard จัดหมวด deep จากชื่อ path `security-e2e` (#611)** — คำ auth/security/token/crypto ตรวจกับเนื้อหา
  diff + path ที่ไม่ใช่ไฟล์เทส/e2e; schema/migration/lockfile/manifest ยัง path-only เหมือนเดิม
- **`takkub wait --timeout` เกิน 1800s ถูกตัดเงียบ (#612)** — เตือนตอนเริ่มและตอนหมดเวลา + บอกใน --help
- **`--role qa --mode e2e` / `--role critic --mode ui` ถูกปฏิเสธทั้งที่เป็น alias ตรงกัน (#613)** — ยอมรับ; mode ไม่ตรง
  → error บอกคำสั่งที่ใช้ได้; warn deprecated ขึ้นเฉพาะตอนไม่ระบุ mode
- **"queued messages older than 12 hours will be dropped" ขึ้นทุกครั้งแต่ไม่ลบ (#615)** — drop จริงครั้งเดียว,
  `takkub messages` แยก `หมดอายุ` ออกจาก `รอ pane เปิด`
- **`scope=deep` ที่เขียนไว้ในข้อความ task ถูกมองข้าม (#620)** — marker `scope=`/`scope:`/`(scope x)` ในหัวข้อชนะ
  keyword; `--scope` ของ Lead ยังชนะทุกอย่าง

## [v2.1.8] - 2026-09-15

### Added (เพิ่ม)

- **แสดง provider/model จริงที่แต่ละ pane รันอยู่ บนหัว pane + tab (#591)** — หัว pane (เช่น
  `claude · sonnet-5`, `codex · gpt-5.6-sol`) และ tab (`Backend · sonnet-5`) โชว์ทั้ง Lead,
  teammate, shard และ Reviewer e2e/ui panes; tooltip บอก provider/model เต็ม/effort/ที่มา
  (`ตาม CLI จริง` เมื่อ token_meter หรือ gemini footer รายงาน model จริงได้, `ตามที่ตั้งตอนเปิด`
  เมื่อยังไม่มีข้อมูลจริงหรือ CLI ไม่รายงาน, `--model ที่ระบุ` เมื่อมาจาก assign override/
  `TAKKUB_TEAMMATE_MODEL`) — model จริงต่างจากที่ spawn ไว้ (downgrade กลางเซสชัน, `/model`)
  ขึ้น ⚠ พร้อมบอกทั้งสองค่าใน tooltip · logic ล้วนอยู่ที่ `pane_provider_label.py` (unit-testable,
  ไม่แตะ Qt) ส่วน `spawn_engine.spawn()` เซ็ต `pane.model.spawn_model/spawn_effort/
  spawn_model_explicit` ที่ทั้ง 3 จุด resolve (generic provider / claude teammate / claude Lead)
  · **gap**: opencode/kimi/cursor ไม่มีกลไกรายงาน model จริงกลับมา (CLI ไม่ expose) — โชว์ได้แค่
  ค่าที่ spawn resolve พร้อม tooltip บอกตรงๆ ว่า "CLI นี้ไม่รายงาน model"
- **Settings ตำแหน่ง/Pipeline บอกความจริง (#592)** — หน้า Roles แบ่ง 4 กลุ่ม (ตำแหน่งในทีม /
  โหมด Reviewer / สมองเสริม / ตำแหน่งเสริมที่ปิด) ครอบทุก role ใน `valid_roles()`; แถว
  `Reviewer · e2e (QA)` / `Reviewer · ui (Critic)` เป็นแถวอธิบายที่ mirror ค่าแถว Reviewer (#590)
  ไม่มี dropdown ของตัวเอง + แจ้งค่าเก่า qa/critic ที่ไม่ถูกใช้; dropdown `(default) → haiku-4-5`
  บอก model/effort จริงที่จะได้ (resolver เดียวกับตอน spawn); สวิตช์ตำแหน่งเฉพาะโปรเจค
  (Maintainer/Data-eng) อ่านแหล่งเดียวกับ enforcement (`_can_spawn_from_cfg`); Pipeline palette/
  hop dim role ที่ปิด + tooltip, เมนู add role แยกหัวข้อ, และสรุปล่วงหน้าก่อนรัน/ใน `takkub
  pipeline run` ว่า hop ไหนจะใช้ค่า Reviewer หรือถูกข้าม (`team_preset.pipeline_hop_summary_lines`)
- **`takkub assign --provider` บน pane ที่เปิดอยู่ (#603)** — pane ว่าง → ปิดแล้วเปิดใหม่บน
  provider ที่ขอให้เอง (pattern เดียวกับ reroute #514); pane ทำงานอยู่ → เข้าคิวแล้ว respawn หลัง done

### Fixed (แก้)

- **Mac: boot migration ล้มที่ step `project` เพราะ `.DS_Store` (#605)** — ไฟล์ขยะของ OS
  (`.DS_Store`, `._*`, `.localized`, `Thumbs.db`, `desktop.ini`) ถูกนับเป็น V1 leftover →
  `v1_retired` เป็น False → step ที่ source ถูก archive แล้วถูก validate/re-apply ทับ target
  ด้วย `{}`; ตอนนี้จัดเป็น junk ลบทิ้ง ไม่ block validate, step ใน `_ARCHIVED_SOURCE_STEP_IDS`
  รู้จัก `source_retired()` (source หาย **และ** target มีข้อมูล) และไม่เขียนทับ; หน้า failed
  โชว์ `<step>: <error จริง>` แทนแค่ชื่อ step; `takkub doctor --storage-layout` บอกวิธีกู้
- **งานที่เข้าคิวให้ pane ที่กำลังทำงานหายตอน auto-close หลัง done (#593)** — assignment
  ต่อคิวต่อ (project, role) ถูกส่งต่อเข้า pane เดิมเมื่อ ready หรือ spawn pane ใหม่ให้เอง
  ไม่ pop PaneState ที่ยังมีงานค้าง + แจ้ง Lead `[queued-assignment]`
- **pane ใหม่ส่ง `takkub done` ไม่ได้ (unauthorized) เมื่อ spawn ทับช่วง pane เก่าปิด (#594)** —
  pane token ผูกกับ session identity; close/mint revoke เฉพาะ token ที่ไม่ได้ผูกกับ session ที่ยัง
  alive; token ที่ retired ยังใช้ `takkub send --to lead` กู้สถานการณ์ได้ + cockpit แจ้ง Lead
- **quota stall ไม่ reroute (#595)** — loop ยืนยัน quota (signal b) ยิงทุก 5s ไม่มีเพดาน (prod:
  1,637 events/2h51m) ไม่เคยถึง `_reroute_or_park`; ตอนนี้ retry ทุก 30s, เกิน 3 นาที fallback
  reroute ด้วย banner อย่างเดียว + regex เวลา reset รู้จัก "continuing automatically at 10pm"
- **busy-machine guard นับ pane `stalled:quota` ว่ากำลังทำงาน (#596)** — `working_panes` ตัด pane
  ที่ quota-stalled ออก Lead รัน tsc/test ได้
- **`takkub wait/status/task show/send/close/tail/messages --role reviewer` หา pane `qa`/`critic`
  ไม่เจอ (#597)** — `resolve_pane_role()` ตัวเดียวใช้ทุกคำสั่ง; `assign` ตอบ `→ pane: qa`;
  warn deprecated ของ `--role qa` ขึ้นเฉพาะที่ควร
- **`takkub wait` หลายตัวชนกัน (#598)** — registration เก็บ client แยก (role set/timeout ของตัวเอง)
  ลบเมื่อ client สุดท้ายจบ; error บอกว่าถูก supersede โดย wait ไหน + role ที่ยัง pending
- **watchdog เตือน "จอไม่ขยับ" ขณะ pane ทำงานจริง (#599)** — เช็ค child process + mtime ไฟล์ใน cwd
  (bounded) ก่อนแจ้ง Lead; เคส "stuck แต่มี child อยู่" ลง audit log อย่างเดียว
- **qa-gate log ไม่มีหลักฐาน PASS เมื่อ turbo cache hit (#600)** — script `verify`/`test` ที่เรียก
  `turbo` (ตัดสินจากข้อความ script) ได้ `-- --output-logs=full --force` เสมอ
- **done note นับ "ไฟล์ที่แตะ" ผิดบน shared tree (#601)** — ตัดไฟล์ที่ pane อื่นในโปรเจคเดียวกัน
  แตะช่วงเดียวกันออก; snapshot ตอน assign หาย → diff กับ baseline ว่างพร้อม caveat แทน "ตรวจไม่ได้"
- **auto scope จัด deep ผิดจากคำในบริบท (#602)** — อ่าน signal เฉพาะส่วน "ทำ" (ตัด heading
  ข้อเท็จจริง/หลักฐาน, backtick, ประโยคหลัง "ห้าม"); ≥2 หมวดต่างกันยัง deep; `--scope` ที่ระบุชนะเงียบ
- **แจ้งเตือนซ้ำต่อ 1 done (#604)** — done→closing ส่ง notice เดียว; digest ที่ซ้ำเดิมทุกรายการไม่ส่ง

## [v2.1.7] - 2026-09-14

### Fixed (แก้)

- **`reviewer --mode e2e|ui` (qa/critic) spawn provider ที่ Settings มองไม่เห็น/แก้ไม่ได้ (#590)** —
  root cause: dispatch ยัง spawn ด้วย role name ดิบ `qa`/`critic` แล้ว provider/model/effort
  resolve ตรงจาก key `qa`/`critic` ใน `routing.json`/`role-models.json` เอง แต่ roster ของ
  Settings → Providers & Roles โชว์แถวเดียวสำหรับ checker ที่ active (`reviewer` บนทุก built-in
  preset ตั้งแต่ #513) — `critic` ไม่เคยมีแถวของตัวเองเลยไม่ว่า preset ไหน (`CHECKER_ROLES` ไม่มี
  `critic`) ค่าเก่า/ค้างของ `qa`/`critic` เลยรันจริงโดยที่ user แก้ผ่าน UI ไม่ได้ (repro จริง: global
  `qa=gemini` ค้างจากก่อน #513 ทับ `reviewer=codex` ของโปรเจค ทำให้ `takkub assign --role qa`
  รัน gemini ทั้งที่ Settings โชว์ reviewer=Codex) — เพิ่ม `team_preset.settings_role_for(role,
  project)` (เดียว, ใช้ซ้ำทุกจุด) แปลง `qa`/`critic` → `reviewer` ก่อน resolve provider/model/effort
  ใน `spawn_engine.spawn()` (5 call sites) และ `orchestrator._assign_dispatch` เว้นแต่ custom preset
  เลือก `checker="qa"` ตรงๆ (แถว QA ของตัวเองยังใช้ได้ปกติ) — ไม่ลบ/ย้ายค่าเก่าใน
  `routing.json`/`role-models.json` (V2 ไม่ลบข้อมูล) แค่ไม่ใช้เมื่อ roster ไม่แสดง; `qa#N` shard
  ใช้กติกาเดียวกัน (base role ผ่าน `_split_shard` ก่อนอยู่แล้ว)
  - **ทำให้เห็นชัด (ไม่ต้องเดา):** (A) pane/tab label ของ qa/critic แสดง `Reviewer · e2e`/`Reviewer
    · ui` แทน `QA`/`Design Critic` เปล่าๆ (shard: `Reviewer · e2e #2`) — คงชื่อ `QA` เดิมถ้า
    preset เลือก `checker="qa"` จริง — `team_preset.pane_display_label()`, wired เข้า
    `main_window._ensure_teammate_pane` + `headless_window._ensure_teammate_pane` (internal role
    name/ledger/events/MCP policy ไม่เปลี่ยน, display เท่านั้น); (B) แถว Reviewer ใน Settings → Roles
    & ตำแหน่ง มีคำอธิบายรอง "ใช้กับทุกโหมด: ตรวจโค้ด · ทดสอบหน้าเว็บ (QA/e2e) · ตรวจ UI (Critic/ui)";
    (C) ถ้ามีค่าเก่าของ qa/critic (global หรือโปรเจคนี้) ที่ตอนนี้ไม่ถูกใช้ Settings โชว์บรรทัดเล็กใต้
    แถว Reviewer บอก provider/model จริงที่ค้างอยู่ (`team_preset.stale_legacy_role_configs()`,
    read-only ไม่ลบอะไร); (D) `takkub assign --role qa|critic` หรือ `--role reviewer --mode
    e2e|ui` พิมพ์บรรทัดผลลัพธ์บอกตรงๆ ว่า resolve ยังไง เช่น `qa = reviewer --mode e2e · provider
    codex (ตามแถว Reviewer)` และ event `assign`/`assign_plan` มี field ใหม่ `provider_source`
    (`reviewer_row` | `own_row` | `override`)
  - docs: `docs/lead/patterns.md`/`docs/lead/cli-reference.md` ตัวอย่างเปลี่ยนเป็น `--role reviewer
    --mode e2e|ui` เป็นฟอร์มหลัก (`--role qa`/`--role critic` ยังใช้ได้เป็น deprecated alias ตาม
    #513) · `lead_context.py`/`pipeline_executor.py` prompt text อัปเดตให้สอดคล้อง (branch ที่
    checker เป็น `qa` จริงๆ — custom preset — ยังคงใช้ `--role qa` ตรงๆ ถูกต้องอยู่แล้ว ไม่แตะ)
  - **multi-provider gap:** fix นี้เป็น cockpit-side routing ล้วน ไม่ผูกกับ provider ใดเป็นพิเศษ
    ใช้ได้เหมือนกันทุก provider (claude/codex/gemini-agy/opencode/kimi/cursor) — แต่ pane ที่รันบน
    provider ที่ไม่มี hook เข้า cockpit เอง (codex/gemini-agy/opencode/kimi/cursor ทุกตัว ต่างจาก
    claude ที่มี Stop hook) รับรู้ผลลัพธ์ข้อ D ได้แค่ผ่านข้อความ prose ใน argv/system-prompt เท่านั้น
    ไม่มีทางบังคับ/ตรวจสอบทาง mechanism เดียวกับที่ #588 ระบุไว้สำหรับ scope/test/busy-machine gate

## [v2.1.6] - 2026-09-13

### Fixed (แก้)

- **watchdog เตือน "Lead อาจค้างจริง" ผิดตอน Lead ว่างจริง (#588)** — root cause สองจุด: (1) Lead's
  Stop hook มาถึง orchestrator แต่ไม่เคย stamp `last_turn_end_ts` เหมือน teammate เพราะโค้ด return
  ก่อนถึงจุด stamp ตอนนี้ stamp ให้แล้ว (ไม่เปิด done-gate ให้ Lead เหมือนเดิม) และ `_check_stale_markers`
  ยกเว้น pane ที่ output ล่าสุดมาก่อน/ใกล้ stamp นี้ (ไม่นับ pane นั้นว่า marker จับไม่ได้เลย) — ใช้ได้กับ
  claude เท่านั้น เพราะมีแค่ claude ที่มี Stop hook (codex/gemini-agy/opencode/kimi/cursor ยังพึ่ง
  text-marker table เดิม, gap ระบุไว้ในโค้ด); (2) composer chrome ของ claude เปลี่ยนไปไม่มีเส้นขอบล่าง
  อีกต่อไป (`_is_claude_empty_composer` เดิมต้องการ border/❯/border) ตอนนี้รู้จักรูปแบบ border → ❯ ว่าง →
  (แถวว่าง) → แถว footer chrome ด้วย พร้อมแก้ tail-window ให้ตัดแถวว่างท้ายจอก่อน (ของเดิมหลุดถ้ามีแถวว่าง
  ท้ายจอเกิน 6 แถว) — เพิ่ม `PtySession.ready_diagnostics()` + field `diag`/`checks`/`last_turn_end_age_s`
  ใน event `ready_marker_nudge_result`/`ready_marker_stale_prolonged` ให้เห็นสาเหตุตรงๆ ครั้งหน้า
- **เทส maintenance/`check_lead_noise` ล้มหลอกบนเครื่องที่รัน cockpit dev+prod พร้อมกัน (#589)** —
  `maintenance._other_cockpit_events_log` เดิมชี้ไปไฟล์จริงนอก `tmp_path` ของเทส ตอนนี้ conftest
  autouse patch ให้คืน `None` เป็นค่าเริ่มต้นเสมอ (เทสที่ต้องการ "other log" จริงยัง override เองได้)
- **`_cross_process_wheel_lock` ค้างถาวรถ้า worker ตายกลางทาง (#589)** — เจอจริง lock ค้าง 54 ชม.
  ข้าม CI run ตอนนี้ lock ไฟล์ที่เก่ากว่า 900s ถูกมองว่าถูกทิ้งร้างแล้ว ลบแล้วลองใหม่ทันทีแทนที่จะรอ
  timeout ทุกรอบ และเขียน pid+เวลาไว้ในไฟล์ lock เพื่อ debug ครั้งต่อไป

## [v2.1.5] - 2026-09-13

### Fixed (แก้)

- **guard ของ Lead ปฏิเสธเมื่อตัวเองพัง (fail-closed)** — เดิมถ้าตัวตรวจ Edit/Write ของ Lead error
  ระบบจะปล่อยผ่าน และตรวจพบว่า deny-list ที่เชื่อกันว่ากันไว้อีกชั้น (`render_lead_settings`) ไม่เคยถูกใช้จริง
  (pane รันด้วย `--dangerously-skip-permissions`) ตอนนี้ deny + บันทึก event `pane_guard_error` และถอด
  โค้ด deny-list ที่ตายแล้วออกทั้งสาย
- **งานหายเงียบเมื่อ assign role เดียวกันในวินาทีเดียว** — ไฟล์ handoff ชื่อ `HHMMSS-role.md` ชนกัน
  ใบหลังเขียนทับใบแรกโดยไม่มี error ตอนนี้ใช้ microsecond + เปิดไฟล์แบบห้ามทับ + retry
- **เพดานการแก้ไฟล์ของ Lead** รีเซ็ตเฉพาะตอนเริ่ม session ใหม่ (`/clear`, resume, auto-compact
  ไม่รีเซ็ตอีก) · ไม่นับไฟล์ที่ไม่ใช่ source (`*.md`/`*.txt`, runtime ของ cockpit, ไฟล์นอกโปรเจค) ·
  เช็คหมวด deep ก่อนข้อยกเว้น เพื่อไม่ให้ `package.json`/lockfile/CI ระดับ repo หลุด
- **busy-machine gate ใช้งานได้จริง** — เดิมเงื่อนไข RAM/CPU อ่าน snapshot ที่สดพอเพียง ~17% ของเวลา
  ตอนนี้มี `runtime/machine-state.json` เขียนตอน pane เปลี่ยนสถานะ + heartbeat
- **UI ค้างจากการเขียน snapshot** — ย้ายการวัด governor และเขียนไฟล์ออกจาก main thread
- **กฎ qa-gate ตามขนาดงานใน batch** คำนวณจากโค้ดจริงแล้ว (`task_ledger.batch_max_scope`) แทนการอ่าน
  จากเอกสาร · `qa-gate --auto` และ `takkub ma` แสดงเหตุผล
- root `CLAUDE.md` ยังสั่งทุก pane ให้ "เขียนเทสกันถอย" ขัดกับกติกา #585 — แก้ให้ตรงแล้ว
- ready marker ของ claude: footer ที่มี `Press up to edit queued messages` ไม่ถูกมองว่ายุ่งอีก
- คำเตือน "--provider/--model/--effort ไม่มีผล" ยิงเฉพาะเมื่อค่าที่ขอต่างจากที่ pane รันอยู่จริง
- เทสที่ล้มเฉพาะเครื่องที่รัน cockpit อยู่ (pane ส่ง `TAKKUB_STORAGE_ROOT` ต่อลงเทส) แยกออกจาก
  config ของเครื่องแล้ว

### Changed (เปลี่ยน)

- เพิ่ม pre-commit hook `pytest --collect-only` — จับไฟล์เทสที่ import ของที่ไม่มีอยู่ก่อนถึง CI
  (2.1.4 เสีย CI ไป 3 รอบเพราะเรื่องนี้)

### Known gaps (ยังไม่ปิด)

- watchdog ยังเตือน "Lead อาจค้าง" ได้ผิดเมื่อ Lead หยุดรอนาน (~20 นาที) ทั้งที่ footer ตัดสินว่า ready
  ได้ถูกต้อง — ต้นเหตุอยู่ในตัวจับ marker ค้าง (#588)
- เทส `check_scope_effort` ล้มหลอกบนเครื่องที่รัน cockpit dev และ prod พร้อมกัน เพราะไปอ่าน events.log
  ของ cockpit อีกตัว (#589) — ไม่กระทบผู้ใช้ CI ผ่านปกติ

## [v2.1.4] - 2026-09-13

### Added (เพิ่ม)

- **Scope budget (#585)** — ทุก task มี "ขนาดงาน" ติดไปด้วย: `tiny` / `normal` / `deep`
  ตีจากโจทย์อัตโนมัติ หรือระบุเองด้วย `takkub assign --scope`, `assign` พิมพ์ขนาด+เหตุผล
  กลับมาทุกครั้ง และฉีด budget block เป็นบรรทัดแรกของ task ที่ pane ได้รับทุก provider
- `takkub lead-edits [--reset]` — ดู/ล้างตัวนับ Lead direct-edit ต่อโปรเจค
- Metric ลง `events.log` + section ใหม่ใน `takkub ma`: `scope_assigned`, `scope_override`,
  `test_files_written`, `task_wall_time` (audit log อย่างเดียว ไม่ยิง notice หา Lead)

### Changed (เปลี่ยน)

- **pane ต้อง "ทดสอบของจริง" ไม่ใช่ "เขียนไฟล์เทส"** — ถอนข้อบังคับ #478 ("ทุกงานที่แตะ logic
  ต้องมีเทสกันถอยในดิฟฟ์เดียวกัน") ออกจาก role file 17 ใบ + `docs/roles/common.md`; เขียนไฟล์เทส
  ใหม่เฉพาะ scope=deep, แก้ bug ที่เคยหลุด, หรือ Lead สั่ง · งาน UI (หน้าตา/CSS/layout/copy)
  ห้ามเขียนไฟล์เทสเลย และห้ามสร้าง snapshot/visual-regression suite ใหม่
- `qa-gate` ผูกกับขนาดงานใน batch: batch ที่มีแต่ tiny/normal ไม่ต้องรัน gate
- `takkub assign` = auto-fire รายงานบรรทัดเดียว; propose+confirm เหลือ 3 กรณี (irreversible /
  ต้องใช้ความรู้ที่มีแต่ user รู้ / 2 ทางเลือกที่ผลต่างกันมาก) · fix loop ยิงเองได้ไม่เกิน 2 รอบต่อเรื่อง
- Lead แก้ source เองได้เมื่อเป็นงานจิ๋ว (≤ 2 ไฟล์, ≤ 15 บรรทัดต่อครั้ง, สะสม ≤ 30 บรรทัด,
  ไม่ใช่หมวด schema/auth/security/infra) บังคับด้วย PreToolUse guard บน Edit/Write ที่นับบรรทัดจริง
- `pane_guard` ปฏิเสธ full suite / `qa-gate` เมื่อ scope=tiny และปฏิเสธ build/suite เมื่อเครื่อง
  ไม่ว่าง (มี pane อื่นทำงาน หรือ RAM/CPU เกินเพดาน) — ยกเว้น pane `shell` ที่ user พิมพ์เอง
- `ui_evidence_gate` ผ่อนตามขนาดงาน: tiny ใช้ 1 screenshot, diff css/ข้อความล้วน ≤ 20 บรรทัด
  ไม่ต้องแนบภาพ
- `docs/lead/role-and-workflow.md` 12.6k → 3.97k token (แยกเป็น 11 ไฟล์ย่อยใต้ `docs/lead/`,
  ย้ายไม่ลบ) + guard test กันโตกลับและกันหัวข้อสำคัญหาย

### Fixed (แก้)

- **#586** `takkub send` เคยยกเลิก delivery ของ assign ที่รออยู่ในคิวทั้งใบเงียบๆ — งานหายจริง
  โดย Lead ไม่รู้ตัว (รู้ได้เฉพาะขุด `events.log`) ตอนนี้ send ไม่ cancel task delivery,
  มีการแจ้ง Lead เมื่อ cancel และโชว์ใน `takkub messages` / inbox
- เพดาน Lead direct-edit เคยรีเซ็ตทุกครั้งที่ assign สำเร็จ (Lead ทำหลายสิบครั้งต่อ session)
  ทำให้เพดานสะสมไร้ผล — เหลือรีเซ็ตตอน SessionStart กับคำสั่ง `lead-edits --reset`
- classifier เคยตีคำ trust-boundary (password / privilege / OTP / 2FA / rate limit /
  "skip signature verification") เป็นงานจิ๋ว — ตอนนี้เป็น deep; ส่วนศัพท์ที่กำกวมในโปรเจคเอง
  (admin / role / session / token) ใช้ compound pattern เพื่อไม่ให้ "ปุ่มปิด session" กลายเป็น deep
- `.json` / `.yaml` / `.csv` / `.xml` ไม่ถูกนับเป็นไฟล์ "style/text" อีก (runtime อ่านจริง)
- budget block เคยดัน task สั้นทุกใบข้ามเกณฑ์ `TASK_HANDOFF_THRESHOLD` จนถูกส่งเป็น pointer
  "ไปอ่านไฟล์" แทนการ paste ตรง (เพิ่ม hop + token ต่อ assign) — วัดจากเนื้องานจริงแล้ว
- `_get_git_diff_numstat` ใส่ `encoding`/`errors`/`creationflags` ตาม repo subprocess guard

### Known gaps (ยังไม่ปิด — #587)

- busy-machine gate อ่าน snapshot ที่เขียนทุก 180 วิ แต่ถือว่า stale ที่ 30 วิ → เงื่อนไข
  RAM/CPU ทำงานจริงราว 17% ของเวลา (เงื่อนไข "มี pane อื่นทำงาน" ยังทำงานปกติ)
- กฎ "gate ตาม scope สูงสุดของ batch" ยังเป็นข้อความในเอกสาร ไม่มีโค้ดคำนวณให้

## [v2.1.0] - 2026-09-11

The 2.1.0 storage migration (#504) passed ten acceptance-review rounds (`docs/audit/2026-09-10-504-acceptance-review.md`, round 10: "releasable: yes") and three full rehearsals on a copy of a production data home (244,659 files): apply 4.5–13 min, `restore-v1` 4–7 min, no user file lost, and a git-archived 2.0.8 boots on the restored store. The boot flow and migration wizard (#574) passed six UI review rounds against the approved mockup.

### Added (เพิ่ม)

- Boot flow after an update (#574): a provider-update screen lists every CLI provider with its installed and latest version and lets you choose per provider (update / keep current; the answer can be remembered), an automatic pre-migrate backup runs before any migration step, and a five-screen migration wizard shows the phase, per-file progress, ETA and a structured log. Headless / npm users get the same flow as `takkub migrate run --providers ask|all|none|<csv> [--remember] [--yes] [--json]` (one JSON object per line with `--json`).
- Pre-migrate backup (`backups/pre-migrate-<timestamp>/`) copies only the entries the ladder can overwrite, merge or delete (moves are protected by the write-ahead log); `takkub migrate plan` reports the estimated size and warns above 500 MB / 20,000 files.
- `takkub migrate restore-v1` restores every item recorded in the pre-migrate backup as well, re-stamps the version marker and mirrors domain targets back so a 2.0.x build validates on the restored store.

### Changed (เปลี่ยน)

- Installed storage promotes the contents of `DATA_HOME/v2/` into the domain directories directly under `DATA_HOME`. Retired V1 entries are copied, verified with SHA-256, and archived in `backups/v1-archive-<timestamp>/`. Archives have no automatic expiry or cleanup.
- Migrated model and routing domains use their V2 targets directly. The project registry uses `projects/registry.json` after migration. `TAKKUB_V2_AUTHORITY` no longer selects a storage layout; `takkub doctor --storage-layout` warns when the retired variable is set.
- Boot migration state lives in `system/auto-migrate-state.json`; Core V2 settings use `config/core-v2-settings.json` on installed builds. Source/dev checkouts retain a nested `v2/` layout and skip automatic physical migration.
- `takkub migrate restore-v1 --list` lists archive timestamps. `--archive <timestamp>` selects one generation; without a selector, restore processes generations oldest first. Restore copies archives back and retains the archived files. Existing destination data is backed up under `runtime/core/migration_backups/`.

### Upgrade and downgrade (อัปเกรด / ย้อนเวอร์ชัน)

- **Upgrade 1.x through a supported 2.0.x release first.** Boot and validate 2.0.x before installing the approved 2.1.0 release. Direct 1.x → 2.1.0 is not the supported route in this guide.
- **Downgrading below 2.1.0 requires `restore-v1` before installing the older version.** Close all instances and panes using the data home, back up the current data separately, and use the still-installed 2.1.0 CLI to restore and verify the intended archives before installing 2.0.x.
- Read the [2.1.0 migration guide](docs/v2/2.1.0-migration-guide.md) for generation selection, relocation, collision backups and verification limits.
- Known limitations carried to 2.1.1: after a `restore-v1`, a second 2.1.0 apply on the same store does not emit the phase-3 (validate) progress events (#576); `restore-v1` is 3–5× slower than apply on macOS/Linux because of its fsync policy (#577); on a restored store the 2.0.x mirror of `version.json` and the 2.1.0 bookkeeping file under `runtime/core` are re-synced by the 2.0.x boot ladder itself.

## [2.0.8] - 2026-09-10

### Changed (เปลี่ยน)

- **[#513] ยุบ role ตัวตรวจ: `reviewer` เดียวรับโหมด code|e2e|ui แทน qa+reviewer+critic** — routing (`routing_planner.resolve_role_alias`) แมป `qa`→`reviewer/e2e`, `critic`→`reviewer/ui` พร้อม deprecation note · role file `qa.md`/`critic.md` ยังใช้ได้ครบ (alias ≥1 release) แค่แปะ banner ชี้ไป `reviewer.md` · Settings → Roles & ตำแหน่ง เหลือ 5 ตำแหน่ง (frontend/backend/mobile/devops/reviewer + custom) แยก provider ออกเป็น section "สมองเสริม" · preset ทีมเต็ม/คู่/อัตโนมัติ ใช้ `reviewer` เป็น checker · **ยังไม่มี `--mode` เป็น flag จริงของ `assign`** — runtime dispatch ยังผูก string `qa`/`critic` (ติดตาม #561)
- **[#514] ชนโควตา → reroute ไป provider อื่นทันที แทน park รอ reset** — `limit_autoresume._reroute_or_park` ปิด pane ที่ชนแล้ว respawn role เดิมบน provider ถัดไปที่ว่าง (ลำดับ claude→codex→gemini→kimi→opencode→cursor ข้ามตัวที่ปิด/ไม่ได้ติดตั้ง/ยังไม่ reset) ส่ง task+progress note ต่อให้ · จำ `quota_reset_at` ต่อ provider ใน `provider-quota.json` (global scope ยังไม่ใช่ layout #504) + notice Lead 1 บรรทัดตอน reroute และตอน provider กลับมา · `takkub assign --distinct-from <role>` กัน cross-check pair reroute ไปโมเดลเดียวกับคู่ · role ที่ตัวตนคือ provider (codex/gemini/…) ไม่ reroute · park ยังเป็น fallback สุดท้าย (`park_fallback_enabled()` default เปิด — Settings toggle ติดตาม #562)

### Fixed (แก้)

- **[#513] `takkub assign --role qa` ถูก team preset บล็อกทุก built-in preset** — เจอจาก live-test หลัง merge: `can_spawn()` เช็ค `cfg["checker"] == "qa"` แต่ default checker ย้ายเป็น `reviewer` แล้ว → ผ่าน `resolve_role_alias` ให้ qa นับว่าตรง checker `reviewer` ด้วย (critic/custom checker=qa ไม่กระทบ) + เทสยิงผ่าน `can_spawn()`/`assign()` จริง
- **[#516] idle-pane reuse** — ตรวจแล้วว่า `assign` ซ้ำเข้า pane ที่ยัง alive ในสถานะ done paste เข้า session เดิมอยู่แล้ว (ไม่ boot ใหม่) ล็อกด้วย regression test · วัด skill ระดับ user ที่โหลดเข้าทุก pane ได้แล้ว (`doctor --boot-context`: 34 ตัวบนเครื่องนี้) แต่ **ยังไม่ gate** — lever เดียวที่มี (`--disable-slash-commands`) เป็น all-or-nothing จะพา skill ของ repo ตายด้วย (ออกแบบต่อใน #563)

## [2.0.7] - 2026-09-10

### Fixed (แก้)

- **[#557, severity:high] `RuntimeError: wrapped C/C++ object of type QTcpSocket has been deleted`** ที่ `cli_server.py` `_reply()` — race ระหว่างไคลเอนต์ disconnect (Qt ลบ `QTcpSocket`) กับ reply ที่ค้างอยู่บน `_run_off_thread`/`_mainThreadCall` ยังพยายามเขียนกลับ socket ที่ถูกลบไปแล้ว — guard ด้วย try/except แล้ว log+drop แทน crash
- **[#558] `takkub spawn` (bare) ไม่ flush queued `send` messages** — `_launch_session` (spawn tail ของ shell/gemini/codex/…) ไม่เคย schedule `_flush_queued_no_pane_messages` ต่างจาก claude branch ทำให้ข้อความที่ queue ไว้ก่อน pane เปิดค้าง "รอ pane เปิด" ตลอดไปแม้ pane ready แล้ว — เพิ่ม flush ให้ตรงกันทุก provider
- **[#559] tab ค้างเป็น "empty slot" หลัง done แทนที่จะ auto-close** — `_close_if_same_session` (#537's live-child deferral) ปฏิบัติกับ `pane.session` ที่กลายเป็น `None` (agent process ออกเองหลัง done ก่อน timer จะยิง — `AgentPane._on_exit()` ทำแบบนี้เป็นปกติ) เหมือนถูก respawn ด้วย session ใหม่ แล้วเลิกปิด tab เงียบๆ ทั้งที่ยังเป็น close เดิมที่ค้างอยู่ — แก้ให้แยก "session หายไปเอง" (ปิดต่อตามเดิม) ออกจาก "respawn ด้วย session ใหม่จริงๆ" (ยกเลิกตามเดิม) ด้วย identity check ที่รองรับ `None`
- **[#560] done-report digest ซ้อนข้อความ "ตรวจไม่ได้ (ตรวจไม่ได้ ...)" ในโปรเจคที่ไม่ใช่ git repo** — classify "cwd ไม่ใช่ git repo เลย" ครั้งเดียวตอน `assign()` (แยกจาก git repo จริงที่แค่ HEAD ยังไม่เกิด) แล้วพิมพ์บรรทัดเดียวสะอาด "ไฟล์ที่แตะ: n/a (non-git project)" แทน — persist ข้าม cockpit restart ด้วย
- **[#554] done-close รอ subprocess ค้างเต็ม 15 นาทีแม้เป็นแค่ orphan shell ที่ไม่มีวันจบเอง** — เพิ่ม idle-detection: children มี CPU time เท่าเดิม 2 poll tick ติดกัน + PTY เงียบครบ `DONE_CLOSE_IDLE_CHILD_THRESHOLD_S` (20s) → ปิดทันทีแทนรอครบ grace เดิม งานจริงที่ยัง active (CPU เปลี่ยน/มี output ใหม่) ยัง defer เหมือนเดิมไม่เปลี่ยน threshold
- **[#534] เพิ่ม diagnostic log ที่จุดตัดสินของ stuck-pane watchdog** (ยังไม่ใช่ fix ตัว logic เพราะไม่มี events.log ของ incident เก่าให้ฟันธง) — log ทุกครั้งที่ pane ถูก classify เข้า `is_blocked_on_tty_prompt` branch และทุกครั้งที่ grace timer ของ `_defer_stuck_recover_for_live_children` reset เป็น 0 ครั้งหน้าเกิดซ้ำจะมีหลักฐานจริงตัดสินได้ทันที

## [2.0.6] - 2026-09-09

### Fixed (แก้)

- **[live e2e ของฟีเจอร์ optional roles ใน 2.0.5]** preset "อัตโนมัติ" เผลอเปิดตำแหน่งเสริมทั้ง 5 (tester/analyst/designer/docs/security) เป็น default ทั้งที่ตั้งใจให้ปิด (#555) · preset "กำหนดเอง" ปิด toggle แล้วไม่บันทึก ค้าง state เก่า เปิด Settings ใหม่ toggle เด้งกลับมาเปิด (#556)

## [2.0.5] - 2026-09-09

### Added (เพิ่ม)

- **เปิดใช้ตำแหน่งเสริมได้จาก Settings** — tester/analyst/designer/docs/security ตอนนี้โชว์เป็นแถว toggle ได้ในหน้า Settings → Roles & ตำแหน่ง (ปิดอยู่โดย default ทุก preset รวม "ทีมเต็ม") และเลือกได้เป็น hop ในหน้า Pipeline builder ด้วย — เดิมมีแต่ `.claude/agents/<name>.md` ใช้ได้เฉพาะทาง `takkub assign --role <name>` ตรงๆ เท่านั้น

## [2.0.4] - 2026-09-09

### Fixed (แก้)

- **[auto] RuntimeError @ settings_usage.py:417** (#550, #553) — crash จริงบน user's เครื่อง ทั้ง Windows (2.0.2) และ macOS (2.0.3): กด Refresh หน้า Usage ตอน background import thread ถูก Qt ลบไปแล้ว (deleted-object race เดียวกับ #526) — self-heal แล้ว
- **มือถือ PWA — เมนู Usage ใหม่แทนปุ่มบนหัว** — แก้ความเข้าใจผิดจากรอบก่อน (ที่ถอด usage-chip ออกทั้งก้อนไปด้วย ทั้งที่ user ต้องการแค่เอาตาราง token เป็นล้านออก): เพิ่มแท็บล่าง "Usage" (เหมือน Projects/Pulse) มี 2 แท็บย่อย — "เหลือ" (การ์ด quota/rate-limit ต่อ provider) และ "ภาพรวม" (สรุป turns/tokens ต่อ provider แบบง่าย ไม่ breakdown ลึก)
- **#549 follow-up ที่ 2** — gemini usage cache-file fallback path ไม่มี dedup เลย (จุดเดียวกับ #551 แต่คนละ code path) แก้ด้วย shared helper เดียวกัน

## [2.0.3] - 2026-09-09

### Fixed (แก้)

- **#549 follow-up** — Settings→Usage หน้า gemini ยัง dedup ไม่ครบ (พบจาก live e2e หลัง 2.0.2 ออก): key ที่ใช้รวมแถวต้องเท่ากันเป๊ะ (floating-point) ทำให้ bucket ที่เป็น quota tier เดียวกันจริงแต่มี epsilon drift เล็กน้อยไม่ถูกรวม — ปัดเศษ fraction ให้ตรงกับความละเอียดที่แสดงผลจริงก่อน key + ตัด resetTime เหลือระดับนาที

## [2.0.2] - 2026-09-09

Reliability sweep — 20 issues closed today, all from real repro cases hit during normal use (no synthetic/hypothetical reports). Every fix has a regression test proving the failure before the fix and the pass after. Excludes the 2.1.0-scoped epics (#504, #508, #513, #514, #516), which stay deferred per the roadmap, and #534 (a genuine open follow-up waiting on external log evidence).

### Fixed (แก้)

- **Cockpit UI redesign — Apex Slate/Titanium** — พาเลทใหม่ทั้งแอพ (indigo primary), semantic status colors, role-colored pane border, ตัวอักษรใหญ่ขึ้น, "Team"→"Roles" rename ทุกจุด, dialog ทุกบานสืบทอดธีมแอพแล้ว (แก้ white-bleed), ถอนปุ่ม Usage/Team-preset ที่ไม่ได้ขอออกจาก mobile PWA
- **New optional `tester` role** — รันเทสแทน role อื่นเพื่อรวม CPU/RAM contention เป็น pane เดียว, opt-in ต่องาน ไม่บังคับ
- Pane viewport เป็นจอว่างเปล่าทั้งที่ process ทำงานจริง หลัง respawn ซ้ำหลายรอบ (#535) — QWebEnginePage lifecycle transition หลุดเงียบ ไม่มี retry
- `takkub worktree merge` รายงาน "merged" ทั้งที่ HEAD ไม่ขยับจริง (#527), false "done แต่ไม่มี commit" alarm ทั้งที่ merge ไปแล้ว (#536), cleanup ล้มเหลว WinError 32 ทิ้ง worktree ค้าง (#539), `--orphans` ลบ worktree ที่ยังใช้งานจริงโดยไม่ถาม (#547), pane_guard บล็อก checkout/reset แม้ในผ worktree ของ pane เอง (#545), เพิ่ม `assign --base <ref>` กำหนด base ตอนสร้าง worktree ได้ (#544)
- pane close หลัง done ฆ่า subprocess ที่ยังวิ่งอยู่ทันที (#537), pane ตายหลัง banner แล้วงานหายเงียบไม่ retry (#540), spawn ถูก hold เพราะ overload แบบเงียบไม่แจ้ง Lead (#543), `takkub wait` ถูก interrupt จาก notification ของ Lead เอง (#548), BLOCKED-credential template จับผิดประเภททับรายงาน code bug จริง (#538)
- watchdog เข้าใจผิดว่า pane ค้างหลังเครื่อง sleep/wake (#520), task state หายหลัง cockpit restart ที่ไม่ graceful (#532), pane_guard เพิ่มกฎบล็อก raw full-suite test command (#528), qa-gate preflight เช็ค test DB ก่อนรัน (#529), `takkub wait --role` หลาย role ไม่ fail ทั้งก้อนเมื่อ role หนึ่งปิดไปแล้ว (#524)
- `user_profile` กลืน OSError เงียบตอนชน Windows file lock (#518), `usage_ledger` PermissionError ไม่ถูก handle บน Windows lock race (#533), macOS PtyProcessError จาก waitpid ECHILD race (#511), Gemini CLI feedback/survey prompt บล็อก pane ค้างรอ input (#509)
- `takkub status`/`tail` เพิ่มดู transcript ของ pane ที่ exited แล้ว + strip spinner animation frames (#541, #542), Settings→Usage หน้า gemini โชว์แถวซ้ำ 25+ แถวแทนที่จะ consolidate (#549), Lead noise จาก worktree-spawn/proposal ซ้ำซ้อน (#519), done digest project attribution ผิดสำหรับงานข้ามรีโป + dirty-files noise (#546)

## [2.0.1] - 2026-09-08

หลักของรอบนี้ (user directive): **"V2 ทำทุกอย่างแยกให้ชัดเจน อ่านง่าย"** — ตัวเลือกที่ค่าถูกมีค่าเดียวไม่ใช่ตัวเลือก, ตัวเลขที่โชว์ต้องเป็นของจริงจาก provider, เอาออก = ถอน dead code ทั้งสาย · batch นี้ผ่าน cross-review 3 รอบ (reviewer claude + gemini) — HIGH ที่เจอทั้งหมดแก้ก่อนปล่อย (`docs/audit/2026-09-07-batch-2.0.x-review-*.md`)

### Added (เพิ่ม)

- **โหมดสว่าง (#506)** — theme token 2 ชุด (dark/light) ใน `cockpit_theme`, Settings → General เลือก ตามระบบ/สว่าง/มืด มีผลทันที (Windows registry + macOS `defaults` detection) · terminal pane คงมืดเสมอโดยตั้งใจ · แถบ project/task ที่วาดค้างครบ 100% หลัง restart
- **หน้า Accounts หน้าเดียวทุก provider (#505)** — แทน Users + Accounts & Pools: provider เป็นแถว บัญชีเป็นการ์ด (สถานะ login · plan จาก credential จริง · ใช้กับโปรเจคไหน) เพิ่มบัญชีแค่ตั้งชื่อ ปุ่ม login เปิด pane จริง · provider ที่ยังแยกบ้านไม่ได้แสดงเป็น gap พร้อมเหตุผล · ปุ่ม 🏁 End Session + สวิตช์ plan Pro/Max ถอด (dead code ถอนครบ) แทนด้วยป้าย plan อ่านอย่างเดียวของบัญชีที่โปรเจคใช้
- **Usage report ของจริง (#507)** — ledger สะสม token ส่ง/รับจริงต่อ turn จาก usage block ของ provider (claude/codex/opencode; gemini/kimi/cursor = "นับไม่ได้" ไม่ประมาณ) แยก provider→บัญชี→model + % โควตาที่ provider หักจริง (บันทึกจาก poll เดิม ไม่เพิ่ม request) · `takkub usage [--days|--month|--provider]`, `takkub usage import --provider p --source DIR` (อ่านอย่างเดียว ย้ายเครื่องได้), `TAKKUB_USAGE_LEDGER_DIR` · หน้า Settings → Usage (sparkline, ตาราง) + ลิ้นชัก Usage บนมือถือ (`GET /api/usage/history` อ่านอย่างเดียว off-thread) · rtk saved โชว์แยกป้ายใน CLI เท่านั้น
- **Team preset — ขนาดทีมต่อโปรเจค (#512)** — ทำเอง / คู่ / ทีมเต็ม / custom / อัตโนมัติ เลือกที่ chip "ทีม" บน status bar, Settings → ทีม&ตำแหน่ง, หรือมือถือ (`/api/team-preset`) · preset ครอบของเดิม (rolesEnabled + template + exec-mode) และฉีด policy block เข้า prompt ของ Lead ทุก provider · `takkub team status|set|suggest|clear-override`, `assign --team <preset>` ต่องาน (Lead สั่งเองไม่ได้ — กันยกสิทธิ์ตัวเอง) · โหมดทำเอง = Lead แก้เอง ทดสอบเอง ไม่ spawn ใคร (บังคับที่ `spawn()` ครอบ restore/recovery/queue)
- **`takkub doctor --boot-context [--role]` (#516)** — วัดว่า pane เปิดมากิน context เท่าไหร่ต่อหมวด + baseline/ceiling ใน CI (ratchet: ห้ามโตกว่าเดิม) + `token_estimate` ถ่วงภาษาไทย (chars/4 เดิมต่ำกว่าจริง ~3.5×)
- **มือถือแสดงเวลาจริงของข้อความ (#517)** — history/SSE ทุก provider แนบ `ts` จาก transcript (claude/codex/opencode; ไม่มี = ไม่โชว์ ไม่ปลอม) แทนเวลาตอนวาด · V2 conversation store เก็บ `created_at` ของ codex/opencode ที่เคยหาย

### Changed (เปลี่ยน)

- **Settings 17 หน้า → 8 หน้า / 4 section ไม่มี ADVANCED (#515)** — General (ธีม · โหมดเครื่อง เงียบ/สมดุล/เต็มที่ แทนตัวเลข cap) · TEAM ทีม&ตำแหน่ง + Pipeline (Builder+Templates รวม) · TOOLS Tools (MCP+Plugins) + Skills (Catalog+Matrix) + Knowledge · ACCOUNT Accounts + Usage · ถอด Routing/Brain/Scheduler/Performance/Context Debug (status ย้ายไป `takkub doctor`) · New Role เป็น dialog · route เก่า redirect
- **ตัวเลือกที่ค่าถูกมีค่าเดียว → ค่าตายตัว (#515)**: V2 flags always-on (env `TAKKUB_V2_*=0` ยังเป็น escape hatch), exec-mode derive จาก team preset, rtk auto-detect จาก PATH, auto-resume เปิดเสมอ · `role-providers.json` ยุบเข้า `role-models.json` (migration ครั้งเดียว) · ไฟล์ store ที่เลิกใช้ย้ายเข้า `backups/` ไม่ลบ
- **สวิตช์ปิด role ใน Settings มีผลจริง (#510)** — assign/spawn/routing/pipeline/auto-chain ปฏิเสธ role ที่ปิดพร้อมเหตุผล, Lead เห็นรายชื่อ role ที่ปิดใน prompt + broadcast เมื่อสลับ
- **pane เปิดมาเบาลง (#516)** — role file ทุกตำแหน่งแยก core / on-demand (`docs/roles/<role>/`, −39..60%), CLAUDE.md root −54%, learned notes ต่อ role cap 1,500 chars, **pane ที่ไม่ใช่ Lead ไม่โหลด MEMORY.md ของ Lead อีก** (project-dir-name ต่อ role; session เก่ายัง resume ได้ผ่าน fallback) · Tools/Skills โชว์ต้นทุน token ต่อ plugin/skill
- **kimi มีบ้านแยกใน DATA_HOME (#103)** — `KIMI_SHARE_DIR` → `providers/kimi/default` (พิสูจน์กับ kimi-cli 1.50.0) · gemini/agy 1.1.27 ไม่มี knob (พิสูจน์แล้ว) · cursor ยังไม่ verify
- **`v1_only_write` exit gate (#502)** — `doctor --storage-layout` / `migrate validate` รายงาน writer ที่แตะ V1 โดยไม่ mirror (รวมกรณี mirror หายและ role-providers fan-out) — ข้อความบอกชัดว่าเป็น on-demand snapshot ไม่ใช่ monitor · ด่านก่อน 2.1.0 (#504)
- **Cockpit UI redesign — Apex Slate/Titanium (2026-09-08)** — พาเลทใหม่ทั้งแอพ (indigo primary แทน gold/มัสตาร์ดเดิม), semantic status colors (success/warning/error/info) แทน indigo ทับทุกจุด, role-colored border บน pane frame, ตัวอักษรใหญ่ขึ้นทั่วแอพ (เยอะสุดที่หน้า Roles), section "Team"/"Settings" เปลี่ยนชื่อเป็น "Roles" ทุกจุดที่ user เห็น (แก้ปัญหาชื่อซ้อนกับ Settings window เอง), dialog ทุกบานสืบทอด QSS ธีมแอพแล้ว (แก้ white-bleed ธีมมืด) — ตรวจสอบครบทั้ง dark/light ผ่าน e2e จริงบน dev cockpit

### Fixed (แก้)

- จาก cross-review รอบ 1–2 (ทั้งหมดมีเทส reproduce): endpoint มือถือ `usage/history` เคยเดิน path ออกนอก ledger และเขียน/ลบไฟล์ตอน GET · `rtk gain` subprocess + rollup วิ่งบน Qt main thread ทุกครั้งที่เปิด Settings/มือถือ · SettingsWindow ไม่เคยถูกลบ + QThread abort ตอนปิด · rollup ทับยอดประวัติ (30→10) และคูณ 2 ตอนขึ้นเดือนใหม่ · codex นับ cached token ซ้ำ (19,421→31,581) · import ซ้อนไม่มี lock · quota ของบัญชีชื่อถูกบันทึกเป็น default · OpenCode WAL ไม่ถูกจับ · JSON เสียรูปล้มทั้ง import · migration #515 รันซ้ำทับ role-models · ladder/v1_only_write ยังชี้ role-providers.json หลังยุบ (V2 routing ค้าง — boot ครั้งแรกหลังอัปซ่อมเอง ไม่ rollback) · `--team`/`team set` ยกสิทธิ์ Lead เองได้ · auto-chain ไม่รู้ preset · retheme ไม่ครอบ inline QSS · เทส Accounts ตกสุ่มจาก worker ไม่ถูก join
- Skills Catalog เปิดครั้งแรกบางทีเป็น blank canvas (#526 follow-up) · "+ New Role" dialog ปิดแล้วเปิด skill form ใหม่ครัช (RuntimeError deleted QVBoxLayout, #526) · `user_profile` add/remove_profile กลืน OSError เงียบตอนชน Windows file lock (#518) · `takkub worktree merge` รายงาน "merged" ทั้งที่ HEAD ไม่ขยับจริง (#527) · pane_guard ไม่บล็อกคำสั่ง test แบบเต็ม (#528) · worktree pane รายงาน done ทั้งที่ยังไม่ commit → auto-commit snapshot แล้ว propose merge (#525) · qa-gate ไม่ preflight เช็ค test DB ก่อนรัน คายเทส fail หลอกเวลา DB หาย (#529) · `takkub wait` fail ทั้งก้อนเมื่อ role หนึ่งปิดไปแล้ว (#524) · Lead noise จาก worktree-spawn/proposal ซ้ำซ้อน (#519) · macOS PtyProcessError จาก waitpid ECHILD race (#511) · CLI feedback/survey prompt (Gemini) บล็อก pane ค้างรอ input (#509)

### หมายเหตุอัปเกรด

- boot ครั้งแรกบน 2.0.1: auto-migrate ยุบ `role-providers.json`/`exec-mode.json`/`rtk-enabled.json`/`autoresume.json`/ตัวเลข performance เข้าที่ใหม่ (ของเดิมย้ายเข้า `backups/`) และ re-mirror `v2/config/routing.json` จาก role-models — `takkub migrate validate` ควรเขียวครบหลัง boot
- ไม่มี toggle exec-mode / rtk / auto-resume / V2 flags ใน UI อีก — ถ้าเคยตั้งไว้ ค่าถูกจัดให้เป็นค่าเดียวที่ถูกต้อง
- session ของ teammate ที่เปิดก่อนอัปยังหาเจอ/resume ได้ (fallback dir เดิม)

## [v2.0.0] - 2026-09-06

### Changed (เปลี่ยน)

- **`TAKKUB_V2_AUTHORITY` default flipped ON (#362)** — cockpit อ่าน `v2/` เป็น source of truth แล้ว (role/provider model pins, pane-tools/skill policy, projects registry, role-providers routing, custom roles, remote sessions, local-issues dedup ฯลฯ) หลัง soak drift-free หลายวันทั้ง dev+prod (parity IDENTICAL) V1 ยังอยู่ครบเป็น fallback — ไม่มีอะไรถูกลบ. **Escape hatch**: ตั้ง `TAKKUB_V2_AUTHORITY=0` (หรือปิด toggle ใน Core V2 Settings) กลับไปอ่าน V1 ทันที ไม่ต้องรัน migrate ใดๆ. **Rollback เต็ม**: `TAKKUB_V2_AUTHORITY=0` + `takkub migrate rollback` ลบ `v2/` ทิ้งทั้งหมดได้โดยไม่เสียข้อมูล เพราะทุก V1 writer เขียนไฟล์ V1 ตรงก่อนเสมอ (dual-write เป็นแค่ mirror). `migrate validate`/`doctor --storage-layout` รายงาน authority เป็น `v2` เมื่อ flag เปิดและ migrate แล้ว.

## [v1.6.34] - 2026-09-06

### Fixed (แก้)

- **worktree branch ชื่อ epoch-วินาที ชนกันตอน parallel fan-out (#494)** — assign `--isolation worktree` หลายตัวห่างกันไม่กี่ร้อย ms ได้ branch ชื่อวินาทีเดียวกัน → `git worktree add` fail → degrade เงียบเป็น shared cwd ตรงจุดที่ isolation จำเป็นที่สุด → แก้: `create()` retry ด้วยชื่อใหม่ epoch-ms + random salt (สูงสุด 5 ครั้ง เฉพาะ name-collision) ก่อนยอม fallback + notice บอกจำนวน pane ที่แชร์ tree อยู่ (`worktree_manager.py`, `orchestrator.py`) + tests
- **worktree digest นับ CRLF phantom เป็นไฟล์ค้าง commit (#496)** — Windows: `git status` โชว์ M แต่ diff จริงว่างเปล่า → ธง "ยังไม่พร้อม merge" หลอกให้ Lead ตรวจมือ + `worktree clean` KEEP ฟรี → แก้: `real_dirty`/`real_uncommitted_count`/`crlf_phantom` เช็ค `git diff HEAD --quiet` ก่อนนับ (fail-safe: probe พัง = ถือว่า dirty) wired เข้า done digest / merge proposal / clean / safe_remove / pane-close warning + tests
- **quota park หายเงียบเมื่อ cockpit restart (#495)** — wake timer + state อยู่แค่ใน memory → restart แล้ว park ไม่ถูกปลุกและไม่มีแจ้งเตือน → แก้: persist `reset_at`/`quota_provider` ลง progress marker, `_restore_parked_pane()` re-arm wake ตามเวลาเดิมตอน boot (reset ผ่านแล้ว = resend ทันทีพร้อม note, marker เชื่อไม่ได้ = resend + เตือน — ไม่มีทางหายเงียบ) · พ่วง: หมวด BLOCKED ใหม่ "precondition ผิด" (`classify_precondition_mismatch` — task spec ชี้เป้าผิดให้ Lead แก้ spec + re-assign ได้เลย ไม่ใช่ "รอเจ้าของ credential") + `worktree clean` ตรวจ patch-id ผ่าน `git cherry` ก่อน KEEP branch ที่ cherry-pick เข้า main ไปแล้ว + tests
- **`takkub wait` ยิงทันทีหลัง assign ได้ exit 2 "nothing to wait on" (#497)** — assign ack ก่อน dispatch จริง (staggered QTimer) → wait auto-detect ไม่เห็น role → แก้: `note_assign_queued()` stamp แบบ synchronous ตอน accept, `begin_wait` นับ role ที่เพิ่ง queue ภายใน grace 30s + tests
- **`takkub wait` โดน interrupt จาก terminal reply ที่มาช้า (#498)** — CLI redraw หลังตอบ remote message ยาวๆ (เกิน write-grace) หลุดไป stamp เป็น user input → wait ขาดทั้งที่ไม่มีใครพิมพ์ → แก้: `_is_post_inject_terminal_reply` เช็ค `pane._last_output_ts` (ทุก byte ที่ pty พ่น) เพิ่มจาก `last_write_ts` + tests
- **remote→lead delivery ack ไม่เคยถูก mark (#499)** — target ที่ตอบเร็ว round-trip กลับ ready prompt ก่อน verify chain เช็ค → 64/83 ค้าง "ส่งแล้วยังไม่ยืนยัน" ทั้งที่ถึงมือจริง → แก้: capture `write_baseline` ก่อนเขียน payload + fallback `last_output_monotonic > baseline` (pattern เดียวกับ task delivery #359, provider-agnostic) + tests
- **done evidence collector กวาด node_modules images (#500)** — pane npm-install playwright ใน exports scratch → icon ของ package ติดเข้า evidence list → แก้: `_find_evidence_files` ข้าม path ที่มี `node_modules`/`vendor` เป็น component (dup detection เป็น content-hash อยู่แล้ว #182 — ไม่ใช่ byte-size ตามที่สงสัย) + tests
- **qa done digest อ้าง HEAD ที่ไม่มีจริงใน repo (#501)** — reproduce เป๊ะไม่ได้ (ไม่มีจุด stamp HEAD ตอน spawn ใน repo) → กัน mechanism ที่เป็นไปได้: `_maybe_write_report` re-resolve `worktree_root` ตอนเขียนไฟล์จริง, stamp HEAD จาก checkout ปัจจุบัน + ธง "⚠ worktree drift" ในรายงานเมื่อ checkout ย้าย/หายกลางคัน + tests

## [v1.6.33] - 2026-09-05

### Added (เพิ่ม)

- **ปุ่มซูม font +/-/reset บน pane header** — คลิกได้ตรงๆ ไม่ต้องรู้ shortcut (Ctrl+wheel / Ctrl+0 ยังใช้ได้, persist ต่อ role ผ่านกลไกเดิม, ทุก provider)
- **`takkub assign --task-file <path>` / `takkub send --from-file <path>` / stdin `-` (#491)** — ส่ง task/ข้อความผ่านไฟล์หรือ stdin ข้าม shell interpolation ทั้งชั้น — backtick / `$()` / วงเล็บ รอด byte-for-byte
- **Settings model dropdown ดึง model สดจาก CLI (#493)** — `provider_model_catalog.py` reuse discovery ของ `provider_model_refresh` + cache ใต้ DATA_HOME + refresh เป็น background thread ตอนเปิด Settings; snapshot เดิมเป็น fallback, combo ยัง editable; kimi/cursor ไม่มี lister (gap → #103)
- **gemini/agy usage card แสดง quota สด (#456)** — อ่าน credential `gemini:antigravity` จาก Windows Credential Manager (ctypes `CredReadW`, ไม่มี dependency ใหม่) → เรียก `v1internal:retrieveUserQuota` (ต้องส่ง User-Agent มีคำว่า "antigravity" ไม่งั้น 403 หลอก — จดใน audit doc); ทุก failure fallback ไป cache Antigravity เดิม การ์ดไม่มีวันดับ; macOS Keychain branch เขียนแล้วแต่ยังไม่ verify บนเครื่องจริง

### Fixed (แก้)

- **codex pane ค้างที่ paste แล้ว watchdog วน respawn ไม่รู้จบ (#489)** — `_PASTED_PLACEHOLDER` เดิมรู้จักแค่ wording ของ claude (`[Pasted text`) ทำให้ composer codex ที่ค้าง `[Pasted Content N chars]` อ่านเป็น "ไม่มี pending input" → CR resubmit ไม่ยิง → recover/respawn วนซ้ำ (เคสจริง reviewer 9 รอบ ตี 2-4) · เป็น `_PASTED_PLACEHOLDERS` tuple (confirmed wording เท่านั้น) + `NO_PASTE_PLACEHOLDER_GAPS` สำหรับ provider ที่ยังไม่มี capture (→ #103) + doctor selftest กัน vendor reword
- **delivery-stale-reap แจ้งหลอกทั้งที่ pane ยังทำงาน (#490)** — PTY-quiet อ่านเพี้ยนใต้ GIL convoy ตอนเครื่องโหลดหนัก · `_pane_progress_reason` fallback ไป liveness อิสระ (#468: transcript/child process, ทุก provider) ก่อนตัดสิน — มีหลักฐาน active = ลง events.log ไม่กวน Lead (#464)
- **spawn-failed ไม่มีรายละเอียดวินิจฉัย + ไทยเพี้ยน cp874 (#492)** — reason เก็บ exception เต็มไม่ตัด + PTY tail + breadcrumb ไป events.log · pane env ได้ `PYTHONIOENCODING=utf-8`/`PYTHONUTF8=1` (setdefault) คู่กับ `_ensure_utf8_stdio` ฝั่ง entrypoint ที่มีอยู่แล้ว

### Fixed (แก้)

- **`migrate validate` ไม่มีวันเขียวบนเครื่อง live + boot re-copy store ทิ้งฟรีทุกรอบ (#488, follow-up #486)** — `conversation_ingest_cursors.json` ถูก V1 เขียนตลอดเวลา (`cursor_store.set_cursor()` resolve ผ่าน `core_home()` ทุก call — หลัง flip เขียนเข้า `v2/system` ตรงๆ) snapshot จึงไม่มีวัน byte-identical → validate แดงถาวร → `apply_pending()` ตอน boot รัน `core-internal-store` ซ้ำทุกรอบ (re-copy ทั้ง store + ก่อน 1.6.31 คือตัว trigger #486 clobber บน prod จริง — marker ค้าง 1.2.0) · เพิ่มเข้า `_REENTRY_EXCLUDED_NAMES` ชุดเดียวกับ `version.json`: first materialization ยัง copy, re-apply ไม่ทับ, validate เช็คแค่ existence · `brain/`/`conversations/` live-written เหมือนกันแต่ไม่ต้องเข้า set (validate เช็ค dir แค่ `is_dir` ไม่เทียบเนื้อ — จดเหตุผลใน comment) · พิสูจน์บน dev store จริง: validate เขียวทั้ง 9 step ขณะ cockpit รันอยู่ — เป็นเงื่อนไขเฝ้า drift ก่อน flip #362

## [v1.6.31] - 2026-09-04

### Changed (เปลี่ยน)

- **QA gate flow ใหม่ — gate ครั้งเดียวตอนจบ batch (#485, user directive 2026-09-04)** — specialist **ห้ามรัน `takkub qa-gate` เอง**อีกต่อไป (เดิม #436 ให้รัน `--auto` ก่อน `takkub done` ทุกงาน → ทุกโปรเจค ทุก pane ยิง gate ต่อทุก done เครื่อง user ค้างทั้งวัน): dev ทุก pane ทำงานเสร็จหมด → qa เทสงานที่เพิ่งแก้ (functional/e2e เฉพาะจุด) → สะอาดแล้วค่อย `qa-gate --auto` **ครั้งเดียว**ครอบทั้ง batch ก่อน merge/push → CI = full gate ตัวตัดสินสุดท้าย · แก้ policy/docs ล้วน (root CLAUDE.md ที่ plant ทุกโปรเจค + `agents/frontend|mobile|qa.md` + `docs/lead/cli-reference.md`) — โค้ด gate/`--auto` tier ไม่เปลี่ยน แค่ย้ายจุดเรียก
- **qa-gate ไม่กินเครื่องทั้งเครื่องอีกต่อไป (#487, user: "ค้างเพราะ QA gate cpu 100% ram 100%")** — subprocess ทุกตัวของ gate (pytest/ruff/lint-imports/unittest/Node/prisma/smoke/tidy) รันผ่าน helper กลาง `gate_popen_kwargs()`: Windows `BELOW_NORMAL_PRIORITY_CLASS` (xdist workers สืบทอด priority class ต่อเองตาม documented Win32 behavior) · POSIX `os.nice(10)` ผ่าน `preexec_fn` — UI/งานอื่นแย่ง CPU ชนะ gate เสมอ · full tier ลด xdist workers default 8 → 4 (RAM/commit charge scale ตาม worker; `TAKKUB_QA_XDIST_N` override ได้เหมือนเดิม) · guard test subprocess-no-window รับ `**gate_popen_kwargs()` เป็น starred kwargs ที่เทียบเท่า `creationflags=` — เฉพาะชื่อ helper นี้ ชื่ออื่นยังโดนจับ

### Added (เพิ่ม)

- **qa-gate `--auto` บน Node narrow test ได้จริง (#482)** — module-logic tier รัน `jest --ci --passWithNoTests --findRelatedTests <files>` หรือ `vitest related --run <files>` เฉพาะไฟล์ที่แก้ (detect runner จาก dependencies/config file/`test` script, เรียกผ่าน package manager จาก lockfile) แทน full suite ทั้ง repo ที่เคยรันใต้ label "targeted" (#368) · มี script `verify` (รวม check เป็นก้อนเดียว inject ไม่ได้) หรือหา runner ไม่เจอ = **widen เป็น full พร้อมบอกเหตุผลตรงๆ** ไม่รันเงียบใต้ label ผิด · typecheck ยังรันเต็มทั้งโปรเจคเสมอ (#368) · narrowed run ไม่ต้องรอ full-gate machine lock (#472) · แก้พ่วงเคสสำคัญของ batch gate: **clean tree ไม่ถูกสรุปเป็น style-only แล้ว skip อีก** — ไม่มี diff ใน working tree → เทียบ `origin/<default-branch>..HEAD` ก่อน (จับ commit ที่ยังไม่ push ทั้งหมด ไม่ใช่แค่ `HEAD~1` — ตรงกับจังหวะ Lead merge หลาย branch เสร็จแล้วค่อย gate) → fallback `HEAD~1..HEAD` → ไม่เหลืออะไร = tier "none" พร้อมคำแนะนำรัน full ตรงๆ ในผลลัพธ์

### Fixed (แก้)

- **trust-dialog ทำ pane ตายทั้ง batch + task หายถาวร (#484, เคสจริง pms 2026-09-04)** — 3 จุด: (a) pre-trust (#476) trust แค่ registered root แล้วพึ่ง ancestor-walk ของ Claude Code — เคสจริง subdir (pms-api/pms-web) มี entry `hasTrustDialogAccepted:false` ของตัวเองใน `.claude.json` ทำ pane ค้าง modal ทั้งที่ root trusted → pre-trust **cwd จริงของ task** เพิ่มเสมอ (b) delivery ที่ยืนยันว่าติด modal จนเกิน defer ceiling เดิม fall through ไป blind paste — keystroke ไปโดน `No, exit` ฆ่า pane + stale-reap วนทุก 120s ตลอดกาล → เลิก paste, แจ้ง Lead `delivery-blocked-ceiling` ชัดๆ ว่า task ไม่เคยถึงมือ (c) `close` pane ที่ task ยังไม่เคยถูก paste (`PaneState.task_delivered` ใหม่) เดิม pop PaneState ทิ้ง → `task show` ตอบ "no task assigned yet" ทั้งที่งานไม่เคยถึง agent → เก็บ row ไว้ + แจ้งวิธีกู้
- **`takkub spawn-service` crash ทุกครั้ง: TypeError unhashable list (#483)** — positional `nargs=REMAINDER` ของ subcommand ใช้ dest `command` ทับค่าที่ `add_subparsers(dest="command")` เพิ่งตั้ง → role-gate เช็ค `args.command in LEAD_ONLY_COMMANDS` เจอ list · rename เป็น `service_argv` + regression test ผ่าน argparse path จริง
- **migrate: full ladder ทำ version-marker validate แดงถาวรหลัง version bump (#486)** — step ท้าย `core-internal-store` re-apply copy `runtime/core/version.json` (frozen ตั้งแต่ first materialization) ทับ `v2/system/version.json` ที่ step 0 `version-marker` เพิ่งเขียนเวอร์ชันใหม่ในรอบเดียวกัน · re-apply + validate ข้าม `version.json` เมื่อ target มีอยู่แล้ว (ladder-owned โดย version-marker) — first materialization ยัง copy ตามเดิม · regression test ยืนยัน fail ก่อน fix + idempotent สองรอบ
- **deflake `test_second_waiter_queues_then_acquires_after_release` (#481, windows CI)** — assert อ่าน `result["handle"]` ทันทีหลัง `holder.release()` แข่งกับ waiter thread → `threading.Event` set หลัง acquire แล้ว `acquired.wait(timeout=10)` ก่อนอ่าน

## [v1.6.30] - 2026-09-03

### Fixed (แก้)

- **V2 authority: routing ต่อโปรเจคเสีย inheritance ตอน flag ON (#480, บล็อก #362)** — `save_providers`/migration ladder เขียน entry `{}` ใน v2 routing ให้**ทุก**โปรเจคที่รู้จัก ไม่เช็คว่ามีไฟล์ per-project V1 จริงไหม → "ไม่มีไฟล์ (ต้อง inherit global)" ถูกยุบเป็น "override ว่าง" — เจอจาก parity check บน dev DATA จริง: 27 โปรเจคได้ routing ว่างตอน `TAKKUB_V2_AUTHORITY=1` · แก้ทั้ง dual-write และ `RoleAgentMigrationStep` ให้ใส่ entry เฉพาะโปรเจคที่มีไฟล์จริง (ไฟล์ว่างจริงยังคง `{}` ตามเจตนา V1) · `migrate apply` รอบถัดไปล้าง entry ปลอมเองเพราะเป็น full-overwrite · หลังแก้ parity dev = IDENTICAL 320 keys (prod IDENTICAL อยู่แล้ว 259 keys)
- **คำเตือน "มี message ค้าง N ตัว (mark stale)" ไม่เคยโผล่ตอน `takkub assign` (#479, follow-up #473)** — cli_server ตอบ ack "task queued … (spawning async)" ก่อน `orch.assign()` รันจริง (fire_staggered) ทำให้ notice ที่ append กับ return value ถูกทิ้งทุกครั้ง · เพิ่มจุด append เดียวใน ack ที่ครอบทั้ง shared-cwd และ worktree dispatch (เช็ค queued message จาก disk ได้ทันทีไม่ต้องรอ spawn) — เจอจาก e2e จริงบน dev 1.6.29

## [v1.6.29] - 2026-09-03

### Added (เพิ่ม)

- **กติกาวางเทสในทุก role file (#478, user directive "ระเบียบเรียบร้อย")** — section "🧪 กติกาวางเทส" ใน `.claude/agents/*.md` ทั้ง 16 role + `codex_agents_md` template (provider ที่ไม่ใช่ claude): ทุกงานที่แตะ logic ต้องมีเทสกันถอยใน diff เดียวกัน · Node spec วางข้างไฟล์ตาม pattern ที่โปรเจคใช้อยู่ (ห้ามสร้างรูปแบบใหม่ ห้ามตั้ง runner เองถ้าโปรเจคไม่มี → report Lead) · Python `tests/test_<module>.py` · e2e ใช้โฟลเดอร์ที่มีอยู่ · smoke = script เดียว · ห้ามทิ้งไฟล์ scratch ใน repo · screenshot ไป `<DATA_HOME>/runtime/artifacts/<project>/` · guard test บังคับทุก role file มี section นี้
- **qa-gate step `tidy` (#477)** — module ใหม่ `tidy_gate.py` เรียน layout เทสจากไฟล์เทสเดิมของโปรเจค (co-located / `tests/` root / `__tests__`) แล้ว WARN ไฟล์เทสใหม่ที่วางผิดที่ + ไฟล์ scratch ใน diff (`debug_*`, `tmp_*`, `test.js` ลอย root, `*.log/.orig/.rej/.bak`, รูปนอก docs/assets/public/screenshots, `.env.*` ใหม่) · ไม่มี convention เดิม = ไม่เตือน placement · WARN ไม่ทำให้ GATE FAIL (StepResult ได้ field `warn`) · `TAKKUB_QA_TIDY=strict` = FAIL, `=0` ปิด · รันทุก tier ที่มี diff (`--targeted` ระบุเอง ข้าม) · digest "⚠ tidy:N" ยังไม่ wire (ต้องแตะ god-file done())

### Fixed (แก้)

- **claude pane ค้างที่ trust-folder modal เมื่อ `assign --cwd` subfolder ที่ยังไม่เคย trust → task expired + pane exited (#476)** — เคสจริง pms `--cwd pms/pms-web` (Claude Code 2.1.259 wording "Quick safety check… ❯ No, exit / Yes, I trust this folder"): พิสูจน์จาก transcript ว่า detection (#443) จับ wording นี้ได้อยู่แล้วและ `_auto_trust` ถูก arm ใน preload path — แต่ transcript หยุดนิ่งหลัง render modal (keypress live ไม่ลง reproduce static ไม่ได้) · แก้ที่ต้นทางแบบ #444 แต่ครอบ `--cwd` ทุกกรณี: `pre_trust_pane_cwd` เขียน `hasTrustDialogAccepted` ของ **root ที่ register ไว้แคบสุด** ที่ cwd อยู่ใต้ (`_resolve_pane_pretrust_root` — ไม่ trust path มั่ว, worktree cwd ให้ #444 คุมต่อ) ลง `.claude.json` ของ profile ที่ pane ใช้ก่อน spawn ทุก claude pane · `delivery_unconfirmed` เช็ค trust modal ตอนจะ give up แล้วบอก `reason=trust-modal` ตรงๆ (provider-agnostic) · pre-trust claude-only (#103 gap)

## [v1.6.28] - 2026-09-03

### Added (เพิ่ม)

- **qa-gate ตรวจ Prisma schema↔migration drift บน Node project (#469)** — module ใหม่ `prisma_gate.py`: `prisma migrate diff --from-migrations … --to-schema-datamodel … --exit-code` (exit 2 = schema เปลี่ยนแต่ไม่มี migration → FAIL · exit อื่น = ไม่มี shadow DB/env → skip แบบพิมพ์บอก ไม่ใช่ FAIL เงียบ) + migration.sql ที่มีอยู่แล้วที่ merge-base กับ main แล้วถูกแก้ = FAIL (checksum drift ระเบิดเวลาตอน `migrate deploy` บน VPS) · ตรวจทุก workspace package ที่มี `prisma/schema.prisma` · style-only tier ไม่รัน · smoke-test บน running stack แยกเป็น #475
- **qa-gate full tier ถือ machine-level lock (#472)** — full gate รันได้ทีละ `TAKKUB_QA_GATE_SLOTS` (default 1) ต่อเครื่อง ตัวอื่นเข้าคิวพิมพ์ "waiting… (queue position N)" ทุก 30s · lock = `DATA_HOME/runtime/locks/qa-gate-full/slot-N` mkdir-atomic (ไม่ใช้ fcntl ใช้ได้ทั้ง Windows/macOS) reclaim เองเมื่อ pid ตายหรือ heartbeat เงียบ >90s · targeted tier ไม่รอคิว แต่ step ที่ fail ด้วย pattern timeout ขณะมี full gate ตัวอื่นรันอยู่ → retry 1 ครั้งหลังคิวว่างพร้อม hint "อาจเป็น contention"
- **qa-gate smoke-test บน running stack (#475, follow-up #469)** — Node project ที่ **opt-in** ด้วย script `smoke`/`e2e:smoke`/`test:smoke` ใน package.json (root หรือ workspace) → full tier รัน script นั้นหลัง typecheck › test › prisma **เฉพาะเมื่อ stack ขึ้นอยู่แล้ว** (`docker compose ps` มี service running) — ไม่ start stack เอง ไม่มี stack = skip พร้อมบอกเหตุผล · ข้ามถ้า step ก่อนหน้าแดงแล้ว · targeted/style tier ไม่รัน · `TAKKUB_QA_SMOKE=0` ปิด, `TAKKUB_QA_SMOKE_TIMEOUT_S` (default 300) · Python project ยังไม่ทำ
- **Lead เขียนไฟล์ doc/note ล้วนในโปรเจค user เองได้ (#474, user directive)** — carve-out ใน `docs/lead/role-and-workflow.md` + template `lead_context.py`: `*.md`/`*.txt` ที่ไม่ใช่ source/config/test/schema · ≤1 ไฟล์ ≤~40 บรรทัด · เนื้อหา Lead verify เองแล้วในเทิร์นนั้น · ไม่มี pane role ที่เหมาะเปิดอยู่ — เคสจริง `user-test.md` 25 บรรทัดถูกบังคับ spawn pane เสียหลายหมื่น token

### Fixed (แก้)

- **codex pane โดน boot-stall ceiling fail ทั้งที่ composer พร้อมรับงานแล้ว (#276 รอบ 3)** — พิสูจน์จาก transcript จริง 3 pane คืน 2026-09-02 (reviewer/codex/critic, heartbeat 0.02–0.17s ทุก reprobe): codex-cli 0.152.0 ทิ้งบรรทัด `model: loading` ค้างในกล่อง banner **ตลอดไป** ขณะที่ `directory:`/`permissions:` resolve แล้วและ composer `› Ask Codex to do anything` ตอบสนองจริง → boot-phase marker (#284/#380) เห็น "ยัง boot" ไม่มีวันเคลียร์จน ceiling 300s fail task บน pane ที่ว่างอยู่ · เพิ่ม `shows_stuck_model_field_marker` (จริงเฉพาะเมื่อ `directory:` resolve แล้ว — #380 race ที่ทั้งสอง field loading พร้อมกันยังนับ boot อยู่) + override ใน `_send_when_ready` เมื่อ pane ready จริงและผ่าน settle window 10s เดิมของ codex (`_splash_paste_after_ms` = 0 ใน provider อื่น → no-op) · log `ready_marker_stuck_field_override` · fixture footer ใหม่ "? for shortcuts" · `docs/audit/2026-09-03-issue-276-codex-0152-model-field-stuck.md`
- **gemini/agy pane ติด trust modal ไม่หลุดทั้งที่ ready แล้ว (#330 รอบ 3)** — replay raw bytes ของ `gemini-231930.transcript.log` ด้วย pyte: agy ออกจาก modal ด้วย `CSI ?1049l` แล้ว erase แค่ `CSI J` จาก cursor ลงล่าง → แถว "Do you trust… / Yes, I trust this folder" **ค้างบนจอเหนือ ready banner ตลอด** · `is_at_trust_prompt()` สแกนทั้งจอจึง true ตลอดไป → `_auto_trust` เผา 90s แล้วแจ้ง Lead ว่า pane ยังไม่ได้ใบงาน ทั้งที่ ready ตั้งแต่ ~11s · แก้จุดเดียว: ready prompt ชนะ trust prompt เสมอ (คุ้มทั้ง `_auto_trust` และ `_send_when_ready`) + safety net `_watch_for_late_trust_clear` เฝ้าต่อ 5 นาทีหลัง gave_up ถ้า ready จริง → log `trust_prompt_cleared_late` + resume ส่ง task ที่ค้าง · pre-trust ผ่าน config ของ agy ไม่ทำ (ไม่มี trust field ที่มีเอกสาร — flag #103)
- **เปิด tab โปรเจคจากโฟลเดอร์ชื่อมีช่องว่าง crash `ValueError: invalid project: 'Claude Work'` (#467)** — wizard ใช้ `Path.name` ดิบเป็น project key แล้ว `validate_name` ปฏิเสธลึกใน `register_pane` · เพิ่ม `config.slugify_project_name` (lowercase, อักขระไม่ปลอดภัย → `-`, ไม่เหลืออะไร → `project-<hash>`) ใช้ทุกจุดที่ wizard derive ชื่อจากโฟลเดอร์ · ชื่อที่ valid อยู่แล้ว round-trip ไม่เปลี่ยน · ชื่อโฟลเดอร์จริงเก็บเป็น description
- **watchdog "เงียบ = อาจค้าง" paging Lead ทั้งที่ codex pane ทำงานอยู่จริง (#468)** — ก่อน escalate เช็ค liveness จริง 2 แกน: transcript ของ provider (ผ่าน `token_meter.resolve_pane_session` ครบ 6 provider) mtime < 120s หรือมี child process ที่ไม่ใช่ scaffolding (#288) → alive = log `watchdog_quiet_but_alive` (🟡 ใน `takkub ma`) ไม่ส่งถึง Lead · ไม่ alive = paging แต่แยก wording: claude "อาจค้างจริง" / provider ที่ไม่มี marker "มองไม่เห็น ไม่ใช่ค้าง — เช็ค transcript ก่อนตัดสิน"
- **done digest "ไฟล์ที่แตะ:0 ยังไม่มีอะไรเปลี่ยน" หลอกกับงาน ops/deploy (#470)** — role devops หรือ note มีสัญญาณ ops (deploy/docker/migrate/vps/ssh/backup/seed) → บรรทัดกลาง "ไฟล์ใน repo ที่แตะ: 0 (งาน ops — side-effect นอก repo)" + สรุป side-effect ที่ detect ได้ · role อื่นยัง ⚠️ เดิม (guard ที่จับ #473 ได้)
- **qa-gate ใน worktree pane ไม่มี `.env` ของ repo หลัก → real-DB spec fail หลอก (#471)** — หา main checkout จาก `git worktree list --porcelain` แล้ว inject `.env`/`.env.local` (root + package ลึก 2 ชั้น) เข้า env ของ subprocess เท่านั้น ไม่ override key เดิม ไม่ copy ไฟล์ลง worktree พิมพ์แค่จำนวน key · ไม่มี .env เลย → step `env-inject` บอกว่าเป็น env gap ของ worktree ไม่ใช่ diff
- **message ที่ queue ตอน pane ปิด ถูกส่งให้ pane ใหม่ที่ assign task คนละเรื่อง → pane ตอบของเก่าแล้ว done ทิ้ง task จริง (#473)** — flush หลัง spawn เช็ค `PaneState.task_id` (assign ใหม่ stamp เสมอก่อน spawn, close pop ทิ้ง) → มี task ใหม่ = deliver พร้อม prefix `[stale — ส่งไว้ก่อน task ปัจจุบัน … ห้ามตอบแล้ว done]` (ledger `flushed_stale_after_new_assign`) · `takkub assign` พิมพ์เตือน Lead ทันทีถ้า role นั้นมี message ค้างจากรอบก่อน · replay #276/#277 ไม่แตะ

## [v1.6.27] - 2026-09-01

### Added (เพิ่ม)

- **Lead noise audit (#464)** — ทุก `_notify_lead` มี `kind` + log event `lead_notice` {kind, role, project, emitter=file:line, preview} (call site ที่ไม่ส่ง kind → `unknown:<file:line>`) · `takkub ma` section ใหม่ "Lead noise (24h)": top-10 kind, ครั้ง/ชม., emitter, ตัวอย่าง, flag ⚠ บ่อย (> `TAKKUB_NOISE_PER_HOUR` default 4 หรือ `--noise-threshold`) พร้อมบรรทัด `takkub issue` สั่งเปิดใบสำเร็จรูป · กฎ Lead ใน `docs/lead/role-and-workflow.md`: notice ที่บอกบ่อยแล้วไม่จำเป็น = เปิดใบชี้ emitter ตรงๆ · ตัด noise ทันที: `delivery-superseded` ("ปลอดภัย ไม่ต้องทำอะไร") เลิกส่งเข้า Lead เหลือ events.log · worktree merge-proposal เหลือ verdict + คำสั่งเดียว (ไม่ซ้ำ digest)

### Fixed (แก้)

- **pane_guard มองไม่เห็นคำสั่งที่ขึ้นต้นด้วย `rtk` และ `git -C <path>` (#466)** — `~/.claude/CLAUDE.md` บังคับทุก pane ใช้ `rtk` prefix แต่ `_CMD_START` ไม่รู้จัก → `rtk git push origin main --force` / `rtk taskkill …` / `rtk pip install -e .` ผ่าน guard มาตลอด (host_destructive #169, host_network #400, pip_editable #202, git_lead_only #314/#438) · `_GIT_SUBCMD_GAP` ไม่ข้าม `-C <value>` → `git -C . reset --hard` ผ่านเช่นกัน · แก้ที่ regex root กระทบทุก rule · ทุกครั้งที่ deny log event `pane_guard_denied` {role, project, rule, cmd[:200]} ลง events.log (`takkub ma` นับ) · deny message ของ push ใน worktree บอกรูปแบบที่ผ่านได้ตรงๆ (`git push -u origin wt/<role>-<ts>`)
- **`⚠ vX.X.X ก็รันอยู่ด้วย` โผล่ทุกคำสั่งแทนที่จะเตือนครั้งเดียว (#464 follow-up)** — marker กันเตือนซ้ำ (#464) key ด้วย `os.getppid()` โดยหวังว่ามันคงที่ตลอดอายุ pane แต่ Windows pane ของ Claude spawn shell ลูกใหม่ทุกคำสั่ง → parent PID เปลี่ยนทุกครั้งพอๆกับ PID ของตัวเอง (พิสูจน์แล้ว: `takkub status` 2 ครั้งติดจาก pane เดียวกันได้ marker คนละไฟล์ `other-instance-14156-54147` / `other-instance-2232-54147`; macOS รายงานมาเหมือนกัน) → banner เตือนซ้ำทุกคำสั่งจริงๆ ไม่เคย dedupe เลย · เปลี่ยนไป key ด้วย hash ของ `TAKKUB_ROLE` + `TAKKUB_PROJECT` + auth token ของ pane เอง — ค่าที่ stamp เข้า env ตอน spawn ครั้งเดียวและไม่เปลี่ยนตลอดอายุ pane ไม่ว่าจะ spawn shell ลูกกี่ตัว — shell มือ user ที่ไม่มี `TAKKUB_ROLE` เลยยัง fallback ไป ppid เหมือนเดิม
- **proactive `/compact` ยิงใส่ Lead ระหว่างรอ specialist ทำงาน (#465)** — `_check_proactive_compact` เดิมนับ Lead "idle" แค่จากหน้าจอ ready prompt เฉยๆ ทั้งที่ Lead กำลัง orchestrate อยู่ (specialist ยัง `working`, มี `takkub wait` ค้าง, หรือ inbox digest ยังไม่ถึง pane) — พิสูจน์จริงจาก `runtime/events.log` 09:39:26/10:36:31 ที่ Lead โดน compact ระหว่าง backend ทำ #463/#464 อยู่ · ตอนนี้ Lead ต้องทั้งโปรเจคนิ่งจริง (ไม่มี pane `working`, ไม่มี wait ค้าง, ไม่มี digest ค้าง) ก่อน idle clock จะเริ่มนับ, และ specialist ที่เข้า tier "waiting-lead" (#463 — turn จบจริงระหว่างรอ Lead ตอบ) ก็ไม่นับ idle เหมือนกัน (`proactive_idle_compact_skipped` log reason `lead-specialist-working`/`lead-wait-pending`/`lead-inbox-unread`/`waiting-lead`) · เจอบั๊กเสริมระหว่างตรวจ gate "nothing new": การ skip เดิม stamp `sent_ts` ตัวเดียวกับตอนยิงจริง ทำให้ episode เดียวกันยิงไม่ได้อีกเลยแม้ byte ใหม่จะมาครบตามเกณฑ์ทีหลัง (ขัดกับ comment เดิมที่บอกว่า "ยิงใหม่ได้เมื่อมีของจริง") — แก้แล้วไม่ stamp sent_ts บน skip นี้อีก dedupe การ log ด้วย field แยกแทน · TTL จริงของ prompt-cache คือ ~1h ปกติ/ ~5min ตอน account เข้า usage-overage (`limit_status.is_in_overage`) ไม่ใช่ 25min ตายตัว — เปลี่ยน default เป็น 55min (ใกล้ TTL ปกติแต่ไม่ชนบ่อย, ประหยัดกว่า compact ทิ้งบ่อยเกินจำเป็น) และเพิ่ม threshold แยก 4min เฉพาะตอน overage (`TAKKUB_PROACTIVE_COMPACT_OVERAGE_IDLE_AFTER_S`, อ่าน usage state ที่ cache ไว้ข้าม process อยู่แล้ว ไม่ยิง network เพิ่ม) — ปิดได้ด้วย `=0` ทั้งสองตัวแยกกัน
- **`takkub status`/`list` โชว์ pane "working" ค้างหลัง turn จบแล้ว (#463)** — claude 2.1.252 ทิ้ง spinner text (`✽ Mulling… running stop hook · Ns`) ค้างบนจอหลัง Stop hook จบ ทำให้ PTY-scrape ยึดว่ายังทำงาน · เพิ่ม display tier `waiting-lead`: `PaneState.last_turn_end_ts` stamp โดย `consume_pane_hook` เฉพาะตอน Stop hook ผ่าน (ไม่ block) และต้อง `>= blocked_on_lead_ts` (จาก `takkub progress`/`send --to lead`) — progress กลางงานที่ยังทำต่อไม่นับ · Lead `send` เข้า pane/spawn ใหม่ล้าง flag · `progress()` mark delivery RUNNING ทันที ตัด notice `delivery-superseded` ปลอมตอน Lead ส่ง GO (#255/#392) · provider ไม่มี Stop hook (codex/gemini-agy/opencode) ไม่แตะ ตก scrape เดิม (claude-only by construction, #103) · e2e เจอต่อ: Lead `send` เข้า pane ที่ delivery RUNNING แล้ว ยังถูก `supersede_for_session` cancel (has_reached_pane ถือ RUNNING = reached) → `done()` หา delivery ไม่เจอ ledger จบ CANCELLED — เกณฑ์ cancel เปลี่ยนเป็น `_RESEND_ELIGIBLE_STATES` (WRITING/WRITTEN/SUBMITTING/ACCEPTED) RUNNING/SPAWNED_IDLE ปล่อยให้ `done()` ปิดเอง

## [v1.6.26] - 2026-09-01

### Fixed (แก้)

- **`takkub worktree merge`/`clean` ทิ้ง branch ขยะบน origin หลัง pane push (#462)** — worker-isolated pane push `wt/<role>-*` ของตัวเองได้ตั้งแต่ #438 (ตั้งใจ, เพื่อยืนยัน CI เอง) แต่ merge/clean ไม่เคยลบ remote copy ตาม — ตอนนี้ลบ `origin/wt/<role>-*` ให้อัตโนมัติหลัง local branch ลบสำเร็จ (best-effort, ไม่ fetch/force, ข้ามเงียบถ้าไม่มี remote หรือไม่เคย push) · digest bullet ตอน `done()` ก็โชว์ `pushed:origin/wt/...` เมื่อ branch ถูก push แล้ว · แก้ comment เก่าใน `pane_guard.py` ที่ยังเขียนว่า push ไม่มี worktree carve-out (ขัดกับ behavior จริงตั้งแต่ #438)
- **Stop hook บังคับ `takkub done` ทุกครั้งแม้เพิ่ง `takkub progress` — pane ที่ต้องหยุดรอ input จบ turn ไม่ได้ (#461)** — `progress()` ไม่เคยแตะ `blocked_on_lead_ts` เลย ทั้งที่ `consume_pane_hook`'s Stop-gate ใช้ field เดียวกันนี้ยกเว้นให้ `takkub send --to lead` อยู่แล้ว (30 นาที) → เพิ่ม 1 บรรทัดให้ `progress()` stamp field เดิมด้วย ไม่เพิ่ม state ใหม่ · pane เงียบเกิน 30 นาทีไม่มี progress/done ใหม่ยัง block เหมือนเดิม
- **Remote Control badge ขึ้นทุก claude pane ไม่ใช่แค่ Lead (#458)** — Claude Code 2.1.251 เปิด rc auto-on by default เมื่อไม่มี layer ไหนตั้งค่านี้ไว้ · `hook_wiring.py` stamp `remoteControlAtStartup` explicit true/false ลงไฟล์ `--settings` ของทุก pane เสมอ (Lead = true, role อื่น = false) ผ่าน `TAKKUB_REMOTE_CONTROL_ROLES` (default = lead เท่านั้น, คู่กับ `TAKKUB_CONCISE_ROLES`)

## [v1.6.25] - 2026-08-31

### Fixed (แก้)

- **การ์ด Usage ของ codex ยัง "login หมดอายุ" ทั้งที่ `codex login` ใน codex-home ของ cockpit แล้ว (#455)** — probe ตัว default ไม่ส่ง `CODEX_HOME` → app-server ใช้ค่าที่ process cockpit สืบทอด (installed build ไม่มี) → ตกไป `~/.codex` ซึ่ง auth เก่าถูก invalidate; pane codex จริงใช้ codex-home ผ่าน pane_env จึงต่างกัน · resolve ผ่าน `codex_helper.codex_home()` เสมอ (isolation-first เหมือน claude #203) · gap เดียวกันที่ opencode probe (`opencode db` ไม่ได้ XDG home ของ cockpit) แก้ด้วย `config.provider_home_env("opencode")` · kimi ไม่มี home knob (PROVIDER_ISOLATION_GAPS)
- **การ์ด Usage ของ gemini บอกวันที่ของ cache (#456)** — hint `stale` ต่อท้าย "(cache 2026-02-27)" ให้เห็นว่าเก่าแค่ไหน · ล่า live quota channel ของ agy ครบ 4 ทางแล้วไม่มีทางที่ใช้ได้ (agy `doRefreshQuota` ไม่ log payload/ไม่เขียนไฟล์, local server port สุ่มต่อ process, endpoint `v1internal:retrieveUserQuota` มีจริงแต่ credential อยู่ใน Windows keyring ไม่ใช่ไฟล์) — `docs/audit/2026-08-31-gemini-quota-hunt.md`

## [v1.6.24] - 2026-08-31

### Fixed (แก้)

- **การ์ด Usage โชว์ error ดิบของ codex ทั้งก้อน — user เห็นแค่ "401" คิดว่า Remote login พัง (#454)** — ต้นเหตุจริงคือ auth.json ใน codex-home ของ cockpit ถูก OpenAI invalidate (`token_invalidated`) ต้อง `codex login` ใหม่ แต่การ์ดบน cockpit + PWA แสดง HTTP body ทั้งก้อนแทนที่จะบอกอย่างนั้น · `provider_usage.classify_codex_error` → `error` = ประโยคสั้นบอกสาเหตุ+วิธีแก้ (auth หมดอายุ / app-server timeout / เปิดไม่ติด / อื่นๆ) · raw text ไปอยู่ field ใหม่ `detail` (≤300 ตัวอักษร) — PWA ซ่อนใน "รายละเอียด" (พับไว้) · cockpit popup โชว์ short, tooltip โชว์ detail · claude/gemini path ไม่เปลี่ยน (gemini `stale` + hint เดิมตาม #423 คือพฤติกรรมที่ถูกแล้ว — agy ไม่มี usage API) · bump SW cache v37
- **Test suite เร็วขึ้น ~9% (`docs/audit/2026-08-31-test-speed.md`)** — `installed_venv` fixture สร้าง venv + pip install ซ้ำทุก xdist worker (3–4 ครั้ง/รอบ ~30–50s ต่อครั้ง) → build ครั้งเดียวใน lock เดิม แชร์ทุก worker (stamp ด้วย wheel mtime กัน stale) · `test_replies_ok_and_emits_deferred` เลิกรอ wall-clock 2s (deterministic) · marker `slow` ลงทะเบียน (ไม่ deselect โดย default) · จำนวน test/coverage เท่าเดิม

## [v1.6.23] - 2026-08-31

### Added (เพิ่ม)

- **Token meter ทำงานกับทุก provider — ทั้ง cockpit และ Remote (user request, #103)** — เดิม badge context ต่อ pane อ่านได้แค่ Claude JSONL; pane codex/gemini/opencode/kimi/cursor ว่างเงียบๆ · ตอนนี้ `token_meter.py` เป็น dispatcher ต่อ provider: **codex** parse `token_count` จาก rollout JSONL (อ่านจากท้ายไฟล์ ไม่ stream ทั้งไฟล์ — ยืนยันสดกับ codex-cli 0.151.0) · **opencode** อ่าน tokens จาก `opencode.db` (ยืนยันสด) · **kimi** parse ตาม typed source ที่ติดตั้ง · **gemini/agy** = unsupported จริง (transcript/sqlite ไม่มี token field — ยืนยันแล้ว) · **cursor** = unsupported (ยังไม่มี session จริงให้จับ schema) — ทั้งสองแสดง badge "n/a" + เหตุผล ไม่ปล่อยว่าง · badge/สี tab/status bar ใช้ shape เดียวกันทุก provider · Remote `/api/activity` ส่ง `context {prompt, limit, pct, status}` ต่อ pane (ตัวเลขล้วน DATA-MIN) → มือถือเห็น % context ต่อ chip · schema-drift guard: field หาย → `no_data` + event `token_meter_schema_drift` ครั้งเดียวต่อ provider · bump SW cache v35 · รายละเอียด format ต่อ provider → `docs/audit/2026-08-31-token-meter-providers.md`

### Fixed (แก้)

- **`takkub` บน macOS ปฏิเสธ venv python ที่ใช้ได้จริง (#446)** — health check ตัดสินจากขนาดไฟล์ (<40KB = พัง) ทำให้ pyenv/python.org framework-build stub (Mach-O เล็กๆ ที่ re-exec เข้า framework) โดนบล็อกทั้งที่รันได้ · เปลี่ยนเป็นเช็ค magic bytes ทุก platform (PE `MZ` / ELF / Mach-O thin+fat ทั้ง 2 endianness / shebang) + floor แค่กัน truncation (1KB) — ตรงกันทั้ง `npm/scripts/lib.js`, `bin/takkub`, `bin/takkub.cmd`, `doctor.py` · ข้อความ error บอกว่าเช็คอะไรไม่ผ่าน
- **`role-and-workflow.md` ที่ติดตั้งมี prefix absolute ซ้อน 11 ชั้น (#447)** — rewrite `docs/lead/` → absolute ตอน Lead spawn ไม่ idempotent (`str.replace` match ซ้ำใน path ที่แทนไปแล้ว) · ใช้ regex lookbehind ที่ข้าม path ที่ absolute แล้ว + ยุบ prefix ที่ซ้อนอยู่ในไฟล์ที่พังไปแล้วให้เหลือชั้นเดียว (self-heal)
- **proactive `/compact` ยิงใส่ pane ที่ยังไม่มีบทสนทนา (#450)** — baseline `-1` ข้าม gate "ไม่มี output ใหม่" ในรอบ idle แรกหลัง spawn → Claude ตอบ "Not enough messages to compact" ค้างเป็น turn แรก · seed baseline จาก `output_bytes_total` ตั้งแต่ tick แรกที่ watchdog เห็น pane
- **pane ใน worktree ใหม่ติด folder-trust modal จน auto-answer ยอมแพ้ 90s (#444)** — pre-trust root `<DATA_HOME>/worktrees` (root เดียวคุมทุก worktree/ทุกโปรเจค เพราะ Claude Code เช็ค trust ไล่ขึ้น parent) ลง `.claude.json` ของ profile ที่ pane ใช้ ก่อน spawn pane แบบ `--isolation worktree` · read-merge-write atomic ไม่ทับ key อื่น · claude-only (#103 gap: provider อื่นไม่มี dialog นี้) · conftest กัน test เขียน `~/.claude.json` จริง
- **codex pane boot-timeout 300s โดยไม่เคย re-probe (#448)** — re-probe ready marker ที่ ceiling เคยผูกกับ "main thread กำลัง stall ณ วินาทีนั้น" (heartbeat > 0.5s) ซึ่งแทบไม่เคยตรงเวลา → `reprobed=false` ตลอด · ตอนนี้ re-probe เสมอ 1 tick ก่อนตัดสิน fail · synthetic done `[boot-timeout]` ติด frontmatter `outcome: failed` และ session brief แสดง `❌ [FAILED]` แทนที่จะดูเหมือนงานเสร็จ · auto-failover provider ยังไม่ทำ (เว้นไว้)
- **`takkub wait` ถูกตัด "interrupted by user input" ทั้งที่ user ไม่ได้พิมพ์ (#449)** — chunk ที่เหลือแต่ escape sequence (ไม่มี printable) ไม่นับเป็นการพิมพ์อีกต่อไป: wait resume role ที่เหลือต่ออัตโนมัติ (multi-role ไม่ exit err) + ข้อความบอกชัดว่าเป็น byte แปลก ไม่ใช่ "คุณพิมพ์" · event `lead_input_stamped` (chunk_len/printable/escape_repr — ตัด text จริงออก) ลง events.log ทุกครั้งที่ stamp เพื่อไล่ต้นตอครั้งหน้าได้
- **Remote Report links ตายเงียบเมื่อ `secret_path` เปลี่ยน (#451)** — request `/<secret>/r/...` ที่ secret ไม่ตรง log เป็น `report_stale_secret` (แยกจาก `bad_secret_path`) · `takkub report relink [--project p]` พิมพ์ลิงก์ปัจจุบันของ report ที่ยัง active · `report list` เตือน report ที่ publish ก่อน `remote.json` ถูกแก้ล่าสุด · ปิด Remote/rotate → event `remote_secret_rotated reports_affected=N` + แจ้ง Lead 1 บรรทัด
- **UI ค้าง: `main_thread_stall` บอกจุดที่ค้างแล้ว (#452)** — event มี `stack` (top-5 frame ของ main thread, path relative ไม่รั่ว home) + `busy_threads` (thread อื่นที่กำลังรัน Python จริง ณ ตอน stall — ข้าม thread ที่นั่ง wait/select/queue) · `takkub ma` สรุป "ส่วนใหญ่ค้างที่ …" จาก stall ≥2s · context builder ที่ timeout 0.3s แล้วถูกทิ้ง ตอนนี้เช็ค cancel flag ระหว่าง disk-read หนักแล้ว bail (ไม่แย่ง GIL กับ spawn ถัดไป) · หลักฐาน: SOFT-stall dump ทุกตัวใน boot.log main thread อยู่ที่ `app.exec()` = GIL starvation จาก worker ไม่ใช่ call ค้างบน UI thread
- **รูปจาก Lead ไม่ขึ้นบนมือถือ — `/api/image` 404 `image_unservable` (#453)** — relative path ลอง lead cwd → worktree ของโปรเจค → `RUNTIME_DIR` ตามลำดับ · `_image_roots` เพิ่ม worktree root ของทุกโปรเจค (magic-bytes/size cap/suffix whitelist เดิมยังอยู่ ตอบ 404 เปล่าเหมือนเดิม) · `remote_reject` แยก reason `not_found` / `not_under_root` / `bad_suffix` / `bad_magic` ใน events.log

- **Remote PWA หน้า Projects (user feedback จาก screenshot)** — path ที่ไม่มีจุดตัดคำ (เช่น `customer_centric_web`) เคยล้นไปใต้ปุ่ม × → ตอนนี้ขึ้นบรรทัดใหม่ (`overflow-wrap: anywhere`) · ปุ่ม "ล้างแคช" เอาออกจากหน้า Projects (เกะกะ) เหลือไว้เฉพาะหน้าใส่รหัสผ่านเป็นปุ่มเล็กจางๆ และกดแล้ว**ล้างจริง** (token/session/sessionStorage + SW cache) กลับมาหน้าใส่รหัสใหม่ — ไม่แตะ URL/#token จึงไม่ต้องสแกน QR ใหม่ · bump SW cache v36

### Security (ความปลอดภัย)

- **CodeQL #44–#51 `py/path-injection` ใน `_serve_static` (remote static route)** — comment `# codeql[...]` ไม่ใช่ suppression จริง (alert ยังเปิด) · เปลี่ยนเป็น idiom ที่ CodeQL รู้จักเป็น barrier: `os.path.realpath` + `startswith(root + sep)` (แบบเดียวกับ `reports.py._contained_path`) — behavior เท่าเดิม (`..`/drive-anchored/symlink escape → 404)

## [v1.6.22] - 2026-08-30

### Fixed (แก้)

- **remote ส่งข้อความไม่ได้ ("cockpit ออฟไลน์" / Cloudflare 502) เมื่อ cockpit ถูก start จาก shell ของ pane ของ cockpit อีกตัว (#354 follow-up)** — จำลองเป็น user ด้วย Playwright ผ่าน tunnel: login ผ่าน, อ่านได้, แต่ `POST /api/lead/say` = 502 · ต้นตอ: process cockpit สืบทอด `TAKKUB_PORT_FILE`/`TAKKUB_ROLE`/`TAKKUB_LEAD_TOKEN` ของ pane → #354 กัน "เขียน" port file ถูกตัวแล้ว แต่ *client read* ใน process (`read_port()` ที่ remote `_lead_frame` ใช้) ยังเชื่อ override → ส่ง `send` ไป cockpit อีก instance → "unauthorized: send requires a valid pane token" → 502 → Cloudflare แทนด้วยหน้า 502 ของตัวเอง → PWA ขึ้นออฟไลน์ · `config.reconcile_inherited_pane_env()` ตอน boot: ตั้ง `TAKKUB_PORT_FILE` ใน env ให้ตรง port file ของตัวเอง + ลบ marker ของ pane ทิ้ง + log `inherited_pane_env_reconciled`

## [v1.6.21] - 2026-08-30

### Fixed (แก้)

- **แถบ "cockpit ออฟไลน์" บอกแล้วว่า request ไหนล้ม** — ต่อท้าย route + status/content-type (edge 5xx) หรือ error ของ fetch (`api/lead/say: Load failed`) ให้ screenshot เดียววินิจฉัยได้ · แตะแถบ = ลองเชื่อมต่อทันที · bump SW cache v34

## [v1.6.20] - 2026-08-30

### Fixed (แก้)

- **เปิดลิงก์ URL-only บนมือถือแล้วยังเจอหน้า pairing** — PWA ใช้ `base` เก่าจาก localStorage (secret path จากการจับคู่รอบก่อน) ยิง `/api/bootstrap` → 404 → pairing ทั้งที่ลิงก์ที่เปิดถูกต้อง · ตอนนี้ path ที่หน้าถูกเสิร์ฟอยู่เป็น base เสมอ (ไม่มี token หรือ base ไม่ตรงกับที่เปิด) · bump SW cache v33

## [v1.6.19] - 2026-08-30

### Added (เพิ่ม)

- **โหมด URL-only สำหรับ remote — เปิดลิงก์เปล่าแล้วกรอกรหัสผ่านเลย ไม่ต้องมี `#token=` (user request 2026-08-30)** — `RemoteConfig.url_only_auth` (default off) · เปิดใน Remote settings: checkbox "URL-only access" · server ข้าม bearer check (secret path ยังต้องตรง, **รหัสผ่านยังบังคับเหมือนเดิม**) · `/api/bootstrap` ตอบ `url_only: true` ให้ PWA รู้ว่า link คือ credential — เปิดแอปไม่มี token จะถาม bootstrap ก่อน ไม่เด้งหน้า pairing ทันที; หน้า pairing รับลิงก์เปล่าได้ · `pairing_url()`/QR เป็นลิงก์เปล่าในโหมดนี้ · bump SW cache v32

## [v1.6.18] - 2026-08-30

### Added (เพิ่ม)

- **ปุ่ม "🧹 ล้างแคช & โหลดใหม่" บน remote PWA (#445 follow-up)** — อยู่ท้ายหน้ารายการโปรเจคและบนหน้า pairing · ลบ cache ของ service worker + unregister SW แล้วโหลดหน้าใหม่จาก cockpit — **ไม่ลบ token/session** ไม่ต้องสแกน QR ใหม่ · ใช้เมื่ออัป cockpit แล้วมือถือยังทำตัวเหมือนเดิม (เคส 1.6.15→1.6.16 ที่ shell เก่าค้างใน cache) · bump SW cache v31

## [v1.6.17] - 2026-08-30

### Fixed (แก้)

- **remote ยังเด้งไปหน้า token หลัง 1.6.16 — cockpit ไม่เคยบอกว่า 404 มาจาก route ไหน (#445 follow-up)** — จำลอง flow สลับโปรเจคของ PWA ยิง prod ครบ 26 projects ทุก route (history/sessions/activity/pulse/sse-ticket/image) ด้วย token+session ที่ถูก = 200 หมด แต่มือถือยังเด้ง → ไม่มีหลักฐานฝั่งไหนเลย · server: ทุก bare-404 reject เขียน `remote_reject` ลง events.log (`reason` = bad_secret_path/bad_token/no_bearer/locked_out/image_unservable/sse_bad_ticket/… + `route` หลัง secret segment ตัด query ทิ้ง — ไม่มี secret/token/ticket, throttle 60/นาที) · PWA: หน้า pairing บอก route ที่ 404 ต่อท้ายข้อความ (`(404: api/lead/history)`) ให้ screenshot เดียวพอวินิจฉัย · bump SW cache v30

## [v1.6.16] - 2026-08-30

### Fixed (แก้)

- **fix #445 (1.6.15) ไม่ถึงมือถือ — remote ยังเด้งไปหน้า token หลังอัป (#445 follow-up)** — service worker ของ PWA เป็น cache-first (`cached || network`) และ 1.6.15 แก้ `app.js` โดยไม่ bump `CACHE_NAME` (ค้าง v28 ตัวเดียวกับ build ที่พัง) → มือถือที่ติดตั้งไว้แล้วรัน app.js เก่าจาก cache ต่อไป · bump เป็น v29 ให้ SW install ใหม่ดึง shell สดจาก server + เพิ่ม test pin ว่า key ต้อง ≥ v29 · กฎ: แตะ `app.js`/`index.html` ต้อง bump `CACHE_NAME` ทุกครั้ง

## [v1.6.15] - 2026-08-30

### Fixed (แก้)

- **remote PWA หลุดไปหน้า pairing "session หมดอายุ" ทันทีที่สลับโปรเจค (#445)** — `apiFetch` ถือว่าทุก 404 บน `/api/*` ขณะถือ token = token ถูกเพิกถอน (ดีไซน์ zero-surface ตอบ auth ผิดเป็น 404 เปล่า) แต่ `/api/image` ก็ตอบ 404 เปล่าเวลารูปเสิร์ฟไม่ได้ (screenshot ที่ paste จาก desktop อยู่ใน image cache ของ CLI นอก project root, ไฟล์ถูกลบ) → history ที่มีรูปแบบนั้นสักรูปทำให้ `forgetToken()` ล้าง pairing ทั้งเครื่อง · `fetchImageBlob` ส่ง `allow404: true` — รูปหายเป็นแค่การ์ดหาย; route อื่นและ server ไม่เปลี่ยน · กระทบทุก install ตั้งแต่ #424 ไม่เกี่ยวกับ tunnel

## [v1.6.14] - 2026-08-30

### Fixed (แก้)

- **claude trust dialog default เป็น "No, exit" แล้ว auto-trust กด Enter ปิด pane ทิ้ง (#443)** — claude รุ่นใหม่ตั้ง cursor ที่ "No, exit" เมื่อโฟลเดอร์มี `.claude/settings.local.json` ที่ pre-approve permission (ทุกโปรเจคที่ import ใหม่) → `_auto_trust` เคยกด Enter เปล่าๆ = เลือก No แล้ว claude ปิดตัว หน้าจอค้างเป็นภาพ dialog กดอะไรไม่ไป · เพิ่ม `PtySession.trust_prompt_selects_no()` ตรวจแถวที่ cursor อยู่ แล้วกด ↓ ก่อน Enter ใน tick ถัดไป
- **done digest ค้างใน durable queue 7 ชม. จน user พิมพ์เอง (#440)** — draft-state ของ Lead pane ค้าง non-empty (Up/Down/paste ฝั่ง user ทำให้เข้า `unknown_nonempty` แล้วไม่มีทางออกจนกว่าจะมี Enter/Esc) → `_flush_pending_done_notices` ปฏิเสธตลอด · `_lead_can_accept_injection` reset state เมื่อหน้าจอแย้ง (claude composer ว่างจริงตาม #343 structural check) หรือค้างเกิน `DRAFT_HOLD_FORCE_RESET_S` (30 นาที) ที่ ready prompt + log `lead_draft_state_reset`
- **pane guard บล็อก push branch ของ worktree ตัวเอง + ตัดสิน isolation จาก cwd ของ hook อย่างเดียว (#438)** — worktree pane push ได้เฉพาะ `wt/<role>-<ts>` ของตัวเองแบบระบุชื่อ (`git push -u origin wt/...` ห้าม force/delete/`:`/`+`) เพื่อให้ CI ตรวจก่อน done · คำสั่งที่ระบุ `git -C <worktree>` หรือ `cd <worktree> &&` นับเป็น worktree แม้ cwd เป็น shared tree (pane ที่ respawn ไม่มี flag แต่ทำงานใน checkout เดิม)
- **`takkub worktree merge --role` เดา "ล่าสุด" เองเมื่อ role มีหลาย worktree (#439)** — ปฏิเสธแล้ว list `--branch` ให้เลือก (พร้อม dirty/commit ahead) · `--latest` ถ้าจะเอาใหม่สุดจริง · `takkub worktree clean --branch wt/...` ลบตัวเดียว
- **merge proposal ไม่เตือน conflict กับ base — Lead รู้ตอน merge ล้มแล้ว (#442)** — `merge_conflict_files()` (`git merge-tree --write-tree --name-only`) ใส่ชื่อไฟล์ที่จะชนใน proposal ตอน done · `takkub worktree merge` ปฏิเสธพร้อมชื่อไฟล์ก่อนแตะ tree · `--check` = dry-run
- **UI ค้าง 1.5–18 s จาก psutil บน Qt main thread (#437)** — console sweeper (ซ่อนหน้าต่าง console ของ process ลูก) เคยเป็น QTimer 250 ms บน main thread แล้วเดิน parent chain ผ่าน psutil ทีละ hop; ตอน process แตกเยอะ (codex เปิด pwsh ทุก tool call, pytest-xdist, pre-commit) = 5/8 stack dump ของ main_thread_stall → ย้ายเป็น daemon thread `console-sweeper` (หยุดที่ aboutToQuit) + จำกัด 16 หน้าต่างใหม่ต่อรอบ · resource governor เคยเรียก `psutil.cpu_percent`+`psutil.pids()` (เดิน process table ทั้งเครื่อง) ใน tick ของ GUI → `BackgroundSampler` อ่านบน worker thread ทุก 2 s, tick อ่านค่า cache อย่างเดียว

### Added (เพิ่ม)

- **redact secret ที่ cockpit ส่งต่อ (#441)** — module ใหม่ `secret_redact.py` (pure, ทุก provider): ค่าใน `KEY=value` ที่ชื่อ key เข้า pattern `*SECRET/*PASSWORD/*TOKEN/*API_KEY/*PRIVATE_KEY/*_KEY` และ literal ทรง JWT/`ghp_`/`sk-`/`xox?-`/`AKIA`/PEM ถูกแทนเป็น `<redacted:NAME>` (เก็บชื่อ key ไว้ debug) ก่อนเข้า done digest / merge proposal / `takkub send` / remote mirror · ต่อท้ายบรรทัดเตือน + event `forwarded_secret_redacted` (ไม่ log ค่า) · placeholder อย่าง `${VAR}`/`<paste-here>`/`changeme` ไม่โดน

## [v1.6.13] - 2026-08-29

### Added (เพิ่ม)

- **`takkub qa-gate --auto` เลือก tier จาก diff จริง (#436, user directive)** — อ่าน `git diff --name-only` (tree+index+untracked, tree สะอาด = HEAD~1..HEAD) แล้วพิมพ์ tier + เหตุผลเป็นแถวแรกของตาราง: แตะแค่ .css/asset/font/i18n json/md = `style` **ไม่รัน test suite เลย** (Node: typecheck/verify เท่านั้น, test/lint skip) · module logic = `targeted` pytest บนไฟล์ `tests/test_<name>*.py` ที่ map ได้ (Node: typecheck+test เพราะ narrow ไม่ได้ #368) · แตะ api/auth/schema/prisma/shared/lib/lockfile/tsconfig/ci/docker/config = `full` · source ที่ไม่มีเทส map → widen เป็น full ไม่เดา · CLAUDE.md + role frontend/mobile/qa + cli-reference บอกให้ specialist ใช้ `--auto` ก่อน `done` ทุก provider
- **`takkub ma` เช็ค GitHub code-scanning alert** — หัวข้อใหม่ดึง `gh api .../code-scanning/alerts?state=open` เรียงตาม severity แสดง path:line + URL; repo ไม่เปิด scanning = skip, `--no-net` = skip; แผน "ทำต่อ" เพิ่มข้อ fix/dismiss เฉพาะตอนมี alert (ก่อนหน้านี้ sweep บอก "พร้อม ship" ทับ alert high #43)

### Changed (เปลี่ยน)

- **qa-gate report ออกจาก repo** — full gate เขียน report ไป `<DATA_HOME>/runtime/qa-reports/` (ที่เดียวกับ events.log/qa-plans) แทน `docs/qa/` และ log ของแต่ละ step ไป `<DATA_HOME>/runtime/exports/` แทน `<repo>/runtime/` (ไม่สร้าง dir แปลกในโปรเจค Node) · ลบไฟล์ auto-generate `docs/qa/*-qa-gate*.md` 53 ไฟล์ — `docs/qa/` เหลือเฉพาะรายงานที่ qa pane/คนเขียน

### Fixed (แก้)

- **CodeQL #43 `py/overly-permissive-file`** — `resource_lock._write_exclusive` สร้าง lock file ด้วย mode 0o600 แทน 0o644 (lock มีแค่ pid+role ของ user เอง)

## [v1.6.12] - 2026-08-29

### Fixed (แก้)

- **gemini pane พิมพ์ `takkub done` เป็นข้อความแทนรันคำสั่ง → ledger ค้าง working (#435)** — idle watchdog อ่านจอ (provider-neutral): ถ้า pane idle แล้วบนจอมี `takkub done` เป็น text โดยไม่มี `ok:`/`err:` ตามหลัง → inject nudge ให้รันเป็น shell command จริง (cooldown 10 นาที, event `done_typed_as_text`)

## [v1.6.11] - 2026-08-29

### Added (เพิ่ม)

- **Remote: path รูปใน Lead reply แสดงเป็นรูปจริง + lightbox zoom (#434)** — path (absolute/relative/ใน quote/backtick · png/jpg/webp/gif) ที่ Lead พิมพ์ถึง กลายเป็น image card ใต้ข้อความ แตะ = lightbox บีบนิ้ว/ล้อ zoom · ลาก · double-tap · ไฟล์ส่งผ่าน `GET /api/image` (bearer+password, จำกัดใต้ project cwd / RUNTIME_DIR, เช็ค ext+magic+ขนาด, ทุก reject = 404 เปล่า) · compact summary ของ Claude Code แสดงเป็น pill บรรทัดเดียวแทนกำแพงข้อความ · resume picker กรอง session teammate ที่ spawn แบบ one-shot (first line = spawn trigger) เหลือแต่ Lead
- **`takkub spawn-service --name <n> -- <cmd>` / `--list` / `service-stop` (#429)** — service ที่ต้องอยู่รอด `done`/`close` (cloudflared, dev API) ให้ cockpit spawn นอก job/tree ของ pane (Windows DETACHED|BREAKAWAY_FROM_JOB · POSIX setsid) log ที่ `runtime/services/<project>/<n>.log` · single-instance kill ของ cockpit ข้าม PID เหล่านี้
- **`takkub lock <name> [--wait s]` / `unlock` / `lock --list` + `takkub kill --role <r> [--pid N]` (#430)** — advisory lock ต่อ project รอบ shared build dir (ไฟล์ใน `runtime/locks/` ใช้ได้แม้ cockpit ค้าง, ติด = exit 3 บอก role ที่ถือ, TTL 30 นาที) · Lead ฆ่า process ใต้ pane อื่นได้โดยไม่ต้องไล่ PID (audit `pane_children_killed`) · role docs devops/qa บังคับ wrap build
- **งาน UI จบในรอบเดียว (#433, user directive)** — frontend/mobile เป็น browser role แล้ว ต้อง self-verify ด้วย screenshot จริง (390px + 1440px, path ใน done note) · `done` ของ task ที่เป็น UI ถูกปฏิเสธถ้าไม่มี path ภาพจริง/note บอก "ยังไม่ได้เปิดจริง/route ไป qa" (`orchestrator_text.ui_evidence_gate`, opt-out `[no-ui]`, `--force`) · qa เหลือ regression/e2e/cross-model · role file + role-and-workflow.md อัปเดต ใช้ทุก provider

### Fixed (แก้)

- **codex pane: task ยาว ~1.5KB ถูกตัดกลางคัน ไม่กด Enter (#424)** — codex ไม่มี file-read tool จึงไม่ได้ pointer handoff (#273) ถูก paste ทั้งก้อน → writer แตก paste เป็นก้อนละ 300 ตัวอักษร ห่าง 60ms (`ProviderSpec.paste_chunk_chars/paste_chunk_delay_ms` เฉพาะ codex) ตัดที่ขอบ escape sequence/ตัวอักษร ไม่ตัดกลาง marker หรือ UTF-8
- **`takkub report publish --name <ไม่มีนามสกุล>` → 'unsupported extension' (#425)** — ใช้นามสกุลของไฟล์ต้นทางให้อัตโนมัติ
- **auto-issue `stuck_pane_recover` เปิดใบจาก chain เดียว (#427)** — devops ×3 ใน 20 นาที = close→respawn→ยังค้างจนถึง STUCK_RECOVER_MAX คือปัญหาเดียว → rule นับเป็น chain ต่อ pane (pane เดิมภายใน 15 นาที = 1)
- **`takkub wait` (#428 #431)** — `--role a,b,c` แตกเป็นหลาย role ทั้ง CLI/server · role ที่ไม่เคย spawn → ok=False exit 2 (เดิม "all roles resolved") · orchestrator bridge timeout (main_thread_stall 16.6s ตอน worktree merge) retry 3 ครั้งก่อนตาย · wait ที่พังเอง exit 2 แยกจาก exit 1 (role ยัง pending) · ESC-led chunk ภายใน 5s หลัง cockpit เขียน digest/notice เข้า Lead PTY = terminal reply ไม่ใช่ user input (`lead_user_input_suppressed_post_inject`) — ไม่ interrupt wait เพราะ notice ของ cockpit เองอีก
- **`takkub close --role X` หลัง worktree merge ตอบ 'no pane open' exit 2 บางครั้ง (#432)** — role ที่รู้จักแต่ไม่มี pane = ok no-op; ชื่อผิดยัง error

## [v1.6.10] - 2026-08-28

### Fixed (แก้)

- **Usage/limit panel: Gemini แสดง 'อัปเดตเมื่อ ~6 เดือนก่อน' ทั้งที่ pane gemini รันอยู่ (#423)** — ค่าที่อ่านได้คือ cache ของแอป Antigravity (`~/.antigravity_cockpit/cache/quota_api_v1_plugin`, updatedAt 27 ก.พ. จริง) เพราะ agy CLI ไม่มี usage API/ไม่เขียน cache นี้ — adapter รู้และส่ง `GEMINI_STALE_HINT` มาแล้ว แต่ Remote UI แสดง hint เฉพาะ status unsupported/error → การ์ด stale เห็นแค่เวลาเก่า · แก้: การ์ด stale แสดง hint ด้วย + เขียน hint ให้ตรง ("agy CLI ไม่มี usage API — ตัวเลขนี้คือ cache ของแอป Antigravity ครั้งล่าสุด")

## [v1.6.9] - 2026-08-28

### Added (เพิ่ม)

- **#422 reliability contract (cherry-pick จาก roadmap review)** —
  (1) ทุก `*_pane_recover` event มี `reason` เป็น enum ปิด (`orchestrator_text.RECOVERY_REASONS`: `content_static` · `idle_no_response` · `child_alive_grace_expired` · `no_first_content[_retry_failed]` · `auth_failed` · `account_pending`) + `snapshot` (5 บรรทัดท้ายจอหลังกรอง spinner, วินาทีตั้งแต่ byte/content/assign ล่าสุด, child process) + `recovery_id` ที่ event `*_recover_respawn`/`*_pane_respawned` ใช้ร่วม → `takkub ma` สรุป "เหตุผล recovery: idle_no_response ×2 · …" ได้เลย ไม่ต้องไล่ log มือเหมือนตอนปิด #418 ·
  (2) **ProviderSpec capability matrix** (`provider_spec.capability_matrix/capability_state`, 12 capability × supported/partial/unsupported/experimental) derive จาก flag ที่ engine branch จริง (ไม่พิมพ์มือ ไม่ drift) + `capability_overrides` ต่อ provider · `takkub doctor` เพิ่ม `[provider-capabilities]` INFO ต่อ provider · engine log `provider_capability_fallback` ทุกครั้งที่เดินทาง degraded (skills → instruction bridge บน provider ที่ไม่มี Skill tool, resume ถูกปฏิเสธ) — ห้าม fallback เงียบตามกฎ multi-provider ·
  (3) `done`/`close` event มี `project` + `session_uuid` ให้ correlate กับ recovery chain ·
  (4) **`takkub skills list [--global] [--project X]`** (ชื่อ · scope global/project/built-in/repo · path — resolve junction แล้ว, global ที่ยังไม่ถูก link ก็แสดง) และ **`takkub skills effective --role R [--provider P]`** (Skill Matrix × bridge ของ provider: native Skill tool vs instruction-only, ชี้ skill ที่ assign แต่หาไฟล์ไม่เจอซึ่งเดิมถูก drop เงียบตอน spawn) · tests 22 ตัว

- **Global skills — skill ส่วนกลางระดับ cockpit ที่ทุกโปรเจค + ทุก provider เห็น (#419)** — store ใหม่ `DATA_HOME/skills/<name>/SKILL.md` (`config.GLOBAL_SKILLS_HOME`) ใช้ surface เดียวกับ project-skills: `ensure_project_skill_links` junction/symlink ทุก skill กลางเข้า `<project>/.claude/skills/` ตอนเปิด tab **และตอน spawn** (skill ของ project ชื่อซ้ำชนะ ไม่ clobber) → claude/codex/agy ที่ discover จาก cwd เห็นเหมือน skill project, provider ที่ใช้ instruction-bridge (Skill Matrix appendix) ก็ scan เจอจาก root เดียวกัน · Settings › New Skill มี checkbox **Global skill** · `takkub migrate-skills --to-global <name>` ยก skill จาก central ของ project ขึ้นชั้นกลาง (refuse ถ้าชื่อซ้ำ/ยังไม่อยู่ใน central) · `takkub assign --cwd <GLOBAL_SKILLS_HOME>` ผ่าน allowlist แล้ว Lead delegate การเขียน skill กลางได้ตามกฎ (ไม่ต้อง Write เอง) · tests 10 ตัว

### Fixed (แก้)

- **พิมพ์ใน Lead pane แล้ว echo ช้า / กด Enter ไม่ขึ้นทันที (prod 1.6.8, saas_admin 5 pane)** — `py-spy record` ตัว cockpit ตอนอาการเกิด: 32% ของ sample ทั้งหมดอยู่ใน `graft_autobuild._sync_staging`/`_stat_or_none` — `resync_staging_only()` จาก idle-watchdog tick 5 วิ ของทุก pane (throttle 15 วิ/cwd) เดิน `git ls-files` + stat ไฟล์ทั้ง project (2,243 ไฟล์ ×2) + `os.walk` staging ใน Python thread ทุกรอบแม้ไม่มีอะไรเปลี่ยน → GIL convoy แบบเดียวกับ `ram_report` (1.6.4) main thread ตอบ keystroke ช้า · ไม่ใช่ main_thread_stall (≤1.7s ห่างๆ) ไม่ใช่ CPU peg
  → แก้: `_tree_fingerprint()` = sha256(`git rev-parse HEAD` + `git status --porcelain -z -uall`) ต่อ target (subprocess, ไม่ถือ GIL, ~50ms) — fingerprint เท่าเดิม + staging มีอยู่ → ข้ามทั้งรอบ; None (ไม่มี git/ไม่ใช่ repo) → เดินเต็มเหมือนเดิม · tests 3 ตัว
- **done digest ติดป้าย `⚠️ [unverified origin — <role> respawned since queued]` ทุกใบทั้งที่ pane ไม่ได้ respawn (#421)** — trace จาก events.log: `done 14:46:54 → close 14:46:56 → lead_inbox_digest 14:46:57` — `done()` ปิด pane อัตโนมัติก่อน digest debounce ยิง ทำให้ `_current_pane_identity` เป็น None แล้ว `_provenance_stale` fail-safe เป็น stale=True ทุกครั้ง → ตอนนี้ "ไม่มี pane live" + token เป็นตัวที่ cockpit นี้ mint เอง (`_pane_token_minted_at`) = pane ปิดตามปกติ ไม่ติดป้าย; token ที่ไม่เคย mint (replay/forge/cockpit restart) ยังติดป้ายเหมือนเดิม (#228 true-positive คงอยู่) · tests 2 ตัว
- **`takkub wait` จบด้วย "interrupted by user input" ซ้ำ 3 ครั้งติด (4s/16s/36s) ทั้งที่ inbox ว่างและไม่ได้พิมพ์ (#420)** — ทางเดียวที่ stamp `_lead_last_user_input_ts` ได้คือ byte จาก xterm.js ของ Lead pane; filter auto-reply เดิม (#357) รู้จักแค่ CPR/DA/DSR/OSC/focus/paste แต่ไม่รู้จัก reply ที่ TUI สมัยใหม่ query: DECRPM `ESC[?2026;2$y` (synchronized output), kitty keyboard `ESC[?0u`, XTWINOPS `ESC[8;r;ct`, DCS `ESC P … ESC \` (XTVERSION/DECRQSS) → เพิ่มทั้ง 4 token · เพิ่ม event `lead_user_input_stamp` (repr 64 byte แรก) เฉพาะ chunk ที่ขึ้นต้นด้วย ESC และผ่าน filter — รอบหน้าถ้ายังหลุดจะเห็นลำดับ byte ตัวจริงใน events.log แทนต้องเดา · tests +10 case

## [v1.6.8] - 2026-08-27

### Fixed (แก้)

- **codex pane ค้างหน้า `Starting MCP servers (0/3)` ~110 วิทุก spawn ทั้งที่ MCP server พร้อมใน 2-3 วิ (#416)** — log ของ codex เอง (`logs_2.sqlite`) ยืนยัน server ทุกตัวตอบ `initialize` + `startupStatus` ครบใน ~2 วิ แต่ TUI ใน pane ไม่ repaint/ไม่โชว์ prompt จนกว่าจะมี input ใดๆ เข้ามา (พิสูจน์สด: `takkub send "."` ที่ +30 วิ → "Working" ทันที ข้อความเข้า composer) → delivery รอ marker จน blind-paste 90 วิ / boot-stall 110 วิ; reproduce นอก cockpit (ConPTY เดียวกัน, argv/env/cwd เดียวกัน) ไม่ค้าง — trigger ใน pane ยังไม่ชี้ตัว
  → แก้: knob ใหม่ `ProviderSpec.boot_splash_paste_after_s` (codex 10 วิ, env `TAKKUB_BOOT_SPLASH_PASTE_AFTER_S_CODEX`, provider อื่น 0 = เดิม) — `_send_when_ready` เห็น MCP splash + ไม่มี modal + ผ่าน 10 วิหลัง session ขึ้น → paste+Enter เลย (event `task_deliver_boot_splash_paste`) แล้วเข้า acceptance-verify/re-deliver ปกติ · E2E บน dev: codex qa (3 MCP) task ถึงมือ **12 วิ** (เดิม 109-113 วิ), gemini ไม่กระทบ (21 วิ ตาม #404 เดิม)

## [v1.6.7] - 2026-08-27

### Fixed (แก้)

- **`takkub close --role <role>#N` ตอบ `unknown role` ปิด pane instance ไม่ได้ (#409)** — pane `frontend#4` ที่ยังค้างคิว resource governor (assign ตอบ ok แล้วแต่ spawn ยังไม่รัน) ไม่มี entry ใน pane map → close คืน unknown role ทั้งที่ `status` โชว์ queued อยู่
  → แก้: `close()` หา pane ไม่เจอ → fallback `_cancel_queued_resource_task()` (helper เดียวกับ `task cancel` #303) ยกเลิกคิว + ปิด ledger · role ที่ไม่รู้จักจริงยังได้ unknown role เหมือนเดิม + 4 tests
- **done digest หลัง Lead restart = `merge:ไม่ทราบ · snapshot ตอน assign ไม่ครบ` ไม่มี merge proposal (#410)** — `snapshot_state()/restore_teammates()` ไม่เคย persist `PaneState.worktree` / `assign_base_sha` / `assign_git_root` / `assign_dirty_snapshot` → restart คร่อม assign→done ทำ bookkeeping หายจาก memory
  → แก้ 3 ชั้น: persist+restore ครบใน session snapshot · `WorktreeManager.rediscover_worktree()` สร้าง branch/git_root/base_sha (merge-base กับ HEAD) จาก `git worktree list` เมื่อ bookkeeping หาย (รันใน `collect_done_git_facts` นอก Qt thread ตาม #408) · `takkub wait` ที่ตอบ "no longer active" หลัง restart แนบคำสั่ง `takkub wait --role …` ให้ resume (ไม่ auto re-arm เพราะแยกจาก `--cancel` ไม่ได้) + 15 tests
- **`takkub worktree clean` เก็บกวาดไม่จบในรอบเดียว (#411)** — ทิ้ง `.trash-*` (node_modules 518MB) ต้องรัน `--orphans` ซ้ำ · `--force` ลบ dir แต่ branch `wt/*` ค้าง · dir ว่างเหลือหลัง `--orphans`
  → แก้: `sweep_trash()` ลบ `.trash-*` ทุกรอบ clean (ของที่ผ่าน safety check มาแล้ว) · `branch -D` เช็คผล+retry · `--orphans` verify ซ้ำหลังลบ · `_rmtree_long_path_safe` retry 3× กัน Windows file-lock ชั่วคราว + 10 tests
- **watchdog เตือน Lead "ค้าง 1228s" ทั้งที่ idle รอ user · heavy_project_limit บล็อกเงียบ · done เตือน vite build ที่จบแล้วจะถูก kill (#412, รายงานจาก macOS/opencode)**
  → watchdog: Lead ได้ grace 30 นาที (`LEAD_DONE_IDLE_GRACE_S`) หลังทีมทุกคนเลิก working ก่อนนับ stale-marker (provider-agnostic ไม่พึ่ง marker text) · status/list: `display_state` tier ใหม่ `queued:<reason>` + บรรทัด `⏳ <เหตุผล>` ครอบ re-assign บน pane เดิมที่ถูก governor คิว (เดิมหายเงียบ) · shard fan-out โชว์ reason ของ shard ที่โดนบล็อก · `_live_non_scaffolding_children` ข้าม zombie (POSIX `STATUS_ZOMBIE`) / re-check `is_running()` (Windows) ก่อนเตือน + 14 tests
- **`takkub mcp deny --role qa chrome-devtools` ตอบ ok แต่ allowlist ไม่เปลี่ยน (#414, รายงานภายนอก)** — `deny_item()` บน role ที่ยังไม่มี override ถือว่า "ไม่มีอยู่แล้ว" คืน True โดยไม่เขียน ทั้งที่ effective list มาจาก built-in default
  → แก้: materialize default ก่อนลบ (เหมือน `allow_item`) · `cmd_mcp`/`cmd_plugins` verify effective list หลัง write — ไม่เปลี่ยน = `ok=False` บอกชัด · typo `denyed`→`denied` · ข้อความ deny บอกว่าบังคับได้เฉพาะ claude/codex (gemini/opencode/kimi/cursor ไม่อ่าน policy — gap เดิม #103/#121)
- **test hygiene** — suite รั่ว `context/last_context_trace.json` ลง repo root (`config.DATA_HOME == REPO_ROOT` บน dev checkout ไม่ถูก isolate) → conftest isolate `DATA_HOME`+`REPO_ROOT` ทั้ง suite + session guard fail ถ้ามี leak · `test_doctor` mock ขาด `check_rtk_ripgrep` แดงบนเครื่องไม่มี `rg` (#413) + drift guard derive จาก `run_all_checks` · `test_subprocess_no_window_guard` false-positive กับ GitRunner param ชื่อ `run` → rename `git_run` · `test_lead_project_rules` flaky บน windows CI (#415) = fixture ไม่ isolate `lead_context.RUNTIME_DIR` → xdist worker แย่งเขียน `lead-context.md` ไฟล์เดียวกัน

## [v1.6.6] - 2026-08-26

### Fixed (แก้)

- **codex / gemini / opencode ที่เปิดจาก IDE คิดว่าตัวเองเป็น pane ของ cockpit** — spawn ปลูก `AGENTS.md` (takkub-managed) ไว้ที่ root โปรเจคเพื่อให้ provider ที่ไม่ใช่ claude discover เอง แต่**ไม่เคยมีโค้ดลบ**
  → พบจริง 18 ไฟล์ค้างใน 14 โปรเจค (รวม `GEMINI.md` จากเวอร์ชันเก่า) CLI ที่เปิดเองในโปรเจคนั้นอ่านเจอ "You are running inside an agent-takkub pane" · config home แยก (`CODEX_HOME`/`CLAUDE_CONFIG_DIR`) ช่วยไม่ได้เพราะไฟล์อยู่ในโปรเจค
  → แก้: `codex_agents_md.remove_managed_context_files()` ลบเฉพาะไฟล์ที่บรรทัดแรกมี marker `takkub-managed` (ไฟล์ของ user ไม่แตะ) เรียกจาก `close()` / exit ไม่คาดคิด (เมื่อไม่มี pane อื่นใช้ cwd เดียวกัน) และตอนปิด cockpit (`release_all_planted_context`, รวม Lead) · spawn ครั้งหน้าปลูกใหม่เอง
  · **`takkub cleanup agents-md [--dry-run] [--yes] [--path DIR]`** กวาดของเก่าทุก project path ที่ลงทะเบียน — รันหลังอัป 1 ครั้ง

## [v1.6.5] - 2026-08-26

### Fixed (แก้)

- **Lead ค้าง 3–30 วิ ตอน `assign --isolation worktree` / `done` (#408)** — คลาสที่ 1.6.4 ยังไม่ได้แก้: `git worktree add` (assign) และ `merge-tree` / `diff --stat` / `status` (digest + merge proposal ตอน done)
  รันบน Qt main thread ตรงๆ (boot.log SOFT-stall dumps 10 ครั้ง) → `cli_server` ย้ายไป worker thread: `Orchestrator.worktree_assign_inputs()` / `done_git_inputs()` (อ่าน state เท่านั้น) → thread รัน
  `WorktreeManager.create()` / `collect_done_git_facts()` → ส่งกลับ main thread ผ่าน `_mainThreadCall` signal → `assign(worktree_prepared=…)` / `done(git_facts=…)` (`_compute_digest_facts` ข้าม git ทุก call เมื่อมี facts)
  · worktree ที่เตรียมไว้ตาม governor deferral ไปด้วย ไม่ถูกทิ้งเป็น orphan · orchestrator ที่ไม่มี hook (test fakes) / pane ไม่มี state → path เดิม synchronous ทุกอย่าง
- **QA/Codex pane ถูกตัดที่ 300s ทั้งที่ยังอยู่ใน MCP startup budget ของตัวเอง (#407)** — `BOOT_STALL_CEILING_SEC` 300 ถูกตั้งก่อนยุค MCP injection (startup 120s/server) → spawn จำ `PaneState.mcp_server_count`
  จาก argv จริง (`describe_mcp_handshake`) → ceiling = `max(300, 110 + 120 × N)` (`MCP_STARTUP_TIMEOUT_SEC`, env `TAKKUB_MCP_STARTUP_TIMEOUT_SEC`) ทุก provider เท่ากัน (#103) · pane ไม่มี MCP = 300 เท่าเดิม
  · notice boot-timeout FAILED บอกด้วยเมื่อ RAM ว่างต่ำกว่าเส้น governor (เคส #407 ว่าง 11%) — cold start ช้าเพราะเครื่อง ไม่ใช่ pane เสีย

## [v1.6.4] - 2026-08-26

### Fixed (แก้)

- **Lead pane พิมพ์แล้วไม่ขึ้น / ค้างเป็นวินาที (main_thread_stall 500–977 ครั้ง/วัน ตั้งแต่ ≤ 08-23, รวมค้าง 15–39 นาที/วัน)** — root cause ไม่ใช่เครื่องอืด (RAM ว่าง 11GB, disk idle) แต่เป็น **GIL starvation**:
  RAM chip (`ram_report.collect_ram_report`, #364 lever 6) เรียก `psutil.Process.ppid()` ทีละ descendant — บน Windows psutil สร้าง `ppid_map()` ของ**ทั้งเครื่อง**ใหม่ทุก call ใน C ext ที่ไม่ปล่อย GIL
  (28 descendants × 381 procs) → ถือ GIL 0.7–2 วิ ทุก 15 วิ (`py-spy --gil` = 51% ของ GIL samples; `py-spy dump` ระหว่าง stall เห็น thread นี้ถือ GIL คนเดียวขณะ main thread รออยู่ใน `EnumWindows`/`Path.stat`)
  — การย้ายไป QThreadPool worker ไม่ช่วยเพราะ C call ถือ GIL ข้าม thread → แก้: snapshot `ppid_map()` **ครั้งเดียว** (0.27s → 0.02s ต่อรอบ) · stall ยาว 3–30 วิ จาก `git` subprocess บน main thread (assign/done/diffstat) เป็นคนละคลาส ยังไม่แก้ในรอบนี้
- **Chrome ที่ cockpit เปิดให้ qa/critic/designer ค้าง ~500MB (8 process, about:blank) หลัง pane ปิด จนกว่าจะปิดแอป (#406)** — `close_native_chrome` เคยถูกเรียกแค่ตอน shutdown → เพิ่ม `_schedule_native_chrome_idle_release`:
  เมื่อ pane browser ตัวสุดท้าย (non-shard, #92) ปิดหรือ exit ไม่คาดคิด → รอ grace 60 วิ (กัน stuck-watchdog close→respawn 2 วิ / done→assign ถัดไป) → เช็คซ้ำว่ายังไม่มี pane ใช้ → `taskkill /T` บน daemon thread (ไม่บล็อก Qt) · spawn ใหม่ระหว่าง grace = ยกเลิกอัตโนมัติ
- **QA pane ค้างที่ graft MCP boot ไม่มี timeout/fallback (#405)** — claude `.mcp.json` ไม่มี `startup_timeout_sec` แบบ codex → ใส่ env `MCP_TIMEOUT=120000` (startup handshake ceiling ของ Claude Code) ให้ทุก pane ที่ operator ไม่ได้ตั้งเอง
  = ค่าเดียวกับ `_CODEX_DEFAULT_STARTUP_TIMEOUT_SEC` (#351) → server ที่ไม่ตอบใน 2 นาทีถูก mark failed แล้ว pane boot ต่อ · gemini ไม่มี startup knob (settings.json `timeout` = per-request) → gap #103

## [v1.6.3] - 2026-08-26

### Fixed (แก้)

- **watchdog เตือน "ไม่ active" / idle_reminder ทุก 90 วิ / harvest_hint +10 นาที ใส่ pane ที่กำลังทำงาน (#391 #394 #395 #398)** — regression จาก 1.6.2 (d047ab4):
  Claude Code รุ่นปัจจุบันวาง `esc to interrupt` บนบรรทัด footer **เสมอ** (busy หรือไม่ก็ตาม) และ spinner ไม่มี `(esc to interrupt)` อีกแล้ว → การตัดทั้งบรรทัด footer
  ออกจาก blocker scan ทำให้ไม่เหลือ busy indicator เลย → แก้: ตัดเฉพาะ substring `esc to interrupt` และเฉพาะเมื่อมีหลักฐาน background จริง (`← for agents` / `N shell` / `N agent`)
  + รู้จัก spinner line เปล่า (`✻ sock-hopping… 3`) เป็น busy + `PtySession.has_background_work()` แยกคำถาม "ready" กับ "ยังมีงาน background" · idle loop/harvest/compact เช็ค tool marker + progress ledger ก่อนเตือน
- **`takkub wait` ถูกตัดซ้ำด้วย user_input เดิม (#393 #396)** — `begin_wait` attach ใช้ `started_ts` เดิม → stamp เดียว interrupt ทุก 4 วิ → latch `_wait_user_input_ack_ts` ต่อ project
- **pane ตายเงียบ / boot ไม่ทัน (#387 #397)** — pane exit ไม่มี done-report แจ้ง Lead + snapshot 40 บรรทัดสุดท้ายไว้ `runtime/sessions/<date>/<project>/<role>-last-output.txt` · boot-ceiling reprobe เมื่อ main thread stall
- **gemini/agy รับ task ไม่ได้เพราะ paste เร็วกว่า account verification (#404 — user directive)** — `ProviderSpec.post_boot_settle_s` (gemini = 8 วิ, override `TAKKUB_POST_BOOT_SETTLE_S_GEMINI`) รอหลัง boot ก่อน paste+Enter, เห็น banner "verifying your account" = reset นับใหม่, paste แล้ว banner กลับมา = re-deliver อัตโนมัติสูงสุด 3 ครั้งแล้วแจ้ง Lead
- **pane_guard (#399 #400)** — rule ใหม่ `host_network` บล็อก `netsh wlan connect` / `ipconfig /release` / `route add` / `networksetup -set*` ฯลฯ (host network เป็นของ user) + แจ้ง Lead เมื่อบล็อก · git-block บอก pane ให้ `takkub done "พร้อม commit: …"` แทน retry วน · role files 16 ไฟล์ + docs อัปเดต
- **`takkub worktree merge --role backend` merge ของ `backend#3` แทน (#403)** — role match เป็น `^wt/{slug}-(\d+)$` แบบ exact
- **qa-gate / doctor / conftest (#388 #401 #402)** — status `ENV_GAP` (exit 78) แทน FAIL ปลอมเมื่อ env ขาด, fallback unittest, `--exec`, wheel-build fixture ล็อกร่วมกัน, `doctor` เช็ค `rtk`+`rg`
- **report แนบไฟล์ binary + ส่งเข้าห้องแชท (#389 #390 #392)** — `.docx .xlsx .pptx .zip .csv .txt` เป็น `Content-Disposition: attachment` (cap 50MB), `report publish --send` / `send --file` ส่งไฟล์ไป remote channel (fallback เป็นลิงก์)
- **CodeQL #41 `py/http-response-splitting`** — `Content-Disposition` ประกอบจาก `path.name` ที่ resolve แล้ว + whitelist `[A-Za-z0-9._-]` ใน helper เอง

## [v1.6.2] - 2026-08-25

### Fixed (แก้)

- **Lead ถูกอ่านว่า "กำลังทำงาน" ทั้งที่ว่าง ตลอดเวลาที่มี background agent/shell** (พบจริง 2026-08-25 — notice #343 "lead เงียบต่อเนื่อง 24s"
  เตือนผิดทุก cooldown) — Claude Code รุ่นใหม่โชว์ `· esc to interrupt · ← for agents` บน**บรรทัด footer** (`⏵⏵ bypass permissions on
  (shift+tab to cycle) · esc to interrupt · ← for agents` / `· 1 shell · esc to interrupt ·`) ขณะช่องพิมพ์ idle รับ input ได้ แต่ cockpit ใช้
  `esc to interrupt` เป็น hard blocker → Lead delivery รอทั้งที่ pane ว่าง, compact idle episode ถูกตัด, stale-marker เตือนผิด
  → แก้: hard-blocker scan ข้ามบรรทัด footer chrome (`shift+tab to cycle` / `bypass permissions`) — spinner จริง `✻ … (esc to interrupt)`
  อยู่คนละบรรทัดจึงยัง busy เหมือนเดิม · doctor `ready_marker_selftest` เพิ่ม 2 เคส + 3 tests (`test_pty_ready_prompt.py`)

## [v1.6.1] - 2026-08-25

### Fixed (แก้)

- **UI ค้างเป็นวินาทีทั้งที่ CPU ต่ำ (#386)** — `main_thread_stall` 45 ครั้ง/6 ชม. สูงสุด 18.8s → root cause (จาก watchdog stack dump
  ใน boot.log): main thread อ่านไฟล์ JSON เล็กๆ ซ้ำทุก tick — ledger ทุกโปรเจค (pending list ทุก 6s), `role-models`/`role-providers`
  (`effective_provider_for` ทุก idle-check + status header), projects registry, `role_messages` — ตอน disk ช้าแต่ละ read กิน 1–10s
  → แก้: `cached_read.read_cached` (stat เดียวต่อ poll, ใช้ค่า parse เดิมถ้า mtime/size/inode ไม่เปลี่ยน, ไฟล์ที่เพิ่งเขียน <2s
  อ่านใหม่เสมอ) ครอบ `legacy_reader.read_json` / `task_ledger._load_state` / `role_messages.read` · pending-projects scan
  ย้ายไป `QThreadPool` + 8 tests (`test_cached_read.py`, `test_project_nav.py`)
- **`/compact` ยิงซ้ำทั้งคืนบน pane ที่ไม่มีอะไรใหม่** (user report) — `proactive_idle_compact` ×18/2 วันบน Lead pane เดิม → root cause:
  idle episode จบทุกครั้งที่ ready-marker วูบ/hook session report → episode ใหม่ = compact ใหม่บน context ที่ compact ไปแล้ว
  → แก้: `PtySession.output_bytes_total` + gate `PROACTIVE_COMPACT_MIN_NEW_OUTPUT_BYTES` (8 KiB, env override, 0 = ปิด) — ไม่มี output
  ใหม่ตั้งแต่ compact ครั้งก่อน settle = ไม่ยิง (log `proactive_idle_compact_skipped`) + 1 test (`test_idle_watchdog.py`)
- **reviewer (codex) pane ค้างที่ TUI boot แล้ว respawn วน 3 รอบ (#380, #379)** — codex 0.149 วาด composer + `? for shortcuts`
  ก่อน init เสร็จ (banner ยัง `model: loading`) ทุก ready rule จึง match → cockpit paste task เข้า TUI ที่ยังโหลด → หาย → verify fail
  → auto-recover เข้า race เดิม → แก้: `model:/directory: loading` เป็น boot-phase marker ใน delivery window (`_BOOT_MARKER_TAIL_ROWS`)
  paste รอจน ready จริง + 1 test (`test_pty_ready_prompt.py`)
- **pane_guard บล็อก `git merge-base` (read-only) และบังคับ worktree pane วิ่งหา Lead ทุกครั้งที่ต้อง sync base (#385)** —
  `merge` match `merge-base` เพราะ `-` เป็น word boundary → แก้: subcommand จบด้วย `(?![\w-])` (merge-base/merge-tree/commit-tree/
  checkout-index ผ่าน) · `git merge <base>` **อนุญาตภายใน worktree ของ pane เอง** (branch ตัวเองเท่านั้นที่ขยับ; บน shared tree ยัง
  Lead-only, push/rebase/checkout ห้ามเหมือนเดิม) · rule text + worktree hint อัปเดต + 14 tests (`test_pane_guard.py`)
- **`takkub qa-gate` (full) ตายบน Windows กับ Node monorepo (#378)** — ชื่อ step `typecheck:apps/admin` ถูกใช้เป็นชื่อไฟล์ log ตรงๆ
  (`:` ผิดกฎ NTFS → Errno 22, `/` กลายเป็น dir ซ้อน) → แก้: `_log_stem` sanitize ทุกตัวนอก `[A-Za-z0-9._-]` เป็น `-` ทั้ง 2 OS
  + 8 tests (`test_qa_gate.py`)

### Changed (ปรับ)

- deps: ruff 0.16.4 (pin + pre-commit rev) · dependabot ignore PyQt6 ด้วย `versions: [">=6.9"]` (update-types กัน range widen
  ไม่ได้ — #138/#147/#384 ครั้งที่ 3) · actions: setup-node 7, upload-artifact 7, codeql-action 4.37.8

## [v1.6.0] - 2026-08-24

### Removed (ถอนออก)

- **OpenViking ถูกถอนออกจากผลิตภัณฑ์ทั้งหมด** (user decision — pack `docs/plans/remove-openviking-2026-08-24/`) — ฟีเจอร์บังคับให้มี
  AI embedding provider (จ่าย API หรือรัน Ollama) ขัดกับหลัก "ง่ายและฟรี" ของระบบ · ลบ: managed runtime ทั้ง package
  (`openviking/`), HTTP adapter/source/indexing, `merge_openviking*` ใน Context Builder, หน้า Settings + Setup Wizard,
  boot auto-start/shutdown wiring, CLI `takkub ov *`, doctor rows, secrets backend — **~7,600 บรรทัดออก** · เก็บครบ:
  Brain / Conversation / Graft / Obsidian local resources / context gate (small/medium/large) / generic trace / `apply_scope_and_trust`
  · env `TAKKUB_OPENVIKING_*` เก่าถูกเมินอย่างปลอดภัย ไม่ crash · regression suite ใหม่ (`test_remove_openviking_regression.py`):
  ไม่มี module/CLI/network/process ของ OpenViking เหลือใน boot/assign path
- **`takkub cleanup openviking`** (ใหม่, แทน `ov *` ทั้งหมด) — ล้าง runtime เก่าจาก 1.5.0 อย่างปลอดภัย: ตรวจ ownership ผ่าน PID file
  เดิม, โชว์ path+ขนาด, ขอ confirm (`--yes`), stop เฉพาะ process ที่ Takkub เปิดเอง (external ไม่แตะ), ลบ venv/log/state,
  `--purge-data` เท่านั้นถึงลบ config/data

### Changed (ปรับ)

- **Settings จัดใหม่ให้เรียบ** (user directive "หน้าไหน auto แล้ว เอาออก") — ลบหน้า: Role Overlap (read-only diagnostic ซ้ำ doctor),
  Core V2 Overview (flag default-on ตั้งแต่ 1.0.84, doctor โชว์เหมือนกัน), Core V2 Migration (auto-migrate ตอน boot #361 ทำแทนแล้ว)
  · Knowledge & Design 4 หน้า → 1 หน้า "Knowledge" (3 tab: Knowledge/Design Tools/Context Debug) · Accounts & Pools/Routing/Brain/
  Scheduler/Performance → section **ADVANCED** พับเก็บ default (จำสถานะกาง/พับ, เข้าหน้าใน section ที่พับ = auto-expand)
  · nav เห็นทันทีเหลือ 9 แถวจากเดิม 21 หน้า

## [v1.5.0] - 2026-08-24

### Added (เพิ่ม)

- **OpenViking แบบ Managed Local — ติดตั้ง/รันให้เองอัตโนมัติ ไม่ต้อง Docker ไม่ต้องเปิด terminal เอง** (pack
  `docs/plans/openviking-managed-local-2026-08-24/` · reviewer `docs/audit/2026-08-24-openviking-managed-review.md` SHIP หลังแก้ HIGH+MEDIUM ครบ) —
  ผู้ใช้แค่ Settings › Knowledge & Design › OpenViking → **[Install & Enable]** → Setup Wizard (provider/model ตาม upstream schema จริง:
  volcengine/openai/kimi/glm/ollama — ollama = local ล้วนไม่ต้องมี key) → Takkub สร้าง venv แยกที่ `~/.agent-takkub/services/openviking`,
  `pip install openviking`, เขียน ov.conf, start `openviking-server` ที่ 127.0.0.1 (port 1933 หรือ free port ถ้าชน — ถ้ามี OpenViking
  ตัวอื่นรันอยู่แล้วและ healthy จะ**ใช้ร่วมกันเลยไม่เปิดซ้ำ** เช่น dev+prod cockpit ใช้ตัวเดียวกัน) แล้ว poll health
  - เปิด Cockpit ครั้งถัดไป → auto-start ให้ (ถ้าติ๊ก Start automatically) · ปิด Cockpit → stop เฉพาะ process ที่ตัวเองเปิด
    (**external process ไม่โดนฆ่าเด็ดขาด** — owner_pid+create_time guard แบบเดียวกับ remote tunnel) · crash → bounded restart backoff
  - Settings: Status/Runtime/Address/Version · Start/Stop/Restart · Repair (venv `--clear` สร้างใหม่จริง) · Update (explicit เท่านั้น,
    เก็บ prior version) · Remove (ถามแยกว่าลบ data ไหม) · View Logs (redacted) · **[Open Studio]** เปิด Web Studio ของ OpenViking ใน browser
  - CLI: `takkub ov managed status|install|start|stop|restart|doctor|update|repair|remove|studio` · doctor section `[openviking]` managed runtime
  - Security (reviewer HIGH แก้แล้ว): API key เก็บใน SecretManager เท่านั้น — ov.conf มีแค่ placeholder `${OPENVIKING_API_KEY}`
    (env-substitution ของ upstream, ยืนยันจาก docs จริง) inject เป็น env ตอน spawn · log ผ่าน `redact()` ก่อนเขียน + View Logs redact ซ้ำ
  - fail-open ทุกจุด: ปิด/พัง → Cockpit ทำงานปกติ (Brain/Conversation/Graft ไม่เกี่ยว) · localhost เท่านั้น ไม่มี tunnel/0.0.0.0 ·
    ไม่ auto-install ตอน boot · docs: `docs/guides/2026-08-24-openviking-sidecar.md` (section "Managed local")

## [v1.4.1] - 2026-08-24

### Fixed (แก้)

- **OpenViking read/hybrid mode ค้นข้อมูลไม่เจอเลยจริง — search hit `uri` ไม่ตรงกับ local registry key เสมอ** (#377, follow-up จาก 1.4.0)
  — root cause ยืนยันจาก OpenViking API จริง (`docs/en/concepts/04-viking-uri.md`, `docs/en/api/02-resources.md`): ingest คืน
  `result.root_uri` (`viking://resources/...`) แต่โค้ดเดิม key local registry ด้วย path ในเครื่อง (`str(path)`) คนละ namespace กันสิ้นเชิง
  → `apply_scope_and_trust` reject ทุก hit จริงเป็น "missing project metadata" ตลอด (ปลอดภัย ไม่รั่วข้าม project แต่ใช้งานไม่ได้เลย)
  · แก้: `openviking_adapter.add_resource()` คืน `root_uri` ที่ sidecar ยืนยันจริง (ไม่ใช่ bool อีกต่อไป) แทนที่จะเดา · `indexing.py`
  ขอ uri แบบ deterministic ผ่าน `to=` (`viking://resources/<workspace>/<project>/<rel path>`, idempotent ต่อการ re-ingest) แต่ยึด
  `root_uri` จริงที่ sidecar คืนมาเป็น key เสมอถ้าไม่ตรงกับที่ขอ (log warning) · เทสเขียนใหม่ให้ mock ตาม response shape จริง
  (`root_uri` ต่างจาก local path) แทน pattern เดิมที่ doctor uri ให้ตรง key โดยบังเอิญ

## [v1.4.0] - 2026-08-24

Final closeout pack (after 1.3.0) — roadmap `docs/plans/final-closeout-after-1.3.0/` · reviewer `docs/audit/2026-08-24-closeout-review.md`
(ship ทั้งชุด, 1 HIGH follow-up ไม่บล็อก → #377) · Phase 10/V2 authority (#362) ไม่ถูกแตะ

### Added (เพิ่ม)

- **OpenViking strict project isolation** — ทุก resource ที่ index ติด `workspace_id/project_id/source/kind/resource_id/trust/updated_at`
  · defense-in-depth 3 ชั้น: source-level gate (`openviking_source`/`resource_source`) + `context_builder.merge_openviking_traced`
  re-check ก่อน inject เสมอ · fail-closed: metadata หาย/project อื่น → reject, มีแค่ project ตรง + `GLOBAL` เท่านั้นที่ผ่าน · trace โชว์
  `scope_rejects`/`trust_rejects` ต่อ source + ตัวอย่าง reject reason · **known gap** (#377): `read`/`hybrid` mode ยัง likely
  ไม่ได้ผลจริงกับ sidecar จริง (uri correlation ยังไม่ verify) — ปลอดภัย (fail-closed) แค่ยังไม่ทำงาน ไม่กระทบ default (`shadow`, ปิด)
- **Context/token gate ตามขนาดงาน** — `core/brain/context_gate.py`: small/medium/large classify จาก task text (+ override `flags={"context":...}`)
  · small = ไม่เรียก OpenViking/Resource เลย (ไม่ใช่แค่ trace บอก, ยืนยันด้วย call-spy test), budget ~2-4k · medium = Brain+Graft+files,
  ~4-8k · large = ทุก source adaptive ~6-12k · `TAKKUB_CONTEXT_GATE=0` คืนพฤติกรรมเดิมไบต์ต่อไบต์ (ยืนยันด้วย equality test ไม่ใช่แค่ claim)
  · trace เพิ่ม `task_size`/`inefficient` flag (small task เกิน 15k tokens → warn ใน doctor)
- **Settings UI: Knowledge & Design** — กลุ่มใหม่ใน Settings nav (`settings_knowledge_design.py`): **Knowledge** (Brain/Obsidian/Graft/
  OpenViking status รวม) · **OpenViking** (mode/strict-project/include-global/limit/timeout + Test/Sync/Re-index, env ยังชนะเสมอ
  ระบุใน UI) · **Design Tools** (Storybook/21st/Figma/Penpot status, credential เข้า SecretManager มาสก์เสมอ ไม่มี round-trip กลับ UI,
  Test/Permissions) · **Context Debug** (ตาราง SOURCE/ITEMS/TOKENS/TIME จาก trace ล่าสุด, scope/trust rejects, Total/budget, Copy Report)
  — network/subprocess ทุกจุดผ่าน worker thread จริง ไม่มีบน Qt main thread

## [v1.3.1] - 2026-08-24

### Fixed (แก้)

- **Delivery paste ทับ account-pending banner / trust modal ของ provider** (#376, severity high — เจอจริงกับ agy ใน wash-locker) —
  อาการ: spawn pane → ~7s ต่อมา task ถูก paste ลงหน้าจอ "Verifying your account…" (หรือ trust-folder modal ของ worktree ใหม่) → prompt หาย
  pane นั่งว่างที่ `>` และ `task_delivery_accepted` ถูก emit ทั้งที่ CLI ไม่เคยได้รับ → root cause: ready-gate เชื่อ `is_at_ready_prompt()`
  (footer chrome `>` + `? for shortcuts` ใน 6 แถว) อย่างเดียว ส่วน `account_pending_reason()` gate ด้วย grace 45s + streak 5 (ตอบคำถาม
  "ค้างถาวรไหม" ไม่ใช่ "ส่งได้ไหมตอนนี้") และ `_prompt_block_reason` แค่ warn Lead ครั้งเดียวไม่กั้น submit → แก้: `PtySession.
  shows_account_pending_marker(provider)` ungated (20 แถว, provider ไม่มี marker = no-op) + module ใหม่ `delivery_readiness.can_accept_input
  (is_ready, account_pending, prompt_blocked)` เป็น predicate เดียวก่อน submit ทุก path ใน `lead_inbox` (ready-streak reset ขณะ banner/modal
  อยู่ · `_delayed_enter_verified` ไม่ resend/repaste ทับ · blind-paste fallback defer เหมือน trust modal · `accepted` ไม่ผ่านถ้ายังเห็น
  banner/prompt) · `_prompt_block_reason` guard ชนิดค่าจริง (bool/str) กัน mock truthy · ทุก provider (pure text scan) ทั้ง Windows/macOS
  + tests `test_delivery_account_pending.py`, `test_delivery_prompt_blocked.py`, `test_auth_failure_detection.py` (+ fixture ใน
  `test_delivery_blocked_prompt.py` ให้ modal เคลียร์เอง) · gap: busy-marker จริงต่อ provider สำหรับ `accepted` → #103

## [v1.3.0] - 2026-08-24

Master Upgrade batch — roadmap `docs/plans/workspace-master-upgrade-2026-08-24/` (Phase 0 re-audit
`docs/audit/2026-08-24-master-upgrade-phase0.md` · reviewer `docs/audit/2026-08-24-master-upgrade-review.md` ·
QA `docs/audit/2026-08-24-master-upgrade-qa.md`) — Phase 10/V2 authority (#362) **ไม่ถูกแตะ**

### Added (เพิ่ม)

- **Explorer "Ask Agent" + Git-native ignore** (#374) — คลิกขวาไฟล์/โฟลเดอร์ใน Explorer → เลือก role ที่ live ใน project (ทุก provider)
  + พิมพ์คำถาม → ส่ง path (ไม่ส่งเนื้อไฟล์) ผ่าน `orch.send` เดิม · การซ่อนไฟล์ใช้ `git check-ignore --stdin -z` batch ต่อ directory
  (background, ผ่าน `_run_git` lock) fallback เป็น chain `.gitignore` เดิมเมื่อไม่มี git · placeholder Monaco สำหรับ encoding_unsupported
  แสดงข้อความของตัวเอง
- **Git Changes: rename/deleted/multi-root** (#375) — `FileChange` มี `old_path` + `repo_root` · diff rules M/A/D/R ตาม `06_GIT_FINAL_SPEC`
  (D ไม่ stat ไฟล์ที่หาย, R อ่าน `HEAD:old_path`) · `RepoDiscoveryService` resolve ทุก root → `git rev-parse --show-toplevel`
  (แก้ root ที่เป็น subdirectory ของ repo ซึ่งเดิมทิ้งทุก row เงียบๆ) · CHANGES จัดกลุ่มต่อ repo เมื่อ >1 repo
- **Design-tool integrations จริง: 21st.dev / Figma / Penpot** (#373) — `core/capabilities/design_clients.py` (stdlib urllib, fail-open,
  ทุกผลลัพธ์ติด `Provenance` = untrusted) · construct ได้ทางเดียวผ่าน `build_client` ที่เช็ค `PermissionEngine.mcp_allowed` (default-deny)
  + credential ใน `SecretManager` ทุกครั้ง · `takkub design integrations status|enable|disable|doctor` · doctor section `[design-integrations]`
  · Storybook ยัง priority 1 · 21st.dev ทางหลัก = official MCP (`register_twentyfirst_mcp`), REST ตรงเป็น opt-in ต้องใส่ base_url เอง
  (ไม่มี public search endpoint ยืนยัน 2026-08-24) · docs `docs/design-tool-integrations.md`
- **OpenViking optional sidecar + Context Sources** (#372) — `core/context_sources/` (base/brain/conversation/resource/openviking/
  indexing/trace_store/doctor_section) · `TAKKUB_OPENVIKING_ENABLED=0` default, `MODE=shadow|read|hybrid`, HTTP adapter เท่านั้น
  (ไม่ vendor AGPL) · Context Builder ยังเป็นผู้ merge/budget/dedup/provenance เดียว (`merge_openviking_traced` เป็น stage
  fail-open แยก — disabled = byte-identical) · Obsidian index allowlist 01-Projects/02-Areas ผ่าน `obsidian_boundary` · `takkub ov index|status`
  · doctor `[knowledge/context]` · docs `docs/guides/2026-08-24-openviking-sidecar.md`

### Fixed (แก้)

- **Preview: file:// normalization + project-aware + close cleanup** (#369, BUG-001/002/003) — `navigation_allowed` file mode เทียบ
  raw path กับ `file:///…` ที่ Chromium ส่งกลับ → block ไฟล์ตัวเองเสมอ → แก้ canonical `_local_file_path` (QUrl→toLocalFile→resolve,
  normcase, กัน `C:` ถูกอ่านเป็น scheme) · `PreviewHost` แสดงเฉพาะ project ที่ active (background publish = status bar notice,
  tab switch = show state/hide dock ไม่ destroy WebView) · ปิด tab → `preview_command("close")` ล้าง state + nav counters
- **Editor: strict UTF-8/BOM + POSIX mode** (#370, BUG-004/005) — `stat_snapshot` ไม่ใช้ `errors="replace"` อีก: invalid UTF-8 →
  `encoding_unsupported` เปิด read-only, `save_atomic` ปฏิเสธ · UTF-8/BOM ยัง editable round-trip · `_write_atomic_text` preserve
  `stat.S_IMODE` ลง temp ก่อน `os.replace` (POSIX; win32 skip ชัดเจน)
- **Revise → Designer** (#371, BUG-006) — `design_revise` ส่ง structured feedback (id/title/kind/target/feedback ไม่ส่ง HTML) ไปยัง
  pane ผู้สร้าง artifact หรือ `designer` ที่ live (provider-agnostic) · Lead ยังได้ audit notice ระบุ routed/fallback
- **Windows native abort (access violation) จาก QThreadPool worker** (#375 follow-up, reviewer HIGH ×2) — `RepoDiscoveryService`
  connect queued signal ตรงเข้า `signal.emit` ทำให้ receiver ที่ถูก destroy ยังโดนยิง → แก้เป็น bound slot · `SUBPROCESS_LOCK` +
  `RESOLVE_LOCK` (`project_file_index`) ครอบทุก `subprocess.run`/`Path.resolve()` ใน git_changes_service/project_file_index/
  project_explorer/preview_controller/editor_widget/file_watch_service — pair `test_project_explorer + test_project_file_index`
  เคย abort 3/3 → เขียว 3/3

## [v1.2.1] - 2026-08-24

### Added (เพิ่ม)

- **Remote Reports — แชร์รายงาน/dashboard ผ่าน tunnel domain ตัวเองด้วย share-token ต่อไฟล์** (#367) — `takkub report publish <file.html>
  [--name] [--project] [--expires 30d] [--label]` → URL `https://<public_url>/<secret>/r/<project>/<name>?k=<token>` ส่งให้ใครก็ได้
  โดยไม่ต้องมีรหัส Remote · `report list|revoke|rotate` (Lead-only) · route `GET /<secret>/r/...` ใน `remote/http_server.py` ไม่ผ่าน
  bearer/password แต่ตรวจ token (`hmac.compare_digest`) ผิด/หมดอายุ/ไม่มีไฟล์ → 404 เหมือนกันหมด + lockout แยก + CSP/no-store/noindex ·
  store `runtime/exports/<ns>/reports/` + `_shares.json` (`remote/reports.py`, standalone-HTML validator reject asset ภายนอก) · ลิงก์ใช้ได้
  เฉพาะตอนเปิด Remote + tunnel รัน (CLI พิมพ์สถานะทุกครั้ง) · reviewer MERGE-WITH-FIX (`docs/reviews/2026-08-23-367-remote-reports-review.md`)

### Fixed (แก้)

- **qa-gate (Node) รัน typecheck เสมอ — ปิด false-PASS ที่ไปแดง CI ด้วย TS2554** (#368) — เดิม Node gate รันแค่ `npm test` (+ `tsc` เฉพาะเมื่อ
  root มี tsconfig.json ซึ่ง monorepo/turbo ไม่มี) → vitest transpile ผ่าน esbuild ไม่เช็ค type → spec ที่ signature drift ผ่าน gate ทุก pane
  แล้วไปแดงที่ CI (lottery 2026-08-23, parallel worktree) · ตอนนี้ `verify.node_checks()` เลือกตามลำดับ `verify` script › `typecheck` script ›
  `tsc -p tsconfig.json --noEmit` (root ไม่มี → ทุก workspace package จาก `pnpm-workspace.yaml`/`workspaces` ที่มี tsconfig, รันใน cwd ของ
  package นั้น) › ไม่มี TS = `test` อย่างเดียว · typecheck มาก่อน `test` + fail-fast = typecheck แดง gate FAIL แม้ test เขียว · package manager
  จาก lockfile (`pnpm-lock.yaml`/`yarn.lock`/`bun.lock*`/`package-lock.json`) หรือ `packageManager` field — ไม่ hardcode npm, resolve `.cmd`
  shim บน Windows · step ชื่อ `verify`/`typecheck[:pkg]`/`test`/`lint` · `--targeted` บน Node ยังบอกว่าไม่ narrow และ typecheck รันเต็ม ·
  `Check.cwd` ใหม่ (verify.run_checks + qa_gate._run_step เคารพ) · tests 3 shape (verify / tsconfig / no-TS) + monorepo + เคส typecheck แดง
  test เขียว → FAIL · docs: cli-reference + CLAUDE.md บรรทัด Node gate
- **Sidebar Project Explorer เต็มถึงขอบล่าง** — tree ใต้ project card เคย fixed 260px เหลือแถบว่างใต้ tree บนจอสูง; ตอนนี้
  `ProjectNav._fit_explorer` คำนวณจาก viewport ของ list − header ทุก row (re-fit ตอน resize/splitter/เปลี่ยนโปรเจค/เพิ่ม-ปิด tab/chevron,
  coalesce `singleShot(0)`), floor `_EXPLORER_MIN_H=120` แล้ว list สกอลแทน
- **CodeQL 7 alerts (#31–#37)** — py/path-injection ×6 ใน `remote/reports.py`/`http_server.py`: เพิ่ม `os.path.normpath`+`startswith`
  barrier ที่ CodeQL รู้จัก (คง `resolve()+is_relative_to()` ไว้กัน symlink) · py/redos ×1 `_TERMINAL_AUTO_REPLY_RE` (#357) → token scanner
  forward-only + bounded quantifiers + max 512 bytes (adversarial 10k `ESC[` < 50 ms)

- **Project Explorer ย้ายเข้า sidebar PROJECTS ใต้การ์ดโปรเจค** (#365 feedback) — เดิมเป็น QSplitter panel แยกกลายเป็น 3 คอลัมน์ →
  ตอนนี้ tree ฝังใต้ row ของโปรเจคที่เลือก (chevron บนการ์ดยุบ/ขยาย, จำ state ต่อโปรเจค key เดิม) `project_nav.py` · `project_tab.py`
  เหลือ pane area อย่างเดียว · ADR `adr-workspace-shell.md` อัปเดต
- **พิมพ์ใน Monaco editor ไม่ได้** — คลิกทำให้ `QWebEngineView` ได้ Qt focus แต่ DOM focus ไม่เข้า Monaco (cursor ไม่กระพริบ คีย์หาย) →
  `_EditorWebView.focus()` forward ทั้ง Qt + `focusActiveEditor()` ใน page ตอน click/focusIn/เปิดไฟล์/โชว์ dock

## [v1.2.0] - 2026-08-23

### Added (เพิ่ม)

- **Workspace 1.2.0 เฟส 8 Obsidian hardening** (#365, `10_OBSIDIAN_HARDENING.md`) — `project_identity.resolve_project_id()` (project_id
  จาก `config.load_projects()` ตัวเดียว V2/V1 ไม่นิยามซ้ำ) · `obsidian_metadata.NoteMetadata` canonical frontmatter (knowledge_id/
  project_id/source/kind/trust/content_hash/created_at/updated_at) ใส่ทุก note ที่ cockpit เขียน (`vault_mirror.py`; page เก่าไม่แตะ
  อัตโนมัติ → `obsidian_backfill.py` opt-in) · `obsidian_dedup.DedupIndex` JSONL upsert-log ใต้ `core_home()` persistent ข้าม restart ·
  `obsidian_boundary.is_indexable()` default-deny (allow `01-Projects/02-Areas`, deny `99-Logs/.obsidian/runtime/secrets`/raw transcript —
  export ให้ OpenViking เฟส 9) · `takkub doctor --obsidian` (opt-in) + tests 5 ไฟล์ 90 เทส
- **Workspace 1.2.0 acceptance** (#365) — `docs/audit/2026-08-23-365-workspace-ram-acceptance.md`: เปิด editor+preview 3 โปรเจกต์จริง =
  **+155 MB** (budget +300) · `16_ACCEPTANCE_CRITERIA.md` 19 ข้อ ✅13 / ⏳6 (ต้อง browser จริง/CI) / ❌0 · `docs/audit/2026-08-23-365-webengine-soak.md`
  soak 25×3 ผ่าน · reviewer SHOULD ฝั่ง UI ปิดครบ (CHANGES row ผ่าน `resolve_and_contain`, `navigation_allowed` contract pin ลง docstring
  + เทส `_PreviewPage.acceptNavigationRequest` ตรงๆ, ask-agent 4000-char bound test) · follow-up: QtWebEngineProcess ไม่ถูก reap หลังปิด
  (offscreen, ต้อง verify จอจริง) → issue แยก **ปิดแล้ว, ดูล่าง #366**

- **#366 — QtWebEngineProcess reap fix: เป็นบั๊กของ soak harness ไม่ใช่แอป** —
  `docs/audit/2026-08-23-366-webengine-process-reap.md`: verify จอจริงก่อนพบว่ายังค้าง (5 cycles/3 projects → 4 process ค้าง,
  ไม่ลง 0 ใน 90s แม้จอจริง) ตรงข้ามกับสมมติฐาน offscreen-artifact เดิม — ไล่ root cause เจอว่า `tools/soak_workspace_webengine.py`'s
  `_pump()` เดิม (`processEvents()` ใน `time.sleep()` loop) ไม่เคย deliver `QEvent::DeferredDelete` ให้ `QWebEngineView`/`QWebEnginePage`
  เลย (`sip.isdeleted()` เป็น False ค้างตลอด 30s) — Chromium's IPC shutdown handshake ต้องการ real nested `QEventLoop`
  (`loop.exec()`) ถึงจะ deliver ได้ (bare-probe reap ใน ~1s ทันทีที่เปลี่ยนมาใช้) · `EditorHost`/`PreviewHost`'s teardown code
  **ไม่ต้องแก้เลย** — โปรดักชันรันใต้ `app.exec()` อยู่แล้ว จึงไม่เจอบั๊กนี้จริง · แก้ `_pump()` ให้ปั๊มผ่าน `QEventLoop` จริงแทน →
  reap 0 stray process ทั้ง real display (0.5–1.5s, 5/15 cycles) และ offscreen (0.5s) · เพิ่ม `webengine_process_count_after`
  assertion เข้า `tests/test_workspace_webengine_soak.py` (เดิมมองไม่เห็น bug นี้เพราะเช็คแค่ Python-level flag) ·
  acceptance doc §2 อัปเดตเป็น "ปิดแล้ว ≈0" แล้ว

- **Workspace 1.2.0 เฟส 7 design tool integrations** (#365) — `core/capabilities/design_integrations.py`: **Storybook detect จริง**
  (`.storybook/` หรือ `package.json` script · port จาก `-p/--port` · `preview_url` สำหรับ `takkub preview open-url`, ไม่รัน/ไม่แตะ
  network) + 21st.dev/Figma/Penpot = **registry stub opt-in only** (`enabled_for_role` อ่านจาก `pane_tools_policy.effective_mcps`
  เดียวกับ spawn — default OFF, ไม่มี bypass, secret ผ่าน `secret_ref` เท่านั้น) · `CapabilityRegistry.resolve_design_integrations` ·
  `takkub doctor` section `[design-integrations]` · `.claude/agents/designer.md` reference priority: Storybook → design system ของ
  โปรเจกต์ → external MCP (last resort) + anti-AI checklist
  + tests: `tests/test_core_capabilities_design_integrations.py` (detect/port/stub/policy) · `tests/test_doctor.py` (+section)

- **Workspace 1.2.0 เฟส 5 widget + เฟส 6 Design Director UI** (#365) — `preview_widget.py` PreviewHost: **QWebEngineView 1 ตัวทั้งแอป**
  (dock เหมือน editor) lazy create/destroy · URL (loopback-only) / file mode · device presets Desktop/Tablet/Mobile · Refresh/Open
  externally · **navigation policy gate ทุก request** ผ่าน `preview_controller.navigation_allowed` · **ไม่มี QWebChannel bridge** ·
  off-the-record profile · discard-on-hidden (#364 lever 1) · เฟส 6: artifact header (lookup by target) + Approve/Revise →
  `design_approve`/`design_revise` · `main_window.py` ต่อ `previewOpened/Updated/Closed` → widget (CLI `takkub preview` สั่งเปิดได้) ·
  RAM ad-hoc: เปิด preview ครั้งแรก ≈ +110–120 MB in-process (ตามคาด ~200–300 MB รวม Monaco+Preview) · full RAM acceptance 3 โปรเจกต์
  = งานเก็บตกถัดไป
  + tests: `tests/test_preview_widget.py` (36 — lazy/destroy · nav policy · no-bridge guard · presets · discard · approve/revise ผ่าน
  design_actions จริง · CLI→widget · opt-in real-QWebEngineView smoke)

- **Phase 10 ชิ้น 2 — readers สลับไปอ่าน `v2/` ภายใต้ `TAKKUB_V2_AUTHORITY` (default **OFF**)** (#362) — `core/storage/v2_authority.py`
  helper เดียว: flag ON + v2 target มี → อ่าน v2 (unwrap `.data`) ไม่งั้น V1 เดิม · fail-open กลับ V1 ทุกจุด (ไม่มี/พัง → V1 + log) ·
  ครอบทุก domain ที่ dual-write: role_models · provider_models · provider_state · pane_tools_policy · skill_policy · custom_roles ·
  provider_config routing (global+per-project) · `config.load_projects` · issues local-issues · auto_issue dedup · remote session_store ·
  `Router.effective_model_for` flip authority ตาม flag (ON = V2 authoritative, V1 เป็น shadow) · `doctor --storage-layout` เพิ่ม finding
  `authority` · **rollback = ปิด flag ทันที ไม่ต้องแตะดิสก์** · Settings Core V2 toggle · ไม่ wire exec_mode/auto_resume/rtk_helper
  (getter เป็น constant ไม่มี V1 read call site — บันทึกใน plan §3 Wave E) · **การ flip default เป็น ON = การตัดสินใจ release 2.0.0
  หลัง soak drift=0** ไม่ใช่ในรอบนี้
  + tests: `tests/test_core_storage_v2_authority.py` (44) · `test_core_routing.py` authority-flip (3) · parity OFF/ON ทุก domain
- **Workspace 1.2.0 เฟส 10 — `takkub doctor --workspace` diagnostics + WebEngine lifecycle soak** (#365, `13_PERFORMANCE_AND_QT_RULES.md`
  ข้อ 10) — เพิ่ม opt-in flag ตาม pattern `--ram`/`--live`: `[workspace] monaco-bundle` Finding (pure/local, เช็ค
  loader.js/editor.main.js/LICENSE ใต้ `static/editor/vendor/` + ขนาด) + IPC `workspace-status` (live editor host
  instance/tab count, preview state ต่อโปรเจกต์ + navigation-block counter ใหม่บน `PreviewController`, design artifact
  count/status, file watcher backlog/debounce, git_changes last-run ms+error, tree scan time) — เพิ่ม `diagnostics()`
  method เบาๆ (ไม่แตะ main thread) ใน `file_watch_service.py`/`git_changes_service.py`/`project_file_index.py`
  (`ProjectFileIndex`) ตัวที่ไม่เคยมี metric มาก่อน · `Orchestrator.set_editor_host`/`register_workspace_diag_source`
  ให้ main_window ผูก live object เข้ากับ diagnostics แบบ opt-in (ไม่มี = SKIP ไม่ใช่ FAIL) · `tools/soak_workspace_webengine.py`
  (standalone script ตาม pattern `spike_pane_discard_ram.py`) — วน editor open/close จริง (`EditorHost` + real
  `QWebEngineView`) + preview state machine + pane discard/reattach ข้ามโปรเจกต์ N รอบ วัด RSS/object count ก่อน-หลัง,
  proof "ไม่ reparent crash" คือ exit code 0 หลัง N รอบ (ไม่ใช่ identity check ที่ CPython id() recycle หลอกได้) —
  เทส wrapper opt-in `AGENT_TAKKUB_QT_WEBENGINE_SMOKE=1` (`test_workspace_webengine_soak.py`) · เพิ่ม release gate
  1.2.0 checklist ใน `docs/release-checklist.md` (acceptance 19 ข้อ + RAM +≤300 MB/ปิดแล้ว 0 + soak ผ่าน + Monaco
  bundle ยืนยันอยู่ในตัว wheel จริง — ตรวจแล้วด้วย `python -m build` จริง 1 รอบ)

- **#364 lever 5 — profile main process (pythonw) ด้วยตัวเลขจริง: ไม่พบ leak, ไม่มีอะไรให้ cap** — spike 5 pane จริง (offscreen):
  RSS โต **13.16 MB/pane**, ปิด pane แล้ว TerminalWidget/QWebEngineView object count กลับเป็น 0 ทั้งคู่ → ไม่เสนอ cap ·
  เพิ่ม `takkub doctor --ram --ram-profile` (opt-in, tracemalloc on-demand ผ่าน IPC `ram-profile` ไม่เปิดค้าง) เป็น visibility tool +
  `docs/audit/2026-08-23-364-lever5-main-process-profile.md` · `tools/spike_main_process_ram_profile.py` + spike test opt-in
  (`AGENT_TAKKUB_QT_WEBENGINE_SMOKE=1`) · **#364 ทุก lever ปิดครบ**: 6 วัด → 4 MCP (stale variant bug) → 2 subagent → 3 cap →
  1 discard (~65 MB/pane) → 5 profile (ไม่มี leak)

- **Workspace 1.2.0 เฟส 5 backend — Live Preview controller + Design artifact registry + CLI** (#365) — `preview_controller.py`
  (state ต่อโปรเจกต์, **URL loopback-only**, file gate = containment + `.html` เท่านั้น, `navigation_allowed` policy fn — QObject เดียว
  ทั้งแอปตาม RAM rule) · `design_actions.py` (DesignArtifact registry JSONL latest-per-id ใต้ `storage_layout_v2` project artifacts
  ตาม `schemas/design_artifact.schema.json` — publish/approve/request_revision, approved = terminal) · Orchestrator
  `preview_command`/`design_publish`/`design_approve`/`design_revise` + signals · CLI `takkub preview open-url|open-file|close|status`
  และ `takkub design publish|approve|revise` (nested subcommand ตาม convention เดิม, trust-local tier scope ด้วย from_project) ·
  widget จริง (`preview_widget.py`) = frontend ถัดไป
  + tests: `test_preview_controller.py` · `test_design_actions.py` · `test_workspace_preview_design_cli.py` (argparse + CliServer
  round-trip) · ผ่าน repo guard

- **#364 lever 1 — discard renderer ของ pane ที่ซ่อน (วัดจริง: คืน ~65 MB/pane ที่ 4 pane)** — `TerminalWidget.set_keepalive(False)`
  ตั้ง debounce 25 s (`TAKKUB_PANE_DISCARD_DEBOUNCE_MS`) → snapshot buffer (`termGetBufferText`, cap 5,000 บรรทัด) →
  `QWebEnginePage.LifecycleState.Discarded` · `set_keepalive(True)` ยกเลิก timer หรือ re-attach (Active + reload, replay snapshot
  ก่อน flush `_pending_writes` — ส่วนที่เขียนระหว่าง discarded ได้ ANSI เต็ม ส่วนก่อนหน้าเป็น plain text) · **veto**: Lead pane ของ
  project active · pane ที่ PTY output < 10 s · race ที่สลับกลับกลางทาง snapshot async → abort discard · `_page_ready` gate ครอบ
  "discarded" ด้วย (write/IPC ไม่ทิ้ง) · toggle Settings Performance `pane_discard_enabled` + `TAKKUB_PANE_DISCARD=0/1` ชนะ ·
  `doctor --ram` แสดง `[discarded]` ต่อ pane · re-attach 375–420 ms · 6 pane/5 hidden เหลือ ~40 MB/pane (เกิน
  `--renderer-process-limit=4` — ถ้าเปลี่ยน pane policy ต้องวัดใหม่) · ผลวัดจริง `runtime/exports/.../lever1-impl-discard-{4,6}pane.json`
  + tests: `test_agent_pane_discard_eligibility.py` (ใหม่) · `test_terminal_widget.py` · ram/doctor/orchestrator passthrough ·
  `test_pane_discard_spike.py` (scrollback_lost → False)

- **#365 เฟส 3+4 UI — editable Monaco + save/conflict flow + CHANGES panel + Ask Agent** (ต่อยอด
  service layer `7e88fd2`) — เฟส 3: Monaco เขียนได้ (`readOnly:false`) · dirty marker (`●`) บน tab ·
  Ctrl+S → `bridge.saveFile` → `editor_service.save_atomic` บน worker thread (baseline tracked
  server-side ใน `EditorHost._file_states`, ไม่เชื่อ version จาก JS) · conflict → `[Compare]`
  (diff editor ใช้ `tab.model` ตัวจริงเป็น modified side ไม่ใช่ copy — diff ตามการพิมพ์สด) /
  `[Reload disk]` / `[Keep mine]` (re-snapshot disk ณ เวลาที่กด ก่อนบังคับ overwrite) ·
  `file_watch_service.FileWatchService` (roots สะสมได้ผ่าน `add_roots()` ใหม่ — 1 instance ครอบทุก
  project) ต่อไฟล์ที่เปิด → banner "changed/deleted on disk" (ไม่ reload เงียบแม้ buffer clean) —
  แยกแยะ external edit vs. self-save echo ด้วย mtime_ns/size/sha256 diff กับ baseline · binary/
  large ยัง read-only fallback เดิม · เฟส 4: Explorer section "CHANGES (n)" จาก
  `git_changes_service.GitChangesService` (background + debounce, ไม่ eager-refresh ตอน construct
  กัน QTimer leak) · badge M/A/D/R (R ไม่มีใน GitStatusService เดิม) · คลิกแถว → เปิดไฟล์ + diff
  vs HEAD ในรอบเดียว (`EditorHost.open_file(..., show_diff=True)`) · refresh debounce หลัง save/
  disk_changed ผ่าน `EditorHost.gitRefreshNeeded` → `ProjectExplorer.refresh_changes()` · Ask Agent
  (context menu Monaco + ปุ่ม "?" ต่อ tab) ส่ง selection ที่ bound (≤4000 ตัวอักษร) + request ไป
  Lead ผ่าน `Orchestrator.send()` เดียวกับ `takkub send` — ไม่ยัดทั้งไฟล์, ไม่เดา agent attribution ·
  ADR อัปเดต (`docs/architecture/adr-workspace-shell.md` phase 3+4) · tests ใหม่/ขยาย:
  `test_editor_widget.py` (save/conflict/keep-mine/reload/disk-watch/open-with-diff) ·
  `test_project_explorer.py`/`test_project_tab_explorer.py` (CHANGES panel + signal forwarding) ·
  ผ่าน repo guard subprocess no-window/encoding + keepalive + editor_widget targeted รอบเดียว

### Fixed (แก้)

- **task ledger: `os.replace` retry บน Windows** — `_atomic_write` เจอ `WinError 5` ชั่วคราว (handle อื่นอ่านไฟล์อยู่/AV) แล้ว
  เด้ง warning "[ledger] เขียน INDEX.md ไม่สำเร็จ" แทน notice จริง (CI Windows flake `test_orchestrator_shard`) → bounded retry 8 ครั้ง
  แล้วค่อย raise · POSIX ไม่กระทบ

- **agy "Verifying your account" ใบงานหายเงียบ (regression #346)** (#363) — root cause: `account_pending_reason()` และ
  `is_at_ready_prompt()` สแกน `_ready_region` 6 แถวเท่ากัน → footer chrome ดัน banner 3 บรรทัดหลุดหน้าต่าง, ready อ่านผิดเป็น READY แล้ว
  reset streak ทุก poll → ไม่เคยเข้า `blocked:provider-account` ไม่เตือน Lead paste ทิ้ง · แก้: `account_pending_reason()` สแกน
  `_BOOT_MARKER_TAIL_ROWS` (20 แถว, แบบเดียวกับ #284) + `lead_inbox` ไม่ให้ ready verdict กด account-pending check (ใช้กับทุก provider ที่มี
  `account_pending_markers`) → recovery เดิมของ #346 (close+respawn+degrade) ทำงาน · tests fixture จาก banner จริง

- **Editor save size cap + JS-string invariant** (#365 reviewer SHOULD-2/3) — `editor_service.save_atomic` reject save ที่ encode
  เกิน `max_bytes` (cap เดียวกับ read-side) ก่อนเขียน → `SaveResult(error=...)` ไม่แตะไฟล์เดิม (JS→Python `saveFile` ไม่ trust ความยาว
  จาก page อีกต่อไป) · `editor_widget._js_str()` = `json.dumps(..., ensure_ascii=True)` helper เดียวทุก `run_js` call site (กัน U+2028/
  U+2029 ตัด JS string) + tests

- **`takkub preview`/`design` IPC ต้องมี pane token** (#365 reviewer MUST-FIX) — เดิม `cli_server` เชื่อ `from_project` ที่ caller
  ส่งมาตรงๆ (process ใดก็ได้ในเครื่องเปิด/ปิด Preview หรือ publish/approve/revise artifact แทนโปรเจกต์อื่นได้) → ตอนนี้ `design` ทุก
  action + `preview` ทุก action ยกเว้น `status` อยู่ชั้นเดียวกับ `done/progress/send` (token ผูก project+role) ·
  `tests/test_workspace_preview_design_cli.py` (+ spoof cases)

- **CI batch หลัง merge 1.2.0 ชุดแรก (run 32633203191)** — 4 ต้นเหตุ: (1) `test_pane_discard_spike` ×4 segfault บน macos
  offscreen — เป็นเครื่องมือวัด RAM ไม่ใช่ regression gate → opt-in `AGENT_TAKKUB_QT_WEBENGINE_SMOKE=1` (2) debounce test ของ
  `git_changes_service` ใช้ `qWait(150)` คงที่ → bounded `_wait_until` (3) ERROR `test_win_console_sweeper` = QTimer ของ (2) ค้าง
  ตอน teardown โดน guard #344 จับที่เทสถัดไป — หายเองเมื่อแก้ (2) (4) `test_fifo_queue_drains_three_claude_assigns` —
  `processEvents()` 20 รอบไม่มีเวลาจริง → `_pump_until` **และ** จุดเทียบ `seconds_since_output < stall_threshold` ใน
  `_send_when_ready` ที่ `ea4aa62` wrap ไม่ครบ (MagicMock → TypeError ใน QTimer slot) → `_timing_or_none()` ครบทุกจุดแล้ว
  (grep ทั้ง repo: จุดอื่นมี guard อยู่แล้ว)

- **module ใหม่ของ workspace ชน repo guard** — `editor_widget.py` / `project_explorer.py` / `project_file_index.py` ทุก subprocess call
  ใส่ `creationflags=SUBPROCESS_NO_WINDOW` + text-mode `encoding="utf-8", errors="replace"` (guard
  `test_subprocess_no_window_guard` / `test_subprocess_text_encoding_guard` ที่ทำ CI แดงหลัง `7120b90`)

- **Workspace 1.2.0 เฟส 3+4 service layer (ยังไม่มี UI)** (#365) — `editor_service.py` (pure Python: `read_for_edit` →
  state mtime_ns/size/sha256/language + binary/size guard · `save_atomic` same-dir temp + `os.replace` long-path-safe · **ห้าม
  overwrite เงียบ**: disk state ≠ expected → `Conflict` ไม่เขียน · containment reuse `project_file_index`) · `file_watch_service.py`
  (QFileSystemWatcher debounced เฉพาะไฟล์ที่เปิด → `workspace.file.disk_changed`) · `git_changes_service.py` (`git status
  --porcelain=v2 -z` บน worker + unified diff เทียบ HEAD — baseline policy เดียวชัด, ไม่เดา agent attribution)
  + tests 54 (`test_editor_service.py` · `test_file_watch_service.py` · `test_git_changes_service.py`) · ผ่าน repo guard
  subprocess no-window/encoding

### Fixed (แก้)

- **#359 follow-up: delivery progress check โยน `TypeError` เมื่อ session เป็น fake/MagicMock → ERROR รั่วไปเทสข้างๆ + delivery
  chain ของ shard ขาดกลางทาง (CI แดง 3 OS หลัง `9723002`)** — `lead_inbox.py` เพิ่ม `_timing_or_none()` แล้ว route 4 จุดเทียบ
  `seconds_since_output()`/`last_output_monotonic()` ผ่านมัน (`_pane_shows_real_progress`, `_on_settled`, 2 จุดใน
  `_delayed_enter_verified._verify`) — ค่าไม่ใช่ตัวเลข = ไม่มี progress, ไม่ raise ออกจาก slot · เทส governor ที่ไม่ได้ pin
  `slot_policy` แก้ให้ตั้งชัด (default `max_panes_global` กลายเป็น RAM-derived โดยเจตนา) · regression: fake session คืน MagicMock
  → ไม่ raise · 5 ไฟล์เดิมรันรวม invocation เดียวเขียว

- **#364 lever 1 — spike: discard renderer ของ pane ที่ซ่อน วัดจริงแล้ว GO** — `QWebEnginePage.setLifecycleState(Discarded)`
  บน pane ที่ไม่ใช่ current tab จริงๆ (isVisible()=False, ตรงกับ `ProjectTab._apply_pane_keepalive` เดิมเป๊ะ) คืน renderer
  process **ทั้งตัว** ไม่ใช่แค่ heap ว่าง — วัดได้ **~65 MB/pane** ที่ 4 pane รวม (Lead + teammate ≤3 ตามนโยบายวันนี้ ชนพอดี
  `--renderer-process-limit=4`) ผ่านเกณฑ์ ≥60 MB/pane ในแผน · แต่เหลือแค่ **~39 MB/pane** ถ้า pane เกิน 4 (Chromium แชร์
  renderer process ข้าม limit) — **ต้องวัดใหม่ถ้าจะขยับ pane cap** · re-attach (setLifecycleState(Active) → รอ pageReady
  เดิม → เขียนซ้ำ) ~300–390ms รวม ไม่พัง QWebChannel bridge · **ข้อเสียจริง**: xterm.js scrollback หายหมดตอน re-attach —
  `PtySession.screen` ก็กู้ให้ไม่ได้เพราะเป็น `pyte.Screen` เปล่า (ไม่ใช่ `HistoryScreen`) เก็บแค่ตาราง visible ปัจจุบัน ไม่มี
  scrollback มาตั้งแต่ต้น · Frozen ไม่ช่วยเรื่อง RAM เลย (~0, ตามดีไซน์ Chromium) ไม่ต้องใช้ fallback · ยืนยันด้วยโค้ด+รันจริงว่า
  ไม่ชน ready-marker/idle-detection/delivery-verify (`pty_session.py`/`task_delivery.py` ไม่ import QtWebEngineWidgets เลย)
  · **side-finding**: เจอ root cause ของ "QWebEngineView จริงชน pytest abort แม้ offscreen" ที่บันทึกไว้ใน
  test_terminal_widget.py/test_editor_widget.py — `QApplication([])` (argv ว่าง) ทำให้ Chromium's base::CommandLine
  พังตอน renderer spawn (native abort, exit -1073740791) ส่วน `QApplication(sys.argv)` บูตได้ปกติ — ยังไม่ได้แก้ที่ต้นตอ
  (pytest fixture เอง argv ไม่ sanitize เท่าสคริปต์เดี่ยว) flag ไว้เป็น follow-up · รายงานเต็ม +
  ดีไซน์ implementation ร่าง (ยังไม่ทำ): `docs/audit/2026-08-23-364-lever1-pane-discard-spike.md`
  + tools: `tools/spike_pane_discard_ram.py` (สคริปต์เดี่ยว วัดซ้ำได้ ห้ามรันใน pytest process เอง) +
  tests: `tests/test_pane_discard_spike.py` (shell ออก subprocess กัน hard-abort ชน pytest)

- **#364 lever 4 — node/MCP ต่อ pane: วัดจริงแล้วไม่ใช่ leak แต่เจอบั๊ก stale MCP variant** — วัดจาก process tree:
  dev instance ทุก pane node/mcp = 0 MB (role policy + graft worktree-exclusion ทำงานถูก) · pane โหมด browser จริง =
  playwright (~980 MB รวม chrome tree) + chrome-devtools (~369 MB) + graft (~182 MB) ≈ 1.6 GB **legit** และหายสะอาดเมื่อปิด pane
  · graft-only baseline ≈ 180 MB · **บั๊กจริง**: `pane_tools_policy.save_policy()` ไม่เคย regen `shared-mcp-<role>.json`
  (ไฟล์ที่ `--mcp-config` ของ claude spawn อ่านจริง) ต้องพึ่ง caller เรียก `regen_role_variants()` เองทุกจุด — เจอ drift คาดิสก์:
  policy บอก context7 แต่ variant ยังเป็น graft เดิม; role ที่ถูก revoke browser MCP จะยัง spawn node/chrome ทิ้งไว้ 350 MB–1 GB+
  ทุก pane จนกว่าจะมีอะไรมา regen → `save_policy()` regen เองที่ต้นทาง + regression test ที่ fail ก่อนแก้ · `doctor --ram`
  เพิ่ม `check_ram_node_children` WARN เมื่อ pane ไหน node/mcp > 350 MB บอก role/project/pid · lazy-start MCP (3ข) พิสูจน์จาก
  ข้อมูลจริงไม่ได้ (claude CLI closed binary) → flag เป็น follow-up ใน #103 ไม่ฟันธง
  + tests: `test_pane_tools_policy.py::test_save_policy_regenerates_stale_variant` · `test_doctor_ram_live.py`
- **RAM diet lever 2+3 — auto `--mode subagent` + proactive `max_panes_global`** (#364) —
  `orchestrator.resolve_auto_assign_mode()`: เมื่อ `takkub assign` ไม่ระบุ `--mode` เอง ระบบเลือก `subagent`
  อัตโนมัติให้เมื่อ task สั้น (< 400 ตัวอักษร) + role ไม่ใช่ reviewer/critic + ไม่มี `#N` shard suffix/`--isolation
  worktree`/`--plan`/`--model`/`--provider`/`--effort` + role's effective provider เป็น claude (provider อื่น
  fallback เป็น pane เสมอ พร้อม log อ้าง #103 gap — native subagent รองรับ claude เท่านั้น) · `--mode pane`/`--mode
  subagent` ที่ระบุเองชนะเสมอไม่มีเงื่อนไข · ผลลัพธ์ auto-select สะท้อนกลับใน assign ack message
  (`cli_server.py`) ไม่ใช่ตัดสินใจเงียบๆ · `--mode` CLI default เปลี่ยนจาก `"pane"` เป็น `None` (unset = auto)
  — `core.scheduling.facade.effective_slot_policy()`: `max_panes_global` เมื่อ Settings ไม่ได้ตั้งไว้ (`None` —
  รวมกรณีไม่มีไฟล์ core-v2-settings.json เลย, แก้บั๊กเดิมที่ไฟล์หายทำให้ทั้ง policy fail-open ทิ้งไม่เคยอ่าน
  scheduler_policy จริง) คำนวณ default จาก RAM จริงแทนการไม่มี cap: `floor((available − reserve) / 650MB)`,
  reserve = `performance_settings`'s `min_available_ram_percent` × total RAM (สัดส่วนเดียวกับที่ reactive
  governor latch สำรองไว้อยู่แล้ว) · sample สดทุกครั้ง (ไม่ผูกกับ settings-file mtime cache) · ค่าที่ user ตั้งเอง
  ใน Settings → Scheduler ชนะเสมอ · spawn ที่เกิน cap ยัง**คิว**ผ่าน `ResourceGovernor` เดิม (ไม่ปฏิเสธเงียบ) —
  `_describe_resource_wait` เพิ่มข้อความเฉพาะ `global_panes_limit` บอก RAM free % ตรงๆ แทนโค้ด reason เปล่าๆ
  + วัดบนเครื่องจริง (39.64GB total / 11.23GB available วันนี้): cap คำนวณได้ 5 panes
  + tests: `test_orchestrator_auto_assign_mode.py` (ทุกเงื่อนไข exclude + provider-gap fallback) ·
  `test_core_scheduling.py` (RAM-derived default/floor-at-1/fail-open/explicit-value-wins/missing-file) ·
  `test_cli_server.py` stagger tests ปักหมุด `mode: pane` ชัดเจนเมื่อทดสอบ pane-specific dispatch

- **Phase 10 ชิ้น 1c — ปิดช่องว่าง dual-write step 1 + mechanical audit กัน drift** (#362) — พบและปิด 3
  mapping ใน `build_readonly_registries_step` ที่ไม่มี `dual_write_*` hook: `disabled-providers.json`
  (`provider_state.py`), `exec-mode.json` (`exec_mode.py`), `rtk-enabled.json` (`rtk_helper.py`) — ตามแพทเทิร์น
  เดิมทุกอย่าง (เขียน V1 ก่อน แล้ว mirror payload เดิมเข้า v2/ แบบ best-effort) · เพิ่ม
  `test_every_ladder_mapping_has_dual_write_or_documented_exception`: ไล่ mapping จริงจาก step 1/3/5 ทุกตัว
  เทียบกับตารางที่ประกาศไว้ — fail ถ้ามี mapping ใหม่ในอนาคตไม่มี hook/exception กัน gap แบบนี้เงียบๆ อีก
  (step 2/4 fan-out + step 6/7/8 exception เดิม ยืนยันแยกอีก 2 เทส) + audit table เต็มเป็น comment ในไฟล์เทส

- **Phase 10 ชิ้น 1b — dual-write state writers ตาม step 5 mapping จริง** (#362) — local-issues · issue-dedup ·
  autoresume · remote-sessions (`auto_issue_capture`/`issues`/`auto_resume`/`remote/session_store`) ผ่าน helper
  `dual_write.py` เดิม · **ตัดสินใจบันทึกไว้**: runtime fan-out dirs (sessions/tasks/role-memory/knowledge — step 8) **ไม่
  dual-write ต่อไฟล์** (ขนาดไม่มีเพดาน) พึ่ง `apply_pending()` ตอน boot sync เป็นรอบแทน · ไฟล์ที่ไม่อยู่ใน ladder mapping
  (plan.json/claude_auth_config/graft_store) ไม่ dual-write โดยเจตนา — mapping ของ ladder คือ source of truth
  + tests: mirror match / skip เมื่อไม่มี v2 / V2 write fail ไม่ raise / `migrate validate` ผ่านหลังเขียน

- **Workspace 1.2.0 เฟส 0–1 — Workspace Shell + Project Explorer** (#365, แผน `docs/plans/workspace-1.2.0-design/` +
  ข้อแก้ 3 ข้อใน `docs/plans/2026-08-23-master-dev-plan.md` §4) — `project_explorer.py` (view, `QTreeView` native —
  **ไม่มี WebEngine ใหม่**) + `project_file_index.py` (service: lazy dir listing บน worker thread, ignore policy
  `.git node_modules .next dist build coverage runtime venv .venv __pycache__` + เคารพ `.gitignore`, canonical-path
  containment ใต้ project roots, ปฏิเสธ traversal/symlink) · QSplitter ซ้ายใน `ProjectTab` collapse/expand จำ
  width/collapsed ต่อโปรเจกต์ (QSettings ตัวเดียวกับ window geometry) · context menu Open externally / Reveal / Copy path
  (Open in Takkub + Ask Agent = เฟส 2) · git status badge เป็น skeleton (`GitStatusService`, debounced) ต่อจริงเฟส 4 ·
  **`main_window.py` ไม่แตะเลย** (ลด surface ชน PR ตามกฎ) · ADR `docs/architecture/adr-workspace-shell.md` ·
  **บั๊กความปลอดภัยที่เจอระหว่างเขียน**: NTFS junction บน Windows รายงาน `is_symlink()=False` แต่ `resolve()` ทะลุ →
  junction ที่ชี้ออกนอก root หลุดผ่าน containment เงียบๆ ถ้า gate เฉพาะ symlink-flagged → re-verify containment ทุก entry
  (พิสูจน์ด้วย junction จริงผ่าน `worktree_manager._make_link`) · keepalive/project-switch เดิมไม่เปลี่ยน
  + tests: `tests/test_project_file_index.py` · `tests/test_project_explorer.py` · `tests/test_project_tab_explorer.py`
- **Workspace 1.2.0 เฟส 2 — Monaco read-only** (#365) — `editor_widget.py` (`EditorHost`) + `static/editor/index.html`:
  Monaco WebView **1 ตัวทั้งแอป** ใน `QDockWidget` นอก `ProjectTab` (RAM hard rule §4 override ต่อแผนภายนอกที่ขอ 1
  ตัวต่อโปรเจกต์) — lazy create ตอนเปิดไฟล์แรก, `deleteLater` เต็มรูปแบบเมื่อปิด tab ครบ (ไม่ใช้ = +0) · bundle Monaco
  local ไม่มี CDN (`static/editor/vendor/` ว่างในรอบนี้ รอ devops packaging, degrade เป็น read-only `<pre>` viewer
  ถ้ายังไม่มี bundle) · QWebChannel bridge: `requestDiff`/`openExternally`/`revealInExplorer`/`notifyTabClosed`/
  `askAgent` (placeholder เฟส 3+) · internal Monaco tabs ในตัวเดียว + diff-vs-HEAD เป็น per-tab view toggle (ไม่ใช่
  tab แยก) · read-only fallback ไฟล์ binary/เกิน 2MB (cap) · ทุก path ผ่าน `project_file_index.resolve_and_contain`
  เดิม, file read + git diff รันบน worker thread เสมอ · Explorer "Open in Takkub" (เปิดใช้จากเฟส 1 placeholder) +
  double-click → editor · terminal path-click เปลี่ยนจากเปิดด้วย OS app เป็น "Open in Takkub" (exec-extension guard
  เดิมไม่เปลี่ยน) ผ่าน `AgentPane.openInEditorRequested` → `Orchestrator.openFileInEditorRequested` · ยังไม่เขียนไฟล์
  (ไม่มี `saveFile` slot, Monaco `readOnly: true` ทุก model — Ctrl+S โชว์ toast แทน) เฟส 3 ค่อยเพิ่ม
  + tests: `tests/test_editor_widget.py` (pure read/diff helpers + `EditorHost` lazy-create/single-instance/destroy
  lifecycle ผ่าน stub `view_factory` — QWebEngineView จริงชน pytest abort บนเครื่องนี้แม้ offscreen)

## [v1.1.0] - 2026-08-23

### Fixed (แก้)

- **auto-migrate ตอน boot บนเครื่องที่ migrate ไปแล้ว (`layout=mixed`) รันแค่ version-marker ทุกครั้ง → ladder
  step ใหม่ที่เพิ่มทีหลัง (#360's `core-internal-store` และทุก step ในอนาคต) ไม่มีวันถูก apply เอง** (#362,
  ต่อจาก #360/#361) — `MigrationEngine.apply_pending()` ใหม่: รันเฉพาะ step ที่ journal ยังไม่มี entry
  `applied` หรือ `validate()` ของ step นั้นบอกว่ายังไม่ครบ (เช่น version-marker หลังอัปเวอร์ชัน) ตามลำดับ
  ladder จริง — step ที่ applied แล้วและ validate ผ่านถูกข้ามไปเลย ไม่เรียก `apply()` ซ้ำ · boot บน `mixed`
  เปลี่ยนจาก "step 1 เท่านั้น" → `apply_pending()` · failure handling แยกตามชนิด step: step ใหม่ที่ไม่เคย
  apply มาก่อนพัง → `MigrationEngine.rollback_step()` เฉพาะตัวนั้น + event `auto_migrate_rolled_back(step_id)`
  + retry-guard คู่ `(version, step_id)` กันรันซ้ำทุก boot จนกว่าเวอร์ชันจะเปลี่ยน ส่วน step เก่าที่เคย apply
  สำเร็จแต่ validate พังตอนนี้ **ไม่ auto-rollback** (จะทำลาย state ที่เคยดีอยู่) — แค่ log +
  `takkub doctor --storage-layout` WARN ใหม่ 2 อัน (`auto-migrate-stale`, `auto-migrate-pending-rollback`)
  ให้คนตรวจเอง · เทสจำลอง "prod วันนี้" จริง: 8 step เดิม apply สำเร็จ (pre-#360 ladder) แล้ว boot
  บน ladder 9 step วันนี้ → apply เฉพาะ `core-internal-store` ตัวเดียว
- **เทสเขียนไฟล์ลง `~/.takkub` จริงของเครื่องที่รัน → xdist worker ชนกัน `WinError 5` บน Windows CI (ตัวจริง
  ตัวสุดท้ายของ #349)** — `tests/conftest.py` `_isolate_runtime` redirect `role_models._PATH`/`provider_config`
  ไว้แล้ว แต่ไม่เคย redirect `config.SETTINGS_HOME` เอง และ module-level `_PATH = SETTINGS_HOME / ...` ของ
  `provider_models` (ตัวที่พัง: `test_save_apply_preserves_out_of_scope_role_override` → `os.replace` ชน →
  `except OSError` → `QMessageBox.critical` → modal guard จับได้ดังๆ) · `auto_resume` · `exec_mode` ·
  `plan_tier` · `provider_state` · `remote.config` · `pane_tools_policy` · `skill_policy` · `custom_roles`
  (+`CUSTOM_AGENTS_DIR`) ยังชี้ home จริง → isolate ทั้งหมด + patch `config.SETTINGS_HOME` ไปที่ tmp ทั้งก้อน
  (ปลอดภัย — ไม่มีโค้ด branch บน `SETTINGS_HOME == …` ต่างจาก `DATA_HOME`) · **guard กันกลับมาอีก**: autouse
  teardown snapshot ไฟล์ top-level ใต้ SETTINGS_HOME จริงก่อน/หลังทุกเทส — ถ้าอะไรเปลี่ยน = fail ดังทันที
  ไม่ต้องรอ CI แดงถึงรู้ว่ามีเทสหลุด

- **`takkub wait` ถูกตัดด้วย "interrupted by user input" ทั้งที่ user ไม่ได้พิมพ์** (#357) — ต้นเหตุ:
  xterm.js ส่ง terminal auto-reply (CPR `ESC[r;cR` · DA `ESC[?..c` · DSR · OSC reply · focus in/out)
  ตอน Lead TUI redraw หลัง cockpit inject digest/banner ผ่าน `onData` choke point เดียวกับ keystroke จริง
  แยกไม่ได้ด้วย API สาธารณะ (`wasUserInput` ไม่ expose) → แยกด้วย **byte-pattern** ที่ `_on_pane_input`:
  chunk ที่เป็น escape-reply ล้วน (ไม่มี printable/CR/LF) ไม่ stamp `user_input`/draft-tracker — คนพิมพ์จริง
  ไม่มีทางพิมพ์สิ่งเหล่านี้ · chunk ผสมยังถือเป็น user input (conservative) · เพิ่ม `takkub wait
  --no-interrupt` เป็น belt-and-suspenders: ride-out เฉพาะ reason=user_input โดย re-attach role ที่ยัง
  pending ไม่กระทบ interrupt จริงจาก role อื่น (#253)
- **merge proposal ข้อ cleanup ยังแนะ `git worktree remove` ดิบที่พัง "Filename too long" บน Windows** (#358) —
  fix ของ #226 อยู่ใน `takkub worktree merge/clean` เท่านั้น แต่ข้อความ proposal พา Lead ไปทางที่พัง
  (เกิดจริง 3/3 worktree ของ saas_admin วันนี้) → proposal แนะ `takkub worktree merge --role <r>` /
  `takkub worktree clean` แทน + regression test
- **delivery-uncertain / delivery-stale-reap false positive บนใบงานยาว → เสี่ยง assign ซ้ำ** (#359) —
  TTL 120s + resend budget คงที่ ไม่สเกลตามขนาด paste: pane รับใบงาน ~5KB จริงแต่ verify chain settle
  เป็น UNCERTAIN/expired ก่อน CLI จะโชว์ progress → เพิ่ม `Orchestrator._pane_shows_real_progress()`
  (state=working + output สดใหม่) เช็คก่อนแจ้ง Lead ทั้ง 2 จุด (`_warn_lead_delivery_uncertain`,
  `_reap_stale_deliveries`) — ไม่มี notice ถ้า pane ทำงานจริง (state ยัง reap ตามเดิม แค่ไม่ cry-wolf) ·
  **แก้ที่จุดกำเนิดด้วย**: `_on_settled` เทียบ `last_output_monotonic()` หลัง write กับ baseline ก่อน write
  — มี output ใหม่ = accepted แม้ `is_at_ready_prompt()` ยัง True · notice ที่เหลือบอกชัด "ถ้า status ยัง
  working ไม่ต้อง assign ใหม่" · ไม่เปลี่ยน policy ของ #255/#336/#339
- **`delivery_boot_timeout_failed` false positive ตอนเครื่องโหลดหนัก** (#356, auto-captured ×2) —
  `elapsed[0]` ใน `_send_when_ready._check()` ถูกใช้ร่วม 2 เฟส (รอ session เกิด — ไม่มี ceiling เพราะ
  spawn-gate defer ได้ไม่จำกัด / รอ boot marker — ceiling 300s) **ไม่เคย reset ข้ามเฟส** → เวลาที่ governor
  กัก pane ก่อน spawn (memory_low) รั่วเข้า budget ของ boot-marker ทำให้ล้ม ceiling ตั้งแต่ poll แรกหลัง
  session alive ทั้งที่ pane เพิ่งเริ่ม boot → capture `elapsed_at_session_alive` แล้ววัด ceiling จากจุดนั้น
  (ยัง tick-based ไม่ใช่ `time.monotonic()` เพราะเทสทั้งชุดพึ่ง synchronous QTimer mock)

- **Lead pane ค้าง "unrecognised" 9 ชม. ไม่มี auto-recovery (#343)** — ต้นเหตุจาก transcript ของ pane
  ตัวนั้น: hint line ของ claude (`⏵⏵ bypass permissions on (shift+tab to cycle)`) ที่ marker table ใช้จับ
  "ready" ถูกวาด**ครั้งเดียวตอน boot** แล้วไม่วาดซ้ำ (ink diff-render) พอ `/compact` redraw ทั้งจอ
  hint หาย เหลือกล่อง `❯` เปล่าๆ · events.log ยืนยัน 134 ครั้งติดกันจอเป็น `border | ❯ | border`
  เป๊ะทุกครั้ง และ pane เดียวกันช่วงเดียวกันยังโชว์ hint อีกแบบ (`… · esc to interrupt · ← for
  agents`) = claude หมุน hint หลายแบบ ไม่ใช่ string คงที่ — ไล่ wording เป็นเกม fragile ที่ #20 เคยเล่น
  → (1) **auto-recovery probe** ใน `_escalate_stale_marker`: resize-nudge (cols+1 แล้วคืน — ไม่ส่ง
  keystroke เพราะ keystroke เปลี่ยน state ของ CLI ได้ resize ไม่ได้ ปลอดภัยทุก provider) ยิงครั้งเดียว
  ต่อ escalation แล้ว**ดูจอใน sweep tick ถัดไป** (2 เฟส — child ต้องมีเวลา repaint จริงก่อน ไม่ใช่
  อ่าน screen ต่อทันทีหลัง resize ซึ่ง pyte ยังไม่มี byte ใหม่) · log `ready_marker_nudge` ·
  (2) **structural fallback เฉพาะ claude** `PtySession.is_at_claude_empty_composer()`: จับ 3 แถว
  ติดกัน border / `❯` ล้วน / border เท่านั้น — ไม่รับ `>` (กันชน shell prompt), มีข้อความค้างใน input
  ไม่ match, **ไม่ผูกเข้า `is_at_ready_prompt()`/marker table** เรียกเฉพาะจุดที่รู้ provider แล้ว —
  shell prompt หลัง claude ตายไม่มีทางวาดกรอบ unicode + `❯` จึงไม่กลบสัญญาณ crash ตามที่ใบเตือน ·
  หลัง nudge ถ้ารู้จัก/ตรง structural → เคลียร์ streak เงียบ ไม่ page Lead · ไม่งั้นดังทันที (🔴 +
  `_notify_lead`) ในรอบนั้น ไม่รอ streak อีก 3 รอบ
  + tests: `tests/test_stale_marker_detector.py` (+8: nudge ครั้งเดียว / recovered ไม่ดัง / provider
  อื่นดัง / จอเปลี่ยนระหว่างเฟสดัง / detector match-reject 4 เคส)

- **`worktrees/` สะสมซากที่ git ไม่รู้จักจนหลายสิบ GB — `takkub worktree clean` มองไม่เห็น** (#355) —
  วัดจากเครื่องจริง: `~/.agent-takkub/worktrees/TK-ERP` มี 44 โฟลเดอร์ 31.7 GB แต่ `git worktree list`
  รู้จักแค่ 2 · ซากไม่มี `.git` ไม่มี branch · 99% ของขนาดคือ `node_modules` ตัวละ ~770 MB ·
  `clean_isolated()`/`list_isolated()` iterate จาก `git worktree list` อย่างเดียว ไม่เคยมองดิสก์ จึง
  ไม่มีวันเห็น — ผู้ใช้รัน `clean` ได้ "ok: 2 worktree(s)" ก็นึกว่าสะอาดแล้ว · **ต้นเหตุที่ทำให้ซากเกิด
  ปิดไปแล้วตั้งแต่ #226/#227 (`9bd1a10`, 2026-08-15)** — `git worktree remove` เดิมเดินพาธธรรมดาไม่ใช่
  extended-length บน Windows พังกลางทางที่ `node_modules` ลึกๆ แต่ registration/branch ถูกลบต่อไปแล้ว
  (ตรงกับหลักฐานเป๊ะ: ไม่มี `.git` ไม่มี branch) ซากที่เจอสร้างเมื่อ 2026-07-28 = ก่อนไฟล์นั้น
  → เพิ่ม `WorktreeManager.list_orphans()` สแกน `<DATA_HOME>/worktrees/<project>/*` บนดิสก์เทียบกับ
  `git worktree list --porcelain` (จำกัดเฉพาะใต้ managed root — anchor ผิดตัวบน Windows อาจ resolve
  ไปถึง drive root แล้วเดินทั้ง `C:\` · live-pane guard #187 ใช้ร่วมกัน dir ที่ pane ถืออยู่ไม่ถูกนับ)
  · `takkub worktree clean` **รายงาน** orphan + ขนาดรวมเสมอแต่**ไม่ลบ** (อาจมีงานที่ git ไม่รู้จักค้าง)
  · `--orphans` ลบทั้ง dir ผ่าน `remove_worktree_tree()` เดิม (long-path/readonly-safe) ·
  `--orphans-node-modules-only` ลบแค่ `node_modules/` คืน ~99% ของพื้นที่แต่เก็บซอร์สไว้ — ทางที่
  ปลอดภัยกว่าสำหรับคนไม่แน่ใจ · regression test ยืนยันว่า flow ปัจจุบันที่ rmtree ได้บางส่วนยัง
  รายงาน leftover ดังๆ ไม่เงียบ · `dir_stats()` ย้ายจาก `disk_usage` มา `worktree_manager`
  (ทิศทาง import เดิมผิด contract — `disk_usage` import จาก `worktree_manager` อยู่แล้ว)
  + tests: `TestListOrphans` 6 เคส (`tests/test_worktree_manager.py`), CLI 6 เคส (`tests/test_cli.py`)

### Added (เพิ่ม)

- **Phase 10 ชิ้น 1 — dual-write ทุก V1 config writer เข้า `v2/`** (#362) — เหตุผลที่ต้องมาใน 1.1.0 พร้อม auto-migrate:
  ถ้า `v2/` ถูกสร้างแล้วแต่ Settings ยังเขียน V1 อย่างเดียว การเปลี่ยน model pin ครั้งแรกจะทำให้ `model_pin_v2_drift`
  ฟ้อง (และ auto-issue) ทั้งที่ไม่ใช่บั๊ก — dual-write คือสิ่งที่ทำให้ telemetry นั้นมีความหมาย · helper กลาง
  `core/storage/dual_write.py`: **V1 ยัง authoritative** — writer เขียน V1 atomic ก่อนเสมอ แล้ว V2 best-effort
  (`OSError` → log `v2_write_failed` ไม่ raise ไม่ทำ V1 พัง) · skip เงียบบนเครื่องที่ยังไม่มี `v2/` (สร้างเป็นงาน #361) ·
  caller ส่ง payload ที่เพิ่งเขียนมาเลย ไม่ re-read จาก path · V2 target path **reuse `RegistryMapping`/target-path
  methods ของ ladder จริง** ไม่คำนวณซ้ำ (ladder กับ dual-write ไม่ drift กันเอง) · writer ที่ครอบ: `role_models` ·
  `provider_models` · `pane_tools_policy` · `skill_policy` · `provider_config` routing (global + per-project merge) ·
  `custom_roles` · projects registry · state writers ไว้ชิ้น 1b
  + tests: `tests/test_core_storage_dual_write.py` (13) · `test_core_routing.py::test_no_drift_event_after_dual_write_
  when_pin_changed_via_role_models_save` — เกณฑ์ผ่านตรงตัว: แก้ pin ผ่าน `role_models.save` บน fixture ที่ migrate แล้ว →
  Router ไม่ log drift อีก · `test_provider_config.py` integration

- **`takkub doctor --ram` — RAM ต่อ pane แยก claude CLI / node·MCP / QtWebEngine** (#364 lever 6, วัดก่อนทุกอย่าง) —
  `ram_report.py` pure leaf (psutil ที่เป็น dep อยู่แล้ว, ไม่มี Qt/orchestrator import — contract `ram-report-layer`)
  เดิน process tree จาก pythonw ลง descendant ของแต่ละ pane pid · QtWebEngineProcess ที่ map ไม่ได้ **รายงานเป็น shared
  ไม่เดา** · `--json` เป็น baseline ก่อน/หลังของ lever อื่น · performance chip เพิ่ม "RAM top 3 (pane)" ใน tooltip ผ่าน
  QRunnable worker — ไม่เดิน tree บน Qt main thread · `PtySession.pid` public · `Orchestrator.pane_ram_specs()`/
  `ram_status()` + IPC `ram-status` · ตัวเลขจริงเครื่อง dev: claude ~566–637 MB/pane · **node/MCP ของ pane เดียว 717 MB**
  (→ lever 4 สำคัญกว่าที่คิด) · main pythonw 479 MB · shared QtWebEngine 4 process 449 MB · total cockpit 4.66 GB
  + tests: `test_ram_report.py` · `test_doctor_ram_live.py` · `test_orchestrator_ram_status.py` · `test_ram_chip.py` ·
  `test_pty_session_pid_property.py`

- **ladder step ใหม่ `core-internal-store` (step 8) — ย้าย Core V2 internal store `core_home()` → `v2/system/`** (#360) —
  gap ที่ phase8b ระบุไว้: 8 step เดิมย้ายเฉพาะ V1 config แต่ store ที่ Core V2 เขียนเองตั้งแต่ Phase 1–8a
  (`version.json`, accounts/model_catalog JSONL, secrets, conversations) ยังอยู่ที่ `RUNTIME_DIR/core` ·
  `CoreInternalStoreStep`: copy-never-move · **first apply = staging + `os.replace` atomic swap** เพราะ
  `paths.core_home()` fallback จะสลับไปอ่าน `v2/system/` ทันทีที่ dir มี — ห้ามให้เห็นครึ่งเดียว · re-apply =
  merge-in-place · **ยกเว้น `migration_journal.jsonl` + `migration_backups/` ของ ladder เอง** (ผ่าน
  `journal.store_path`/`backups.root` property ใหม่ ไม่ hardcode ชื่อซ้ำ) — journal ที่กำลังเขียนตัวเองอยู่
  ห้ามย้าย · validate เทียบไฟล์ต่อไฟล์ + dir presence · rollback ลบ/restore · `LEGACY_MAPPING` เพิ่ม
  `CORE_INTERNAL` ให้ `doctor --storage-layout` นับ step ถูก
  · **2 บั๊กที่ qa ดักได้ก่อน release** (เกิดบนเครื่องจริงแน่นอนเพราะ apply/validate/rollback เป็นคนละ process เสมอ): (1) `_excluded_names()` เทียบ parent ของ journal ที่ resolve แบบ dynamic — พอ `core_home()` สลับไป `v2/system/` หลัง apply, engine ใหม่ตอน `validate` มองไม่เห็นว่า journal ที่ค้างใน source ต้องยกเว้น → false mismatch → แก้เป็น exclude ตาม**ชื่อ**เสมอ · (2) journal/backups ของ ladder เองอยู่ *ข้างใน* target ที่ step นี้ rmtree ตอน rollback → `journal.record()` mkdir target กลับมาทั้งที่ว่างเปล่า → `core_home()` ค้างชี้ target แอปมองไม่เห็น accounts/conversations ทั้งที่ข้อมูลอยู่ครบใน source → เพิ่ม `paths.migration_home()` = path คงที่ `RUNTIME_DIR/core` (ไม่ flip) ให้ journal/backup ใช้เป็น default — ladder's own bookkeeping ต้องไม่อยู่ในสิ่งที่ ladder ย้าย/ลบ (engine.py ระบุเจตนานี้อยู่แล้ว) · เครื่องเดิมไม่ต้อง migrate journal (migration_home == pre-flip core_home) · regression test จำลอง engine คนละตัว (apply ด้วย A → validate+rollback ด้วย B)
  + tests: happy path · exclude journal/backups · fallback สลับ**หลัง rename เท่านั้น** (จำลอง copy fail
  กลางทาง) · rollback fresh/re-apply · parity กับ `AccountRegistry`/`ModelRegistry` จริง · default ladder = 9

- **auto `migrate apply` ตอน boot — ทุก device ได้ storage layout เดียวกันโดยไม่ต้องพิมพ์เอง** (#361, user
  directive: "auto ให้เพื่อนด้วยเลยตอนเปิด จะได้เหมือนกันทุก device") — `auto_migrate_boot.py` (pure Python
  ไม่มี Qt, เทส headless ได้) รันเป็น stage ที่ 2 ใน boot splash เดิม (`boot_update_window.py`) **หลัง
  provider-update ก่อน MainWindow/spawn pane เสมอ** (= จังหวะ "cockpit ปิด" ที่แผน §2.3 ต้องการ — ไม่มีใคร
  เขียนไฟล์ที่ ladder อ่าน; ordering test คุมไว้) · **pre-flight gate ต้องผ่านครบ**ถึงจะรัน ไม่งั้น skip + log:
  `layout_state() == "v1"` เท่านั้น (ห้ามทับ `mixed`) · ไม่ใช่ dev checkout (`DATA_HOME == REPO_ROOT`) ·
  ดิสก์ว่าง ≥ 2× ประมาณการ · เคย rollback แล้วไม่ลองซ้ำจนกว่า app version เปลี่ยน (กัน loop) · ปิดได้ด้วย
  `TAKKUB_AUTO_MIGRATE=0` (ชนะเสมอ) หรือ Settings → Core V2 toggle `auto_migrate` (default ON) · รัน
  `MigrationEngine.apply()` → `validate()` ตัวเดียวกับ CLI (ไม่มี ladder ใหม่) → ไม่ผ่าน = **rollback
  อัตโนมัติ** + event `auto_migrate_rolled_back` + doctor WARN · สำเร็จ = `auto_migrate_applied` · state ที่
  `SETTINGS_HOME/auto-migrate-state.json` · เกิน 20s splash ขึ้น "still working" ไม่มี timeout (ห้าม spawn
  ก่อนจบ) · **ทุก boot ถัดไปรัน `MigrationEngine.apply_pending()`** — เฉพาะ step ที่ journal ยังไม่ applied หรือ validate ไม่ผ่าน (รวม version-marker) → เครื่องที่ migrate แล้ว (`mixed`) ยังได้ ladder step ใหม่ที่เพิ่มทีหลัง เช่น step 8 `core-internal-store` โดยไม่ต้องพิมพ์เอง · step ใหม่พัง → `rollback_step()` เฉพาะตัว + retry-guard `(version, step_id)` · step เก่าที่เคยสำเร็จแต่ validate พังตอนนี้ → ไม่ auto-rollback แค่ log + doctor WARN — ปิดอาการ
  `version.json` ค้างเวอร์ชันเก่าหลังอัป · headless fallback เมื่อ `TAKKUB_BOOT_UPDATE=0` ·
  `doctor --storage-layout` บอก auto-migrate last run/result + เตือนเมื่อมี local-issue backlog ยังไม่ได้ส่ง
  (เครื่องที่ไม่มี `gh`) · **auto-issue signal ใหม่ 2 ตัว**: `auto_migrate_rolled_back` และ
  `model_pin_v2_drift` (≥1/24h) — เครื่องเพื่อนที่พังหรือ V2 ไม่ตรง V1 จะเปิด issue รายงานกลับมาเอง
  = 1.1.0 บนเครื่องเพื่อนเป็น "ตัวทดลองของเครื่องตัวเอง" ที่ฟ้องเองเมื่อไม่ตรง
  + tests: `tests/test_auto_migrate_boot.py` (24 — gate ทุกข้อ/happy/rollback+event/dev skip/mixed skip/
  toggle off/retry-guard/disk), `tests/test_boot_update_window.py` (worker + ordering),
  `tests/test_doctor_auto_migrate.py`, `tests/test_auto_issue_signals.py`, `tests/test_core_migration.py`

- **Core V2 Wave C ชิ้นที่ 2 — PermissionEngine rewire เข้า `cli.cmd_guard` (epic #309, แผน §1.2)** —
  `PermissionEngine` สร้างเสร็จตั้งแต่ Phase 5c แต่ `cmd_guard` (PreToolUse/Bash hook ที่ยิงทุก Bash call
  ของทุก claude pane) ยังเรียก `pane_guard.classify` ตรง → swap ให้ผ่าน
  `PermissionEngine().evaluate_shell_command()` · **กับดักที่แผน §1.2 ไม่ได้บอก**: `cmd_guard` ส่ง
  `mb_fallback_check` (#304 mb-shard escape hatch) และ `cwd` เข้า `classify()` แต่ `evaluate_shell_command`
  เดิมรับแค่ `(command, role)` — swap ตรงๆ จะทำ mb fallback กับ cwd rule พังเงียบทั้งที่เคลม neutral
  → ขยาย signature ให้ pass-through ทั้ง 2 kwargs verbatim ก่อน · รักษาสัญญา "Never raises. Any
  unexpected failure allows the command (exit 0)" ของ `cmd_guard` — engine import/construct/audit พัง
  → exit 0 ไม่ใช่ exit 2 · audit `capability.shell_command_denied` เฉพาะ DENIED ตามเดิม
  + tests: parity ทุก verdict ของ `pane_guard` ผ่านเส้นทางใหม่ + mb_fallback_check/cwd ถูกส่งจริง
  + fail-open · manual smoke ผ่าน hook จริงบน dev cockpit (DENIED → exit 2 + stderr + audit event)

- **Core V2 Wave C ชิ้นที่ 1 — model resolver wiring เข้า `core/routing/` (epic #309, แผน §1.3)** —
  `Router.effective_model_for(role, provider, project)` + façade `effective_model_for_v2` (flag-off =
  เรียก V1 ตรง / flag-on = ผ่าน Router / exception = fail-open กลับ V1 — รูปเดียวกับ
  `effective_provider_for_v2`) wire เข้า **ทั้ง 3 call site** ใน `spawn_engine.py` (generic-provider
  branch, claude-teammate branch, claude-lead branch) แทน `role_models.model_for(role, provider) or
  provider_models.model_for(provider)` — precedence/env override/`--model` override ไม่เปลี่ยน ·
  **behavior-neutral by construction**: V2 catalog คือสำเนา verbatim ของไฟล์ V1 เดียวกัน จึงต้องคืน
  ค่าเท่ากันทุกกรณี และพิสูจน์ด้วย parity matrix ที่รัน migrate step 1 จริง (ไม่ใช่ fixture มือ) —
  7 เคส precedence × provider + not-migrated + V2 JSON พัง + flag-off + Router raise ·
  รักษาเงื่อนไข **provider-match ของ role pin** (`role_models.model_for` คืนค่าเฉพาะเมื่อ entry.provider
  == provider) ผ่าน helper ใหม่ใน `model_catalog/legacy.py` ที่อ่าน `(provider, model)` ดิบจาก
  `aliases.json` — `ModelProfile` ไม่มี field provider ถ้าใช้มันจะทำ role ที่ pin model ของ codex
  หลุดไปใส่ claude · เครื่องที่ยังไม่ migrate (ทุกเครื่องที่ไม่ใช่ prod) → V1 byte-identical ·
  **V1 ยัง authoritative — V2 เป็น shadow-read**: เมื่อค่าต่างกัน (เช่น user แก้ pin ใน Settings
  หลัง migrate ซึ่งเขียน V1 อย่างเดียว ไม่ sync เข้า `v2/`) คืน V1 + log `model_pin_v2_drift`
  เป็นหลักฐานบน production ว่า V2 พร้อมเป็น source of truth หรือยังก่อน Phase 10 สลับ authority ·
  `tests/conftest.py` isolate `storage_layout_v2()` แบบแคบ (ไม่ repoint `config.DATA_HOME` ซึ่งจะพัง
  `provider_home_env` ที่เช็ค `DATA_HOME == REPO_ROOT`) — เพราะ dev checkout นี้มี `v2/models/*.json`
  จริงจากการซ้อม migrate หลุดเข้าเทส
  + tests: `tests/test_core_routing.py`, `tests/test_core_model_catalog.py` · เทส spawn เดิมทั้งหมด
  เขียวโดยไม่แก้ expected values

## [v1.0.87] - 2026-08-23

### Fixed (แก้)

- **#349 ปิดแล้ว — "full pytest ตายเงียบ exit 127" ไม่ใช่ native crash แต่เป็น modal dialog ที่บล็อกค้าง** —
  CI macOS จับได้ครั้งแรกด้วย instrumentation ที่ใส่ไว้ใน 1.0.86 (`--max-worker-restart=0` +
  `faulthandler_timeout=280`): worker `gw7` ค้างที่ `settings_window.py:1238` ซึ่งคือ
  `QMessageBox.critical()` ใน `except (OSError, ValueError)` ของ `_on_save_apply_clicked`
  — modal dialog บล็อก event loop รอคนกด OK ที่ไม่มีทางมีใครกดใน headless test จน faulthandler
  ฆ่าโปรเซสที่ 280 วินาที แล้ว xdist รายงานเป็น `worker crashed` ที่แยกไม่ออกจาก native abort ·
  thread อื่นว่างหมด มีแต่ main thread ค้างบรรทัดเดียว · ที่ **"1 ใน 3 รอบ"** และ reproduce
  ในเครื่องไม่ได้ เพราะเส้นทางนี้เดินก็ต่อเมื่อการเขียนไฟล์ raise `OSError` จริง ซึ่งเกิดเฉพาะตอน
  ดิสก์/สิทธิ์แกว่งบน runner
  → เพิ่ม autouse fixture `_block_qt_modals` ใน `tests/conftest.py`: patch static ของ modal
  **ทุกตัว** (`QMessageBox.{critical,warning,information,question,about}` ·
  `QInputDialog.{getItem,getMultiLineText,getText,getInt,getDouble}` ·
  `QFileDialog.{getExistingDirectory,getOpenFileName,getSaveFileName}`) ให้ **raise
  `UnexpectedModalDialogError` ทันทีพร้อมบอกว่า dialog ไหนถูกเปิด** แทนที่จะบล็อก — เทสที่เผลอ
  เดินเข้า error path จึงตกดังๆ ใน 0 วินาที แทนแขวน 280 วินาทีแล้วตายเงียบ · เทสที่ตั้งใจทดสอบ
  dialog ยัง `monkeypatch` ทับเองได้เหมือนเดิม (แพทเทิร์นที่ suite ใช้อยู่แล้ว) ·
  **ไม่แตะ production** — dialog ในโค้ดจริงถูกต้องแล้ว user ควรเห็น

- **cockpit ตัวที่สองที่เปิดจาก pane เขียนทับไฟล์ `port` ของตัวแรก → `takkub` ทุกคำสั่ง route ผิด instance** (#354) —
  pane ทุกตัวถูก stamp `TAKKUB_PORT_FILE` ของ cockpit ที่ spawn มัน (ตั้งใจ เพื่อ multi-instance)
  แต่ค่านั้น **inherit ต่อไปยัง process ลูก** — ถ้าลูกเป็น cockpit อีกตัว มันจะเอา path ของ
  instance แรกมาเป็นที่เขียนพอร์ต**ของตัวเอง** ทั้งที่ `DATA_HOME` คนละที่ ผลคือทุกคำสั่ง `takkub`
  ที่ยิงไป instance แรกถูก route ไปหา instance ที่สองแทน · อาการที่เห็นไม่บอกใบ้เลยว่าเป็นเรื่องพอร์ต:
  `unauthorized: lead-only command` / `unauthorized: ... requires a valid pane token` ทั้งที่
  `takkub list`/`doctor` ยังทำงานปกติ (แค่ตอบจาก cockpit ผิดตัว) — pane ถึงกับสรุปเองว่าเป็น
  stale pane token ฝั่ง server ซึ่งผิดทาง · แถมค่าที่ผิดยัง**ถูกอบเข้า env ของทุก pane ที่
  cockpit นั้น spawn ต่อ** แก้ไฟล์ `port` เฉยๆ จึงไม่พอ ต้อง restart cockpit
  → แยกการ resolve เป็น 2 ทาง: `config._get_port_file()` (**client-side** — pane/CLI ยัง honor
  override ทุกกรณีเหมือนเดิม สัญญาเดิมไม่เสีย) กับ `config._effective_port_file_for_app()`
  (**app-side** — ใช้ตอนเขียนพอร์ตและตอน stamp env ให้ pane) ซึ่งเชื่อ override เฉพาะเมื่อเป็น
  ตัวที่ process นี้ derive เองสำหรับ multi-instance, หรืออยู่ใต้ `DATA_HOME` ของตัวเอง,
  **หรือไม่มี pane marker (`TAKKUB_ROLE`) ใน env** — เงื่อนไขสุดท้ายสำคัญ เพราะ
  `_restart_env` ระบุสัญญาไว้ว่า "user override จาก shell ต้องอยู่รอดข้าม restart" ซึ่ง
  หน้าตาเหมือน leak ทุกประการถ้าดูแค่ path · `.resolve()` ทั้งสองฝั่งก่อนเทียบ (symlink/case
  บน Windows) · error `unauthorized` แนบ port + `DATA_HOME` ของ instance ที่ตอบ ·
  `takkub doctor` เพิ่มหมวด `[port] instance-match` ผ่าน command ใหม่ `instance-identity`
  + tests: `tests/test_config.py`, `tests/test_pane_port_file.py`, `tests/test_cli_server_auth.py`,
  `tests/test_doctor_port_identity_live.py` + sync-guard กัน literal ที่ duplicate ข้ามโมดูล
  (`config.py` ต้องคง `leaf-modules-pure` จึง import `_restart_env` ไม่ได้) drift เงียบ

- **flaky test ตัวที่ 5: `proc.wait(timeout=5)` รอ Windows Job Object ฆ่า process** —
  `TestKillOnCloseJob` ปิด job handle แล้วรอ `ping` ตาย ภายใน 5 วินาที ปกติเสี้ยววินาที แต่ตอน
  เครื่องโหลดหนัก (xdist 8 worker) kernel teardown เกิน 5 วินาทีได้ → ขยายเป็น 30 วินาที ·
  **ต่างจาก 4 ตัวก่อนหน้า**: timeout ตรงนี้ไม่ใช่ assertion ว่า "ต้องเร็วแค่ไหน" แต่เป็น safety
  bound กันเทสแขวนถาวร การขยายจึงไม่ทำให้เทสอ่อนลง — ถ้า Job Object ไม่ฆ่า process จริง
  เทสยังตกเหมือนเดิม แค่ตกช้าลง

- **flaky test ตัวที่ 4: assert thread set ทันทีหลัง `stop()`** —
  `test_enabled_starts_a_real_server_and_stop_tears_it_down` assert
  `set(threading.enumerate()) == before` ทันทีที่ `rc.stop()` คืนค่า — แต่ `stop()` join แค่
  accept-loop thread ของตัวเอง ส่วน handler thread ที่ `ThreadingMixIn` แตกออกมาตอน `_start()`
  ยิง loopback probe (`diagnostics.probe_local`) ไม่มีใคร track/join มันจบทีหลังเสี้ยววินาที
  ปกติไม่ทัน แต่บน windows CI ที่โหลดหนักมันโผล่ → bounded poll รอ thread set converge (5s)
  แล้วค่อย assert — leak จริงยังตกเหมือนเดิม (ไม่มีวัน converge) แค่ตกช้าลง 5 วินาที ·
  ข้อความ assert บอก `leaked=` / `missing=` แทน repr ทึบๆ ที่อ่านไม่ออกว่า thread ไหนเกิน
- **sweep แพทเทิร์น "assert post-condition ของงาน async ทันที" ทั้ง `tests/`** — flaky ทั้ง 4 ตัว
  ของวันนี้เป็นโรคเดียวกัน (thread เริ่มไม่ทัน / ตายไม่ทัน / นาฬิกาช้ากว่าที่คิด) จึงไล่หา
  `threading.enumerate()`/`active_count()`/`is_alive()` ที่ assert ทันทีหลัง
  `stop()`/`close()`/`terminate()`/`quit()`/`shutdown()` ทั้งหมด — **ที่เหลือปลอดภัยแล้วทุกตัว**
  (มี `join(timeout=)` ก่อน assert, ใช้ `_pump_until` เดิม, หรือ assert ค่าที่ capture ไว้ก่อน teardown)
  ไม่พบตัวใหม่

- **ไล่เก็บ assert เชิงเวลาที่เหลือทั้ง `tests/`** — sweep หา `assert elapsed < <ตัวเลข>` ทั้งหมด
  เจออีก 3 จุด แก้ 2 ปล่อย 1: `test_remote_http_server.py:1107` (`elapsed < 1.0` — **ซ้ำซ้อน**
  เพราะบรรทัดถัดไป `assert pending.reply.empty()` พิสูจน์สัญญาเดียวกันแบบ deterministic อยู่แล้ว →
  ลบทิ้งพร้อม `start`/`elapsed` ที่ไม่ได้ใช้) · `test_pty_spawn_timeout.py:57` (`elapsed < 3.0` →
  `assert not release.is_set()` ใช้ Event ที่มีอยู่แล้วพิสูจน์ว่า timeout ยิงตอน native call
  ยังค้างอยู่จริง) · `test_pty_backend_missing_cwd.py:33` **ไม่แตะ** — guard raise แบบ synchronous
  ไม่มี thread/sleep เข้ามาเกี่ยว ไม่ใช่ flaky-shaped

- **flaky test ตัวที่ 3: assert เวลาบนนาฬิกาจริง** — `test_timeout_path_leaves_task_unchanged_and_does_not_block_the_caller`
  วัด wall clock ว่า hook ต้องคืนค่าใน `< 1.0` วินาที (timeout ของ hook เอง 300ms) — บน windows
  runner ที่โหลดหนักโปรเซสถูก starve จน 300ms กลายเป็น 1.23s แล้วตก (production ถูกต้องแล้ว —
  `assert out == _TASK` ผ่าน แปลว่าเดินเส้น timeout จริง) → เปลี่ยนไปพิสูจน์สัญญาแบบ deterministic
  ด้วย `threading.Event` คู่ (`entered`/`release`): worker บล็อกค้างที่ `release.wait()` แล้ว assert
  `not release.is_set()` หลัง hook คืนค่า = พิสูจน์ว่าไม่ได้รอผลของ worker โดยไม่มีตัวเลขเวลาสักตัว
  · แข็งแรงกว่าเดิมด้วย: `assert entered.wait()` พิสูจน์ว่า worker ถูกเรียกจริง ซึ่งของเดิมไม่เคยเช็ค
  · `try/finally` ปล่อย thread เสมอ ไม่ทิ้งค้าง


### Fixed (แก้)

- **TOCTOU ใน `pythonLooksExecutable()` — CodeQL alert #29 (`js/file-system-race`)** —
  `npm/scripts/lib.js` เช็ค `statSync(py)` (isFile + size) แล้วค่อย `openSync(py)` อีกครั้งเพื่ออ่าน
  PE header = check-then-use บน **ชื่อไฟล์** คนละจังหวะ ไฟล์ที่ตรวจกับไฟล์ที่อ่านจริงอาจไม่ใช่ตัวเดียวกัน
  → เปลี่ยนเป็น `openSync()` ครั้งเดียวแล้ว `fstatSync(fd)` + `readSync(fd)` จาก descriptor เดิมตลอด
  (`closeSync` ใน `finally` ครอบทุกเส้นทางรวม early-return) ผลลัพธ์เหมือนเดิมทุกเคส ยังเป็น static
  check ล้วนไม่มี spawn/exec ตามเจตนาเดิมของ #341 · rule เดียวกับ alert #4 (`pathfix.js`) ที่เคยแก้ไปแล้ว
  + tests: 6 เคสใน `npm/scripts/lib.test.js` (ไม่มีไฟล์ / เล็กกว่า min size / เป็นไดเรกทอรี /
  win32 header ไม่ใช่ MZ / win32 header MZ / non-Windows) mock `process.platform` ทั้งสองฝั่ง

- **flaky test: `test_get_build_status_distinguishes_queued_from_in_flight`** — เทส start 5 thread
  แต่ sync แค่ 2 (`entered.acquire()` ×2 = รอเฉพาะตัวที่เข้า `_run_build`) แล้ว assert
  `len(_building) == 5` ทันที ทั้งที่อีก 3 ตัวแค่ต้องไปถึงบรรทัด `_building.add()` ซึ่งอยู่**ก่อน**
  semaphore (`graft_autobuild.py:615`) — บน windows runner ที่โหลดหนัก + xdist 8 worker
  thread ที่ 5 ยังไม่ทัน register → `assert 4 == 5` (production ถูกต้องแล้ว ไม่แตะ) → เพิ่ม
  bounded poll `_wait_until()` รอให้ครบก่อน assert (ไม่ใช่ sleep ตายตัว, ไม่ xfail/skip)
  assert เดิมครบทั้ง 3 ข้อ · flake ตัวนี้ซ่อนมานาน — xdist ที่เพิ่งเปิดใน 1.0.86 แค่ทำให้มันโผล่

- **`.gitignore` กฎ `v2/` กลืน `docs/v2/` ทั้งโฟลเดอร์** — กฎที่ตั้งไว้กัน output ของ
  `migrate apply` บน dev checkout (`<repo>/v2/`) ไม่ได้ anchor ไว้ที่ root มันเลย match
  `docs/v2/` ด้วย ซึ่งเก็บแผน/รายงาน Core V2 ทั้งชุด → `git add docs/v2/<ไฟล์>` fail
  และ `git add -A` ข้ามไฟล์ V2 ใหม่แบบเงียบๆ (ไฟล์ที่ track อยู่แล้วรอดมาได้เพราะ gitignore
  ไม่มีผลกับไฟล์ที่ track แล้ว จึงไม่มีใครเห็นปัญหาจนกว่าจะเพิ่มไฟล์ใหม่) → เปลี่ยนเป็น `/v2/`

- **flaky test ตัวที่ 2: `TestPermissionErrorRetry` patch `pathlib.Path.stat` ทั้งโปรเซส** —
  เทส monkeypatch `Path.stat` ที่ระดับคลาส แล้วนับ call ด้วย counter ที่ raise `PermissionError`
  2 ครั้งแรก — ระหว่างที่ patch ค้าง โค้ดอื่นในโปรเซสเดียวกัน (thread เบื้องหลัง) เรียก
  `mkdir()`/`is_dir()` ไปกิน quota ของ counter แล้ว `PermissionError` โผล่นอกเทสตัวเอง
  (traceback ชี้ `pathlib.py:1250 is_dir()` ไม่ใช่ assert ของเทส) → ให้ patch delegate กลับไป
  `real_stat` ทันทีถ้า path ไม่ใช่ไฟล์เป้าหมายของเทส ทำทั้ง `test_stat_retries_then_succeeds`
  และ `test_stat_gives_up_after_max_retries` (ตัวหลังเดิม raise ทุก path = อันตรายกว่า)

- **Wave B: `takkub migrate apply` รันจริงบน prod ครั้งแรก (epic #309)** — ก่อนหน้านี้ ladder
  ถูกพิสูจน์แค่กับ fixture V1 home และ dry-run แบบ read-only บน dev checkout เท่านั้น รอบนี้รันจริง
  บน `installed_merged` (`~/.agent-takkub`) → apply 8/8 + validate 8/8,
  `doctor --storage-layout` = `mixed` (คือสำเร็จ ไม่ใช่ `v2` — copy-never-move ทำให้ V1 ยังอยู่ครบ),
  `v2/` = 696.9 MB, ไม่มีไฟล์ V1 ไหนถูกลบหรือแก้ · รายงานเต็ม + ตัวเลข pre-flight ที่ต่างจาก
  baseline (อธิบายได้ทั้ง 4 จุด: คนละ home shape) อยู่ที่ `docs/v2/wave-b-apply-report.md`
  · ผลพลอยได้: model registry ของ Wave A ได้ทดสอบกับข้อมูลจริงครั้งแรก (แผน §1.3 ระบุเองว่า
  ทำไม่ได้จนกว่า apply จะรัน) — composite id อ่านข้อมูลจริงถูกต้อง

### Added (เพิ่ม)

- **Core V2 model registry store (`core/model_catalog/`) — epic #309 Wave A ชิ้นสุดท้าย** —
  `core/models/` เดิมมีแต่ dataclass และไม่มีใคร construct เลยนอกจากเทส → เพิ่ม `ModelRegistry` /
  `ModelProfileRegistry` (JSONL upsert-log + tombstone แพทเทิร์นเดียวกับ `core/accounts/registry.py`)
  และ `legacy.py` ที่แกะ blob ของ ladder step 1 (`{"schema","migrated_from","migrated_at","data"}`)
  จาก `models/registry.json` / `models/aliases.json` เป็น `ModelDefinition`/`ModelProfile` จริง
  fail-open ทุกทาง (ไฟล์ไม่มี/JSON พัง/`data` ผิดรูป → `[]` ไม่ raise — ซึ่งคือสภาพของทุกเครื่อง
  วันนี้ เพราะยังไม่มีใครรัน `migrate apply`) · แผน §1.3 เดิมระบุให้วางที่ `core/models/registry.py`
  ซึ่ง**ทำไม่ได้** — contract `core-models-pure` ห้าม `core.models.*` import `core.storage` เด็ดขาด
  จึงแยกเป็น package ใหม่แบบเดียวกับที่ `core/accounts/` ทำกับ `core/models/account.py`
  (แก้เอกสาร §1.3 บันทึกเหตุผลไว้แล้ว) · **ยังไม่ wire เข้า `core/routing/`** — resolver คือ Wave C
  ที่ถูกล็อกไว้หลัง `migrate apply` โดยตั้งใจ
  + 20 tests (`tests/test_core_model_catalog.py`)
  - **กันข้อมูลหายเงียบ:** `ModelDefinition.id` ใช้ composite `provider:model` ไม่ใช่ model id เปล่า —
    `provider-models.json` ให้ 2 provider ชี้ model เดียวกันได้ (claude กับ cursor ต่างก็ `claude-sonnet-5`)
    แต่ registry key ด้วย `id` ตัวหลังจะทับตัวหน้าทิ้ง แล้ว `for_provider("claude")` คืน `[]`
    ทั้งที่มี — bug class เดียวกับ #340/#341/#346/#350


- **CI job `npm-wrapper` — เทส JS ของ npm wrapper ไม่เคยรันใน CI มาก่อนเลย** — `.github/workflows/ci.yml`
  ไม่มี Node step สักบรรทัด (`grep 'npm test' / 'node --test' / 'setup-node'` = 0 matches) เทสทั้ง 15 ตัว
  ใน `npm/scripts/*.test.js` จึงรันเฉพาะตอนมีคนพิมพ์ `npm test` เอง — รวมถึง guard ของ #340
  (กัน publish wheel ผิดเวอร์ชันเงียบๆ อย่างที่เกิดกับ 1.0.84) และ guard ของ #341/#29 →
  เพิ่ม job `npm-wrapper` (ubuntu-latest, `timeout-minutes: 5`, `permissions: contents: read`,
  `setup-node@v4` lts/*, รัน `npm test` ตรงๆ — `package.json` ไม่มี dependency จึงไม่ต้อง `npm ci`)

## [v1.0.86] - 2026-08-23

### Fixed (แก้)

- **`migrate apply` step `runtime-triage` ทับผลของ step `state` แล้วรายงาน `ok` ทั้งคู่ + `rollback` ไม่คืน storage layout เป็น `v1`** (#350) —
  step 5 (`state`) เขียน `autoresume.json`/`remote.json` ตรงเข้า `v2/state/sessions/`; step 8
  (`runtime-triage`) copy `RUNTIME_DIR/sessions` **ทั้งโฟลเดอร์** เข้า V2 target เดียวกันด้วย
  `rmtree` แล้ว `copytree` ทับ — ลบไฟล์ของ step 5 ทิ้งเงียบๆ ทั้งที่ทั้งสอง step รายงาน `ok: true`
  (เจอเฉพาะตอนรัน `validate` แยกต่างหากทันทีหลัง apply) แก้โดยเปลี่ยนเป็น
  `copytree(..., dirs_exist_ok=True)` (merge เข้า target แทนการทับทั้งโฟลเดอร์) และเพิ่ม
  `MigrationEngine.apply()` ให้ re-validate ทุก step หลัง ladder รันจบ ดาวน์เกรด report เป็น
  `ok: False` ทันทีถ้า on-disk state จริงไม่ตรงกับที่ step อ้าง (กัน silent-success ธีมเดียวกับ
  #340/#341/#346) — อีกด้าน `migrate rollback` เดิม restore ทีละไฟล์แต่ไม่เคยลบ `v2/` root
  ทั้งก้อน ทำให้ `doctor --storage-layout` ค้าง `mixed` ตลอดไปหลัง apply ครั้งแรก (ชน pre-flight
  ของแผนเองที่ห้าม `apply` ทับสภาพ `mixed`) แก้โดยให้ `rollback()` ลบ `v2/` root ทิ้งทั้งก้อนเมื่อ
  ทุก step คืนสำเร็จครบ (ปลอดภัยตามดีไซน์ copy-never-move — V2 ไม่เคยเป็นที่เก็บข้อมูลตัวจริง)

- **QTimer.singleShot ของ spawn-stagger รั่วทิ้งไว้ 5 ตัวต่อรอบ spawn** (#345) — `QTimer.singleShot`
  แบบ static ผูก lifetime ไว้กับ receiver ที่ไม่มีใครถือ ทำให้ timer ค้างใน event loop ต่อให้ pane
  ถูกปิดไปแล้ว (spawn 20 panes = 100 timer ค้าง) → แก้เป็น instance-owned `QTimer` ที่ owner ถือ
  reference จริงและ `stop()`+`deleteLater()` ตอน teardown; ไล่ปิดจนเหลือ **0** ทุกเส้นทาง
  (`f17fe1d` + `aac5dd8`)

- **argv assembly ที่ extract ออกมาแล้วไม่เคยถูกเรียกใช้จริง** (#347) — `assemble_generic_argv` /
  `assemble_claude_argv` ถูกแยกออกมาเป็นฟังก์ชันบริสุทธิ์ (Wave A, #309) แต่ `spawn_engine` ยัง
  ประกอบ argv ด้วยโค้ดเดิมคู่ขนาน — เท่ากับมี logic 2 ชุดที่ drift จากกันได้เงียบๆ → wire เข้า
  call site จริงทั้งสองเส้น (`spawn_engine.py:2188`, `:2971`)

- **transcript parser ระเบิดเมื่อ schema ของทั้งไฟล์เปลี่ยน** (#348) — parser เดิม guard เฉพาะราย
  record แต่ไม่ได้ guard กรณี provider เปลี่ยนโครงทั้งไฟล์ (top-level ไม่ใช่ list/dict ที่คาด) →
  เพิ่ม whole-file schema guard คืน result ว่างแทนการโยน exception ขึ้นไปถึง UI

- **codex pane ค้างที่ `Starting MCP servers` ไม่มีวันจบ** (#351) — `_CODEX_SERVER_KEYS` ไม่เคย
  forward `startup_timeout_sec`/`tool_timeout_sec` ลง config ที่ generate ให้ codex ทำให้ MCP server
  ที่ handshake ไม่ตอบค้างแบบไม่มี timeout → forward ทั้งสองคีย์ + synthesize default
  `startup_timeout_sec=120` เมื่อ user ไม่ได้ตั้ง

- **deny-by-default พังบน codex 0.149** (#352) — เดิมมีแค่ `_CODEX_RESOLVE_SAFE_MIN_VERSION`
  (floor เปิดปลาย) เท่ากับเคลมว่า codex **ทุกเวอร์ชันในอนาคต** ปลอดภัย ทั้งที่ verify มาถึงแค่
  0.146 → เพิ่ม `_CODEX_RESOLVE_SAFE_MAX_VERSION = (0, 146, 0)` ปิดช่วงเป็น range ที่ทดสอบจริง
  เวอร์ชันนอกช่วงตกกลับเส้นทาง conservative แทนที่จะเชื่อเงียบๆ

- **shell pane กับ teammate pane ใช้ `CODEX_HOME` คนละที่** (#353) — `doctor.check_provider_isolation`
  คาด provider home ที่ถูก inject ไว้ แต่เส้นทาง shell pane ใน `spawn_engine` ไม่ได้เรียก
  `inject_provider_home_env` เลย codex/opencode ที่เปิดจาก shell pane จึงไปอ่าน config คนละชุดกับ
  ที่ cockpit เตรียมไว้ → เรียก `inject_provider_home_env` ในเส้นทาง shell pane ด้วย
  (`CODEX_HOME`, `XDG_DATA_HOME`/`XDG_CONFIG_HOME`)

- **CI แขวนเงียบได้ถึง 6 ชั่วโมง + xdist restart worker ที่ตายแล้วรันต่อโดยข้ามเทสไป ~174 ตัว** —
  `.github/workflows/ci.yml` ไม่เคยมี `timeout-minutes` เลยสักจ็อบ (เจอจริง: ubuntu ค้าง 24+ นาที
  ขณะที่ windows จบใน 3 นาที) และ xdist default จะ restart worker ที่ตายแล้วเดินหน้าต่อ ทำให้ run
  จบด้วยสถานะ "ผ่าน" ทั้งที่นับได้ 8442 จาก 8616 → ใส่ `timeout-minutes: 20` ทั้งสองจ็อบ,
  `--max-worker-restart=0` (worker ตาย = fail ดังๆ พร้อมชื่อเทส), `--timeout` ราย test และ
  `faulthandler_timeout = 280` ที่ยิงก่อน pytest-timeout — สำคัญเพราะ xdist ต่อเฉพาะ **stdout** ของ
  worker กลับมาที่ controller (stderr ปล่อย inherit) dump ของ pytest-timeout จึงหายไปกับ
  `os._exit()` ส่วน faulthandler เขียนลง stderr fd ที่ dup ไว้จึงรอด

### Changed (เปลี่ยน)

- **full test suite รันขนานด้วย pytest-xdist — 357s → 113s** — `takkub qa-gate` (full) ใช้
  `-n <workers> --dist loadscope` (cap 8 worker, override ด้วย `TAKKUB_QA_XDIST_WORKERS`);
  `--targeted` ยังรัน serial เหมือนเดิม
- **`docs-verify` เร็วขึ้น 390 เท่า — 93s → 0.24s** — `verify_symbol()` เดิม glob + อ่านไฟล์ `.py`
  ทั้ง 277 ไฟล์ **ใหม่ทุกครั้ง** ต่อ doc symbol 1 ตัว (337 ตัว) = O(refs × files) → เปลี่ยนเป็น
  index รอบเดียวแล้ว cache (`_build_symbol_index`, `functools.cache`) แล้วเช็ค membership O(1)
  ผลลัพธ์เท่าเดิมทุกประการ (44 results) · `docs-verify` เป็น pre-commit hook ด้วย ทุก commit
  ที่ผ่านมาจ่ายค่านี้อยู่

### Fixed (test infra)

- **wheel build ชนกันข้าม xdist worker** — `tests/test_installed_mode_gate.py` ให้ทุก worker
  `python -m build` เข้า `build/` เดียวกันพร้อมกัน (3 worker = 3 error) → build **ครั้งเดียวต่อ
  pytest run** หลัง cross-process lock (`os.O_CREAT|os.O_EXCL`) + shared wheel cache ที่
  `tmp_path_factory.getbasetemp().parent` — เร็วขึ้นอีก ~60s ด้วย
- **`_main_thread_heartbeat_age` รั่วข้ามเทส** — `test_single_instance_watchdog` เขียน module
  global ทิ้งไว้ ทำให้ `test_no_content_watchdog_cap` `RecursionError` เมื่อ xdist จับคู่ไฟล์คนละ
  ลำดับ → reset ใน autouse fixture ของ `tests/conftest.py`
- **`terminate()` race ไม่ใช่ state รั่ว** — `terminate()` default `wait=False` ทำให้
  `_writer.quit()`/`_reader.quit()` วิ่งบน daemon thread ขณะที่ `request_stop()` ทำแบบ sync เทส
  ที่ assert ผลของ teardown จึงตกเฉพาะตอนรันเต็ม → เทสเรียก `terminate(wait=True)` (โค้ด
  production ไม่แตะ — async teardown ตั้งใจให้ Qt main thread ไม่ค้างตอน `taskkill /T`)
- **assert ที่ผูกกับความยาว tmp path** — `test_done_note_symmetrize` ตกเฉพาะ macOS
  (`/private/var/folders/...` + `popen-gwN` ของ xdist ยาวเกิน) → assert สัญญาการย่อโน้ตจริง
  แทนความยาวรวม

## [v1.0.85] - 2026-08-22

### Fixed (แก้)

- **`takkub release` ไม่ build wheel ใหม่ → npm publish แนบ wheel เวอร์ชันเก่าไปเงียบๆ** (#340) —
  `dist/` เป็น gitignore ไม่มีใครเห็นว่าค้าง wheel เวอร์ชันก่อนอยู่ ตอน publish 1.0.84 tarball
  แนบ `1.0.82-py3-none-any.whl` ไปแทน ผู้ใช้ `npm i -g agent-takkub@latest` ได้โค้ดเก่าโดยไม่มี
  อะไรเตือน → root cause: 3 จุดพร้อมกัน (1) `release()` bump เวอร์ชันแต่ไม่เคย build wheel เอง
  (2) ไม่มี guard เทียบเวอร์ชันก่อน publish (3) `postinstall.js`'s `findWheel()` เลือกด้วย
  `readdirSync().sort()` ตัวสุดท้าย — string sort ทำให้ "1.0.9" > "1.0.10" → แก้ทั้ง 3: `release()`
  เรียก `build_wheel()` (`python -m build --wheel`, ลบ `dist/*.whl` เก่าทิ้งก่อนเสมอ) หลัง commit+tag
  ของจริง; `npm publish` มี `prepublishOnly` (`npm/scripts/preflight-publish.js`) เทียบเวอร์ชันใน
  `package.json` กับชื่อไฟล์ wheel ใน `dist/` ตายทันทีถ้าไม่ตรง/ไม่มี/มีมากกว่า 1 ไฟล์; `postinstall.js`
  เลือก wheel จากเวอร์ชันที่ประกาศใน `package.json` ตรงๆ (`findWheelForVersion`, shared ใน
  `npm/scripts/lib.js`)
  + tests: `TestBuildWheel`/`TestReleaseWheelStep` (`tests/test_release.py`),
  `npm/scripts/lib.test.js`, `npm/scripts/preflight-publish.test.js`

- **takkub CLI ตายเงียบทั้งระบบเมื่อ venv interpreter ถูกเขียนทับ** (#341) —
  `venv/Scripts/python.exe` ถูกโปรเซสภายนอกเขียนทับด้วยไฟล์ 29 ไบต์ (ไม่ใช่ PE จริง)
  ระหว่างเซสชัน แต่ launcher ทุกตัว spawn มันตรงๆ โดยไม่เช็คก่อน → CreateProcess ล้ม
  แบบเงียบหรือ hang กู้คืนยาก ผู้ใช้เห็นแค่ "ไม่มีอะไรเกิดขึ้น" ไม่มี diagnostic เลย →
  แก้ 3 จุด: (1) launcher ทั้ง 4 ตัว (`npm/bin/takkub.js`, `npm/bin/agent-takkub.js`,
  `bin/takkub.cmd`, `bin/takkub`) ตรวจสุขภาพ interpreter แบบ **static** (ขนาดไฟล์ +
  PE magic bytes บน Windows) ก่อน spawn ทุกครั้ง — จงใจไม่ execute เพื่อทดสอบ เพราะ
  การ spawn ไฟล์ที่พังคือขั้นที่ทำให้ระบบ lock/hang จนกู้คืนยาก พร้อม diagnostic
  + วิธีกู้คืนแทนที่จะ exit เงียบ (2) `cli.py` main(): write-path commands (send/
  done/issue/assign/goal/…) ที่ได้ `ok=True` แต่ไม่มี `msg` ยืนยันจาก daemon ถูก
  treat เป็น failed (exit non-zero) แทนอ่านเป็น success เงียบๆ — defense-in-depth
  เผื่อกรณีอื่นที่ไม่ใช่ interpreter พัง (3) `doctor.py::check_installed_integrity()`
  เพิ่มเช็ค venv-python โดยอ่านไฟล์บนดิสก์ตรงๆ (ไม่ใช่ image ที่โหลดอยู่ใน memory)
  ทำให้ cockpit ที่กำลังรันอยู่ (image เก่ายังดี) ตรวจจับความเสียหายกลางเซสชันได้
  แม้ subprocess ใหม่จะรันไม่ได้แล้วก็ตาม
  + follow-up: (2) เองก็มี false-failure — `takkub issue show` fail ทุกครั้งแม้
  สำเร็จจริง เพราะ `cmd_issue_show` คืน `{ok: True, msg: ""}` เสมอ (เนื้อหา print
  ตรงไปยัง stdout แยกจาก `msg` field) ถูก write-confirmation guard ใหม่ override
  เป็น False → แก้ด้วยตั้ง `quiet=True` เพราะ confirmation จริงอยู่ที่เนื้อหาที่
  print ไปแล้ว
  + tests: `tests/test_cli_write_confirmation.py`, `tests/test_doctor.py`,
  `tests/test_issues.py`

- **`main_thread_stall` เกิดซ้ำทุก 5s tick** (#342) — ยืนยันจาก main-thread stack
  trace 2 dump ตรงกันใน boot.log: `Orchestrator._idle_watchdog` (5s tick) →
  `_check_idle_teammates` → `_check_stuck_tool_panes` → `effective_provider_for`
  → `_provider_available` เรียก `shutil.which()` เดิน PATH สดบน **Qt main thread**
  ทุก tick ทุก pane ที่ working อยู่บน codex/gemini-agy ข้ามทุกโปรเจกต์ที่เปิด →
  แก้ด้วย TTL cache 15s เฉพาะ CLI-installed probe (`shutil.which`) ตัวที่แพงจริง
  + regression ที่ตามมาในรอบเดียวกัน: cache รอบแรกครอบ `is_disabled()` ด้วย ทำให้
  `settings_window._sync_role_provider_badge()` (ต้องอ่าน provider_state สดทันที
  ทุกครั้งที่เปลี่ยน combo) เห็นค่า disabled ค้างได้นานถึง 15s — module-global
  cache ไม่มี reset hook เลย ทำให้ค้างข้ามเทสด้วย (root cause ของ
  `test_substitute_badge_shown_when_selected_provider_unavailable` ที่ qa เจอ
  flaky) → แยก cache ให้ครอบเฉพาะ CLI-installed probe ส่วน `is_disabled()` อ่านสด
  เสมอ (เป็น JSON-file read เล็กๆ ไม่ใช่ตัวที่แพง) เพิ่ม
  `reset_provider_available_cache()` ให้เทส reset ได้ เรียกจาก conftest.py
  autouse fixture กันค้างข้ามเทสไฟล์อื่น
  + ค้างเป็น follow-up: #343 (Lead pane sat unrecognized ~9 ชม. — ไม่ใช่ signal
  เดียวกับ main_thread_stall, temporal correlation อ่อน จึงเปิดเป็น issue แยก
  รอ live reproduction)
  + tests: `tests/test_provider_config.py`

- **pytest suite ตายเงียบแบบ native abort กลาง CI windows — ไม่มี traceback ไม่มี
  summary** (#344) — จุดตายขยับทุกรอบ (35% ใน repro venv, 46%/51%/77% ข้าม CI run)
  = timing-dependent ไม่ใช่บั๊กของเทสตัวใดตัวหนึ่ง root cause: QTimer ที่รั่วจาก
  เทสก่อนหน้ายังยิงต่อใต้ QApplication เดียวที่ `conftest.py::_qt_session_app`
  ถือไว้ทั้ง session — เมื่อ exception หลุดจาก slot ที่ Qt เรียกจาก C++ โดยไม่มี
  `sys.excepthook` มารับ (ติดตั้งเฉพาะ GUI entrypoint จริงใน app.py) PyQt6 default
  คือ qFatal() abort ทั้งโปรเซสทันที (บั๊กคลาสเดียวกับ console-sweeper ที่แก้ไป
  แล้วใน 33dcf5d) → แก้ 2 ชั้น: (1) `conftest.py` ติดตั้ง sys.excepthook/
  threading.excepthook/unraisablehook แบบเดียวกับ app.py แปลง hard-abort ให้
  กลายเป็น traceback ที่อ่านได้ ส่งตรง stderr จริง (bypass capsys) สะสม fail ที่
  session end แทนกลบเงียบ + generic QTimer leak tracker (audit พบ Orchestrator
  arm timer จริง 3 ตัวไม่ใช่ 1 ตามที่ issue ระบุตอนแรก — `_idle_watchdog`/
  `_resource_timer`/`_hot_md_timer` รั่วอยู่ ~15 ไฟล์) track ทุก QTimer ที่ถูก
  สร้าง stop ตัวที่ยัง active หลังเทสจบ report แบบ non-fatal ผ่าน
  `pytest_terminal_summary` (2) `Orchestrator.shutdown_timers()` เป็น
  stop-everything call ตัวเดียว (test-only — Orchestrator สร้างครั้งเดียวต่อ
  process ไม่เคยถูกแทนที่ระหว่างรัน ส่วน teardown จริงจบด้วย process exit เสมอ
  ไม่ใช่ hook ที่ตกหล่นในโปรดักชัน) สลับ 66 ไฟล์เทสจาก ad-hoc partial stop มา
  เรียกตัวเดียว ปิด leak เดียวกันใน `CliServer._reaper`/`ProjectNav._pending_timer`/
  `ProjectTab._tab_status_timer`/`LeadNotifier._timer` ผ่าน shared fixture helper
  `tests/_qt_timer_leak_guard.py`
  + verify: full suite exit 0 ไม่มี native abort (ก่อนแก้ตาย exit 139 ที่ ~35%)
  + ค้างเป็น follow-up: #345
  + tests: `tests/conftest.py` (excepthook guard + leak tracker),
  `tests/test_provider_toggle_orchestrator.py`,
  `src/agent_takkub/orchestrator.py::shutdown_timers()`,
  `tests/_qt_timer_leak_guard.py` (+ 68 ไฟล์เทสสลับมาเรียก `shutdown_timers()`)

- **agy/Antigravity ค้างที่ banner "Verifying your account" แล้ว cockpit อ่านผิดว่า
  ready → blind-paste ใบงานทิ้ง หายเงียบ** (#346) — ตอนเปิด issue เข้าใจผิดว่า root
  cause เป็น `is_at_trust_prompt` (สืบแล้วคืน False ตลอด ไม่เกี่ยว) ตัวจริงคือ
  `is_at_ready_prompt()` คืน True ผิด มาจาก `ReadyRule("please try again shortly",
  True)` ใน `gemini_spec` ที่ใส่ไว้เมื่อ 2026-07-25 บนสมมติฐานว่าวลีนี้แปลว่า
  account check ล้มแล้วตกกลับมาที่ composer ปกติ — หลักฐานสด 2026-08-22 พิสูจน์ว่า
  ผิด: CLI แสดงวลีเดียวกันได้ทั้งที่ค้างสนิทไม่รับ input เลย ผลคือ delivery loop
  เห็นว่า ready แล้ว blind-paste ใบงานลงไปในตัว banner ใบงานหายเงียบ แล้วรายงานเป็น
  `delivery-uncertain` ให้ Lead ไปเดาเอง ผลกระทบจริง: พา user ไปไล่แก้ผิดคลาส (คิดว่า
  เป็นบั๊ก paste timing แทนที่จะเป็น false-ready classification) → แก้: ลบ ReadyRule +
  bypass ที่ผิดออกจาก `provider_spec.py` และ `pty_session.py::_classify_ready`
  (พร้อม self-test case ที่เคย expect ผิดด้วย) เพิ่ม tier ใหม่
  `account_pending_markers` แยกจาก `auth_transient_markers` เพราะ "sign in ใหม่"
  กับ "รอ Google verify account" ต้องบอก user คนละแบบ (อันแรกแก้ได้เดี๋ยวนี้ อันหลัง
  ทำได้แค่รอหรือสลับ provider) เพิ่ม state ใหม่ `blocked:provider-account` พร้อม
  auto-recover (close + respawn + degrade เป็น claude) และไม่ยิง auto-answer Enter
  ใส่ state นี้เลยเพราะเป็น banner ไม่ใช่ prompt + ตรวจ multi-provider ครบ:
  claude/codex/opencode/cursor ไม่มี marker ทำนองนี้, kimi's "send /login to login"
  เป็น login failure จริงคนละเคสจึงไม่ย้าย, ปล่อย tuple ว่างไว้จนกว่าจะเห็นจอจริงของ
  provider นั้นไม่เดาจาก docs
  + audit doc: `docs/audit/2026-08-22-346-agy-account-pending-misclassified-as-ready.md`
  + tests: `tests/test_delivery_account_pending.py` (ใหม่),
  `tests/test_pty_ready_prompt.py` (ใหม่) + แก้ของเดิม 4 ไฟล์

## [v1.0.84] - 2026-08-21

### Changed (เปลี่ยน)

- **Core V2 เปิดเป็นค่าเริ่มต้นแล้วทั้ง 5 ตัว** (#309 — ขั้นสุดท้ายก่อน 2.0.0) —
  `TAKKUB_V2_ROUTER` / `_CONVERSATION` / `_CONTEXT` / `_BRAIN` / `_SCHEDULER` เคยปิดหมดตลอด
  Phase 1–9 แล้วเปิดใช้จริงทั้ง 5 ตัวบน cockpit prod เต็มวันทำงาน ซึ่งเป็นสิ่งที่ทำให้เจอ
  #332–#337 · แก้ครบแล้วใน 1.0.83 → "V2 เปิด" กลายเป็นตัวโปรแกรมจริง ส่วน `TAKKUB_V2_*=0`
  กลายเป็นทางออกฉุกเฉินแทน (plan §0 rule 3 "ปิด flag = พฤติกรรมเดิมเป๊ะ" ยังใช้ได้เหมือนเดิม
  แค่กลับด้านกัน)

  **เครื่องที่เคยตั้งค่าไว้แล้วไม่ถูกทับ** — `core_v2_settings.load()` วางค่าที่บันทึกไว้ทับ
  default เสมอ ดังนั้น `false` ที่อยู่ในไฟล์คือการตัดสินใจของผู้ใช้ ไม่ใช่ช่องว่าง มีแต่เครื่องที่
  ยังไม่มีไฟล์ (หรือ key ที่ไม่เคยมี) เท่านั้นที่รับค่าใหม่ · เทสใหม่ 2 ตัว pin ทั้งสองทาง

  เทสที่เคยพึ่ง "default = ปิด" ถูกแก้ให้**บอกเจตนาตรงๆ** (`setenv(..., "0")` แทน `delenv`)
  19 ตัวใน 10 ไฟล์ — เพราะหลังจากนี้ "ไม่ได้ตั้ง env" ไม่ได้แปลว่าปิดอีกต่อไป


## [v1.0.83] - 2026-08-21

### Fixed (แก้)

- **`takkub send` ตามหลัง `assign` ทิ้งใบงานที่ยังไม่ยืนยันว่าถึงมือ แล้วรายงานว่า "ปลอดภัย"** (#336) —
  `#295` แยก "ยกเลิกได้/ไม่ได้" ไว้ถูกแล้ว แต่ตารางสถานะไม่ครบ: `_UNDELIVERED_STATES` มีแค่
  `QUEUED`/`WAITING_RESOURCE` ทำให้ `UNCERTAIN` ถูกนับเป็น "ถึงมือแล้ว" ทั้งที่มันแปลตรงตัวว่า
  **ไม่รู้ว่าถึงหรือไม่ถึง** (สัญญาณ "ready + ช่องพิมพ์ว่าง" แยกไม่ออกว่า submit ไปแล้วหรือค้างอยู่
  ในช่อง — ความกำกวมตัวเดียวกับที่ทำให้ auto-repaste ถูกปิดไว้ตั้งแต่ #134/#328) · ของจริง: gemini
  UNCERTAIN 15:48:33 → โดน supersede 15:49:14 → transcript ไม่มีใบงานเลย ขณะที่ `takkub status`
  ยังบอก `working` ต่ออีก 4 นาที → เพิ่ม `_UNCONFIRMED_STATES` (สถานะกำกวมต้องตอบ "ไม่" เมื่อคำถามคือ
  "ทิ้งได้ไหม") + แยกข้อความเป็น `⚠️ [delivery-pending]` (ยังไม่ถึงมือ เดี๋ยวส่งให้เอง) กับ
  `🚨 [delivery-unconfirmed]` (ไม่ยืนยัน จะไม่ paste ซ้ำให้ ต้องเช็ค transcript แล้ว assign ใหม่)

- **Context Builder ตัด record project-scoped ของ role อื่นทิ้งทั้งหมด** (#335) — filter เขียนว่า
  `agent_id in (None, role)` พร้อม comment ว่า "PROJECT-scoped มี agent_id=None" ซึ่งไม่จริง:
  `digest_facts_source.from_digest_facts` stamp role ลงไปด้วย ผลคือ record `COCKPIT_MEASURED`
  (trust สูงสุดใน store) ของทุก role อื่นหายหมด — วัดจริงบน store 34 records: `recall 7 → filter 2`
  frontend ไม่มีทางเห็นสิ่งที่ qa เพิ่ง verify ให้ · แก้เป็นกรองด้วย **scope** (จำกัดเฉพาะ
  `Scope.AGENT` ซึ่งเป็นเจตนาเดิม) + เทียบ base role เพื่อให้ shard pane (`frontend#3`) อ่าน memory
  ของ role ตัวเองได้

- **`backpressure` rung QUEUE ทริกที่ backlog=2 ทุกเครื่อง** (#334) — `resource_governor` ไม่เคยส่ง
  `active_capacity_hint` ให้ `BackpressureSignal` เลย จึงตกไปใช้ default `1` ทำให้
  `backlog_threshold = 1 x 2.0 = 2` คือพอ overload latch ติด + มีงานรอ 2 ชิ้น ก็กระโดดข้าม
  `PAUSE_BACKGROUND` ไป rung แรงสุด (หยุดรับงาน NORMAL ทั้งหมด) ไม่ว่าเครื่องจะรัน 1 หรือ 10 pane ·
  ส่ง `max(1, len(self._tokens))` = งานที่ถือ token อยู่จริง (ตัวเดียวกับที่ `_active_counts()`
  รายงานเป็น `agents_global`)

- **`recall()` ไม่มี relevance floor — assign ที่ไม่เกี่ยวก็โดน inject memory ทุกครั้ง** (#333) —
  BM25 บน corpus ระดับไม่กี่สิบ document ใช้เป็นสัญญาณเดี่ยวไม่ได้: idf ทำให้ token ที่บังเอิญหายาก
  ดูมีความหมาย (วัดจริง "add pagination to the users table API endpoint" ได้ 4.53 จาก record เรื่อง
  git conflict ที่ overlap กับ query แค่คำว่า "the") ซ้ำร้าย normalisation เดิม `bm25 / max(bm25)`
  ดัน hit ที่ดีที่สุดเป็น 1.0 เสมอไม่ว่าจะอ่อนแค่ไหน และ signal ที่ไม่เกี่ยวกับ query
  (`scope+recency+confidence+trust` = 1.4) สูงกว่า `_W_BM25` เต็มสเกล = ของใหม่+trust สูงชนะของที่ตรง
  query เสมอ → เปลี่ยนเป็น `coverage x saturating(bm25)` + floor ที่ coverage 0.2 · ข้อจำกัดที่ยัง
  เหลือเขียนไว้ใน docstring: query ไทยสั้นที่มีแต่คำเชื่อมยังผ่าน floor ได้จาก trigram (ต้องใช้ word
  segmentation ถึงจะแก้)

- **1 `done()` เขียน memory 2 record เนื้อเดียวกัน → inject ซ้ำ กิน budget ครึ่งหนึ่ง** (#332) —
  `facade.on_pane_done` submit ทั้ง headline ของ agent (`scope=AGENT`) และ digest ที่ฝัง headline
  เดียวกันไว้ท้าย git facts (`scope=PROJECT`) และ dedup ของ `pipeline` จับไม่ได้ **โดยดีไซน์** เพราะ
  เทียบเฉพาะใน bucket `(kind, scope, project_id, agent_id)` เดียวกัน · แก้ที่ฝั่งอ่าน (ได้ผลกับ
  record ที่อยู่บนดิสก์แล้วด้วย) ด้วย token containment ≥ 0.7 เก็บตัวที่ข้อมูลมากกว่า — เกณฑ์มาจาก
  การวัด: คู่ note/digest ของ done เดียวกัน = 0.73–1.00, คู่ที่เป็นคนละ event จริง = 0.61

- **console เด้งเป็นพักๆ บน Windows 11 ทั้งที่ sweeper ทำงานอยู่** (#337) — sweeper พังสองชั้น:
  (1) `snapshot_console_hwnds()` แมตช์ชื่อคลาสเดียว `ConsoleWindowClass` ซึ่งเป็นของยุค conhost —
  บน Win11 default terminal คือ Windows Terminal ที่ Windows **COM-activate** ขึ้นมา host console
  ใหม่ โผล่เป็น `CASCADIA_HOSTING_WINDOW_CLASS` + `PseudoConsoleWindow` จึงไม่เคยเข้า snapshot เลย
  (2) `hide_own_console_windows()` พิสูจน์เจ้าของด้วยการเดิน parent chain หา cockpit แต่ COM
  activation ทำให้ parent เป็น `svchost.exe` → `services.exe` ไม่มีทางย้อนกลับมา · แก้: ขยายเป็น 3
  คลาส (spawn-time path พิสูจน์เจ้าของด้วย "ใหม่กว่า snapshot ก่อน spawn" ไม่พึ่ง parentage),
  กัน periodic sweeper ไม่ให้แตะ `CASCADIA_*` เด็ดขาด (นั่นคือ UI ของ Terminal ที่ user เปิดเอง) และ
  ลด `_CONSOLE_SWEEP_MS` 2000 → 250 เพราะ sweeper ซ่อน**ทีหลัง** ค่า interval จึง**คือ**ระยะแวบที่
  ผู้ใช้เห็น (วัดต้นทุนจริง 0.53 ms/sweep = 0.2% ของ 1 core)


## [v1.0.82] - 2026-08-21

### Fixed (แก้)

- **CI windows ตายเงียบเพราะ console sweeper ที่เพิ่งเพิ่มใน 1.0.81** — timer กวาดหน้าต่าง console
  ถูกสร้างเป็น QTimer ระดับ module **ไม่มี parent** แล้วสตาร์ตตอน spawn PTY พอเทสตัวหนึ่ง spawn
  PTY จริง timer ก็ยิงทุก 2 วิ ข้ามไปทุกเทสที่เหลือ ข้าม QApplication ที่ teardown ไปแล้ว →
  pytest abort ที่ 78% ไม่มี traceback ไม่มี summary (ตายที่
  `tests/test_settings_management_ui_phase4.py` ซึ่งเป็นเหยื่อ ไม่ใช่ต้นเหตุ) · หลักฐานที่ชี้ตัว:
  macOS + ubuntu เขียว มีแต่ windows ที่ตาย และของใหม่ที่รันเฉพาะ `win32` รอบนั้นมีตัวเดียวคือ
  sweeper นี้ → ไม่สตาร์ตเลยเมื่อ QPA เป็น `offscreen` (conftest ตั้งไว้ทุกเทส — headless ไม่มี
  หน้าต่าง OS ให้ซ่อนอยู่แล้ว timer จึงมีแต่โทษ) + `QTimer(app)` ผูกเจ้าของกับ application ให้ตายไป
  พร้อมแอป ไม่เป็น QObject ลอยข้าม teardown + 3 tests
- **release commit timeout 30 วิ สั้นกว่า pre-commit ของ repo นี้** — git commit ในขั้น release
  รัน hook ทั้งชุด (ruff · docs-verify · import-linter 25 contracts · depgraph freshness) ซึ่งเกิน
  30 วิได้ง่ายตอน cache เย็น แล้ว release ก็ abort + rollback พร้อมข้อความ "timed out" เปล่าๆ ที่อ่าน
  เหมือน git ค้างรอ credential ทั้งที่ hook แค่ทำงานตามปกติ (เจอตอน cut 1.0.82 ติดกัน 2 ครั้ง) →
  ขั้น commit ใช้ timeout 600 วิ + 1 test

## [v1.0.81] - 2026-08-21

### Fixed (แก้)

- **`takkub release` bump version ไม่ครบ — v1.0.80 ออกไปพร้อม `__version__` ค้างที่ 1.0.79** —
  เลข version อยู่ 4 ที่ (pyproject.toml · package.json · `agent_takkub.__version__` · CHANGELOG)
  และ `tests/test_version_sync.py` บังคับให้ตรงกันทั้งหมด แต่ `release()` เขียนแค่ 2 ที่ ที่ผ่านมา
  รอดมาได้เพราะคนที่ cut release แก้อีก 2 ไฟล์ด้วยมือก่อนรันคำสั่ง พอปล่อยด้วยคำสั่งล้วนๆ ก็ได้ tag
  ที่ version ไม่ตรงกันและ CI แดง → `release()` เขียน+stage ครบทั้ง 4 ไฟล์ และ rollback ครบทั้ง 4
  เมื่อล้มกลางทาง (v1.0.80 ที่ตกค้างถูกซิงก์ให้ตรงในคอมมิตนี้ — tag ที่ push ไปแล้วไม่แตะ) + 5 tests

- **RuntimeError จาก token-meter เมื่อปิด pane ระหว่างอ่าน** (#327) — worker thread ชื่อ
  `token-meter` emit `_tokenMeterReady` ใส่ `AgentPane` ที่ C++ object ถูกลบไปแล้ว ("wrapped C/C++
  object of type AgentPane has been deleted") — เป็น thread ธรรมดา ไม่ใช่ Qt thread exception เลย
  หลุดเป็น unhandled จนถึงตัว auto-capture → ครอบ emit ด้วย `try/except RuntimeError` ใน
  `_emit_token_meter()` (เช็ค "ถูกลบยัง" ก่อน emit ชนะ race ไม่ได้ — pane ตายได้ทุกจังหวะรวมถึง
  ระหว่างเช็คกับ emit) exception ชนิดอื่นยัง propagate ตามเดิม + 4 tests
- **auto-issue เปิดบั๊กจากเรื่องปกติ — `task_delivery_failed` เหมารวมของที่ไม่ใช่ความผิดพลาด** (#331) —
  state FAILED มาจาก 3 ทางที่ไม่เหมือนกันเลย: ใบงานไปไม่ถึง pane (พังจริง), ปิด pane ทั้งที่ยังมี
  delivery ค้าง (ปกติ), และ teammate รายงาน `takkub done --failed` (ปกติ — delivery สำเร็จด้วยซ้ำ)
  ทั้งสามนับรวมเป็นตัวเลขเดียว #331 จึงถูกเปิดจาก done --failed ธรรมดา 4 ใบ → `mark_failed(reason=…)`
  ทุก call site, auto-issue นับเฉพาะ reason ที่พังจริง, และ reason โผล่ในตัวอย่างใน issue body
  (เดิมบอกแค่ "×4" อ่านแล้วทำอะไรต่อไม่ได้) + 6 tests
- **`takkub qa-gate` ใช้กับโปรเจคที่ไม่ใช่ Python ไม่ได้** (#329) — root CLAUDE.md บังคับว่า qa-gate
  คือ entrypoint เดียวและห้ามพิมพ์ pytest ดิบ แต่ gate รู้จักแค่ pytest/ruff/lint-imports พอเรียกใน
  monorepo Node มันตายที่ `No module named pytest` แล้ว `--targeted` ที่ชี้ไป path ของโปรเจคนั้นก็
  หายเงียบ → กฎกลางบังคับเครื่องมือที่ใช้ไม่ได้ แล้วความผิดไปตกที่ specialist → `detect_project_kind()`
  แยกชนิดโปรเจคก่อน: Node → delegate ไป `verify.detect_stack` (test script / `tsc --noEmit` /
  eslint) พร้อม fail-fast เหมือนเดิม · ไม่รู้จัก → refuse พร้อมบอกว่าหา marker อะไรไม่เจอ ·
  `--targeted` บน Node ขึ้นเป็น step ที่บอกตรงๆ ว่า path เหล่านั้นไม่ได้ narrow อะไร ·
  แก้ถ้อยคำใน CLAUDE.md ให้กฎ "ห้ามพิมพ์ pytest ดิบ" ผูกกับ repo นี้เท่านั้น + 10 tests
- **gemini pane ค้าง folder-trust ไม่หลุด — auto-answer กด Enter ครั้งเดียวแล้วเลิกเฝ้า** (#330,
  regression ของ #186) — `_auto_trust` เจอ modal → `write("\r")` → `return` จบการ poll ทันที ถ้า
  Enter นั้นตกกลาง render แล้วถูกกลืน (การกลืนแบบเดียวกับที่ทำให้ paste ใบงานไม่น่าเชื่อถือ) ก็ไม่มีใคร
  เฝ้าต่ออีกเลย pane ค้างยาว — ตรงกับที่รายงาน: fan-out 3 pane ผ่าน 2 ค้าง 1 → เฝ้าจนเห็น modal
  **หายจริง** เท่านั้นถึงจะถือว่าสำเร็จ, กดซ้ำได้สูงสุด 5 ครั้งห่างกัน 1.5s (cap เพราะ
  `is_at_trust_prompt()` เป็น screen-scrape — TUI อนาคตที่หน้าจอปกติดันแมตช์จะโดนยิง Enter ทุก 500ms
  ไม่รู้จบ) · หมดเวลาแล้วยังติด → แจ้ง Lead ว่า pane นี้ **ยังไม่เคยได้รับใบงาน** (ถอนคำว่า "cockpit
  กำลัง auto-answer อยู่" จาก #186 ที่อ่านแล้วนึกว่าจัดการอยู่) + 7 tests
- **หน้าต่าง PowerShell เปล่าเด้งขึ้นมาเรื่อยๆ ระหว่างใช้งาน** — `pwsh.exe` คือ shell-tool host ของ
  codex บน Windows (#286 จดไว้แล้วว่าเป็น scaffolding) แต่ตัวซ่อนหน้าต่าง console ทำงานเฉพาะ 3.5
  วินาทีรอบ spawn PTY เท่านั้น ส่วน pwsh เกิดทุกครั้งที่ agent สั่ง shell ซึ่งเป็นนาทีที่ 5/10/20 →
  ไม่มีใครกวาด → `hide_own_console_windows()` + timer ระดับ process ตัวเดียว (ไม่ใช่ต่อ pane —
  จะได้ไม่คูณ EnumWindows ตามจำนวน pane) กวาดทุก 2 วิ · **ซ่อนเฉพาะหน้าต่างที่เจ้าของ process เป็น
  ลูกหลานของ cockpit** — กวาดแบบไม่ดูเจ้าของจะไปซ่อน terminal ที่ user เปิดเองด้วย · เดินขึ้นหา
  parent (ไม่ enumerate ลูกทั้งหมด — เครื่องนี้มี 400+ process และนี่รันบน timer) และจำผลต่อ HWND
  ไว้ ไม่ตัดสินซ้ำ + 10 tests

## [v1.0.80] - 2026-08-21

### Fixed (แก้)

- **ปุ่ม `TAKKUB_V2_CONTEXT` ใน Settings กดไม่ได้ ทั้งที่ Context Builder มีจริงมาตั้งแต่ Phase 7c** (#309) —
  แถว context ใน `settings_core_v2._FLAG_ROWS` ยังค้าง `wired=False` จากตอนที่ยังไม่มี core module
  ค่านั้นวิ่งไปเข้า `toggle.setEnabled(wired)` → ปุ่มเทา เปิดจาก UI ไม่ได้เลย ต้องไปแก้
  `core-v2-settings.json` หรือตั้ง env เอง ทั้งที่ `core/brain/context_builder.py` + hook ใน
  `orchestrator._assign_dispatch` merge เข้ามานานแล้ว (คำอธิบายในแถวก็ยังบอกว่า "ยังไม่มี core.context
  module") → แก้เป็น `wired=True` + เขียนคำอธิบายใหม่ · test เดิมที่ assert ว่าปุ่มต้อง disabled
  เปลี่ยนเป็น guard วนทุกตัวใน `FLAG_NAMES` ว่าต้องกดได้หมด กันแถวใหม่หลุดซ้ำ
- **โควต้า gemini โชว์ "ยังไม่อัปเดต" ทั้งที่ช่องทางนั้นไม่มีวันอัปเดตเอง** — `fetch_gemini_usage` อ่าน
  cache ของ**แอป Antigravity** (`~/.antigravity_cockpit/cache/quota_api_v1_plugin/authorized/*.json`)
  ซึ่ง `agy` (CLI ที่ cockpit spawn จริง) ไม่ใช่คนเขียน — บนเครื่อง dev ไฟล์เก่า 5 เดือนทั้งที่ agy
  รันทุกวัน stale ตรงนี้จึงไม่ใช่ "poll ยังไม่ทัน" แต่คือ "ไม่มีอะไรมาอัปเดตจนกว่าจะเปิดแอป" →
  adapter แนบ hint ของตัวเองมากับ snapshot ที่ stale แล้ว `usage_meter` render ให้ (`status == "error"`
  return ก่อนแล้ว hint จึงติดได้เฉพาะกับ stale ที่ยังใช้ข้อมูลได้) + 3 tests
- **boot model-refresh มองไม่เห็น `role-models.json` — บั๊มโมเดลไม่เคยทำงานเลยบนคอนฟิกจริง** (#317) —
  `provider_model_refresh` อ่านแค่ `provider_models` (provider-models.json) ทั้งที่โมเดลที่ทีมวิ่งจริง
  พินอยู่ใน `role_models` (provider store เป็นแค่ fallback ของ role ที่ไม่ได้ override) → รายงาน
  `NO_PIN` ทุกบูต ไม่บั๊มอะไรเลย ขณะที่ role แช่แข็งอยู่กับ pin เดิม → `_pins_for()` รวมทั้งสอง store,
  bump กลับผ่าน setter ตัวเดียวกับที่ Settings ใช้ (effort ของ role ไม่หาย) + 13 tests
- **codex ไม่มี model discovery ทั้งที่ CLI มี cache ของตัวเอง** (#103) — เดิมอยู่ใน
  `NO_MODEL_DISCOVERY_GAPS` เพราะไม่มี models subcommand (จริง) แต่ codex maintain
  `~/.codex/models_cache.json` เอง และ `settings_window` ก็จดไว้อยู่แล้วว่าให้อ่าน `slug` จากไฟล์นี้
  มือๆ → wire เข้าเป็น channel จริง (จับ shape จาก codex 0.149.0, 2026-08-21): honour
  `visibility: "hide"` ไม่ให้ `gpt-reserve`/`codex-auto-review` กลายเป็นเป้า bump · เรียงตาม version
  token ใน slug **ไม่ใช่ `priority`** เพราะ priority = ความเด่นไม่ใช่ความใหม่ (sol/terra/luna = 1/2/3
  ในรุ่นเดียวกัน) เชื่อมันแล้ว pin จะถูกดันถอยหลังได้ · codex คือ provider เดียวที่ทีมนี้พิน id ตายตัวไว้
- **รายชื่อโมเดล gemini ใน Settings ตกรุ่น** — ยืนยันสดด้วย `agy --output-format json models`
  (2026-08-21) ว่า 3.7 ออกแล้ว แต่ `_MODELS_BY_PROVIDER` จบที่ 3.6 → เติม 3.7 ทั้งสาม tier ·
  picker ตัวนี้ไม่มีใคร refresh ให้ (ต่างจาก pin ที่ boot-refresh ดูแล) ต้องรันมือเอง — จดไว้ในคอมเมนต์แล้ว
- **หน้าต่าง Settings ใหญ่เกินจอจนกด "Save & Apply" ไม่ถึง** — dialog เปิดที่ขนาดตายตัว 1320x848
  พร้อมพื้นขั้นต่ำ 900x600 บนจอเล็ก/จอที่ scale ไว้ footer สูง 60px (ที่เดียวที่ปุ่ม Save อยู่) เลยไปอยู่
  ใต้ taskbar และย่อให้ถึงก็ไม่ได้เพราะติดพื้น → clamp ทั้งขนาดเปิดและขนาดต่ำสุดตาม
  `availableGeometry` ของจอที่ dialog จะโผล่จริง (จอใหญ่ได้เท่าเดิมเป๊ะ · ไม่มี QScreen บน
  offscreen/headless → คืนค่าเดิม) · ทุก view ห่อ `QScrollArea` อยู่แล้ว หน้าต่างเล็กลงจึงเสียแค่
  "เห็นได้ทีละเท่าไหร่" · label คำอธิบายในแถว provider/role เปิด `wordWrap` — เดิมความกว้างขั้นต่ำ
  ของมันเท่ากับความยาวข้อความทั้งบรรทัด ทั้ง view เลยย่อไม่ลงและงอก horizontal scrollbar แทนที่จะ
  reflow (เห็นได้แม้บนจอ 1920) + 5 tests
- **`task_delivery` state `UNCERTAIN` เป็นทางตัน — ใบงานหายเงียบ** — `_on_settled` เรียก
  `mark_uncertain()` แล้วจบ ไม่มี escalate ไม่มี reaper ไม่มีแจ้งใคร Lead จึงเชื่อว่า pane ทำงานอยู่
  (`takkub status` ก็โชว์ busy) ทั้งที่ใบงานอาจค้างในช่องพิมพ์หรือหายไปแล้ว — เจอกับ gemini pane
  2 ครั้งในรอบเดียว (gemini เจอบ่อยกว่า claude เพราะ preload งานเข้า spawn ไม่ได้
  `system_prompt_flag is None` เลยวิ่ง paste path ทุกครั้ง ไม่ใช่เพราะ claude มี recovery ดีกว่า) →
  `_warn_lead_delivery_uncertain()` แจ้ง Lead ทันทีที่ settle · เป็น warning ไม่ใช่ FAILED เพราะ
  สัญญาณ "ready + ช่องว่าง" แยกไม่ออกจริงๆ ว่า submit แล้วหรือยังค้าง — ความกำกวมตัวเดียวกับที่
  ทำให้ #134 ปิด repaste อัตโนมัติ cockpit จึงรายงานสิ่งที่เห็นแล้วให้คนตัดสิน + 5 tests
- **MCP warm กลืน error หมด — warm ที่โดนฆ่ากลางคันหน้าตาเหมือนสำเร็จ** — `warm_browser_mcps`/
  `warm_graft_mcp` รันด้วย timeout 30s + `except Exception: pass` ล้วน มองจาก cockpit ไม่มีทางรู้ว่า
  npx cache ร้อนหรือยัง (mac ของ user ค้างที่ "Starting MCP servers: graft" ซ้ำๆ) → รวมเป็น
  `_warm_mcp_process()` ตัวเดียว: cap 180s (ต้องพอให้โหลด+แตก tarball รอบแรกจบ ไม่ใช่แค่ให้ server
  บูต) + log แยก timeout/error/สำเร็จ · ยังไม่ raise เหมือนเดิม — warm พังคือ "ครั้งแรกช้า"
  ไม่ใช่ "cockpit พัง" + 5 tests

## [1.0.79] - 2026-08-20

### Fixed (แก้)

- **boot-update ยิง `npm install -g` ขนานกันจน install ชนกันเอง** (#326) — อาการบน macOS ของ user
  จริง: claude ขึ้น "updated to v2.1.237" แต่ binary เป็น placeholder, codex กับ opencode ตาย
  พร้อมกันด้วย npm EEXIST (npm debug log ห่างกัน 1 ms) → root cause: `boot_update_window.start()`
  ยิง 1 QThreadPool worker ต่อ 1 provider ขนานกันหมด แต่ npm **ไม่มี cross-process lock** สำหรับ
  global prefix — สาม `npm install -g` ชน bin-linking กันเอง (EEXIST ที่ `<prefix>/bin/<name>`)
  และตัด postinstall กลางทางจน native binary ของ claude ไม่ถูก copy ออกจาก optional dep ทั้งที่
  npm ยัง exit 0 (= อาการ #313 ซ้ำ) → แก้: `provider_update._NPM_LOCK` mutex ระดับ process ครอบ
  ทุก npm run ทั้ง `_update_generic` และ `_update_claude` (`npm view` ที่ read-only ไม่ถือ lock ·
  uv ยังขนานได้เหมือนเดิม) รอเกิน 180s รายงานตรงๆ แทนค้าง
  + 3 tests (`test_provider_update.py::TestNpmSerialisation` — ปิด mutex แล้วเทสแดงจริง)
- **hint ซ่อม claude บอก platform ผิดบนทุก OS ที่ไม่ใช่ Windows** (#326) — ข้อความตอน binary ไม่ผ่าน
  header check hardcode `@anthropic-ai/claude-code-win32-x64` ส่งคนใช้ mac/linux ไปลง binary ของ
  Windows → แก้: `provider_update._node_optional_dep_tag()` map `sys.platform` + `platform.machine()`
  ตาม naming ของ npm optional dep (`darwin-arm64` / `darwin-x64` / `linux-*` / `win32-x64`)
  + 5 tests
- **ข้อความ error ของ npm บน splash อ่านไม่รู้เรื่อง** (#326) — `splitlines()[-2:]` ได้แต่ boilerplate
  ท้าย log ของ npm ("A complete log of this run can be found in: …") สาเหตุจริงถูกตัดทิ้งทุกครั้ง →
  แก้: `_error_excerpt()` anchor ที่ `npm error code <CODE>` ซึ่ง npm พิมพ์**ก่อน** (updater อื่นที่
  สาเหตุอยู่บรรทัดท้ายจริงๆ ยังใช้ tail เหมือนเดิม)
  + 4 tests

## [1.0.78] - 2026-08-20

### Added (เพิ่ม)

- **Boot-update + splash** — ปิด self-update ของทุก provider ระหว่าง pane ทำงาน (claude
  `DISABLE_AUTOUPDATER` · gemini/kimi env ตามเอกสาร · opencode `autoupdate:false` ใน config ·
  codex/cursor ไม่มี knob → gap #103) แล้วย้ายการ update ไปรัน**ครั้งเดียวตอนเปิด cockpit** ผ่าน
  splash window (painted vector icons, layout-driven height, fade, aggregate progress) — เปิด
  MainWindow หลังทุก provider done/fail/timeout ครบเท่านั้น · verify binary ด้วย pre-flight check
  ก่อน mark ✓ (กัน placeholder 500B จาก postinstall ล้ม) · `TAKKUB_BOOT_UPDATE=0` ข้ามได้,
  `TAKKUB_BOOT_UPDATE_TIMEOUT_S` ปรับ timeout · model catalog refresh ในเฟสเดียวกัน: gemini
  bump เป็นรุ่นล่าสุดจริงผ่าน `agy --output-format json models` + text fallback (#317), provider
  อื่น gap พร้อมเหตุผล (#103)
- **`takkub qa-gate`** (#325) — entrypoint เทสเดียวทั้งทีม: venv-check → full pytest → `ruff check
  src/ tests/` → lint-imports, exit code จับตรงไม่ผ่าน pipe, ตารางสรุป + report ลง `docs/qa/`,
  `--targeted` (tier กลางทาง) + `--v2-flags` (ตรวจ V2 ladder) — CI/qa pane/มือ user เรียกตัวเดียวกัน
  พร้อม regression guard ห้าม inject `PYTHONPATH=src` ตลอดไป
- **`takkub assign --effort low|medium|high`** (#323) — per-assign effort override ครบ 3 provider
  ที่มี knob จริง (claude `--effort` · codex `model_reasoning_effort` · gemini `--effort`) +
  routing guidance ใน role-and-workflow
- **Claude pane pin model ผ่าน `ANTHROPIC_DEFAULT_MODEL`** (#318) — role/provider pin ไม่ทับ
  `/model` ที่ user เลือกอีกต่อไป (`--model` เหลือเฉพาะ override ที่เจตนา) + **Concise output
  style pilot** กับ role qa (`TAKKUB_CONCISE_ROLES` ขยาย/ปิดได้, Lead ไม่โดนเสมอ) — token diet wave 4
- **`CLAUDE_CODE_PROJECT_DIR_NAME`** (#321) — transcript dir ต่อ project เป็นชื่อ deterministic
  (`takkub-project-<ns>`) แก้ปัญหา encode/decode path lossy ที่ต้นตอ · resolver ทุกชั้น fallback
  อ่าน layout เก่า session เดิมไม่หาย · gate ที่ claude ≥2.1.234
- **Pane รอ limit reset เป็น state จริง** (#322) — `LIMIT_WAIT` first-class ใน core scheduler ·
  wake path re-check banner ก่อน inject (claude 2.1.234+ auto-continue เองได้ — ไม่ paste ทับ
  live generation) · usage meter บอก "pane จะทำงานต่อเอง"
- **`pane_guard` กติกา `git_lead_only`** (#314) — commit/push/rebase/merge/checkout เป็น hard-block
  ระดับ PreToolUse สำหรับ specialist (ยกเว้นเดียว: `git commit` ใน worktree isolation ตาม #81) +
  custom-role template มี version-control ban แล้ว
- **Remote/มือถือตอบ AskUserQuestion ได้จริง** — answer-picker endpoint เขียน digit key ตรงเข้า
  PTY + fresh-state guard (409 เมื่อ desktop ตอบไปแล้ว) + notify ส่งครบทุกคำถาม (เดิมส่งแค่ข้อแรก)
  · multiSelect/non-claude fallback ตอบบน desktop เหมือนเดิม (#103)

### Fixed (แก้)

- **Spawn ชน binary เสียแล้ว freeze ทั้ง cockpit เป็นชั่วโมง** (#313) — พิสูจน์แล้วว่า
  `winpty.PtyProcess.spawn()` ไม่ปล่อย GIL ระหว่าง block: `spawn_pty()` ตรวจ header PE/ELF/Mach-O
  ก่อนเรียก native เสมอ → `SpawnTargetCorrupt` retry ผ่าน deferred queue (backoff ~4.5s) ·
  HARD-stall dead-man switch ด้วย `faulthandler.dump_traceback_later` (C-thread, ยิงได้แม้ GIL
  ถูกยึด — boot.log ไม่เงียบอีก)
- **ป้าย "unverified origin" เด้งแทบทุก done** (#315) — เทียบ mint timestamp ของ token แทนการเทียบ
  token ดิบ: respawn หลัง queue = ปกติ, warn เฉพาะ phantom/replay จริง
- **`pty-teardown` thread ตายเงียบตอนปิดโปรแกรม** (#316) — guard `RuntimeError` รอบ
  `quit()/wait()` เมื่อ Qt ลบ `_WriterThread/_ReaderThread` ไปก่อน
- **codex 0.148 `archive` ทำ session หายจาก mirror/resume** (#319) — resolver ทุกชั้น fallback ไป
  `archived_sessions/` เฉพาะ exact-id lookup + fixture 0.148 กัน drift · `/export` ไม่มี headless
  surface → ไม่ adopt (gap #103)
- **`takkub assign --effort` ใช้ได้กับ gemini/agy จริงแล้ว** (#323 follow-up) — เดิม #125 ปิด `--effort`
  ไว้เพราะ agy 1.1.6 เจอ `--model`/`--effort` ชนกันแล้ว swap model เงียบ ตอนนี้ agy 1.1.10+ fix ต้นทาง
  แล้ว (ค่าคู่ที่ชนกัน hard-error ชัดแทนที่จะ swap เงียบ, verify สดกับ 1.1.15) → `gemini_spec.effort_flag`
  กลับมาเป็น `--effort` (low/medium/high, ตรง `agy --help`) ผ่าน path เดิมที่ claude/codex ใช้อยู่แล้ว
  ดู `docs/reviews/2026-08-20-323-agy-effort-restored.md`

### Docs

- **Spike SendMessage/ListAgents** (#320) — สรุป no-go สำหรับ topology ปัจจุบัน (SendMessage address
  ได้เฉพาะ agent ที่ session ตัวเอง dispatch) + design sketch เก็บเป็น input ของ conversation V2
- Audit docs ครบทุกงานวันนี้ใน `docs/audit/2026-08-20-*` + issue #146 ปิดหลัง repro ไม่ติด 3 shards

## [1.0.77] - 2026-08-19

### Added (เพิ่ม)

- **Remote/มือถือเห็นประวัติ pane ที่เป็น Cursor** — `cursor_helper.py` อ่าน transcript ของ Cursor
  (`~/.cursor/projects/<encoded-cwd>/agent-transcripts/`) + ลง scanner ใน remote/notify (#310, than-aa)
- **`takkub mcp-fallback request`** — shard (qa#N) ที่ Playwright MCP ต่อไม่ติดจริง ขอสิทธิ์ใช้ `mb`
  แบบ single-holder time-boxed (กันชน CDP 9222 #92) แทนทางตัน · `takkub doctor --pane <role>` โชว์
  MCP handshake ของ spawn ล่าสุด · event `mcp_handshake_argv` ทุก spawn · qa.md มีขั้นตอน (#304, #146)
- **Lead รู้ทันทีเมื่อ pane ชน quota/usage limit** — detector ต่อ provider (gemini "Individual quota
  reached … Resets in XhYm" field-verified · codex provisional · claude เดิม) → state `stalled:quota`
  ใน `takkub status/list` + `[system]` notice ถึง Lead + โชว์ model ปัจจุบัน (gemini Pro→Flash) (#301)
- **stuck-tool watchdog** — pane ค้างใน shell tool (`Running command...`) เกิน 3 นาทีโดยไม่มี output
  จริง → `stalled:tool` + notice ถึง Lead · auto-Esc 1 ครั้งเฉพาะ provider ที่ยืนยันอาการ (gemini)
  · `takkub status` tail โชว์บรรทัด tool แทน input box ว่าง · heartbeat ไม่นับ elapsed counter เป็น progress (#308)
- **task ที่ติด resource gate แก้/ยกเลิก/ต่อท้ายได้** — ใบงานเขียนลง `runtime/tasks/` ตั้งแต่ queue
  (status=queued) · `takkub task cancel` ยกเลิกใบที่ยังติด gate · `takkub send` ถึง role ที่ยังไม่ spawn
  = queue ไว้ส่งตอน spawn · `takkub status` บอกว่าใครถือ slot อยู่โปรเจกต์ไหน + จำนวนคิว (#303)

### Fixed (แก้)

- **main thread ค้าง 1–7 s เมื่อมีหลาย pane** — graft chip snapshot (resolve/stat ทุก project) ย้ายไป
  worker + cache · pyte `display_lines()` memo ต่อ output generation (orchestrator timers เรียก 3–4
  predicate ต่อ tick ไม่ render ซ้ำ) (#312)
- **overload latch ค้างถาวร** ในช่วง RAM 20–25% → auto-release หลังอยู่ใน dead-band 120 s (ตั้งได้
  `overload_deadband_timeout_s`) · status header บอกเหตุผลจริง "machine overloaded (CPU x% · RAM free y%)"
  แทน "waiting for browser slot" (#305)
- **ชื่อ project/role ภาษาไทย/reserved/ยาว** — `path_safe.safe_segment()` กลาง (hash suffix กันชน,
  กัน CON/NUL, cap 64) ใช้ใน role_memory · task_ledger · lead_context; ชื่อ ascii เดิมไม่เปลี่ยน (#294)
- opencode/codex ready detection เร็วขึ้น · ชื่อ app บน macOS menu bar = agent-takkub · gemini usage
  meter ไม่ขึ้น 100% ปลอมจาก cache เก่า (#310, than-aa)


## [1.0.76] - 2026-08-19

### Added (เพิ่ม) — Core V2 ชั้นล่างใหม่ ปิดด้วย feature flag ทั้งหมด (epic #309, PR #311)

**เวอร์ชันนี้ไม่เปลี่ยนพฤติกรรมที่ผู้ใช้เห็น** — โค้ด Core V2 ทั้งหมดติดมาแต่ flag ปิด
(`TAKKUB_V2_ROUTER / CONVERSATION / CONTEXT / BRAIN / SCHEDULER` = off) พิสูจน์ด้วย suite
เดิม 7,134 tests เขียวโดยไม่แก้ expected + e2e บน cockpit จริง 5 รอบ · ทุก hook fail-open
และรันใน thread แยก

สิ่งที่เพิ่มเข้ามา (package ใหม่ `src/agent_takkub/core/` 13 sub-package ~8,000 บรรทัด):

- **models / contracts / storage** — domain model แบบ frozen dataclass, contract เป็น Protocol,
  jsonl store append-only · import-linter 25 → 28 contracts บังคับว่า core ห้ามดึง Qt/orchestrator
- **Secret Manager** — อ่าน credential ทุก provider ผ่าน interface เดียว (file · macOS Keychain ·
  Windows Credential Manager) + `redact()` กลาง · `takkub doctor` บอก secret backend ต่อ provider
- **Provider Adapter + Account + Router** (flag `router`) — หลาย account ต่อ provider, selector
  5 แบบ, ชน limit แล้ว pane ใหม่สลับ account แทนจอดรอ
- **Version / Compatibility / Migration engine** — `version.json`, compat matrix + live-store probe
  (บทเรียน codex 0.147), `takkub migrate inspect|plan|dry-run|apply|validate|rollback`
  copy-never-move · `takkub doctor --core-version --storage-layout`
- **Capability Hub** — คลัง skill ย้ายจาก `.claude/skills` → `capabilities/skills/` (เป็นกลางทุก
  provider) และสร้าง `.claude/skills` เป็น junction/symlink ตอน spawn ให้ claude ยัง discover ได้
- **Conversation V2 + Checkpoint** (flag `conversation`) — บทสนทนาทุก pane เก็บ jsonl ของเรา +
  summary structured (decisions/lessons จาก `DECISION:`/`LESSON:` ใน done note) + checkpoint
  พร้อม provider-binding · ข้อความผ่าน redact ก่อนลงดิสก์
- **Second Brain + Context Builder** (flag `brain` / `context`) — ความจำ 5 ระดับ trust, reflection
  จาก done note, แนบบล็อก `## Context (Takkub brain)` ให้ task ตอน assign (งบ 12% ของ context
  window, timeout 300 ms)
- **Scheduler extend + Storage V2 layout** (flag `scheduler`) — slot policy ต่อ provider/account/
  project + backpressure · โครง `~/.agent-takkub` ใหม่ (config/providers/accounts/capabilities/
  agents/projects/<id>/brain/state/runtime/cache/secrets/system) ผ่าน migration ladder 7 ขั้น —
  **ยังไม่ apply** (รอ 2.0.0)
- **Settings → หน้า "Core V2"** — เปิด/ปิด flag ทั้ง 5 จากหน้าจอ (persist ที่
  `~/.takkub/core-v2-settings.json`, env ชนะ) + ตั้ง scheduler policy + ดู migration report

### Fixed (แก้)

- `core_v2_settings.load()` cache ด้วย (mtime, size) — flag check บน Qt main thread ไม่อ่านไฟล์ทุกครั้ง
  (0.62 → 0.20 ms median, worst 78 → 7 ms) ตามรีวิว PR #311
- `tests/conftest.py` isolate `core-v2-settings.json` ของเครื่อง dev ออกจาก flag-off tests

### Notes (หมายเหตุ)

- gap ที่ประกาศ (ไม่กระทบเพราะ flag ปิด): claude argv builder ยังอยู่ใน spawn_engine ·
  kimi/cursor ingest/secret · PermissionEngine ยังไม่ rewire cmd_guard · context_window default 200k ·
  native resume ไม่ต่อ spawn · storage apply รอ 2.0.0
- แผนเปิด flag ทีละตัวในเวอร์ชันถัดไป: router → conversation → brain+context → scheduler →
  2.0.0 `takkub migrate apply` · เอกสาร: `docs/v2/` (audit · matrix · plan · phase reports ·
  critic review · pr311-review)


## [1.0.75] - 2026-08-19

### Fixed (แก้)

**Remote บนมือถือไม่เห็นคำตอบของ Lead ที่เป็น opencode**

อาการ: ส่งข้อความจากมือถือถึง Lead ได้ Lead ตอบจริงบนเดสก์ท็อป แต่มือถือขึ้นแค่
ข้อความที่เราส่ง แล้วค้างที่ "OpenCode กำลังทำงาน..." ตลอดไป ไม่มี error สักบรรทัด
คนละสาเหตุกับ codex/agy ที่แก้ไปใน 1.0.74 — เป็นบั๊กเฉพาะทางอ่าน sqlite ของ opencode

- **opencode เขียนคำตอบแบบสตรีมลงแถวเดิม** — มันสร้าง part ชนิด `text` ทันทีที่โมเดล
  เริ่มพูด แล้วค่อยทยอย UPDATE ข้อความลงแถวนั้น วัดจาก store จริง: `step-start` /
  `step-finish` เขียนจบใน 1–2 ms แต่ `text` ใช้ 660–720 ms และ `reasoning` 850–1370 ms
  ส่วน notifier poll ทุก 200 ms จึงมี poll ตกกลางช่วงนั้นเสมอ
- cursor เดิมอ้างอิง `p.time_created` ซึ่ง **ไม่มีวันเปลี่ยน** และถูกเลื่อนข้ามทุกแถวที่
  มองเห็น รวมถึงแถวที่ข้อความยังว่าง พอ query รอบถัดไปกรอง `time_created > cursor`
  แถวนั้นก็หลุดออกไปถาวร → คำตอบหายทั้งก้อน ส่วนวงกลมหมุนที่ `step-start` จุดไว้
  ก็ค้างตลอดไป (ถ้า poll ตกตอนข้อความเขียนได้ครึ่งเดียว จะได้คำตอบที่ถูกตัดกลางคัน)
- แก้โดยใช้ `time.end` ที่ตัว part เองเป็นสัญญาณจบสตรีม (โผล่เมื่อเขียนเสร็จเท่านั้น
  ไม่ต้องเดาด้วยการรอเงียบกี่มิลลิวินาที) · cursor ย้ายไปใช้
  `COALESCE(time_updated, time_created)` และ **ห้ามข้าม part ที่ยังสตรีมอยู่** ·
  จำ part id ที่ยิงไปแล้วไว้ที่ tail เพื่อให้การอ่านซ้ำไม่ยิงซ้ำ
- นี่คือตัวกันแบบเดียวกับที่ฝั่ง JSONL (claude/codex/gemini) มีมาตลอดในชื่อ
  `_Tail.partial` (กันบรรทัดที่เขียนค้าง) — ฝั่ง sqlite ของ opencode ไม่เคยมี
  จึงเป็นเหตุผลที่ provider อื่นไม่โดนบั๊กนี้

**Remote mirror ค้างกับ session เก่าเมื่อ opencode เปิด session ใหม่**

`_OPENCODE_RESOLVE_CACHE` ไม่มีวันหมดอายุ ทั้งที่ key ของมัน (db, cwd, uuid, spawn_ts)
คงที่ตลอดอายุ pane แต่คำตอบ "session ล่าสุดของ cwd นี้" ไม่คงที่ — ถ้า opencode เปิด
session ใหม่โดยที่ pane ไม่ได้ respawn (เช่น `/new` ใน TUI) mirror จะชี้ไป session เก่า
จนกว่าจะปิด cockpit โดยไม่มีสัญญาณอะไรเลย · ใส่ TTL 10 วินาทีให้ผลแบบ "ล่าสุดตอนนี้"
ส่วนผลที่มาจาก session id ที่ระบุมาตรงๆ ไม่หมดอายุ (session ไม่ย้าย directory
การถามซ้ำจึงเป็นงานเปล่า)

### Changed (เปลี่ยน)

- fixture ของเทสต์ opencode เพิ่มคอลัมน์ `time_updated` ให้ตรงกับ schema จริงของ
  `opencode.db` — ของเดิมไม่มีคอลัมน์นี้ ซึ่งเป็นเหตุผลหนึ่งที่บั๊กสตรีมด้านบน
  ไม่มีทางถูกจับได้ด้วยเทสต์ชุดเดิม

### สถานะ Remote mirror ต่อ provider (หลัง 1.0.75)

| provider | history | คำตอบสด | ปุ่ม resume |
|---|---|---|---|
| claude | ✅ | ✅ | ✅ |
| codex | ✅ | ✅ | ✅ |
| gemini (agy) | ✅ | ✅ | ✅ |
| opencode | ✅ | ✅ | ✅ |
| kimi | ❌ | ❌ | ❌ |
| cursor | ❌ | ❌ | ❌ |

kimi/cursor ยังไม่มี adapter เลย (ไม่ใช่ของพัง — ยังไม่เคยทำ) เป็น gap ที่ประกาศไว้
ใน #103 มือถือจะขึ้นเหตุผล `provider_unsupported` แทนจอว่าง · ส่งข้อความเข้าไปยังได้
ปกติทุก provider เพราะทางส่งเป็น PTY เหมือนกันหมด


## [1.0.74] - 2026-08-19

### Fixed (แก้)

**Remote บนมือถือไม่เห็นคำตอบของ Lead — พังทุก provider ยกเว้น claude**

อาการ: พิมพ์จากมือถือ → ข้อความถึง Lead จริง Lead ตอบจริงบนเดสก์ท็อป แต่มือถือ
ขึ้น "ยังไม่เห็นคำตอบใน 30 วิ" แล้วเงียบ ทั้ง history และ resume picker ว่างเปล่า
สองสาเหตุ คนละตัวกัน แต่ตายเงียบเหมือนกัน (ไม่มี error สักบรรทัด CI เขียวตลอด)

- **codex 0.147 เปลี่ยน schema ของ rollout log** — จาก `event_msg.agent_message` /
  `.user_message` เป็น `event_msg.item_completed` ที่ห่อข้อความไว้ใน `item`
  (`AgentMessage`/`UserMessage` + `content[]`) parser เดิมอ่านได้ 0 ข้อความ
  ที่ไม่มีใครจับได้เพราะ `codex exec` (ตัวที่ doctor/probe/test ใช้) **ยังเขียน
  schema เก่าอยู่** บน 0.147 — เทสต์เลยเขียวหมดขณะที่ pane จริง (`codex-tui`)
  เงียบสนิท ตอนนี้อ่านได้ทั้งสอง schema
- **agy (Antigravity CLI) ย้ายที่เก็บ transcript** — จาก
  `~/.gemini/tmp/<x>/chats/session-*.jsonl` ไปเป็น
  `~/.gemini/antigravity-cli/conversations/<id>.db` + `brain/<id>/…/transcript.jsonl`
  พร้อม schema ใหม่ (`USER_INPUT` / `PLANNER_RESPONSE`) resolver เดิมไม่ error
  แต่ไป resolve ไฟล์เก่าอายุ 2 เดือนแทน → มือถือเห็นแชทว่างตลอด รองรับทั้ง
  store ใหม่และเก่าแล้ว · `thinking` ของโมเดลไม่ถูกส่งขึ้นมือถือ (text-only เหมือนเดิม)

**Resume picker บนมือถือโชว์ preview ซ้ำกันทั้งลิสต์**

ทุกใบขึ้นว่า "Start the current task from the one-shot system-prompt block now."
เพราะ preview ใช้บรรทัดแรกของ user ซึ่งเป็นประโยคที่ cockpit เขียนเองตอน spawn
ตอนนี้ใช้ `ai-title` ของ claude (ชื่อเดียวกับที่ picker บนเดสก์ท็อปโชว์ เช่น "โหลๆ")
ถ้าไม่มีจึงค่อยไล่หาบรรทัดที่คนพิมพ์จริง · ตัวกรอง session ของ teammate ถูกแยก
ออกมาอ่านบรรทัดแรกจริงๆ แทนการดูข้อความที่แสดง (ไม่งั้น session ของลูกทีมจะหลุด
กลับเข้า picker ของ Lead)

### Added (เพิ่ม)

**prod เก็บ state ของทุก provider ไว้ใน `~/.agent-takkub` (user directive)**

เดิมมีแค่ claude ที่ถูก isolate (`CLAUDE_CONFIG_DIR`) — codex/opencode ยังเขียนลง
`~/.codex` / `~/.local/share/opencode` แปลว่า cockpit prod ใช้ session, config และ
login ร่วมกับ dev checkout และกับ CLI ที่ user รันเอง

- `CODEX_HOME` → `~/.agent-takkub/codex-home` · opencode → `XDG_DATA_HOME` /
  `XDG_CONFIG_HOME` ชี้เข้า `~/.agent-takkub/opencode-home/{data,config}`
  (สโคปเฉพาะ pane ของ provider นั้น ไม่ได้ export ทั้ง cockpit ไม่งั้นเครื่องมืออื่น
  ที่อ่าน XDG เช่น gh/uv จะย้ายตามไปด้วย)
- **ฝั่งอ่านกับฝั่ง spawn ใช้ที่เดียวกันเสมอ** (`config.provider_home_env`) — ถ้าสองฝั่ง
  ไม่ตรงกัน mirror จะไปอ่านโฟลเดอร์ที่ไม่มีใครเขียน = จอมือถือว่างแบบไม่มี error
  ซึ่งคือคลาสบั๊กที่รีลีสนี้แก้อยู่พอดี
- **ย้ายของเดิมตามไปให้ครั้งแรกที่ spawn** (`provider_bootstrap.py`): auth + config +
  session ของ **Lead** ล่าสุด (กรอง `[ROLE:` ของลูกทีมออก) แบบมีเพดาน atomic และ
  **คัดลอก ไม่ย้าย** — ของเดิมใน `~/.codex` อยู่ครบ ไม่ต้อง login ใหม่
- gemini/kimi/cursor **ยังย้ายไม่ได้** — ไม่มี env knob (gemini-cli ต่อ `.gemini` เข้ากับ
  `os.homedir()` ตรงๆ) ประกาศไว้ใน `config.PROVIDER_ISOLATION_GAPS` และ
  `takkub doctor` พิมพ์ออกมาเป็น gap #103 แทนที่จะเงียบ

**เตือนดังๆ เมื่อ `~/.agent-takkub` เขียนไม่ได้**

field report จาก mac: โฟลเดอร์เขียนไม่ได้ แล้ว**ไม่มีอะไรบอกเลย** — cockpit เปิดติด
pane spawn ได้ ข้อความถึง Lead ได้ ขณะที่ prod profile ของ claude, port file,
events.log และ provider home ทุกตัวเขียนไม่ลง (boot.log เองก็อยู่ในนั้น เลยกลืน error
ตัวเอง) เจอได้ทาง `takkub doctor` ทางเดียว ตอนนี้เด้ง dialog ตอน boot พร้อมคำสั่งแก้

### Changed (เปลี่ยน)

- `takkub doctor` เพิ่มหมวด `[provider-isolation]` — บอกว่าแต่ละ provider เก็บ state
  ไว้ที่ไหนจริงๆ และตัวไหนยัง isolate ไม่ได้เพราะอะไร
- skill ใหม่ `provider-integration` (bundle กลางที่ ship ไปกับ package) — เช็กลิสต์ 6 ข้อ
  ที่ provider ใหม่ต้องผ่าน + กฎกัน schema drift ของ CLI ต้นทาง ซึ่งเป็นต้นเหตุของ
  ทั้ง 2 บั๊กในรีลีสนี้

## [1.0.73] - 2026-08-18

### Added (เพิ่ม)

**cockpit รายงานบั๊กของตัวเองอัตโนมัติได้จริงแล้ว — เปิดเป็นค่าเริ่มต้น (#297)**

> **ผู้ใช้ต้องรู้:** ตั้งแต่เวอร์ชันนี้ cockpit จะเปิด issue ที่ `takkub/agent-takkub` ให้อัตโนมัติเมื่อ **ตัว cockpit เอง** มีปัญหา — **ปิดได้ที่ Settings → Performance → "ส่งรายงานบั๊กของ cockpit อัตโนมัติ"** หรือ `TAKKUB_AUTO_ISSUE=0`
>
> ส่งเฉพาะ: ชนิดของ event + จำนวนครั้ง + เวอร์ชัน + platform · **ไม่ส่ง** เนื้อ task, path ของโปรเจกต์ หรือ token (ผ่าน `_scrub_home` + `_redact` ก่อนส่งทุกครั้ง) · จำกัด 5 ใบ/24 ชม. และหัวข้อเดิมซ้ำได้ไม่เกิน 1 ครั้ง/24 ชม.

สามช่องโหว่ที่ทำให้ของเดิมใช้ไม่ได้จริง แก้ครบทั้งสาม:

1. **ยิงเฉพาะตอน crash** → `auto_issue_signals` อ่านสัญญาณจาก `events.log` ตามเกณฑ์ที่**วัดจากข้อมูลจริง** ไม่ใช่เดา: watchdog respawn ≥3/6ชม. · ส่งใบงานไม่สำเร็จ ≥3/6ชม. · pane boot ตาย ≥2/6ชม. · UI ค้าง ≥40 ครั้งที่นานเกิน 5 วิ ใน 6 ชม. — เกณฑ์สุดท้ายเงียบกับสภาพหลังแก้ #291 (13 ครั้ง/ชม. สูงสุด 3.3 วิ) และดังกับสภาพก่อนแก้ (1,448 ครั้ง/6ชม. สูงสุด 21 วิ) ทั้งสองเคสมีเทสยืนยัน
2. **user ที่ลงผ่าน npm ยิงไม่ถึง GitHub** → repo ปลายทางเป็นค่าคงที่อยู่แล้ว (`takkub/agent-takkub`) จึงไม่ต้อง derive จาก git checkout อีก · checkout ในเครื่องยังชนะถ้ามี (คนที่ fork จะได้ยิงเข้า remote ของตัวเอง) · ตั้ง `AGENT_TAKKUB_COCKPIT_REPO_SLUG` เพื่อ retarget ได้
3. **ยิงไม่ได้แล้วเงียบ** → `takkub ma` เพิ่มหัวข้อ "Issue ที่ค้างในเครื่อง (ยังไม่ถึง GitHub)" และแผนทำต่อจะบอกให้ส่งขึ้นก่อน (เดิมเตือนที่ stderr ซึ่ง cockpit แบบ GUI ไม่มีใครเห็น)

พ่วง: ถ้า user ไม่มีสิทธิ์สร้าง label บน repo กลาง เดิม `gh issue create --label <ไม่มี>` จะพังทั้งใบ ตอนนี้ retry ใหม่โดยไม่ใส่ label — รายงานสำคัญกว่า label

**ปิดช่อง #103 ของ auto-issue** — `CODEX_AGENTS_MD` (ไฟล์ที่ plant ให้ pane codex/gemini/opencode) เดิม**ไม่มีคำว่า `issue` สักคำ** ตอนนี้มีทั้ง `takkub issue new` (พร้อมกฎว่าเฉพาะบั๊กของ cockpit เท่านั้น บั๊กของโปรเจกต์ user ให้ `takkub send` หา Lead) และ `takkub done --blocked`

### Fixed (แก้)

**เทสยิง issue จริงขึ้น repo สาธารณะได้ (พบตอนแก้ #297 — สร้างไปจริง 3 ใบ ลบแล้ว)**
- ก่อนหน้านี้เทสแตะ `gh issue create` จริงไม่ได้โดยบังเอิญ: ไม่มี checkout ที่ resolve ได้ ทุก cockpit-bug op เลยตกลง local store การทำให้ repo เป็นค่าคงที่ลบตาข่ายนิรภัยที่ไม่ได้ตั้งใจนั้นทิ้ง แล้ว suite รอบแรกก็ยิง issue จริง 3 ใบทันที
- `issues._gh` ปฏิเสธ subcommand ที่**เปลี่ยนของบน GitHub** (`issue create/close/reopen`, `label create`) เมื่ออยู่ใน process ของเทส/CI · คำสั่งอ่านอย่างเดียวยังผ่านได้ (ทำ tracker เสียไม่ได้) · เทสที่ patch `_gh` ไว้ไม่กระทบเลยเพราะไม่ได้แตะเน็ตอยู่แล้ว · `TAKKUB_ALLOW_REAL_ISSUE_WRITE=1` เป็นทางออกสำหรับ smoke test จริง
- guard วางที่ `_gh` ไม่ใช่ที่ `new_issue` เพราะเป็นจุดเดียวที่ spawn subprocess จริง และไม่ไปเปลี่ยนเส้นทางของเทสที่ mock ไว้แล้ว

### Added (เพิ่ม)

**`takkub ma` — maintenance sweep คำสั่งเดียวเดิน checklist ให้ครบ**
- เปิด cockpit dev แล้วพิมพ์ `takkub ma` จะไล่เช็คทีละข้อ: (1) issue ที่เปิดค้าง + ค้างมากี่วัน (2) PR ที่เปิดค้าง + สถานะ CI ต่อใบ (แดง/กำลังรัน/เขียว) + conflict (3) `events.log` ของ cockpit ที่รันอยู่ — แยก 🔴 หนัก / 🟡 เตือน พร้อมเรียก stall ที่นานเกิน 2 วิ ออกมาเป็นรายตัว (4) สภาพ repo: branch, ไฟล์ที่ยังไม่ commit, ahead/behind origin, CI ล่าสุดของ branch นี้
- ปิดท้ายด้วย **แผนทำต่อที่สร้างจากสิ่งที่เจอจริง** เท่านั้น — ไม่มีหัวข้อไหนเจอปัญหา ก็ไม่มีข้อนั้นในแผน และเลขข้อไม่กระโดด
- ธง: `--since-hours N` (default 24) · `--no-net` ดูเฉพาะ log ในเครื่องไม่แตะ `gh` · `--json`
- **อ่านอย่างเดียวโดยตั้งใจ** ขั้นที่ 4-5 ของ checklist (แก้ตามที่เจอ / push รอ CI แล้ว publish) เป็นงานตัดสินใจของ Lead ไม่ใช่ของสคริปต์ — คำสั่งนี้จึงส่งแผนให้ ไม่ใช่ลงมือแทน
- `maintenance.py` เป็น leaf module (พึ่งแค่ `config` + subprocess) เพื่อไม่ให้ `cli.py` ลาก orchestrator engine เข้า process ของ CLI ตาม contract `cli-ipc-boundary`
- รายชื่อ event ที่ถือว่าผิดปกติ อ้างจาก `events.log` จริงที่ cockpit เขียน ไม่ได้เดาจากฝั่งผู้ส่ง

**`takkub done --blocked` — รายงานว่า "ติด blocker" แยกจาก "เจอบั๊ก" (#296)**
- BLOCKED = งาน**รันไม่ได้**เพราะขาดของนอกระบบ (credential, บัญชีทดสอบ, สิทธิ์, ข้อมูล, บริการภายนอก) · FAILED = งานรันแล้ว**มีของพัง** — มีแค่อย่างหลังที่มี role ให้ route กลับ
- ยังนับเป็น "ไม่เสร็จ" ใน ledger เหมือนเดิม (ส่ง `failed=True` ไปด้วย) ต่างกันที่ **ใครถูกถามต่อ**

### Fixed (แก้)

**QA ที่ติด blocker ถูกตีเป็น FAIL แล้วเสนอ route กลับ backend (#296)**
- เคสจริง 2026-08-18: qa#1 และ qa#2 รายงานว่าสร้าง tenant ทดสอบไม่ได้เพราะไม่มีรหัสผ่าน super admin — ไม่มีโค้ดผิดสักบรรทัด แต่ signature matcher อ่านคำกลุ่ม credential เป็น "server/API signature" แล้วเสนอส่ง backend ไปแก้ระบบ auth ที่ไม่ได้พัง
- ความเสี่ยงจริงไม่ใช่แค่เสีย pane: backend อาจไป "แก้" ทางเข้าระบบ auth ของจริงเพื่อให้ qa ผ่าน
- `routing_planner.classify_blocked()` ตัดสินก่อน `classify_failure` โดยใช้ตัวแยกว่า **สิ่งที่ขาด ไม่ใช่สิ่งที่พัง** — ทุก pattern ต้องมีคำบอกการขาด (ไม่มี/ขาด/ต้องขอ/รอ/missing/no/waiting for) อยู่ติดกับสิ่งนั้น `401 unauthorized ทั้งที่ควรเข้าได้` จึงยัง route ไป backend ตามเดิม ส่วน `ไม่มีรหัสผ่าน super admin` ไม่ route ไปไหน
- เมื่อเป็น blocked, Lead ได้ handoff คนละแบบ: บอกว่าติด blocker ไม่ใช่บั๊ก · **ไม่เสนอ role ใดๆ** · สั่งให้สรุปสิ่งที่ขาดให้เจ้าของ · และห้าม propose ให้ใครไปแก้ระบบเพื่อให้ผ่าน (รีเซ็ต/เดารหัสผ่าน ปลดการยืนยันตัวตน)

**`delivery-superseded` ยกเลิกใบงานแรกที่ยังไม่ถึงมือได้ (#295)**
- เคสจริง: `assign --isolation worktree` 11:35:25 → `send` แก้ path 11:35:39 → cockpit ยกเลิก pending delivery แล้วรายงานด้วยข้อความเดียวกับกรณี "ยกเลิก re-paste ของงานเก่า" ซึ่งปลอดภัย — Lead แยกไม่ออกว่าเพื่อนร่วมทีมยังมีงานอยู่ไหม ต้องเสีย 2 รอบถามยืนยัน และถ้าเป็นโหมด unattended กลางคืน pane นั้นจะเงียบไปทั้งคืน
- เหตุผลของ #255 (กัน self-heal resend paste task เดิมทับสิ่งที่ Lead เพิ่งส่ง) ใช้ได้เฉพาะกับ delivery ที่ **เคย paste ไปแล้ว** — ตัวที่ยัง `QUEUED`/`WAITING_RESOURCE` ไม่มีอะไรให้ซ้ำ การยกเลิกมันคือการทำลายสำเนาเดียวที่มี
- `supersede_for_session()` (ใช้โดย `send`) ยกเลิกเฉพาะตัวที่ถึง pane แล้ว ส่วนตัวที่ยังไม่ถึง **ปล่อยไว้ให้ส่งต่อ** แล้วเตือน Lead แยกอีกข้อความว่าใบงานไหนยังไม่ถึงมือและข้อความที่เพิ่ง send อาจถึงก่อน
- `cancel_for_session()` เดิม (ใช้โดย verb `takkub cancel` และตอนปิด pane) **ไม่เปลี่ยน** — ตรงนั้นผู้เรียกบอกเจตนาชัดว่าจะยกเลิกทุกอย่าง

**worktree merge cleanup พังบน Windows 'Filename too long' (#226)** — แก้ไปแล้วตั้งแต่ 2026-08-15 คู่กับ #227 แต่ใบไม่ได้ปิด ตรวจซ้ำที่ HEAD แล้วว่า `_stage_for_delete` / `_rmtree_long_path_safe` / `remove_worktree_tree` ยังอยู่ครบและเทสเขียว

### Fixed (แก้)

**status-bar chip เขียน "RAM 69%" ทั้งที่หมายถึง RAM ว่าง — อ่านกลับด้านจาก Task Manager (#292)**
- chip ดึง `available_memory_percent` มาโชว์ แต่ติดป้ายแค่ `RAM` ซึ่งทุกเครื่องมือมาตรฐาน (Task Manager / htop / Activity Monitor) หมายถึง RAM **ที่ใช้ไป** → เครื่องที่ใช้จริง 31% แสดงเป็น "RAM 69%" อ่านแล้วนึกว่าใกล้เต็ม
- จุดที่แย่กว่าคือทิศทาง: ตอน RAM ใกล้หมดจริง chip จะโชว์เลข **ต่ำ** (เช่น "RAM 8%") — เตือนไม่ติดตอนที่ควรเตือนที่สุด และย้อนแย้งกับ `SYS OVERLOAD` ที่ trigger จาก available ต่ำ
- chip โชว์ RAM ที่ใช้ไปแล้ว (`100 − available`) ทิศเดียวกับ `CPU` ที่อยู่ติดกัน · tooltip เพิ่มบรรทัด `RAM used:` และคง `Available RAM:` ไว้ เพราะ threshold ของ governor นิยามบนฝั่ง available
- test กันถอย: RAM ว่าง 8% ต้องแสดง "RAM 92%" คู่กับ "SYS OVERLOAD"

**cockpit กระตุกเป็นวินาทีทั้งที่ CPU/RAM ต่ำ — git subprocess ยิงทีละ dir บน Qt main thread (#291)**
- `events.log` 2 วัน (2026-08-16 → 08-18) มี `main_thread_stall` **203 ครั้ง** — median 1.1 วิ, p90 2.3 วิ, สูงสุด 24.9 วิ · `spawn_in_progress=true` **0/203** · 64/203 เกิดตอน pane พ่น output น้อยกว่า 1KB/s · 12 ครั้งเกิดตอน **ไม่มี pane เปิดเลย**
- CPU ไม่ขึ้นเพราะ main thread ไม่ได้ compute — มันรอ process spawn + file I/O ซึ่งไม่นับเป็น CPU load
- stack dump ชี้ว่า `takkub done`/`assign` วิ่งเข้า `cli_server._dispatch` แบบ synchronous บน GUI thread แล้ว `snapshot_porcelain_paths` ยิง `git status` **หนึ่ง process ต่อ `?? dir/` หนึ่งอัน** เรียงกัน (วัดบนเครื่องอ้างอิง 29–42 ms ต่อครั้งแม้ tree สะอาด) — tree ที่มี untracked dir สิบกว่าอันจึงแช่แข็ง UI เกินวินาที
- `_expand_dir_entries()` รวบเป็น **git call เดียว** ไม่ว่าจะมีกี่ directory แล้วแบ่งผลกลับตาม path prefix (longest-prefix first เพื่อให้ `a/b/` ชนะ `a/`) · cap ยังคิดแยกต่อ directory ตัวที่ล้น cap จึงไม่ลากตัวอื่นตกไปด้วย · path ที่ไม่ตรง pathspec ไหนเลยถูกส่งกลับเข้า snapshot ไม่ถูกทิ้ง — การ batch ต้องไม่กลายเป็นการเปลี่ยน correctness
- event ที่มาก่อน stall บ่อยสุดคือ `assign` (27) · `done` (20) · `session_report` (8) · `spawn` (7) — ทั้งหมดคือ handler ของ `cli_server`
- เป็นของเก่าที่กลับมา: #194 กับ #229 ปิดไปโดยแก้ทีละจุด และข้อ 3 ของ #194 ("regression guard") ไม่เคยถูกทำ — รอบนี้มี test ที่ fail ถ้าจำนวน git process โตตามจำนวน directory

**Lead = codex/gemini ใช้ไม่ได้จริง: resolve_session กิน 1.3–2.7 วิ บน GUI thread ทุก 5 วิ (#293, #103)**
- provider ที่ `requires_session_uuid=False` (codex/gemini/opencode) ถูก resolve ใหม่ทุก `_UUIDLESS_RESYNC_THROTTLE_S` — ทางลัด "ข้าม glob เมื่อ tail มีอยู่แล้ว" ของ #229 ใช้กับมันไม่ได้ตามนิยาม
- วัดจริงบนเครื่องอ้างอิง (`~/.codex/sessions` 738 ไฟล์): **codex 2,716 ms** · gemini 1,278 ms · claude 62.8 ms — ทั้งหมดบน Qt main thread
- ต้นเหตุคือ `sorted(root.rglob("rollout-*.jsonl"), key=mtime)` ซึ่ง stat ทุกไฟล์ในคลังก่อนจะมองไฟล์แรกด้วยซ้ำ
- codex partition คลังเป็น `sessions/YYYY/MM/DD/` อยู่แล้ว — `_codex_rollout_candidates()` เดินไล่ทีละวันจากใหม่ไปเก่าแบบ lazy (ทุก caller return ที่ match แรก การเจอในวันนี้จึงไม่ต้องจ่ายค่าของเมื่อวาน) และ **bound ด้วยวันที่** จาก spawn timestamp แทน `break` ตาม mtime ที่จะตัดการค้นสั้นเกินไปถ้าไฟล์ถูกแตะหลังวันของตัวเอง (เผื่อ 1 วันเต็มสำหรับ session ที่เริ่มก่อนเที่ยงคืน)
- ผลวัดหลังแก้: **2,716 ms → 41 ms** (cold) · เทียบ apples-to-apples บน cache อุ่นเท่ากัน: whole-store sort 60.6 ms → first-candidate 4.3 ms
- คลังที่ไม่ได้ partition ตามวันที่ยัง fallback ไปเดินทั้งต้นไม้เหมือนเดิม — ไม่ใช่รายงานว่าไม่มี session

**watchdog ฆ่า pane ที่ยังทำงานอยู่ — stuck detection ดูแค่หน้าจอนิ่ง ไม่ดู child process (#288)**
- เคสจริง 2026-08-17: pane QA (gemini) เขียนสคริปต์ Playwright แล้วรัน `node <script>.js` ซึ่งไม่พ่น output ออกจอเป็นนาที watchdog อ่านจอที่นิ่งว่าค้าง แล้ว respawn แบบ `resumed: false` → งาน 15 นาทีหายหมด และ pane เริ่มใหม่ตั้งแต่ข้อ 1 **กดปุ่มจริงในระบบจริงซ้ำรอบสอง**
- event เดียวกันนั้นบันทึก `content_static_s: 600` คู่กับ `close_kills_live_children count: 8` (node.exe + chrome-headless-shell.exe 5 ตัว) — หลักฐานว่า pane ไม่ได้ค้างถูกเก็บ**ตอนกำลังฆ่า** ช้าไปหนึ่งก้าวจนเปลี่ยนการตัดสินใจไม่ได้
- ตัวนับ live children ถูกแยกออกมาเป็น `_live_non_scaffolding_children()` แล้วเรียก**ก่อน**ตัดสินใจ recover (ตัวกรอง scaffolding ของ #272/#286 ยังทำงานเหมือนเดิม) ราคาถูกเพราะไม่มีอะไรมาถึงบรรทัดนั้นจนกว่า pane จะนิ่งครบ `STUCK_THRESHOLD_S` แล้ว
- การเลื่อนมีเพดาน `STUCK_LIVE_CHILD_GRACE_S` (ค่าเริ่มต้น 60 นาที ปรับผ่าน `TAKKUB_STUCK_LIVE_CHILD_GRACE_S`) — child ที่ตัวเองค้างต้องไม่สามารถยึด pane ไว้ตลอดกาล
- Lead ได้ notice ครั้งเดียวต่อ episode (cooldown 15 นาที) ว่า watchdog เลื่อนการ respawn เพราะงานยังเดินอยู่ ไม่ใช่ทุก tick

**`/api/history` ของ OpenCode คืน transcript ของโปรเจกต์อื่น (#285 follow-up)**
- adapter opencode เลือก session id ด้วย `list(_LAST_OPENCODE_SESSION_BY_PROJECT.values())[-1]` = โปรเจกต์ที่ถูก**ใส่เข้า dict ล่าสุด** ไม่ใช่โปรเจกต์ที่ร้องขอ (dict ไม่ย้ายลำดับ key เดิมตอน re-assign) — เปิด A ก่อน B แล้วทุกการอ่านของ A จะได้ id ของ B
- opencode เก็บทุก session ไว้ใน sqlite **ก้อนเดียวร่วมกันทุกโปรเจกต์** session id จึงเป็นสิ่งเดียวที่แยกกันได้ → หยิบผิดคือเสิร์ฟ transcript ข้ามโปรเจกต์
- รากปัญหาคือ `_HistoryScanner.read_messages` ไม่มี project context ให้ส่ง — เติม `project_ns` เข้า signature แล้วให้ adapter ทุกตัวรับ (ตัวที่ resolve เป็นไฟล์ต่อโปรเจกต์อยู่แล้วก็แค่ไม่ใช้) แทนที่จะเลี่ยงด้วย global

**`test_missing_installable_provider_gets_auto_fix` แดงบนเครื่องที่ติดตั้ง opencode จริง**
- เทสอ้างในคอมเมนต์ว่า "machine-independent" แต่ neutralize discovery แค่ codex/gemini + stub `shutil.which` ส่วน `find_opencode_executable` มี fallback ไป `_default_opencode_paths()` แล้วเช็คด้วย `Path.is_file()` ซึ่งเดินผ่าน stub ไปเลย
- บนเครื่อง dev ที่มี opencode ติดตั้งอยู่จริง binary ตัวจริงจึงรั่วเข้ามา provider กลับมาเป็น INFO พร้อมเลขเวอร์ชันแทนที่จะเป็น SKIP-พร้อม-installer — CI (ไม่มี opencode) ไม่มีทางเห็น
- เติม patch seam ของ opencode ให้ครบเหมือน codex/gemini

### Changed (เปลี่ยน)

- ruff 0.16.2 → **0.16.3** ขยับพร้อมกันทั้ง `pyproject.toml` และ `.pre-commit-config.yaml` ตามที่ #246 บังคับ (PR #290 ของ dependabot ขยับแค่ไฟล์เดียวจึงทำ CI แดง และพ่วงการขยาย PyQt6 เป็น `<6.12` ที่ขัดกับ pin LTS ที่ตั้งใจ — ปิดใบนั้นไปแล้ว PyQt6 ยังอยู่ที่ 6.8 LTS)

### Docs (เอกสาร)

- `docs/audit/takkub-brain-v1-current-head.md` เพิ่มภาคผนวก re-verification ที่ HEAD 1.0.72 (#275): ตรวจ `file:line` ที่ audit เดิมอ้างครบทุกจุด (drift 2 จาก 15) · แก้ข้อสรุปเรื่อง common assign boundary (subagent แตกทางที่ `orchestrator.py:1537` ก่อนถึง `_assign_dispatch`) · วัด token ratio แบบ corpus ทั้ง store แทนไฟล์เดียว (2.91 chars/token ไม่ใช่ 3.573) · วัด MAX_PATH headroom จริง

## [1.0.72] - 2026-08-17

### Changed (เปลี่ยน)

**Lead ไม่ต้อง "เฝ้า" อีกต่อไป — ค่าเริ่มต้นคือยิงงานแล้วจบเทิร์น (#287)**
- Lead ถูกจับได้ว่าค้างใน foreground Bash call เดียว **4 นาที 53 วินาที** (เพดาน 13 นาที) วน `takkub list` ทุก 20 วินาทีรอ backend — ขณะที่ user มีข้อความพิมพ์ค้างไว้ 7 บรรทัดที่ Lead อ่านไม่ได้
- ต้นทุนจริงไม่ใช่ socket call ที่ยิงซ้ำ แต่คือ **turn ของ Lead ถูกบล็อกทั้งอัน** → อ่านอะไรไม่ได้เลยรวมถึงข้อความ user · และ delivery pipeline เห็น Lead busy ตลอดช่วงนั้น (เงื่อนไขเดียวกับที่ต้องคิด busy-deliver escalation ขึ้นมาแก้ใน #279)
- แม้แต่ `takkub wait` ที่เป็นวิธี "ถูกต้อง" ก็ยังบล็อก turn อยู่ดี แค่ถูกกว่า — **ค่าเริ่มต้นใหม่คือไม่ต้องรอเลย** จบเทิร์นไป รายงาน done/FAILED จะถูกส่งเข้า pane ของ Lead แล้วปลุกเทิร์นใหม่เอง (คือหน้าที่ของ delivery pipeline ทั้งอัน ซึ่งทนพอแล้วหลัง #276/#277/#279)
- `takkub wait` เหลือเป็นข้อยกเว้น: ไม่มีงานอื่นทำเลย **และ** ต้องขยับทันทีที่รายงานถึง

### Fixed (แก้)

**กฎห้าม loop เฝ้า pane มีแต่ prose มาตั้งแต่ #242 — บังคับใช้ไม่ได้เลย (#287)**
- `docs/lead/role-and-workflow.md` เขียนว่า "เป็นแพทเทิร์นต้องห้ามเด็ดขาด" มาตลอด แต่ `pane_guard._UNGUARDED_ROLES = {"lead","shell"}` ทำให้ `classify()` คืน allow ก่อนกฎใดๆ ได้รัน
- **role เดียวที่มี teammate ให้เฝ้า และเป็นเจ้าของ `takkub wait` คือ role เดียวที่ถูกยกเว้นจากชั้นบังคับใช้** — บทเรียนซ้ำกับ #202/browser rule เป๊ะ: prose ชั้นเดียวไม่เคยยึด
- เพิ่มกฎ `pane_poll_loop` เช็ค**ก่อน** `_UNGUARDED_ROLES` exit — deny เมื่อครบ 3 อย่างพร้อมกัน: loop construct + `takkub list|status|inbox|ledger` + `sleep`
- ต้องครบทั้ง 3 จึงไม่กิน: fan-out ครั้งเดียว (ไม่มี sleep), curl/healthcheck poll ที่ `docs/lead/patterns.md` แนะนำเอง (ไม่ใช่ takkub), `takkub wait` เอง · role ว่าง = คนพิมพ์ที่ terminal จริง ยัง fail-open

**heredoc body ไม่ใช่โค้ด (#287)**
- เจอทันทีที่กฎขึ้น: การสร้าง issue #287 เอง (ซึ่ง quote loop ไว้เป็นหลักฐาน) ถูก deny โดยกฎที่มันกำลังอธิบาย — guard ที่ทำให้เขียนรายงานตัวเองไม่ได้ จะสอนให้ pane หาทางอ้อม guard
- strip heredoc body ก่อนแมตช์ · ยกเว้น heredoc ที่ป้อนให้ shell (`bash <<'EOF'`) ซึ่ง body ถูกรันจริง — ไม่งั้นเป็นทางอ้อมกฎแบบบรรทัดเดียว

## [1.0.71] - 2026-08-17

### Fixed (แก้)

**ทุกครั้งที่ pane เสร็จงาน มีข้อความที่ 2 ตามมาซ้ำเสมอ — "1 subprocess(es) still running… (pwsh.exe)" (#286)**
- warning นี้ (#234) มีไว้บอก Lead ว่า close กำลังจะฆ่างานที่ยังรันค้าง เช่น `docker compose build` · #272 เคยกรอง scaffolding ของแต่ละ provider ออกไปแล้วรอบหนึ่ง แต่ **`pwsh.exe` ของ codex หลุดตะแกรง**
- codex บน Windows รัน shell tool ผ่าน PowerShell และ**ถือ host process นั้นค้างตลอดอายุ pane** → ยืนอยู่ในทรีทุกครั้งที่ปิด
- หลักฐาน (prod events.log 2026-08-17): pane codex ปิด **10 ครั้ง ยิง warning 10 ครั้ง** ทุกครั้ง `count:1 names:["pwsh.exe"]` เป๊ะ ทั้งที่งานคนละเรื่องกันหมด (pg_dump / รัน test suite / build frontend) — งานค้างจริงต้องผันแปร ไม่ใช่ค่าคงที่ · เมื่อวานเจอคู่กับ `codex-code-mode-host.exe` เสมอ พอ #283 ใส่ `--disable apps` ตัว host หายไป เหลือ pwsh ตัวเดียว
- แก้: `pwsh/powershell` เข้า `codex_spec.scaffolding_process_names` (ใส่ `powershell.exe` ด้วยเพราะ spawn_engine fallback ไปตัวนี้เมื่อไม่มี PowerShell 7)

**`takkub done` ของ pane เอง ถูกนับเป็น "งานที่กำลังจะถูกฆ่า" (#286)**
- close ที่ warning นี้ยิงออกมา คือ auto-close 2.5 วิที่ `done()` ตั้งไว้ — และ process `takkub done` ที่ขอ close นั้น **ยังยืนอยู่ในทรีแน่นอนโดยนิยาม** ตอนที่เช็ค
- เตือนว่ากำลังจะฆ่า "การเรียกที่ทริกเกอร์คำเตือนนี้เอง" = self-reference ล้วนๆ และเป็นลูกตัวเดียวที่การันตีว่าอยู่ครบทุก done-close
- แก้: เพิ่ม `GENERIC_SCAFFOLDING_PROCESS_NAMES` (ข้ามทุก platform ทุก provider) = `takkub`

**ยังเตือนเหมือนเดิมถ้ามีงานจริงค้าง** — filter เป็นการ "ลบออก" ไม่ใช่ปิดเสียง: pane codex ที่ปิดตอน `docker` ยังรันอยู่ ยังได้ warning ครบ (มีเทสพินไว้)

## [1.0.70] - 2026-08-16

### Fixed (แก้)

**codex pane ค้าง booting 342-388 วินาที — `codex_apps` โชว์ `esc to interrupt` ทั้งที่ composer พร้อมแล้ว (#283)**
- `codex_apps` = MCP ในตัวของ codex (feature `apps`, stable, เปิดเป็นค่าเริ่มต้น) — บูตนานหลายนาที และระหว่างนั้นแสดงคำว่า `esc to interrupt` ในแถบสถานะ **ทั้งที่ composer รับ input ได้แล้ว**
- คำนั้นคือ `ready_hard_blockers` ของ codex_spec เอง → cockpit อ่านว่า pane ยุ่งตลอด ไม่ยอมส่ง task จน timeout
- วัดจริง เครื่องเดียว task เดียว: **apps เปิด** → ready 342s/388s, task ไม่เคยส่งสำเร็จ · **apps ปิด** → ready **0s**, task ถึงใน **1s**
- แก้ด้วย `--disable apps` ใน `autonomy_flags` ของ codex_spec (session-scoped ไม่แตะ `~/.codex/config.toml` ของผู้ใช้) — ถอดผ่าน `shared-mcp-*.json` ไม่ได้เพราะ `codex_apps` อยู่ข้างใน codex

**cockpit ส่ง task เร็วเกินไปตอน pane ยังบูตไม่เสร็จ (#284)**
- `is_at_ready_prompt()` สแกนแค่ 6 แถวล่างสุด (จูนมาสำหรับ footer บรรทัดเดียวของ claude) · codex มีกรอบ composer + status bar → บรรทัด boot หลุดกรอบทันทีที่ composer สูงขึ้นแค่แถวเดียว → เห็นแค่ `Fast off` → อ่านว่าพร้อม
- และสาขา ready-streak → `_deliver()` **ไม่เคยเช็ค boot marker เลย** (เช็คเฉพาะตอน timeout จะ blind-paste)
- แก้: เงื่อนไขส่งงานเป็น `ready AND not booting` · boot probe มีกรอบสแกนของตัวเอง (20 แถว) เฉพาะตอนตัดสินส่ง — ที่อื่นยังใช้กรอบแคบกัน boot line เก่าใน scrollback ค้าง


## [1.0.69] - 2026-08-16

### Changed (เปลี่ยน)

**codex ค้าง boot 90-150 วินาทีทุก spawn เพราะ MCP ที่ cockpit ฉีดใช้ `npx -y` แบบไม่ pin version (#281)**
- `npx` ไปถาม npm registry ทุกครั้งที่รัน แม้แพ็กเกจอยู่ในแคชแล้ว · cockpit รู้เรื่องนี้อยู่แล้วจึง **pin version** ให้ MCP ที่ตัวเองใส่ (playwright/chrome-devtools/graft) แต่ entry ที่ผู้ใช้เพิ่มเอง (context7, figma) ไม่มี version → จ่ายค่า network ทุก spawn (วัดจริง: 23.1s + 9.9s รอบแรก, 11.4s + 28.0s รอบถัดมา)
- **codex เจ็บที่สุดเพราะมันบล็อกรอ MCP โหลดเสร็จก่อนรับ input** (composer โชว์ `esc to interrupt` ตลอด) ส่วน claude ไม่บล็อก — config ชุดเดียวกันจึงดูปกติดีฝั่ง claude
- แก้: ใส่ `--prefer-offline` ให้ npx entry ตอน**เขียนไฟล์ที่ pane โหลดจริง** (ไม่แตะ master config ที่เป็นของผู้ใช้) — ใช้แคชก่อน ยิง network เฉพาะตอนไม่มีจริงๆ · ไม่ใช้ `--offline` เพราะรอบแรกสุดจะพังทันที
- `[delivery-boot-stall]` บอกด้วยว่า**ค้างที่ MCP ตัวไหน** — ดึงบรรทัด `Starting MCP servers (0/3): …` จากจอ pane เอง
- แก้คอมเมนต์ใน `provider_spec.py` ที่แนะนำให้ใช้ `codex mcp list` วินิจฉัย — **มันมองไม่เห็น MCP ที่ cockpit ฉีด** (session-scoped ผ่าน `-c mcp_servers.…` ไม่แตะ `~/.codex/config.toml`) จึงตอบ "No MCP servers configured yet" ทั้งที่มี 3 ตัวกำลังโหลด

**`tab to queue message` ถูกนับเป็น boot marker (#282)**
- marker เดียวถูกใช้ตอบ 2 คำถามที่ต่างกัน: "ไม่ใช่ turn ทำงานจริง" (idle watchdog — ถูก) กับ "ยังบูตอยู่" (delivery / boot-stall / `takkub list` — ผิด) · codex โชว์ `tab to queue message` **ตลอดเวลาที่ทำงาน** pane ที่ทำงานอยู่จึงอ่านว่ากำลังบูต
- แยกเป็น `_BOOT_PHASE_MARKERS` กับ `_QUEUED_MESSAGE_MARKERS` แล้วให้ delivery/boot-stall/display-state ใช้ boot-phase อย่างเดียว · idle watchdog ใช้ union เหมือนเดิม
- ถ้าไม่แยก boot ceiling ของ #276 (300s → ปิด pane + FAILED) จะไปฆ่า pane ที่ทำงานอยู่จริง

**ระบบเฝ้า pane: เฝ้าเงียบๆ แล้วรายงานตอนปิด pane แทนการรายงานสด (#280)**
- เดิม watchdog เห็นอะไรก็ยิง notice หา Lead ทันที — `[delivery-busy-wait]` · `[delivery-boot-stall]` · `[delivery-unconfirmed]` · `[no-content-retry]`/`[no-content-degrade]` · `[auth-failure-degrade]` — ทั้งหมดเป็น status update ของ pane ที่ยังทำงานอยู่และส่วนใหญ่อีกแป๊บก็จบปกติ · Lead pane เลยเต็มไปด้วยเรื่องที่ cockpit พูดถึงตัวเอง ไม่ใช่ผลงานของทีม (และเก่าตั้งแต่ก่อนถึงมือ จนต้องมี `_revalidate_system_notice` มาไล่ตรวจ — สัญญาณว่าออกแบบผิดตั้งแต่แรก)
- **การเฝ้ายังอยู่ครบ** (ยังกู้ pane, ยัง fail task ที่ไปต่อไม่ได้ตาม #276) แต่สิ่งที่เห็นถูกสะสมไว้ต่อ pane lifecycle แล้วแนบไปกับ report ตอน `done` / `done --fail` / `close` เป็นบรรทัดเดียว: `🩺 [pane health] boot ช้า 110s · task ถูก paste แบบ blind ×2`
- **pane ที่ตายโดยไม่รายงาน** (ถูก close / crash) ยังพูดแทนตัวเองตอนปิด — ไม่งั้น "เงียบ" จะแย่กว่า "หนวกหู"
- ยิงทันทีเหมือนเดิมเฉพาะเคสที่รอรายงานตอนจบไปไม่ถึง: **ไม่มีตอนจบ** (`spawn-failed` ไม่มี pane เลย · `spawn-stuck` · `respawn-capped`) และ **pane ไปต่อไม่ได้จนกว่าคนจะมาทำอะไร** (auth wall · ติด trust/permission prompt)
- สลับได้ด้วย env `TAKKUB_PANE_WATCH_NOTICES`: `terminal` (ค่าเริ่มต้น = ใหม่) · `live` (พฤติกรรมเดิม) · `off` (ไม่เก็บไม่รายงานเลย)

### Fixed (แก้)

**pane รายงาน `done` ทั้งที่ไม่เคยได้รับ task (#278, #276)**
- หลักฐาน (#278): `codex exec "reply with the single word: ok"` ยิง `takkub done "Acknowledged user request"` ออกมาเองตั้งแต่ turn แรก — มันอ่านคำสั่ง orchestrator ที่ถูก inject แล้วตีความว่า "ตอบคำถามจบ = งานเสร็จ" · ผลจริงในงาน: Lead ได้ report ที่อ่านดูสมบูรณ์ แต่เปิดไฟล์จริงแล้วโค้ดเดิมอยู่ครบ ไม่มีอะไรเปลี่ยนเลย
- `done()` ตอนนี้**ปฏิเสธ**รายงานจาก pane ที่มี task assign ไว้ แต่ task นั้น**ไม่เคยถูกส่งถึง pane เลย** (ไม่มี delivery เขียนลง PTY · ไม่มี preload ตอน spawn · ไม่มี `takkub send` · cockpit ไม่เคย mark ว่า working) — ทุกสัญญาณเป็น bookkeeping ของ cockpit เอง จึงใช้ได้กับทุก provider (#103) ไม่ได้อ่านจอ CLI ตัวไหนเป็นพิเศษ
- เกณฑ์แคบโดยตั้งใจ: pane ที่**ไม่มี assign อยู่เลย** (spawn แล้วสั่งด้วยมือในจอ) ปล่อยผ่าน — ไม่มี task ค้างอยู่ให้ done ปลอมไปปิด และการห้ามจะพังงานที่ทำอยู่จริง · เคสที่ cockpit ตามไม่ทันจริงๆ ใช้ `takkub done --force`
- เพิ่ม flag `⚠️ ไฟล์ที่แตะ:0 — ยังไม่มีอะไรเปลี่ยน` ใน digest ของ Lead เมื่อวัดได้จริงว่าเป็นศูนย์ (ไม่ใช่ "ตรวจไม่ได้") — เตือน ไม่บล็อก เพราะงาน review/QA/research จบโดยไม่แตะไฟล์ได้ตามปกติ
- แก้ถ้อยคำ AGENTS.md ที่ codex อ่าน: `takkub done` ใช้รายงาน **task ที่ได้รับมอบหมาย** เท่านั้น ไม่ใช่ "ตอบคำถามจบ" และห้ามเรียกคำสั่ง cockpit เมื่อรันนอก pane (ไฟล์นี้วางที่ root โปรเจกต์ `codex exec` ที่ผู้ใช้รันเองจึงอ่านเจอด้วย)

**pane ค้าง boot แล้ว task หายเงียบ (#276)**
- เดิม: pane ที่ค้างอยู่ที่ boot phase จะถูกรอจนถึง `BUSY_WAIT_CEILING_SEC` (**30 นาที**) แล้วค่อย blind-paste ลงหน้า boot ที่ไม่มีช่องรับข้อความ — task จึงไม่ถูกส่ง และไม่ถูก fail มันแค่หายไป
- ตอนนี้มี `BOOT_STALL_CEILING_SEC` (ค่าเริ่มต้น **300s**, override ด้วย env ได้) ครบแล้ว cockpit จะ **fail task นั้นชัดๆ**: ledger flip เป็น fail · Lead ได้ notice แบบ blocking พร้อมคำสั่งกู้ · ปิด pane ทิ้ง — ผลลัพธ์อาจไม่ดี แต่ไม่เงียบ
- notice `[delivery-boot-stall]` เลิกอ้างว่า "กำลังโหลด MCP server" — #278 วัดแล้วว่า codex ใช้ 61 วินาทีกับ prompt เปล่าทั้งที่ `codex mcp list` บอกว่า**ไม่มี MCP server ตั้งไว้เลย** · ตอนนี้รายงานเฉพาะสิ่งที่เห็นจริง (startup marker ยังค้างอยู่) และบอกด้วยว่าอีกกี่วินาที cockpit จะจัดการเอง เพื่อให้ Lead เลิกนั่งเฝ้า

**`takkub send` หายเงียบเมื่อ pane respawn (#277)**
- เดิม `send` ตอบ `ok: sent` เสมอ ไม่เก็บอะไรไว้เลย — pane respawn เมื่อไหร่ข้อความหายไปพร้อม process และ**ตรวจย้อนหลังไม่ได้แม้แต่ในทางทฤษฎี** · เคสจริง: คำสั่งแก้สเปกเรื่องวิธีเก็บรหัสผ่านหายไป agent เลยเดินหน้าสร้างตามสเปกที่ถูกยกเลิกแล้ว (respawn 4 ครั้ง หาย 3 ข้อความ)
- เพิ่ม message log ถาวรต่อ role (`runtime/messages/<project>.jsonl`) — บันทึกทุกข้อความพร้อม session generation ที่เขียนลงไป
- **ส่งซ้ำอัตโนมัติ**: ข้อความที่เขียนลง generation เก่าและยังไม่ยืนยันว่าถึงมือ = โดน respawn กลืน → cockpit ส่งซ้ำผ่านทาง delivery ปกติ (จำกัด 3 ครั้ง กัน pane ที่ crash วนไม่ให้โดน paste ซ้ำไม่รู้จบ) แล้วแจ้ง Lead ว่าเกิดขึ้น
- **`ok: sent` เลิกโกหก** → ตอบ `queued to <role> (id ...)` พร้อมบอกวิธีตรวจ
- คำสั่งใหม่ **`takkub messages --role <role>`** — อ่านย้อนหลังได้ว่าข้อความไหน ✅ ถึงแล้ว / ⏳ ยังไม่ยืนยัน / ⛔ ส่งไม่สำเร็จ และโดนส่งซ้ำกี่รอบ

**รายงานของ teammate ถึง Lead ช้า ~90 วินาที แล้วมากองพร้อมกันทีเดียว (#279)**
- อาการที่เห็น: Lead รอ `takkub wait` นานเกินจำเป็น แล้ว notice ก็โผล่มาเป็นพรืดพร้อมกันหลายอัน ทั้งที่ teammate ปิด pane ไปตั้งนานแล้ว
- สาเหตุจริง (นับจาก `events.log` ของ saas_admin วันที่ 2026-08-16 ทั้งวัน): `done` 36 ครั้ง แต่มี `lead_notify_spill` 52 + `done_notice_force_flush` 32 — แปลว่า**แทบทุกรายงาน**เดินสายยาวสุด คือ retry 75 รอบ (~30s) → spill ลง durable → รอ reaper อีก 60s → ค่อย force-flush
- ต้นตอ: `_pump_lead_notify` รอ `is_at_ready_prompt()` ของ Lead ก่อนวาง ซึ่งเขียนไว้สมัย Lead มีคนนั่งเฝ้า — Lead ที่ทำงานเองแทบไม่เคยว่าง ยิ่งกว่านั้น `takkub wait` เองจะค้างจนกว่ารายงานจะออกจาก pipeline (#163) **การรอนั้นเองคือสิ่งที่ทำให้ Lead ไม่ว่าง** → เงื่อนไขคลายได้ทางเดียวคือหมดเวลา
- แก้: ready prompt กลายเป็น "ถ้าได้ก็ดี" ไม่ใช่เงื่อนไขบังคับ — รอ Lead ว่าง 5 วินาที แล้ววางเลยแม้ Lead ยุ่ง (ข้อความไปนอนใน composer เป็น queued message เหมือนที่ force-flush ทำอยู่แล้ว) ยกเว้น 2 กรณีที่ยังห้ามวางเหมือนเดิม: **ผู้ใช้พิมพ์ค้างไว้** (draft guard #3) และ **Lead ติด trust/permission/tty prompt** (ตัวอักษรจะไปตอบ modal แทนที่จะเข้า composer — ของเดิมทาง force-flush ไม่เคยเช็คข้อนี้ ตอนนี้เช็คแล้ว)
- แก้เพิ่ม: role ที่ `takkub wait` กำลังรออยู่ **ข้าม digest window 15 วินาที** ทันที — การหน่วงเพื่อรวมเป็นชุดไม่มีประโยชน์กับ role ที่ Lead บล็อกรออยู่แล้ว
- ลดเสียงรบกวน: notice ตระกูล delivery-health ที่ pane เจ้าของปิดไปแล้วก่อนข้อความจะถึง Lead จะถูก**ย่อเหลือบรรทัดเดียว** แทนที่จะแปะ banner ทับข้อความเต็ม 8-10 บรรทัด (เนื้อความคือวิธีแก้ ซึ่งพอ pane หายไปแล้วก็ห้ามทำตาม) · `[spawn-failed]` ถูกกันออกจากการ re-check นี้ เพราะ "ไม่มี pane" คือการ**ยืนยัน**ข้อกล่าวหาของมัน ไม่ใช่การหักล้าง (บั๊กเดิมที่บอกว่า spawn ล้มเหลว "คลี่คลายแล้ว")
- ผลลัพธ์: รายงานถึง Lead ภายใน ~5 วินาทีแทน ~90-105 วินาที และมาทีละใบตามจังหวะจริง ไม่กองรวมกันอีก

## [1.0.68] - 2026-08-16

### Fixed (แก้)

**Performance Health บอกสาเหตุผิด (#274)**
- หน้าต่าง Performance Health และ chip บน status bar รายงาน `cpu_high` ทั้งที่ CPU อยู่แค่ 29% — `_denial_reason()` เช็คแค่ว่า RAM ต่ำกว่าเกณฑ์ pause ไหม ถ้าไม่ใช่ก็ **ตกไปคืน `cpu_high` เสมอโดยไม่เคยอ่านค่า CPU จริง**
- ความจริงของสถานะนั้นคือ latch ยังค้างอยู่เพราะ hysteresis: เข้าโหมด overload เมื่อ CPU ≥ 85% **หรือ** RAM ว่าง < 20% แต่ออกได้เมื่อ CPU ≤ 65% **และ** RAM ว่าง ≥ 25% — latch จึงมักอยู่นานกว่าตัวชี้วัดที่จุดชนวนมันตั้งแต่แรก
- ตอนนี้รายงานตามค่าจริง: `cpu_high` เมื่อ CPU เกินเกณฑ์ของตัวเอง · `memory_low` เมื่อ RAM ต่ำจริง · เพิ่มสถานะใหม่ **`waiting_resume`** สำหรับเคสที่ทั้งคู่ผ่านเกณฑ์ pause แล้วแต่ยังไม่ถึงเกณฑ์ resume พร้อมบอกว่าขาดอีกเท่าไหร่ · หน้าต่างแสดงเกณฑ์ที่ใช้อยู่ให้เห็นด้วย
- **ไม่มีการเปลี่ยนค่าเกณฑ์ใดๆ** — กลไกตัดสินใจเดิมถูกต้องแล้ว งานนี้แก้เฉพาะการรายงาน


## [1.0.67] - 2026-08-16

รอบ **"ลดค่าใช้จ่ายต่อ pane + Lead ต้องมีทางออกเสมอ"**

### Fixed (แก้)

**codex/gemini บูตไม่ทันแล้วงานหาย (#271)**
- `codex_spec.ready_wait_ms` ตั้งไว้ 90 วินาที แต่เวลาบูตจริงบนเครื่องทดสอบคือ 90-150 วินาที (วัดจาก 4 spawn ในวันเดียว ค้างเกิน 90 วิ ทุกครั้ง) → นาฬิกาหมดตอนยังบูตไม่เสร็จ → ระบบ paste งานแบบ blind เข้า composer ที่ยังไม่พร้อม → **งานตกหล่น 3 ใน 4 รอบ**
- แก้ที่ต้นเหตุ: **ห้าม blind-paste ขณะที่จอยังแสดง boot marker** (ใช้ `shows_startup_marker()` เดิม) ให้ยืดการรอแทน มีเพดานที่ `BUSY_WAIT_CEILING_SEC` · เป็น provider-agnostic จึงช่วย gemini ที่ค้างเฟส sign-in ด้วย · และยก `ready_wait_ms` ของ codex เป็น 180 วินาที

**notice ตอนปิด pane เตือนทุกครั้งจนไร้ความหมาย (#272)**
- เดิมเช็คแค่ "มี child process ไหม" แต่ทุก pane มี scaffolding ของ CLI ติดอยู่เสมอ (cmd.exe/conhost.exe/node.exe/pwsh.exe/codex-code-mode-host/python) → **เตือน 100% ของทุกการปิด** กิน context ของ Lead ฟรีวันละหลายสิบใบ
- เพิ่ม `ProviderSpec.scaffolding_process_names` แยกตาม provider แล้วกรองออกก่อนตัดสินใจ — เตือนเฉพาะเมื่อเหลือ process งานจริง (docker/pytest/build tooling) เจตนาเดิมของ #234 ยังอยู่ครบ

**Lead ไม่มีทางออกเมื่อ provider ของ role พัง (#270)**
- `--model` ปฏิเสธ claude model id สำหรับ role ที่ map ไป codex ทั้งที่ `--help` เขียนว่า "takes precedence over role/provider defaults" — พอ codex บูตไม่ผ่าน งานทั้งสายค้างโดยไม่มีทางแก้
- เพิ่ม **`takkub assign --provider <name>`** เป็นทางออกที่แสดงเจตนาชัด · `--model` ตรวจความเข้ากันได้กับ provider **หลัง override** · error message ชี้ทางแก้ · boot-stall notice บอกคำสั่งที่ใช้ได้จริง
- **ตัดสินใจไม่ auto-degrade ตอน boot-stall** (ต่างจาก auth-failure/no-content ที่ตายสนิท) เพราะ boot-stall ยังกู้เองได้ — เหตุผลเต็มใน `docs/audit/2026-08-16-270-provider-override.md`

**task ยาวส่งไม่ถึง pane ที่อ่านไฟล์ไม่ได้ (#273)**
- task ยาวถูกแปลงเป็น "ไปอ่าน spec จากไฟล์" แต่ pane ที่ไม่มี file-read tool เปิดไม่ได้ → ตอบ FAILED ทันที เสีย spawn ฟรี และยังไป trigger fix-loop ให้ Lead ไปหา root cause ของงานที่ไม่เคยเริ่ม
- เพิ่ม `ProviderSpec.supports_agent_file_read` → provider ที่อ่านไฟล์เองไม่ได้จะได้ task แบบ inline แทน pointer · แยก **delivery-failure ออกจาก task-failure** ไม่ให้ปนกัน
- boot-stall notice แนบ **error จริงจาก provider** (เช่น `codex mcp list`) ต่อท้าย แทนข้อความ generic — ดึงแบบ async ไม่บล็อก Qt thread

**CodeQL 15 alert**
- แก้จริง 6: `permissions:` ใน ci.yml (2), temp file ไม่ปลอดภัยใน shortcut.js, TOCTOU ใน pathfix.js (เจอบั๊ก EBADF จริงระหว่างแก้), ลบไฟล์ HTML กำพร้าที่ไม่มีใครอ้างถึง
- dismiss 9 พร้อมหลักฐานและ `codeql[...]` annotation ในโค้ด: hash ใน session_store เป็น session token ไม่ใช่รหัสผ่าน · path guard ของ `_serve_static` ถูกต้องอยู่แล้ว (เขียนใหม่เป็น `is_relative_to()` ให้อ่านง่ายและทดสอบกับ symlink/`..`/drive-letter override) · `state.token` ใน app.js เลือกแค่หน้าจอ ไม่ใช่สิทธิ์ · 5 ใบที่เหลืออยู่ในไฟล์เทส

### Changed (เปลี่ยน)

**token diet รอบ 2 (#267)**
- แปลกฎที่โมเดลอ่านอย่างเดียวใน role file ทั้ง 16 ใบเป็นภาษาอังกฤษ — staged context **78,657 → 52,053 token (−33.8%)** วัดด้วย tiktoken บนไฟล์ที่ stage แล้วจริง
- **ข้อความที่ผู้ใช้ต้องอ่านยังเป็นภาษาไทยทั้งหมด** (placeholder ของ `takkub done`, ข้อความตอน blocked, output template ของ qa) — cross-check โดย codex ทีละบรรทัดครบ 16 ไฟล์ พบจุดที่แปลเกิน 26 จุดแล้วคืนกลับเป็นไทย พร้อมแก้คำแปลที่ทำให้ความหมายเพี้ยน 2 จุด


## [1.0.66] - 2026-08-16

### Fixed (แก้)

**pane ที่ auth ไม่ผ่านไม่เคย degrade เป็น claude (#269)**
- role ที่ provider ล็อกอินไม่ผ่าน (เคสจริง: qa/gemini-agy ล้ม 3 รอบติด) **ไม่เคยถูก degrade เป็น claude substitute เลย** ทั้งที่ backend/frontend ในเซสชันเดียวกันบนเครื่องเดียวกัน degrade ได้ปกติ → QA gate ค้างทั้งที่งาน dev เสร็จหมด และไม่มี workaround นอกจากให้ผู้ใช้ไปล็อกอินเอง
- **root cause:** จุดเดียวในระบบที่แตะ `provider_override` (คือ degrade) คือ no-content watchdog ที่เฝ้าว่า pane ไม่พ่นอะไรออกมาเลย — แต่ pane ที่ติด auth **พ่นข้อความ error ออกมา** ซึ่งนับเป็น "content" watchdog จึงไม่มีวันเจอเคสนี้ และไม่มีทางไปถึงโค้ด degrade · backend/frontend ที่ degrade ได้เพราะล้มด้วยอาการ no-content จริงๆ คนละอาการกัน
- แยก `_recover_auth_failed_pane` ออกมา **degrade ทันทีตั้งแต่ครั้งแรกโดยไม่ retry ก่อน** (ต่างจาก no-content ที่ retry ก่อน) เพราะกำแพง login ไม่หายเอง · close+respawn+degrade ถูก extract เป็น `_recover_broken_pane` ให้ทั้งสอง path ใช้ร่วมกัน
- ครึ่งหลังของ #269 (`takkub list` โชว์ working ทั้งที่ pane ไม่เคยถึง ready prompt) ถูกคุมแล้วโดย `login-required` tier ของ #263 ใน 1.0.65


## [1.0.65] - 2026-08-16

รอบต่อเนื่องจาก 1.0.64 ในวันเดียวกัน — ปิดสองใบที่ค้างไว้เพราะรอบก่อนทำได้ไม่ครบ

### Fixed (แก้)

**สถานะ pane มีแหล่งความจริงเดียว (#263)**
- เดิม `takkub list`/`status` เอาสถานะมาจาก 3 ที่ที่เดินแยกกัน: `pane.state` ที่ orchestrator ประกาศเองตอน dispatch · ready marker ที่ scrape จากหน้าจอ · progress clock — ทั้งสามขัดกันเองได้และขัดจริง (gemini ขึ้น "working" ทั้งที่ค้าง "Signing in..." และ task ไม่เคยถูกส่ง · codex ขึ้น "active" ทั้งที่จอโชว์ "Working (esc to interrupt)" · kimi ขึ้น "active" ทั้งที่ค้างหน้า `/login`)
- เพิ่ม `display_state` ที่ derive จากทั้งสามแหล่งด้วยลำดับความสำคัญที่เขียนไว้ชัด (จอชนะ label ที่ประกาศเองเสมอ): **login-required → booting → waiting-delivery → busy → ค่าเดิม** · เป็น key ใหม่แบบ additive ของเดิมทุกที่ที่อ่าน `state` จึงไม่พัง
- provider ที่ marker ยัง calibrate ไม่ได้ แสดง unknown อย่างซื่อสัตย์ ไม่ fallback เป็น label ที่ดูมั่นใจ

### Added (ของใหม่)

**subagent mode (#268)**
- `takkub assign --mode pane|subagent` — งานรูปทรง scan/audit/หาของ/fan-out เยอะๆ รันเป็น subagent ในโปรเซสเดิมได้ ไม่ต้องเปิด pane ใหม่ จึงไม่ต้องรอ provider บูต และไม่เจอบั๊กตระกูล delivery เลย (#254/#255/#256/#257/#26/#144)
- **default = `pane` พฤติกรรมเดิมไม่เปลี่ยน** · `--mode subagent` ใช้ร่วมกับ `--model` ไม่ได้ (subagent ใช้ provider/model ของ parent เสมอ จึงแทน cross-check ต่างโมเดลไม่ได้ — เขียนข้อจำกัดนี้ไว้ในเอกสารแล้ว) และใช้กับ `--plan` ไม่ได้
- shard cap: 20 สำหรับ subagent (pane ยังคง 8) · ผลลัพธ์เข้าท่อ `takkub subagent-done` เพื่อให้ ledger/inbox/wait เห็นเหมือน pane ปกติ
- `routing_planner` แนะนำโหมดให้เมื่อเจอรูปทรงงานที่เข้าข่าย (เป็นข้อเสนอ Lead ตัดสินเอง)
- ปรับกฎ "ห้าม spawn subagent" ทั้งระบบให้เป็นเงื่อนไขเดียวกัน — **"ห้าม spawn เอง เว้นแต่ Lead สั่งด้วย `--mode subagent`"** ครบทุกจุด (role file ทุกใบ, prompt builder, guard, เอกสาร) เพื่อไม่ให้ teammate ได้รับคำสั่งขัดกันเองในเทิร์นเดียว


### Added

- `takkub assign --mode pane|subagent` (#268): ค่าเริ่มต้นยังเป็น pane; งาน scan/audit/search/triage/fan-out เลือก native subagent provider เดียวกับ Lead ได้โดยไม่เปิด pane และปิดงานผ่าน `subagent-done` เข้าสู่ ledger/inbox/wait เดิม. โหมดนี้ไม่ใช่ cross-model/cross-provider verification.

## [1.0.64] - 2026-08-16

รอบ **"cockpit เลิกโกหก Lead + ลดค่า token ต่อ pane"** — วันเดียวปิด 16 issue (#251-#266) ที่เกือบทั้งหมดโผล่มาจากการใช้งานจริงเช้าวันนั้น เริ่มจาก remote-control ที่ดับเองทุกคืน แล้วสาวไปเจอตระกูลบั๊ก "สัญญาณที่ดูน่าเชื่อถือแต่ไม่จริง" อีกเป็นพวง

### Fixed (แก้)

**remote-control ตายทุกเช้า (#252, #260)**
- idle-expire (4 ชม.) เคย `stop()` เซิร์ฟเวอร์+tunnel แล้ว **เขียน `enabled=false` ลงดิสก์** ทำให้เปิด cockpit ใหม่ remote ไม่กลับมาเอง และ re-enable ยัง mint `secret_path`/`token` ใหม่ทุกครั้ง = ต้องสแกน QR ใหม่ทุกเช้า · ตอนนี้แยก **auto-suspend** (พักเอง เก็บ pairing เดิม กลับมาเองตอนเปิด cockpit ใหม่) ออกจาก **Disable ที่ผู้ใช้กดเอง** (revoke pairing ทิ้ง เพื่อเคสมือถือหาย) + `idle_expire_min` ตั้งค่าได้ใน Settings (0 = ปิด)
- PWA เคยขึ้น chip **"Online" ทั้งที่ tunnel ล่ม** เพราะ `apiFetch` ถือว่า response ที่ resolve = ติดต่อได้ · ตอนนี้แยก 5xx ที่เป็น error page ของ edge (Cloudflare 530 → Offline + บอกว่า cockpit ปิด remote อยู่) ออกจาก 504 JSON ของ cockpit เอง (bridge timeout → ยัง Online แต่บอกว่าตอบช้า)

**สัญญาณที่โกหก Lead (#253, #258, #259, #262, #263, #265, #266)**
- `takkub wait` **resolve ด้วย done event เก่า** ทำให้ Lead เชื่อว่างานเสร็จแล้วทั้งที่ pane ยังทำอยู่ → commit/สรุปงานที่ยังไม่เสร็จ · แก้โดยยกพื้นความสดด้วย `assign_ts` ของ role นั้น event เก่าจึงชนะ assignment ปัจจุบันไม่ได้อีก (#262)
- `wait` เคยหูหนวกกับทุกอย่างที่ไม่ใช่ role ที่ตัวเองเฝ้า ตอนนี้ตื่นเมื่อมี blocking report จาก role อื่น (#253) · จาก role ที่เฝ้าเองแต่ไม่ใช่ done/FAILED เช่น `[delivery-unconfirmed]` (#259) · และ **เมื่อเจ้าของพิมพ์ข้อความใหม่เข้ามา** (#265) ซึ่งเดิมต้องรอจนครบ timeout 30 นาที
- delivery ที่ถูก cancel แล้วยัง **paste ซ้ำทับ composer** ได้ เพราะ path repaste ไม่ได้แนบ validator (#258)
- notice ถูกส่งถึง Lead โดยไม่เช็คว่ายังจริงอยู่ไหม → Lead ได้แต่ "ข่าวเก่า" (worktree ที่ commit ไปแล้ว, pane ที่ปิดไปแล้ว) ตอนนี้ re-validate ก่อน flush + ติดเวลาเกิดเหตุ (#266)
- สถานะ pane เคยมาจาก 3 แหล่งที่ขัดกันเอง — เพิ่ม flag `delivery_unconfirmed` ให้ `takkub list` บอกได้ว่า "ยังส่งงานไม่ถึง" แทนที่จะขึ้น working ลอยๆ (#263 บางส่วน)

**งานส่งไม่ถึง pane (#254, #255, #256, #257)**
- pane ที่ค้างเฟส boot (codex โหลด MCP) เคยเงียบยาวถึง 30 นาทีเพราะ spinner ทำให้ busy-wait ต่ออายุตัวเอง ตอนนี้ยิง `[delivery-boot-stall]` ที่ ~110 วินาที พร้อมบอกวิธีแก้ (#254)
- เพิ่ม `takkub task cancel --role` + `takkub send` ยกเลิก delivery ค้างให้อัตโนมัติ + `expire_stale()` ที่เดิมเป็น dead code และ scope ผิด (จะกวาด delivery ที่ teammate กำลังทำงานจริงอยู่) (#255)
- gemini/agy ขึ้น auth-failure หลอกทุก cold start เพราะ banner ของมันพิมพ์ "You are currently not signed in." เอง — ย้ายไปเป็น transient marker ที่มี grace คุม (#256)
- kimi ไม่มี ready marker เลย (`ready_rules=()`) ทำให้ task **ไม่เคยถูกส่งถึง** — ใส่ marker ที่ capture จาก TUI จริง (#257)

**รายงาน "ไฟล์ที่แตะ" ผิด (#251, #261)**
- โหมด shared tree เคยรายงาน dirty ทั้งทรี รวมงานของ pane อื่นและไฟล์ค้างเก่า · ตอนนี้ snapshot dirty path + mtime/size ตอน assign แล้วเทียบตอน done · probe ล้มเหลว = แสดง "ตรวจไม่ได้" ไม่ใช่แกล้งบอกว่าสะอาด (#251)
- `?? dir/` ที่ git ยุบมา ถูกขยายเป็นระดับไฟล์ด้วย `-uall` ที่ scope เฉพาะโฟลเดอร์นั้น (cap 2000 entry + fallback) เพื่อไม่ให้ไฟล์ที่แก้ลึกในโฟลเดอร์ untracked หลุดรายงาน (#261)

### Added (ของใหม่)

- **กันกดปิด pane ผิด** — กด X บนหัว pane หรือบนแท็บ ต้องยืนยันก่อน โดยบอกว่า role ไหน กำลังทำงานอยู่ไหม และมีไฟล์ที่ยังไม่ commit / commit ที่ยังไม่ merge อยู่เท่าไหร่ · default = ยกเลิก · **เส้นทางปิดอัตโนมัติทุกทางไม่ถูกแตะ** (CLI close, auto-close หลัง done, close-all, shutdown) เพื่อไม่ให้ automation ค้างรอคนกด
- **หลอดแสดงโควต้าในป็อปอัพ usage** — Claude 2 หลอด (5h/7d), Codex 1 หลอด · **provider ที่ไม่มีโควต้าจริง (OpenCode) ไม่มีหลอด** เพราะการวาดหลอดโดยไม่มีตัวหารคือการกุตัวเลข · ข้อมูลเก่า (stale) แสดงต่างจากข้อมูลสด

### Changed (เปลี่ยน)

- **token diet (#267)** — วัดจริงจาก session JSONL พบว่า `CLAUDE.md` ที่ root ถูก Claude Code auto-load เข้า**ทุก pane ทุก role ทุกเทิร์น** (6,728 token) ทั้งที่เนื้อหาส่วนใหญ่เป็นคู่มือ Lead เท่านั้น · ย้ายเนื้อหา Lead-only ไป `docs/lead/role-and-workflow.md` (ครบทุกหัวข้อ ไม่ลดเนื้อหา) เหลือ root CLAUDE.md **948 token** = ลด 5,780 token ต่อ pane ต่อเทิร์น
- `takkub wait` ลด cap `--timeout` จาก 2 ชั่วโมงเหลือ 30 นาที เพื่อไม่ให้ Lead เผลอ park ยาวโดยไม่มีจุดเช็คอิน (#253)
- installed build: rewrite path ของเอกสาร `docs/lead/*.md` ตามเข้าไปในตัวไฟล์ที่ ship ไปด้วย ไม่ใช่แค่ระดับบนสุด


## [1.0.63] - 2026-08-15

รอบ **"pane ค้างต้องรู้ตัวใน 1-2 นาที ไม่ใช่ 30 นาที"** — ปิด #247, #248, #249, #250 ต่อจากรอบ 1.0.62 เน้นเรื่องเดียว: สัญญาณที่ cockpit ใช้ตัดสินว่า pane "ยังทำงานอยู่" ต้องเป็นความคืบหน้าจริง ไม่ใช่แค่มีไบต์ไหลออกมา

### Fixed (แก้)

**สัญญาณ liveness ปลอม (#248, #247)**
- **pane ที่ค้างตั้งแต่วินาทีแรกยังถูกนับว่า "กำลังทำงาน" จนชน ceiling 1800 วินาที** — ต้นเหตุ: `_last_output_ts` ถูกประทับเวลาทุกครั้งที่มี **raw byte** เข้ามา ซึ่งรวม escape sequence ตอน terminal init กับ spinner ที่หมุนอยู่กับที่ด้วย pane ที่ค้างหน้า login หรือหน้าจอว่างจึงดู "มี output ตลอด" ตอนนี้แยก 2 สัญญาณออกจากกัน: `seconds_since_byte()` = มีไบต์ไหม กับ `seconds_since_output()` = **เนื้อหาบนจอเปลี่ยนจริงไหม** โดยเทียบ fingerprint ที่ตัด spinner glyph (braille / `◐◑◒◓` / `|/\-` เดี่ยวๆ) กับจุดไข่ปลาท้ายบรรทัดออกก่อน
- **auth fail-fast** — pane ที่ตกหล่นการล็อกอินเดิมต้องรอ busy-wait ceiling เต็ม 30 นาทีถึงจะรู้ ตอนนี้ตรวจได้ในไม่กี่วินาที แยก marker เป็น 2 ชั้น: **ชั้น error** (`not signed in`, `please sign in again`, …) กับ **ชั้น transient** (`signing in`, `verifying your account` — ของ gemini) ที่ต้องเงียบครบ grace 45 วินาทีก่อนถึงจะนับ · ทุกการตรวจ scope อยู่แค่ footer region ของจอ ไม่ใช่ทั้งหน้า เนื้อบทสนทนาจึงปนไม่ได้
- **ready prompt ชนะ auth marker เสมอ + ต้องเจอติดกัน 5 poll ถึงจะสรุป** — กันเคสที่คำว่า auth โผล่ในผลลัพธ์งานปกติ (เช่น log ของ API 401) แล้วถูกตัดสินว่า pane พัง · ด้วยเหตุผลเดียวกัน generic marker ถูกตัดจาก 12 เหลือ 4 ตัว ที่ตัดทิ้งคือคำที่ชนกับ output ของงาน dev ตรงๆ โดยเฉพาะ `not authenticated` ซึ่งเป็นข้อความ 401 default ของ FastAPI
- **no-content watchdog** — pane ที่ spawn แล้วไม่เคยมีเนื้อหาขึ้นจอเลยภายใน 75 วินาที (`TAKKUB_NO_CONTENT_WATCHDOG_SEC`) จะถูกกู้อัตโนมัติ **สูงสุด 2 ครั้ง** แล้วหยุด ไม่วน respawn ไม่รู้จบ · provider ที่ตายซ้ำจะ degrade ผ่าน `provider_override` (ค้างไว้ข้าม auto-respawn แต่ล้างเมื่อ spawn ใหม่จริง)
- **`takkub status` แยก `spawning` / `active` / `ready`** — เดิมทุกอย่างเป็น `active` ก้อนเดียว มองไม่ออกว่า pane เพิ่งเปิดหรือรอ input อยู่ (state อื่นไม่ถูกแตะ และตัวเทียบ `== "working"` ที่มีอยู่ยังทำงานเหมือนเดิม)

**`takkub wait` รอไม่จบ (#249)**
- **role ที่ไม่เคยถูก spawn ทำให้ `wait` ค้างจนหมด timeout** — เดิมคืน `pending` ตลอดเพราะหา pane ไม่เจอ ตอนนี้มี grace 15 วินาที แล้วสรุปเป็น verdict ใหม่ `gone` · pane ที่อยู่ในสถานะจบแล้ว (`empty`/`done`/`exited`/`error`) ก็ตัดสินทันทีไม่ต้องรอ + มี `cancel_wait()`
- **race 1: `wait` ตอบ `done` ให้กับงานที่ยังไม่เริ่ม** — `_wait_done_events` ไม่เคยถูกล้าง และ pane เพิ่งพลิกเป็น `working` ตอน **delivery** ไม่ใช่ตอน assign ลำดับ `assign` → `wait` จึงไปเจอ event ของรอบก่อนแล้วตอบว่าเสร็จแล้ว ตอนนี้ event ต้องมี `ts >= assign_ts` ของรอบปัจจุบันเท่านั้นถึงจะนับ
- **race 2: waiter ตัวที่ attach ได้ `err: wait session no longer active` แทนผลลัพธ์** — เจอจากของจริงตอนรันคืนนั้นเอง ตอนนี้ผลที่ resolve แล้วถูก echo ค้างไว้ 30 วินาทีให้ตัวที่มาทีหลังอ่านได้

**context ตอน spawn (#250)**
- **ทุก role ได้ guard block เหมือนกันหมดทั้งที่ใช้ไม่ได้** — dev-server hygiene กับ stale-file guard ถูกยัดเข้าไฟล์ role ของ `reviewer`/`gemini`/`codex`/`opencode`/`kimi`/`cursor`/`docs`/`analyst`/`security` ด้วย ทั้งที่ role พวกนี้ไม่ยกเซิร์ฟเวอร์และบางตัวไม่แก้ไฟล์เลย ตอนนี้ inject ตาม capability ผ่าน `role_needs_dev_server_guard()` / `role_needs_stale_file_guard()` · บล็อกที่เหมือนกันทุก role รวม 4,353 ตัวอักษร = 20-27% ของไฟล์ role ที่ staged

### Notes
- QA gate ผ่านแบบ **GO**: pytest 6527 passed / 7 skipped / 0 failed (670s), ruff check + format, `lint-imports` 25/25 contracts, depgraph fresh — รายงานเต็มที่ `docs/qa/gate-248-247-249-250.md`
- ต้อง **restart cockpit** ถึงจะได้ของทั้งหมดนี้
- detector ทั้งหมดในรอบนี้ทำงานกับทุก provider ผ่าน `provider_spec` (`auth_error_markers` / `auth_transient_markers` ต่อ provider) — ไม่มี claude-only shortcut เพิ่มใหม่

## [1.0.62] - 2026-08-15

รอบ **"cockpit หยุดโกหก Lead"** — ปิดครบ #225–#245 (15 ใบ) เน้นสามเรื่อง: สถานะที่รายงานต้องตรงกับความจริง, Lead ต้องมีเครื่องมือรอที่ใช้ได้จริง, และ pane ต้องไม่ค้างรอคนกดโดยไม่มีใครรู้

### Fixed (แก้)

**สถานะที่รายงานไม่ตรงความจริง**
- **`takkub status` บอก "working, progress 0s ago" ทั้งที่ pane ค้างรอคนกด permission มา 3 ชม.** (#236) — นาฬิกา progress นับ spinner frame กับการ redraw ของ dialog เป็น "ความคืบหน้า" และไม่มี detector สำหรับ approval dialog ของ Claude Code เอง (`1. Yes / 2. Yes, and don't ask again / 3. No` ไม่มี `[y/N]` เลยไม่ match pattern ไหน) ตอนนี้ progress อ่านจากสัญญาณที่กรอง spinner ออกแล้ว และ `takkub status` ขึ้นบรรทัด `⛔ blocked:permission-prompt` แยกจาก state ปกติ · ⚠️ detector ยืนยันเฉพาะ Claude Code — provider อื่นยังเป็น known gap (#103)
- **pane หายจาก `takkub list` ก่อน report ถูกส่ง** (#225) — ฝั่ง desktop แก้ไปแล้วตั้งแต่ #163 แต่ `/api/activity` ของมือถืออ่าน pane ตรงๆ ไม่ผ่านทางเดียวกัน มือถือจึงยังเห็น pane หายก่อนเวลา ตอนนี้ไปทางเดียวกันแล้ว
- **delivery บอก "task ยังไม่ถึงมือ" ขัดกับ status ที่บอกว่า working** (#235) — assign ซ้ำสำหรับ role เดิมทำให้เกิด poll loop คู่ขนาน ตัวเก่าที่ถูกแทนที่แล้วยังยิงคำเตือนของตัวเองเข้า Lead ตอนนี้ loop ที่ถูก supersede จะเงียบทันที
- **worktree notice ประกาศ "N commit พร้อม merge" ทั้งที่งานจริงยังไม่ commit** (#244) — เกือบทำให้ merge ของเก่าแล้วปิด issue ทั้งที่ fix ยังไม่เข้า 2 ครั้งในคืนเดียว ตอนนี้เช็ค `git status --porcelain` + `merge-tree` เทียบ base ปัจจุบันก่อน ถ้าสกปรกจะขึ้น `⚠ ยังมี N ไฟล์ที่ยังไม่ commit` และไม่แสดงคำสั่ง merge ให้กดตาม
- **เลข issue ใน notice มาจากที่ agent พิมพ์เอง ซึ่งพิมพ์ผิดได้** (#244) — เคสจริง: report พาดหัวว่า "#234" ทั้งที่แก้ #229 ตอนนี้ `[ref #N]` คำนวณจาก assign spec ต้นฉบับที่ Lead ส่งไปเอง
- **done report ถูกส่งไปโผล่ผิด pane หลัง respawn** (#228) — queue เก็บ notice เป็น string เปล่าไม่มี pane identity ผูกไว้ ตอนนี้ผูก pane token กับทุก tier แล้ว re-check ตอนส่งจริง mismatch จะขึ้น banner ⚠ unverified origin แทนที่จะส่งเงียบๆ

**Lead ไม่มีเครื่องมือที่ควรมี**
- **`takkub wait [--role R] [--timeout S]`** (#242) — ของใหม่ บล็อกจนกว่า done/FAILED report **ถึง Lead จริง** ไม่ใช่แค่ pane หายจาก list · timeout บังคับเสมอ + ตอน timeout บอกเหตุผลรายตัว (working / stalled / ติด tty prompt / report ค้างคิว / ไม่เคย spawn) · waiter ตัวที่ 2 จะ attach เข้าตัวเดิม ไม่มีทางกองซ้อน (เคสจริง: loop เขียนมือค้างสะสม 6 ตัวพร้อมกัน)
- **`takkub inbox [--role R]`** (#231) — อ่านเนื้อ report ที่ค้างคิวได้จริง ไม่ใช่เห็นแค่ป้าย "queued"
- **`takkub progress "<msg>"`** (#234) — รายงานความคืบหน้ากลางงานโดยไม่ปิด pane (เดิมมีแต่ `done` ซึ่งจบ pane ทิ้ง) + `close()` เตือน Lead ก่อนฆ่า subprocess ที่ยังทำงานอยู่
- **digest เป็นตาราง fact ที่ cockpit คำนวณเอง** (#245) — verdict · ref · branch · commit ที่นำหน้า base · ไฟล์ที่ยังไม่ commit · merge สะอาดไหม · ไฟล์ที่แตะ · path ไฟล์เต็ม · คำนวณไม่ได้จะบอก "ตรวจไม่ได้" ไม่ใช่ `0` ที่หลอกตา
- **digest ส่งซ้ำ/เวลาเพี้ยน/ตัดกลางประโยค** (#241) — dedup กับ tier อื่นแล้ว, ใช้เวลาที่ report เกิดจริง, ตัดที่ขอบคำ

**pane ค้างโดยไม่มีใครรู้**
- **teammate เดินไปชนคำสั่งที่ติด permission gate แล้วค้างรอคนกด** (#243) — โหมดปล่อยรันข้ามคืนจะหยุดทั้ง wave โดยไม่มีสัญญาณ ตอนนี้อ่าน `.claude/settings.json` → `permissions.ask` **สดตอน spawn** แล้วฉีดรายการคำสั่งที่ติด gate + ทางเลือกที่ไม่ติด gate + คำสั่งให้รายงาน FAILED แทนการรอ เข้าไปในทุก pane (ไม่ hardcode ลงไฟล์ role เพราะจะ drift) · provider อื่นได้หมายเหตุระบุ gap แทน (#103)
- **assign ค้างรอ response ไม่มีขอบเขต + resend งานที่ทำเสร็จไปแล้วตอน restart** (#233, #230)

**ประสิทธิภาพ / ความถูกต้อง**
- **UI ค้างเป็นจังหวะ 1.5-1.7 วินาที** (#229) — `notify._resync()` ยิง `pathlib.glob` แบบ recursive stat ของทุก project **ทุก tick 200ms** บน Qt main thread · วัดจริง 20 project/50 tick: claude 1000 calls/1229ms → **0 calls/4.71ms** · provider ที่ไม่มี session uuid (gemini/codex) ยัง re-resolve ต่อแบบ throttle 5s ไม่ใช่หยุดถาวร (ไม่งั้น Lead ที่เป็น gemini จะ tail ไฟล์แรกค้างตลอด)
- **cockpit issue ไม่เคยขึ้น GitHub เลยสักใบ** (#237) — `REPO_ROOT` ชี้ไปโฟลเดอร์ติดตั้ง wheel (`venv\Lib`) ที่ไม่มี `.git` แล้ว fallback ลง local store เงียบ 100% กระทบทุกคนที่ติดตั้งแบบปกติ · ตอนนี้ไล่หา git checkout จริง (dev checkout → `AGENT_TAKKUB_COCKPIT_REPO` → `projects.json`) หาไม่เจอจะเตือนเสียงดังพร้อมวิธีแก้ และติดป้าย `(LOCAL ONLY — did not reach GitHub)`
- **resource classifier ตัดสินผิดเพราะอ่านประโยคห้ามเป็นคำสั่ง** (#240) — task spec ที่เขียนว่า "ห้ามรัน pip install" ถูกจัดเป็นงาน package-install แล้วโดนคิวจำกัดจนงานคู่ขนานกลายเป็นเรียงทีละตัว ตอนนี้ดู negation cue รายบรรทัด + Lead เห็นได้ว่าติดคิวเพราะอะไร (#232)
- **ลบ worktree ไม่สำเร็จบน Windows path ยาว** (#226, #227) — long-path-safe delete + ไม่รายงานว่า "เก็บไว้" ทั้งที่ลบไปครึ่งทางแล้ว
- **guard test มองไม่เห็น subprocess ที่ import แบบ alias** (#238) + **CI แดงจาก hardcode path** (#239)

### Notes
- ต้อง **restart cockpit** ถึงจะได้ของทั้งหมดนี้ — โค้ดใหม่ไม่มีผลกับ instance ที่รันค้างอยู่

## [1.0.61] - 2026-08-15

รอบเก็บบั๊กใหญ่ของ **remote/PWA บนมือถือ** + เสถียรภาพ cockpit ตามที่ user รายงานหลังปล่อย 1.0.60 (ปิดครบ #193–#206)

### Fixed (แก้)

**Remote / PWA บนมือถือ**
- **dev กับ prod cockpit แย่ง config remote กันจนต่อไม่ติด** (#193) — ทั้งสอง instance เขียน/อ่าน `remote.json` ตัวเดียวกันและชน port 9999 ทำให้ token/secret path ของอีกฝั่งถูกทับ มือถือจึงต่อไปเจอ instance ผิดตัวหรือไม่ติดเลย ตอนนี้แยก config ตาม cockpit จริง (dev/prod คนละไฟล์คนละ port) พร้อมโชว์ port/hostname ที่ใช้อยู่ให้เห็นชัด
- **ปิด cockpit แล้ว tunnel ยังไม่ดับ** (#197) — cloudflared ค้างเป็น orphan ทำให้ URL เดิมยังตอบอยู่ทั้งที่แอปปิดไปแล้ว และรอบถัดไป spawn ทับกันจนสับสน ตอนนี้ปิดโปรแกรม = เก็บ tunnel ให้ตายตามเสมอ พร้อม reap ซากที่ค้างจากรอบก่อน
- **ต้องกรอกรหัสใหม่ทุกครั้ง** (#196) — session ของรหัสผ่านเก็บใน memory อย่างเดียว restart cockpit ทีเดียวหลุดหมด ตอนนี้ persist session (เก็บเฉพาะ hash ไม่เก็บรหัสจริง) มือถือจึงจำการล็อกอินข้ามการ restart ได้
- **หน้าแชทเด้งลงล่างสุดตลอดเวลาไล่อ่านโค้ด** (#198) — `showThinking()` บังคับ scroll ทุกครั้งที่มีข้อมูลใหม่ ตอนนี้ pin เฉพาะตอนที่อยู่ใกล้ล่างสุดจริง (ระยะ 48px) ถ้ากำลังอ่านย้อนอยู่จะไม่ถูกดึงลง และมีปุ่ม "ข้อความใหม่" ให้กดลงเองเมื่อพร้อม
- **หน้า Pulse ไม่บอกว่ามี pane ไหนเปิด/ทำงานอยู่** (#200) — แยก `PULSE_SHOW_TEAM` (ฝั่ง pull) ออกจาก `LEAD_ONLY_STREAM` (ฝั่ง push) หน้า Pulse จึงเห็นทุก pane ที่เปิดอยู่พร้อมสถานะ working/idle และ runtime รวม teammate ที่ idle ด้วย (provider-neutral ไม่ผูก claude)
- **หน้า usage ค้างไม่อัปเดต** (#203) — provider store อ่าน `~/.claude` ซึ่งเป็น snapshot เก่าค้างมา 23 วัน แทนที่จะอ่าน config dir ของ cockpit ที่รันอยู่จริง ตอนนี้ resolve ผ่าน active project + มี staleness badge บอกเมื่อข้อมูลเก่าเกิน 24 ชม.
- **usage แสดงแค่หน้าต่างเดียว** (#204) — ตอนนี้โชว์ครบทั้ง **5 ชม.** และ **7 วัน** เป็นคนละแถว แต่ละแถวมี % และเวลานับถอยหลังจน reset ของตัวเอง · window ที่ไม่มีข้อมูลแสดง `—` (ไม่ใช่ `0%`) · codex แสดง primary/secondary แยกกัน

**เสถียรภาพ cockpit**
- **main thread ค้าง 0.9–2.5 วินาทีซ้ำๆ** (#194) — อ่านไฟล์/สถานะแบบ blocking บน GUI thread ทำให้หน้าจอสะดุดเป็นจังหวะ ย้ายออกจาก main thread แล้ว
- **`resource_gate_block` ยิงซ้ำทุกวินาที** (#195) — heavy_project_limit log ท่วม `events.log` 1 Hz ตอนนี้ throttle แล้ว
- **backoff กินสล็อตที่ว่างแล้ว** (#201) — ปล่อย slot ไปแล้วแต่ task ที่รออยู่ยังติด backoff schedule เดิม (1/2/5/15 วิ) จึงไม่ยอมเข้าทันที แก้ด้วย capacity-epoch invalidation: พอมี capacity เพิ่ม ให้ล้าง backoff ที่ค้างอยู่ทิ้ง
- **tripwire "Open-With dialog" ตรวจจับตัวเอง** (#199) — pane ที่พิมพ์ชื่อ dialog ลงใน output ทำให้ tripwire เข้าใจผิดว่าเจอ dialog จริง ตอนนี้กัน self-match แล้ว
- **worktree pane ไป repoint editable install ของ repo หลัก** (#202) — pane ใน worktree รัน `pip install -e .` ทับ `.pth` ของ venv ที่ใช้ร่วมกัน ทำให้ instance อื่นชี้ไป worktree ที่กำลังจะถูกลบ แก้สองชั้น: `pane_guard` บล็อก `pip install -e` ทุก role + role file เขียนกำกับ และตัวซ่อม `.pth` ที่ค้างใช้ interpreter ของ venv repo เองเสมอ (ไม่ใช่ `sys.executable`)
- **`UnicodeDecodeError` ฆ่า reader thread เงียบๆ บน Windows locale ไทย** (#205) — `subprocess` text mode ไม่ระบุ `encoding=` จึงตกไปใช้ cp874 ของเครื่อง เจอ byte ที่ decode ไม่ได้แล้ว thread ตายทิ้ง output หายเงียบ (ไม่ raise ให้ caller จับได้) แก้ครบ 23 จุด (`encoding="utf-8", errors="replace"`) + guard test กันย้อนกลับ
- **guard test ของ #205 หลวมเกินไป** (#206) — เดิมเช็คแค่ว่ามี `encoding=`/`errors=` ไม่ได้เช็คค่า ทำให้ `errors="strict"` ผ่านฉลุยทั้งที่เป็นเคสที่ห้ามใช้ ตอนนี้บังคับค่าตรงตัว (`"utf-8"` / `"replace"`) · พร้อมแก้ต้นเหตุจริงของเทสต์ socket ที่ flaky: `/api/lead/upload` ตอบ 403 โดยไม่อ่าน body ทิ้งก่อนปิด socket ทำให้ client ฝั่ง Windows โดน RST เป็น `WinError 10053` — เพิ่ม `_drain_request_body()` แก้ที่โค้ดจริง ไม่ใช่ skip เทสต์

### Docs (เอกสาร)
- gate report 3 รอบ: `docs/qa/2026-08-14-gate-remote-perf-wave.md` (#193–#201, รอบแรก NO-GO แล้วแก้จน GO), `docs/qa/2026-08-14-gate-wave2-202-203-204.md`, `docs/qa/2026-08-14-gate-wave3-205.md`
- audit เชิงลึกรายเรื่องใน `docs/audit/2026-08-14-*.md`

ยืนยันด้วย `pytest` เต็มชุด (6189 passed, 7 skipped) ที่ gate สุดท้าย + targeted 213 tests หลัง merge #206

## [1.0.60] - 2026-08-14

### Added (เพิ่ม)
- **Performance & Reliability v2** — ชุดปรับความเสถียร/ประสิทธิภาพรอบใหญ่ของ cockpit เอง:
  - **task-delivery guard รอบใหม่** — ผูก identity/session ของ task ให้แน่นขึ้นพร้อม TTL + single-flight กันส่งงานซ้ำซ้อนหรือส่งผิด pane
  - **resource governor** — รับงานใหม่โดยดู CPU/RAM ของเครื่องจริงก่อน (admission control) พร้อมคิวรอที่ยุติธรรม ไม่ปล่อยให้ pane ใหม่แย่งทรัพยากรจน pane เดิมสะดุด
  - **PTY writer คิวเขียนแบบมี priority + batch การ render terminal** — ลดอาการหน้าจอกระตุกเวลามีหลาย pane เขียน output พร้อมกัน
  - **Windows Job Object** — ผูก process ownership ของแต่ละ pane เข้ากับ job object จริง ปิด pane หรือปิดแอปแล้ว process ลูกที่ค้างถูก kill ตามไปด้วยเสมอ ไม่ทิ้งซาก
  - **Performance Settings** — โปรไฟล์ให้เลือก Safe / Balanced / Maximum ปรับพฤติกรรม resource governor ตามเครื่อง
  - **Health UI chip** แบบ live แสดงสถานะ resource governor ให้เห็นสดๆ
  - **completion-notice dedupe** ที่ทนต่อการ restart/crash (durable) กันแจ้งเตือนงานเสร็จซ้ำ
  - **Token Meter รู้จัก Lead จริง** — resolve provider จาก pane Lead ที่ active จริงตอนนั้น แทนที่จะเดาจาก config เฉยๆ
  - เอกสารประกอบอยู่ที่ `docs/performance-reliability.md` (คู่มือใช้งานจริง), `docs/performance-reliability-v2-implementation-report.md`, `docs/performance-reliability-v2-traceability.md`, `docs/performance-reliability-v2-adversarial-audit.md`

### Fixed (แก้)
- **stats chip ของ Performance Health ไปนั่งอยู่บน header กลางจอ** — ย้ายมาไว้มุมของแต่ละ tab เคียงข้าง Token Meter แทน (container เดียวกัน mount/remount/teardown พร้อมกันตอนสลับ/ปิด tab) ไม่ปะปนกับ project อื่นที่เปิดอยู่คนละ tab
- **Token Meter โหมดย่อของ Claude อ่านค่าเปอร์เซ็นต์ผิดหน้าต่าง** — เดิมเลือกโชว์ตัวไหนก็ได้ระหว่าง 5 ชั่วโมงกับ 7 วันแล้วแต่ว่าตัวไหนเปอร์เซ็นต์สูงกว่า ทำให้บางทีโชว์ 7 วันทั้งที่ user อยากรู้ short window ตอนนี้ fix ให้อ่านเฉพาะหน้าต่าง 5 ชั่วโมงเสมอ (ทั้งเปอร์เซ็นต์และเวลานับถอยหลังจน reset)

ยืนยันด้วย `pytest` เต็มชุด (5820 passed, 7 skipped, 0 failed) และ `takkub doctor --live` เขียวทั้งหมด

## [1.0.59] - 2026-08-14

### Fixed (แก้)
- **proactive idle compact ยิง `/compact` ซ้ำทุก ~27 นาทีบน pane ที่ idle จริง** — compaction ที่ watchdog ยิงเองทำให้ pane หลุดออกจาก ready prompt ชั่วคราว ซึ่งถูกตีความว่า "มีงานใหม่เข้ามา" แล้วรีเซ็ตตัวจับเวลา idle พอ compact เสร็จกลับมา ready จึงเริ่มนับ idle episode ใหม่ทั้งที่ transcript ไม่มีอะไรเพิ่มเลย วนซ้ำแบบนี้ไม่รู้จบ (หลักฐาน `runtime/events.log` ห่างกันพอดี ~27 นาทีซ้ำหลายรอบ) — กลับหัวเจตนาของ #161 เดิม (ตั้งใจจะประหยัด token ตอน resume แต่กลายเป็นเผาเงินซ้ำด้วยการ compact เปล่าๆ ทุกครั้ง) ตอนนี้ทำให้ busy stretch ของการ compact ตัวเองโปร่งใสต่อ idle episode เดิม พร้อม ceiling กันค้างกรณีงานจริงแทรกเข้ามาก่อน (#190)
- **`auto_issue_capture` ยิง GitHub issue ขึ้น repo สาธารณะจาก process ที่ไม่ใช่ cockpit จริงได้** — `app.py` ติดตั้ง exception hook ทันทีที่ import module ซึ่งครอบคลุมทุก process ที่ import `agent_takkub` รวมถึง `pytest` ด้วย เกิดขึ้นจริงแล้วครั้งหนึ่ง (background pytest โดน kill ระหว่าง flush stdout แล้วโดน route เข้า capture) เพิ่ม guard ปิดการยิง issue อัตโนมัติเมื่อรันอยู่ใน pytest/CI (#188)
- **`takkub worktree clean --force` ลบ branch ของ pane ที่ยังมีชีวิต + ลบ branch ทั้งที่ลบ worktree ไม่สำเร็จ (ไม่ atomic)** — เกิดขึ้นจริงแล้วครั้งหนึ่ง: pane ที่เพิ่ง spawn ยังถือ worktree อยู่ Windows file lock ทำให้ `git worktree remove` ล้มเหลว แต่ `branch -D` รันต่อไปอีก 2 บรรทัดถัดมาโดยไม่เช็คผลลัพธ์ก่อน branch จึงหายไปทั้งที่ worktree ยังลบไม่สำเร็จ ตอนนี้ `branch -D` รันเฉพาะตอน remove สำเร็จเท่านั้น (ตรงกับ pattern ที่ `safe_remove()`/`merge_isolated()` ใช้อยู่แล้ว) และเพิ่ม live-pane guard: worktree ที่ pane ที่ยังมีชีวิตถืออยู่จะถูกข้ามเสมอไม่ว่าจะใส่ `--force` หรือไม่ ไม่มี bypass flag ใดๆ (#187)
- **gemini(agy) trust modal ทำให้ task หายเงียบ** — สาเหตุจริง (ไม่ใช่สมมติฐานเดิมเรื่อง worktree path) คือถ้อยคำ: agy เขียนปุ่มยืนยันว่า `enter Confirm` โดยไม่มีคำว่า `to` แต่ตัวตรวจจับเดิม match แบบ exact substring `"enter to confirm"` เป๊ะๆ จึงไม่เคย fire ให้ agy เลย `_auto_trust` เลยไม่เคยกด Enter — แก้ด้วย regex ที่ยอมรับได้ทั้ง 2 แบบ พร้อมเพิ่ม state ใหม่ `delivery-blocked-prompt` ที่เตือน Lead ทันทีตั้งแต่ poll แรกที่เจอ แทนที่จะเงียบไปได้นานถึง 30 นาทีเหมือนเดิม (ถูกกลืนเข้า busy-wait ปกติ) และเลิก blind-paste งานลงบน modal ที่ยังค้างอยู่ (#186)
- **`takkub list` โชว์ชื่อ project เป็น basename ของ worktree** — pane ที่ spawn เข้า git worktree เห็นหัวข้อเป็นชื่อ worktree เอง (เช่น `dev · frontend-1786615682`) แทนที่จะเป็นชื่อ project จริง (`dev · agent-takkub`) ทำให้ Lead เข้าใจผิดว่าคุมได้แค่บางส่วนของทีม ตอนนี้ `instance_identity_label()` ใช้ `TAKKUB_PROJECT` (env ที่ orchestrator stamp ให้ทุก pane) ก่อนเสมอ เหลือ fallback ไปที่ basename เฉพาะ terminal ที่เรียกเองนอกระบบเท่านั้น (#185)
- **มือถือเปิดแชท Lead แล้วเจอจอว่างเงียบๆ ไม่บอกสาเหตุ** — ตอนนี้แยกแยะได้ 3 กรณีและโชว์เหตุผลเป็นข้อความแทนคำว่า "ยังไม่มีข้อความ" เฉยๆ: provider ไม่รองรับ remote history (opencode/kimi/cursor), Lead ยังไม่มี session_uuid บันทึกไว้, และมี session_uuid แต่หา transcript ไม่เจอ (เช่น session drift จากการ `/resume` บนเดสก์ท็อปเอง) — ครอบคลุมทุก provider ด้วย classifier ตัวเดียวกันที่ `takkub doctor --live` ใช้อยู่แล้ว ไม่มี shortcut เฉพาะ claude และไม่ได้กลับไปเดา transcript ล่าสุดแบบเดิม (ตั้งใจตัดออกไปแล้วเพราะเคยทำให้ resume ผิด session) พร้อมโชว์ version ของ cockpit บนหน้าจอ usage ของมือถือ เพื่อให้เช็คได้เองว่าติด build เก่าอยู่หรือเปล่า (#192)
- **#177 ปิดแล้ว** — เดิมสงสัยว่า Playwright MCP ต่อไม่ติดบน pane ที่ spawn ผ่าน `qa --plan --shards` เพราะ policy deny-by-default บน role ที่มี suffix ตัด hypothesis นั้นทิ้งได้ขาด (ทุก call site ส่ง base role เสมอ เป็นไปไม่ได้ทาง architecture ที่จะโดน deny) ยืนยันด้วย live repro จริง 2 รอบ — `--shards 2` (2/2 connect) และ `--shards 3` (3/3 connect) รวม 5 shard pane ต่อ Playwright MCP ได้ครบทุกตัว เปิดหน้าเว็บอ่าน title สำเร็จ ไม่มี error เลยสักตัว

### Changed (เปลี่ยน)
- **architecture guardrail (`lint-imports` + depgraph freshness) บังคับใน CI ทั้ง 3 OS แล้ว** — เดิมมีแค่ pre-commit hook ฝั่ง local เท่านั้นที่เช็ค ทำให้ commit ที่ใช้ `--no-verify` หรือ merge ผ่านหน้าเว็บ GitHub ตรงๆ ลอดผ่านไปได้โดยไม่มีใครเช็ค architecture boundary เลย พ่วงแก้ pre-commit hook ทั้ง 2 ตัวที่ hardcode path แบบ Windows-only ให้ทำงานบน macOS/Linux venv ได้ด้วย
- **depgraph freshness เปลี่ยนเป็นโหมด `--check` เทียบใน memory** — เดิม regenerate ไฟล์จริงแล้ว `git diff --exit-code` ซึ่งจะแดงพร้อมกันทั้ง 3 OS ทันทีที่ `grimp` ออกเวอร์ชันใหม่ (provenance field เปลี่ยนแม้ graph จริงไม่เปลี่ยน) และมี CRLF flicker กวนใจ qa ตอนนี้ diff เทียบเฉพาะ field ที่มีความหมายจริง ไม่แตะไฟล์บน disk เลย พร้อม pin `grimp>=3.14,<4` กันเวอร์ชันใหม่เปลี่ยน semantics แบบเงียบๆ อีก
- **security hardening 3 จุด** — `alt` attribute ของรูปที่แปะผ่าน markdown ไม่ escape มาก่อน ทำให้ `"` หลุดออกไปแทรก attribute เพิ่มใน `<img>` ได้ (defense-in-depth เพราะ `style-src` ยัง allow unsafe-inline อยู่), caption จากรูปที่อัปโหลดผ่าน remote ไม่กรอง control byte ทำให้ `\x03`/ANSI escape หลุดเข้าไปถึง PTY ของ Lead ได้ผ่าน `lead_say`, และไฟล์ manifest (`package.json`, `pyproject.toml`, lockfile ฯลฯ) ใน staging mirror ของ autoskills เคย hardlink ไปด้วย ทำให้แก้ไฟล์ staging เผลอไปเขียนทับไฟล์จริงของโปรเจคได้ — ทั้ง 3 จุดแก้แล้วพร้อม regression test
- **dead-code sweep 8 รายการ ~230 LOC** — รวม chip helper 4 ตัวที่กำพร้าตั้งแต่ toggle ถูกถอดไปเมื่อ 2026-08-13, compat shim/DTO ที่ไม่มีใครเรียกอีก 3 ตัว และ**โมดูล `claude_auth_dialog.py` ทั้งไฟล์** (ถูกแทนที่ด้วย Settings → Users tab ไปแล้ว ไม่มีใครเรียกที่ไหนเลย) ยืนยันทุกรายการด้วย grep ทั้ง repo ใหม่ก่อนลบ
- **README** — ตรวจทุกคำสั่ง/flag/ลิงก์เทียบกับ `cli.py` จริง ไม่พบ command หรือ flag ที่ตายแล้ว แก้ 1 จุดที่พลาด: ภาพหน้าจอ cockpit เคย pin อยู่ที่ tag `v1.0.5` เก่า (ปัจจุบันคือ 1.0.58) เปลี่ยนให้ชี้ `main` ให้ตรงกับภาพอื่นที่ใช้ `main` อยู่แล้ว

## [1.0.58] - 2026-08-13

### Added (เพิ่ม)
- **usage/limit ของทุก provider** — `provider_usage.py` เป็น abstraction กลาง + endpoint `GET /api/usage` + แถบบนหัวจอเดสก์ท็อป + การ์ดบน PWA มือถือ · claude/codex/gemini ดึงได้จริง (codex ยืนยันด้วยการยิง JSON-RPC สด) · opencode แยกเป็น `spend` คนละ field เพราะเป็นยอดที่มันนับเอง **ไม่ใช่โควต้า** · kimi/cursor แสดงว่าไม่รองรับตรงๆ · **ไม่มีสถานะไหนถูกแสดงเป็น 0%** ค่าที่ไม่มีคือ "—" เสมอ · remote อ่านจาก cache ที่เดสก์ท็อปดึงมาแล้วเท่านั้น ไม่ยิง provider เอง เพื่อไม่ให้มือถือกลายเป็นตัวเร่ง rate limit
- **autoskills bridge** — ปุ่ม "ดึง skill ตาม stack" ในหน้า Skill Catalog: สแกน stack ด้วย `autoskills --dry-run` → ให้ผู้ใช้ติ๊กเลือกเอง → ติดตั้งเฉพาะที่เลือก ทำงานบน worker thread ไม่บล็อก UI · ติดตั้งใน staging mirror ก่อน **skill ที่ไม่ได้เลือกไม่แตะดิสก์จริงเลย** · ตรวจจับ+กู้คืน skill เดิมที่ถูกเขียนทับ · ตรวจ symlink หลบหนีแบบ nested · **แสดงธงเตือนของ CLI เอง** (เช่น `(security check ⚠)`) และ skill ที่ติดธงจะไม่ถูกติ๊กไว้ล่วงหน้า
- **หน้า New Role ใหม่** — จัดเป็น 5 การ์ด (Identity/Placement/Tools/Skills/Instructions) + ช่องค้นหา skill + ป้ายบอกที่มา + hint ตำแหน่งบนกริด + ปุ่ม "เริ่มจากเทมเพลต" ที่ดึง `analyst`/`designer`/`docs`/`security` มาใช้ได้จริง (4 ไฟล์นี้เคยมีแต่ doc ไม่เคยถูกใช้)
- **knowledge base ต่อโปรเจค** — กลั่นข้อสรุปที่ใช้ซ้ำได้จาก done note ลง `runtime/knowledge/<project>.md` มีเพดาน FIFO (12KB/150 entry) ปิดได้ด้วย `TAKKUB_KNOWLEDGE_BASE=0` (#168)
- **`takkub task reconcile` / `task close`** — ล้าง ledger row ที่ค้างได้เอง พร้อม dry-run
- **`takkub doctor --live` หมวด `[remote-mirror]`** — วินิจฉัยทีละชั้นว่าทำไมมือถือไม่ขึ้นคำตอบ (provider / scanner / session_uuid / ไฟล์ transcript)

### Fixed (แก้)
- **หน้า New Role ล้นแนวนอนจนกรอกไม่ครบ** — `QCheckBox` ที่ยัด description ยาวลงไปโดยไม่ wrap ดันความกว้างฟอร์มไป 2405px ทำให้ช่อง **Label** และสวิตช์ **MCP+Plugins** ถูกดันหลุดจอ ผู้ใช้จึงเห็นหน้าที่ใช้งานไม่ได้จริง (วัดหลังแก้เหลือ 554px) · ตัวหนังสือซ้อนกันเพราะ `deleteLater()` ลบแบบ deferred แล้วชน reload รอบสองที่ยังไม่ทันถึง event loop
- **แถบ usage บนเดสก์ท็อปเคยแสดงตัวเลขที่กุขึ้นมา** สำหรับ codex/gemini/opencode/kimi/cursor — ลบทิ้งแล้วอ่านจาก store จริง พร้อมเทสกันของปลอมกลับมา
- **มือถือค้างสปินเนอร์เงียบๆ เมื่อ Lead ไม่ใช่ claude** — คำสั่งส่งถึงและ Lead ตอบแล้ว แต่ mirror อ่าน transcript ของ claude อย่างเดียว ตอนนี้ตอบกลับพร้อมเหตุผลทันที และติดธง gap ของ opencode/kimi/cursor ไว้ที่ `provider_spec.py` (#103)
- **ledger row ค้าง `working` ถาวร** เมื่อ cockpit ปิดทั้ง process → reconcile ตอน startup โดยไม่แตะ row ของ pane ที่ยังมีชีวิต (#166)
- **`takkub send --to <role>` ตอบ `unknown role` ทั้งที่ role มีจริง** แค่ pane ปิดไปแล้ว → แยกข้อความ 2 กรณีพร้อมบอกวิธีแก้ (#164)
- **done report แนบ evidence ของ role อื่น** — shared-dir scan รันให้ทุก role โดยไม่ scope ตอนนี้จำกัดเฉพาะ role ที่ทำงานกับภาพ (#165)
- **pane หายจาก `takkub list` ก่อน done report ถึง Lead** — `list/status` แสดงสถานะ `report queued` ให้เห็นแทนที่จะเงียบ (#163)
- **`takkub issue list` ทิ้ง backlog ในไฟล์ local** ทันทีที่ `gh` ใช้ได้ ทำให้ issue ที่บันทึกไว้หายจากสายตาทั้งหมด — ตอนนี้อ่านรวมทั้ง 2 แหล่งพร้อมเตือน (#174)
- **teammate pane รันคำสั่งฆ่าโปรเซสข้ามเครื่องได้** (`taskkill /IM`, `pkill`, `killall`, `Stop-Process -Name`) ซึ่งฆ่า pane อื่นทั้งเครื่อง → กัน 2 ชั้นทั้ง `pane_guard.py` และ prose ใน role file ครบทุกไฟล์ พร้อมเทสที่จับได้ถ้ามี role ใหม่ลืมใส่ (#169)
- **AttributeError ที่ `pty_session.py`** — race ระหว่าง reader thread กับ teardown thread บน `self._proc` (#179)
- **Playwright MCP ไม่ได้ตั้ง `--output-dir`** ทำให้ screenshot ไปตกใน temp dir ของ MCP (#178)
- **screenshot ที่ถ่ายพลาดไม่ถูกตรวจจับ** — เพิ่มการจับภาพซ้ำด้วย md5 นอกเหนือจากการเช็คขนาด/header เดิม (#182)
- **เทส 3 ตัวแดงเฉพาะบนเครื่อง dev** เพราะไปอ่าน `~/.takkub` จริงของคนรัน — isolate แล้ว

## [1.0.56] - 2026-08-13

### Fixed (แก้)
- **`assign --isolation worktree` ซ้ำที่ role name เดิม (ไม่ใส่ `#N`) ชนกันเงียบๆ** — pane identity ผูกกับ bare role name เฉยๆ ทำให้ call ที่สองไม่ได้ pane อิสระใหม่ แต่ไปทับ/ชน pane เดิม worktree ใหม่ที่สร้างไว้ไม่มีใครใช้จริง ตอนนี้ reject ทันทีทั้งใน `assign()` และ synchronous pre-check ก่อน ack (เดิม assign() reject แต่ return value ไม่เคยถูกส่งกลับ caller เลย) พร้อมบอกให้ใช้ `role#N` แทน (#162)
- **worktree ที่ pane รายงาน done โดยไม่มี commit เลยถูกลบทิ้งอัตโนมัติทันที** — งานสูญหายจริงแม้ไม่มีทางกู้คืน ตอนนี้ไม่ auto-delete อีกต่อไปไม่ว่า dirty หรือ clean แจ้ง Lead ดังๆ แทน cleanup ต้องสั่งเองผ่าน `takkub worktree clean` (#161)
- **role prompt ไม่เตือนต้นทุนโทเคนของรูปภาพ** — รูปถูกชาร์จตาม resolution (vision tiling) ไม่ใช่ byte เหมือนไฟล์ข้อความ เปิดรูปเดิมซ้ำหลายรอบ (mockup review) เคยทำให้ 2 pane ชน usage limit พร้อมกันในเทิร์นเดียว — เพิ่มคำเตือน + threshold ชัดเจน (>300KB หรือด้านยาว >1500px) ในทุก role prompt (#157)

## [1.0.55] - 2026-08-13

### Fixed (แก้)
- **gemini/agy pane spawn เด้ง Windows "Select an app to open 'mb'"** — npm ติดตั้ง mini-browser shim (`mb`) แบบ extensionless คู่กับ `mb.cmd`; Win32 SearchPathW เจอตัว extensionless ก่อนแล้วไม่มี associated app จึงเด้ง dialog — sanitize shim (rename เป็น `mb.sh`) + จัดลำดับ PATH ให้ `mb.cmd` ชนะเสมอ (#156)
- **Named tunnel (remote-control) เงียบ ไม่บอกสาเหตุตอนเชื่อมไม่ติด** — cloudflared เด้งตายทันทีถ้า credentials ผิด/ก็อปมาจากเครื่องอื่น แต่ระบบไม่เคยเช็คว่ารอดจริงไหม เห็น pairing URL เหมือนสำเร็จทั้งที่ tunnel ตายแล้ว — เพิ่ม post-spawn liveness check + capture error message จริงมาโชว์ พร้อมแนะนำสลับ Quick tunnel ได้ทันที; แก้คู่มือ headless-docker ที่สอน copy credentials ข้ามเครื่องแบบไม่ปลอดภัยด้วย
- **auto-resume ยอมแพ้แล้วทิ้งงานค้างเงียบๆ** — pane ชน usage limit ซ้ำจน auto-resume หยุดช่วย ข้อความเดิมบอกแค่ "หยุดแล้ว" ทั้งที่งานอาจเสร็จสมบูรณ์แล้วจริง — ตอนนี้ dump task ค้าง/output ท้าย pane/git-status ให้ดูก่อนตัดสินใจ discard หรือมอบงานใหม่ พร้อมเขียน recovery snapshot ลงดิสก์กันงานหายแม้ pane crash (#158)
- **shard fan-out ของ QA เขียนไฟล์รายงานทับกัน** — หลาย shard ที่ output path เดียวกันจากงาน `--shards N` จะทับกันเอง เหลือแค่ shard สุดท้าย — บังคับ suffix `.shard{N}` ต่อ shard อัตโนมัติ พร้อม post-hoc collision detector เตือนถ้า agent ไม่ทำตาม (#160)
- **evidence screenshot เสีย (ว่าง/เล็กผิดปกติ) หลุดผ่านไปได้โดยไม่มีใครรู้** — role รายงานว่าเก็บหลักฐานครบทั้งที่ไฟล์ภาพบางไฟล์ว่าง/ถ่ายพลาด — เพิ่ม size check + magic-byte sniff ตอน scan evidence, แสดงขนาดไฟล์ + flag ให้เห็นชัด (#159)
- **role list ไม่ตรงกันระหว่างหน้า "Providers & Roles" กับ "Role Overlap"** — `opencode`/`kimi`/`cursor` ไม่เคยมี Role registry entry ทั้งที่ provider config บังคับใช้จริงอยู่แล้ว และ custom role ที่มีแค่ไฟล์ `.md` ไม่มี registry row ก็หลุดจากหน้า Providers & Roles ไปด้วย — เพิ่ม entry ที่ขาด + self-heal orphan doc ตอน boot (#162)

### Added (เพิ่ม)
- **ลด token cost ตอน resume จาก prompt-cache TTL หมดอายุ** — pane ที่ idle นานข้าม TTL boundary (~1 ชม. ปกติ, ร่นเหลือ ~5 นาทีตอน account เข้า usage-overage) ต้องจ่าย cache-write เต็มก้อนของ context ที่สะสมไว้ทั้งหมด — เพิ่ม proactive `/compact` อัตโนมัติเมื่อ pane idle เกิน 25 นาที (Claude เท่านั้นตอนนี้) และ status-bar chip เตือนเมื่อ account เข้า usage-overage (#161)
- **Right-click "Restart Lead" บน project tab** — คลิกขวา tab ไหนก็ได้ (ไม่ต้อง active) แล้ว restart Lead ของ project นั้นได้เลย พร้อม confirm dialog ที่เตือนถ้ามี pane กำลังทำงานอยู่
- **วัดและลด boot-time token cost ต่อ pane spawn จริง** — พบ graft-usage-caveats block ซ้ำแบบ policy-blind ใน 7 ไฟล์ role .md แม้ role ที่ MCP policy ไม่มี graft ก็ยังจ่าย token เต็ม — extract เป็น block เดียว gate ด้วย MCP allowlist จริง ลดได้ -637 token/spawn สำหรับ backend/frontend/mobile พร้อมเพิ่มกฎวินัยโทเคนสั้นๆ (skip redundant reads/no speculative calls/route large output ออกจาก context) ในทุก role prompt

### Changed (เปลี่ยน)
- **บังคับปิด toggle Multi/rtk/Auto-resume** — เอา chip ออกจาก status bar แล้วตั้งเป็นค่าเปิดถาวรทุกเครื่อง (Plan Pro/Max ยังเลือกได้ตามเดิม เพราะ Pro-tier ต้อง pin โมเดล standard-context)

## [1.0.54] - 2026-08-12

### Fixed (แก้)
- **วางข้อความซ้ำ (double-paste) ใน terminal** — browser กับ xterm.js เขียนทับ helper textarea พร้อมกันตอน paste ทำให้ข้อความถูกส่งซ้ำ 2 รอบ (ขอบคุณ contributor `than-aa`, PR #153)
- **ชื่อ project/role ที่มีจุดเดียวใช้ไม่ได้** — เช่น `www.abc.com` ตอนนี้อนุญาตแล้ว ยังกัน path traversal เต็ม (`..`, จุดขึ้นต้น/ลงท้าย) เหมือนเดิม (PR #153)

### Chore
- Bump `ruff` 0.16.1 → 0.16.2 (bugfix, dependabot #155) — ปฏิเสธการขยาย Qt6 pin ที่ dependabot เสนอเพราะ Qt 6.11+ มี crash regression ที่ทราบอยู่แล้ว (`doctor.py::check_qt()`)
- Bump `github/codeql-action` 4.37.4 → 4.37.6 (dependabot #154)

## [1.0.53] - 2026-08-12

### Added (เพิ่ม)
- **Auto-issue-capture สำหรับ cockpit crash** — unhandled exception ในตัว cockpit เอง (sys.excepthook/threading.excepthook/unraisablehook) auto เปิด GitHub issue เข้า repo agent-takkub ให้อัตโนมัติ พร้อม dedup ต่อ signature 24 ชม. + rate-cap 5 อีชชู่/24 ชม. กัน crash-loop สแปม และ scrub home path + redact secret-shaped string ก่อนส่งเพราะ repo เป็น public
- **นโยบาย Lead auto-open cockpit self-bug** — Lead ทุกโปรเจคที่เจอ error ที่เป็นตัว cockpit เอง (ไม่ใช่ bug โปรเจค user) เปิด issue อัตโนมัติได้เลยไม่ต้องรอสั่ง (`CLAUDE.md`)

### Fixed (แก้)
- **Remote/mobile chat เด้งไปบนสุดแทนที่จะโชว์ข้อความล่าสุด** — `renderSelectedProject()` rebuild log ทั้งหมดตอนโหลด history แต่พึ่ง atBottom heuristic ที่ออกแบบมาสำหรับ incremental streaming ล้วนๆ ซึ่ง fail เงียบๆ ถ้า container ยังไม่ visible ตอน render — เพิ่ม force scroll-to-bottom หลัง full-rebuild

## [1.0.52] - 2026-08-11

### Fixed (แก้)
- **ข้อความที่พิมพ์จาก Desktop แสดงบน Remote Mobile ทันที** — live transcript adapters ของ Claude, Codex และ Gemini ส่ง user turn ผ่าน SSE แยกจากคำตอบ Lead พร้อมระบุข้อความที่มาจาก Remote เพื่อกัน optimistic echo ซ้ำ; เพิ่ม `user` และ `session_changed` เข้า SSE allowlist จึงไม่ต้องกด Refresh เพื่อเห็นข้อความหรือ session ที่เปลี่ยน
- **สถานะ “OpenAI กำลังทำงาน…” ไม่ค้างหลัง turn จบ** — JSONL activity edge บันทึกสถานะเดียวกับ pane-state transition ทำให้ idle edge ไม่ถูก dedupe ทิ้ง; history API ส่งสถานะ working จริง และ PWA มี confirmed state พร้อม optimistic timeout 30 วินาทีสำหรับ turn ที่จบเร็วระหว่าง notifier polls
- **Header ของ Remote ไม่หายบน iPhone Safari** — ตรึง body/app shell กับ dynamic viewport, จำกัด scroll ไว้ใน chat log และกำหนดความสูงขั้นต่ำ/z-index ให้ header ป้องกัน Safari restore หรือ pan layout viewport จนหัวหน้าหลุดออกนอกจอ; bump service-worker shell cache เป็น v27

## [1.0.51] - 2026-08-11

### Added (เพิ่ม)
- **Remote Mobile Resume ใช้ session จริงของ provider** — มีรายการ session แยกตามโปรเจกต์พร้อม preview/provider; Codex resume ด้วย UUID และ cwd ที่ตรงกับ transcript ส่วน Gemini/Claude และ provider ที่รองรับใช้ adapter เดียวกัน โดย response ส่ง history ของ session ที่เลือกกลับมาก่อนต่อ SSE จึงไม่เห็นหน้าว่างหลัง resume
- **แนบรูปจากมือถือถึง Lead ได้โดยตรง** — ปุ่ม 📎 เลือกรูปจากกล้องหรือคลังรูป รองรับ PNG/JPEG/WebP/GIF สูงสุด 8 MB; ตรวจ magic bytes, บันทึกด้วยชื่อสุ่มใต้ artifacts กลางของโปรเจกต์ และส่ง absolute path ให้ Lead ทุก provider เปิดดู พร้อม preview แบบ data URL ที่ปลอดภัยบนมือถือ

### Changed (เปลี่ยน)
- **สลับหลายโปรเจกต์แบบทันทีและทำงานพร้อมกัน** — Remote เก็บ history/SSE แยกต่อโปรเจกต์และเปิด stream พร้อมกันสูงสุด 4 โปรเจกต์; การสลับใช้ memory cache โดยไม่ยิง history API หรือ reconnect ใหม่ ขณะที่เครื่อง/แท็บใหม่ยัง bootstrap history สดหนึ่งครั้งเสมอ
- **ซิงก์ข้ามอุปกรณ์โดยไม่ย้อนกลับไปโหลดทุกครั้ง** — เพิ่มปุ่ม Refresh, `Cache-Control: private, no-store` สำหรับ JSON API และรีซิงก์โปรเจกต์ที่เปิดเมื่อมือถือกลับจาก background เกิน 30 วินาที เพื่อเก็บข้อความที่พลาดระหว่าง browser ระงับ SSE

### Fixed (แก้)
- **Remote ไม่ค้างหรือตายหลัง network หลุด** — SSE retry ต่อเนื่องด้วย backoff สูงสุด 15 วินาทีแทนการหยุดถาวรหลังครบจำนวนครั้ง และรักษาสถานะ turn ที่กำลังทำงานระหว่าง reconnect
- **หน้า Remote ไม่มี console error แดงจาก bootstrap/Cloudflare อีก** — password gate ใช้ bootstrap preflight เดียวก่อนเรียก API ที่ถูก gate และ static response ส่ง `no-transform` เพื่อไม่ให้ edge inject analytics script ที่ขัดกับ CSP
- **ข้อความ Lead รองรับ provider ทุกตัว** — parser มี provider-neutral terminal fallback สำหรับ Codex, Gemini, Claude, OpenCode, Kimi, Cursor และ provider ใหม่ โดยยังคง structured adapters เมื่อมีข้อมูล native

## [1.0.50] - 2026-08-10

### Changed (เปลี่ยน)
- **กฎมอบหมายงานของ Lead เป็น provider-neutral** — Claude, Codex, Gemini/agy, OpenCode, Kimi, Cursor, provider ใหม่ และ provider substitution ใช้นโยบายเดียวกัน: งาน source/tests/provider behavior ต้องส่งให้ specialist เสมอ รวมถึงงานใน cockpit เอง; Lead ทำตรงได้เฉพาะ inspection หรือแก้ non-source เล็กมากตามเกณฑ์ที่ระบุไว้ใน `CLAUDE.md` และ context/`AGENTS.md` ที่สร้างตอน spawn
- **สลับ provider/profile แล้ว UI และ runtime ตรงกับความจริง** — เมนู Accounts แยก profile ต่อ provider, normalize ชื่อเก่า `openai` เป็น `codex`, บันทึก provider เริ่มต้นพร้อม Lead override แล้ว restart pane ของโปรเจกต์; status header แสดง effective provider จริงหลัง substitution แทนค่าที่ตั้งไว้แต่ใช้งานไม่ได้

### Fixed (แก้)
- **Gemini history/resume ใช้งานได้ครบเส้นทาง** — หา chat store จาก `.project_root`, อ่าน Gemini JSONL และแสดง remote history/session picker ตาม provider จริง; ตรวจ UUID กับ cwd ใน store ก่อนปิด pane แล้ว resume agy ด้วย `--conversation` ขณะที่ provider ที่ยังไม่มี capability ถูกปฏิเสธอย่างชัดเจนโดยไม่แตะ Lead ที่กำลังรัน

## [1.0.49] - 2026-08-06

รอบนี้มาจากการใช้งานจริง — user เปิด cockpit แล้วเจอ dialog ขึ้นว่า **"Failed: 15 projects"** พร้อม chip แดง `Graft: 15 failed` แล้วเข้าใจว่าระบบพัง · ไล่ดูแล้ว**ไม่มีอะไรพังเลยสักตัว**

### Fixed (แก้)
- **🔴 "ข้าม" ถูกรายงานเป็น "ล้มเหลว"** — `_run_build` คืน `ok=False` สำหรับโฟลเดอร์ที่ไม่ใช่ git repo ทั้งที่ข้อความในโค้ดเขียนเองว่า `— skipped` · เครื่อง user มี **15 โฟลเดอร์ที่ไม่ใช่ git repo** (prod 3) ในรายการโปรเจค → ขึ้น failed ทุกครั้งที่เปิด cockpit ทั้งที่ระบบทำงานถูกต้อง
  - `_run_build` เป็น tri-state (`True` = สร้างแล้ว / `False` = ล้มเหลวจริง / `None` = ไม่เข้าเกณฑ์) · `get_build_status()` เพิ่ม `skipped: list[str]` แยกจาก `failed`
  - **แยก "ไม่มี git ในเครื่อง" (ปัญหาจริง ต้องเตือน) ออกจาก "โฟลเดอร์นี้ไม่ใช่ git repo" (เรื่องปกติ)** — เดิมข้อความเดียวรวม 3 กรณี
  - **ทำไมไม่ใช่แค่เรื่องคำพูด:** ของที่พังจริงจะจมอยู่ในกอง 15 ตัวที่ไม่ใช่ปัญหา · ค้าง 24 ชม. ตาม TTL · และข้อความบอกให้ "ดู log" ซึ่ง**ไม่มีอะไรใน log เลยเพราะมันไม่ได้ fail** → พา user ไปทางตัน
  - chip ไม่ขึ้นสีเตือนถ้าเป็นแค่ skip · ตัวหารใช้เฉพาะที่เข้าเกณฑ์ (ไม่ใช่ `30/46` อีกแล้ว) · dialog แยก section `Skipped` / `Failed` และ**ไม่มีคำว่า Failed ถ้าไม่มีอะไรล้มเหลวจริง**
- **เทสเขียนไฟล์จริงลง `runtime/role-memory/` ของ repo** — `ROLE_MEMORY_DIR` ไม่ได้อยู่ใน `_isolate_runtime` → ขยะค้างจริง 9 โฟลเดอร์ (`proj`, `proj_a`, `spawn-task-test`, `gatetest`, …) · ปิดต้นเหตุที่ conftest + ลบของที่ค้าง (ยืนยันทีละตัวจาก `TEST_PROJECT` constant ใน source ก่อนลบ ไม่ใช่เดา — โฟลเดอร์ที่มีเนื้อหาจริงไม่ถูกแตะ)
- `subprocess.Popen` ของ graft viewer ส่ง `creationflags` ผ่าน `**kwargs` → guard test (AST checker) มองไม่เห็น · แก้ที่โค้ดให้ส่ง literal ตาม convention ของโปรเจค (`creationflags` เป็น 0 บน non-Windows อยู่แล้ว จึงส่งตรง ๆ ได้เสมอ) — **ไม่ได้แก้ที่ guard และไม่ใส่ `# subprocess-console-ok:`** เพราะทั้งสองทางจะทำให้ guard จับของจริงไม่ได้อีก

### Added (เพิ่ม)
- **ปุ่มเปิด Graph Viewer** ในกล่องของ chip — `graft viz` เสิร์ฟ graph แบบโต้ตอบได้ · ยืนยันด้วย browser จริงแล้ว: แท็บ **Code = 10,772 nodes / 21,209 links** (file 407 · function 2,724 · class 1,290 · method 6,351) เห็น symbol จริงของเรา
  - **แท็บ default ของ graft คือ `context` ซึ่งว่างเปล่าเสมอสำหรับเรา** (concept map มาจากชั้น LLM `--deep` ที่เราตั้งใจไม่ใช้) · อ่าน bundle ของ graft แล้วยืนยันว่า hardcode ไว้ เปลี่ยนผ่าน URL/hash/localStorage ไม่ได้ → บอก user ในกล่องแทนว่าให้ดูแท็บ Code · **ไม่เปิด `--deep`** (ต้องมี API key = เสียเงิน)
- **self-distill nudge** — เดิมความจำของ role เต็มงบ 6KB แล้ว `_trim_oldest_bullet` ดันของเก่าสุดออก archive · ค้นด้วย `takkub search` ได้ **แต่ agent ไม่เห็นตอน spawn อีกเลย** (เครื่องนี้มี ~14KB/role ที่หลุดไปแล้ว) — **การตัดตามอายุคือการเดาว่าอะไรสำคัญ**
  - ตอนนี้เมื่อ curation ต้อง archive จริง → ตั้ง flag → **spawn ครั้งถัดไปของ role นั้น** ได้ nudge 1 บรรทัดให้กลั่นความจำตัวเองก่อน append ใหม่ (รวม bullet เรื่องเดียวกัน ตัดคำฟุ่มเฟือย เก็บใจความ) · pane มี context โปรเจคอยู่แล้วจึงรู้ว่าอะไรสำคัญ
  - **งบเท่าเดิม 6,000 bytes — ไม่ได้ลด token แต่บรรจุความรู้ได้มากขึ้นต่อ token เท่าเดิม**
  - nudge ขึ้น**เฉพาะตอน flag ถูกตั้งจริง** ไม่ใช่ทุก spawn · ทำที่ spawn ไม่ใช่ `done()` เพราะ `done()` ปิด pane ใน 2.5 วิ เสี่ยง race · archive ยังเก็บฉบับเต็มเหมือนเดิม · ทุก provider
  - แนวคิดจาก TencentDB-Agent-Memory (L0→L3) — **เอาแค่แนวคิด ไม่ลง Docker ไม่ใช้ API key เพิ่ม** แบบเดียวกับ ReflexionMemory จาก SuperClaude ใน 1.0.46

### Decisions (ตัดสินใจไม่ทำ พร้อมเหตุผล)
- **ไม่ index โฟลเดอร์ที่ไม่ใช่ git repo** แม้จะมีถึง 15 อัน — ไม่มี `.gitignore` ให้กรอง noise จะย้อนกลับไปเจอบั๊กคลาสเดียวกับ H1 ใน 1.0.48 (index venv/`node_modules` จนบวม 463MB) และโฟลเดอร์เหล่านั้นส่วนใหญ่ไม่ใช่โค้ดอยู่แล้ว

## [1.0.48] - 2026-08-06

รอบนี้มาจาก user directive "อุดให้หมด อย่ารอให้ถามแล้วค่อยแก้" — cross-OS audit + final review เจอ **1 blocker วนไม่รู้จบ + 6 medium** ที่ CI จับไม่ได้เลย เพราะ repo ทดสอบไม่มี git submodule และไม่มี path ยาวเกิน MAX_PATH

### Added (เพิ่ม)
- **🧠 chip Graft บน status bar** — 4 สถานะ: พร้อมใช้ / กำลัง build (X/Y) / **ยังไม่ได้ลง** (บอกให้รัน `takkub doctor --fix`) / **build ล้ม N อัน** · คลิกดูรายละเอียด · ไม่มี popup ขวางทาง · เดิม cockpit build graph เบื้องหลังเงียบสนิท user ไม่มีทางรู้ว่าเกิดอะไรหรือทำไม graft ตอบว่าง
- **`graft_autobuild.get_build_status()`** — snapshot thread-safe `{'building': int, 'failed': list[str]}` เบาพอให้ UI poll ทุก 2 วินาที · แยก **queued** ออกจาก **in-flight** (semaphore cap 3) จึงไม่โชว์ "Building 46" ตอน boot ทั้งที่ build จริง 3
- **trigger ที่ 4: resync ระหว่างทำงาน** — เดิม graph อัปเดตแค่ตอน boot / สลับแท็บ / หลัง pane `done` → **ระหว่างที่ pane กำลังแก้โค้ด graph ยังเป็นภาพก่อนแก้** ถาม graft ได้คำตอบเก่า = มั่นใจแล้วผิด · ตอนนี้ resync staging บน idle-watchdog tick (throttle 15s/dir, ไม่ใช่ `graft build` เต็ม)
- `takkub doctor` รายงานขนาด store · `takkub prune --help` ลิสต์ `graft-graphs` ครบ

### Fixed (แก้)
- **🔴 วนไม่รู้จบบน repo ที่มี git submodule** — `git ls-files` รายงาน submodule เป็น 1 entry แต่บนดิสก์เป็น **directory** → stage ไม่ได้ → ระบบคิดว่า "ยังมีไฟล์ใหม่" → `_spawn_build` ใหม่ **ทุก ~15 วินาทีตลอดอายุ pane** กิน semaphore + rewrite store ทั้งก้อนไม่หยุด · broken symlink / dir symlink / non-utf8 เข้าทางเดียวกัน
  - **รอบสอง (ฝั่งปลายทาง):** แก้ครั้งแรกเช็คแค่ฝั่ง source แต่ **MAX_PATH fail ที่ปลายทาง** (staging prefix คงที่ 77 ตัวอักษร → rel path เกิน ~182 พังตอนเขียน) loop จึงกลับมา · ปิดด้วย escalation memory ที่ยืนยัน convergence **หลัง build จบ** ก่อนเลิก escalate + log ครั้งเดียวบอกชื่อไฟล์ แทนที่จะเงียบหรือสแปมทุกรอบ
- **🔴 cross-device inode collision (regression จากการ optimize รอบเดียวกัน)** — `_stage_files` เทียบ `st_ino` โดยไม่เทียบ `st_dev` · inode เป็น per-volume → ถ้า `AGENT_TAKKUB_HOME` อยู่คนละไดรฟ์ (use case ที่ document ไว้เอง) inode ชนกันได้ = **ข้าม sync ถาวรแบบเงียบ** ไฟล์ไม่อัปเดตอีกเลย → `os.path.samestat` (st_dev + st_ino)
- **staging ก๊อปใหม่ทั้งหมดทุกรอบ** ทั้งที่ไม่มีอะไรเปลี่ยน — 739 ไฟล์ = 264ms ทุก 15 วินาทีต่อ pane → เทียบ inode ก่อน relink เหลือ ~70ms · *(ตัดข้อเสนอ `(mtime,size)` ทิ้งหลังพิสูจน์ว่าบน Windows การเขียน 2 ครั้งติดกันได้ `st_mtime_ns` เท่ากันจริง)*
- **chip ถ่วง UI** — `_graft_progress_snapshot` วิ่งบน Qt main thread ทุก 2 วินาที สแกน PATH 69 entries = 16.3ms/รอบ · network path offline = จอค้างทุก 2 วิ → cache แยกส่วน (แพง=cache, `building`/`failed`=เรียกสด) **16.3ms → 0.0002ms** และไม่โชว์ "0/46" เทา ๆ ตอน boot ทั้งที่ build อยู่จริงอีกต่อไป
- **casing ผิดด้าน 2 จุดที่เหลือ** (`_dirs_for_project`, `_graft_progress_snapshot`) ยังใช้ `os.name == "nt"` → **บน macOS path ต่างตัวพิมพ์ = 2 build ยิงใส่ store เดียวกันพร้อมกัน** คือ corruption ที่ docstring ตัวเองห้ามไว้ · ทั้งคู่เปลี่ยนไปใช้ `graft_store.graph_key()` ตัวเดียวกับที่ store ใช้ จึง drift กันไม่ได้อีก
- `resync_staging_only` ไม่เช็ค graft CLI → เครื่องที่ **ไม่มี graft** ยิง git subprocess + 2 threads ทุก 15 วิ/pane ฟรี ๆ
- `qa.md` + `critic.md` ขาดกฎ new-file ทั้งที่ทั้งคู่ได้ graft — **qa สร้างไฟล์เทสใหม่ตลอด คือ role ที่ต้องการกฎนี้ที่สุด**
- **failed ค้างถาวร** — dir ที่ถูกลบจาก `projects.json` หลัง build ล้ม ค้างบน chip ตลอดไป → TTL 24 ชม. lazy-prune (ไม่เพิ่ม I/O ให้ getter ที่ UI poll ทุก 2 วิ)
- `~` เขียนไม่ได้ (เครื่ององค์กร) เดิมเงียบสนิท → ขึ้นใน `get_build_status()['failed']` · `GRAFT_STORE_ROOT`/`STAGING_ROOT` lazy ผ่าน module `__getattr__` (เดิม freeze ตอน import) · cache `codex --version` keyed by (bin, mtime) — วัดจริง cold 125-200ms → warm ~0ms

### Fixed — test quality (เจอเพราะ verify ไม่ใช่เพราะ CI)
- **เทสที่หลอกตัวเอง 3 กลุ่ม** — (1) `test_graft_store_root_never_under_data_home` อ่านค่าที่ conftest patch ทับ ผ่านบน Windows เพราะ tmp บังเอิญอยู่ใต้ `~` แต่ **ไม่เคยทดสอบสูตรจริงบนแพลตฟอร์มไหนเลย** (2) 4 เทสของ `resync_staging_only` ผ่านแบบ vacuous บน CI เพราะ CI ไม่ได้ลง graft — พิสูจน์ด้วยการลบ precondition ทิ้งแล้วยังผ่าน (3) module-global state ของ `graft_autobuild` รั่วข้ามเทส → `test_graft_chip` พังเฉพาะตอนรัน full suite (targeted จับไม่ได้)
- ทุกเทสที่แก้ **พิสูจน์แล้วว่าจะ fail จริงถ้าทำลาย logic ที่มันควรคุม** ไม่ใช่แค่ทำให้เขียว

### Known gaps (ยังเปิดอยู่ — ไม่ block)
- ยังไม่ได้ smoke pane codex ตัวจริง (ค้างจาก 1.0.46 — codex ติด token limit) · unit test คุมไว้
- dev กับ prod cockpit build graph คนละชุด (ตั้งใจ — จะ share ต้องมี cross-process file lock ก่อน ไม่งั้น 2 โปรเซสเขียนทับกัน)
- LOW ที่เหลือจาก audit ไม่มีอันไหนกระทบการใช้งาน

### Fixed — mid-task staleness follow-up
- **ไฟล์ที่สร้างใหม่ระหว่าง task (ไม่เคยอยู่ใน graph มาก่อน) ยัง invisible แม้ `resync_staging_only` วิ่งแล้ว** — ต่างจากไฟล์ที่แก้ (modify) ซึ่งปิดไปแล้วใน 1.0.47 (freshness gate ของ graft เอง refresh ให้ถูกต้อง) ไฟล์ใหม่กลับไม่ถูก refresh: พิสูจน์ว่า `resync_staging_only` คัดลอกไฟล์เข้า staging mirror ถูกต้องแล้ว แต่ `graft ask` ยังตอบว่างเงียบๆ (ไม่มีบรรทัด `[graft] refreshed...`) ต้องรอ `_build_one` เต็มรอบถัดไปถึงจะเห็น
  - แก้โดยให้ `resync_staging_only` เทียบรายชื่อไฟล์ที่ git เห็นตอนนี้กับที่ staging mirror มีอยู่จริง (`_has_new_files`) — ถ้าเจอไฟล์ที่ staging ยังไม่มี ถือว่าเป็นไฟล์ใหม่ → escalate เป็น `_spawn_build` เต็มรูป (ใช้ single-flight/semaphore/throttle เดิมทั้งหมด) แทนการ sync เฉยๆ
  - พิสูจน์ end-to-end กับ `graft` CLI จริง (ไม่ mock): build baseline → สร้างไฟล์ใหม่พร้อม symbol ใหม่ → เรียก `resync_staging_only()` ของจริง → รอ build จบ → `graft ask` เจอ symbol ใหม่ทันที ไม่ต้องรอรอบ build ปกติถัดไป

### Known behavior (พฤติกรรมที่รู้ไว้ตั้งใจ — ไม่ใช่ gap ที่ปล่อยเงียบ)
- **สาเหตุที่แท้จริงฝั่ง `@nanonets/graft` เองไม่ได้ไล่ลึกลงไป** — อ่านซอร์สที่ shipped มา (`probeDrift`/`ensureFreshGraph` ใน `graph/fingerprint.js`/`graph/refresh.js`) แล้วดูเหมือนไฟล์ใหม่ควรถูกจับผ่าน `drift.added` เหมือนไฟล์ที่แก้ผ่าน `drift.changed` แต่ทดสอบจริงกลับไม่เป็นแบบนั้น — เลือก workaround ที่ควบคุมได้เองในฝั่ง `graft_autobuild.py` (escalate เป็น build เต็มเมื่อเจอไฟล์ใหม่) แทนการ debug เข้าไปใน dependency ภายนอก เพราะพิสูจน์แล้วว่าปิดช่องได้จริงและความเสี่ยง regression ต่ำ (ใช้ build path เดิมที่ผ่าน test อยู่แล้ว)
  - เอกสารกฎไว้ใน `.claude/agents/*.md` (backend/devops/frontend/mobile/reviewer) + `codex_agents_md.py` ด้วยเป็น defense-in-depth เผื่อ agent ถามคำถามเร็วกว่า throttle (15s) + เวลา build จริงจะทำเสร็จ — "ไฟล์ที่เพิ่งสร้างใหม่ graft อาจยังไม่เห็น ห้ามสรุปว่าไม่มี ให้ fallback ไป Glob/Grep"

## [1.0.47] - 2026-08-05

### Added (เพิ่ม)
- **`graft build` รันเองอัตโนมัติแล้ว** — 1.0.46 เสียบ graft MCP ไว้แต่ไม่มีอะไรสร้าง graph ให้ ฟีเจอร์เลยเงียบไปเฉย ๆ จนกว่า user จะรู้เองว่าต้องรันคำสั่ง · ตอนนี้ `graft_autobuild.py` ยิงให้ 3 จังหวะ: **ตอน cockpit boot** (ทุกโปรเจกต์ใน `projects.json`), **ตอนเปิด/สลับ project tab** (เฉพาะที่ยังไม่มี graph), **หลัง pane รายงาน `done`** (debounce 20s กัน shard เสร็จพร้อมกันแล้วยิงซ้ำ)
  - background thread ล้วน + timeout 600s/build · semaphore คุม concurrency 3 · single-flight ต่อ directory · **boot ไม่หน่วง** (วัดจริง 300-460ms เท่า baseline)
  - rebuild ที่มี cache แล้ว = **1.02s** (141 ไฟล์, 136 replay จาก cache) → ไม่ต้องเพิ่ม git-diff gating
  - skip เงียบถ้าไม่มี graft CLI · skip worktree (#81) · **structural only ไม่มี `--deep`** (ไม่ต้องมี API key ไม่มีค่าใช้จ่าย) · ไม่แตะ `graft init`
  - kill switch `TAKKUB_SKIP_GRAFT_BUILD` (เหมือน `TAKKUB_SKIP_MCP_WARM`) — conftest ตั้งให้ทุก test run อยู่แล้ว
- **`takkub disk` เห็น graph แล้ว** — category `graft-graphs` แยกออกมา, ตัวที่ path หายจาก `projects.json` แล้วขึ้นเป็น orphan ให้ `prune` ลบได้ (ไม่แตะตัวที่ยัง live)

### Fixed (แก้)
- **graft เขียนไฟล์ลง repo ที่ไม่ใช่ของ cockpit** — auto-build sweep วิ่งข้ามทุก path ที่ตั้งค่าไว้ (เครื่องทดสอบ: **46 โฟลเดอร์ จาก 27 โปรเจกต์**) ซึ่งส่วนใหญ่เป็น git repo ของ user เอง · `graft build` แบบไม่มี `--dir` เขียน `graft/`, `.gitignore`, `.ignore` ลง target ตรง ๆ → tree ของ user เลิกสะอาดทันทีที่เปิด cockpit และ `git add -A` เผลอ ๆ ก็ commit ไฟล์ของ cockpit ติดไป
  - `graft_store.py` (ใหม่) — graph ย้ายไปเก็บนอก target ทั้งหมดที่ `~/.agent-takkub/graft-graphs/<instance-hash>/<target-hash>/` ผ่าน `--dir` · MCP inject `--dir` ต่อ pane ให้ตรงกัน (ผ่าน `mcp_bridge` ครบทั้ง claude `strict` และ codex `session_override`)
  - key = **SHA-256 ของ absolute path ที่ normalize แล้ว** ไม่ใช้ `decode_project_dir` หรือ encoding แบบ lossy (โปรเจกต์ที่ชื่อมี `-` `_` `.` หรือเว้นวรรค จะ round-trip ผิดแล้วชี้ graph ผิดตัวแบบเงียบ ๆ) · บน Windows case-fold ก่อน hash ด้วย ไม่งั้น path เดียวกันคนละตัวพิมพ์จะแตกเป็น 2 store · มี `source.json` manifest ให้ย้อนดูได้ว่า hash ไหนคือโปรเจกต์ไหน
  - **แยกต่อ cockpit instance โดยตั้งใจ** (`<instance-hash>`) — single-flight ปัจจุบันเป็น `threading.Lock` ระดับโปรเซส ถ้า dev กับ prod cockpit (รันพร้อมกันได้บนเครื่องเดียว) ใช้ store ร่วมกันจะเขียนทับกันโดยไม่มีอะไรกัน แล้ว agent จะเชื่อ graph ที่พังครึ่ง ๆ · จะ share ต้องทำ **cross-process file lock** ก่อน — เขียนเตือนไว้ใน `graft_store.py` แล้ว
- **cockpit เขียนไฟล์ลง repo ตัวเอง** — `GRAFT_STORE_ROOT` เดิมอิง `DATA_HOME` ซึ่งใน dev checkout `DATA_HOME == REPO_ROOT` → store ตกในรีโปตัวเอง → `graft build` เขียน `.ignore` ที่ราก **และ append เข้า `.gitignore` ที่ track อยู่** ทุก boot · ย้าย store ออกนอกรีโปเสมอ (ไม่อิง `DATA_HOME` อีก) แก้ทั้งสองอาการที่ต้นทาง

### Fixed — จาก cross-OS audit ก่อนปล่อย (`docs/reviews/2026-08-05-graft-crossos-audit.md`)
รอบ audit เต็มก่อน publish เจอ 3 blocker + 6 medium · แก้ครบก่อนขึ้น npm — **1.0.47 ไม่เคยถูก publish ในสภาพที่มีปัญหาเหล่านี้**

- **graph บวมหลาย GB เพราะ index ของที่ `.gitignore` ไว้** — พิสูจน์จากการอ่าน source ของ graft เอง: **มันไม่อ่าน `.gitignore` เลย** มีแค่ skip-list 9 ชื่อที่ hardcode ไว้ · repo cockpit เอง = **463MB / 4,005 ไฟล์** ซึ่ง 72% เป็น venv ใต้ `runtime/` (source จริง 143 การ์ด) × 46 dirs × 2 cockpit instance
  - build จาก **staging mirror ที่กรองด้วย `git ls-files --cached --others --exclude-standard`** แทนการชี้ที่ target ตรง ๆ → **463MB → 43MB (−91%)**, path ยาวสุด 308 → 139 ตัวอักษร
  - staging เป็น **hardlink** (ไม่ใช่สำเนาจริง) เมื่ออยู่ volume เดียวกัน → ต้นทุนดิสก์จริงเกือบศูนย์ · re-sync ทุก build (ลบไฟล์ที่หายไป, re-link ไฟล์ที่เปลี่ยน)
  - **รอบสองของบั๊กเดียวกัน:** staging แรกเป็น tempdir ที่ถูกลบหลัง build → graft ทำ freshness check ทุก query แล้ว **re-index จาก cwd จริงเงียบ ๆ** ทำให้บวมกลับเป็น 435MB ทันทีที่ pane ถามคำถามแรก (`graft mcp` ไม่มี `--no-refresh` ให้ปิด) · แก้เป็น staging ถาวร + ส่งเป็น positional `dir` ทั้งตอน build และตอน inject MCP → **วัดแล้ว store/staging ไม่ขยับเลยหลัง query**
  - skip target ที่ไม่ใช่ git work-tree (โฟลเดอร์เอกสาร/รูปใน `projects.json` ไม่ถูก index อีก)
  - `takkub prune` ลบ live store ได้ (escape hatch) + เตือนเมื่อ store ใหญ่เกินเกณฑ์
- **Windows MAX_PATH** — 3,080 ไฟล์ยาวเกิน 259 ตัวอักษร · เครื่อง dev รอดเพราะเปิด `LongPathsEnabled` ไว้ซึ่ง **ไม่ใช่ default ของ Win11** → hash key 64 → 16 hex (คืนมา 129 ตัวอักษร) + `built.json` marker แทนการเช็คแค่ว่า `.graph` มีอยู่ (build ที่ค้างครึ่งทางไม่ถูกนับว่าเสร็จอีกต่อไป) + legacy-store detection สำหรับ key 64 ตัวเก่าที่ scan/prune เดิมมองไม่เห็น
- **MCP บอก agent ว่า repo index แล้วทั้งที่ graph ว่าง** — เดิม inject ให้ทุก role โดยไม่เช็ค แต่ graft CLI ลงให้เฉพาะ `doctor --fix` → user ใหม่ได้เครื่องมือที่บอกให้ "ใช้แทน grep" ทั้งที่ไม่มีข้อมูล · ตอนนี้ inject เฉพาะ pane ที่ store build เสร็จจริง (มี CLI + มี marker + ไม่ใช่ worktree cwd)
- **case-fold ผิดด้าน** — เดิมทำเฉพาะ `os.name == "nt"` ซึ่ง `Path.resolve()` บน Windows แก้ case ให้อยู่แล้ว **แต่ darwin ที่ APFS case-insensitive จริงกลับไม่ได้ทำ** → path เดียวกันคนละตัวพิมพ์บน Mac จะแตกเป็น 2 store · กลับด้านให้ถูก
- worktree pane ไม่ inject graft (เดิม build side skip แต่ MCP side ไม่ skip → ได้ graph ว่างถาวร) · `expanduser` รวมจุดเดียวใน `_normalize_for_key` · timeout ใช้ `Popen` + `taskkill /T` กัน `node.exe` ค้างบน Windows (เดิม `subprocess.run` เก็บ pid ไม่ได้)

### Known gaps (ยังปิดไม่ได้)
- **ยังไม่ได้ smoke pane codex ตัวจริง** (ค้างจาก 1.0.46) — qa ไม่มีสิทธิ์ `takkub assign` และ codex ติด token limit · unit test คุมไว้
- dev กับ prod cockpit ยัง build graph คนละชุด (ตั้งใจ — ดูเหตุผลด้านบน) กินดิสก์ 2 เท่า
- `engines: node >= 18` ใน `package.json` แต่ graft ต้อง Node ≥ 20 (doctor เตือนให้แล้ว)

ปิดแล้ว (2026-08-06 — ดู `docs/reviews/2026-08-05-graft-crossos-audit.md` สำหรับที่มา):
- ~~`codex --version` ยิงทุก spawn (363ms) ไม่ cache~~ — cache ระดับ process แล้ว คีย์ด้วย `(provider_bin, mtime ของไฟล์ binary)` ให้ codex-cli อัปเกรดที่ path เดิมแล้วยัง re-probe ถูก (`mcp_bridge._codex_cli_version_cached`) · วัดจริงกับ binary จริง: cold call ~125-200ms, warm call ~0ms
- ~~`GRAFT_STORE_ROOT` คำนวณตอน import ไม่ lazy~~ — ย้ายเป็น module-level `__getattr__` (PEP 562) คำนวณสดทุกครั้งที่อ่าน ตอบสนอง `AGENT_TAKKUB_HOME`/`DATA_HOME` ที่ patch หลัง import ได้จริง (พิสูจน์ด้วยเทส patch DATA_HOME หลัง import แล้วอ่านค่าใหม่)
- ~~`~` เขียนไม่ได้แล้วเงียบ ไม่มีสัญญาณบน UI~~ — build ที่ mkdir store ล้ม (unwritable home) ตอนนี้ถูกบันทึกเป็น failure ใน `graft_autobuild.get_build_status()` เหมือน build failure อื่นๆ ทุกตัว ไม่ใช่ silent path พิเศษอีกต่อไป
- ~~first-run ไม่มีตัวบอกสถานะ (M6)~~ — `graft_autobuild.get_build_status()` (thread-safe `{'building': int, 'failed': list[str]}`, ไม่แตะ filesystem หนัก ปลอดภัยให้ poll ถี่) + status-bar chip ฝั่ง frontend อ่านค่านี้แล้ว
- ~~mid-task staleness: pane query graft ระหว่างที่ตัวเองกำลังแก้โค้ดอยู่ยังได้คำตอบเก่า (ไม่มี trigger คลุมช่วงนี้เลย นอกจาก boot/tab-switch/done)~~ — เพิ่ม trigger ที่ 4: `resync_staging_only()` วิ่งบน idle-watchdog tick ทุก pane ที่ `state=="working"` (throttle 15s/dir, ไม่ใช่ `graft build` เต็มรูป) sync แค่ staging mirror แล้วปล่อยให้ freshness gate ของ graft เองรีเฟรช graph แบบ incremental บน query ถัดไป · พิสูจน์ end-to-end จริงด้วย rename-over-write edit (ให้ inode ใหม่ ไม่ผูกกับ hardlink เดิม): query ก่อน resync ได้ symbol เก่าเงียบๆ (ไม่มี refresh message เพราะ staging ยังไม่เปลี่ยน) · หลังเรียก `resync_staging_only()` แล้ว query ซ้ำ ได้ `[graft] refreshed the graph (1 file changed)` แล้วตอบ symbol ใหม่ทันที
- ~~`disk_report` ปนสอง root เข้าด้วยกันใต้ label `data_home` เดียว (L2)~~ — เพิ่มฟิลด์ `graft_store_root` + `graft_store_root_outside_data_home` ในผลลัพธ์ + `takkub disk` พิมพ์หมายเหตุเมื่อ graft-graphs อยู่นอก DATA_HOME จริง (กรณี dev checkout ที่ `DATA_HOME == REPO_ROOT`)

## [1.0.46] - 2026-08-05

### Added (เพิ่ม)
- **graft = แผนที่โค้ดให้ทุก pane** — เสียบ [`@nanonets/graft`](https://github.com/NanoNets/Graft) `0.8.2` เป็น shared MCP ตัวที่ 5 ต่อจาก playwright/chrome-devtools/context7/notebooklm · pane ที่ต้องอ่านโค้ด (frontend/backend/mobile/devops/qa/reviewer/critic) ถาม graph ได้แทนการ grep แล้วเดา — `ask` (ค้น symbol), `skeleton` (API surface ของไฟล์), `callers` (ใครเรียกใคร)
  - **ใช้เฉพาะชั้น structural** (tree-sitter) — ไม่ใช้ `--deep` จึง**ไม่ต้องมี API key และไม่มีค่าใช้จ่ายเพิ่ม**
  - วัดจริงบน `src/agent_takkub` (`docs/audit/2026-08-05-graft-pilot.md`): parse Python **136/136 ไฟล์ (100%)** · build 4.68s · `skeleton orchestrator.py` = 12.5KB จากไฟล์จริง 213KB → **ลด token ~94%**
  - **macOS ใช้ได้ไม่ต้อง compile** — tree-sitter มี prebuild ครบ darwin-arm64/x64 + win32-x64 · ขอแค่ Node ≥ 20 · `takkub doctor` เช็ค/ลงให้ (opt-in ด้วย `--fix`)
  - **ไม่รัน `graft init`** เด็ดขาด — มันเขียนทับ `.claude/settings.json` + statusline ที่ cockpit จัดการเอง
  - `graft/` ถูก gitignore (regenerate ได้) — โค้ดซิงค์ข้ามเครื่องผ่าน git แต่ graph ต้อง `graft build` เองที่ปลายทาง
- **role memory จำความผิดพลาดเองแล้ว** — `done(failed=True)` เขียน 1 bullet เข้า `runtime/role-memory/<project>/<role>.md` อัตโนมัติ · เดิม FAILED report ไปถึง Lead แล้วหายไปเลย role เดิมจึงพลาดซ้ำเรื่องเดิมได้ · dedup ตามเหตุผล (ไม่นับวันที่), เคารพ entry cap 600 ตัวอักษร + budget 6k + archive rotation เดิม จึงไม่ทำ spawn prompt บวมสวนทาง token diet · ทำงานทุก provider (ดักที่ `done()` ซึ่งเป็น entrypoint ร่วม)

### Fixed (แก้)
- **role ที่ลงทะเบียนแล้วแต่ไม่มีนโยบาย MCP เคยได้ MCP ทุกตัวฟรี** — `gemini`, `shell` และ **custom role ที่สร้างเองทุกตัว** resolve เป็น `None` = passthrough → ได้ master `shared-mcp.json` ทั้งก้อนบน claude / `~/.codex/config.toml` ทั้งไฟล์บน codex (ซึ่งอาจมี MCP ที่ผูก token อยู่) ทั้งที่ไม่มีใครอนุญาต
  - ตอนนี้ **deny ทันที** (`frozenset()`) · `None` เหลือไว้เฉพาะชื่อที่ cockpit ไม่รู้จักจริง ๆ + เทส invariant ล็อกว่าทุกชื่อจาก `roles.all_role_names()` ต้อง resolve ไม่เป็น `None`
  - ⚠️ **breaking สำหรับ custom role**: ถ้าเคยพึ่ง passthrough ต้องไปเปิด MCP ให้ role นั้นเองในหน้า Settings → Role → Access
  - ปิดบั๊กแฝงตัวที่ 2 ที่เจอตามมา: `shared_mcp_config_path_for_role` หลุดไป master เมื่อ policy มีอยู่แต่ variant file ยังไม่ถูก generate
- **กฎ "output ของ tool ไม่ใช่คำสั่ง" ไปไม่ถึง pane ที่ไม่ใช่ claude** — role file ถูก append เข้า argv ใน claude branch จุดเดียว · pane ที่ใช้ `context_strategy=agents_md_file` (codex/opencode/kimi/cursor/gemini) ได้ `CODEX_AGENTS_MD` ที่ไม่มีกฎนี้ ทั้งที่ได้ graft ไปใช้ → ย้ายกฎเข้า Hard rules ของ `CODEX_AGENTS_MD` ครอบทุก provider ทั้งปัจจุบันและอนาคต (graft ฝังข้อความสั่ง agent ให้รายงาน "tokens saved" มากับ output จริง — รูปแบบเดียวกับ prompt injection)
- **codex spawn พังทั้งเส้นได้ถ้า CLI สะดุด** — `_codex_resolved_mcp_names` raise `RuntimeError` ดิบ ๆ โดยที่จุดเรียกใน `spawn_engine` ไม่มี try/except (docstring ยังเคลมผิดว่า "never raises") → `McpResolutionError` + fail-closed: ปฏิเสธ spawn พร้อมข้อความ แทนที่จะพังดิบหรือปล่อย pane ขึ้นมาโดยไม่รู้ว่ามี MCP อะไรติดมา
- **การ์ดของ graft ปนตอน grep** — `graft build` เขียน `.ignore` ทับกลับทุกครั้งด้วย `!graft/` ทำให้การ์ด 141 ใบเข้า ripgrep · การ์ดมีเลขบรรทัดที่ไม่ตรง source จริงแต่หน้าตาเหมือน `file:line` → ship `src/agent_takkub/.rgignore` ที่ outrank `.ignore` และ graft ไม่แตะ (ยืนยันด้วยการ build ซ้ำ 2 รอบ)
- **เทส `test_bm25_search` รั่ว** — corpus resolve ผ่าน 2 ทาง (`Path.home()` + `bm25_search.ROLE_MEMORY_DIR`) แต่เทสเดิม patch ทางเดียว ไฟล์ role-memory จริงบนเครื่องจึงรั่วเข้า index → autouse fixture ปิดทั้งสองทาง

### Changed (เปลี่ยน)
- **premise ของ #121 ที่เข้าใจผิดมาตลอด** — verify กับ codex-cli จริง 3 เวอร์ชันติดกัน (0.144.1 / 0.145.0 / 0.146.0): `-c mcp_servers={}` เคลียร์ inherited table ได้**ครบทุกเวอร์ชัน** และคงสภาพเคลียร์แม้ layer partial override ทับทีหลัง · ที่ #121 เจอว่า "merge ไม่ replace" คือเคส bare partial override ที่ไม่มี `mcp_servers={}` นำหน้า ซึ่ง cockpit ไม่เคยส่ง
  - gate ขั้นตอน resolve-and-disable ที่ซ้ำซ้อนด้วย `_CODEX_RESOLVE_SAFE_MIN_VERSION = (0,144,1)` — เวอร์ชันเก่าสุดที่ทดสอบจริง ไม่ใช่ 0.146.0 · ต่ำกว่านั้นหรืออ่านเวอร์ชันไม่ออก = คงพฤติกรรมระวังตัวแบบเดิม (เราไม่ได้ทดสอบทุก build ที่เคยออกมา จึงไม่เหมาว่า "codex ไม่เคย merge")
  - ผลข้างเคียง: spawn ของ codex ประหยัดไป ~80ms (เลิกยิง `codex mcp list` 440ms เหลือ `codex --version` 363ms)

### Known gaps (ยังปิดไม่ได้)
- **ยังไม่ได้ smoke pane codex ตัวจริง** — qa ไม่มีสิทธิ์ `takkub assign` (CLI gate กันไว้เอง) · unit test คุมไว้ 32 ตัว แต่ไม่เท่าของจริง
- `codex --version` ยังยิงทุก spawn (363ms) ยังไม่ cache ระดับ session
- `graft ask` เป็น lexical (BM25) ล้วนเพราะไม่ใช้ `--deep` — query ที่ไม่มีคำร่วมกับโค้ดเป้าหมายจะหาไม่เจอ ให้ fallback ไป grep
- `graft callers` under-report ได้ (เจอเคส type-annotated instantiation) — ผลลัพธ์ "no callers" **ห้ามใช้เป็นหลักฐานว่าโค้ดตายแล้ว**

## [1.0.45] - 2026-08-05

### Added (เพิ่ม)
- **`takkub search` เป็น BM25 ranking แล้ว** (#152) — เดิมเป็น grep ต้องเดาคำเป๊ะ · ตอนนี้ค้นแบบจัดอันดับความเกี่ยวข้อง (Okapi BM25) ข้าม session logs ทุกโปรเจค + role-memory archives พร้อม score/บรรทัดที่เจอ · **รองรับภาษาไทย**ด้วย character trigram (ไทยไม่มีวรรค — ไม่ต้องพึ่ง segmenter ภายนอก) · เขียนเองทั้งตัว **ไม่มี dependency ใหม่** · query สั้นเกิน/index พัง → ตกกลับ grep เดิมอัตโนมัติ, flag `--grep` บังคับโหมดเก่าได้
- **role-memory L2 archive** (#151) — เดิม entry ที่โดนตัด/ทิ้งตอน curation (token diet) หายถาวร · ตอนนี้เนื้อเต็มถูกเก็บลง `<role>-archive.md` ข้างไฟล์เดิม (ประทับวันที่ ISO, cap 200k แบบ rotate ตัวเก่าสุดออก) — **ไม่ถูก inject เข้า pane** จึงไม่กระทบ token budget แต่ค้นกลับได้ผ่าน `takkub search` · header ของไฟล์ memory ชี้ archive ให้ agent รู้
- **Evidence-cite check** — done note ของ verify roles (qa/reviewer/critic/designer) ที่สรุปลอยๆ โดยไม่อ้างหลักฐานเลย (ไม่มี path ของ report/shots/log และไม่มีผลรันจริงอย่าง "N passed"/"exit 0") จะถูก tag **`⚠ no evidence cited`** ให้ Lead เห็นใน done notice — เตือนอย่างเดียวไม่ block · เช็คที่ engine จึงไม่กิน token ของ pane, role files แตะเพียง 1–2 บรรทัด · reviewer ถูกเพิ่มเข้ากลุ่มที่ตรวจด้วย

### Fixed (แก้)
- **เครื่องที่ติดตั้งผ่าน npm ได้ CLAUDE.md ที่ pointer ด้วน** — CLAUDE.md หลัง token diet (1.0.44) อ้าง `docs/lead/cli-reference.md` / `docs/lead/patterns.md` รวม 6 จุด แต่ wheel ไม่เคย ship โฟลเดอร์ `docs/` เลย และต่อให้ ship มา path แบบ relative ก็ resolve ไม่ได้จาก cwd ของโปรเจค user (เครื่อง dev ไม่เจออาการเพราะ cwd คือ repo เอง)
  - `setup.py` stage `docs/lead/*.md` เข้า wheel แล้ว + **build จะ fail ทันที**ถ้า CLAUDE.md อ้างไฟล์ docs/lead ที่ไม่มีจริง (กัน pointer ด้วนตั้งแต่ต้นทางทุก release ต่อไป)
  - เครื่องติดตั้ง: ตอน render Lead context ระบบ rewrite `docs/lead/` เป็น absolute path ของสำเนาที่ ship มา — Lead เปิดอ่านได้จริง · เครื่อง dev พฤติกรรมเดิมไม่เปลี่ยน
  - เพิ่ม assert เข้า installed-mode gate ใน CI (build + ติดตั้ง wheel จริงทั้ง Windows/macOS ทุก commit) — ช่องโหว่แบบนี้จะไม่หลุดอีก

### Changed (เปลี่ยน)
- **README ใหม่** — เพิ่มกลุ่ม feature "Token efficiency & memory" + "Reliability & diagnostics" (pull-on-demand context, role memory + archive, BM25 search, evidence-gated QA, doctor --live, Shift+Enter multiline พร้อมเครดิต [@than-aa](https://github.com/than-aa)) + อัปเดตตารางคำสั่ง — หน้าเดียวกันนี้แสดงทั้ง GitHub และ npm

## [1.0.44] - 2026-08-05

### Added (เพิ่ม)
- **Shift+Enter / Alt+Enter ขึ้นบรรทัดใหม่ได้ในช่องพิมพ์ของ pane** (PR #149 โดย [@than-aa](https://github.com/than-aa) ทดสอบบน Mac จริง) — เดิมกดแล้ว submit ทันทีเหมือน Enter ธรรมดา ต้องพิมพ์ multiline ผ่านวิธีอ้อม
  - ทำงานแบบ **provider-aware** ผ่าน field ใหม่ `ProviderSpec.multiline_newline_seq`: claude / gemini (Ink TUI — ESC เปล่าเป็น no-op) ได้ `ESC+CR` · **codex ไม่ intercept** (ratatui ตีความ ESC เป็น interrupt/ล้างช่องพิมพ์ — จะพังแทน) · opencode/kimi/cursor ยังไม่ยืนยัน toolkit → ไม่ intercept เช่นกัน = พฤติกรรมเดิม 100%
  - Ctrl+Enter / Cmd+Enter **ไม่ถูกแตะ** — ยัง submit ตามเดิมทุก pane
- **แก้ Mac IME/ภาษาไทยกินตัวอักษรหลังสลับภาษา** (PR #149) — เพิ่ม fallback ผ่าน helper textarea จับตัวอักษรที่ xterm.js ทิ้งหลัง CapsLock/สลับ layout (Cocoa NSTextInput) พร้อม guard ครบ: ไม่ flush ระหว่าง IME composition (จีน/ญี่ปุ่น/เกาหลี/ไทย), CapsLock intercept เฉพาะ macOS, ตัวอักษรที่พิมพ์ก่อน bridge ต่อเสร็จถูก queue ไว้ flush ตามลำดับ (เดิมหายเงียบ)

### Fixed (แก้)
- **แก้ 3 blocker ที่เจอตอนรีวิว PR #149 ก่อน merge** (รีวิวเต็ม: `docs/reviews/2026-08-04-pr149-mac-ime-shift-enter.md`) — พิมพ์ backquote/`~` ไม่ได้ทุก OS (xterm custom handler คืน false โดยไม่ `preventDefault` ตัวอักษรค้างใน textarea), IME ส่งข้อความที่ compose ไม่เสร็จเข้า PTY, Shift+Enter ทิ้ง `\n` ค้างจนปิด fallback ของตัวเอง · และ blocker รอบสอง: method ใหม่ถูกแทรกกลาง `__init__` ของ `terminal_widget.py` ทำ pane เปิดมาจอว่าง (CI จับไม่ได้เพราะ GUI ไม่ construct ใน headless — เพิ่ม structural test แบบ AST กันซ้ำแล้ว)

### Changed (เปลี่ยน) — token reduction wave 3 (ลดต้นทุนเปิด pane)
- **Lead context ลด −53%** (~15.4k → ~7.2k token โดยประมาณ) — cockpit CLAUDE.md ตัดจาก ~12.1k เหลือ ~4k โดยย้ายตัวอย่าง/reference ทั้งหมดไป `docs/lead/cli-reference.md` + `docs/lead/patterns.md` ให้อ่าน on-demand · กฎ/สัญญาพฤติกรรมอยู่ครบ
- **role memory ต่อ pane โดนคุมขนาดจริงจัง** — entry ที่ agent เขียนยาวเกิน 600 ตัวอักษร (เคยเจอ paste done-report ทั้งย่อหน้า ~1,500 token ต่อ bullet) ถูกตัดเหลือประโยคแรกอัตโนมัติตอน spawn · budget ต่อไฟล์ลด 16k → 6k bytes · header ระบุกฎ "entry ละไม่เกิน 2-3 บรรทัด" กันที่ต้นทาง
- **`.claude/agents/qa.md` ตัดจาก ~4.7k → ~2.6k token** (ยาวผิดปกติเกือบ 2 เท่าของ role อื่น) — พฤติกรรมครบ: verdict rubric, mb surface, shard mode, blocked protocol
- **snapshot `CLAUDE.spawn-*.md` เก่าถูกเก็บกวาดอัตโนมัติ** ตอน spawn (เก็บ 3 ตัวล่าสุดของ pane ที่ปิดแล้ว ไม่แตะ pane ที่เปิดอยู่)
- **ถอด notebooklm MCP ออกจาก Lead** (แทบไม่ได้ใช้ — ลด ~20 tools + instruction block ทุก session)

## [1.0.43] - 2026-08-04

### Fixed (แก้)
- **ข้อความสั้นที่มีหลายบรรทัดถูกตัดกลางทาง** (จาก PR #149 โดย [@than-aa](https://github.com/than-aa)) — LF ดิบที่เขียนลง PTY **คือปุ่ม Enter** ที่ชั้น TUI (`lead_draft_state._ENTER_BYTES` นับ `0x0A` เป็น submit) และ `_sanitize_pane_text` ก็จงใจเก็บ `\n` ไว้สำหรับ task หลายบรรทัด · ผลคือ payload ที่ **สั้นกว่า 200 ตัวอักษรแต่มีหลายบรรทัด** จะถูก submit ตั้งแต่ `\n` แรก แล้วมาถึงแบบขาดเป็นท่อน — เคสที่เจอจริงคือ done-notice หลายอันที่ถูกรวมเป็นก้อนเดียว (`lead_inbox.py:1669`) และข้อความจาก `takkub send`
  - ตอนนี้ payload ที่มีหลายบรรทัด **ห่อ bracketed paste เสมอไม่ว่าสั้นแค่ไหน** → ทั้งก้อนถึงปลายทางพร้อมกัน
  - ผลข้างเคียงที่ตั้งใจ: notice สั้นหลายบรรทัดเปลี่ยนไปใช้ `_PASTE_ENTER_DELAY_MS` (200 ms → 800 ms) มี test pin ไว้แล้วว่าเป็นความตั้งใจ ไม่ใช่ drift
  - ไม่กระทบ provider ตัวไหน — `_paste_payload` ไม่อ่าน provider spec เลย ทุก provider ได้ bracketed paste กับ task spec ปกติอยู่แล้ว
- **มือถือเห็นจำนวน pane ของทั้งทีม ทั้งที่ตั้งให้ mirror เฉพาะ Lead** — `api.pulse()` เป็น reader ตัวเดียวที่ **ตกหล่น** ตอนเพิ่ม `LEAD_ONLY_STREAM` เมื่อ 2026-07-23 (`api.activity` กับ `notify.LeadNotifier` ถูก gate ไปแล้ว) → `total` ยังนับทุก pane ที่เปิดอยู่ และ `working` ยังสะท้อนว่า teammate กำลังทำงาน · ตอนนี้ scope ลงเหลือเฉพาะ entry ของ Lead (`total` เป็น 1 หรือ 0 เท่านั้น ไม่บอกขนาดทีม) · PWA ที่ ship อยู่ไม่ได้เรียก endpoint นี้แล้ว (ใช้ `/api/activity`) แต่ route ยัง live + authenticated จึงยังเป็นช่องรั่วจริงของ API surface
- **error ตอน `--cwd` ผิด โชว์ path ซ้ำสองรอบ** (#150) — โปรเจคที่ตั้ง path ไว้ตัวเดียว (เช่น cockpit เอง) จะได้ "project root" เป็นค่าเดียวกับ configured path อยู่แล้ว เพราะ common parent ของ path เดียวคือตัวมันเอง · ตอนนี้ติดป้าย `(project root)` ที่บรรทัดเดิมแทนการต่อท้ายซ้ำ · โปรเจคหลาย path ยังเห็น root เป็นบรรทัดเพิ่มเหมือนเดิม

### Notes (หมายเหตุ)
- **PR #149 ยังไม่ merge ทั้งก้อน** — รับมาเฉพาะฝั่ง Python (ข้อแรกด้านบน) ส่วน `terminal.html` ติด 3 blocker ที่กระทบผู้ใช้ทุก OS ไม่ใช่แค่ Mac: พิมพ์ `` ` ``/`~` ไม่ได้ (xterm `attachCustomKeyEventHandler` คืน `false` ไม่ได้เรียก `preventDefault` ตัวอักษรเลยค้างใน helper textarea), CJK IME ส่งข้อความที่ยัง compose ไม่เสร็จเข้า PTY, และ Shift+Enter ทิ้ง `\n` ค้างจนปิด fallback ของตัวเอง · รายละเอียดเต็ม: `docs/reviews/2026-08-04-pr149-mac-ime-shift-enter.md`
- **#146 (Playwright MCP บน `qa --plan --shards`) ยังเปิดอยู่** — repro รอบใหม่บนเครื่อง dev: 3 shard แยก config + แยก browser profile จริง แล้ว **connect ได้ทั้ง 3** → per-shard isolation ไม่ใช่สาเหตุ · ระหว่างทางเจอ false lead ที่บันทึกไว้กันคนหลังหลงซ้ำ: `RUNTIME_DIR` ของ dev checkout (`<repo>/runtime/`) กับ installed (`~/.agent-takkub/runtime/`) เป็นคนละที่ ทำให้ดูเผินๆ เหมือนไฟล์ per-shard ไม่ถูกสร้าง

## [1.0.42] - 2026-08-04

รอบนี้เก็บบั๊กจาก issue queue ที่ค้างอยู่ทั้งหมด **8 เรื่อง** (#127, #139–#145) — ส่วนใหญ่เจอตอนใช้งานจริงกับโปรเจค wash-locker เมื่อ 4 ส.ค.

### Fixed (แก้)
- **งานทั้งระบบค้าง 47 นาที — assign แล้วไม่มี pane ขึ้นเลย ต้อง `takkub restart` อย่างเดียวถึงหาย** (#139) — อาการ: สั่ง `takkub assign` 6 รอบ pane โชว์ `empty` ตลอด → root cause: การเรียก **native PTY spawn** (pywinpty/ConPTY) บล็อกยาว **56.9 นาที** (`spawn_native_ms=3,412,178`) โดยถือธง `_spawn_in_progress` ของ FIFO arbiter ไว้ตลอดช่วงนั้น · คิว spawn ถูกระบายได้จาก `finally` ของ spawn เท่านั้น ไม่มีทางเข้าอื่นเลย และ watchdog เป็น diagnostic-only โดยเจตนา → ไม่มีอะไรกู้ได้เอง
  - แก้: หุ้ม native call ด้วย `spawn_pty_bounded()` + `PtySpawnTimeout` (worker thread + join แบบมี timeout · default **30 วินาที** ปรับได้ด้วย `TAKKUB_PTY_SPAWN_TIMEOUT_SEC`) — ครอบทั้ง **Windows (pywinpty) และ macOS/Linux (ptyprocess)** เหมือนกัน · ถ้า timeout แล้ว native call เสร็จช้าตามมาทีหลัง ตัว worker จะ `terminate(force=True)` process นั้นทิ้งเอง ไม่ปล่อยเป็น ghost
  - เพิ่ม **escape hatch ของคิว**: งานที่ค้างหัวคิวเกิน **120 วินาที** (`TAKKUB_SPAWN_QUEUE_STUCK_SEC`) จะถูกปล่อย arbiter + drain คิวอัตโนมัติ โดยเช็คบน tick 5 วินาทีของ idle watchdog (ไม่ต้องรอ spawn ตัวใหม่มาสะดุด)
  - log ที่เคยจมอยู่ใน `events.log`: เพิ่ม `spawn_native_slow` (เกิน 5 วินาที) และ `spawn_native_failed` (พร้อมเวลาที่ใช้จริง) แยกออกมาให้ grep เจอ
  - \+ 3 ไฟล์เทสใหม่ (`test_pty_spawn_timeout.py`, `test_pty_session_spawn_timeout.py`, `test_spawn_queue_stuck.py`)
- **assign ที่ตกเข้าคิวแล้วค้าง — Lead ไม่ได้รับสัญญาณอะไรเลย** (#140) — เดิมแจ้ง Lead เฉพาะตอน spawn **fail** (`[spawn-failed]`) ส่วนทางที่เข้าคิวคืนค่า "queued" แบบเงียบๆ ไม่มี notice ผูกอยู่เลย → Lead ต้องไปไล่อ่าน `runtime/events.log` เองถึงรู้ว่างานไม่ได้ออก · ตอนนี้มี **`[spawn-stuck]`** เด้งเข้า Lead (นับเป็น blocking notice แบบเดียวกับ `[spawn-failed]` — ข้ามคิว digest) พร้อมบอกว่า retry ให้อัตโนมัติแล้ว
- **งานที่ส่งให้ pane ที่กำลังยุ่ง เงียบไป 30 นาทีก่อนจะแจ้ง** (#144) — เดิมตอนเข้าโหมดรอ pane ว่าง ระบบ log แค่ event ไม่แจ้ง Lead แล้วเงียบยาวจนชนเพดาน `BUSY_WAIT_CEILING_SEC` (30 นาที) ถึงค่อยเด้ง `[delivery-unconfirmed]` → เพิ่ม **`[delivery-busy-wait]`** แจ้งครั้งเดียวตั้งแต่วินาทีที่เริ่มรอ (ไม่ flood — ครั้งเดียวต่อการส่ง 1 ครั้ง) ส่วน notice ตอนชนเพดานยังอยู่เหมือนเดิม
- **`takkub assign --cwd <path ผิด>` ตอบ `ok: task queued` ก่อน แล้วค่อย fail ทีหลัง** (#143) — validation อยู่ใน `spawn()` ซึ่งรัน async **หลัง** CLI ตอบ ok ไปแล้ว → Lead เข้าใจว่างานออกไปแล้ว · ตอนนี้ตรวจ cwd **แบบ sync ที่ `cli_server` ก่อน ack** — ผิดคือ exit non-zero ทันที และ error บอก **valid paths ของโปรเจคนั้นทั้งหมด** (ไม่ใช่แค่บอกว่าผิด) · เพิ่มด้วยว่า **root ของโปรเจคเองใช้เป็น cwd ได้แล้ว** (เป็น parent ของทุก path ที่ตั้งไว้อยู่แล้ว) · ตัว check ใน `spawn()` ยังอยู่เป็น backstop สำหรับ caller ที่ไม่ผ่าน socket
- **`takkub issue list` บอกว่าไม่มี issue ทั้งที่เพิ่งสร้างสำเร็จ** (#142) — `issue new` (default = ลง repo agent-takkub) เขียนลง `~/.agent-takkub/.takkub_issues.json` แต่ `issue list` อ่านจาก cwd ของ pane → คนละ store กัน เกือบวินิจฉัยผิดเป็น "ข้อมูลหายหลัง restart" (จริงๆ มีครบ 11 รายการ) · แก้ให้ `list` / `close` / `show` รับ `--cockpit-bug` / `--no-cockpit-bug` แบบเดียวกับ `new` (default ตรงกัน) + **แสดงบรรทัด `scope:` บอกว่ากำลังอ่าน store ไหน** เพื่อไม่ให้ "(no issues)" เปล่าๆ อ่านเหมือนข้อมูลหาย
- **`takkub status` มี ANSI escape ดิบปนจนอ่านไม่ออก** (#145) — regex เดิมครอบไม่ครบ 3 แบบที่เจอจริง: `[?25h`/`[?25l` (private-mode `?`), `[3G` (final byte `G`), และ `]0;…` (OSC — คนละตระกูลกับ CSI) · เปลี่ยนเป็น stripper เต็มสเปค ECMA-48 ครอบทั้ง CSI + OSC
- **`--model` ไม่เช็คว่า model id เป็นของ provider นั้นจริง** (#127) — เคสจริง: ส่ง `--model claude-haiku-4-5` ให้ role ที่ map เป็น gemini → CLI เตือนแล้ว fallback ไป default เงียบๆ · ตอนนี้ **บล็อกตั้งแต่ CLI เมื่อผิด provider ชัดเจน** (เช่น `claude-*` เข้า agy) พร้อม error ที่ชี้ mapping `role → provider` ให้เห็น · ส่วน id ที่ไม่รู้จักแต่ไม่ขัดกับใคร = **เตือนเฉยๆ ไม่บล็อก** (กัน model รุ่นใหม่ที่เพิ่งออกโดนบล็อกผิด) · provider แบบ router (opencode/cursor) ที่รับ model ได้หลายเจ้าโดยออกแบบ = ไม่แตะเลย

### Added (เพิ่ม)
- **`takkub doctor --live`** (#141) — `doctor` ปกติเป็น pure-logic ไม่คุยกับ cockpit **โดยเจตนา** จึงมองไม่เห็น state ใน memory ของ orchestrator: ตอนคิว spawn ค้างอยู่จริง 4 งาน doctor ยังรายงาน "all checks passed — 31 ok" · เพิ่ม endpoint `spawn-queue-status` (read-only) + check `[spawn-queue]` ที่เรียก endpoint นั้นเฉพาะเมื่อใส่ `--live` — คิวค้างเกิน 60 วินาที = FAIL พร้อมบอกให้ `takkub restart` · **`takkub doctor` เปล่าๆ ยังไม่ต้องมี cockpit รันเหมือนเดิม 100%** และถ้า cockpit ปิดอยู่ `--live` จะขึ้น SKIP ไม่ใช่ FAIL

### Changed (เปลี่ยน)
- ruff 0.16.0 → **0.16.1** (ไม่มีโค้ดต้องแก้ตาม) และ **กัน dependabot เสนอ PyQt6 ข้าม minor/major** — PyQt6 ถูก pin ที่ซีรีส์ **6.8 LTS โดยเจตนา** (ผูกกับ check ของ `takkub doctor` ผ่าน `test_version_sync.py`) · PR #138 ที่ขยายเป็น `<6.12` ทำ CI แดงทั้ง 3 OS จึงปิดไป และแทนที่ด้วยกฎ `ignore` ใน `.github/dependabot.yml` (security update ภายใน 6.8.x ยังผ่านได้ปกติ)
- อัป GitHub Actions: `github/codeql-action` 4 → 4.37.4 (PR #137) · `actions/setup-python` 6 → 7 (PR #122)

### Notes (หมายเหตุ)
- **#146 (Playwright MCP ไม่ connect บน `qa --plan --shards`) ยังไม่ปิด** — ไล่โค้ดแบบ static ครบทั้ง argv, provider resolution, env injection และ policy lookup แล้ว **ไม่พบบั๊กเชิงโครงสร้าง** (`--mcp-config` ถูกส่งเข้า shard pane ถูกต้อง, per-shard config ถูกสร้างครบ) · สาเหตุที่เหลือเป็นเรื่อง **timing/contention ตอน runtime** ซึ่งพิสูจน์ได้เฉพาะ repro สดเท่านั้น — บันทึกหลักฐาน + repro plan ไว้ที่ `docs/audit/2026-08-04-issue-146-playwright-shards.md`
- **ต้อง restart cockpit** ถึงจะได้ engine fix ของ #139/#140/#143/#144 (โค้ดที่รันอยู่เป็นตัวเก่าใน memory)

## [1.0.41] - 2026-08-03

### Added (เพิ่ม)
- **ตั้งระดับ Effort (ความลึกในการคิด) ได้เองต่อ role** — Settings → Providers & Roles มีช่อง **Effort** เพิ่มมาข้างช่อง model ของแต่ละ role · เดิมค่านี้ hardcode อยู่ในโค้ด (`_ROLE_MODEL_TIERS`) ปรับได้ทางเดียวคือ env `TAKKUB_TEAMMATE_EFFORT` ซึ่งมีผลทั้งระบบพร้อมกัน
  - เก็บใน `role-models.json` ไฟล์เดิม (ที่เก็บ provider+model อยู่แล้ว) แบบ sparse — เลือก "(ตามค่าเริ่มต้นของ role)" = ไม่เขียนลงไฟล์ · ไฟล์เก่าที่ไม่มีค่านี้ยังโหลดได้ปกติ
  - **รู้ว่า CLI ไหนรับอะไรได้จริง**: claude รับ `low/medium/high/xhigh/max` · codex รับ `low/medium/high` (ผ่าน `-c model_reasoning_effort=`) · agy/opencode/kimi/cursor **ไม่รองรับ** (agy ฝัง effort ไว้ในชื่อ model อยู่แล้ว เช่น `gemini-3.1-pro-high`) → ช่องจะ disable พร้อมบอกเหตุผล
  - **`claude-haiku-4-5` ไม่รองรับ effort** (CLI จะ error ถ้าส่งไป) → เลือก model นี้เมื่อไหร่ ช่อง Effort ปิดทันทีและไม่ส่ง flag แม้เคยตั้งค่าไว้
  - ลำดับความสำคัญ: **ค่าที่ตั้งใน Settings > env `TAKKUB_TEAMMATE_EFFORT` > ค่าเริ่มต้นของ role**
  - เปลี่ยน provider/model แล้วรายการอัปเดตทันที · ค่าที่ใช้ไม่ได้จะไม่ถูกลบเงียบ — คงไว้จนกด Save & Apply แล้วค่อยตัดพร้อมแจ้ง

### Fixed (แก้)
- **macOS: เปิดแอปจาก Finder/Launchpad/Dock แล้วหา CLI ไม่เจอ** (จาก PR #136 โดย [@than-aa](https://github.com/than-aa) ทดสอบบน Mac Intel i7) — แอป GUI บน mac **ไม่ได้รับ PATH ของ shell** ทำให้ตอน boot มองไม่เห็น `codex` / `agy` / `opencode` / `npm` → provider ที่ตั้งไว้ถูกมองว่า "ใช้ไม่ได้" แล้ว degrade กลับเป็น claude **ทุกครั้งที่เปิดใหม่** (อาการที่ผู้ใช้เห็นคือ "ตั้ง Lead เป็น codex แล้วไม่จำค่า")
  - `ensure_gui_path()` เติม path มาตรฐานเข้า PATH ตอน boot: Homebrew ทั้ง **Apple Silicon (`/opt/homebrew/bin`) และ Intel (`/usr/local/bin`)**, nvm, fnm, n, volta, asdf, `~/.local/bin`
  - หา `npm` เจอแม้ไม่อยู่ใน PATH — ครอบทั้ง Windows (`%APPDATA%\npm`, nodejs, `npm.cmd/.exe`), macOS และ Linux
  - **แก้บั๊กเลือก Node ผิดเวอร์ชัน**: การเรียงโฟลเดอร์ nvm แบบข้อความทำให้ `v9` มาก่อน `v20` (เพราะ `'9' > '2'`) เลยได้ Node เก่ากว่า — เปลี่ยนเป็นเรียงตามเลขเวอร์ชันจริง
  - รวมโค้ดค้นหาที่เคยซ้ำกัน 3 ที่ (`claude_update.py`, `update_panel.py`, `config.py`) ให้เหลือที่เดียว
  - เอาการเรียก PATH-bootstrap ออกจาก `_provider_available()` (ถูกเรียกทุกครั้งที่ spawn/เปิด Settings) + memoize ให้ทำงานจริงครั้งเดียวต่อการเปิดแอป
- **macOS: icon ไม่ขึ้นบน Dock / App Switcher** และเพิ่ม launcher ลง `~/Applications` ให้เปิดจาก Launchpad ได้ (PR #136)
- **`_ROLE_MODEL_TIERS` ยังชี้ `claude-opus-4-8`** — ตารางนี้อยู่คนละที่กับ dropdown ใน Settings เลยตกหล่นตอนอัปรายชื่อ model รอบที่แล้ว (1.0.40) · อัปเป็น `claude-opus-5` แล้ว พร้อมคอมเมนต์ชี้จุดที่ต้องแก้คู่กันเวลามีรุ่นใหม่

### Notes (หมายเหตุ)
- เครื่อง dev และ CI (`macos-latest`) เป็น **Apple Silicon** ทั้งคู่ — path ของ Homebrew ฝั่ง **Intel (`/usr/local/bin`) ยืนยันด้วยเทสที่จำลอง filesystem เท่านั้น** ยังไม่ได้รันบนเครื่อง Intel จริง (ขอให้ผู้ส่ง PR ช่วยยืนยันไว้แล้ว)
- ส่วนที่ PR #136 แถมมาแต่ไม่รับเข้า: การแก้ `save_role_overrides()` (ตรวจแล้วไม่ได้เปลี่ยนพฤติกรรมจริง + เสี่ยงลบค่าที่สัญญาว่าจะเก็บ) — รายละเอียดในรีวิว `docs/reviews/2026-08-03-pr136-mac-intel.md`

## [1.0.40] - 2026-08-03

### Fixed (แก้)
- **หน้าต่างดำเด้งแว๊บๆ ตอนเปิด cockpit (user รายงานว่า "รู้สึกเหมือนโดนไวรัส")** — cockpit รันใต้ `pythonw.exe` ซึ่งเป็น GUI process ที่ไม่มี console ของตัวเอง · บน Windows เมื่อ process แบบนี้เรียกโปรแกรม console (git.exe / npm / node) โดยไม่ใส่ `creationflags=CREATE_NO_WINDOW` ระบบจะ **สร้าง console หน้าต่างใหม่ให้ลูกทุกครั้ง** = หน้าต่างดำแว๊บแล้วหาย (การ redirect `capture_output` ไม่ช่วย — คนละเรื่องกัน)
  - พิสูจน์ด้วยตัวเลขจริง (harness รันใต้ `pythonw`): ลูกที่ไม่มี flag → `GetConsoleWindow()` = `396036` (มี console จริง) · ใส่ flag → `0`
  - จุดที่ทำให้เห็นตอน boot: **git ของระบบ worktree** (`prune_orphan_worktrees_boot()` รันทุกครั้งที่เปิดแอป), `git ls-files` ตอนเปิดโปรเจค, เช็ค npm อัปเดตหลัง boot, และตอน spawn pane ของ codex
  - แก้ **13 จุด** ที่ขาด flag (worktree · skill scan · update panel/worker · mcp bridge · issues · browser · limit status · remote settings/tunnel · skills page) — ค่าเป็น `0` บน macOS จึงไม่กระทบฝั่ง mac
  - เหลือ **1 จุดที่ตั้งใจไม่แก้**: `takkub issue new` ที่เปิด `$EDITOR` (vim/nano/notepad) แบบพิมพ์โต้ตอบ — ต้องใช้ console จริง ถ้าซ่อนจะพิมพ์ไม่ได้ · กำกับด้วยคอมเมนต์ `# subprocess-console-ok:`
  - **กันกลับมาเป็นซ้ำ**: เพิ่มเทสที่เดินอ่าน AST ทุกไฟล์ใต้ `src/agent_takkub/` (136 ไฟล์) แล้วฟ้องทันทีถ้ามี subprocess ใหม่ที่ลืม `creationflags` (ยกเว้นได้ด้วยคอมเมนต์ระบุเหตุผล) · QA ทดสอบแล้วว่าฟ้องแดงจริงเมื่อจงใจใส่โค้ดผิด
- **แถบนับ token คิดเปอร์เซ็นต์ผิดสำหรับ model รุ่นใหม่** — ตารางขนาด context ผูกกับชื่อที่มี `[1m]` ต่อท้ายเท่านั้น ทำให้ `claude-opus-5` / `claude-sonnet-5` / `claude-fable-5` / opus-4.x / sonnet-4.6 (ซึ่ง context **1M เป็นค่า default อยู่แล้ว**) ถูกคิดเป็น 200k → pane ที่ใช้ไป 150k โชว์ ~75% ทั้งที่จริง ~15% · ตอนนี้ผูกกับชื่อ model ตรงๆ และจับ `[1m]` ด้วย regex (ครอบคลุมรุ่นใหม่ที่ยังไม่อยู่ในตารางด้วย)

### Changed (เปลี่ยน)
- **รายชื่อ model ใน Settings → Providers & Roles เป็นรุ่นล่าสุด** — ของเดิมเป็น snapshot เดือน ก.ค. และหลายตัวใช้ไม่ได้จริง · รอบนี้ดึงจาก CLI ที่ติดตั้งอยู่บนเครื่องจริง ไม่ได้เดา:
  - **claude**: `claude-opus-5` ขึ้นเป็นตัวหลัก (เดิมสุดที่ `claude-opus-4-8`) · มี `claude-sonnet-5` / `claude-haiku-4-5` / `claude-fable-5` · เก็บ `claude-opus-4-8` ไว้เป็นรุ่นเก่าที่ยังใช้ได้
  - **codex**: `gpt-5.6` เดี่ยวไม่มีแล้ว กลายเป็น `gpt-5.6-sol` / `-terra` / `-luna` (ยืนยันจาก cache ของ codex เอง) · ตัด `gpt-5.3-codex` ที่หายไปแล้วออก
  - **gemini (agy)**: เปลี่ยนจากชื่อโชว์ (`"Gemini 3.5 Flash"` ซึ่งใส่แล้วใช้ไม่ได้) เป็น token จริงที่ `--model` รับ เช่น `gemini-3.6-flash-high`, `gemini-3.1-pro-high`
  - **opencode**: `anthropic/claude-opus-5`, `anthropic/claude-sonnet-5`
  - **kimi / cursor**: คงค่าเดิม + คอมเมนต์ระบุชัดว่า **ยังยืนยันไม่ได้** (kimi ไม่มีคำสั่งลิสต์ model, cursor CLI ไม่ได้ติดตั้งบนเครื่องนี้) — ไม่เดาให้
  - ทุกช่องยังพิมพ์เองได้เหมือนเดิม (CLI ออกรุ่นใหม่เร็วกว่ารอบ release)
- `plan_tier.PRO_LEAD_MODEL` → `claude-opus-5` (เจตนาเดิมคือ "Opus ตัวล่าสุดที่ไม่ใช่ 1M variant")

## [1.0.39] - 2026-07-28

### Added (เพิ่ม)
- **แท็บ 🌿 Git ใน Task dock — ดูสถานะ git ของโปรเจคที่เปิดอยู่ได้ในที่เดียว** · dock ขวา (chip `📋 Tasks` / Ctrl+Shift+T) แยกเป็น 2 แท็บ `📋 Tasks` / `🌿 Git`
  - tree แบบเดียวกับ task list: 1 แถวต่อ repo → **branch ปัจจุบัน · ↑ahead ↓behind เทียบ upstream · ●modified +untracked (หรือ `clean`)** กางออกเห็น **commit ล่าสุด 8 ตัว** (sha สั้น · subject · เวลาแบบ "2 hours ago") และหมวด **`wt/*` worktrees** ที่ pane isolation สร้างไว้ (commits ahead + dirty)
  - **โปรเจคที่มีหลาย repo รองรับเต็ม** — path key ทุกอันใน `projects.json` ถูกอ่านแยกกัน แล้ว **ยุบ key ที่ชี้ repo เดียวกัน** ด้วย `git rev-parse --show-toplevel` (monorepo ไม่โชว์ซ้ำ · repo แยกจริงโชว์ครบทุกตัว) · path ที่ไม่ใช่ git repo โชว์เป็นแถวสีเทาบอกเหตุ ไม่ใช่หายเงียบ
  - engine ใหม่ `git_status.py` (ไม่มี PyQt — เทสแยกได้) เรียก git ผ่าน subprocess ที่มี timeout, ไม่เด้งหน้าต่าง console บน Windows, และ**ไม่ raise ทุกกรณี** (git หาย / timeout / repo พัง → แถว error)
  - อ่าน git ใน **worker thread** เสมอ ไม่บล็อก UI · refresh เมื่อสลับโปรเจค/สลับมาแท็บ Git/กดปุ่ม ↻ และทุก 30 วิ **เฉพาะตอน dock เปิดและแท็บ Git ถูกเลือกอยู่** (ยุบ dock หรือสลับแท็บ = หยุด poll ทันที)

### Changed (เปลี่ยน)
- **Task List โชว์เฉพาะโปรเจคของ tab ที่เปิดอยู่** (ตามที่ user ขอ) — เดิมไล่ทุกโปรเจคใน `projects.json` มากองรวมกันในลิสต์เดียว ทำให้หางานของโปรเจคตัวเองไม่เจอ · ตอนนี้ผูกกับ tab ที่ active: สลับโปรเจค card เปลี่ยนตาม, card ของโปรเจคอื่นถูก**เอาออกจริง** (รวม avatar ใน rail ตอนยุบ) และ event `ledgerChanged` ของโปรเจคอื่นถูกข้าม

### Fixed (แก้)
- **#134 (HIGH) งานที่เพิ่ง spawn ถูก paste ซ้ำ 2 ก้อนติดกันจนกลายเป็นข้อความเพี้ยน** — pane ที่ preload task ผ่าน system-prompt จะได้ trigger สั้นๆ 1 บรรทัด แต่ตัวกู้ paste มองว่าหาย เลย paste ซ้ำ กลายเป็น `...block now.Start the current task from the one-shot system-prompt block now.` แล้ว submit ทั้งก้อน (หลักฐาน: `task_deliver_repaste` 2 ครั้ง 10:24:34 / 10:32:18 ตามหลัง `spawn_initial_task_preloaded` ทันที บน 1.0.38 ที่มี fix #133 ครบแล้ว)
  - สาเหตุ: ข้อความสั้นบรรทัดเดียว **ไม่มี `[Pasted text]` placeholder** ให้ตรวจ พอ CR ลงไปแล้วช่องพิมพ์ก็ว่าง → สัญญาณ "ready + ช่องว่าง" แยกไม่ออกระหว่าง *ส่งไปแล้ว* กับ *ยังไม่ได้ส่ง* → เดาผิดข้างเดียวก็ paste ทับทันที
  - trigger ตัวนี้เปลี่ยนไปใช้โหมด **CR-only** (`allow_repaste=False`) — กด Enter ซ้ำได้ แต่**ห้าม paste ซ้ำเด็ดขาด** · ถ้า trigger หายจริง idle watchdog (`[auto-reminder]`) ยังกู้ให้เหมือนเดิม · **การส่ง task ปกติไม่เปลี่ยน** (ยังกู้ paste ที่ถูกกลืนจริงตาม #26)
  - เพิ่ม log `task_deliver_verify_decision` ที่จุดตัดสินใจกู้ทั้ง 4 จุด (บันทึก ready / มีข้อความค้าง / มี output ใหม่ / เงียบมากี่วินาที) — ครั้งหน้ามีหลักฐานตรงๆ ไม่ต้องเดาจากจำนวนครั้งที่ retry
- **#135 hook ของ plugin หมดเวลาแล้วผลถูกทิ้งตอนเปิดหลาย pane พร้อมกัน** — ขึ้นข้อความแดงในจอ pane ว่า `UserPromptSubmit hook timed out after 5s — output discarded` · ต้นเหตุคือ plugin ตั้ง timeout ของตัวเองไว้ต่ำ (pordee = 5 วินาที ทั้ง `SessionStart` และ `UserPromptSubmit`) ซึ่ง node เย็นๆ ตอน fan-out หลาย pane ทำไม่ทัน
  - ก่อน inject plugin เข้า pane cockpit จะ **ยก timeout ที่ต่ำกว่า 30 วินาทีขึ้นเป็น 30** ให้อัตโนมัติ (ปรับได้ด้วย env `TAKKUB_PLUGIN_HOOK_TIMEOUT_FLOOR`) ทั้งใน `.claude-plugin/plugin.json` และ `hooks/hooks.json` · เขียนแบบ atomic และ**เขียนเฉพาะตอนค่าเปลี่ยนจริง** · ทำใหม่ทุกครั้งที่ spawn เพราะ plugin update ทับค่ากลับ · manifest พังหรือเขียนไม่ได้ = ข้ามเงียบ ไม่ทำให้ spawn ล้ม · มี log `plugin_hook_timeout_raised` ตอนยกจริง

## [1.0.38] - 2026-07-28

### Fixed (แก้)
- **#133 (HIGH) เปิดหลาย pane พร้อมกันแล้ว pane ค้างไม่เริ่มงาน** — fan-out จาก Multi mode ทำให้ trigger `Start the current task from the one-shot system-prompt block now.` ถูก **paste ทับซ้อน 4 ก้อนในช่องพิมพ์และไม่เคยถูก submit** · Lead เองก็ได้ notice ซ้ำและ **ตัวอักษรเพี้ยน** (`isolawted`, `fkontend-2`, `Imerge`) จากการเขียนชนกันใน PTY เดียว · เกิดทุกครั้งที่ fan-out
  - **สาเหตุที่ 1 — ตัดสินด้วยนาฬิกาที่หยุดเดิน:** ตัวตรวจว่า paste หายหรือไม่ อ่านจากสถานะที่ Qt main thread เป็นคนอัปเดต (จอที่ render แล้ว, timestamp ของ output ล่าสุด, ช่วง grace) · fan-out ทำให้ event loop ค้างทีละ ~1 วินาที แล้ว timer ของ verify ที่ค้างคิวไว้จะ **ยิงพรวดพร้อมกันทันทีที่คิวคลาย** ทำให้ grace ที่ตั้งใจให้กินเวลาจริงหลายวินาทียุบเหลือหลักมิลลิวินาที — paste ที่แค่ยังวาดไม่เสร็จจึงถูกตัดสินว่าหาย แล้วโดน repaste ทับ (หลักฐานจริง: `task_deliver_repaste` 3 ครั้ง/pane ห่างกัน ~1 วินาที ขนาบด้วย `main_thread_stall` 938ms / 1125ms / 1141ms)
  - ตอนนี้เช็ค heartbeat ของ main thread ก่อนทุกครั้งที่จะตัดสิน ถ้าเพิ่งค้างจะ **เลื่อนการตัดสินโดยไม่กินโควตา repaste** (จำกัด 4 ครั้ง) — paste ที่หายจริงยังกู้ได้เหมือนเดิม
  - **สาเหตุที่ 2 — เขียนชนกัน:** log มี `remaining:3` ซ้ำ = มี verify chain 2 เส้นเขียนเข้า Lead พร้อมกัน · `_pump_lead_notify` กับ `_force_deliver_done_notices` ใช้ guard ร่วมกันแล้ว ปล่อยคืนผ่าน callback ตอน chain จบ ทำให้เขียนได้ทีละเส้น · เคสที่ถูกกันไว้จะไม่ดึงคิวออก ของยังอยู่ครบให้รอบถัดไปส่ง

## [1.0.37] - 2026-07-27

### Fixed (แก้)
- **#132 (HIGH · แก้ของที่หลุดไปกับ 1.0.36) boot sweep อาจลบงานที่ยังไม่ commit** — `prune_orphan_worktrees_boot()` รันเองทุกครั้งที่เปิด cockpit แล้วลบ orphan worktree **ทั้งโฟลเดอร์** โดยตัดสินจาก metadata ล้วน (ไม่มี `.git` / resolve repo ไม่ได้ / ไม่อยู่ใน `git worktree list`) ซึ่งไม่ได้แปลว่าไม่มีอะไรจะเสีย — worktree ที่ `.git` pointer หายแต่ยังมีไฟล์ที่ไม่เคย commit จะหายถาวรโดยไม่มีใครสั่ง · เคสจริง: ตอนเก็บกวาดพื้นที่พบ orphan 3 ตัว โดยตัวหนึ่งมีไฟล์ที่ไม่ใช่ node_modules อยู่ ~96 MB
  - sweep อัตโนมัติลบได้เฉพาะสิ่งที่ **สร้างใหม่ได้แน่นอน**: โฟลเดอร์ว่าง หรือมีแต่ `node_modules` และต้อง clean + ไม่มี commit ค้างบน branch
  - orphan ที่ยังมีไฟล์ source ถูกเลื่อนไปหมวดใหม่ `orphan-worktrees-review` (ระดับ review) ต้องสั่งเองด้วย `takkub prune --level review --category orphan-worktrees-review --yes` และ CLI **พิมพ์ path ที่จะหายให้เห็นก่อนลบเสมอ**
  - `classify_worktree()` เติม `dirty`/`branch`/`ahead` ให้เคสที่ยังอ่าน git ได้ แทนที่จะ return ทันทีที่ path หลุดจาก `git worktree list`
- **#130 `delivery-unconfirmed` เตือนผิดทุกครั้งที่ pane กำลังทำงาน** — เกณฑ์เดิมคือ "ไม่ถึง ready prompt ใน 90 วินาที" ซึ่ง pane ที่กำลังรันงานยาว (เช่น full test suite 6 นาที) ก็เข้าเงื่อนไขเดียวกัน · วันที่ 2026-07-27 เตือนผิด **6 จาก 6 ครั้ง** (ทุกเคส `takkub status` แสดง state=working และจบด้วย done ปกติ) ทำให้ notice นี้ไร้ความหมาย และมันยังสั่งให้ Lead re-assign ซึ่งจะส่งงานซ้ำให้ pane ที่ทำอยู่
  - แยก busy ออกจาก stuck ด้วยสัญญาณ PTY output (provider-agnostic — codex/agy เหมือน claude ไม่ต้อง parse ข้อความ) เตือนเฉพาะเมื่อ pane เงียบต่อเนื่องเกิน `STALL_THRESHOLD_SEC` ซึ่งเป็นเกณฑ์เดียวกับที่ `takkub status` ใช้บอกว่า pane stalled
  - มีเพดานรวม `BUSY_WAIT_CEILING_SEC` (default 1800s · env `TAKKUB_BUSY_WAIT_CEILING_SEC`) กัน pane ที่ **ค้างแบบมีเสียง** (TUI วน redraw แต่ไม่รับ input) รอไม่รู้จบจนไม่มีใครรู้ — ครบเพดานจะเตือนด้วยข้อความและ log event **คนละแบบ** กับเคสเงียบ จะได้ไม่วินิจฉัยผิดทาง
- **#131 เทส watchdog flaky บน CI** — `test_single_instance_watchdog.py` ใช้ `sleep()` เวลาคงที่แล้ว assert ผลของ daemon thread ทันที ซึ่งแพ้ runner ที่ CPU ถูกแชร์ (แดงแล้วผ่านเองตอน re-run โค้ดชุดเดิม) · เปลี่ยนเป็น poll-until-condition (เพดาน 5 วินาที) 3 จุด และขยาย margin ให้เคสที่พิสูจน์ว่า "ไม่เกิด" ซึ่ง poll ไม่ได้ · ยืนยันด้วยการรัน 15 รอบ รวม 5 รอบภายใต้ CPU stress

## [1.0.36] - 2026-07-27

### Added (ใหม่)
- **`takkub disk` / `takkub prune` — ดูว่าอะไรกินพื้นที่ แล้วเลือกลบได้** (`disk_usage.py`) · `disk` รายงาน DATA_HOME แยกหมวดพร้อมป้ายความปลอดภัย **safe / review / never** (+`--json`) · `prune` **dry-run เป็นค่าเริ่มต้น** ต้อง `--yes` ถึงลบจริง เลือกได้ด้วย `--category` / `--level` / `--older-than` · หมวด `never` (venv, config, tasks, worktree ที่ยังใช้งาน) ถูกปฏิเสธเสมอแม้สั่งเอง · ทุกเป้าหมายถูก resolve แล้วเช็คว่าอยู่ใต้ DATA_HOME จริง กัน path escape
  - **หมวด `node-modules`** — สแกน `node_modules` ทุกชั้นใต้ `worktrees/` แยก **orphan** (worktree ที่ git ไม่รู้จักแล้ว = ลบได้เลย) ออกจากตัวที่ยังใช้งาน (ข้ามโดยอัตโนมัติ ต้อง `--include-live` เอง) — เคสจริงจากเครื่อง user: `~/.agent-takkub` บวมถึง **14.5 GB / 472,973 ไฟล์** โดย 8.1 GB เป็น worktree ซาก
  - **Windows long-path** — ลบผ่าน `\\?\` extended-length prefix + ปลด read-only แล้วลองซ้ำ และ **รายงานไฟล์ที่ลบไม่ออกเสมอ ไม่เงียบแล้วบอกว่าสำเร็จ**
  - boot auto-prune กวาด orphan worktree (เฉพาะระดับ safe) ต่อจาก transcript/browser-profile prune เดิม
- **agy conversation แยกตามโปรเจคแล้ว (#132)** — เดิม cockpit ไม่เคยส่ง `--project` ให้ agy ทำให้ทุกบทสนทนาตกลงถัง `default-cli-project` ถังเดียว (วัดจริง: **212 conversation จาก 11+ โปรเจคปนกัน**) กด resume ทีเดียวเห็นทุกโปรเจค · ตอนนี้ resolve project id จาก registry ของ agy เองแล้วส่ง `--project <id>` (ไม่เจอ → `--new-project` ซึ่ง agy จะจดโฟลเดอร์ให้เอง = สร้างครั้งเดียวต่อ cwd) · กันสร้างซ้ำตอน spawn ขนานด้วย in-process claim + poll registry แบบมี timeout · ทำผ่าน `ProviderSpec` (`project_scope_flag/_resolver/_new_flag`) ไม่ hardcode ชื่อ provider ใน spawn path

### Changed (ปรับ)
- **เตือน context น้อยลงมาก** — เดิมมี 3 ช่องซ้อนกัน (badge 80% + session cap + **paste ข้อความเตือนเข้า pane**) และ cap เป็นเลขตายตัว 180k ไม่ผูกกับ context window จริง ทำให้ session 1M โดนเตือนตั้งแต่ใช้ไปราว 18% (พบใน log 21 ครั้ง prompt 503k–538k) · ตอนนี้ **cap = สัดส่วนของ context window จริง** (default 0.85 · `0` = ปิด · เลขเดิมแบบ token ยังใช้ได้) · **ตัด tray toast ทั้ง 2 จุด** · **ตัดการ paste advisory เข้า pane ทิ้ง** (CLI auto-compact จัดการเองอยู่แล้ว) เหลือ status bar บรรทัดเดียวตอนข้าม cap · badge %/สีบน pane header + tab ยังอยู่ครบ

### Fixed (แก้)
- **#129 token meter อ่าน session ของ pane อื่น เมื่อหลาย role ใช้ cwd เดียวกัน** — โค้ดเลือก "ไฟล์ JSONL ใหม่สุดใน cwd" แทนที่จะยึด session uuid ของ pane ตัวเอง โดย docstring เขียนสมมติฐานไว้ว่า "one-pane-per-cwd ทำให้ปนกันไม่ได้" ซึ่งไม่จริงกับโปรเจค single-repo · เห็นสดๆ ตอน qa pane เพิ่ง spawn 2 วินาทีแล้วถูกรายงานว่าใช้ 185k tokens (เลขของ Lead) · ตอนนี้ยึด `<uuid>.jsonl` ตรงๆ ตามกติกา exact-uuid-หรือไม่แสดงเลย (ไม่เดา)
- **CI แดงมาตั้งแต่ 2026-07-24 โดยไม่มีใครเห็น** — `pyproject` ขอ `ruff>=0.7` แบบลอย ทำให้ CI ลง **0.16.0** ขณะที่เครื่อง dev อยู่ 0.15.12 และ pre-commit ปักไว้ 0.15.13 → gate ในเครื่องผ่าน แต่ CI ล้มที่ `ruff check` **ก่อนได้รัน pytest เลย** (รวมถึง commit ที่ release 1.0.32/1.0.33/1.0.35) · ตรึง `ruff==0.16.0` ให้ตรงกันทั้ง 3 ที่ + กัน ruff ไปไล่ `worktrees/**` (เครื่อง dev lint 503 ไฟล์ ขณะที่ CI เห็น 362) และ `*.md`
- **เทสที่ผูกกับสภาพเครื่องที่รัน** — พอ CI รัน pytest ได้อีกครั้งจึงโผล่มา: path แบบ Windows ที่ต้อง lowercase (แดงบน Linux ซึ่ง case-sensitive ถูกต้องแล้ว), เทสที่เรียก binary `codex` จริง, `TERM` ที่รั่วจาก shell ของ host, และ macOS runner ที่มี Chrome จริงที่ `/Applications` ชนะ fixture เสมอ (แยก path ออกเป็น const ให้ monkeypatch ได้ ค่า default ไม่เปลี่ยน) · รวมถึง `~/.gemini` จริงที่หลุดเข้าเทส 6 จุด
- **PtySession re-export หลุดหาย** ทำให้เทส 112 ตัวพัง — `orchestrator.py` เป็น re-export façade โดยเจตนา (มี per-file F401 ignore กำกับ) แต่ import ถูกลบเพราะดูเหมือนไม่ถูกใช้ · คืนกลับ + เพิ่มเทสที่ทำให้การลบ re-export แดงที่จุดเดียวแทนที่จะพัง 112 จุดกระจาย

## [1.0.32] - 2026-07-24

### Fixed (แก้)
- **#126 agy pane "ตายเงียบ" — task ค้างใน composer ไม่ถูก submit** — ระหว่าง agy ขึ้น "Signing in / Verifying your account" (Google eligibility check ฝั่ง server) จอยังโชว์ idle footer ทำ cockpit เข้าใจว่า ready → paste แล้ว Enter โดน swallow → pane นั่งเงียบจน user ต้องสั่งซ้ำเอง (เจอ 3 เคสใน 1 วัน) · ตอนนี้ marker ทั้งสองเป็น **ready hard-blocker**: cockpit รอให้พ้น check ก่อนส่ง + submit verification/resend หลังพ้น (calibrate จาก transcript จริง แนวเดียวกับที่เคยแก้ codex #99)

## [1.0.31] - 2026-07-24

### Fixed (แก้)
- **#125 (HIGH) agy pane เปลี่ยน model เองเมื่อเจอ `--effort`** — regression จาก 1.0.29: role tier effort ที่ inject ให้ agy ชนกับ model ที่ user ตั้งไว้ (slug ของ agy encode effort อยู่แล้ว เช่น `gemini-3.1-pro-low`) แล้ว agy ตอบโต้ด้วยการ**ทิ้ง model ไปใช้ default เงียบๆ** · ตัด `effort_flag` ฝั่ง agy ทิ้ง (หลักการ: flag เสริมห้ามทำ model เปลี่ยน) — claude/codex ยังได้ effort ตาม tier ปกติ
- **`browser_chrome` อ่าน env จริงของ host ทั้งที่ caller ส่ง dict ว่าง** — `env or os.environ` ทำ `{}` (falsy) fallback ไป host env → `CHROME_BIN` รั่วเข้า resolution · แก้เป็น None-check + regression test

## [1.0.30] - 2026-07-24

### Added (ใหม่)
- **Lead Inbox Digest** — done notices + peer CC ที่มาเป็น burst ถูกรวมส่งเข้า Lead เป็น**ข้อความเดียว** (window 60 วิ · `TAKKUB_INBOX_DIGEST_MS`, `0` = ปิดกลับพฤติกรรมเดิม) ลดการปลุก Lead ให้ลาก context เต็มซ้ำต่อ notice (~5.1M tokens/7วันจาก audit) · `[FAILED]` / spawn-failed / delivery-unconfirmed **ไม่เข้า digest** ส่งทันทีและแซงคิว · auto-chain handoff ถูกแนบต่อท้าย digest ใน turn เดียวกัน — ลำดับ "เห็น done ก่อน act" คงเดิม
- **เลือก model ต่อ assign ได้** (`takkub assign --model <id>`) — ยิงงาน scan/audit รอบแรกด้วยรุ่นถูก (haiku/flash) แล้ว escalate เป็นรุ่นใหญ่เฉพาะรอบ final ตามกลยุทธ์ Hybrid Tiered Scanning · precedence: **assign > role > provider > CLI default** (ชนะ `TAKKUB_TEAMMATE_MODEL` — แคบสุดชนะ) · provider ที่ไม่มี `model_flag` = error ชัดตอน assign ไม่เงียบ · มีผลเฉพาะ pane ที่ spawn ใหม่
- **Browser QA ผ่าน `mb` ใช้ได้ทุก provider บน Windows (#123)** — cockpit จัดการ Chrome lifecycle เอง (module ใหม่ `browser_chrome.py`: launch native / reuse / cleanup ผ่าน CDP 9222 ตามทางที่พิสูจน์ empirical ใน issue) · `takkub doctor --fix` ติดตั้ง mb ให้ (run ปกติ = read-only) · #92 (mb+shard ชน CDP) บังคับที่ `pane_guard` แล้ว ไม่ใช่แค่ prose

### Changed (ปรับ)
- **Idle reminder ไม่ปลุก model แล้ว** — เตือน pane ที่ลืม `takkub done` ผ่าน **UI notice (status bar + tray)** แทนการ write+Enter เข้า PTY (เดิมปลุก model turn เต็ม ~296k tokens/ครั้ง) ใช้ได้ทุก provider (#103) · ยังมี escalation: idle ต่อเนื่องเกิน N รอบ (`TAKKUB_IDLE_REMIND_ESCALATE_ROUNDS`, default 3, `0` = UI-only ตลอด) ค่อย inject PTY หนเดียว — pane ที่เสร็จจริงแล้วเงียบยังถูกดันให้รายงาน

### Fixed (แก้)
- **#121 codex pane ค้าง "Starting MCP servers" ทั้งที่ policy ไม่ให้ MCP** — MCP รั่วจาก `~/.codex/config.toml` ระดับ user เพราะ codex merge config table · ตอนนี้ role ที่ policy deny-all จะถูกปิดรายตัวผ่าน `codex mcp list --json` + `features.plugins=false` (session-scoped, fail-closed, ไม่แตะไฟล์ user) · provider อื่นยังไม่มี surface เทียบเท่า — ระบุ gap ใน spec (#103)
- **`$TAKKUB_ARTIFACTS_DIR` หายจาก pane gemini** — ย้ายการ stamp เข้า env builder (`pane_env`) โดยตรง provider branch ที่ early-return ก็ไม่ทำหลุดอีก
- **#124 ปิดแบบ invalid diagnosis** — "one-shot delivery ไม่ทำงาน" ที่รายงานไว้ แท้จริง pointer เป็น by-design ของ role ที่ map เป็น codex/agy (ไม่มี system-prompt-file) — claude pane preload ปกติมาตลอด · ได้ของแถม: assign event มี `initial_delivery_reason` แยกเหตุชัด (provider-unsupported / fallback-after-fail / preloaded) + retry/queue path hardening + integration test 3-pane ผ่าน QTimer จริง

## [1.0.29] - 2026-07-24

### Added (ใหม่)
- **ลด token ชุดแรก (จาก audit ข้อมูลจริง 7 วัน = 4.34B tokens, 98.25% เป็น cache reads)** — report เต็มที่ `docs/qa-reports/2026-07-24-token-audit.md`:
  - **session-cap watchdog** (`session_cap.py`) — pane ที่ prompt ทะลุ cap (default 180k · `TAKKUB_SESSION_CAP_TOKENS` / QSettings) เตือนแบบ edge-trigger: teammate ได้ advisory ให้จบงานก่อนแล้ว `/compact` (รอ ready prompt เสมอ ไม่ตัดกลางงาน) · Lead ได้แค่ UI notice ไม่ auto-compact เด็ดขาด · เฉพาะ claude pane (provider อื่นไม่มี JSONL ให้อ่าน — #103 gap ระบุแล้ว)
  - **one-shot spawn task delivery** — assign ที่ spawn pane ใหม่ฝัง task เต็มเข้า `--append-system-prompt-file` + trigger สั้นๆ แทน pointer→Read round-trip (~60k tokens/spawn) · pane รันอยู่/provider อื่น = pointer เดิม · **known gap #124: ยังไม่ engage ตอน staggered fan-out**
- **reasoning effort ต่อ provider** — role tier effort มีผลกับ pane ที่ไม่ใช่ claude แล้ว: agy `--effort` (1.1.5+) · codex `-c model_reasoning_effort=` · opencode/kimi/cursor ไม่มี surface = ระบุ gap ใน spec (#103)
- **Team Settings redesign** (👥 Team) ตาม control-plane mockup — ธีมดำ+gold เดิม: sidebar หมวด+SVG icons · heading kicker · card rows · matrix legend/sublabel/separator/empty-state · sticky footer พร้อม dirty dot · ผ่าน qa 3 รอบ + critic verify SHIP
- **Thai font fallback ทั้งแอป** — bundle Noto Sans Thai (OFL) + per-OS stack (Win: Leelawadee UI · mac: Thonburi) แก้ข้อความไทย/glyph เป็นกล่อง tofu จากการประกาศ font family เดียว

### Fixed (แก้)
- **#120 restart port-file drift** — successor ของ `takkub restart` เคยสืบทอด `TAKKUB_PORT_FILE` ของ PID เก่า ทำ CLI วิ่งผิด instance ("unauthorized: lead-only") · ตอนนี้ค่าที่ app ตั้งเองถูก strip (provenance marker) ส่วน override จริงจาก shell ยังรอด
- **#117 over-capacity advisory เตือนเกินจริง** — budget ลดจาก 2GB → 0.5GB/pane (วัดจริง ~350MB) + ฐาน RAM ใช้ `max(available, 25% ของ total)` กัน sample แกว่ง
- **#118 delivery-unconfirmed false positive** (ส่วนที่เหลือจาก 1.0.26) — claude pane ที่ policy ให้ MCP (qa/critic/designer) ได้ ready-wait 90s เท่า provider ช้า + ข้อความเตือนรายงานเลข wait จริง
- **ลูกศร dropdown ของ QComboBox กลับมาแสดง** — สไตล์ `::down-arrow` โดยไม่มี `image:` ทำ Qt ลบลูกศร native ทิ้ง ใส่ SVG glyph ตรงๆ (พร้อม state เปิด/disabled)

## [1.0.28] - 2026-07-23

### Fixed (แก้)
- **pane เดินอ้อม tool policy ผ่าน shell ไม่ได้อีกแล้ว** — `pane_tools_policy` คุมแค่ **MCP** แต่ทุก pane spawn ด้วย `--dangerously-skip-permissions` แปลว่า **Bash ไม่มี gate เลย**. pane `frontend` ที่ถูกปฏิเสธ browser MCP จึงติดตั้ง browser เองด้วย `npx --yes playwright` แล้วขับ Chromium จาก ad-hoc script (จับได้สดๆ 2026-07-23 พร้อม `find / -maxdepth 6 -iname playwright` ที่สแกนทั้งไดรฟ์จนเครื่องกระตุก). ปิดทางที่ถูกต้องโดยไม่ปิดทางอ้อม = agent เดินอ้อมเอง.
  - **module ใหม่ `pane_guard.py`** (pure leaf, stdlib ล้วน) — 2 rule: `browser_driver` (playwright / puppeteer / selenium / headless chrome ทุกช่องทาง: `npx`, `npm|pnpm|yarn|bun install|add|dlx`, `pip install`, `python -m`, bare invoke, inline `require()`/`import`, `chrome --headless`) และ `disk_scan` (`find /`, `find C:\`, `Get-ChildItem <root> -Recurse`)
  - **บังคับจริงที่ hook** — `takkub _guard` ต่อเป็น `PreToolUse`/`Bash` ให้ทุก claude pane (unconditional, เรียงก่อน rtk) · deny ด้วย **exit code 2 + เหตุผลทาง stderr** ซึ่งเป็น contract ที่ Claude Code ทุก build เข้าใจ (JSON `permissionDecision` เสี่ยง fail-open เงียบ)
  - **`BROWSER_ROLES` = qa / critic / designer** เท่านั้นที่ขับ browser ได้ — shard (`qa#3`) ได้สิทธิ์ตาม role แม่ · `lead` / `shell` ไม่โดน guard (user พิมพ์เอง)
  - **fail-open ทุกทาง** — role ว่าง / command ว่าง / payload พัง / guard เองพัง = ปล่อยผ่านเสมอ. hook นี้ยิงทุก Bash call จึงห้ามทำ pane ค้างเด็ดขาด
  - **อ่านยังได้หมด** — `grep playwright`, `ls ~/AppData/Local/ms-playwright`, `cat package.json` ไม่โดนบล็อก บล็อกเฉพาะ **ติดตั้ง/รัน**
- **นับ "ตำแหน่งกำลังทำงาน" บนมือถือถูกต้อง** — `renderPulse` เดิมนับจาก `roles` อย่างเดียว พอ `roles` ว่างจะขึ้น "0 ตำแหน่งกำลังทำงาน" ทั้งที่ chip Lead หมุนอยู่ตรงนั้น ตอนนี้นับ Lead ที่ working ด้วย และ Lead ที่ idle ยังได้ card ("Lead ว่าง")

### Changed (ปรับ)
- **remote-control mirror เฉพาะ Lead** (`remote/config.py: LEAD_ONLY_STREAM = True`) — เดิม teammate ทุกตัวไปโผล่บนมือถือ 2 ทาง: เป็นแถวใน `/api/activity` และเป็น `done` SSE ต่อ 1 งาน. fan-out ปกติ (frontend + backend + qa + reviewer บางทีมี shard) = notification ระเบิดเรื่องงานที่ user มอบหมายไปแล้วเพื่อจะได้ไม่ต้องนั่งดู. Lead สรุปงานทีมให้อยู่แล้ว traffic ของ teammate จึงเป็นของซ้ำล้วนๆ บนจอ 6 นิ้ว
  - `api.activity()` ยัง emit key `roles` แต่**ว่างเสมอ** (ลบ key ทิ้งจะพัง PWA build เก่าที่อ่าน `p.roles.length`)
  - `notify._on_done` drop done ของ teammate, ของ Lead ยังผ่าน
  - เปลี่ยน `LEAD_ONLY_STREAM = False` = ทีมทั้งหมดกลับมาเหมือนเดิม (มีเทสกันไว้ทั้ง 2 ทิศ)
- **role file 16 ไฟล์เพิ่มหมวด "Browser & เครื่องมือหนัก (บังคับ)"** — 13 role ได้ข้อห้าม + ชี้ทางส่งต่อให้ qa, ส่วน qa/critic/designer ได้ข้อความอนุญาต + เตือนอย่าลง browser ซ้ำ (cache บนเครื่อง dev บวมถึง 2.88 GB / chromium 4 builds). **#103:** Claude Code hook มีเฉพาะ claude — pane ที่รัน codex / gemini-agy / opencode / kimi / cursor บังคับด้วย prose ตรงนี้เท่านั้น

### Added (ใหม่)
- **เทสใหม่** — `test_pane_guard.py` (87 เคส รวม false-positive ทั้งชุด), `test_cli_guard.py` (18 เคส wiring + fail-open), `test_agent_role_files_have_browser_guard.py` (กัน prose ↔ `BROWSER_ROLES` drift), `test_hook_wiring.py::TestGuardInjection`
- **`docs/architecture/godfile-map.md`** เพิ่ม hidden edge 3 เส้น — guard เชื่อมด้วย **string ในไฟล์ settings + PATH** ไม่มี import edge เลย, tool policy 2 ชั้นคนละกลไก, และ `BROWSER_ROLES` ↔ role-file prose

## [1.0.27] - 2026-07-22

### Added (ใหม่)
- **เตือนทันทีถ้าติดตั้งแบบไม่ใส่ `-g`** — postinstall ตรวจว่าเป็น local install แล้วบอกตรงๆ ให้ลงใหม่ด้วย `npm install -g agent-takkub`. เดิมการลงแบบ local จะ "สำเร็จ" เงียบๆ แต่คำสั่ง `takkub` ไม่เคยขึ้น PATH เลย (bin shim กับ PATH provisioning ผูกกับ npm global bin dir) — ผู้ใช้เจอแค่ "command not found" โดยไม่รู้สาเหตุ.

### Changed (ปรับ)
- **`description` ของแพ็กเกจบอกวิธีติดตั้งแบบ global แล้ว** — หน้า npm และผลค้นหาแสดง `description` จาก package.json ซึ่งเดิมไม่ได้บอกว่าต้องใส่ `-g` คนที่เห็นจาก npm โดยไม่เปิด README จึงพลาดได้ง่าย (README บอกไว้ครบอยู่แล้ว).

### Fixed (แก้)
- **role file ที่ขาดของ kimi / cursor** — ทั้งคู่ถูกเพิ่มเป็น forced role ใน 1.0.26 แต่ไม่มี `.claude/agents/<role>.md` เลย เมื่อ CLI ยังไม่ได้ติดตั้ง (สถานะปกติของเครื่องส่วนใหญ่) pane จะ degrade เป็น claude substitute แล้วหาไฟล์ role ไม่เจอ → ไม่ได้รับ SPECIALIST OVERRIDE → เสี่ยงอ่าน CLAUDE.md ของโปรเจคแล้วทำตัวเป็น Lead แทนที่จะเป็น teammate ที่ทำงานเองแล้วรายงาน. เพิ่ม stand-in role file ครบทั้ง kimi/cursor และ track `opencode.md` ที่ค้างอยู่.

## [1.0.26] - 2026-07-21

### Added (ใหม่)
- **เลือก model ได้ต่อ provider และต่อ role** — Settings → Providers & Roles มี dropdown เลือก model ให้ทุก provider และทุก role (รายการ preset เปลี่ยนตาม CLI ที่ role นั้นเลือก, พิมพ์ id เองได้เพราะแต่ละ CLI ออก model ใหม่คนละจังหวะ). เก็บที่ `~/.takkub/provider-models.json` + `~/.takkub/role-models.json`. ลำดับความสำคัญตอน spawn: **model ของ role > model ของ provider > default ของ CLI** (ฝั่ง claude: `TAKKUB_TEAMMATE_MODEL` env ยังชนะทุกอย่างเหมือนเดิม และค่าว่างยังแปลว่า "ไม่ส่ง `--model`"). CLI: `takkub provider model <name> [<model>|--clear]`.
- **provider ใหม่ 2 ตัว** — **Kimi CLI** (MoonshotAI, `uv tool install --python 3.13 kimi-cli`, autonomy `--yolo`, Windows ต้องมี Git Bash / ตั้ง `KIMI_CLI_GIT_BASH_PATH`) และ **Cursor CLI** (`cursor-agent`, autonomy `--force`, ติดตั้งเองเท่านั้นเพราะ installer เป็น remote script — cockpit ไม่รันสคริปต์จากเน็ตให้). ทั้งคู่อ่าน `AGENTS.md` ได้จริง cockpit จึง plant teammate cheatsheet ให้ (ไม่งั้น pane ไม่รู้ว่าต้องเรียก `takkub done`). **ready/busy marker ยังไม่ calibrate** — spawn ได้แต่ยังไม่ควรใช้เป็น role หลักจนกว่าจะเก็บ marker จาก TUI จริง.
- **ติดตั้ง provider CLI จาก cockpit** — `takkub provider list` ดูสถานะ, `takkub provider install <name>` ติดตั้งรายตัว (lead-only), verify ว่า binary ขึ้น PATH จริงก่อนบอกว่าสำเร็จ.

### Changed (ปรับ)
- **doctor ไม่ติดตั้ง provider ให้อัตโนมัติแล้ว** — `takkub doctor --fix` จะ **ข้าม** การติดตั้ง provider พร้อมพิมพ์ `[skipped (opt-in)]` ต้องสั่ง `--install-providers` (หรือ `takkub provider install <name>`) เอง — กันการลง CLI หลายตัวโดยไม่ตั้งใจบนทุกเครื่องที่รัน `--fix`.
- **ถอด provider toggle chips ออกจาก status bar** — เปิด/ปิด provider ทำที่ Settings ที่เดียว (chips ซ้ำซ้อนกับหน้า Providers & Roles อยู่แล้ว).
- **ready-wait ตอนส่ง task แรกอ่านจาก ProviderSpec แล้ว** — เดิม hardcode ให้เฉพาะ codex/gemini ได้ 90 วิ ทำให้ opencode/kimi/cursor ตกไปใช้ค่า claude 45 วิ แล้วโดน blind paste ตอน cold-boot; ตอนนี้แต่ละ provider ใช้ `ready_wait_ms` ของตัวเอง.

### Fixed (แก้)
- **usage/limit meter รับมือ endpoint ที่ถูก harden แล้ว** — `oauth/usage` เริ่มตอบ 403/429 จริงจัง ทำให้ meter เดิมยิงซ้ำจนโดนบล็อกและโชว์ 0% ทั้งที่แค่อ่านค่าไม่ได้. ตอนนี้ทุก cockpit/instance ใช้ shared state ร่วมกันที่ `<config_dir>/takkub-usage-state.json` (cache + backoff ที่ persist ข้าม process), poll ห่างขึ้น 120→600 วิ และค่าที่อ่านไม่ได้แสดงเป็น `—` ไม่ใช่ 0%. **ข้อจำกัดที่รู้อยู่:** shared state ยังไม่มี inter-process lock — สอง instance ที่เริ่มพร้อมกันเป๊ะอาจยิง fetch ซ้อนกันหนึ่งรอบ (เท่าพฤติกรรมเดิมก่อนมี cache จึงไม่ใช่ regression) ไว้ปิดใน release ถัดไป.
- **auto-reminder ยิงรัวใส่ pane ตอน codex/agy กำลัง boot** — ระหว่าง cold-boot MCP servers, codex จะ **queue** task ที่เพิ่งส่งไว้ก่อน แต่ status bar อ่านว่า idle (`Fast off`) ทำให้ idle-watchdog เข้าใจผิดว่า "ทำเสร็จแล้วลืม `takkub done`" แล้วยิง `[auto-reminder]` พอกอยู่ในช่อง composer ทุก 90 วิ (งานไม่เคยพัง — พอ boot เสร็จ codex กลืน queue แล้วรันจนจบ แต่รกและกิน context). ตอนนี้ watchdog จะเริ่มนับก็ต่อเมื่อ pane **เคยเข้า turn ทำงานจริง** อย่างน้อยหนึ่งครั้งหลังรับ task และหยุดนับระหว่างเห็น marker ของ boot/queue — งานที่ทำเสร็จจริงแล้วลืมรายงานยังโดนเตือนเหมือนเดิม.

## [1.0.25] - 2026-07-13

### Added (ใหม่)
- **Instance banner แยก dev/prod (v1.0.25)** — `takkub list`/`status` ขึ้นหัวบอกว่ากำลังคุม cockpit ตัวไหน (`dev · <repo>` / `v<ver>` + port + path) และเตือนเมื่อมีอีก instance (dev↔prod) รันพร้อมกัน — เลิกงมว่าคำสั่งเข้า cockpit ตัวไหน.
- **`TAKKUB_NPM_REGISTRY` override (v1.0.25)** — ตั้ง npm registry สำหรับ public package (Claude CLI / takkub) ได้เอง เผื่อองค์กรที่ mirror แพ็กเกจไว้ใน private registry ของตัวเอง.
- **Task Ledger + Task Dock ครบวงจร** — ทุก assign มี markdown record, สถานะ flip ตอน done/failed/reassign และ cockpit แสดงงานข้าม project แบบ responsive.
- **Role/Skill lifecycle และ multi-provider architecture** — custom roles, skill catalog/matrix, shipped skill bundle, ProviderSpec registry, per-provider skill injection และ MCP bridge สำหรับ Codex/AGY.
- **Headless server mode** — แยก pane model ออกจาก Qt view, เพิ่ม headless entrypoint, Docker/Compose และ Ubuntu CI โดยยังคง desktop cockpit เดิม.
- **Remote/PWA controls** — close project, Lead pulse, quick replies, AskUserQuestion option chips และ session resume picker.
- **Settings Management รุ่นใหม่แบบ opt-in** — CRUD สำหรับ Roles/Skills/MCP/Plugins/Providers พร้อม aggregate transactions, secret-safe MCP editing และ checked role-variant regeneration; เปิดทดลองด้วย `TAKKUB_SETTINGS_UI=new`.

### Changed (ปรับ)
- **Settings ค่าเริ่มต้นกลับเป็น legacy** — correctness ของ UI ใหม่ผ่าน gate แล้ว แต่ feedback ผู้ใช้จริงพบว่า workflow ใช้ยากกว่าเดิม จึงเก็บรุ่นใหม่หลัง feature flag จนกว่า issue #115 จะผ่าน usability acceptance.
- **งานยาวและ done note ใช้ file handoff** — ลด paste/Enter race, เก็บ artifacts ใต้ runtime และแนบ screenshot evidence อัตโนมัติสำหรับ role ตรวจสอบ.
- **Parallel guidance ไม่บังคับ numeric cap** — capacity เป็น telemetry/warning เท่านั้น พร้อมแนะนำแบ่งงานเป็น waves ตามภาระจริง.
- **README ยกเครื่องใหม่ (v1.0.25)** — hero/badges โปรขึ้น, callout `-g` เตือนต้องลง global, เพิ่มจุดขาย **3 model brains** (Claude/Codex/Gemini + substitution) และ execution mode **1:1 ↔ Multi**; installer เลิก set npm registry global (เหลือ report อย่างเดียว).

### Fixed (แก้)
- **Full-system code review sweep + reliability hardening (v1.0.24)** — รีวิวโค้ดทั้งระบบแบบ multi-agent + adversarial verify แก้ครบ 92 findings: กัน **PyQt6 exit-127** (unhandled exception ใน Qt/QTimer slot ที่ทำ cockpit ตายเงียบ) ทั่ว config/remote-server/spawn/pane-tools/project-wizard, teardown **PTY resource leak** บน exit→respawn, sharded `done --fail` → เข้า fix-loop, route timer/watchdog notices ผ่าน `_notify_lead` (draft-guard กัน draft-clobber), canonical MEMORY path encoder, Windows `npm/npx` resolve, macOS Keychain login guard, doctor per-check isolation, secrets เขียน 0600 + ขยาย detection, `design_review_html` sanitize กัน HTML/JS injection, cli role-gate (`provision`/`migrate-skills`), provider `#N` shard normalize + auto-resume telemetry แบบ provider-gated, และ data-loss guards + atomic writes ใน issues/vault/config/skill-policy.
- **Multi-spawn submit reliability (v1.0.24)** — เปิด codex ≥3 pane พร้อมกันแล้ว task ถูกทิ้ง (submit CR โดนกลืนตอน MCP boot ช้าจน budget หมด); แยก **boot-retry budget (~90s) ออกจาก swallow budget** ให้ pane ที่ boot ช้าได้ CR ครบ พร้อม deterministic regression test.
- **Lead delivery/draft reliability** — แก้ draft-hold, split escape sequence, done-notice churn, duplicate bridge firing, swallowed paste/Enter และ stale project state หลายชุดที่พบจาก live repro.
- **Cross-platform Windows/macOS/Linux** — แยก PTY backend, path/process handling และ doctor checks ให้ headless/desktop ใช้ contract เดียวกัน.
- **Settings data integrity** — ป้องกัน masked secrets เขียนทับ credential จริง, rollback partial writes ของ role/skill/MCP, provider broadcast และ dirty-navigation data loss.
- **CI hermetic + version sync** — Plugins repository test ไม่พึ่ง marketplace registry ของเครื่อง dev อีกต่อไป และเพิ่ม gate ให้ `pyproject.toml`, `package.json`, `agent_takkub.__version__` ตรงกันเสมอ.
- **Hotfix Qt dependency resolution (v1.0.23)** — v1.0.22 ระบุช่วง `<6.12` กว้างเกินไปจน npm production install ดึง Qt 6.11 ซึ่ง doctor บล็อกเพราะ pane-teardown crash regression; pin ทั้ง PyQt6/WebEngine และ binary wheels ให้อยู่สาย 6.8 LTS (`>=6.8,<6.9`) พร้อมตรวจจาก registry install จริง.
- **Plugin half-clone self-repair (v1.0.25)** — plugin ที่ clone ค้างครึ่งทาง (registry บอก installed แต่ cache ไม่มีไฟล์ปลั๊กอินจริง) ทำให้ `claude plugin install` ตอบ "already installed" วนไม่จบ **restart ก็ไม่หาย** (เจอจริงกับ Claude Mem บน prod); ตอนนี้ตรวจเจอแล้วซ่อมเอง 1 รอบ (uninstall → purge cache แบบ read-only-safe → reinstall) แทนข้อความ "try restart".
- **npm private-registry รองรับ (v1.0.25)** — เครื่องที่ตั้ง npm registry เป็น private (Nexus/Artifactory) เดิม update Claude CLI/takkub ไม่ได้ (E404 เพราะ public package ไม่อยู่ใน registry ภายใน); เปลี่ยนเป็น pass `--registry` แบบ scoped เฉพาะคำสั่งที่ดึง public package (installer + Claude-CLI updater) โดย **ไม่แตะ global npm config** ของผู้ใช้ (default public · override ผ่าน `TAKKUB_NPM_REGISTRY`), และ `takkub doctor` เพิ่ม check เตือนแบบ read-only เมื่อ registry เป็น private.

## [1.0.17] - 2026-07-06

### Security (ความปลอดภัย)
- **ชุด security hardening ครบวงจร** (repo infra — ไม่กระทบ package ที่ผู้ใช้โหลด):
  - **SECURITY.md** — นโยบายแจ้งช่องโหว่ + threat model (ระบุชัด: loopback IPC socket
    + รัน shell = by design ไม่ใช่ช่องโหว่ · in-scope = secret leak/RCE/token bypass)
  - **Dependabot** — สแกน+อัปเดต dependency อัตโนมัติทุกจันทร์ (pip · npm · vscode-ext · github-actions)
  - **CodeQL** — code scanning Python + JS/TS (query `security-extended`) ทุก push/PR + weekly
  - **gitleaks** — secret scan ทั้ง git history (CI hard-fail) + pre-commit hook บล็อกก่อน commit
  - **pip-audit** — เช็ก CVE ใน Python deps (informational)
- **GitHub repo settings** (เปิดผ่าน gh api): vulnerability alerts + automated security fixes +
  private vulnerability reporting + **secret scanning & push protection** + **branch protection บน main** (solo-friendly)
- sync `__version__` ใน `__init__.py` (0.7.0 → ตรงกับ package version)

### Housekeeping
- เคลียร์ stale branches → เหลือ `main` อย่างเดียว (ลบ vscode-ide-migration + branch ที่ merge/superseded/obsolete แล้ว)

## [1.0.16] - 2026-07-05

### Added (ใหม่)
- **🌙 Auto-resume ข้าม usage limit** — pane ที่ชน quota ระหว่างมี task ค้าง จะถูก park
  แล้ว**ปลุกทำต่ออัตโนมัติตอน window reset จริง** (เวลาอ่านจาก usage API ไม่ใช่เดา):
  detection 2 ชั้น (banner บนจอ + usage API ยืนยัน) กัน false positive · cap ≤3 รอบ/task
  + ชน limit ซ้ำใน 10 นาทีหลังปลุก = หยุดถาวรคืนการตัดสินใจให้ Lead · ปลุกเฉพาะงานที่สั่ง
  ค้างไว้ ไม่รับงานใหม่เอง · **default OFF** — เปิดด้วย chip 🌙 ใน status bar (persist +
  broadcast [system] เหมือน exec-mode) · ตอน OFF ระบบ inert สนิท พฤติกรรมเดิม 100%
- **Skills เสริมจาก mattpocock/skills (คัด 4 จาก 38)** — `/grill-with-docs` + `/grilling`
  (interview เค้นแผนพร้อมสร้าง ADR/glossary), `/domain-modeling` (gemini/reviewer),
  `/codebase-design` (reviewer/codex) — ติดที่ user skills, role files ชี้การใช้แล้ว
- **ซูม font ใน pane ด้วยเมาส์** — Ctrl+scroll (Mac: Cmd+scroll) บน pane ไหน font pane นั้น
  ใหญ่/เล็กทันที (8–24pt) · Ctrl/Cmd+0 reset · ขนาดล่าสุด persist เป็น default ของ pane
  ใหม่ข้าม restart (ต่อ role) · scroll เปล่าเลื่อนปกติ + กัน Chromium page-zoom ซ้อน +
  แจ้ง PTY resize ให้ TUI ข้างใน reflow ถูก

### Changed (ปรับ)
- **Title bar สะอาดขึ้น** — แก้ identity ซ้ำ 2 รอบ (`agent-takkub [prod v..] — ... -
  agent-takkub [prod v..]`) · ตัดคำว่า `prod` เหลือ `agent-takkub v1.0.15 — dev team cockpit`
  (ฝั่ง dev ยังมี `[dev · <repo>]` ไว้แยก instance) · ถอด version chip + Changelog dialog
  ออกจาก status bar ล่าง (version มีบน title แล้ว · update chip npm/git ยังอยู่ครบ)

### Fixed (แก้)
- **first-boot ของ prod ค้าง 8+ นาที (หน้าต่างไม่ขึ้น นึกว่าแอปดับ) + โปรไฟล์ torn** — bootstrap
  clone ของ 1.0.13 `copytree` ทั้ง `~/.claude` (สนามจริง 2.9GB — ประวัติแชต 2.2GB) บน main
  thread ก่อน UI ขึ้น เปิดซ้ำก็ auto-kill ไม่ลง (ติด I/O) เจอ dialog "already running" และถ้าโดน
  kill กลางทางจะเหลือโปรไฟล์ครึ่งๆ ที่ `dest.exists()` เช็คผ่านตลอดไป. แก้ 3 ชั้น: **allowlist**
  (clone เฉพาะ CLAUDE.md/settings/keybindings/agents/commands/skills/plugins — ขยะ
  cache/security/snapshots ไม่มีทางหลุดมา) + **ประวัติแชตเอาเฉพาะ 10 session ล่าสุดต่อโปรเจค**
  (ข้ามไฟล์เดี่ยว >50MB) + **atomic** (build ใน `.partial` + marker + `os.replace` — kill
  กลางทางกี่รอบก็ไม่มี torn profile, โปรไฟล์ที่ login แล้วไม่มีวันถูกแตะ). boot แรกจบใน <10 วินาที
- **prod install ไม่มี playbook/role files เลย (Lead ไม่รู้จัก `takkub assign`)** — wheel ship แค่ `.py`
  ส่วน `REPO_ROOT` ของ installed build ชี้ `venv/Lib` ที่ว่างเปล่า → `render_lead_context()` คืน
  `None` เงียบๆ (Lead spawn มาแบบไม่มีคู่มือ), `AGENTS_DIR` ว่าง (role files teammate หายทุก role),
  `REPO_ROOT/bin` ไม่มีจริง (pane ตกไปใช้ takkub CLI ตัว dev จาก user PATH = code-version skew).
  แก้: `ASSETS_ROOT` (installed → `agent_takkub/_assets` ship ใน wheel ผ่าน setup.py build_py —
  root files ยังเป็น single source, build **fail ทันที**ถ้า assets หาย) + `CLI_BIN_DIR` prepend
  venv Scripts เข้า pane PATH + lead-context หายต้อง log event ไม่เงียบอีก
- **REPO_ROOT sweep 9 จุด (audit โดย gemini + adversarial check โดย codex — ดู `docs/audit/`)** —
  `boot.log`/`rtk_button.log`/`startup_pull.log` เขียนลง `venv/Lib` → ย้ายไป `RUNTIME_DIR` ·
  `takkub issue` fallback DB อยู่ใน `venv/Lib` โดนลบทุกครั้งที่ update → ย้ายไป DATA_HOME ·
  pane cwd fallback เลิก spawn ลง `venv/Lib` · `skill_audit`→`AGENTS_DIR` · doctor แนะ
  `npm update -g` ฝั่ง installed · `install.ps1` เลิก hardcode path · `takkub release` fail สวยๆ

### Added (ใหม่)
- **เปิด dev + prod คู่กันได้จริง** — single-instance lock เปลี่ยนจาก global ไฟล์เดียว (ที่ทำให้
  instance เปิดทีหลัง **auto-kill process tree ของตัวแรกทั้งยวง** — ต้นเหตุ "prod หายเอง" ที่ไล่กัน
  มาหลายรอบ) → lock **ต่อ DATA_HOME** · เปิดซ้ำ home เดิมยังกันเหมือนเดิม 100%
- **Instance identity** — window title/taskbar แยกชัด: `agent-takkub [prod v1.0.13]` vs
  `[dev · <repo>]` + breadcrumb `instance_boot` ลง events.log ทุก boot (DATA_HOME/ASSETS_ROOT/
  CLI_BIN_DIR/port/lock ครบ — debug "ตัวไหนเป็นตัวไหน" จาก log ได้เลย)
- **Prod Claude profile แยกจาก dev** — installed default `CLAUDE_CONFIG_DIR` =
  `~/.agent-takkub/claude-config` + first-boot **โคลนจาก `~/.claude` อัตโนมัติ** (ทุกอย่างรวม
  ประวัติแชต ยกเว้น `.credentials.json` — login ใหม่ครั้งเดียว, doctor เตือนถ้ายังไม่ login) ·
  `chatlog_scanner`/`takkub search`/resume-brief ตาม profile ของ instance · dev = `~/.claude` เดิมเป๊ะ
- **Installed-mode CI gate** — job ใหม่ build wheel → ติดตั้ง venv จริง → เทสจาก installed layout
  บน Windows+macOS ทุก commit (ปิดช่องโหว่ "dev test เขียวแต่ prod พัง" ที่ทำให้บั๊กชุดนี้รอดมา
  ถึง 1.0.12) + doctor หมวด `[installed]` + `docs/release-checklist.md`
- **prod cockpit spawn teammate ไม่ได้ (connection refused ทั้งที่ cockpit เปิดอยู่)** — pane ของ
  cockpit ที่ติดตั้งผ่าน npm/pip (single-instance, DATA_HOME=`~/.agent-takkub`) resolve `takkub`
  บน PATH ไปเจอ CLI ของ **dev checkout** (repo/bin มาก่อนใน user PATH) → CLI อ่าน port file
  ของ DATA_HOME **ตัวเอง** (`repo/runtime/port` — port เก่าที่ตายแล้ว) แทนของ cockpit ที่ spawn
  มัน → `takkub assign/send/done` โดน `WinError 10061` ทุกครั้ง Lead เลย spawn role อื่นไม่ได้เลย
  (ถ้า dev cockpit เปิดคู่กัน อาการยิ่งแย่กว่า: คำสั่งวิ่งเข้า **ผิด instance**). Root cause:
  `TAKKUB_PORT_FILE` ถูก set เฉพาะ multi-instance mode (`app.py`) — single-instance ไม่มี env นี้
  ให้ forward. แก้: `_apply_port_file()` ใน `pane_env.py` stamp `config._get_port_file()` เข้า env
  ของ**ทุก pane ทุก role รวม Lead เสมอ** (ทั้ง single/multi-instance) → CLI copy ไหนบน PATH ก็
  dial cockpit ที่ spawn ตัวเองถูกตัว. + 8 tests (`test_pane_port_file.py`) + integration verify
  3 scenario (single/multi/CLI-side read).
  npm/pip (ไม่ใช่ git checkout) เข้า branch `not_repo` ของ `_refresh_update_button` ที่
  **hardcode เขียวตลอด** — ไม่เคย query npm registry ว่ามี version ใหม่ไหม เลยเขียวแม้มีอัพเดต
  จริง (ฝั่ง git checkout ยังเปลี่ยน เขียว→น้ำเงิน ตามปกติ). แก้: poll npm registry เบื้องหลังทุก
  5 นาที (ผ่าน `_NpmUpdateThread("check")` แบบ modal-free — sibling ของ click path) → cache
  latest เทียบ current → chip เปลี่ยนเป็น **น้ำเงิน "📦 Update available (vX)"** เมื่อมีของใหม่
  (สีเดียวกับ git behind-state) และเขียว "🔄 Update via npm" เมื่อ up-to-date / ยังไม่ได้เช็ค /
  เช็คไม่ผ่าน (ไม่ false-alarm). + 8 tests.
- **self-update ค้างที่ `git fetch/pull` → restart storm + false "cockpit ไม่ได้เปิด"** —
  pane เจอ `connection refused (10061)` ทั้งที่ cockpit เปิดอยู่ — สืบจาก stack trace ใน
  `boot.log` เจอ **2 บั๊กซ้อน**: **(1)** `update_helper._git` เรียก git โดยไม่ปิด interactive
  credential prompt → บน Windows `git fetch/pull` ผ่าน HTTPS spawn `git-credential-manager`
  ที่ **สืบทอด (inherit) pipe stdout/stderr** ไปด้วย พอ `timeout=` เตะ มันฆ่าแค่ process `git`
  แต่ไม่ฆ่า credential helper ที่แยกตัวไป → pipe ไม่มีวันถึง EOF → `communicate()` join
  reader-thread **ค้างนิรันดร์** = timeout เป็นหมัน → updater thread + main thread ค้าง →
  watchdog wedge → launch ใหม่ไล่ auto-kill ตัวเก่ารัวๆ (restart storm) → pane ที่ spawn ตอน
  cockpit ครึ่งตายเลยต่อ cli_server ไม่ติด. `try_silent_self_update` (pre-UI, ก่อน
  single-instance lock) ก็ค้างท่าเดียวกัน → เหลือซาก process 1-thread/5MB ค้างเครื่อง.
  **(2)** `update_worker` `emit()` `finished` signal หลัง `_WorkerSignals` ถูก Qt ลบทิ้งตอน
  restart → `RuntimeError: wrapped C/C++ object ... has been deleted` (unhandled) รก boot.log.
  **แก้:** เพิ่ม `git_env()` (`GIT_TERMINAL_PROMPT=0` + `GCM_INTERACTIVE=never`) + ใส่
  `-c credential.helper=` ทุก git call ผ่าน `_git` → ไม่มี credential helper ถูก spawn เลย =
  ไม่มี grandchild มาถือ pipe ค้าง → timeout ทำงานจริง; route git call ตรงๆ ใน
  `try_silent_self_update` (rev-parse/pull) ให้ผ่าน `_git` ด้วย (เดิมเป็น `subprocess.run`
  เปล่า ไม่ได้ hardening) → ตัดต้นตอ husk; ครอบ `emit()` ด้วย `_safe_emit` กลืนเฉพาะ
  `RuntimeError` ของ receiver ที่ถูกลบ. + 9 tests (git_env / `-c credential.helper=` / `_safe_emit`).
- **pane ต่อ cli_server ผิด instance — `TAKKUB_PORT_FILE` ตกจาก env allowlist** —
  `_build_pane_env()`/`_build_lead_env()` กรอง env ของ pane ด้วย allowlist แต่ **ไม่มี
  `TAKKUB_PORT_FILE`** ในลิสต์ → ตอน multi-instance mode ที่ `app.py` ตั้ง per-PID port file
  ไว้ (`agent-takkub-port.<pid>`) มันโดนตัดทิ้งตอน spawn → pane ไม่เคยได้ port file ของ
  cockpit ตัวเอง เลย fall back ไปอ่าน `runtime/port` ที่เป็นซากของ instance เก่าที่ตายแล้ว →
  `takkub list/assign` เจอ `connection refused` ทั้งที่ cockpit เปิดอยู่ (comment ที่ `app.py`
  ว่า "panes inherit this env" เป็นเท็จมาตลอด — allowlist ตัดทิ้ง). แก้: เพิ่ม
  `TAKKUB_PORT_FILE` เข้า `_PANE_ENV_ALLOWLIST` (ไม่ใช่ secret — เป็น path temp) → pane ต่อ
  cli_server ถูก instance ทั้ง single mode (fall back `runtime/port` ที่ server เดียวเป็นเจ้าของ)
  และ multi mode (per-PID file). + 2 regression tests.
- **delivery self-heal กู้ swallowed paste ได้ — pane ไม่ค้าง empty อีก (#79, follow-up #26)** —
  `⚠️ [delivery-unconfirmed]` ยิงซ้ำ ~16 ครั้ง/2 สัปดาห์ ทุก role/provider (qa/backend/
  frontend/devops/codex/gemini) เพราะ task paste โดน swallow ตอน race กับ TUI render →
  pane ค้าง empty ไม่เคย report done (อาการเดิม #26). root cause: self-heal
  (`_delayed_enter_verified`) กู้ได้แค่ **Enter ที่หาย** (resend CR) — ครอบ #22 (input box มี
  `[Pasted text]` placeholder ค้าง) แต่ **กู้ paste ที่หายไม่ได้** เพราะ input ว่าง resend CR
  ลงไปก็ไม่มีอะไร submit. แก้: ทำ self-heal ให้ **paste-aware** — ตอน verify ถ้า pane ยังอยู่
  ที่ ready prompt ให้เช็คว่า input box มี content จริงไหม (`PtySession.shows_pending_input`:
  หา `[Pasted text` placeholder หรือ fragment ของ task ใน bottom region, scoped กัน body
  poison เหมือน `is_at_ready_prompt`): มี content → resend CR (#22), **input ว่าง → re-paste
  payload แล้วค่อย submit (#26)**. ครอบทุก paste+submit path (task deliver, lead-notify pump,
  force-deliver, peer send) + log event `*_repaste`. backward-compatible (ไม่ส่ง payload =
  พฤติกรรมเดิม). + 6 tests.

## [v0.9.0] - 2026-06-22

### Added (เพิ่ม)
- **`takkub doctor` รายงาน version-behind** (`check_version`) — เดิม "ตามหลัง main กี่ commit"
  อยู่แค่ใน GUI update chip → user ที่ใช้ CLI ล้วน (เพื่อนที่เพิ่ง install) ไม่เห็น. เพิ่ม check
  ใน doctor: โชว์ version (`git describe`) + behind count เทียบ origin/main + hint วิธีอัพ
  (`git pull --ff-only` + `pip install -e .` ถ้า deps เปลี่ยน) + เตือน local edits. เป็น check
  เดียวที่แตะ network (best-effort `git fetch` timeout สั้น, offline → ใช้ ref ล่าสุด + บอกว่า
  offline). ไม่ใช่ git repo → INFO บอกแปลงเป็น checkout ก่อน. + tests.

### Changed (เปลี่ยน)
- **self-update sync deps อัตโนมัติ — เครื่องอื่นอัพแล้ว "เท่า main" จริง (ไม่ใช่แค่ code)** —
  self-update chip ที่มีอยู่ (poll `origin/main` ทุก 5 นาที → tray balloon + ปุ่มกะพริบเตือน
  เมื่อ behind → คลิก pull + auto-restart; ZIP install แปลงเป็น git checkout ได้) เดิม**แค่เตือน**
  ให้ user รัน `pip install -e .` เองเมื่อ pull แล้ว `pyproject.toml` เปลี่ยน → ถ้าข้าม =
  boot ทับ deps เก่า (ของไม่ครบ เครื่องอื่นไม่เท่า main จริง). แก้: เมื่อ pull เปลี่ยน deps →
  `_restart_with_pip_sync()` spawn detached script (`build_pip_sync_script`, pattern เดียวกับ
  Claude-CLI updater): รอ cockpit ตาย → `pip install -e .` ใน venv → relaunch (relaunch แม้ pip
  fail = ไม่ brick, fallback เป็น restart ปกติถ้า spawn fail). + unit tests. → one-click update
  ลง **code + deps ครบ** อัตโนมัติ ไม่ต้องทำ manual step.
- **Vault knowledge refactor (3-tier): แยก log ออกจาก knowledge** — vault เดิม 2,232
  notes แต่ลิงก์แค่ 53 target (86% ชี้ project hub, 0.86 link/note) เพราะทุก `takkub done`
  ฝัง `[[01-Projects/<p>]]` backlink ปลอมตัวเดียว → graph เป็น hub-and-spoke ไร้ประโยชน์
  (log archive ปลอมตัวเป็น second brain). แก้เป็น 3-tier: 🟢 **knowledge**
  (`02-Areas/` MOC + `01-Projects/<p>.md`, ลิงก์จริง, อยู่ใน graph), 🟡 **log**
  (`99-Logs/`, ซ่อนจาก graph, prune), 🔴 **session** (14 วัน เก็บ last 5/project).
  เปลี่ยน: session log → `99-Logs/sessions/`, brief → `99-Logs/briefs/`, **เลิกฝัง
  backlink ปลอมบน log** (`_render_decision_note`), auto-prune (session 14d / brief 30d),
  strengthen junk filter + dedup, **distill layer** (`distill_session_facts()` —
  session จบ → สกัด durable fact → append `## Decisions & Learnings` + MOC scaffolding,
  best-effort), Obsidian graph filter ซ่อน log/orphans. + migration script
  `scripts/migrate_vault_logs.py` (move <14d → 99-Logs, delete >14d) + 64 tests.
  design: `docs/design/vault-knowledge-refactor.md` · guide: `docs/guides/2026-06-22-vault-second-brain.md`.
- **Verify flow ใหม่: DEV เสร็จทุกอย่าง → devops ยก stack ขึ้น (port-safe) → QA ท้ายสุด** —
  เดิม impl done → fire qa+reviewer คู่ขนานทันที ตอนนี้ QA เป็น "ปุ่มจบ" รันท้ายสุด
  ต่อเมื่อ DEV งานหลักเสร็จหมด **และ** (ถ้าโปรเจคมี docker compose) devops ยก stack
  ขึ้น local บน **port ที่ไม่ชนกับ docker ที่รันอยู่** ก่อน (devops เช็ค `docker ps`
  เลือก port ว่าง / offset + unique project name, `up -d --wait`, report URLs ให้ QA).
  reviewer ย้ายเป็น gate ตอน PR (qa-only mid-cycle). กระทบ: auto-chain handoff prompt,
  CLAUDE.md playbook, devops role file, built-in "feature" pipeline template
  (hop: impl → devops → qa). โปรเจคที่ไม่มี compose ข้าม devops ตรงไป QA.
- **role `gemini` เปลี่ยนเครื่องยนต์จาก Gemini CLI → Antigravity CLI (`agy`)** —
  Google ปิดบริการ Gemini CLI standalone เมื่อ 2026-06-18 แทนที่ด้วย Antigravity
  CLI (binary ชื่อ `agy`, ติดตั้งเป็น native installer จาก antigravity.google ลง
  `%LOCALAPPDATA%\agy\bin`, auth = Google Sign-In / `ANTIGRAVITY_API_KEY`).
  **role/provider ยังชื่อ `gemini` เหมือนเดิม** — เปลี่ยนแค่ binary ที่อยู่เบื้องหลัง:
  one-shot `takkub gemini` ใช้ `agy -p` (เดิม `gemini -p`), pane spawn ใช้
  `agy --dangerously-skip-permissions` (เดิม `gemini -y`), helper เปลี่ยนเป็น
  `find_agy_executable()` (`which("agy")`). substitution (Claude รับตำแหน่งแทนเมื่อ
  ไม่มี binary), routing, สี, grid, toggle ทั้งหมดทำงานเหมือนเดิม.

### Removed (ลบ)
- **`gemini_md.py` (auto-plant GEMINI.md) ถูกลบ** — `agy` auto-discover `AGENTS.md`/
  `.agents/` ไม่ใช่ `GEMINI.md` แล้ว → gemini(agy) pane ใช้ `codex_agents_md.ensure_agents_md`
  ร่วมกับ codex (AGENTS.md เดียว, marker เดียว, idempotent ไม่ชน race เมื่อ codex +
  gemini แชร์ cwd เดียวกัน). cheatsheet กลางเปลี่ยน title เป็น "agent-takkub Teammate"
  (เลิกผูกกับ codex) + เพิ่มกฎ "ใช้ path รูปตรงๆ ห้าม recursive grep หา .png".

### Fixed (แก้)
- **structural stale-marker detection — silent break ของ ready-detection ให้ดังขึ้น (#20)** —
  marker ทั้งหมดเป็น natural-language text ของ upstream CLI → reword เมื่อไหร่ detection
  พังเงียบ (idle watchdog stall). full structural rewrite (exit code/ANSI) ทำไม่ได้ (CLI เป็น
  interactive TUI long-lived ไม่มี exit code ตอนรัน, raw mode เสมอ) → ใช้ layered mitigation
  แทน: เพิ่ม **output-quiescence primitive** (`PtySession.seconds_since_output()` — structural
  signal ไม่พึ่ง text: CLI ที่ generate จะ stream ตลอด) + **stale-marker detector**
  (`Orchestrator._check_stale_markers`): pane alive + quiet เกิน `STALE_MARKER_QUIET_S` (20s) +
  ไม่ match marker ใดเลย → log `ready_marker_possibly_stale` พร้อม footer text จริง (rate-limit
  10 นาที/pane) → operator เห็น prompt ที่ reword แล้ว rescue ด้วย `TAKKUB_EXTRA_READY_MARKERS`
  ได้ (silent stall → loud diagnostic). + version-dependence registry (เอกสาร marker ไหน
  เปราะ blast radius เท่าไหร่) ใน pty_session. + tests. ปิด #20 (mitigation ครบ 4 ชั้น:
  footer-scope + env-override + doctor selftest + field detector).
- **ready-detection scope ทั้งจอ → conversation body poison ได้ (#20 ราก, ต่อจาก #70)** —
  `is_at_ready_prompt()` / `is_at_update_splash()` match marker (`bypass permissions`,
  `esc to interrupt`, `update available!` ฯลฯ) ทั่ว **ทั้งจอ** → text ใน conversation body
  ที่บังเอิญมี marker string (เช่น Lead ที่กำลังคุยเรื่อง marker เอง) ทำ verdict ผิด —
  เป็น root cause ของ #70 false-busy stall. แก้: scope detection เฉพาะ **bottom region**
  (`_ready_region`, bottom 6 non-blank rows = footer/status/input chrome) เหมือนที่
  `_TTY_PROMPT_RE` anchor bottom rows อยู่แล้ว → body text ที่ scroll เหนือ region ไม่ poison.
  `is_at_trust_prompt` คง full-screen (modal ต้องการ 2 marker พร้อมกัน, poison แทบเป็นไปไม่ได้).
  + regression tests (body-quote ไม่ busy, real footer ยัง detect, short screen ไม่เปลี่ยน).
  หมายเหตุ: #20 ส่วน "structural signals (exit code/ANSI) แทน text" ยังเหลือ — fix นี้แก้ facet
  conversation-poison ที่กระทบจริง, ลด fragility มาก แต่ยังเป็น text-marker อยู่.
- **done-notice spill ไม่ถูก reap เมื่อมี >1 project active → Lead chain ค้าง (#70)** —
  teammate ทำเสร็จ + ส่ง `takkub done` จริง แต่ notice spill ลง durable แล้ว reaper
  (`_reap_pending_done_notices`) ไม่ flush กลับ Lead → autonomous/auto-chain run ค้างเงียบ
  (เจอตอน 2 project รันขนาน: tak-game flush ได้ แต่ agent-takkub starve ~10 นาที).
  **Root cause (พิสูจน์โดย elimination + repro):** reaper logic ถูกต้องทุก project แต่ gate
  ด้วย `is_at_ready_prompt()` ซึ่งเป็น false-negative ได้ (blocker marker ในจอ conversation
  ของ Lead เองอ่านเป็น busy — marker fragility #20) → Lead alive แต่ never-ready →
  reaper skip ถาวร ไม่มี escalation. **แก้:** staleness escalation — track
  `_pending_done_since` ต่อ project, ถ้า Lead alive-but-not-ready นานเกิน
  `_DONE_NOTICE_STALE_S` (60s) → `_force_deliver_done_notices()` paste รวมเป็นข้อความเดียว
  (1 paste + verified submit, ไม่ clobber) bypass ready gate + log `done_notice_force_flush`.
  guarantee delivery ไม่ค้างถาวรแม้ ready-detection พัง. + repro/regression tests.
- **teammate pane ค้างที่ codex `update available!` splash (#62)** — codex CLI splash
  modal ถือเป็น soft-block (`is_at_ready_prompt()` = False ถาวร) → orchestrator ไม่
  deliver task + idle watchdog ไม่เตือน → pane ค้างไม่จำกัดเวลา Lead รอ `takkub done`
  ที่ไม่มีวันมา. แก้: เพิ่ม `is_at_update_splash()` (detect splash, กัน false-trigger บน
  gemini passive footer), `_check_stuck_panes` ส่ง Enter (`b"\r"`) dismiss + cooldown 30s
  (`SPLASH_DISMISS_COOLDOWN_S`) → fall through ไป close→respawn ถ้ายังค้าง. Lead exempt.
- **log noise: `spawn_still_blocked` ยิงทุก 50ms tick (#64)** — spawn-gate retry log
  ทุก tick → 213 entries ที่เป็น normal flow ไม่ใช่ error. แก้: `_spawn_blocked_first_ts`
  dedup — log ครั้งเดียวตอนเริ่ม block + เตือนอีกเมื่อ block นานเกิน
  `SPAWN_BLOCK_WARN_AFTER_S` (5s), ลบ episode key เมื่อ gate เคลียร์.
- **error spam: `idle_watchdog_pane_error` (#64)** — `_check_idle_teammates` มี
  `except Exception` ที่กลืน error โดยไม่ log type/message + วนทุก 5s tick → events.log
  เดียวมี 3279 entries ที่วินิจฉัยอะไรไม่ได้ (3210 = pms Lead pane ตัวเดียว). แก้:
  capture `err=type+message` + rate-limit (log ครั้งเดียวต่อ error/pane, cooldown 5 นาที)
  → ครั้งหน้าเห็นสาเหตุจริง 1 บรรทัด แทน spam เปล่า.
- **docs-verify gate ครอบ point-in-time artifact ใน subdir ไม่ทั่ว** — `docs/code-review/*`
  ไม่ครอบ `docs/code-review/<subdir>/*.md` (PurePath `*` ไม่ข้าม `/`, Python 3.11 ไม่มี
  recursive `**`) → snapshot เก่าที่อ้างไฟล์ที่ลบแล้ว block commit. แก้: pattern `dir/*`
  ครอบ nested path ด้วย (prefix match).
- **error sources จาก runtime (#64)** — audit events.log: เพิ่มเอกสาร `main_thread_stall`
  (989×, UI freeze 1-2.6s, ไม่ใช่ตอน spawn), big-file cache-bloat + "Error writing file"
  retry-loop (แก้ด้วย BIG_FILE_GUARD/STALE_FILE_GUARD), delivery_unconfirmed (แก้ด้วย
  agy ready-wait 90s) — รายละเอียด + action items ใน issue #64.

## [v0.8.0] - 2026-06-16

### Added (เพิ่ม)
- **`takkub goal "<objective>"`** (#50) — Lead ตั้งเป้าหมาย session ก่อน fan-out
  parallel; orchestrator prepend goal block เข้าทุก `assign` task หลังจากนั้น
  อัตโนมัติ → ทุก role เห็น big picture เดียวกัน กัน scope drift เก็บแบบ volatile
  ราย project (ไม่ persist, แต่ละ tab ไม่ leak กัน), prepend แบบ idempotent (กัน
  double บน auto-respawn replay), ride ไปกับ task replay ด้วย `takkub goal` โชว์
  goal ปัจจุบัน, `--clear` ล้าง lead-only (gate ทั้ง CLI + server).

### Fixed (แก้)
- **#51 gemini ไม่ส่ง report กลับ Lead หลัง CLI update** — gemini 0.46.0 ที่มีรุ่น
  ใหม่กว่า upstream โชว์ footer `"Gemini CLI update available! …"` ค้างถาวร (passive,
  prompt ใช้ได้ปกติ) แต่ `is_at_ready_prompt()` ดัน block บน substring
  `"update available!"` (ตั้งใจไว้สำหรับ codex splash modal) → gemini ถูกอ่านว่า
  "ทำงานอยู่ตลอด" → idle watchdog ไม่เคยถึง threshold nudge `takkub done` → report
  ไม่ถึง Lead แก้โดยเช็ค gemini ready marker (`type your message or`) **ก่อน**
  generic update blocker (codex splash ยัง block เหมือนเดิม) + regression test.
- **context % ไม่ขึ้นบน tab ที่ใช้ user profile อื่น** — `token_meter` hardcode
  `~/.claude/projects` ตายตัว แต่ pane ที่รันใต้ profile อื่น (`CLAUDE_CONFIG_DIR`
  ต่าง) เก็บ session JSONL ที่ `<config_dir>/projects/` → `find_latest_session`
  หาไม่เจอ → badge ไม่โผล่ แก้: `PtySession` จำ `CLAUDE_CONFIG_DIR` จาก spawn env,
  `find_latest_session(config_dir=...)` scope ตาม config home ของ pane นั้น
  (None = default `~/.claude` เหมือนเดิม) + regression test.

### Added (เพิ่ม · instrumentation)
- **main-thread stall logging** — dead-man watchdog เก็บ event `main_thread_stall`
  ลง `events.log` ทุก freeze > 0.75s (peak duration + `spawn_in_progress`) +
  heartbeat ถี่ขึ้น 1s→250ms, soft stack-dump 3s→1.5s เพื่อจับ UI freeze สั้นๆ
  ตอนพิมพ์ (ไว้ยืนยันว่า freeze เกิดตอน pane spawn จริงไหม). ปรับ threshold ผ่าน
  env `TAKKUB_STALL_LOG_S` / `TAKKUB_WATCHDOG_SOFT_STALL_S` / `TAKKUB_WATCHDOG_POLL_S`.

### Security (ความปลอดภัย · vNEXT-hardening)
- **one-click exec hardening** (M3#13) — คลิก path ที่ pane print แล้วเปิดผ่าน OS
  default app เดิมไม่มี guard เลย ปิด 3 ช่อง: (1) **exec extension** (`.bat/.cmd/.ps1/
  .exe/.hta/.lnk/.vbs/.msi/…`) เดิมคลิก = **รันทันที** → เปลี่ยนเป็น reveal-in-folder,
  (2) **path confinement** — absolute path ที่ไหนก็ได้ (หรือ `../` traversal) เปิดได้ →
  จำกัดให้อยู่ใต้ cwd/repo เท่านั้น, (3) **drop `file://`** จาก clickable URL (bypass
  guard ทั้งหมด). logic เป็น pure helper + 13 test.
- **OSC 52 clipboard-set strip** (M3#14) — PTY output ไหลเข้า `term.write` ตรงๆ; pane
  ส่ง `ESC]52;c;<base64>BEL` เขียน system clipboard เงียบๆ ได้ → filter ที่ render
  boundary (split-across-batch carry) เป็น defense-in-depth.
- **gate `status` transcript + screenshot** (M3#16) — `takkub status` เดิมคืน
  transcript tail + screenshot path ของ **ทุก pane ให้ caller ใดก็ได้** (teammate/manual
  อ่าน secret ใน transcript คนอื่นได้) → redact 2 field นี้เว้นแต่ caller ถือ Lead token
  (state/stall ยังเห็นได้ปกติ; status bar ใน UI อ่าน method ตรง ไม่กระทบ).
- **bracketed-paste breakout** (M6#28) — content ที่ inject เข้า pane ถ้าฝัง `ESC]201~`
  จะจบ paste mode ก่อน แล้ว byte ที่เหลือ (รวม `\r`) รันเป็น keystroke จริง = auto-submit
  คำสั่งที่ถูกแทรก → strip paste marker ออกก่อน wrap เสมอ.
- **vault decision-note scrub** (sec-w1) — strip control byte + neutralize frontmatter
  dash นำ + cap length ก่อนเขียน Obsidian.

### Performance / Token diet (vNEXT-hardening)
- **ไม่ freeze GUI ตอน `--requires-commit` done** (M2) — `git status --porcelain` เดิม
  รัน sync timeout 10s บน Qt main thread (จอค้างทั้งตัว) → ย้ายไป **QProcess** (event-loop
  driven = non-blocking + single-thread ไม่มี worker race); done notice ออกทันที, warning
  uncommitted ตามมาเป็น follow-up.
- **ลด token ต่อ spawn** — skip inject project CLAUDE.md ซ้ำเมื่อ claude auto-discover จาก
  cwd อยู่แล้ว (~750 tok/Lead spawn, tok-4); ไม่ dump role-memory skeleton ว่าง → ชี้ทาง
  บรรทัดเดียว (~100-150 tok/teammate, tok-5); cap session goal ที่ set-time (กัน 64KiB
  re-paste, tok-3).
- **bounded transcript tail-read** (M4#22) — `takkub status` เดิมอ่าน transcript ทั้งไฟล์
  (MB) เข้า memory แค่เอา 5 บรรทัดท้าย → seek อ่านแค่ 64KiB ท้าย.

### Fixed (แก้ robustness · vNEXT-hardening)
- **`takkub harvest` dead-on-arrival** (M0#1) — payload ไม่มี `from` stamp → server role-gate
  ปัดทิ้ง; เพิ่ม stamp ทั้ง 2 จุด.
- **C0/C1 control-byte scrub** (M0#2) — sanitizer strip 8-bit C1 + DEL เพิ่มจาก C0.
- **central ready-prompt marker table** (M4#17) — marker detection เดิม hardcode อังกฤษ
  กระจาย; upstream reword = provider stall (เกิด 3 ครั้ง) → รวมเป็น `_READY_RULES` ตัวเดียว
  (first-match-wins, faithful) + env override `TAKKUB_EXTRA_READY_MARKERS` (กู้ reword โดยไม่
  แก้ code) + `takkub doctor` self-test จับ marker เสีย.
- **pipeline-run pre-check** (bug-1) — เดิมตอบ `ok=true` เสมอทิ้ง error message →
  validate template+hops ก่อน schedule.
- **auto-chain handoff release** (bug-1) — blocker ตัวสุดท้ายตายโดยไม่ส่ง done →
  chain deadlock; release ที่ crash-cap + stuck-give-up ครบ 4 จุด.
- **CC flush durability** (M4#22) — เดิม pop+persist-empty ก่อน write → write fail กลางทาง
  = message ที่เหลือหาย → deliver-then-dequeue.
- **brick-guard updater** (M4#21) — รอ cockpit PID exit จริงแทน `sleep 3s` (race) + capture
  install exit code → sentinel `.failed`.
- **Windows key ถูกกลืนตอน cockpit focus** — Chromium (QtWebEngine) MediaKeysListener ลง
  low-level keyboard hook บน Windows → `--disable-features=HardwareMediaKeyHandling,
  GlobalMediaControls` (cockpit ไม่ใช้ media key).

### Changed (internal refactor · vNEXT-hardening)
- **แตก spawn() 3 branch** — extract `_launch_session` (shell/gemini/codex) drift เป็น param
  ชัด (M5#23) + `_mint_pane_token` (M5#24) + named pane-geometry const (M5#25).
- **🐴 ponytail minimal-code rules** — ดูด ruleset "lazy senior dev" (MIT) เข้า role file
  `frontend/backend/mobile/devops` + `reviewer` (over-engineering lens) ไม่ลง Node-hook (กัน brick).

## [v0.7.0] - 2026-06-06

### Added (เพิ่ม)
- **Per-project pipeline + role→CLI settings** — pipeline templates และ per-role
  CLI mapping เก็บแยกราย project (`~/.takkub/projects/<slug>/`) แต่ละ tab ไม่ชนกัน;
  provider on/off (`disabled-providers.json`) ยัง global (เป็น machine capability).
  `load/save/provider_for/effective_provider_for` รับ `project=None` (None = global +
  fallback ที่ project ใหม่ inherit จนกว่าจะ save เอง). แก้กับดัก "แก้ built-in
  pipeline → save → reverted" (built-in identity ล็อค แต่ override hops ได้;
  save() ข้าม built-in ที่ไม่ถูกแตะให้ track code ต่อ).
- **Inline learned-notes content เข้า spawn prompt** — เดิม inject แค่ *pointer*
  ให้ pane Read() เอง (มักข้ามตอนงานด่วน → ค้นความรู้เดิมซ้ำทุก spawn). ตอนนี้ฝัง
  content ตรงๆ ใน `<learned-notes>` block (cap 200 บรรทัดท้ายสุด + truncation notice)
  ให้ pane เห็นความรู้ของ project ตั้งแต่ token 0. concat ไม่ f-string (กัน literal
  braces เช่น Go templates `{{.x}}`), read มี try/except OSError.
- **Per-role × project learned memory + QA จำ login** (`role_memory.py`) — แต่ละ
  teammate role สะสมความรู้ของ project ข้ามรอบงานใน
  `runtime/role-memory/<project>/<role>.md` (conventions/gotchas/decisions; qa: test
  login/flow) อ่านตอน spawn + append เมื่อเจอของไม่ obvious.

### Changed (เปลี่ยน)
- **ซ่อนปุ่ม ▶ Run pipeline** จาก status bar (handlers เก็บไว้ตาม pattern ปุ่มที่
  ซ่อน restore ได้ง่าย); pipeline backend + CLI ใช้งานปกติ.
- **role-memory curation** — เก็บ learned notes ไม่ให้บวมเกิน: dedup bullet
  (เก็บอันใหม่สุด) + size-cap (16 KB / 120 entries, ตัดเก่าสุด) ตอนอ่าน โดยคง
  header + seeded skeleton, best-effort ไม่ raise, atomic write (#43).

### Fixed (แก้)
- **#44 parallel spawn ชน ConPTY** — ยิง `takkub assign` หลาย role พร้อมกัน /
  shard fan-out / pipeline hop spawn บน tick เดียว → ConPTY COM call ตัวหลังชน
  input-sync dispatch ของตัวก่อน (`RPC_E_CANTCALLOUT`) → `spawn_failed_warned`.
  เพิ่ม **non-blocking stagger** (QTimer slot-reservation ใน cli_server + `_defer`
  seam ใน pipeline hop; env `TAKKUB_SPAWN_STAGGER_MS` default 400ms) ครอบทุก spawn
  path. assign แรก delay 0 (ของเดิมไม่เปลี่ยน). **ไม่แตะ ConPTY/main-thread** กัน
  freeze RCA (ไม่มี `time.sleep`).
- **#38 codex npm self-update ชน EBUSY** (mitigated) — codex 2 ตัว spawn พร้อมกัน
  รัน `npm i -g @openai/codex` ทับกัน. stagger codex ด้วย gap ใหญ่กว่า (env
  `TAKKUB_CODEX_SPAWN_STAGGER_MS` default 10s) + detect ผ่าน `effective_provider_for`
  (ครอบ role ที่ remap→codex, ไม่ stagger ผิดให้ codex ที่ degrade เป็น claude).
  codex ไม่มี update off-switch จึงเป็น mitigation ไม่ใช่ full prevention.
- **#41 stuck-recovery loop ไม่มี max-attempts cap** — pane ที่ค้างแต่ยังไม่ตาย
  (wedged-alive) ถูก close→respawn วนไม่จบ → pipeline ค้างถาวร. เพิ่ม
  `STUCK_RECOVER_MAX=3` + counter ที่ survive close-pop → ครบแล้วเลิก recover +
  fail/advance pipeline hop + เตือน Lead (one-shot).
- **#42 prune `runtime/browser-profiles/`** — per-shard Chrome profile สะสม
  ไม่จำกัด → age-prune (>14 วัน, env-tunable) ตอน startup เก็บ login profile
  ที่เพิ่งใช้.
- **#40 stray 'M' ในทุก pane shell** — pin `.bat`/`.cmd` เป็น CRLF verbatim
  (`-text` ใน `.gitattributes`) แก้ cmd.exe parse bug ที่ทำให้มีตัว `M`/REM
  fragment โผล่ทุก pane.
- **Cockpit freeze hardening (RCA 2026-06-04)** — `boot.log` rotation (>256 KB) +
  soft-stall watchdog dump main-thread stack ก่อน kill; แยก RCA Issue A (CLI
  pile-up, fixed) vs Issue B (ConPTY GIL freeze, open) ใน
  `docs/cockpit-freeze-rca-2026-06-04.md`.
- **Audit Wave 1** — shard lifecycle (stale-timer guard, spawn-fail bookkeeping),
  watchdog durability, doctor UI.

### Notes
- Issue B (single-spawn ~12s GIL-hold GUI freeze) ยัง **open** — ConPTY spawn ยัง
  sync บน Qt main thread (remedies off-thread + WinPTY backend ถูก revert ก่อนหน้า
  เพราะ GIL-starve / live-typing lag). v0.7.0 stagger เฉพาะ **parallel** spawn
  collision (spawn_failed) เท่านั้น ไม่ได้แก้ single-spawn freeze.

## [v0.6.0] - 2026-06-03

### Added (เพิ่ม)
- **QA shard fan-out** — `takkub assign --role qa --shards N` spawn QA หลาย pane
  (qa#1..qa#N) แชร์ base role `qa` รัน UI smoke คู่ขนาน. แต่ละ shard แยก Chrome
  port + user-data-dir ของตัวเอง (ไม่ชนกัน), ผลรวมเป็น Lead handoff ก้อนเดียว
  พร้อม timeout 45 นาที. cross-check โดย gemini (design) + codex (21 side-effects)
  ก่อน ship.
- **Pipeline Settings dialog** — ปุ่ม **⚙ Pipelines** ใน status bar เปิดหน้า
  ตั้งค่า dev pipeline ผ่าน UI ไม่ต้องแก้ code: (1) drag-drop hop builder (role
  ใน hop เดียว = parallel, ระหว่าง hop = sequential; ตั้ง cwd/requires-commit/
  auto-chain รายตัวใน Inspector), (2) custom templates (สร้าง/rename/duplicate/
  delete; built-in 3 ตัวล็อกแก้ไม่ได้ + ปุ่ม ↺ Restore defaults), (3) Provider &
  Role toggles เปิด/ปิด codex/gemini + per-role enable. เพิ่ม `pipeline_config.py`
  (store `~/.takkub/pipelines.json` + self-heal) + `pipeline_dialog.py` (QWebChannel
  bridge) + `static/pipeline_settings.html`.
- **Edit project config ผ่าน right-click tab** (#32) — เมนู "Edit project…" แก้
  description + path mapping แล้ว save+reload **ไม่ต้อง restart** (atomic write +
  refresh list, validate path มีจริงก่อน save, preserve presets เดิม).
- **GENERATE_GUIDE_HTML routing** (#30) — เอกสาร user-facing (setup guide / how-to /
  checklist / คู่มือ / วิธีตั้งค่า) route ไปผลิต md source + แปลงเป็น HTML ผ่าน
  `design_review_html` converter อัตโนมัติ. เช็คก่อน EXPLAIN_SYSTEM กัน precedence ชน
  + กัน false-positive (setup docker→devops, checklist component→frontend).
- **AI-generated project rules** — เพิ่ม project ใหม่ผ่านปุ่ม **＋ Add Project** เลือก
  "New project (AI rules)" → cockpit รัน Claude Code headless สร้าง `<project>/CLAUDE.md`
  ให้อัตโนมัติ (ใช้เวลา ~15–60 วินาที). preview + แก้ใน editor dialog ก่อน save
  หรือกด 🔄 Regenerate ถ้าไม่พอใจ. แก้ทีหลังได้ผ่านปุ่ม **✏ Rules**. Lead pane
  ทุก spawn โหลด rules เข้า context อัตโนมัติ (cap 3000 chars) ผ่าน `lead_context.py`.
  เพิ่ม `project_rules.py` (read/write helpers) + `_RulesGeneratorThread` (headless
  claude QThread worker) + `_generate_rules_with_ui()` / `_show_rules_editor_dialog()`
  ใน `main_window.py`.

### Changed (เปลี่ยน)
- **รวม role→CLI provider mapping เข้า Pipeline Settings** — ลบปุ่ม **🤖 Providers**
  + `provider_dialog.py` (dead code หลังย้าย); ตั้ง provider ต่อ role (claude/codex/
  gemini) ในแท็บ Providers & Roles ของ ⚙ Pipelines แทน. team/provider/role config
  รวมจบที่ปุ่มเดียว.
- **ยุบ ~14 per-pane state dict เป็น `PaneState` dataclass** — แก้ root cause ของ
  lifecycle bug class: teardown เคยต้อง pop ~14 dict แยกกัน (diverge ง่าย → state-loss/
  leak) เหลือ `_pane_state.pop(key)` ครั้งเดียว. ~60 call sites migrated. pure refactor
  (1430 tests pass, 2 independent reviews).
- **รวม `_show_rules_preview_dialog` กับ `_show_rules_editor_dialog` เหลือเมธอดเดียว** —
  ทั้งสองทำงานเหมือนกัน, ลบ `_show_rules_preview_dialog` (dead duplicate)
- **ลบ `MainWindow._rebalance_teammates` สองอัน** (dead code) — caller จริงใช้
  `tab.rebalance_teammates()` ใน `project_tab.py` โดยตรงอยู่แล้ว
- **เพิ่มปุ่ม `?` ใน status bar** + `QShortcut(F1)` ระดับ window สำหรับ help dialog
  (เดิม F1 ใช้ได้แค่ตอน main window focused — ตอนนี้ทำงานแม้ pane terminal focused)

### Fixed (แก้)
- **กัน main-thread freeze / zombie orchestrator / memory drop** (#33 #34 #35) — มาจาก
  freeze incident จริง (teammate pane พ่น output ต่อเนื่อง): (#35) coalesce bytesIn เป็น
  buffer ~16ms/จำกัดขนาด แทน render ทีละ chunk, (#34) single-instance QLockFile guard +
  dead-man watchdog (1s heartbeat), (#33) inject MEMORY.md pointer เข้า teammate spawn
  prompt.
- **gap-audit lifecycle/routing fixes** — stuck-recover snapshot/restore (uuid/task/
  auto-chain/commit-gate) + rollback on spawn fail; gate multi-role UI+API ด้วย impl-verb
  (review/test/refactor ไม่โดน shadow); แยก provider toggle-off vs not-installed
  (Claude-on-Claude); กัน save-empty/preset-loss.

## [v0.5.2] - 2026-06-01

### Added (เพิ่ม)
- **`takkub release` สร้าง GitHub Release ให้อัตโนมัติ** — เดิมทำแค่ commit + git
  tag, `git push --follow-tags` ดัน tag ขึ้นแต่หน้า Releases ว่าง (เหตุที่
  v0.4.0–v0.5.1 ไม่โผล่). ตอนนี้ step สุดท้าย: push + `gh release create` โดยใช้
  section ของ version นั้นใน CHANGELOG เป็น notes → changelog โชว์บนหน้า Releases
  ทันที. best-effort (gh ไม่มี / offline → เตือนแต่ไม่ fail release เพราะ commit+tag
  ในเครื่องสำเร็จแล้ว). ปิดด้วย `--no-github-release` (กลับไป commit+tag เฉยๆ ไม่ push).
  เพิ่ม `extract_release_notes()` + `create_github_release()` ใน `release.py`.

## [v0.5.1] - 2026-06-01

### Fixed (แก้)
- **issue ไม่รั่วไป repo ของโปรเจคอื่นแล้ว** — `new_issue` เปลี่ยน default เป็น
  `cockpit_bug=True` → `takkub issue new` ลง **agent-takkub repo เสมอ** ไม่ว่าจะ
  สั่งจาก pane ของโปรเจคไหน (cockpit tracker มีไว้สำหรับบั๊กของ cockpit/orchestrator/
  CLI/UI). เดิม bug-check prompt *ขอให้* ใส่ `--cockpit-bug` แต่พอ agent ลืม issue
  ก็หลุดไปลง repo ของโปรเจคที่ active อยู่ (เช่น pms-api) เพิ่ม `--no-cockpit-bug`
  เป็น opt-out ไว้ตั้งใจลง repo ของโปรเจค active. อัพเดต bug-check prompts; เพิ่ม
  `.takkub_issues.json` (local fallback) ใน gitignore.

### Added (ปุ่มอัพเดต Claude CLI)
- **ปุ่ม `⬆ Claude CLI` ใน status bar** — เช็คว่ามี Claude Code CLI
  (`@anthropic-ai/claude-code`, npm global) version ใหม่ไหม ถ้ามีจะ **วิเคราะห์
  ความเข้ากันได้ด้วย AI** ก่อนอัพเดต: ดึง CHANGELOG ของ upstream, ตัดเฉพาะส่วนที่
  ใหม่กว่าที่ติดตั้ง, แล้วให้ headless `claude -p` ประเมินเทียบกับ flags ที่ cockpit
  พึ่งพา (`--append-system-prompt-file`, `--resume`/`--session-id`, `--mcp-config`,
  `--plugin-dir`, `--fallback-model`, `--disallowed-tools`, รูปแบบ JSONL ของ
  token-meter ฯลฯ) → report ภาษาไทย (กระทบ / เอามาใช้ได้ / ปลอดภัย + คำแนะนำ).
  เพิ่ม `claude_update.py` + `ClaudeUpdateCheckWorker` (รัน version/network/analysis
  นอก Qt thread).
- **อัพเดตปลอดภัยบน Windows** — ตอน apply จะเขียน detached updater script, ปิด
  cockpit (Lead + claude pane ทุกตัวปล่อย binary), รัน
  `npm install -g @anthropic-ai/claude-code@latest` ตอนไม่มีอะไรจับไฟล์อยู่, แล้ว
  เปิด cockpit ใหม่. เลี่ยง file-lock ที่เคยทำ CLI พัง (เหตุผลที่ปิด autoupdate).
  popup ยืนยันบอกจำนวน claude pane ที่จะถูกปิด.
- **เจอว่าต้องแก้ → เปิด GitHub issue อัตโนมัติ** — ผลวิเคราะห์จบด้วย machine-readable
  verdict `<<<TAKKUB>>>` (`ACTION_REQUIRED`/`SEVERITY`/`ISSUE_TITLE`). ถ้า version
  ใหม่หมายความว่า agent-takkub ต้องแก้ระบบ → cockpit เปิด GitHub issue เข้า repo
  ตัวเองให้ (`new_issue(cockpit_bug=True)`, tag `claude-update`), dedup ตาม version
  range กันสแปมเวลากดเช็คซ้ำ. dialog โชว์เลข issue + URL → งานความเข้ากันได้ไม่หาย
  ตอนปิด dialog ผู้ใช้มาแก้ทีหลังตามจังหวะตัวเองได้.

## [v0.5.0] - 2026-06-01

### Added (provider substitution — Claude รับตำแหน่งแทน)
- **role codex/gemini ที่ใช้ไม่ได้ ตกมาเป็น Claude แทน** แทนที่จะปฏิเสธ. 2 กรณีที่
  provider ใช้ไม่ได้ — **ปิดผ่าน toggle** ใน status bar หรือ **ยังไม่ได้ติดตั้ง CLI**
  — รวมจัดการที่ spawn layer: `provider_config.effective_provider_for()` (runtime
  "ตอนนี้ CLI ไหนใช้ได้" ต่างจาก `provider_for()` ที่บอก "ตั้งค่าไว้เป็นอะไร") จะ
  degrade role codex/gemini ที่ใช้ไม่ได้ → `claude`. `orchestrator._spawn` gate
  branch codex/gemini ด้วยค่านี้ → provider ที่ใช้ไม่ได้ไหลลง branch claude **โดยคง
  ชื่อ role เดิม** → pane "gemini"/"codex" ยังอยู่ตำแหน่ง/slot เดิม แต่รันด้วย
  `claude.exe`.
- **stand-in role prompts** `.claude/agents/{gemini,codex}.md` — อ่านเฉพาะตอน
  substitute; บอก claude pane ว่ากำลังรับบทแทน (report ขึ้นต้น `[claude-substitute
  for <role>]`) และเตือนว่าเสีย model diversity.

### Changed (เปลี่ยน)
- **routing ไม่ปฏิเสธ codex/gemini ที่ถูกปิดอีกแล้ว** — `routing_planner.classify()`
  route ตามปกติ (ไม่มี `ASK_CLARIFY`, ไม่ strip cross_check) + ใส่ substitution note
  ใน `reason`; one-shot ที่ถูกปิด degrade เป็น `FIRE_ASSIGN` (pane ที่ backed ด้วย
  claude — one-shot ไม่มี substitute path). Lead spawn context (`lead_context.py`),
  toggle broadcast notice, และ `CLAUDE.md` เปลี่ยนเป็นบอก Lead ให้ propose/fire role
  แล้วหมายเหตุเรื่อง substitution แทนที่จะบอกผู้ใช้ให้ไปเปิด provider ก่อน.

## [v0.4.0] - 2026-05-31

### Added (terminal UX + review/release tooling)
- **Clickable URLs & file paths in panes** — click a link or path in any pane
  to open it: URLs go to the OS browser (`QDesktopServices`, since QtWebEngine
  blocks `window.open`), file paths open in the OS default app (resolved against
  the pane cwd, then repo root). `terminal_widget.py` + `static/terminal.html`
  (WebLinksAddon handler + a custom xterm link provider).
- **Self-contained HTML design reviews** — `design_review_html.py` renders a
  review `.md` → portable `.html` (screenshots from front-matter `shots:`
  inlined as base64, `*impact: …*` tags → colored badge cards via CSS `:has()`).
  `critic.md` runs the converter after writing the markdown and reports both paths.
- **`EXPLAIN_SYSTEM` routing intent** — "รีวิวระบบ / อธิบายระบบ / explain
  architecture / system overview" classifies as `ActionKind.EXPLAIN_SYSTEM` and
  produces an HTML system explainer for the project instead of a chat answer;
  normal work tasks stay markdown. `routing_planner.py`.
- **Changelog viewer** — clicking the status-bar version chip opens CHANGELOG.md
  rendered in an in-app dialog (`QTextBrowser.setMarkdown`); copy-version moved
  inside it. `main_window.py`.
- **`takkub release`** — one-shot version bump (major/minor/patch or `--version`)
  + CHANGELOG `[vNEXT]` roll + git commit & annotated tag; push left to the user.
  Guards (run before any write, so `--dry-run` is a real preflight): empty
  changelog, downgrade/same/malformed version, duplicate tag. `release.py`.

### Changed (status bar visual cleanup)
- **Neutralized the status bar** (design-review findings) — action buttons
  dropped their per-button rainbow fills for a quiet ghost style; only End
  Session (closes all panes = destructive) keeps a restrained red accent.
  Provider/plan chips became outline + status dot (codex/gemini stay clickable
  toggles). Token meter de-duplicated: the tab shows `%` only, the status-bar Σ
  shows only with 2+ panes, and the pane header stays the canonical per-pane
  meter. `main_window.py`.

### Changed (per-role model tiers)
- **Teammate model is now picked per role instead of one flat Sonnet-medium
  tier.** The cockpit owner runs on Claude Max (per-token cost irrelevant), so
  model choice trades latency for quality, not dollars — spend the bigger tier
  where a miss is expensive, stay snappy where it isn't:
  - **reviewer, critic** → Opus 4.8 high effort (gate roles: last line before
    ship, run infrequently at verify/pre-ship hops where the user already
    waits). Fallback degrades only to Sonnet.
  - **backend, devops** → Sonnet 4.6 **high** effort (API contracts, schema,
    migrations, irreversible deploy/infra — high frequency, so keep Sonnet for
    turn speed but raise effort to cut subtle-bug rework).
  - **frontend, mobile, qa, designer** → Sonnet 4.6 medium (unchanged default
    — high-frequency execution, low blast radius, latency matters).
  - `_ROLE_MODEL_TIERS` / `_teammate_tier()` in `orchestrator.py`. The global
    `TAKKUB_TEAMMATE_MODEL` / `_EFFORT` / `_FALLBACK` env vars still override
    every role at once when explicitly set.

### Added (graceful model fallback under load)
- **`--fallback-model` on every spawned claude pane.** When a pane's model is
  overloaded (HTTP 529) or not found, claude now switches to a fallback model
  for the rest of the session instead of hard-failing the turn (CC 2.1.152
  made the switch session-wide; 2.1.144 made it survive `/bg`+detach). In a
  multi-pane cockpit, 4-8 panes can hit the Max rate ceiling at the same
  instant — a falling-back pane keeps working rather than erroring mid-task
  and forcing a respawn. Defaults: teammates → `claude-haiku-4-5`,
  Lead → `claude-sonnet-4-6`. Override with `TAKKUB_TEAMMATE_FALLBACK` /
  `TAKKUB_LEAD_FALLBACK` (set to `""` to disable). `orchestrator.py` spawn argv.

### Added (user-level plugin + MCP inheritance)
- **User MCP allowlist-merge**: `ensure_user_mcps()` in `shared_dev_tools.py`
  reads `~/.claude.json` top-level `mcpServers` at cockpit boot and merges a
  curated allowlist into `runtime/shared-mcp.json`. Included by default:
  `obsidian-vault` and `postgres-pms` (stdio, no credentials). Skipped by
  default: `pms` (HTTP + bearer token — security regression risk); any entry
  with `headers.Authorization` or env vars matching TOKEN/KEY/SECRET. Set
  `TAKKUB_INCLUDE_PMS=1` to opt pms back in. Browser MCPs (playwright,
  chrome-devtools) always win on name collision. Authorization header values
  are never logged.
- **`ecc` plugin** added to `_SAFE_PLUGINS` — ECC tools available in panes;
  noisy hooks remain muted via `ECC_GATEGUARD=off` + `ECC_DISABLED_HOOKS`.
- **`claude-obsidian-marketplace` intentionally NOT added** — cached 1.4.3
  still ships a `SessionStart` prompt-hook that crashed all panes in v0.2.0.
  Gated on a manual spawn smoke-test before enabling.

## [0.3.8] — 2026-05-12

### Added (token usage meter)
- **Per-pane token badge** ("สรุปการใช้งาน token"): each pane header now shows
  `<prompt> / <limit> · <pct>%` derived from the active claude session's JSONL
  on disk (`~/.claude/projects/<encoded-cwd>/<uuid>.jsonl`). Polls every 5s
  by reading the last assistant turn's `usage` block. Hover for full
  breakdown (input + cache create + cache read + output, model name, limit).
  Colour ramps: grey < 50% → yellow 50-80% → orange 80-95% → red ≥ 95%.
- **Aggregate status-bar meter**: shows `Σ <total> · max <pct>%` summing
  prompt tokens across every active pane. Tooltip lists per-role usage so
  the user can spot which pane is bumping the cap. Headline percentage is
  the **largest single pane's ratio**, not a sum — each pane has its own
  context window so the team-wide ratio is "closest pane to its cap".
- New `token_meter.py` module: `encode_path_for_claude`, `find_latest_session`,
  `read_last_usage`, `format_tokens`, `usage_color`, `context_limit_for_model`.
  Default limit 200k; override via `TAKKUB_CONTEXT_LIMIT` env var for the
  Opus 4.7 [1m] mode.

### Fixed
- **UI freeze during typing** ("อาการ ค้างของการพิมพ์"): Typing while Claude was busy printing large amounts of text caused the entire cockpit UI to freeze. This happened because `winpty.write()` is a blocking call. Fixed by moving `PtySession.write()` to a background `_WriterThread` with a non-blocking queue. Input keystrokes are now immediately queued and the UI remains responsive.
- **Typing delay and ghost characters** ("พิมแล้วดีเลย์/ตัวหนังสือโดนแทนที่"): Switched the PTY backend from WinPTY to ConPTY. WinPTY operates by scraping the hidden console screen buffer on an interval and generating ANSI diffs, which introduced a ~50-150ms roundtrip delay and caused characters to appear out of order or replace each other during rapid typing. ConPTY provides a direct, native ANSI rendering pipeline (same as VS Code and Windows Terminal), resulting in a "super real-time" typing experience.

## [0.3.7] — 2026-05-12

### Added (Lead hybrid policy)
- **Lead direct-edit hybrid policy.** Old guidance was a single soft bullet
  ("Lead ห้ามทำงานเอง") which Lead ignored under pressure — user saw Lead
  doing direct multi-file refactors in pms-web (i18n locales + workload
  page tsx + CSS) instead of delegating to `frontend`. New policy keeps
  flexibility for *meta* work (cockpit config, planning, task specs) but
  draws a hard line for *project* work.
- New decision matrix in `CLAUDE.md` (cockpit):
  - ✅ Lead may edit: cockpit files, plan-time Read/Grep/Glob, single-line
    typos at user-pinned paths, task-spec markdown.
  - 🚫 Lead must delegate: anything under a project path, >1 file,
    >30-line edits in a round, specialist-context work (CSS, API
    contracts, schemas, infra), explicit user assignment.
- **Auto-injected `BLOCKED_DIRS` at every Lead spawn**
  (`orchestrator._render_lead_context`): renders cockpit `CLAUDE.md`
  plus a dynamic section listing the active project's `paths` so Lead
  starts each session knowing the *exact* off-limits directories. Tracks
  `projects.json` so switching projects updates the policy automatically.
- Tools are *not* hard-locked (`--disallowed-tools` unused) — Lead keeps
  Edit/Write for cockpit-side work. The hybrid relies on a sharp,
  spawn-time injected rule rather than coarse tool removal.

### Fixed (stalled-frame bug)
- **Idle pane no longer holds a stale frame.** Symptom the user saw: a
  teammate finishes its turn, the *final* batch of PTY output reaches
  xterm.js, but the DOM paint never happens — the pane sits stuck on
  the second-to-last frame until you press a key or click into it.
  `term.write` had already run; the render simply wasn't painted.
- Root cause: Chromium aggressively pauses requestAnimationFrame and
  paint scheduling for any view that isn't the foreground tab. A
  multi-pane cockpit always has N−1 panes in that state.
- Fix is three-pronged so a single layer failing won't bring the bug
  back:
  1. **Chromium flags** (`app.py`, set before QtWebEngine boots):
     `--disable-background-timer-throttling`,
     `--disable-renderer-backgrounding`,
     `--disable-backgrounding-occluded-windows`,
     `--disable-features=CalculateNativeWinOcclusion`.
  2. **In-page RAF self-loop** (`terminal.html`): a one-line
     `requestAnimationFrame(pulse)` recursive scheduler keeps xterm.js's
     render service warm at the page's native refresh rate.
  3. **Python heartbeat** (`terminal_widget.py`): a 250 ms `QTimer`
     fires `runJavaScript("void 0;")` to force a JS task-queue tick if
     the RAF loop is ever paused for any reason. Cheap on capable
     hardware, harmless on weak.
- User intent for this fix: *"เครื่องฉันแรง อยากให้มันตื่นตัวอยู่ตลอดเวลา"*
  — render service is always on.

[0.3.7]: https://github.com/takkub/agent-takkub/releases/tag/v0.3.7

## [0.3.6] — 2026-05-12

### Removed (final word on local echo)
- **All local echo logic** — for real this time. v0.3.0..v0.3.5 kept
  flip-flopping between "echo locally for snappiness" and "pass-through
  for correctness". Under fast input, claude's TUI renders arrive out
  of order (e.g. a delayed render of `"กพ"` replays *after* the user
  backspaces it away), so a smart-echo gate is not enough — the
  symptom we keep hitting is "I deleted everything, but `กพ` is stuck
  on screen until I press another key".
- xterm.js is now a pure pass-through, same as iTerm / Windows
  Terminal / wezterm. claude is the only writer to the screen. When
  claude is busy, the user perceives a roundtrip of latency per
  keystroke — that is the *correct* terminal behaviour for an
  unresponsive program. The display will never be stuck or desynced.

### Kept
- `window.termSetIdle()` remains as a no-op so the Python-side wiring
  (`AgentPane._sync_idle_flag`, `TerminalWidget.set_idle`) doesn't
  have to be ripped out in lock-step. Reintroducing optimistic
  rendering later just needs to replace the function body.

[0.3.6]: https://github.com/takkub/agent-takkub/releases/tag/v0.3.6

## [0.3.5] — 2026-05-12

### Hardened
- **Idle-flag poll throttled to 150 ms** so the smart-local-echo gate
  doesn't fire 50+ times per second on chatty TUI output. Pyte's
  `is_at_ready_prompt()` scans every line of the screen on each call;
  combined with `outputUpdated` firing per byte chunk, the original
  v0.3.4 wiring was wasting real CPU.
- **Initial idle state forced to `False`** on every pane attach.
  Previously we left `_last_idle = None` and waited for the first state
  flip — meaning a race-condition early keystroke could see the JS
  default (which is whatever the previous pane left there) and local-
  echo into a not-yet-ready terminal.
- **`set_idle()` swallows JS bridge exceptions** so a single
  `runJavaScript` hiccup can't tear the whole `outputUpdated` signal
  chain down.
- **`_sync_idle_flag()` swallows pyte exceptions too** — pyte
  occasionally throws on malformed escape sequences, and we never
  want that to disable the idle gate.

[0.3.5]: https://github.com/takkub/agent-takkub/releases/tag/v0.3.5

## [0.3.4] — 2026-05-12

### Added
- **Smart local echo** — re-introduces optimistic local rendering, but
  only when claude is sitting at the `❯` ready prompt (`is_at_ready_prompt`
  returns true). At that point ink.js re-renders synchronously on every
  keystroke, so local echo + claude's redraw match cell-for-cell and the
  user gets instant feedback again.
- When claude is busy ("Sautéed for 17s") the path collapses to pure
  pass-through, so the v0.3.2-era ghost-character desync can't happen.

### Wiring
- `TerminalWidget.set_idle(bool)` exposes the flag to the JS side via a
  new `window.termSetIdle()` JS function.
- `AgentPane._sync_idle_flag()` listens to `PtySession.outputUpdated`,
  reads `is_at_ready_prompt()` from the pyte screen, and pushes the
  flag whenever it flips. Only edge-triggered updates cross the bridge
  to keep IPC chatter low.

[0.3.4]: https://github.com/takkub/agent-takkub/releases/tag/v0.3.4

## [0.3.3] — 2026-05-12

### Removed
- **All local echo / local backspace handling.** v0.3.0–0.3.2 tried to
  mask the round-trip latency of "type → JS → Python → PTY → claude →
  PTY → JS → render" by writing keystrokes to xterm.js immediately,
  but ink.js TUI input boxes batch their re-renders while claude is
  busy and our stale local state ended up fighting claude's delayed
  redraws. Symptom: typing a char then backspacing repeatedly left a
  ghost char on screen until the user pressed an unrelated key, which
  triggered claude to finally redraw and "consume" the buffered
  backspaces in one go.
- Now xterm.js is a pure pass-through: every keystroke goes straight
  to the PTY and claude is the only source of truth for the input
  area's display. Worst-case latency per keystroke matches every other
  terminal emulator (~roundtrip when claude is busy), but the display
  never desyncs.

[0.3.3]: https://github.com/takkub/agent-takkub/releases/tag/v0.3.3

## [0.3.2] — 2026-05-12

### Fixed
- **Backspace ค้าง** — v0.3.0 local echo wrote each typed char to xterm.js
  instantly but never erased on backspace, so typing "[backend" then
  hitting backspace 8 times left the chars visibly stuck until claude
  caught up and redrew the input area. Local echo now writes `\b \b`
  (erase last cell) when the user presses Backspace/DEL, keeping the
  display in sync with the user's intent even when claude is mid-think.
- **Local-echo filter tightened** — previously `\r`, `\n`, `\t` were
  treated as printable and got written locally, which could nudge the
  cursor in ways that conflicted with claude's redraw. Now only
  0x20..0x7e + non-control multi-byte (Thai, CJK) get local echo;
  everything else passes through to claude untouched.

[0.3.2]: https://github.com/takkub/agent-takkub/releases/tag/v0.3.2

## [0.3.1] — 2026-05-12

### Added
- **`agent-takkub.bat` at repo root** — single-file launcher that newcomers
  can double-click. Checks Python 3.11+ on PATH, checks `claude` CLI on
  PATH, creates `.venv` + installs deps on first run, copies
  `projects.json.example` to `projects.json` and opens it in Notepad if
  missing, then launches the cockpit detached.
- **Quick start** section in `README.md` — 3-step setup with the exact
  commands a fresh user needs (install Python + Claude CLI + clone +
  double-click the launcher).
- **Troubleshooting** table in `README.md` covering the seven most likely
  setup snags (missing Python / claude, sub-window dying, missing
  takkub shim, Thai diacritics, hook errors, wrong Lead cwd).

### Changed
- `scripts/run.bat` is now a thin one-line wrapper that delegates to
  the root `agent-takkub.bat`. Kept for backward compat with existing
  shortcuts / muscle memory.

### Fixed
- `agent-takkub.bat` initial drafts had unescaped `)` inside `echo`
  text blocks (e.g. `echo Log in: claude (one-time)`), which closed
  the surrounding `if` block early and caused unconditional `goto :fail`.
  Replaced with `--` separators.

[0.3.1]: https://github.com/takkub/agent-takkub/releases/tag/v0.3.1

## [0.3.0] — 2026-05-12

### Changed (breaking architecture)

The terminal rendering layer is now **xterm.js running inside a
QWebEngineView**, the same emulator VS Code / Hyper / GitHub Codespaces
ship with. The Iter 1–9 QPlainTextEdit + pyte rebuild pipeline was a
"fake terminal" that hit hard walls on Thai/CJK shaping, alt-screen
scrollback, and TUI form alignment — every "สระหาย / กระตุก / ลบไม่หมด"
report v0.2.x couldn't fully solve.

xterm.js handles these natively: browser layout engine for complex
script shaping (Thai combining marks, BiDi, CJK width), built-in 10k
scrollback, proper mouse modes, and first-class selection/copy/paste.

### Added
- `src/agent_takkub/static/` bundle: `terminal.html`, `xterm.js` 5.5.0,
  `xterm.css`, `addon-fit`, `addon-web-links` — shipped in the package
  via `package_data` so the app works offline.
- `TerminalWidget` rewritten as `QWebEngineView` + `QWebChannel` bridge:
  - `bridge.sendInput(str)` → `inputBytes` signal → PTY
  - `bridge.resize(cols, rows)` → `resized` signal → `PtySession.resize()`
  - `bridge.ready()` → flush bytes queued during boot
- `PtySession.bytesIn(bytes)` signal emitting raw PTY chunks for xterm.js
  to consume directly (no pyte → rich rebuild).
- **Local echo** for printable input in xterm.js so each typed character
  appears the moment the key is pressed instead of waiting for claude's
  ink.js TUI to redraw on the *next* keystroke. Control sequences (Esc,
  arrows, Ctrl-keys, DEL) still go untouched to claude.
- Batched output writes: multiple `write_bytes()` calls within the same
  Qt event-loop tick coalesce into a single `runJavaScript` IPC hop
  (0 ms QTimer). Chatty TUI frames now cost one round trip instead of
  dozens.
- `PyQt6-WebEngine>=6.6` dependency (~150 MB Chromium bundle).

### Kept
- `pyte.Screen` still lives in `PtySession` purely for state-detection
  helpers (`is_at_trust_prompt`, `is_at_ready_prompt`, and `display_lines`
  for export). The double-parse cost buys us keeping every v0.2.x
  orchestrator behaviour — auto-trust, ready-detect, audit log, presets,
  session resume — unchanged.

### Migration
- `pip install -e .` (pulls PyQt6-WebEngine ~150 MB Chromium).
- Same `scripts\run.bat`, same `projects.json`, same `takkub` CLI.
- All v0.2.x behaviour preserved: Lead in project root, role-aware cwd,
  superpowers + agent-skills plugins, audit log, tray notifications,
  bash-friendly `takkub` shim.

### Known caveats
- Per-pane font size shortcut (Ctrl+= / Ctrl+-) wired but untested in the
  xterm.js context; xterm's own Ctrl+= / Ctrl+- works regardless.
- Export pane buffer still goes via pyte (`display_lines`) so it captures
  only the visible viewport. Future patch: switch to xterm.js's full
  buffer (`term.buffer.active`).
- The pyte-mode-detection mouse-wheel path from v0.2.2 is unused —
  xterm.js's built-in scroll handles wheel correctly.

[0.3.0]: https://github.com/takkub/agent-takkub/releases/tag/v0.3.0

## [0.2.4] — 2026-05-12

### Fixed
- **Lead was working on agent-takkub itself, not on the user's project.**
  Lead spawned in `REPO_ROOT` (the cockpit source tree), so its Read/Grep/
  Bash tools all landed in cockpit files instead of the active project's
  code. Lead now spawns in the project root (common parent of all
  `paths`, or first listed path), and the cockpit's `CLAUDE.md` is passed
  via `--append-system-prompt-file` so Lead still knows the `takkub`
  cheatsheet without losing project context.
- `config.lead_cwd()` helper resolves the right directory:
  - `projects.json → projects.<name>.lead` explicit key, if set
  - else the common parent of all `paths` (e.g. `pms/` for `pms-web` + `pms-api`)
  - else the first listed path

### Changed
- Render debounce 20 ms → 0 ms (next-tick coalesce). Qt still batches
  many `outputUpdated` emits within a single event-loop tick into one
  redraw, so we don't thrash, but we also never artificially hold a
  frame back. IME echo and TUI form navigation feel live now.

[0.2.4]: https://github.com/takkub/agent-takkub/releases/tag/v0.2.4

## [0.2.3] — 2026-05-12

### Fixed
- **`takkub: command not found` from Lead's bash** — Lead's Bash tool spawns
  `/usr/bin/bash` (MSYS) which does not auto-append `.cmd` to commands, so
  `bin/takkub.cmd` was invisible to it. Added a POSIX shell shim at
  `bin/takkub` (no extension) that delegates to the same `.venv` Python
  module. cmd.exe/PowerShell still use `bin/takkub.cmd`.
- **UI felt stale ("ไม่ขยับ")** — the v0.2.2 `_last_rendered_rich` diff
  cache was skipping legitimate redraws when row tuples looked identical
  to the previous frame, even though pyte had mutated cursor state /
  refreshed a status line / pulsed a blink. Removed the cache entirely;
  every frame now redraws.
- Bumped debounce 33ms → 20ms (~50 fps) so typing echo feels live again
  while staying cheap enough that idle frames don't thrash.

[0.2.3]: https://github.com/takkub/agent-takkub/releases/tag/v0.2.3

## [0.2.2] — 2026-05-12

### Fixed
- **Thai diacritics rendering** — `QTextCharFormat.setFont(QFont(widget.font()))`
  was collapsing the families fallback chain in some Qt builds, so combining
  marks (◌ิ ◌ี ◌่ ◌้ ◌์ ฯลฯ) silently disappeared. Switched to
  `setFontFamilies(...)` + individual `setFontWeight/Italic/Underline` which
  preserves per-glyph fallback through Tahoma/Leelawadee UI.
- **Typing stutter** — added a `_last_rendered_rich` diff cache so identical
  screen states skip the full QTextDocument rebuild (~360 insertText calls).
  pyte fires `outputUpdated` for every byte chunk including no-op sequences
  (mouse-mode toggles, cursor save/restore), and the old path paid the rebuild
  on every keystroke.
- Bumped debounce 16ms→33ms (30fps) so typing storms collapse into fewer
  frames.
- Auto-scroll-to-bottom only fires when the user was already at the bottom
  before the refresh. Scrolling up to inspect history no longer gets yanked
  away by the next pyte update.

### Added
- **Smart mouse-wheel forwarding** — when claude has SGR mouse tracking on
  (mode 1006, the modern default), wheel events go out as proper
  `\x1b[<64;1;1M` / `\x1b[<65;1;1M` press events so claude scrolls its own
  buffer smoothly. Falls back to PgUp/PgDn when mouse tracking is off.
- `AgentPane._refresh_terminal` reads `screen.mode` and sets
  `TerminalWidget.mouse_tracking_on` accordingly on every frame.

[0.2.2]: https://github.com/takkub/agent-takkub/releases/tag/v0.2.2

## [0.2.1] — 2026-05-12

### Fixed
- Default `--setting-sources` reverted to `project,local`. The v0.2.0 switch to
  `user,project,local` re-exposed claude-obsidian 1.4.3's `SessionStart` hook
  bug (`ToolUseContext is required for prompt hooks. This is a bug.`) inside
  every spawned pane.
- Cleared `presets: ["frontend"]` from the shipped `projects.json`. Auto-spawn
  was firing on every cockpit launch regardless of whether the user wanted a
  frontend pane. Lead now stays alone until you `takkub assign` or click "+ pane".

### Added
- `_default_plugin_dirs()` + explicit `--plugin-dir` args so spawned agents
  still inherit **superpowers** and **agent-skills** even though user-level
  settings are skipped. claude-obsidian is intentionally excluded until its
  hook is fixed upstream.
- `TAKKUB_EXTRA_PLUGINS` env var (semicolon-separated paths) to override the
  default plugin allowlist — set to empty string to suppress, or point at
  custom plugin directories.

[0.2.1]: https://github.com/takkub/agent-takkub/releases/tag/v0.2.1

## [0.2.0] — 2026-05-12

### Changed
- `--setting-sources` default flipped from `project,local` to `user,project,local`
  so spawned agents inherit the user's installed Claude Code plugins (superpowers,
  agent-skills, claude-obsidian) and MCP servers. The original Iter 1 SessionStart
  hook bug that motivated the previous isolation appears resolved in claude-obsidian 1.4.3.

### Added
- `TAKKUB_SETTING_SOURCES` env var to override the default (e.g.
  `TAKKUB_SETTING_SOURCES=project,local` to fall back to the isolated v0.1 behaviour
  if a global plugin misbehaves).
- Orphan cleanup hook in `app.py`: atexit + SIGINT/SIGTERM/SIGBREAK handlers terminate
  every spawned claude/winpty-agent before the Qt process exits, so a crash or kill
  can't leave child processes pinned to the venv.
- Lead's `CLAUDE.md` now starts with a takkub quick-reference table + a "Tooling
  available to agents" section pointing at superpowers / agent-skills / MCP. Lead
  sees this on every session start, no more "what commands exist?".

[0.2.0]: https://github.com/takkub/agent-takkub/releases/tag/v0.2.0

## [0.1.0] — 2026-05-12

First release. Replaces the tmux-based `agent-teams` setup with a native Windows desktop cockpit. Built in 9 iterations on the same day.

### Added — Iter 1 (baseline)
- PyQt6 main window with 3-column splitter (Lead · middle · right)
- `pywinpty` PTY backend, `pyte` ANSI screen model
- TCP-based `takkub` CLI (list / spawn / assign / send / close / done) for agent-to-orchestrator IPC
- Initial migration of 7 role definitions from `agent-teams` (replaced tmux-send-keys with `takkub` CLI calls)
- `scripts/run.bat` launcher that creates the .venv on first run

### Fixed — Iter 1.5 (post-launch debugging)
- Hidden `cmd.exe`/`conhost.exe` console window after spawn (`ConsoleWindowClass` SW_HIDE diff)
- Use `pythonw.exe` + `start ""` in `run.bat` so the launcher batch exits immediately
- pywinpty `read(size=...)` signature fix (`num_bytes` kwarg was wrong)
- pywinpty `write()` expects `str` not `bytes` — silent TypeError was eating every keystroke
- EOFError handling: check `isalive()` before treating an empty read as termination
- Thai diacritic regression after rich rendering — preserve `QFont` family fallback chain inside `QTextCharFormat`

### Added — Iter 2
- Auto-trust folder prompt (poll for "trust this folder" modal → send Enter)
- Auto-detect idle `❯` prompt before pasting `assign` task (replaces 12s fixed wait)
- Mouse wheel forwarded as PgUp/PgDn so claude's alt-screen scroll works
- Pane fully removed from layout on close (was leaving an empty placeholder)

### Added — Iter 3
- ANSI colour rendering via `QTextCharFormat` cache + custom 16-colour palette (bold/italic/underline/reverse honoured)
- Spinner animation + elapsed-time counter on `working` panes
- Project switcher combo in status bar (writes back to `projects.json`)
- "+ pane" button to open a default or custom role

### Added — Iter 4
- Window geometry + splitter sizes persisted via `QSettings`
- Role-aware default cwd resolution (frontend→web, backend→api, ...)
- `--append-system-prompt-file <role.md>` so specialist override applies even when cwd is the project root
- Event audit log at `runtime/events.log` (JSONL: spawn/assign/send/close/done)
- Cleaned redundant 2.7s close path in main_window

### Added — Iter 5
- Crash recovery: `_expected_exit` flag distinguishes user-close from claude crash; crashed panes show orange "exited" state with respawn affordance
- Spawn errors surfaced in status bar
- Font-size shortcuts inside terminal (Ctrl+= / Ctrl+- / Ctrl+0)
- Lead pane shows active project name in header (`Lead · pms`)
- Verified `takkub done` end-to-end (done → 2.5s grace → orchestrator.close → pane removed)

### Added — Iter 6
- Bottom dock `LogsPanel` that tails `runtime/events.log` every 1s
- F1 / `?` help dialog with `takkub` cheatsheet + shortcuts
- "⟶ assign" quick-assign button (role picker + multi-line task input)
- `takkub close-all` command (closes every teammate, keeps Lead)

### Added — Iter 7
- Session resume: `claude --continue` passed automatically on respawn within 5min in the same cwd
- Desktop notification (`QSystemTrayIcon`) when an agent calls `takkub done`
- Export pane buffer to `.txt` via `⤓` button in the header (`runtime/exports/<role>-<ts>.txt`)
- Per-role font size persisted in `QSettings`

### Added — Iter 8
- Pane header shows cwd basename (`Frontend · pms-web`)
- Status bar live count: active panes + working panes (2s tick)
- Auto-spawn presets per project (`projects.json` → `presets: ["frontend", "backend"]`)
- Logs panel: filter by event type + role substring

### Added — Iter 9
- Pane minimise/restore toggle (`▾`/`▸` button collapses the body to the header strip)
- Logs panel text search (case-insensitive substring across rendered line)
- Custom-role colour picker via `QColorDialog` in the "+ pane → custom..." flow
- README rewritten to reflect all current features

### Verification — Iter 9 (final)
- End-to-end multi-agent flow tested live with the real PMS project:
  - backend created `pms-api/src/health/health.controller.ts` + module wiring
  - frontend waited for backend's `takkub send` message before implementing `pms-web/app/agent-takkub-test/page.tsx` with Ant Design (agent inspected project conventions instead of using the suggested shadcn)
  - both agents called `takkub done`; both panes auto-closed without manual intervention
- Multi-agent peer-to-peer comms + auto-close lifecycle verified against `runtime/events.log`

[0.1.0]: https://github.com/takkub/agent-takkub/releases/tag/v0.1.0
