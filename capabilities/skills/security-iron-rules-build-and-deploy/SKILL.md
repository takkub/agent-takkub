---
name: security-iron-rules-build-and-deploy
description: Use BEFORE any deploy/release (UAT or prod), when writing a Dockerfile/CI/nginx config, adding or upgrading dependencies, starting a new system, or when the owner asks 'are we safe / did we get hacked'. Iron rules (กฎเหล็ก) - supported+patched runtime, pinned base image, vendor advisories, frozen lockfile, edge default-deny, backup+rollback, UAT first with a watch window, honest report. Any rule failing = do not ship, report to the owner.
---

# Security iron rules: building and deploying (กฎเหล็กความปลอดภัย)

A rule that fails is a **release blocker**. Stop and tell the owner the gap in plain words; do not
"ship now, fix later" on your own. Only the owner can accept a risk, and the acceptance goes in the
report, tied to one exact version and environment. Skip a rule only when the project has nothing it
applies to (no container, no proxy), and say so.

## A. Gate before every deploy, in this order

1. **The runtime is supported and patched. Check what is RUNNING, not the repo.**
   `docker exec <container> node -v` (or that language's equivalent) in every environment.
   - Every image that parses traffic counts: app runtime, reverse proxy, database, cache,
     connection pooler, admin tools. A patched app behind an unpatched proxy is still exposed. A
     repo with no proxy may sit behind a shared one on the server.
   - End-of-life line = never patched = blocker. Supported line behind its latest security patch =
     rebuild on the patch before or with this deploy.
   - Stay on your line (LTS to next LTS patch, same database major). A new major is its own task
     with full regression.
2. **Base images are pinned to the full patch version** in every Dockerfile stage, compose file and
   CI job (`node:<major.minor.patch>-alpine`, never `latest` or a bare major). Read the tag from the
   registry; never invent one. Pinned is not the same as patched: rule 1 still applies.
3. **Advisories come from the vendor's own page, opened on the day of the gate.** Write page and
   date in the report. Starting points: nodejs.org/en/blog/vulnerability,
   nginx.org/en/security_advisories.html, postgresql.org/support/security, the framework's blog and
   its GitHub Security Advisories.
   - A search summary, a scanner with 0 findings, your memory or last week's report is a hint, not
     the answer. Scanners lag behind vendor releases.
   - Compare with the version inside the built image. Check whether the code uses the affected
     feature: "condition not met" lowers urgency, it does not close the item.
4. **Dependencies install only from a frozen lockfile** (`npm ci`,
   `pnpm install --frozen-lockfile`, or the equivalent) in Docker and CI, and the Dockerfile copies
   that lockfile.
   - On a dependency change, explain the lockfile diff: no unrelated bumps, every NEW package listed.
   - Audit at every severity, dev tooling included. List package, advisory, the direct dependency
     that pulls it in, and the fixing version.
   - Delay brand-new versions where the package manager supports it. A security fix younger than
     that delay needs the owner's yes: waiting and upgrading both carry risk, so state both.
5. **The edge denies what the app should never parse**, in one rule that covers every server block
   (prove it with `nginx -T`). The proxy is never the only guard: validation and authorization live
   in the backend.
6. **Secrets stay in gitignored files or the secret store.** Never in docs, logs, commits, task
   briefs or reports.
   - List tracked env files by name with `git ls-files`; report key names only, never values.
   - Read the CI file too: a deploy job that copies env files from the repo makes git the secret store.
   - A secret that reached git, a log or a compromised machine must be rotated. Deleting it is not enough.
7. **Backup and rollback are proven before prod is touched.**
   - Back up the database AND uploaded files with checksums; keep the previous image under a tag;
     keep a dated copy of changed config.
   - If you cannot say how to go back in one command, you are not ready. An image swap does not undo
     a migration that removed or changed data.
   - `reload` applies config only. A patched proxy image needs the container recreated.
8. **Local, then UAT/staging, then prod. Never skipped.** UAT passes on real evidence (requests,
   screens, logs), not on "exit 0". Cover each flow the change can touch: login/session, money,
   third-party callbacks, uploads, background jobs, admin.
   - After a rebuild, send a real request through the proxy. Containers can all be `healthy` while
     the proxy still points at an old address and answers 502.
9. **Watch prod for at least 15 minutes after the change.** Take a baseline first (error rate,
   callback count) and write the rollback trigger before applying.
10. **Never fire an exploit or PoC at a real system**, yours or anyone's. Verify a mitigation with a
    harmless, non-state-changing request.

## B. Public edge, read-only checks on every public host

- Old TLS refused: `curl -s -o /dev/null -w '%{http_code}\n' --tlsv1.1 --tls-max 1.1 https://<host>/`.
  An HTTP status means the old handshake worked, which is a finding.
- `curl -sI https://<host>/`: HSTS present, a Content-Security-Policy that does more than
  `frame-ancestors`, no `x-powered-by`. A script policy needs every page re-tested.
- Domains that send mail have SPF and DMARC records.
- Database, cache and admin ports are not reachable from outside.
- `takkub webscan https://<host>... [--source <dir>]` (hosts and code you own only; every tool
  runs from a pinned Docker image): Nikto, Nuclei and testssl.sh check the public edge (leftover
  files, known CVEs, misconfiguration, TLS); OWASP ZAP crawls every page it can reach, and with
  `--auth-header Cookie` (value in `TAKKUB_WEBSCAN_AUTH`) it crawls as a logged-in user;
  `--source` adds Semgrep, OSV-Scanner and Gitleaks on the code. The default `safe` profile
  only looks and crawls, so it fits prod; `--profile full` attacks forms and parameters and is
  for local and UAT (rule 10). A scan can trip a WAF or rate limit, so tell the owner first. The
  report lists every tool that failed or stopped early: a missing tool is missing coverage, not
  a pass. Each result is a hint to confirm, 0 results proves nothing (section D), and business
  logic and cross-user access still need a source review (`security-audit`).

## C. Starting a new system

- Runtime on a current LTS, pinned image, non-root container user, only needed ports published.
- Frozen lockfile, restricted install scripts, dependency audit in CI. CI really runs the tests and
  fails on critical findings; no leftover `continue-on-error`.
- TLS, body-size limits, rate limits on login and public endpoints, security headers set once.
- Authentication, authorization and input validation in the backend for every endpoint. User and
  tenant identity come from the server side, never from an id the client sent.
- Development-only login shortcuts need an allowlisted environment AND an explicit flag, refuse to
  boot anywhere else, and answer 404 on the production configuration.
- Automatic backups from day one, with a restore drill that was actually run.
- A named person repeats the runtime and advisory check every month and records the date.

## D. Reading news or an outside scan report

- Confirm each claim against the vendor's page or your own read-only probe before calling it true.
- Say which findings are dashboard clicks for the owner and which are code changes.
- Say what the scan did not cover (API authorization, pages behind login, server code).

## E. Report

Per item: what was run, what was seen, verdict (**ไม่โดน / โดน / ยังยืนยันไม่ได้**, or not affected /
affected / not confirmed) and why. Then what was NOT checked, how to roll back, and primary sources
with dates. Say which "prod" you mean: a production compose file tested locally is not the
production server. Never write "ปลอดภัยแล้ว" or "no vulnerabilities"; state what was checked and
what remains.
