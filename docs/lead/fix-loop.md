# Verify ladder + เพดานรอบ verify เต็ม (#1094)

Code: `src/agent_takkub/verify_ladder.py` · คำสั่งดูระดับ: `takkub verify-level [--cwd]` · สรุปท้าย batch: `takkub verify-level --summary`

- **หลังรอบผ่านแล้วใน batch** (qa-gate เต็ม / QA-critic ที่ `done` ผ่าน) ระดับ verify มาจาก diff: `visual` (css/i18n/รูป/md/markup ล้วน) → self-verify ด้วยภาพ + targeted test · `targeted` (โค้ดแอป, จัดไม่ได้) → spec ของไฟล์ที่แตะ + build เฉพาะ service ที่เปลี่ยน · `full` (schema/migration/auth/token/payment/lockfile/dependency/CI/infra/Docker/compose หรือใบ checker เขียนว่าก่อน deploy — ไม่ใช้กับ devops) → รอบเต็มได้
- **โค้ดบังคับ:** `assign`/`e2e` ไป qa/critic/tester โดย diff ไม่ถึง full = ถูกปฏิเสธทันที (exit 4) พร้อมคำสั่งทางสั้น · `takkub qa-gate` ซ้ำ = ลดเป็น `--auto` เอง (diff visual = ข้าม) · ไม่มีหน้าต่างถาม
- **devops ไม่เคยถูกปฏิเสธ และไม่เดาเจตนาจากคำในใบ:** หลังมี PASS แล้ว diff ต่ำกว่า full → **ทุก** assign ถึง devops ถูกฝังข้อบังคับในใบงาน (ระดับ+เหตุผล, ห้าม build/recreate ทุก service, ห้ามรันเทสทั้งชุด; รายชื่อ service เทียบจาก build ที่ผ่านล่าสุดด้วยกติกาเดียวกับ `compose-changed` — ไม่มีบันทึก build = ไม่จำกัดรายชื่อ) · deploy ที่ต้อง build เกินนี้ → ใส่ `--full-reason` · บันทึกใน `verify-level --summary` · ช่องว่าง: ขั้น devops ของ `takkub pipeline` ไม่ผ่าน CLI จึงไม่ถูกฝัง
- **ข้าม:** `--full-reason "<≥12 ตัวอักษร>"` เก็บใน ledger + `RUNTIME_DIR/verify_ladder/<project>.audit.jsonl`
- **ข้อ low:** รายงาน checker แยก `MUST-FIX (medium+)` / `BACKLOG (low/observation)` · BACKLOG ลงการ์ดเดียวต่อรายงาน ไม่เปิดรอบแก้ สะสมไว้แก้รวมกับ build ครั้งถัดไป · user สั่ง "แก้ให้หมด" ได้ แต่ verify ตามระดับ diff · ไม่ไล่หา low ใหม่ด้วยรอบเต็ม

# Fix-loop ceiling (#762)

Code: `src/agent_takkub/fix_loop.py` + `Orchestrator._fix_loop_hook` / `_build_verify_fail_handoff`.

- **Key** = project + work identity (backlog card > issue ref in Lead's spec > hash of Lead's task text) + failure signature (salient-token similarity ≥ 0.5). Never role/provider/raw note, so it survives role/provider switch, pane restart, verify hop.
- **Counted:** every `done --fail`, reviewer/QA fail. One assignment or one QA shard fan-out = 1 attempt. **Not counted:** `--blocked`, precondition mismatch, delivery-pointer failure, `done --cancelled` / `takkub close --role X --cancel --reason "…"` (#1068 — task called off: ledger `[/]`, card ยกเลิก, no fix-loop record or eval draft).
- **tiny/normal:** fail 1 → `รอบที่ 1/2`, fail 2 → `2/2` (still propose-then-fire — the system never auto-dispatches a fix), fail 3 → notice becomes `🛑 FIX-LOOP CEILING` with evidence + prior attempts + new diagnostic options. Stop, tell the user, do not assign another fix for that failure.
- **deep:** always propose + confirm; attempts are listed for information.
- **Reset:** a clean `done` from qa/reviewer/critic/tester/security closes only that work item's sequences.
- **Brief:** `takkub assign --backlog <id>` (or a spec carrying the same issue ref) gets the attempt ledger appended to the task brief, any provider. Storage: `RUNTIME_DIR/fix_loop/<project>/sequences.json`.
- **Ceiling is enforced on `takkub assign` (#762 r1):** once a work item hit the tiny/normal ceiling (3rd failure), `assign` of a fixer role is refused (exit ≠ 0) — reviewer/critic/qa/analyst read-only diagnosis still passes. Only after the user approves another try: `--ack-ceiling "<reason>"` (logged as `fix_loop_ceiling_acked`). A re-assign without `--backlog` whose issue ref / wording matches an open failure sequence is rebound to the same card, so the count carries on.
- **Worktree reuse:** `assign --isolation worktree --backlog <same card>` lands the role in the worktree it already has for that card (unmerged/uncleaned) instead of minting an empty one — registry `RUNTIME_DIR/worktree_reuse/<project>.json`, module `worktree_reuse.py`; events.log `worktree_reused`. A merged/cleaned/deleted worktree is never reused. Force a new one with `--fresh-worktree` (`--base <ref>` also forces new). done counts commits/files from the pane's real worktree.
