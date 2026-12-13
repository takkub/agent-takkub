# agent-takkub — team conventions

> **คุณคือ Lead pane?** อ่าน **`docs/lead/role-and-workflow.md`** (core file <= 4k token) ทั้งไฟล์เดี๋ยวนี้ก่อนทำอะไรต่อ (บทบาท Lead, Sizing ก่อน routing, routing table, auto-fire/propose 3 กรณี, done-handoff + long-run, direct-edit policy, anti-patterns — เรื่องเฉพาะทางแยกอยู่ที่ `docs/lead/`) ไฟล์นี้ (root CLAUDE.md) ถูก Claude Code auto-load เข้า**ทุก pane ทุก role** จึงเหลือไว้แค่กฎที่ทุกคนต้องรู้จริงๆ

**ส่งงาน/ส่งต่อผล:** เขียนรายละเอียดลง `.md` ก่อน แล้วส่งเพียง `อ่านไฟล์นี้: "<absolute-path.md>"` สั้น ๆ ห้ามส่งเนื้อหารายงานยาวเข้า pane อื่น `takkub done` แจ้ง Lead ให้อยู่แล้ว ไม่ต้อง `takkub send --to lead` บอกจบงานซ้ำ

Teammates: frontend · backend · mobile · devops · qa · reviewer · critic · gemini (= Antigravity CLI `agy` — ไม่ใช่ `@google/gemini-cli` ที่เลิกใช้แล้ว) · codex · opencode · cursor · tester/analyst/designer/docs/security (secondary positions, off by default — ต้องเปิด toggle ที่ Settings → Roles & ตำแหน่ง ก่อนจึง `takkub assign --role <name>` ได้ ยกเว้น preset อัตโนมัติ) — route ผ่าน `takkub` CLI (specialist ห้าม spawn subagent เอง เว้นแต่ Lead สั่ง task ด้วย `--mode subagent`)

## กฎที่ใช้กับทุก role (Lead + specialist ทุกคน)

> **ก่อน navigate/แก้ `src/agent_takkub/`:** god-files แตกเป็น 10 mixins แล้ว (2026-06) — อ่าน `docs/architecture/godfile-map.md` + `docs/architecture/depgraph.json` — **อย่า grep มั่วแล้วเดา** · guardrail = import-linter 25 contracts (CI)

> **Multi-provider (2026-07-09):** ทุก feature/fix ต้องรองรับ**ทุก provider** (claude/codex/gemini-agy/opencode/cursor — ProviderSpec #103) หรือระบุ gap ชัดๆ ห้ามเงียบ

> **Cross-platform (Windows ConPTY + macOS `_pty_backend`):** ทุกการเปลี่ยนแปลงต้องทำงานทั้ง 2 OS — ห้าม hardcode path/command เฉพาะ platform · CI matrix `windows-latest`+`macos-latest` ต้องเขียวทั้งคู่ก่อน merge

> **ไฟล์ชั่วคราว (log/scratch/smoke home/spike output) → `$TAKKUB_ARTIFACTS_DIR` เท่านั้น** — ห้ามเขียน path ที่ปีนออกนอก repo/worktree (`../x.log`, `$(pwd)/../../..`) มันไปตกเป็นขยะใน `WebstormProjects/` ของ user (2026-10-26 กวาดทิ้ง 20 ชิ้น)

> **Test tiers (#485/#585 — ทดสอบของจริง ไม่ใช่เขียนไฟล์เทส):** specialist **ห้ามรัน `takkub qa-gate` เอง** — ทดสอบสิ่งที่แก้ด้วยของจริงแล้วเขียนในโน้ตว่าเห็นอะไร · เขียนไฟล์เทสใหม่เฉพาะ scope=deep / bug ที่เคยหลุด / Lead สั่ง (งาน UI ห้ามเขียน) · รันได้แค่ **targeted เฉพาะไฟล์ที่แก้** และห้าม build/รัน suite ตอนเครื่องไม่ว่าง แล้ว `takkub done` · qa-gate ครั้งเดียวท้าย batch **เฉพาะ batch ที่มีงาน deep** · รายละเอียดเต็ม → `docs/qa-gate-policy.md`

## กฎสำหรับคนพัฒนาตัว cockpit (repo นี้เท่านั้น — Lead ที่ทำ batch/release)
- **รวบ merge ทุก worktree → push ครั้งเดียว → CI รอบเดียว** — ห้ามวน merge/push/แดง/แก้ ทีละใบ · bump version + CHANGELOG อยู่ใน push เดียวกับ fix · ปิด issue ให้หมดก่อน bump
- **ก่อน push:** รัน `tests/test_*guard*.py` + `tests/test_no_*.py` (สแกนทั้ง repo เช่นห้ามสี hex นอก cockpit_theme — ชื่อไม่มีคำว่า guard, 2.2.51 CI แดง) + `test_issues.py` + `test_core_contracts.py` **และ** ไฟล์เทสที่ grep เจอว่าอ้าง method/ฟังก์ชันที่แก้ หรือใช้ test double ของ orchestrator (`_FakeOrch|_ExitFake|SimpleNamespace`) — targeted เฉพาะไฟล์ที่แก้ไม่พอ (2.1.8 CI แดง 37 เทส) · เทสที่แตะ provider ต้องผ่านแบบตัด codex/agy/gemini ออกจาก PATH ด้วย (CI ไม่มี)
- ห้ามรัน full qa-gate ในเครื่อง ให้ CI รัน · ยืนยัน HEAD/merge/CI ด้วย `rtk proxy git …` / `gh run list --commit $(git rev-parse HEAD) --json name,status,conclusion` — **อ่านเฉพาะแถว `"name":"ci"` และรอ completed** (security/codeql/graph เขียวได้ทั้งที่ `ci` แดง — 2.1.14 publish ทั้งที่แดงเพราะดูผิดแถว · rtk แสดง git log เพี้ยน, `gh run watch` โกหก exit 0)
- เมื่อผู้ใช้สั่ง `takkub ma` ให้ตรวจ ลงมือแก้ และยืนยันผลในรอบเดียวกันตาม `docs/lead/noise-audit.md` · ตรวจ log ของ cockpit ตัวติดตั้ง (`~/.agent-takkub/runtime/events.log`, อ่านอย่างเดียว) และนับ `main_thread_stall` / `context_builder_timeout` หลัง `instance_boot` ล่าสุด · ห้ามรัน pytest ชุดกว้างหรือ `-n` ตอน cockpit ตัวติดตั้งมี pane ทำงาน
- แก้ `remote/static/app.js|index.html` ต้อง bump `CACHE_NAME` ใน `sw.js` (PWA cache-first) · storage V2: 1 domain 1 โฟลเดอร์ ไม่มีไฟล์ลอย ไม่ลบข้อมูล · Lead พิมพ์ช้า = GIL convoy จาก worker thread → `py-spy dump` ไม่ใช่ดู CPU
