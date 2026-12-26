# takkub CLI — full reference (Lead)

> ย้ายมาจาก cockpit CLAUDE.md (token diet 2026-08-04) — CLAUDE.md เก็บเฉพาะคำสั่งที่ใช้บ่อย
> ไฟล์นี้คือ reference เต็ม อ่าน on-demand เมื่อต้องใช้คำสั่งที่ไม่คุ้น

## คำสั่งทั้งหมด

```bash
takkub list                                            # ดูสถานะ panes ทั้งหมด
takkub status                                           # per-pane progress + stall detection (post-compact awareness)
takkub inbox [--role <role>]                           # (lead) อ่านเนื้อ done/FAILED report ที่ยังค้างคิว — status บอกแค่ "queued", inbox โชว์เนื้อจริง (#231); ⚠ unconfirmed origin = role ถูก respawn ระหว่างรอส่ง (#228)
takkub wait --hold [--role <r>]... [--timeout <s>]     # (lead) ไม่ใช่ขั้นตอนปกติหลัง assign (ค่าเริ่มต้น = จบเทิร์น) · ไม่ใส่ --hold = pane_guard deny · บล็อกจนกว่า done/FAILED report ของ role นั้นๆ ถึง Lead pane จริง — ไม่ใช่แค่หายจาก list (#242); ไม่ใส่ --role = รอทุก role active; ไม่ใส่ --timeout = default 1800s, cap 1800s (#253 — เดิม 7200s); waiter ซ้อนกันใน project เดียวกัน attach เข้าตัวเดิมอัตโนมัติ ไม่กองซ้ำ; role ที่ done/pane ปิดไปแล้วหรือไม่เคยถูก spawn resolve ทันที ไม่รอครบ timeout (#249); พิมพ์ heartbeat ระหว่างรอ; **#253:** ตื่นก่อนกำหนดถ้ามี blocking report (FAILED/spawn-failed/ฯลฯ) จาก role นอก --role ค้างอยู่ (`interrupted — [role] needs attention: ...`, exit code ≠ 0) — เช็คเนื้อหาด้วย `takkub inbox` ก่อน แล้วยิง `takkub wait` ใหม่เพื่อ resume watch role ที่ยังค้าง
takkub lock <name> [--wait <s>] [--note "..."]          # (#430, ทุก role) advisory lock ต่อ project รอบ shared resource (build dir/db) — ไฟล์ใน runtime/locks/<project>/ ใช้ได้แม้ cockpit ค้าง · ติด = exit 3 + บอกว่าใครถือ · `takkub lock --list` ดูทั้งหมด · `takkub unlock <name>` (holder เท่านั้น; lead `--force`) · หมดอายุเอง 30 นาที
takkub submit --role <role>                             # (#819, lead) กด Enter ให้ใบงาน/ข้อความที่ค้างในช่องพิมพ์ของ pane (stuck:composer) — ไม่ paste ซ้ำ · ช่องว่าง = ปฏิเสธ
takkub kill --role <role> [--pid N]                    # (#430, lead) ฆ่า process ใต้ pane นั้นทั้ง tree (หรือเฉพาะ --pid ที่อยู่ใต้ pane) ไม่ต้องไล่ PID เอง · ลง events.log `pane_children_killed`
takkub spawn-service --name <n> -- <cmd> [args]         # (#429, ทุก role) start service ให้อยู่รอด `done`/`close` — cockpit spawn นอก job/tree ของ pane (Windows DETACHED+BREAKAWAY_FROM_JOB / POSIX setsid) · log runtime/services/<project>/<n>.log · `--list` ดู · lead หยุดด้วย `takkub service-stop --name <n>` · ⚠️ git-bash/WSL: MSYS แปลง arg ที่ขึ้นต้น `/` เป็น Windows path (`/c` → `C:/Program Files/Git/c`) ทำ args เพี้ยน (#645) — ใช้ `--cmd-file <file>` (1 บรรทัด 1 argv) หรือ `MSYS_NO_PATHCONV=1`
takkub wait --cancel                                   # (lead) เลิกรอ waiter ที่ค้างอยู่ของ project นี้ ไม่ต้องรู้ wait_id (#249); `close-all` ก็เก็บให้อัตโนมัติ
takkub assign --role frontend "<task>"                 # spawn (ถ้ายังไม่เปิด) + ส่ง task
takkub webscan <url>... [--source DIR] [--engines a,b] [--profile safe|full] [--auth-header NAME] [--login-url URL] [--maxtime S]  # สแกนความปลอดภัยแบบลึกของระบบเราเอง (ทุกตัวรันจาก Docker): Nikto + Nuclei + testssl + OWASP ZAP กับทุก URL · profile full ตรวจหน้า login เพิ่ม: ส่งรหัสผิด 15 ครั้งด้วยบัญชีที่ไม่มีจริง ดูว่าระบบจำกัดจำนวนครั้งไหม (หาหน้า login เอง หรือระบุด้วย --login-url) · --source เพิ่ม Semgrep + OSV-Scanner + Gitleaks กับซอร์ส · --auth-header สแกนแบบล็อกอิน (ค่า header อ่านจาก env TAKKUB_WEBSCAN_AUTH ไม่รับเป็น flag) · safe (ค่าเริ่มต้น) ดูและไล่หน้าเท่านั้น ใช้กับ prod ได้ · full โจมตีฟอร์มจริง เฉพาะ local/UAT (host ภายนอกต้องใส่ --allow-remote-full) · ได้รายงาน HTML มีคะแนน + ไฟล์ .fix.md รายการที่ต้องแก้ ลง $TAKKUB_ARTIFACTS_DIR/webscan/
takkub e2e "<หน้า/flow ที่จะเทส>" [--url U] [--persona P]...  # เทสแบบผู้ใช้จริง = assign --role reviewer --mode e2e พร้อมกฎ skill `real-user-ux-qa` (รับ option เดียวกับ assign) · งานเทสหน้าจอที่ assign ปกติก็ถูกแนบกฎนี้ให้เอง · preset ทำเอง/คู่ = คืนใบงานให้ Lead เทสเอง
takkub assign --role reviewer --mode subagent "<scan>" # native child ของ provider เดียวกับ Lead; ไม่เปิด pane/ไม่ใช่ model-diversity
takkub subagent-done --role reviewer "<summary>"        # child ปิดงานเข้า ledger/inbox/wait (คำสั่งอยู่ใน task capsule)
takkub assign --role backend --cwd <path> "<task>"     # override role-aware default cwd
takkub assign --role reviewer --mode e2e --model <haiku-or-flash-id> "<scan>" # override model เฉพาะ pane ที่ spawn ใหม่; precedence: assign > role > provider > CLI default
takkub assign --role backend --effort low "<task>"     # (#323) override reasoning-effort เฉพาะ pane ที่ spawn ใหม่ (low/medium/high); precedence: assign > role > TAKKUB_TEAMMATE_EFFORT env > tier default; provider ไม่มี effort knob (opencode/cursor วันนี้ — gap #103) = ignore เงียบ ไม่ error; provider มี knob แต่ไม่รับ level นี้ (เช่น xhigh บน codex) = error ชัดก่อน spawn; agy/gemini มี `--effort` จริง (#125 ที่เคย disable ไว้ ถูก fix ต้นทางใน agy 1.1.10 แล้ว — ดู provider_spec.gemini_spec)
takkub assign --role backend --requires-commit "<task>" # gate done: flag uncommitted changes ให้ Lead (Lead commit)
takkub assign --role backend --auto-chain "<task>"     # impl done → auto verify sequence (devops→qa) ไม่ต้อง propose
takkub assign --role frontend --shards 5 "<5 ชิ้นอิสระ>"  # (#641) DEFAULT fan-out = เปิด pane เดียว แล้ว pane ยิง native subagent 5 ตัวคู่ขนานเอง (claude Agent / codex spawn_agent / agy run_subagent / opencode task) → done ครั้งเดียว · ห้ามยิง frontend#1..#5 แยก pane เอง
takkub assign --role backend --shards 4 --fanout pane "<task>"      # (#641) บังคับแบบเดิม N shard panes (backend#1…#4 · env TAKKUB_SHARD/_TOTAL) · --fanout subagent = บังคับแบบใหม่ error ถ้า provider/role ทำไม่ได้
takkub assign --role reviewer --mode e2e --shards 4 "<task>"        # browser-QA shard = N parallel shard panes เสมอ (qa#1…#N internally · browser profile ต่อ shard) — #590: use this canonical form, not bare --role qa, so provider/model/effort resolve against the row Settings actually shows
takkub assign --role reviewer --mode e2e --plan --shards 4 "<task>" # plan-first: planner pane แบ่ง N buckets → auto fan-out qa#1…#N ฉลาด (ต้อง --shards ≥ 2)
takkub assign --role frontend --isolation worktree "<task>" # pane รันใน git worktree+branch แยก (wt/<role>-<ts>) — build ขนานไม่ชนกัน · done → Lead ได้ merge PROPOSAL (ไม่ auto) · ไม่ใช่ git repo → fallback shared+warn (#81)
# ⚠ (#707) assign บน shared tree จะเตือนทันทีถ้า task สั่ง `git commit/push/merge/rebase/stash/checkout/switch/restore/reset/worktree/tag` (ยกเว้นประโยคห้าม) — pane ทำไม่ได้ (pane_guard บล็อก) อย่าให้ pane ไปชนตอนท้าย: เขียนว่า Lead จะทำส่วนนั้นให้ · lockfile เปลี่ยนจาก npm ci → pane รายงาน Lead revert · snapshot สำหรับ build: pane ใช้ `git worktree add --detach <path ใต้ TEMP> HEAD` ได้ (#707 carve-out — เฉพาะ --detach + path ใต้ temp dir, ไม่มี -b/--force)
takkub assign --role backend --task-file <path>        # (#491) อ่าน task จากไฟล์ (utf-8) แทน positional — เลี่ยง shell กิน backtick/$()/วงเล็บ; mutually exclusive กับ positional task; `--task-file -` หรือ positional "-" = อ่านจาก stdin
takkub worktree list [--cwd <path>]                    # ดู wt/* worktrees + commits-ahead + dirty (lead only · ใช้ได้แม้ cockpit ปิด)
takkub worktree merge --role <r> [--keep]              # merge --no-ff branch ล่าสุดของ role กลับ main + cleanup (conflict → auto-abort, worktree อยู่ครบ) · หรือ --branch wt/... ระบุเอง
takkub worktree clean [--force]                        # เก็บกวาด wt/* ที่เหลือค้าง — default ลบเฉพาะ clean+ไม่มี commit · --force ลบหมด (งาน dirty หาย!)
takkub send --to backend "<message>"                   # peer message (CC Lead อัตโนมัติ)
takkub send --to backend --from-file <path>            # (#491) อ่านข้อความจากไฟล์ (utf-8) แทน positional — เลี่ยง shell กิน backtick/$()/วงเล็บ; mutually exclusive กับ positional msg; `--from-file -` หรือ positional "-" = อ่านจาก stdin
# ⚠ (#679) ข้อความ/สเปคที่มี backtick ทุกครั้ง **ต้องใช้ --from-file/--task-file/--body-file เสมอ** — ส่งเป็น argument ตรงๆ = shell รันคำสั่งใน backtick จริง (เคยรัน test suite โดยไม่ตั้งใจ + เนื้อหาหายเงียบ) · takkub issue new ก็มี --body-file <path|-> แล้ว
takkub messages --role <r> [--limit N]                # (#277) audit log ของ takkub send ถึง role นั้น — ถึงมือจริง/ยังไม่ยืนยัน/รอ pane/ยกเลิก · **#705:** assign ใหม่ = งานใหม่ → ข้อความ "ส่งแล้วยังไม่ยืนยัน" ของ pane เดิมถูกยกเลิกอัตโนมัติ (`งานเก่า — ยกเลิกตอน assign ใหม่`) ไม่ replay ใส่ pane ใหม่ · ที่ยัง "รอ pane เปิด" จะถูกส่งพร้อมป้าย stale (assign เตือนจำนวนจริง)
takkub messages --role <r> --drop                      # (#705, lead) ยกเลิกทุกข้อความที่ยังไม่ถึง pane (sent-unconfirmed + รอ pane เปิด) ใช้ก่อน assign งานใหม่ที่ไม่เกี่ยวกับข้อความเก่า
takkub tail --role <r> [--lines N]                     # (#541/#708) จอของ pane: pane ที่ยังเปิด = หน้าจอที่ render แล้วเหมือนที่คนเห็น ("ok (live screen)") · pane ที่ปิดแล้ว = render transcript ผ่าน terminal emulator (ไม่ใช่ raw ANSI ปนบรรทัดอีกแล้ว)
takkub goal "<objective>"                              # ตั้งเป้าหมาย session — prepend เข้าทุก assign task หลังจากนี้
takkub goal                                            # โชว์ goal ปัจจุบัน
takkub goal --clear                                    # ล้าง goal
takkub harvest --role <role>                           # กู้งานของ pane ที่ทำเสร็จแต่ลืม takkub done (scan artifacts) — note ที่สังเคราะห์ใส่ path ของ artifact ให้แล้ว (ผ่าน gate #433 ได้ถ้ามี screenshot จริง)
takkub harvest --role <role> --auto-confirm --note "<หลักฐาน>"   # #697: ถ้ามี role อื่น active บน project root เดียวกัน scan แยกเจ้าของไม่ได้ = `unattributed` → --auto-confirm ถูกปฏิเสธ (exit 4) เว้นแต่ใส่ --note หลักฐานของ role นั้นเอง หรือยืนยันแบบ interactive
takkub backlog add "<title>" [--detail ..] [--source ..] [--file p:line] [--impact ..] [--severity ..]   # (#684) จดงานที่เห็นแต่ยังไม่ทำ — ต่อโปรเจค อยู่ข้ามการ restart
takkub backlog list [--status open|todo|doing|blocked|deferred|done]   # คิวงานถัดไป — ดูก่อนถาม user ว่าทำอะไรต่อ
takkub backlog show <id> · done <id> · block <id> "<reason>" · defer <id> · status <id> <status>
takkub backlog assign <id> --role <role>                # ยิง takkub assign จากใบ backlog แล้วผูก id ให้เอง
takkub backlog start [<id>] [--title "<งาน>"]          # (#714) Lead จะทำเอง — ต้องมีใบ doing ก่อนแก้ไฟล์ (guard บังคับ) · แสดงงานค้างให้แจ้ง user
takkub backlog pending                                  # (#714) ใบที่ยังไม่ปิดทั้งหมด (รวม deferred) เรียงจากค้างนานสุด
takkub assign ... --backlog <id>                        # (#714) ผูกงานกับใบที่มีอยู่ · ไม่ใส่ = ระบบสร้างใบจาก task ให้เอง
takkub assign ... --ack-ceiling "<reason>"                # (#762) override fix-loop ceiling refusal — only after user approval
takkub assign ... --isolation worktree --fresh-worktree      # force a new worktree (default: reuse this role's unmerged one for the same --backlog card)
takkub eval add "<title>" --check "<cmd>" [--expected ..] [--cwd ..] [--backlog/--issue ..] · list · show <id> · set <id> --check .. · run [--id ..] [--confirm <token>] · retire <id>   # เคสที่เคยพลาด + check ที่รันซ้ำได้ (exit 0 = ผ่าน) · `run` เฉยๆ = พิมพ์แผน (id+cwd+check) + token **ไม่รัน** → อ่านทุก check แล้ว `run --confirm <token>` (ไฟล์ถูกแก้หลังดูแผน = token ไม่ตรง ปฏิเสธ) · run เทียบรอบก่อน (REGRESSED เด่น) · draft มาจาก fix-loop ที่ปิดสะอาด → เติม check ด้วย set · ดู docs/architecture/eval-loop.md
takkub backlog import <file.md>                         # นำเข้าตาราง markdown (| title | detail | ... |) เป็นใบ backlog
takkub close --role qa                                 # ปิด pane เดียว — 2.1.17: pane ไม่ปิดเองหลัง done แล้ว (นั่งรอ 30 นาที) assign role เดิมซ้ำ = paste เข้า session เดิม ไม่ boot ใหม่ · close เองเฉพาะจะเปลี่ยน provider/model หรือเลิกใช้ (เปลี่ยน worktree ระบบปิด+เปิดใหม่ให้เอง)
takkub close-all                                       # ปิด teammate ทั้งหมด (Lead รอด)
takkub end-session --note "<สรุป>"                     # เขียน session summary ลง runtime/sessions (ไม่มี teammate เหลือ → docker compose stack ของโปรเจคถูก down อัตโนมัติ #984)
takkub compose-keep [--off]                            # user บอกให้เก็บ stack ของโปรเจคนี้ไว้ → ไม่ down อัตโนมัติ (ตอน end-session/ปิดแท็บ/deploy prod) จนกว่าจะ --off หรือ restart cockpit
takkub qa-gate                                         # canonical gate (#325): venv-check → full pytest → ruff check src/tests/ → lint-imports, 1 table + exit code, report → `<DATA_HOME>/runtime/qa-reports/` (ไม่เขียนใน repo, #436) · pure-local (cockpit ปิดก็รันได้) · ทุก role/CI/มือ user เรียกตัวเดียวกัน — ห้ามพิมพ์ pytest/ruff/lint-imports ดิบ
takkub qa-gate --auto                                  # #436: เลือก tier จาก git diff + พิมพ์เหตุผล — style/asset/i18n/md ล้วน = ไม่รัน test เลย (Node: typecheck เท่านั้น) · module logic = targeted tests ที่ map ได้ (Node #482: `jest --findRelatedTests`/`vitest related` เฉพาะไฟล์ที่แก้ ถ้ามี jest/vitest จริง — ไม่มี หรือมีแต่ script `verify` รวมทุกอย่างเป็นก้อนเดียว = narrow ไม่ได้ widen เป็น full พร้อมบอกเหตุผลตรงๆ, ไม่เงียบ; typecheck รันเต็มเสมอไม่ว่ากรณีไหน · targeted tier ที่ narrow ได้จริงไม่ต้องรอ full-gate lock เหมือน Python) · api/auth/schema/shared/tooling = full · clean tree ไม่มี diff เลย (#482): เทียบ `origin/<default-branch>..HEAD` ก่อน (จับ commit ที่ยัง unpushed ทั้งหมด ไม่ใช่แค่ commit ล่าสุด) ไม่มี remote = fallback `HEAD~1..HEAD` ไม่มีทั้งคู่ = tier "none" แนะนำรัน full ตรงๆ ในผลลัพธ์ ไม่ใช่เงียบข้ามแบบ style-only — **#485: รันโดย qa pane ครั้งเดียวตอนจบ batch** (หลัง qa เทสงานที่แก้ผ่านแล้ว ก่อน merge/push) — specialist ห้ามรัน gate เองก่อน `takkub done` (gate ต่อทุก done ทำเครื่อง user ค้าง)
takkub qa-gate --targeted <path...>                    # tier กลางทาง: pytest เฉพาะ path ที่ให้ (ข้าม ruff/lint-imports, ไม่เขียน report) — full gate ไม่ใส่ flag รันครั้งเดียวที่ batch gate
takkub qa-gate            (ใน Node project)          # #329/#368: delegate ไป check ของโปรเจคนั้น — ลำดับ: `verify` script › `typecheck` script › `tsc -p tsconfig.json --noEmit` (root ไม่มี → ทุก workspace package ที่มี tsconfig) › `test` › eslint · package manager จาก lockfile (pnpm/yarn/bun/npm ห้าม hardcode) · typecheck รันก่อนและรันเต็มเสมอ (vitest/esbuild ไม่เช็ค type → false-PASS แล้วไปแดง CI คือสิ่งที่ #368 ปิด) · explicit `--targeted <path...>` (CLI flag ตรงๆ) ไม่ narrow อะไรบน Node (gate บอกตรงๆ) — คนละอันกับ `--auto`'s module-logic tier ที่ narrow ได้จริงด้วย jest/vitest related-files mode ข้างบน (#482)
takkub qa-gate --only <step>[,<step>]                  # #1094: รันเฉพาะ step ที่ระบุ (Node เลือกราย workspace `web`/`test:apps/web` หรือราย script `test:vitest` ได้) · ผลขึ้น `PARTIAL: ran X of Y` ไม่นับเป็น GATE: PASS
takkub qa-gate --list-steps                            # #1094: ดูชื่อ step ที่ --only รับ
takkub qa-gate --full-reason "<เหตุผล ≥12 ตัวอักษร>"      # #1094: รันเต็มซ้ำทั้งที่ batch ผ่านแล้ว (เก็บใน ledger) · assign/e2e ใช้ flag เดียวกัน · รอบที่ถูกข้าม = exit 4
takkub verify-level [--summary] [--cwd <dir>]          # #1094: อ่านอย่างเดียว — visual / targeted / full ของ diff ตั้งแต่รอบที่ผ่านล่าสุดใน batch
takkub compose-changed [--since <ref>] [--file <compose>]  # #1094: อ่านอย่างเดียว ไม่รัน docker — บอก service ที่ต้อง build + คำสั่ง · ไม่แน่ใจ (รวมถึงไม่ใส่ --since และไม่มีบันทึก build) = build ทุกตัว
takkub qa-gate --v2-flags                              # รัน gate ซ้ำพร้อมบังคับ TAKKUB_V2_ROUTER/_CONVERSATION/_CONTEXT/_BRAIN/_SCHEDULER=1 ก่อน default-on (#309)
takkub doctor                                          # diagnose cockpit env (claude/node/plugins/mcps/projects) · --fix auto-fix (ไม่ลง provider ให้ ต้องใส่ --install-providers)
takkub doctor --live                                   # + เช็ค spawn-queue wedge จาก orchestrator ที่รันอยู่ (#141) · cockpit ปิด = SKIP
takkub provider list                                   # provider ทั้งหมด + สถานะติดตั้ง + model ที่ตั้งไว้
takkub provider install <name>                         # ติดตั้ง CLI ของ provider นั้น (lead only · cursor/gemini ติดตั้งเองเท่านั้น)
takkub provider model <name>                           # ดู model ที่ provider นั้นใช้
takkub provider model <name> <model>                   # ตั้ง model (ว่าง/--clear = ใช้ default ของ CLI) · ต่อ role ตั้งที่ Settings
takkub ma [--since-hours N] [--no-net] [--json]         # (operator) รวบรวม issue, PR, สถานะ CI, events.log และสถานะ repo ให้ Lead ตรวจและแก้ต่อในรอบเดียวกัน · --no-net = ดูเฉพาะ log ในเครื่อง
takkub secrets scrub --date YYYY-MM-DD [--apply]        # นับ transcript ที่มีรูปแบบข้อมูลลับ จากนั้นใช้ --apply เมื่อปิด cockpit แล้วเพื่อแทนค่าที่พบ
takkub pm summary [--days N] [--pending] [--project X] # ภาพรวมทุกโปรเจคย้อนหลัง N วัน (done / ยังไม่ส่ง done / FAILED / REMAINING / backlog) · อ่านอย่างเดียว · ใช้ได้ทุก role (PM pane ใช้เป็นหลัก)
takkub pm send --project X "<งาน>" [--from-file p]   # (PM pane เท่านั้น) ส่งงานถึง Lead ของโปรเจค X — Lead เห็นเป็น `[PM → lead] สั่งงาน (เจ้าของสั่งผ่านแท็บ PM …): <งาน>` · แท็บยังไม่เปิด = รอส่งตอนเปิด
takkub pm projects | takkub pm backlog --project X     # รายชื่อโปรเจค+folder / backlog ทุกสถานะของโปรเจคหนึ่ง
takkub restart                                         # restart cockpit ทั้งแอปจาก terminal (persist state → relaunch · panes respawn) — lead/terminal only
takkub search "<query>"                                # grep บทสนทนา Claude Code เก่าทุกโปรเจค (--days N · --all · --project)
takkub services start|stop|ps|logs                     # docker compose ของ project ที่ active (cwd)
takkub pipeline run <template>                         # start pipeline template (lead only)
takkub issue new ... --severity <s>                     # **issue = บั๊กเท่านั้น** (user 2026-09-25) — งานถอด/refactor/feature/cleanup ลง `takkub backlog add` แทน · (#297) cockpit เปิด issue ให้อัตโนมัติด้วยเมื่อเจอ crash หรือสัญญาณผิดปกติใน events.log — เปิดเป็น default ปิดที่ Settings → Performance หรือ TAKKUB_AUTO_ISSUE=0 · ส่งแค่ชนิด event + จำนวน + version + platform ไม่ส่งเนื้อ task/path/token
takkub issue list                                      # ดู cockpit issue queue (default อ่าน store ของ agent-takkub · --no-cockpit-bug = ของ project)
takkub issue new "<title>" --severity <low|med|high> --tag <a,b> --body "..."  # ลง agent-takkub repo เสมอ (default)
takkub issue new "<title>" --no-cockpit-bug --body "..."  # opt-out: ลง repo ของ project ที่ active (cwd) แทน
takkub mcp|plugins list·allow·deny·reset·add·remove    # ปรับ MCP/plugin policy ต่อ role (mutation lead-only)
takkub report publish <file> [--name n] [--project p] [--expires 30d|12h|none] [--label "..."]  # (#367, lead only) แชร์ไฟล์ standalone (.html/.png/.jpg/.svg/.pdf/.json/.md) ผ่าน share-token URL บน tunnel domain ของ cockpit เอง แทน Claude Artifact URL — ชื่อเดิม republish = ไฟล์ใหม่ token เดิม (ลิงก์ไม่เปลี่ยน); ปฏิเสธ HTML ที่มี external <script>/<link>/<img> (ต้อง standalone จริง)
takkub report list [--project p]                       # ดูรายการ report ที่ publish แล้ว + URL แต่ละอัน
takkub report index [--out f.html] [--open]             # หน้าเดียวรวม report ที่ publish ของทุกโปรเจค: สถานะ ลิงก์ คำสั่งปิดลิงก์
takkub report revoke <name> [--project p] [--delete]    # ตัดลิงก์ (token ตาย) — ไฟล์ยังอยู่เว้นแต่ใส่ --delete
takkub report rotate <name> [--project p]               # ออก token ใหม่ — ลิงก์เก่าตายทันที ลิงก์ใหม่ใช้ได้
takkub report relink [--project p]                      # (#451) พิมพ์ลิงก์ปัจจุบัน (secret_path ตอนนี้) ของทุก report ที่ยัง active — ใช้เมื่อ Remote ถูก Disable/re-pair แล้ว secret เปลี่ยน
takkub skills learned status|list|runs [--project p]    # Skill Learning: skill ที่ระบบกลั่นเองจากทุก done (ทุก provider) + usage/รอบล่าสุด
takkub skills learned show <name> | show-run <run_id>   # body + ledger ของ skill / สิ่งที่รอบนั้นเสนอ-land-ถูกปฏิเสธพร้อมเหตุผล
takkub skills learned reflect --role <r> [--note "…"]   # (lead only) กลั่นงานล่าสุดของ role นั้นทันที (ข้าม gate คุ้ม/cooldown) — ผลมาเป็น Lead notice
takkub skills learned mode auto|propose|off             # auto=ตรวจผ่านแล้ว land · propose=รอ approve/reject <run_id> · off=หยุดกลั่น (env TAKKUB_SKILL_LEARNING ทับได้)
takkub skills learned provider auto|claude|codex|opencode|cursor  # ผู้กลั่น — auto ลองตามลำดับจนกว่าจะได้ (gemini ไม่เป็นผู้กลั่น: agy -p ต้องมี TTY)
takkub skills learned archive|revive <name> · archived · curate  # archive = ย้าย ไม่ลบ · curate = รวม skill ซ้ำทั้งห้องสมุดเดี๋ยวนี้
```

**Skill Learning** (design: `docs/architecture/skill-learning.md`): pane ที่ทำตาม skill ที่เรียนรู้ไว้ต้องใส่ `[skill: <name>]` ใน done note — เป็นสัญญาณเดียวที่นับว่า skill มีประโยชน์ (index ใน boot context บอก pane ให้อยู่แล้ว) · skill ที่ไม่มีใครใช้/เปิดอ่านเลยหลังครบ probation ถูก archive เอง

**ข้อจำกัดสำคัญของ `takkub report`:** ลิงก์เปิดจากนอกเครื่องได้ **เฉพาะตอน Remote เปิดอยู่จริง** (Settings → Remote enabled + tunnel connect ขึ้น) — ปิด Remote อยู่ = publish/list ยังทำงาน (เขียนไฟล์ + คืน token ปกติ) แต่ลิงก์ที่ได้ยังเปิดจากนอกไม่ได้ ทุกครั้งที่ `publish`/`list`/`rotate` จะพิมพ์บรรทัดสถานะ Remote ให้ชัดเสมอ (`Remote: เปิดอยู่ (tunnel up) → URL ใช้ได้` หรือ `Remote: ปิดอยู่ → ...`) — คำสั่งนี้**ไม่เปิด Remote ให้อัตโนมัติ**, ต้องไปเปิดเองที่ Settings → Remote ก่อน (ยังไม่มีคำสั่ง CLI สำหรับเปิด/ปิด Remote)

ถ้าไม่ระบุ `--cwd`: frontend/designer→web, backend→api, mobile→mobile (fallback web), devops→api (fallback infra), qa/reviewer/critic→first matched path

`takkub spawn` ไม่ค่อยใช้ — Lead ใช้ `assign` แทน (orchestrator spawn อัตโนมัติถ้า pane ยังไม่เปิด)

## Tooling ที่ pane มี (รายละเอียด)

- **Plugin พื้นฐานของทุก pane = pordee เท่านั้น (2.2.61)** — superpowers / official marketplace / UI-UX Pro Max ไม่ถูกติดตั้งหรือส่งเข้า pane แล้ว (ตรวจ prod: แทบไม่ถูกใช้) · จะให้ role ใดได้ต้องติดตั้งเองแล้วเปิดใน Plugins Matrix
- **MCP servers + plugins ต่อ role = policy เดียว** (`~/.takkub/pane-tools.json` · module `pane_tools_policy.py`) — default: qa/critic/designer ได้ playwright + chrome-devtools, role อื่นไม่มี MCP เลย (ประหยัด ~15k tokens/pane) · ปรับได้ 3 ทาง: แก้ไฟล์ตรง / `takkub mcp|plugins ...` (mutation lead-only) / chip **👥 Team → MCP Matrix / Plugins Matrix** ใน status bar · มีผลกับ pane ที่ spawn ใหม่ทันที · **user-level `~/.claude.json` mcpServers ไม่เข้า pane เด็ดขาด** (`--strict-mcp-config` + `--setting-sources project,local`)
- **Claude `secret_guard`** บล็อก `docker compose config` แบบเต็ม (resolve ค่าลับ) แต่ยอมให้ `--quiet`/`-q`, `--images`, `--services` (รวม `--profiles`/`--volumes`/`--networks`) · ข้อความ denial ระบุคำสั่งย่อยที่ติด (รวมคำสั่งอ่านไฟล์ เช่น `cat`/`grep`) · ครอบทั้ง Bash และ PowerShell tool · ค่า option ที่มี `$`, glob, `{}`, `~` หรือ quote ผสม และ `-f` ที่ชี้ `/dev/…`/`/proc/…` ถูกปฏิเสธ · ข้อความใน quote ของ `takkub …`/`git commit` ที่แค่เอ่ยถึงคำสั่งไม่ถูกบล็อก (heredoc ยังถูกบล็อก → เขียนไฟล์ด้วย Write tool) · provider อื่นนอกจาก Claude ไม่มี PreToolUse secret guard นี้
- **MCP timeout** — `MCP_TOOL_TIMEOUT=180000` (3 นาที) inject ทุก pane โดย default — กัน browser MCP timeout 60s ที่ทำ Lighthouse audit/page load พังบ่อย override ที่ cockpit env ได้
- **rtk CLI** — token-optimized wrappers (ดู `~/.claude/CLAUDE.md`)
