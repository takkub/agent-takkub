# 2026-12-09 — `takkub ma`, UI ค้างบน cockpit ตัวติดตั้ง, และของที่ไม่ได้ใช้

ทุกตัวเลขมาจากไฟล์จริงบนเครื่องนี้ อ่านอย่างเดียว ไม่ได้แตะ cockpit ตัวติดตั้งที่กำลังรันงาน
สคริปต์ที่ใช้วัดอยู่ใน `runtime/exports/2026-12-09/agent-takkub/` (`stall/`, `unused/`)

## 1. UI ค้าง (main_thread_stall) บน cockpit ตัวติดตั้ง 2.2.71

ช่วงที่วัด: `~/.agent-takkub/runtime/events.log` 2026-12-09 09:30–12:07 (2.6 ชม. หลังเปิดเครื่อง)

| กลุ่ม | จำนวน | เวลารวม | ลักษณะ |
|---|---|---|---|
| ทั้ง process หยุด (watchdog หยุดไปด้วย ≥ 2 วิ) | 60 | 211 วิ | ยาวสุด 23.9 วิ — เครื่องอิ่ม (RAM 82% / CPU 70% ตอนวัด) ไม่ใช่โค้ดจุดใดจุดหนึ่ง |
| กึ่งกลาง (watchdog ช้า 0.5–2 วิ) | 29 | 151 วิ | |
| เฉพาะ thread หลัก (watchdog ตรงเวลา) | 215 | 221 วิ | median 0.9 วิ, p90 1.2 วิ, มีแค่ 2 ครั้งที่ ≥ 3 วิ |

ข้อเท็จจริงของกลุ่ม "เฉพาะ thread หลัก":

- ตำแหน่งโค้ดที่ค้างกระจาย: event loop เปล่า 51 ครั้ง, `_check_stuck_panes` 22, `_render_row` 12,
  `role_models._sanitize` 9, `storage_layout_v2` 15, และบรรทัด Python ล้วนอย่าง `pathlib.__truediv__`
  หรือ `return data["policy"]` (#1085) — บรรทัดพวกนี้ไม่มี I/O จึงค้าง 1–14 วิเองไม่ได้
  แปลว่า thread หลักไม่ได้คิวรัน ไม่ใช่ติดที่บรรทัดนั้น
- 215 จาก 219 ครั้งเกิดตอน pane กำลังพ่น output (median 4 KB/วิ) มีแค่ 4 ครั้งที่ output เงียบ
- สมมติฐาน "reader thread ของ pane ที่นั่งเฉยปลุกทุก 1 ms" **ไม่จริง**: วัดด้วย
  `stall/idle_reader_bench.py` (pane เปล่า 12 ตัวผ่าน backend จริง) งานบน thread หลักไม่ช้าลง
  (p50 0.66 → 0.82 ms) และ reader ตื่น ~0–1 ครั้ง/วิ/pane เพราะ `read` บล็อกรอข้อมูลอยู่แล้ว

ที่ยังไม่รู้: thread ไหนถือ GIL ตอน pane พ่น output (ตัวอ่าน pty, ตัวป้อน pyte, หรือ worker อื่น)
ต้องใช้ `py-spy dump` กับ process จริง หรือ harness ที่พ่น output ผ่าน `PtySession` เต็มเส้นทาง —
ยังไม่ได้ทำ (วันนี้ห้ามแตะตัวติดตั้ง)

ที่แก้แล้วในรอบนี้:

- `takkub ma` จาก dev อ่าน log ของตัวติดตั้งด้วย (เดิมเห็น 2 ครั้ง ของจริง 300)
- #1084: `takkub done` ไม่รัน git บน thread หลักเพื่อเก็บสถิติอีก
- #1085 ไม่ได้แก้โค้ด: ตำแหน่งที่รายงาน (`quota_policy:195`) คือ `return` ธรรมดา — เป็นอาการของข้อบนสุด

## 2. Issue ที่เปิดค้าง 9 ใบ

| # | ผล | หลักฐาน |
|---|---|---|
| 1080 | แก้ | โน้ตตัวอย่างจริงผ่านกฎใหม่ 9/9 เคส |
| 1081 | แก้ส่วน doctor | รัน `rtk grep` บน rtk 1.3.0 ไม่มี rg: stderr 0 byte · ส่วน `\| head` exit 101 เป็นของ rtk |
| 1082 | แก้ | เทสใหม่ใน `test_issue_1047_impact_owner.py` |
| 1083 | บางส่วน | ไม่เลือก gemini ที่ไม่มี login ใน keyring · สาเหตุ exit 1 ยังไม่รู้ (เครื่อง macOS ของผู้ใช้อีกคน) |
| 1084 | แก้ | ดูข้อ 1 |
| 1085 | ไม่ใช่บั๊กจุดนั้น | ดูข้อ 1 |
| 1086 | แก้ | marker "press any key to log in" จากหน้าจอจริงใน issue |
| 1087 | แก้ | repo เปล่าในโฟลเดอร์แม่: เดิม `None` ตอนนี้ `repos:<hash>` |
| 1088 | แก้ | ทำซ้ำได้: pwsh ตายทันทีไม่มี output · หลังแก้สคริปต์รันจบ มี output ครบ |

Dependabot 30 รายการเป็น `filelock` ตัวเดียว (ใช้ผ่าน pre-commit ตอนพัฒนา) → 4.3.2

## 3. ของที่ไม่ได้ใช้ — วัด 30 วัน

ช่องทางที่วัด: transcript ของ claude pane ทุก account + Lead ของ dev (2,421 session), event log ของ
cockpit สองตัว, วันที่แก้ไขล่าสุดของโฟลเดอร์ข้อมูล
**ช่องทางที่ยังวัดไม่ได้:** pane ที่รันด้วย codex / agy / opencode (สคริปต์อ่าน log ของ codex ไม่ออก
ได้ 0 จาก 566 ไฟล์ ซึ่งไม่น่าเชื่อ), คำสั่งที่ผู้ใช้พิมพ์เองใน terminal, ปุ่มใน GUI

### พิสูจน์ได้ว่าไม่ได้ใช้

| ของ | หลักฐาน | สถานะ |
|---|---|---|
| Graft | 25 ครั้ง / 15 session, เพดานประหยัด ≈ 0.5% | ถอดแล้วใน 2.3.0 |
| **Obsidian vault mirror** | โค้ดหา vault ที่ `~/second-brain` ซึ่งไม่มีอยู่ · vault จริงอยู่ที่ `WebstormProjects/second-brain` · `TAKKUB_VAULT_DIR` ไม่ได้ตั้ง · ไฟล์สุดท้ายที่ cockpit เขียนลง vault คือ **2026-08-18** (16 สัปดาห์ก่อน) · event เกี่ยวกับ vault = 0 · pane แตะ path ของ vault 11 ครั้งใน 30 วัน | **รอเจ้าของตัดสิน** (ดูล่าง) |

Obsidian: ระบบ "เละ" จริงในความหมายว่าหยุดทำงานเงียบๆ มา 16 สัปดาห์โดยไม่มีอะไรเตือน
โค้ดที่เกี่ยว ~1,600 บรรทัดใน 6 ไฟล์ (`vault_mirror`, `vault_graph`, `obsidian_*`) + 5 จุดใน orchestrator
+ `docs/lead/vault.md` ที่บอก Lead ให้ไปค้น vault ซึ่งข้อมูลเก่า 4 เดือน
ความจำข้ามงานของ agent ตอนนี้มาจาก Brain (`system/brain/`) และ session log ใน `runtime/sessions/`
ซึ่งยังทำงานอยู่ (session_report 202 ครั้ง/วัน) ไม่ได้พึ่ง Obsidian
ทางเลือก: (ก) ถอดส่วนที่เขียน/อ่าน vault ออก เก็บตัวช่วยที่ session log ใช้ร่วม — ข้อมูลใน vault ไม่ถูกแตะ
(ข) ซ่อม: เพิ่มช่องตั้ง path ของ vault ใน Settings แล้ว doctor เตือนเมื่อหาไม่เจอ
**ตัดสินแล้ว 2026-12-09: เจ้าของเลือก (ก) — ถอดใน 2.3.0 (ข้อมูลใน vault ไม่ถูกแตะ)**
แนะนำ (ก) เว้นแต่เจ้าของยังเปิด Obsidian อ่านเองเป็นประจำ (โฟลเดอร์ `.obsidian` ถูกแตะล่าสุด 2026-11-26)

### คำสั่งที่ pane ไม่เคยเรียกเลยใน 30 วัน (ยังไม่พอจะถอด — ต้องเช็คช่องทาง GUI/ผู้ใช้พิมพ์เองก่อน)

`codex` (one-shot — นโยบาย Lead ห้ามใช้อยู่แล้ว) · `goal` · `pipeline` · `docs-verify` · `lead-edits` ·
`mcp-fallback` · `preview` · `provision` · `migrate` · `migrate-skills` · `service-stop`
(`provision` / `migrate` ทำงานตอนติดตั้งหรือเปิดโปรแกรม ไม่ใช่จาก pane จึงเป็น 0 โดยธรรมชาติ)

เรียก 1–3 ครั้ง: `audit-skills` `backups` `cleanup` `harvest` `usage` `verify` `design` `member` `bbb` `plugins`

### ใช้งานจริง (เก็บ)

Playwright MCP 10,562 ครั้ง / 384 session · skill 220 ตัว เรียก 3,124 ครั้ง · `backlog` 454 ·
`worktree` 194 · `search` 39 · `pm` 43 · `e2e` 8 · `eval` 9 · remote (มือถือ) 258 ครั้ง/วัน ·
skill learning 74 event/วัน · Brain เขียน/อ่านทุกวัน
