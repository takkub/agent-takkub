"use strict";

/*
 * Takkub Remote — vanilla JS SPA, no build step, no external requests.
 * Data-minimization contract (design doc §7.3): only ever render (1) the
 * Lead's own conversation/report text and (2) on Pulse, role name + provider
 * + runtime per project. Any other field the API might accidentally include (task
 * detail, pane id, transcript, state) is never read into the DOM.
 */
(function () {
  var LS_TOKEN = "takkub_remote_token";
  var LS_BASE = "takkub_remote_base";
  var LS_SESSION = "takkub_remote_session";

  var state = {
    token: localStorage.getItem(LS_TOKEN) || "",
    // URL-only access: server said the plain link authenticates (no token
    // ever issued). Learned from /api/bootstrap, never persisted.
    urlOnly: false,
    base: localStorage.getItem(LS_BASE) || "",
    session: localStorage.getItem(LS_SESSION) || "",
    mode: "view",
    view: "lead",
    pulseTimer: null,
    lastToast: 0,
    activeProject: "",
    selectedProject: "",
    provider: "claude",
    providersByProject: {},
    leadByProject: {},
    leadWorking: false,
    openTabs: [],
    opening: null,
    closing: null,
    resumePending: false,
    resumeProject: "",
    backgroundedAt: 0,
    usageTab: "remaining",
  };

  // Keep several project-scoped SSE subscriptions alive at once. The server
  // caps total SSE clients, so one phone intentionally leaves headroom for a
  // second device while still covering the common 2-4 open-project workflow.
  var MAX_PROJECT_STREAMS = 4;
  var MAX_IMAGE_BYTES = 8 * 1024 * 1024;

  function visibleProject() {
    return state.selectedProject || state.activeProject || "";
  }

  function projectLeadState(project) {
    if (!project) return null;
    if (!state.leadByProject[project]) {
      state.leadByProject[project] = {
        messages: [],
        historyLoaded: false,
        historyLoading: null,
        historyGeneration: 0,
        es: null,
        esRetries: 0,
        esTimer: null,
        ticketPending: false,
        transportGeneration: 0,
        connected: false,
        working: false,
        workingConfirmed: false,
        optimisticWorkingTimer: null,
        workingCategory: null,
        picker: null,
        lastLeadAt: 0,
        emptyReason: null,
        currentProvider: null,
        currentAccount: null,
      };
    }
    return state.leadByProject[project];
  }

  function clearOptimisticWorkingTimer(lead) {
    if (lead && lead.optimisticWorkingTimer) {
      clearTimeout(lead.optimisticWorkingTimer);
      lead.optimisticWorkingTimer = null;
    }
  }

  function setProjectWorking(project, working, category, confirmed) {
    var lead = projectLeadState(project);
    if (!lead) return;
    if (!working || confirmed) clearOptimisticWorkingTimer(lead);
    lead.working = !!working;
    lead.workingConfirmed = !!working && !!confirmed;
    lead.workingCategory = working ? (category || null) : null;
    if (project === visibleProject()) {
      state.leadWorking = lead.working;
      if (lead.working) showThinking(lead.workingCategory);
      else hideThinking();
    }
  }

  function beginOptimisticWorking(project) {
    var lead = projectLeadState(project);
    if (!lead) return;
    setProjectWorking(project, true, null, false);
    lead.optimisticWorkingTimer = setTimeout(function () {
      lead.optimisticWorkingTimer = null;
      // Nothing confirmed the turn ended (no working/idle SSE edge, no reply
      // text) within the blind window — this is the last-resort terminal
      // state for a provider whose mirror *should* work but silently didn't
      // (session_uuid drift, etc). Leave a trace instead of just letting the
      // spinner vanish with no explanation (2026-08-13 remote-mirror fix) —
      // the provider-known-unsupported case is handled earlier and faster,
      // in sendLeadMessage's `mirror_supported` check below.
      if (!lead.workingConfirmed) {
        setProjectWorking(project, false, null, false);
        if (typeof loadHistory === "function") {
          loadHistory(project, true, false).catch(function () {});
        }
        appendProjectMessage(project, "sys", "ยังไม่เห็นคำตอบใน 30 วิ — เช็คที่เดสก์ท็อปว่า Lead ตอบหรือยัง");
      }
    }, 30000);
  }

  var VIEW_LABELS = { projects: "Projects", pulse: "Pulse", usage: "Usage" };

  // Self-contained brand marks keep the PWA's no-external-requests promise.
  // `codex` is accepted as the internal engine alias; the UI's public provider
  // name is OpenAI. Unknown/missing values deliberately fall back to Claude so the
  // frontend remains compatible with pre-multi-provider cockpit versions.
  var PROVIDERS = {
    claude: { name: "Claude", logo: "🧠", color: "#d97757" },
    openai: { name: "OpenAI", logo: "🤖", color: "#10a37f" },
    gemini: { name: "Gemini", logo: "✨", color: "#4285f4" },
    opencode: { name: "OpenCode", logo: "⌘", color: "#8b5cf6" },
    cursor: { name: "Cursor", logo: "◈", color: "#22c55e" },
  };

  function normalizeProvider(value) {
    var name = typeof value === "string" ? value.trim().toLowerCase() : "";
    if (name === "codex") name = "openai";
    return PROVIDERS[name] ? name : "claude";
  }

  function providerMeta(value) {
    return PROVIDERS[normalizeProvider(value)];
  }

  function providerIdentity(value) {
    var meta = providerMeta(value);
    return meta.logo + " " + meta.name;
  }

  function updateProviderUI() {
    var meta = providerMeta(state.provider);
    document.documentElement.style.setProperty("--lead", meta.color);
    var icon = $("nav-lead-icon");
    var textEl = $("nav-lead-text");
    var navButton = icon && icon.closest("button");
    if (icon) icon.textContent = meta.logo;
    if (textEl) textEl.textContent = meta.name;
    if (navButton) navButton.setAttribute("aria-label", meta.name);
    updateHeaderTitle();
    updateControlNote();
  }

  function setProvider(value, project) {
    var fallback = (project && state.providersByProject[project]) || "claude";
    var provider = normalizeProvider(value || fallback);
    var oldProvider = project ? state.providersByProject[project] : null;
    if (project) state.providersByProject[project] = provider;
    if (project && oldProvider && oldProvider !== provider) {
      var lead = projectLeadState(project);
      if (lead) {
        lead.messages = [];
        lead.historyLoaded = false;
        lead.historyGeneration += 1;
        lead.currentProvider = provider;
        lead.emptyReason = null;
        if (typeof connectProjectStream === "function") connectProjectStream(project);
        if (typeof loadHistory === "function") loadHistory(project, true, true);
      }
    }
    var visible = visibleProject();
    if (project && visible && project !== visible) return;
    if (state.provider === provider) return;
    state.provider = provider;
    updateProviderUI();
  }

  var VIEW_SUBTITLES = {
    projects: "เฉพาะที่ import ไว้",
    lead: "", // dynamic based on activeProject
    pulse: "pane ที่เปิดอยู่ตอนนี้",
    usage: "โควต้าคงเหลือ / ภาพรวมการใช้งาน"
  };

  function updateHeaderTitle() {
    var label = state.view === "lead"
      ? providerIdentity(state.provider)
      : (VIEW_LABELS[state.view] || "Takkub Remote");
    $("header-title").textContent = label;
    
    var sub = VIEW_SUBTITLES[state.view] || "";
    if (state.view === "lead" && (state.selectedProject || state.activeProject)) {
      sub = state.selectedProject || state.activeProject;
    }
    $("header-subtitle").textContent = sub;
  }

  var $ = function (id) { return document.getElementById(id); };
  var appEl = $("app");

  // ---------------------------------------------------------------
  // Base URL + token bootstrap
  // ---------------------------------------------------------------

  function dirOf(pathname) {
    var i = pathname.lastIndexOf("/");
    return i >= 0 ? pathname.slice(0, i + 1) : "/";
  }

  function parsePairingUrl(raw) {
    try {
      var u = new URL(raw);
      var hash = u.hash || "";
      var m = /(?:^|[#&])token=([^&]+)/.exec(hash);
      if (!m) return null;
      var token = decodeURIComponent(m[1]);
      var base = u.origin + dirOf(u.pathname);
      return { token: token, base: base };
    } catch (e) {
      return null;
    }
  }

  function bootstrapFromLocation() {
    // Loaded via a fresh pairing link: https://host/<secret>/#token=...
    if (location.hash && /token=/.test(location.hash)) {
      var parsed = parsePairingUrl(location.href);
      if (parsed) {
        state.token = parsed.token;
        state.base = parsed.base;
        localStorage.setItem(LS_TOKEN, state.token);
        localStorage.setItem(LS_BASE, state.base);
        // strip the fragment so the token never lingers in browser history
        history.replaceState(null, "", location.pathname + location.search);
        return;
      }
    }
    // The page is being served from under a secret path right now — that
    // path is authoritative. A stored base from an older pairing (secret
    // rotated since, or a URL-only link opened on a phone that once paired
    // with #token=) would silently 404 every call and land on the pairing
    // screen even though the link the user opened is perfectly valid.
    var here = location.origin + dirOf(location.pathname);
    if (!state.base || (!state.token && state.base !== here) ||
        (state.base.indexOf(location.origin) === 0 && state.base !== here && dirOf(location.pathname) !== "/")) {
      state.base = here;
      try { localStorage.setItem(LS_BASE, state.base); } catch (e) {}
    }
    // hardReload() appends ?_r=<ts> purely as a cache-buster — drop it so the
    // address bar / next SW shell cache key stay canonical.
    if (/[?&]_r=/.test(location.search)) {
      try { history.replaceState(null, "", location.pathname + location.hash); } catch (e) {}
    }
  }

  bootstrapFromLocation();

  // ---------------------------------------------------------------
  // API helper
  // ---------------------------------------------------------------

  function apiUrl(path) {
    var base = state.base || "./";
    if (base.charAt(base.length - 1) !== "/") base += "/";
    return base + path.replace(/^\/+/, "");
  }

  function apiFetch(path, opts) {
    opts = opts || {};
    var headers = Object.assign({}, opts.headers || {});
    var hadToken = !!state.token || !!state.urlOnly;
    if (state.token) headers["Authorization"] = "Bearer " + state.token;
    if (state.session) headers["X-Session"] = state.session;
    return fetch(apiUrl(path), Object.assign({}, opts, { headers: headers }))
      .then(function (res) {
        // #252: a tunnel/edge failure (Cloudflare down, cockpit's
        // remote toggled off) never reaches the cockpit itself — it's
        // intercepted upstream and answers with its own error page (5xx,
        // text/plain or text/html body), never one of our own JSON
        // responses. But the cockpit CAN answer 5xx itself: if the Qt main
        // thread doesn't reply within the bridge timeout, http_server.py's
        // `_respond_marshaled` (remote/http_server.py:602-611) sends its own
        // 504 `{"ok": false, "msg": "orchestrator did not respond"}` as
        // `application/json` — that's "reached cockpit, it's slow/stuck",
        // not "can't reach cockpit". Only a 5xx WITHOUT our JSON
        // content-type is an edge/tunnel failure worth flipping Offline for.
        if (res.status >= 500) {
          var ct = res.headers.get("Content-Type") || "";
          if (ct.indexOf("application/json") !== -1) {
            // This IS proof the cockpit was reached, so clear any stale
            // Offline state before throwing — else a prior edge outage
            // leaves the chip stuck Offline even once cockpit answers again.
            setOffline(false);
            throw new Error("cockpit_unresponsive");
          }
          offlineDetail = res.status + " " + path.replace(/^\/+/, "").split("?")[0] + " (" + (ct || "no content-type").split(";")[0] + ")";
          setOffline(true);
          throw new Error("cockpit_unreachable");
        }
        setOffline(false);
        // Server is a zero-surface design: every auth failure (bad secret
        // path, bad/expired token) answers with a bare 404 — never a 401.
        // A 404 on an /api/ call while we believe we hold a token means the
        // token is no longer valid (server restarted, rotated, revoked).
        // Exception (#445): a route that legitimately answers 404 for a
        // *resource* miss (`/api/image` — path outside a project root, file
        // gone, pasted screenshot living in the CLI's own cache) must opt
        // out via `allow404`, or one stale <img> in another project's
        // history logs the whole phone out.
        if (
          res.status === 404 && hadToken && !opts.allow404 &&
          /^api\//.test(path.replace(/^\/+/, ""))
        ) {
          forgetToken(path);
          throw new Error("unauthorized");
        }
        // Third auth factor (addendum): a cockpit-set password gates every
        // authenticated route until verified — never encoded in the pairing
        // URL/QR, so a leaked link alone can't get in. `res.clone()` so the
        // caller can still read the original body when this isn't the gate.
        if (res.status === 403) {
          return res
            .clone()
            .json()
            .then(function (data) {
              if (data && data.msg === "password_required") {
                showPasswordPrompt();
                throw new Error("password_required");
              }
              return res;
            })
            .catch(function (err) {
              if (err instanceof Error && err.message === "password_required") throw err;
              return res;
            });
        }
        return res;
      })
      .catch(function (err) {
        if (err instanceof TypeError) {
          offlineDetail = path.replace(/^\/+/, "").split("?")[0] + ": " + (err && err.message ? err.message : "TypeError");
          setOffline(true);
        }
        throw err;
      });
  }

  function forgetToken(path) {
    state.token = "";
    state.session = "";
    localStorage.removeItem(LS_TOKEN);
    localStorage.removeItem(LS_SESSION);
    // #445 follow-up: name the route that 404'd so a screenshot of this
    // screen is enough to diagnose which call the cockpit rejected
    // (pairs with the `remote_reject` breadcrumb in events.log). Route
    // only — the query string may carry a project name or a ticket.
    var route = typeof path === "string" ? path.replace(/^\/+/, "").split("?")[0] : "";
    showPairing(
      "session หมดอายุ หรือ token ไม่ถูกต้อง — สแกน QR ใหม่" +
      (route ? " (404: " + route + ")" : "")
    );
  }

  // ---------------------------------------------------------------
  // Offline banner
  // ---------------------------------------------------------------

  var offlineBanner = $("offline-banner");
  var statusConn = $("status-conn");
  var statusConnText = $("status-conn-text");
  var isOffline = false;
  // Diagnostics (2026-08-30): the banner names the request that flipped us
  // Offline (route + status/error) so a screenshot says *what* failed, not
  // just that something did. Tapping the banner retries immediately.
  var offlineDetail = "";
  function setOffline(v) {
    if (!v) offlineDetail = "";
    if (v === isOffline) {
      if (v) renderOfflineBanner();
      return;
    }
    isOffline = v;
    renderOfflineBanner();
    offlineBanner.classList.toggle("show", v);
    statusConn.classList.toggle("offline", v);
    statusConnText.textContent = v ? "Offline" : "Online";
  }
  function renderOfflineBanner() {
    offlineBanner.textContent =
      "cockpit ออฟไลน์ — กำลังลองเชื่อมต่อใหม่ (แตะเพื่อลองเลย)" +
      (offlineDetail ? " · " + offlineDetail : "");
  }
  offlineBanner.addEventListener("click", function () {
    apiFetch("api/bootstrap").then(function () { fetchPulse(); }).catch(function () {});
  });

  // #252: distinguishes "can't reach cockpit at all" (tunnel down / edge
  // error / real network failure) from an ordinary app-level error (bad
  // input, 400/409, etc). Callers use this to show the right message —
  // telling the user to go check the desktop, not just "retry".
  var CONN_ERROR_MSG = "เชื่อมต่อ cockpit ไม่ได้ (tunnel ล่ม หรือ cockpit ปิด remote อยู่)";
  function isConnError(err) {
    return err instanceof TypeError || (err instanceof Error && err.message === "cockpit_unreachable");
  }

  // #252: the other half of the split above — cockpit was reached but its
  // Qt main thread didn't answer in time (bridge timeout, 504 from our own
  // JSON). Distinct from CONN_ERROR_MSG: the chip stays Online, this just
  // tells the user the request itself didn't get an answer.
  var BRIDGE_TIMEOUT_MSG = "cockpit ตอบช้าหรือไม่ตอบสนอง ลองใหม่อีกครั้ง";
  function isBridgeTimeoutError(err) {
    return err instanceof Error && err.message === "cockpit_unresponsive";
  }

  // Shared "which error message to show" logic — conn/bridge errors always
  // win over the caller's generic fallback, regardless of what failed.
  function errMsg(err, fallback) {
    if (isConnError(err)) return CONN_ERROR_MSG;
    if (isBridgeTimeoutError(err)) return BRIDGE_TIMEOUT_MSG;
    return fallback;
  }

  // ---------------------------------------------------------------
  // Toast
  // ---------------------------------------------------------------

  function toast(msg) {
    var el = $("toast");
    el.textContent = msg;
    el.classList.add("show");
    var mine = ++state.lastToast;
    setTimeout(function () {
      if (mine === state.lastToast) el.classList.remove("show");
    }, 2600);
  }

  // ---------------------------------------------------------------
  // View switching
  // ---------------------------------------------------------------

  function showPairing(errorMsg) {
    appEl.classList.remove("gate-mode");
    appEl.classList.add("pairing-mode");
    document.querySelectorAll(".view").forEach(function (v) { v.classList.remove("active"); });
    $("view-pairing").classList.add("active");
    $("pairing-error").textContent = errorMsg || "";
    stopLeadStream();
    stopPulsePolling();
    stopUsagePolling();
  }

  // Third auth factor (addendum): shown whenever the server answers an
  // authenticated call with 403 password_required. Never reachable via the
  // pairing URL/QR alone — the password is asked for here, not embedded
  // anywhere in the link.
  function showPasswordPrompt(errorMsg) {
    appEl.classList.remove("pairing-mode");
    appEl.classList.add("gate-mode");
    document.querySelectorAll(".view").forEach(function (v) { v.classList.remove("active"); });
    $("view-password").classList.add("active");
    $("password-error").textContent = errorMsg || "";
    stopLeadStream();
    stopPulsePolling();
    stopUsagePolling();
  }

  function showApp() {
    appEl.classList.remove("pairing-mode", "gate-mode");
    switchView(state.view);
  }

  function switchView(name) {
    state.view = name;
    document.querySelectorAll(".view").forEach(function (v) { v.classList.remove("active"); });
    var el = $("view-" + name);
    if (el) el.classList.add("active");
    document.querySelectorAll("#bottom-nav button").forEach(function (b) {
      b.classList.toggle("active", b.dataset.view === name);
    });
    updateHeaderTitle();
    if (name === "projects") loadProjects();
    if (name === "lead") {
      renderSelectedProject(true);
      startLeadStream();
    }
    if (name === "pulse") startPulsePolling();
    else stopPulsePolling();
    if (name === "usage") switchUsageTab(state.usageTab || "remaining");
    else stopUsagePolling();
    updateLeadActionVisibility();
  }

  document.querySelectorAll("#bottom-nav button").forEach(function (btn) {
    btn.addEventListener("click", function () { switchView(btn.dataset.view); });
  });

  // ---------------------------------------------------------------
  // Pairing screen
  // ---------------------------------------------------------------

  // "ล้างแคช & เข้าใหม่": drop the SW shell cache + registration AND the
  // login state (token/session, plus a stale base), then reload. The URL
  // itself is left untouched (only the _r= cache-buster is appended) — a
  // QR-paired link still carries #token= and re-authenticates on its own,
  // but a URL-only cockpit has nothing left to auto-login with and lands
  // back on the password prompt, which is the whole point of this button.
  function hardReload() {
    try { localStorage.removeItem(LS_TOKEN); } catch (e) {}
    try { localStorage.removeItem(LS_SESSION); } catch (e) {}
    try {
      var here = location.origin + dirOf(location.pathname);
      if (localStorage.getItem(LS_BASE) !== here) localStorage.removeItem(LS_BASE);
    } catch (e) {}
    try { sessionStorage.clear(); } catch (e) {}
    state.token = "";
    state.session = "";
    var steps = [];
    try {
      if (window.caches && caches.keys) {
        steps.push(caches.keys().then(function (keys) {
          return Promise.all(keys.map(function (k) { return caches.delete(k); }));
        }));
      }
    } catch (e) { /* storage blocked — still reload */ }
    try {
      if ("serviceWorker" in navigator) {
        steps.push(navigator.serviceWorker.getRegistrations().then(function (regs) {
          return Promise.all(regs.map(function (r) { return r.unregister(); }));
        }));
      }
    } catch (e) { /* ignore */ }
    Promise.all(steps).catch(function () {}).then(function () {
      var u = new URL(location.href);
      u.searchParams.set("_r", String(Date.now()));
      location.replace(u.toString());
    });
  }
  (function () {
    var el = $("pairing-hard-reload");
    if (!el) return;
    el.addEventListener("click", function () {
      el.disabled = true;
      el.textContent = "กำลังล้าง…";
      hardReload();
    });
  })();

  $("pairing-connect").addEventListener("click", function () {
    var raw = $("pairing-url").value.trim();
    if (!raw) {
      $("pairing-error").textContent = "วางลิงก์จับคู่ก่อน";
      return;
    }
    var parsed = parsePairingUrl(raw);
    if (!parsed) {
      // Plain link (URL-only cockpit): keep the base, no token — init()
      // asks /api/bootstrap and lands on the password prompt if it's real.
      var plain = null;
      try {
        var u = new URL(raw);
        plain = u.origin + dirOf(u.pathname);
      } catch (e) { plain = null; }
      if (!plain) {
        $("pairing-error").textContent = "ลิงก์ไม่ถูกต้อง";
        return;
      }
      state.token = "";
      state.base = plain;
      localStorage.removeItem(LS_TOKEN);
      localStorage.setItem(LS_BASE, state.base);
      $("pairing-error").textContent = "";
      init();
      return;
    }
    state.token = parsed.token;
    state.base = parsed.base;
    localStorage.setItem(LS_TOKEN, state.token);
    localStorage.setItem(LS_BASE, state.base);
    $("pairing-error").textContent = "";
    init();
  });

  // ---------------------------------------------------------------
  // Password gate (third auth factor — never sent via URL/QR)
  // ---------------------------------------------------------------

  $("password-form").addEventListener("submit", function (evt) {
    evt.preventDefault();
    var input = $("password-input");
    var password = input.value;
    if (!password) return;
    apiFetch("api/verify-password", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: password }),
    })
      .then(function (r) {
        input.value = "";
        if (r.ok) {
          return r.json().then(function (data) {
            if (data && data.ok && typeof data.session === "string" && data.session) {
              state.session = data.session;
              localStorage.setItem(LS_SESSION, state.session);
            }
            // Clear any pre-auth retry state (e.g. an esTimer backoff from a
            // 403'd sse-ticket request before we had a session) so the
            // fresh startLeadStream() triggered by showApp() below isn't
            // guarded out — see historyLoaded decoupling in startLeadStream.
            stopLeadStream();
            enterAuthenticatedApp();
          });
        } else {
          $("password-error").textContent = "รหัสผ่านไม่ถูกต้อง";
        }
      })
      .catch(function (err) {
        $("password-error").textContent = errMsg(err, "เชื่อมต่อไม่ได้ ลองใหม่อีกครั้ง");
      });
  });

  // ---------------------------------------------------------------
  // Projects
  // ---------------------------------------------------------------

  // Fetches /api/projects once: feeds both the projects list and the
  // view/control mode (P1 has no dedicated mode endpoint — the same
  // response carries `mode`, so this is the single source of truth).
  function fetchProjectsAndMode() {
    return apiFetch("api/projects")
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (data && (data.mode === "view" || data.mode === "control")) {
          state.mode = data.mode;
          updateControlNote();
        }
        state.openTabs = Array.isArray(data && data.open_tabs) ? data.open_tabs : [];
        var items = Array.isArray(data && data.projects) ? data.projects : [];
        for (var i = 0; i < items.length; i++) {
          var item = items[i];
          var name = typeof item === "string" ? item : (item && item.name) || "";
          var active = typeof item === "object" && !!item.active;
          if (active && name) {
            state.activeProject = name;
            if (!state.selectedProject) state.selectedProject = name;
            updateHeaderTitle();
            break;
          }
        }
        syncProjectStreams();
        return items;
      });
  }

  function loadProjects() {
    var list = $("projects-list");
    list.innerHTML = '<div class="empty-state">กำลังโหลด…</div>';
    fetchProjectsAndMode()
      .then(renderProjects)
      .catch(function (err) {
        var msg = errMsg(err, "โหลด projects ไม่สำเร็จ<br>ลองใหม่อีกครั้ง");
        list.innerHTML = '<div class="empty-state">' + msg + "</div>";
      });
  }

  // Open-tab projects are tappable — switch selectedProject + jump to Lead.
  // Imported-but-not-open projects are tappable too in control mode (taps
  // POST /api/open to spawn the Lead pane); read-only in view mode.
  function createProjectRow(proj) {
    var name = proj.name;
    var active = proj.active;
    var open = proj.open;
    var selected = proj.selected;
    var canOpen = !open && state.mode === "control";
    var row = document.createElement("div");
    row.className = "project-row" +
      (active ? " active" : "") +
      (selected ? " selected" : "") +
      (open || canOpen ? " tappable" : " readonly");

    var iconBox = document.createElement("span");
    iconBox.className = "icon-box";
    iconBox.textContent = active ? "📂" : "📁";
    row.appendChild(iconBox);

    var nameCol = document.createElement("div");
    nameCol.className = "name-col";

    var nameSpan = document.createElement("span");
    nameSpan.className = "name";
    nameSpan.textContent = name;
    nameCol.appendChild(nameSpan);

    if (proj.path) {
      var pathSpan = document.createElement("span");
      pathSpan.className = "hint";
      pathSpan.textContent = proj.path;
      nameCol.appendChild(pathSpan);
    }
    row.appendChild(nameCol);

    if (active) {
      var check = document.createElement("span");
      check.className = "ck";
      check.textContent = "✓";
      row.appendChild(check);
    }

    if (open) {
      row.addEventListener("click", function () { selectProject(name); });
      if (state.mode === "control") {
        var closeBtn = document.createElement("button");
        closeBtn.type = "button";
        closeBtn.className = "close-btn";
        closeBtn.textContent = "✕";
        closeBtn.setAttribute("aria-label", "ปิด " + name);
        closeBtn.addEventListener("click", function (ev) {
          ev.stopPropagation();
          closeProject(name, row);
        });
        row.appendChild(closeBtn);
      }
    } else if (canOpen) {
      row.addEventListener("click", function () { openProject(name, row); });
    }

    return row;
  }

  // Opens an imported-but-not-yet-open project: spawns the Lead pane on the
  // desktop cockpit (~2-5s), then jumps the mobile view to the Lead console.
  function openProject(name, row) {
    if (state.opening) return; // debounce — one open in flight at a time
    state.opening = name;
    row.classList.add("opening");
    var iconBox = row.querySelector(".icon-box");
    var spinner = null;
    if (iconBox) {
      spinner = document.createElement("span");
      spinner.className = "spin-icon";
      iconBox.innerHTML = "";
      iconBox.appendChild(spinner);
    }
    var nameSpan = row.querySelector(".name");
    var origName = nameSpan ? nameSpan.textContent : name;
    if (nameSpan) nameSpan.textContent = origName + " · กำลังเปิด…";

    apiFetch("api/open", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project: name }),
    })
      .then(function (r) {
        return r.json().then(function (data) { return { status: r.status, data: data }; });
      })
      .then(function (res) {
        if (res.status === 200 && res.data && res.data.ok) {
          if (state.openTabs.indexOf(name) === -1) state.openTabs.push(name);
          fetchProjectsAndMode().catch(function () {}); // background refresh, best-effort
          selectProject(name);
          return;
        }
        var msg = "เปิดไม่สำเร็จ";
        if (res.status === 400) msg = "ไม่พบ project";
        else if (res.status === 403 && res.data && res.data.msg === "view mode: control is disabled") msg = "อยู่โหมด view เปิดไม่ได้";
        else if (res.status === 409) msg = "เปิดไม่ได้ (โฟลเดอร์หาย)";
        toast(msg);
      })
      .catch(function (err) {
        // password_required / unauthorized are already surfaced by apiFetch
        // (password prompt / pairing screen) — nothing more to toast.
        if (err instanceof Error && (err.message === "password_required" || err.message === "unauthorized")) return;
        toast(errMsg(err, "เปิดไม่สำเร็จ ลองใหม่"));
      })
      .then(function () {
        state.opening = null;
        row.classList.remove("opening");
        if (iconBox) iconBox.textContent = iconFor(name);
        if (nameSpan) nameSpan.textContent = origName;
      });
  }

  // Closes an open project tab on the desktop cockpit — terminates Lead +
  // every teammate pane for it. Confirms on the phone first (the desktop
  // dialog is skipped server-side for remote-originated closes; see
  // MainWindow._close_project_tab(confirm=False)).
  function closeProject(name, row) {
    if (state.closing) return; // debounce — one close in flight at a time
    if (!window.confirm("ปิด '" + name + "'? Lead และทุก teammate pane ของ project นี้จะถูกปิด")) return;
    state.closing = name;
    row.classList.add("closing");

    apiFetch("api/close", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project: name }),
    })
      .then(function (r) {
        return r.json().then(function (data) { return { status: r.status, data: data }; });
      })
      .then(function (res) {
        if (res.status === 200 && res.data && res.data.ok) {
          state.openTabs = (state.openTabs || []).filter(function (n) { return n !== name; });
          stopLeadStream(name, true);
          if (state.selectedProject === name) state.selectedProject = null;
          fetchProjectsAndMode().then(renderProjects).catch(function () {});
          loadProjects();
          return;
        }
        var msg = "ปิดไม่สำเร็จ";
        if (res.status === 400) msg = "ไม่พบ project";
        else if (res.status === 403 && res.data && res.data.msg === "view mode: control is disabled") msg = "อยู่โหมด view ปิดไม่ได้";
        else if (res.status === 409) msg = "ปิดไม่สำเร็จ ลองใหม่อีกครั้ง";
        toast(msg);
      })
      .catch(function (err) {
        if (err instanceof Error && (err.message === "password_required" || err.message === "unauthorized")) return;
        toast(errMsg(err, "ปิดไม่สำเร็จ ลองใหม่"));
      })
      .then(function () {
        state.closing = null;
        row.classList.remove("closing");
      });
  }

  function iconFor(name) {
    return name === state.activeProject ? "📂" : "📁";
  }

  // Switch the visible conversation only. Every project keeps its own
  // history cache + SSE subscription, so this is a local render operation —
  // no stop/start and no history API round-trip when the stream is warm.
  function selectProject(name) {
    if (!name) return;
    if (name === state.selectedProject) {
      switchView("lead");
      return;
    }
    state.selectedProject = name;
    setProvider(state.providersByProject[name] || "claude", name);
    updateHeaderTitle();
    renderSelectedProject(true);
    syncProjectStreams();
    switchView("lead");
    fetchPulse();
  }

  function renderProjects(items) {
    var list = $("projects-list");
    list.innerHTML = "";
    if (!items.length) {
      list.innerHTML = '<div class="empty-state">ยังไม่มี project ที่ import ไว้</div>';
      return;
    }

    var openTabs = state.openTabs || [];
    var openItems = [];
    var importedItems = [];
    items.forEach(function (item) {
      var name = typeof item === "string" ? item : (item && item.name) || "";
      if (!name) return;
      var active = typeof item === "object" && !!item.active;
      var path = (typeof item === "object" && typeof item.path === "string") ? item.path : "";
      var isOpen = openTabs.indexOf(name) !== -1;
      var projObj = { name: name, active: active, path: path, open: isOpen, selected: name === state.selectedProject };
      if (isOpen) {
        openItems.push(projObj);
      } else {
        importedItems.push(projObj);
      }
    });

    if (openItems.length > 0) {
      var sectActive = document.createElement("div");
      sectActive.className = "sect";
      sectActive.textContent = "เปิดอยู่";
      list.appendChild(sectActive);

      openItems.forEach(function (proj) {
        list.appendChild(createProjectRow(proj));
      });
    }

    if (importedItems.length > 0) {
      var sectImported = document.createElement("div");
      sectImported.className = "sect";
      sectImported.style.marginTop = "14px";
      sectImported.textContent = "import ไว้";
      list.appendChild(sectImported);

      importedItems.forEach(function (proj) {
        list.appendChild(createProjectRow(proj));
      });
    }

    var note = document.createElement("p");
    note.className = "newnote";
    if (state.mode === "control") {
      note.textContent = importedItems.length > 0
        ? "แตะ project ที่ import ไว้เพื่อเปิด · แตะ project ที่เปิดอยู่เพื่อสลับดู Lead"
        : "แตะ project ที่เปิดอยู่เพื่อสลับดู Lead";
    } else {
      note.textContent = "อ่านอย่างเดียว · เปิด project ได้จาก cockpit บนเดสก์ท็อป หรือเปิด control mode ก่อน";
    }
    list.appendChild(note);
  }

  // ---------------------------------------------------------------
  // Lead console (SSE)
  // ---------------------------------------------------------------

  var ES_RETRY_WARNING_THRESHOLD = 5;
  // #967: how long a fresh SSE stream may stay silent before this browser
  // concludes a proxy is holding it back and switches to long-poll.
  var SSE_HELLO_TIMEOUT_MS = 6000;
  var lastMsgKind = null;

  var MONTH_ABBR = [
    "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
    "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."
  ];

  // #517: `ts` is the record's own epoch-seconds time (server-stamped, never
  // fabricated by this page) — history replay and live SSE alike must read
  // it from here, not from `new Date()` at render time. A missing/invalid
  // `ts` (a provider with no timestamp source) falls back to *now*, which is
  // still correct for a genuinely live event and the best available guess
  // for an untimestamped history entry.
  function formatTs(ts) {
    var d = typeof ts === "number" && isFinite(ts) ? new Date(ts * 1000) : new Date();
    var now = new Date();
    var hh = String(d.getHours()).padStart(2, "0");
    var mm = String(d.getMinutes()).padStart(2, "0");
    var sameDay = d.getFullYear() === now.getFullYear() &&
      d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
    if (sameDay) return hh + ":" + mm;
    return d.getDate() + " " + MONTH_ABBR[d.getMonth()] + " " + hh + ":" + mm;
  }

  // Kind of a history/resume record as the PWA stores it. "sys" only ever
  // arrives for server-synthesised pills (#424 compact marker); anything
  // else that isn't the user's own line is the Lead's.
  function historyKind(m) {
    if (!m) return "lead";
    if (m.kind === "me") return "me";
    if (m.kind === "sys") return "sys";
    return "lead";
  }

  // ── #424 inline image preview ─────────────────────────────────────────
  // A Lead reply that mentions an on-disk image path ("C:\...\shot.png",
  // /tmp/a.jpg, docs/img/x.webp — quoted or bare) gets an image card
  // appended under the message. The bytes come through the bearer-gated
  // `/api/image` (an <img src> can't carry the Authorization header, so
  // the PWA fetches and swaps in a blob: URL). Tapping a card, or any
  // data-URL `.remote-image`, opens the zoomable lightbox below.
  var IMAGE_EXT_RE = /\.(?:png|jpe?g|webp|gif)$/i;
  var IMAGE_QUOTED_RE = /["'`]([^"'`\n]{3,400}?\.(?:png|jpe?g|webp|gif))["'`]/gi;
  var IMAGE_BARE_RE = /(?:^|[\s(])((?:[A-Za-z]:[\\\/]|\.{0,2}[\\\/]|[\w.-]+[\\\/])[^\s"'`<>()\[\]]{0,400}?\.(?:png|jpe?g|webp|gif))(?=$|[\s).,;:!?\]])/gim;
  var IMAGE_MARKDOWN_RE = /!?\[[^\]\n]*\]\(<?([^\n<>]+?\.(?:png|jpe?g|webp|gif))(?:>\s*|\s+(?:"[^"\n]*"|'[^'\n]*'))?\)/gi;
  var IMAGE_FILENAME_RE = /(?:^|\s)([\w.-]+\.(?:png|jpe?g|webp|gif))(?=$|[\s).,;:!?])/gim;
  var imageBlobCache = {}; // "project|path" → objectURL (kept for the page's life)

  function extractImagePaths(text) {
    if (typeof text !== "string" || text.indexOf(".") < 0) return [];
    var found = [];
    var seen = {};
    function add(raw) {
      var pth = String(raw || "").trim();
      if (!pth || !IMAGE_EXT_RE.test(pth)) return;
      if (/^(?:data|https?|blob):/i.test(pth)) return;
      var key = pth;
      try { key = decodeURIComponent(key); } catch (_) { /* literal filename */ }
      if (seen[key]) return;
      seen[key] = true;
      found.push(pth);
    }
    var m;
    IMAGE_MARKDOWN_RE.lastIndex = 0;
    while ((m = IMAGE_MARKDOWN_RE.exec(text)) !== null) {
      var path = m[1];
      try { path = decodeURIComponent(path); } catch (_) { /* keep literal path */ }
      if (/^file:\/\//i.test(path)) {
        path = path.replace(/^file:\/\/(?:localhost)?/i, "");
        if (/^\/[A-Za-z]:\//.test(path)) path = path.slice(1);
      }
      add(path);
    }
    IMAGE_QUOTED_RE.lastIndex = 0;
    while ((m = IMAGE_QUOTED_RE.exec(text)) !== null) add(m[1]);
    IMAGE_BARE_RE.lastIndex = 0;
    while ((m = IMAGE_BARE_RE.exec(text)) !== null) add(m[1]);
    IMAGE_FILENAME_RE.lastIndex = 0;
    while ((m = IMAGE_FILENAME_RE.exec(text)) !== null) add(m[1]);
    return found;
  }

  function imageBaseName(pth) {
    var parts = pth.split("?")[0].split(/[\\\/]/);
    return parts[parts.length - 1] || pth;
  }

  function fetchImageBlob(project, pth) {
    var key = (project || "") + "|" + pth;
    if (imageBlobCache[key]) return Promise.resolve(imageBlobCache[key]);
    var q = "api/image?path=" + encodeURIComponent(pth);
    if (project) q += "&project=" + encodeURIComponent(project);
    // allow404: a missing/unservable image is a per-card miss, never proof
    // the token died (#445) — apiFetch must not forgetToken() on it.
    var request = /^https?:\/\//i.test(pth)
      ? fetch(pth, { credentials: "same-origin" })
      : apiFetch(q, { allow404: true });
    return request.then(function (res) {
      if (!res.ok) throw new Error("image_" + res.status);
      return res.blob();
    }).then(function (blob) {
      if (!blob || !blob.size) throw new Error("image_empty");
      var url = URL.createObjectURL(blob);
      imageBlobCache[key] = url;
      return url;
    });
  }

  function hydrateImages(bodyEl, rawText) {
    if (!bodyEl) return;
    var paths = extractImagePaths(rawText);
    // Published screenshots use a same-origin, share-token report URL.
    // Render those links as images too without loading arbitrary remote hosts.
    var reportRoot = new URL("./r/", location.href);
    bodyEl.querySelectorAll("a[href]").forEach(function (link) {
      try {
        var url = new URL(link.getAttribute("href"), location.href);
        if (url.origin === reportRoot.origin && url.pathname.indexOf(reportRoot.pathname) === 0 &&
            IMAGE_EXT_RE.test(url.pathname) && paths.indexOf(url.href) < 0) paths.push(url.href);
      } catch (_) { /* malformed link */ }
    });
    if (!paths.length) return;
    var project = visibleProject();
    var strip = bodyEl.querySelector(":scope > .img-strip");
    if (!strip) {
      strip = document.createElement("div");
      strip.className = "img-strip";
      bodyEl.appendChild(strip);
    }
    paths.forEach(function (pth) {
      if (strip.querySelector('[data-path="' + CSS.escape(pth) + '"]')) return;
      var card = document.createElement("figure");
      card.className = "img-card loading";
      card.setAttribute("data-path", pth);
      var img = document.createElement("img");
      img.alt = imageBaseName(pth);
      img.decoding = "async";
      var cap = document.createElement("figcaption");
      cap.textContent = imageBaseName(pth);
      card.appendChild(img);
      card.appendChild(cap);
      strip.appendChild(card);
      fetchImageBlob(project, pth).then(function (url) {
        img.onload = function () { card.classList.remove("loading"); };
        img.onerror = function () { card.remove(); if (!strip.children.length) strip.remove(); };
        img.src = url;
        card.addEventListener("click", function () { openLightbox(url, imageBaseName(pth)); });
      }).catch(function () {
        // Not an image the cockpit can serve (outside a project root, a
        // bare mention of a file that no longer exists, …) — drop the card
        // silently; the path text above it is still readable.
        card.remove();
        if (!strip.children.length) strip.remove();
      });
    });
  }

  // ── lightbox (pinch / wheel / drag / double-tap) ─────────────────────
  var lightbox = { el: null, img: null, scale: 1, tx: 0, ty: 0, drag: null, pinch: null, lastTap: 0 };

  function lightboxApply() {
    lightbox.img.style.transform =
      "translate(" + lightbox.tx + "px, " + lightbox.ty + "px) scale(" + lightbox.scale + ")";
    lightbox.el.classList.toggle("zoomed", lightbox.scale > 1.01);
  }

  function lightboxReset() {
    lightbox.scale = 1; lightbox.tx = 0; lightbox.ty = 0;
    lightboxApply();
  }

  function lightboxZoomAt(factor, cx, cy) {
    var next = Math.min(8, Math.max(1, lightbox.scale * factor));
    if (next === lightbox.scale) return;
    var rect = lightbox.img.getBoundingClientRect();
    var ox = cx - (rect.left + rect.width / 2);
    var oy = cy - (rect.top + rect.height / 2);
    var ratio = next / lightbox.scale;
    lightbox.tx -= ox * (ratio - 1);
    lightbox.ty -= oy * (ratio - 1);
    lightbox.scale = next;
    if (next <= 1.01) { lightbox.tx = 0; lightbox.ty = 0; }
    lightboxApply();
  }

  function openLightbox(src, caption) {
    var el = $("lightbox");
    if (!el) return;
    lightbox.el = el;
    lightbox.img = $("lightbox-img");
    lightbox.img.src = src;
    $("lightbox-caption").textContent = caption || "";
    lightboxReset();
    el.classList.add("open");
    document.body.classList.add("lightbox-open");
  }

  function closeLightbox() {
    if (!lightbox.el) return;
    lightbox.el.classList.remove("open");
    document.body.classList.remove("lightbox-open");
    lightbox.drag = null; lightbox.pinch = null;
  }

  function wireLightbox() {
    var el = $("lightbox");
    if (!el) return;
    var img = $("lightbox-img");
    var stage = $("lightbox-stage");
    $("lightbox-close").addEventListener("click", closeLightbox);
    $("lightbox-fit").addEventListener("click", function (e) { e.stopPropagation(); lightboxReset(); });
    stage.addEventListener("click", function (e) {
      if (e.target === stage) closeLightbox();
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && el.classList.contains("open")) closeLightbox();
    });
    stage.addEventListener("wheel", function (e) {
      if (!el.classList.contains("open")) return;
      e.preventDefault();
      lightboxZoomAt(e.deltaY < 0 ? 1.15 : 1 / 1.15, e.clientX, e.clientY);
    }, { passive: false });
    img.addEventListener("dblclick", function (e) {
      e.preventDefault();
      if (lightbox.scale > 1.01) lightboxReset(); else lightboxZoomAt(2.5, e.clientX, e.clientY);
    });
    img.addEventListener("pointerdown", function (e) {
      if (e.pointerType === "touch") return; // touch handled below (pinch-aware)
      e.preventDefault();
      lightbox.drag = { x: e.clientX, y: e.clientY, tx: lightbox.tx, ty: lightbox.ty };
      img.setPointerCapture(e.pointerId);
    });
    img.addEventListener("pointermove", function (e) {
      if (!lightbox.drag || e.pointerType === "touch") return;
      lightbox.tx = lightbox.drag.tx + (e.clientX - lightbox.drag.x);
      lightbox.ty = lightbox.drag.ty + (e.clientY - lightbox.drag.y);
      lightboxApply();
    });
    img.addEventListener("pointerup", function () { lightbox.drag = null; });
    img.addEventListener("pointercancel", function () { lightbox.drag = null; });
    img.addEventListener("dragstart", function (e) { e.preventDefault(); });

    function dist(t) { var dx = t[0].clientX - t[1].clientX, dy = t[0].clientY - t[1].clientY; return Math.sqrt(dx * dx + dy * dy); }
    function mid(t) { return { x: (t[0].clientX + t[1].clientX) / 2, y: (t[0].clientY + t[1].clientY) / 2 }; }
    stage.addEventListener("touchstart", function (e) {
      if (e.touches.length === 2) {
        e.preventDefault();
        lightbox.drag = null;
        lightbox.pinch = { d: dist(e.touches), scale: lightbox.scale };
      } else if (e.touches.length === 1) {
        var now = Date.now();
        var t = e.touches[0];
        if (now - lightbox.lastTap < 300) {
          e.preventDefault();
          if (lightbox.scale > 1.01) lightboxReset(); else lightboxZoomAt(2.5, t.clientX, t.clientY);
          lightbox.lastTap = 0;
          return;
        }
        lightbox.lastTap = now;
        lightbox.drag = { x: t.clientX, y: t.clientY, tx: lightbox.tx, ty: lightbox.ty, moved: false };
      }
    }, { passive: false });
    stage.addEventListener("touchmove", function (e) {
      if (lightbox.pinch && e.touches.length === 2) {
        e.preventDefault();
        var m = mid(e.touches);
        var target = Math.min(8, Math.max(1, lightbox.pinch.scale * (dist(e.touches) / lightbox.pinch.d)));
        lightboxZoomAt(target / lightbox.scale, m.x, m.y);
      } else if (lightbox.drag && e.touches.length === 1 && lightbox.scale > 1.01) {
        e.preventDefault();
        var t = e.touches[0];
        lightbox.drag.moved = true;
        lightbox.tx = lightbox.drag.tx + (t.clientX - lightbox.drag.x);
        lightbox.ty = lightbox.drag.ty + (t.clientY - lightbox.drag.y);
        lightboxApply();
      }
    }, { passive: false });
    stage.addEventListener("touchend", function (e) {
      if (e.touches.length < 2) lightbox.pinch = null;
      if (e.touches.length === 0) {
        var wasTapOnStage = lightbox.drag && !lightbox.drag.moved && e.target === stage;
        lightbox.drag = null;
        if (wasTapOnStage) closeLightbox();
      }
    });

    // Any inline image in the chat (data-URL markdown images included)
    // opens the same lightbox.
    var log = $("lead-log");
    if (log) {
      log.addEventListener("click", function (e) {
        var t = e.target;
        if (t && t.tagName === "IMG" && t.classList.contains("remote-image") && t.src) {
          openLightbox(t.src, t.alt || "");
        }
      });
    }
  }

  // XSS-safe HTML escape: route every raw string through the DOM's own
  // textContent→innerHTML conversion, never a hand-rolled regex.
  function mdEscape(s) {
    var div = document.createElement("div");
    div.textContent = s == null ? "" : String(s);
    return div.innerHTML;
  }

  // Inline markdown (bold/italic/strike/code/links/images) — always escapes first,
  // then applies patterns to the *escaped* string so a `<script>` or `**` in
  // user/Lead text can never become live markup.
  function mdInline(raw) {
    var s = mdEscape(raw);
    // Render only embedded raster data URLs. External URLs would disclose the
    // phone's IP/referrer to arbitrary hosts, while SVG data can execute active
    // content in some browser contexts. The strict allow-list keeps images
    // self-contained and compatible with the PWA's CSP.
    s = s.replace(/!\[([^\]\n]{0,200})\]\((data:image\/(?:png|jpeg|webp|gif);base64,[A-Za-z0-9+/=]+)\)/g, function (m, alt, src) {
      // mdEscape only escapes &/</> (safe for text nodes); a literal " here would
      // break out of the alt attribute, so quote-escape separately for this context.
      var safeAlt = alt.replace(/"/g, "&quot;");
      return '<img class="remote-image" src="' + src + '" alt="' + safeAlt + '" loading="lazy" decoding="async">';
    });
    s = s.replace(/\[([^\]]+)\]\(((?:https?:\/\/|\/)[^\s)]+)\)/g, function (m, t, u) {
      // mdEscape only escapes &/</> (safe for text nodes); a literal " here would
      // break out of the href attribute, so quote-escape separately for this context.
      var safeHref = u.replace(/"/g, "&quot;");
      return '<a href="' + safeHref + '" target="_blank" rel="noopener noreferrer">' + t + "</a>";
    });
    s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/~~([^~]+)~~/g, "<del>$1</del>");
    s = s.replace(/\*([^*\n]+)\*/g, "<em>$1</em>");
    return s;
  }

  // Block-level markdown → HTML. Vanilla, line-based (no external lib — CSP
  // blocks CDN). Supports #/##/### headers, fenced code, tables, lists,
  // blockquotes, hr, paragraphs. Every leaf goes through mdInline/mdEscape,
  // so this is XSS-safe by construction — never an innerHTML of raw text.
  function renderMarkdown(text) {
    if (typeof text !== "string" || !text) return "";
    var lines = text.replace(/\r\n/g, "\n").split("\n");
    var n = lines.length;
    var i = 0;
    var html = "";

    var reFence = /^```(\w*)\s*$/;
    var reHeader = /^(#{1,3})\s+(.*)$/;
    var reHr = /^(-{3,}|\*{3,}|_{3,})\s*$/;
    var reQuote = /^>\s?/;
    var reUl = /^\s*[-*]\s+(.*)$/;
    var reOl = /^\s*\d+\.\s+(.*)$/;
    var reTableRow = /^\s*\|.*\|\s*$/;
    var reTableSep = /^\s*\|?[\s:|-]+\|?\s*$/;

    while (i < n) {
      var line = lines[i];

      if (reFence.test(line)) {
        var codeLines = [];
        i++;
        while (i < n && !/^```\s*$/.test(lines[i])) { codeLines.push(lines[i]); i++; }
        i++; // closing fence
        html += "<pre><code>" + mdEscape(codeLines.join("\n")) + "</code></pre>";
        continue;
      }

      if (/^\s*$/.test(line)) { i++; continue; }

      var h = reHeader.exec(line);
      if (h) {
        var level = h[1].length;
        html += "<h" + level + ">" + mdInline(h[2]) + "</h" + level + ">";
        i++;
        continue;
      }

      if (reHr.test(line)) { html += "<hr>"; i++; continue; }

      if (reQuote.test(line)) {
        var quoteLines = [];
        while (i < n && reQuote.test(lines[i])) { quoteLines.push(lines[i].replace(reQuote, "")); i++; }
        html += "<blockquote>" + mdInline(quoteLines.join(" ")) + "</blockquote>";
        continue;
      }

      if (reTableRow.test(line) && i + 1 < n && reTableSep.test(lines[i + 1]) && /-/.test(lines[i + 1])) {
        var splitRow = function (row) {
          return row.trim().replace(/^\||\|$/g, "").split("|").map(function (c) { return c.trim(); });
        };
        var headCells = splitRow(line);
        i += 2;
        var bodyRows = [];
        while (i < n && reTableRow.test(lines[i])) { bodyRows.push(splitRow(lines[i])); i++; }
        var tbl = '<div class="tbl-wrap"><table><thead><tr>';
        headCells.forEach(function (c) { tbl += "<th>" + mdInline(c) + "</th>"; });
        tbl += "</tr></thead><tbody>";
        bodyRows.forEach(function (r) {
          tbl += "<tr>";
          r.forEach(function (c) { tbl += "<td>" + mdInline(c) + "</td>"; });
          tbl += "</tr>";
        });
        tbl += "</tbody></table></div>";
        html += tbl;
        continue;
      }

      var ulMatch = reUl.exec(line);
      if (ulMatch) {
        var uItems = [];
        while (i < n && (ulMatch = reUl.exec(lines[i]))) { uItems.push(ulMatch[1]); i++; }
        html += "<ul>" + uItems.map(function (it) { return "<li>" + mdInline(it) + "</li>"; }).join("") + "</ul>";
        continue;
      }

      var olMatch = reOl.exec(line);
      if (olMatch) {
        var oItems = [];
        while (i < n && (olMatch = reOl.exec(lines[i]))) { oItems.push(olMatch[1]); i++; }
        html += "<ol>" + oItems.map(function (it) { return "<li>" + mdInline(it) + "</li>"; }).join("") + "</ol>";
        continue;
      }

      var para = [];
      while (
        i < n && lines[i].trim() !== "" &&
        !reFence.test(lines[i]) && !reHeader.test(lines[i]) && !reQuote.test(lines[i]) &&
        !reUl.test(lines[i]) && !reOl.test(lines[i]) && !reHr.test(lines[i]) && !reTableRow.test(lines[i])
      ) { para.push(lines[i]); i++; }
      if (para.length) {
        html += "<p>" + mdInline(para.join("\n")).replace(/\n/g, "<br>") + "</p>";
      } else {
        html += "<p>" + mdInline(lines[i]) + "</p>";
        i++;
      }
    }

    return html;
  }

  var THINKING_LABELS = {
    reading: "📖 กำลังอ่านไฟล์…",
    editing: "✏️ กำลังแก้ไฟล์…",
    running: "⚙️ กำลังรันคำสั่ง…",
    web: "🌐 กำลังค้นเว็บ…",
    delegating: "👥 กำลังมอบงานทีม…",
    skill: "🛠️ กำลังใช้ skill…",
  };
  function thinkingDefaultLabel() {
    return "⏳ " + providerMeta(state.provider).name + " กำลังทำงาน…";
  }
  function thinkingLabelFor(category) {
    return (category && THINKING_LABELS[category]) || thinkingDefaultLabel();
  }

  // #198: shared "is the user reading scrollback?" heuristic. iOS Safari /
  // Android Chrome momentum scrolling can leave scrollTop a few px short of
  // true bottom even when the user's intent was "stay pinned", so this uses
  // slack instead of an exact equality check. Every path that appends into
  // #lead-log must go through isPinnedToBottom()+scrollToBottom() (or
  // showNewMessagesButton() when not pinned) instead of assigning
  // log.scrollTop directly — a stray unconditional scroll is what caused the
  // original bug (showThinking() overriding the streaming heuristic).
  var SCROLL_PIN_PX = 48;
  function isPinnedToBottom(log) {
    return !!log && log.scrollTop + log.clientHeight >= log.scrollHeight - SCROLL_PIN_PX;
  }
  function scrollToBottom(log) {
    if (log) log.scrollTop = log.scrollHeight;
    hideNewMessagesButton();
  }
  function showNewMessagesButton() {
    var log = $("lead-log");
    var wrap = $("new-msg-wrap");
    var btn = $("new-msg-btn");
    if (!log || !wrap || !btn) return;
    log.appendChild(wrap); // keep it the last flow child so `position: sticky` pins to the true bottom
    btn.classList.add("show");
  }
  function hideNewMessagesButton() {
    var btn = $("new-msg-btn");
    if (btn) btn.classList.remove("show");
  }

  var thinkingEl = null;
  function showThinking(category) {
    var label = thinkingLabelFor(category);
    if (thinkingEl) {
      // already showing — just update the label text for the latest category
      var labelEl = thinkingEl.querySelector(".thinking-label");
      if (labelEl) labelEl.textContent = label;
      return;
    }
    var log = $("lead-log");
    var emptyEl = $("lead-empty");
    if (emptyEl) emptyEl.remove();
    var pinned = isPinnedToBottom(log);
    var div = document.createElement("div");
    div.className = "msg lead thinking group-start";
    var who = document.createElement("div");
    who.className = "who";
    var dot = document.createElement("span");
    dot.className = "dot";
    who.appendChild(dot);
    who.appendChild(document.createTextNode(providerIdentity(state.provider)));
    div.appendChild(who);
    var body = document.createElement("div");
    body.className = "msg-body";
    var labelSpan = document.createElement("span");
    labelSpan.className = "thinking-label";
    labelSpan.textContent = label;
    body.appendChild(labelSpan);
    body.insertAdjacentHTML("beforeend", ' <span class="thinking-dots"><span></span><span></span><span></span></span>');
    div.appendChild(body);
    log.appendChild(div);
    if (pinned) scrollToBottom(log); else showNewMessagesButton();
    thinkingEl = div;
    // Do NOT reset lastMsgKind/lastLeadBodyEl here: a 'working' SSE event
    // fires between consecutive 'lead' chunks of the same reply (tool_use
    // in between), and appendMsg()'s hideThinking() already tore down the
    // previous thinkingEl, so every such event used to land here and reset
    // lastMsgKind — breaking appendLeadLive's merge window (Bug C: two SSE
    // 'lead' events <4s apart always rendered as separate bubbles instead
    // of merging). appendLeadLive's own time-window + kind check is enough
    // to decide whether to merge or start a new group.
  }
  function hideThinking() {
    if (thinkingEl) { thinkingEl.remove(); thinkingEl = null; }
  }

  // ----- Read aloud: the browser's own speechSynthesis (free, on-device, no
  // network call, nothing sent anywhere). No API on this browser = no button.
  var speech = window.speechSynthesis || null;
  var canSpeak = !!speech && typeof window.SpeechSynthesisUtterance === "function";
  var speakingKey = null;
  var speakRun = 0;
  var SPEAK_CHUNK = 180; // long utterances get cut off mid-way on Chrome/Android

  function speakKeyFor(ts, text) { return String(ts || "") + "|" + text.slice(0, 48); }

  // What is worth hearing: prose only. Code blocks and tables are noise when
  // spoken, a URL or a file path is a minute of spelled-out characters.
  function speakableText(body) {
    var clone = body.cloneNode(true);
    var drop = clone.querySelectorAll("pre, table, img");
    for (var i = 0; i < drop.length; i++) drop[i].remove();
    var codes = clone.querySelectorAll("code");
    for (var c = 0; c < codes.length; c++) {
      var t = codes[c].textContent;
      if (t.length > 24 && /[\\/]/.test(t)) codes[c].textContent = " พาธไฟล์ ";
    }
    var blocks = clone.querySelectorAll("p, li, h1, h2, h3, h4, blockquote, br");
    for (var b = 0; b < blocks.length; b++) blocks[b].insertAdjacentText("afterend", "\n");
    return clone.textContent
      .replace(/https?:\/\/\S+/g, " ลิงก์ ")
      .replace(/[*_#`|]+/g, " ");
  }

  function speakChunks(text) {
    var parts = text.split(/\n+/);
    var out = [];
    for (var i = 0; i < parts.length; i++) {
      var p = parts[i].replace(/\s+/g, " ").trim();
      while (p.length > SPEAK_CHUNK) {
        var cut = p.lastIndexOf(" ", SPEAK_CHUNK);
        if (cut < 40) cut = SPEAK_CHUNK;
        out.push(p.slice(0, cut));
        p = p.slice(cut).trim();
      }
      if (p) out.push(p);
    }
    return out;
  }

  function refreshSpeakButtons() {
    var btns = document.querySelectorAll(".speak-btn");
    for (var i = 0; i < btns.length; i++) {
      var on = btns[i].getAttribute("data-speak-key") === speakingKey;
      btns[i].textContent = on ? "⏹ หยุด" : "🔊 ฟัง";
      btns[i].classList.toggle("speaking", on);
    }
  }

  function stopSpeaking() {
    speakRun++;
    speakingKey = null;
    if (canSpeak) speech.cancel();
    refreshSpeakButtons();
  }

  function toggleSpeak(body, key) {
    if (!canSpeak) return;
    if (speakingKey === key) { stopSpeaking(); return; }
    stopSpeaking();
    var chunks = speakChunks(speakableText(body));
    if (!chunks.length) { toast("ไม่มีข้อความให้อ่าน"); return; }
    var voices = speech.getVoices() || [];
    var voice = null;
    for (var v = 0; v < voices.length; v++) {
      if (/^th\b/i.test(voices[v].lang || "")) { voice = voices[v]; break; }
    }
    if (voices.length && !voice) toast("เครื่องนี้ไม่มีเสียงภาษาไทย — เพิ่มได้ที่ตั้งค่าเสียงอ่านของเครื่อง");
    var run = ++speakRun;
    speakingKey = key;
    var finish = function () {
      if (run !== speakRun) return; // a newer read (or a stop) owns the state
      speakingKey = null;
      refreshSpeakButtons();
    };
    for (var i = 0; i < chunks.length; i++) {
      var u = new window.SpeechSynthesisUtterance(chunks[i]);
      u.lang = "th-TH";
      if (voice) u.voice = voice;
      if (i === chunks.length - 1) u.onend = finish;
      u.onerror = finish;
      speech.speak(u);
    }
    refreshSpeakButtons();
  }

  function makeSpeakButton(body, key) {
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "speak-btn";
    btn.setAttribute("data-speak-key", key);
    btn.setAttribute("aria-label", "อ่านข้อความนี้ออกเสียง");
    btn.textContent = "🔊 ฟัง";
    btn.addEventListener("click", function () { toggleSpeak(body, key); });
    return btn;
  }

  function appendMsgDom(kind, text, ts, skipScroll) {
    if (typeof text !== "string" || !text) return;
    hideThinking();
    var log = $("lead-log");
    var emptyEl = $("lead-empty");
    if (emptyEl) emptyEl.remove();
    var atBottom = isPinnedToBottom(log);
    var isGroupStart = kind !== lastMsgKind;
    lastMsgKind = kind;
    var isOk = kind === "lead" && text.indexOf("✅") >= 0;

    // A 'sys' message is meant to be a short one-liner pill; if a caller ever
    // hands it long or multi-line text, fall back to the wrapped card style
    // instead of letting it stretch into an unreadable oval.
    var isSysWrap = kind === "sys" && (text.length > 60 || text.indexOf("\n") >= 0);

    var div = document.createElement("div");
    div.className = "msg " + kind + (isGroupStart ? " group-start" : "") + (isOk ? " ok" : "") + (isSysWrap ? " sys-wrap" : "");

    if (kind === "lead" && isGroupStart) {
      var who = document.createElement("div");
      who.className = "who";
      var dot = document.createElement("span");
      dot.className = "dot";
      who.appendChild(dot);
      who.appendChild(document.createTextNode(providerIdentity(state.provider)));
      var time = document.createElement("span");
      time.className = "time";
      time.textContent = formatTs(ts);
      who.appendChild(time);
      div.appendChild(who);
    } else if (kind === "done") {
      var doneChip = document.createElement("div");
      doneChip.className = "who done-chip";
      doneChip.appendChild(document.createTextNode("✅ done"));
      var doneTime = document.createElement("span");
      doneTime.className = "time";
      doneTime.textContent = formatTs(ts);
      doneChip.appendChild(doneTime);
      div.appendChild(doneChip);
    }

    var body = document.createElement("div");
    body.className = "msg-body";
    body.innerHTML = kind === "lead" ? renderMarkdown(text) : mdInline(text);
    div.appendChild(body);
    hydrateImages(body, text);
    if (kind === "lead" && canSpeak) {
      var speakBtn = makeSpeakButton(body, speakKeyFor(ts, text));
      if (speakBtn.getAttribute("data-speak-key") === speakingKey) {
        speakBtn.textContent = "⏹ หยุด"; // a rebuild mid-read keeps the stop state
        speakBtn.classList.add("speaking");
      }
      div.appendChild(speakBtn);
    }

    log.appendChild(div);
    if (!skipScroll) {
      if (atBottom) scrollToBottom(log); else showNewMessagesButton();
    }
    if (kind === "lead") hidePickerBanner();
    // Keep the "…" alive *below* the message we just added whenever the Lead
    // is still working — a text block mid-turn must not read as "done".
    if (state.leadWorking) showThinking();
  }

  function appendProjectMessage(project, kind, text, ts) {
    if (typeof text !== "string" || !text || !project) return;
    var lead = projectLeadState(project);
    if (kind === "lead") lead.picker = null;
    lead.messages.push({ kind: kind, text: text, ts: ts });
    if (project === visibleProject()) appendMsgDom(kind, text, ts);
  }

  // Existing composer callers target the currently visible project. SSE handlers use appendProjectMessage with their captured
  // project namespace so background streams never paint into the wrong tab.
  function appendMsg(kind, text, ts) {
    appendProjectMessage(visibleProject(), kind, text, ts);
  }

  // Live SSE 'lead' events land one-per-backend-record (notify.py pushes
  // each assistant record separately), which fragments a single Lead reply
  // into several stacked bubbles. Root cause is server-side (out of scope
  // here) — this only smooths the *rendering*: consecutive live events
  // within LEAD_MERGE_WINDOW_MS fold into the previous bubble's body instead
  // of stacking a new one. History replay (loadHistory) never merges —
  // kind-adjacency alone can't tell "same reply, chunked" from "two separate
  // replies, re-rendered" (the merge window uses wall-clock arrival time,
  // not the stored `ts`, which is unaffected by #517).
  var LEAD_MERGE_WINDOW_MS = 4000;
  var lastLeadBodyEl = null;
  var lastLeadAt = 0;

  function appendLeadLive(text, project, ts) {
    project = project || visibleProject();
    if (typeof text !== "string" || !text || !project) return;
    var leadState = projectLeadState(project);
    leadState.picker = null;
    var now = Date.now();
    var prior = leadState.messages.length
      ? leadState.messages[leadState.messages.length - 1]
      : null;
    var shouldMerge = prior && prior.kind === "lead" &&
      (now - leadState.lastLeadAt) <= LEAD_MERGE_WINDOW_MS;
    if (shouldMerge) {
      prior.text += "\n" + text;
      leadState.lastLeadAt = now;
    } else {
      leadState.messages.push({ kind: "lead", text: text, ts: ts });
      leadState.lastLeadAt = now;
    }
    if (project !== visibleProject()) return;
    hidePickerBanner();
    if (shouldMerge && lastLeadBodyEl && lastMsgKind === "lead") {
      hideThinking();
      var log = $("lead-log");
      var atBottom = isPinnedToBottom(log);
      lastLeadBodyEl.insertAdjacentHTML("beforeend", renderMarkdown(text));
      hydrateImages(lastLeadBodyEl, text);
      lastLeadAt = now;
      if (atBottom) scrollToBottom(log); else showNewMessagesButton();
      if (state.leadWorking) showThinking();
      return;
    }
    appendMsgDom("lead", text, ts);
    lastLeadAt = now;
    var bodies = document.querySelectorAll("#lead-log .msg.lead .msg-body");
    lastLeadBodyEl = bodies.length ? bodies[bodies.length - 1] : null;
  }

  function ensureLeadEmpty(text) {
    var log = $("lead-log");
    if (!log) return;
    var empty = $("lead-empty");
    if (!empty) {
      empty = document.createElement("div");
      empty.id = "lead-empty";
      var icon = document.createElement("span");
      icon.className = "icon";
      icon.textContent = "💬";
      var label = document.createElement("span");
      label.className = "text";
      empty.appendChild(icon);
      empty.appendChild(label);
      log.appendChild(empty);
    }
    var txt = empty.querySelector(".text");
    if (txt) txt.textContent = text;
  }

  // forceScroll=true means "this is a genuinely new conversation view"
  // (opened chat / switched project / resumed / new session) — jump to the
  // bottom unconditionally, because the old per-message atBottom heuristic
  // silently fails whenever log.clientHeight reads 0 mid-loop (view not yet
  // active). Called without it (reconnect, backgrounded-app history
  // refresh — #198), the rebuild instead preserves whatever the user was
  // looking at: measured *before* the DOM is torn down, since there is
  // nothing left to measure once the old messages are removed.
  function renderSelectedProject(forceScroll) {
    var project = visibleProject();
    var lead = projectLeadState(project);
    var log = $("lead-log");
    if (!lead || !log) return;
    hideThinking();
    hidePickerBanner();
    var savedScrollTop = log.scrollTop;
    var pinned = !!forceScroll || isPinnedToBottom(log);
    var old = log.querySelectorAll(".msg, #lead-empty");
    for (var i = 0; i < old.length; i++) old[i].remove();
    lastMsgKind = null;
    lastLeadBodyEl = null;
    lastLeadAt = 0;
    var isWorking = !!lead.working;
    state.leadWorking = false;
    // skipScroll=true — the per-message atBottom heuristic would otherwise
    // fire against a log that's being rebuilt from empty (nearly always
    // "true" early on), so the scroll decision for the whole rebuild is
    // made once, below, from the pre-rebuild snapshot instead.
    lead.messages.forEach(function (message) {
      appendMsgDom(message.kind, message.text, message.ts, true);
    });
    if (pinned) {
      scrollToBottom(log);
    } else {
      log.scrollTop = Math.min(savedScrollTop, log.scrollHeight);
      if (lead.messages.length) showNewMessagesButton();
    }
    state.leadWorking = isWorking;
    if (!lead.messages.length && !isWorking) {
      // #192: prefer the server's classified reason (provider gap / no
      // session yet / transcript drift) over the generic "no messages"
      // text — a blank chat must say why, not stay silently ambiguous.
      ensureLeadEmpty(
        lead.emptyReason
          ? lead.emptyReason
          : lead.historyLoaded
          ? "ยังไม่มีข้อความ — พิมพ์ถึง " + providerMeta(state.provider).name + " ด้านล่างเพื่อเริ่ม"
          : "กำลังเชื่อมต่อ…"
      );
    }
    if (isWorking) showThinking(lead.workingCategory);
    if (lead.picker) showPickerBanner(lead.picker);
    var last = lead.messages.length ? lead.messages[lead.messages.length - 1] : null;
    if (last && last.kind === "lead") {
      var bodies = document.querySelectorAll("#lead-log .msg.lead .msg-body");
      lastLeadBodyEl = bodies.length ? bodies[bodies.length - 1] : null;
      lastLeadAt = lead.lastLeadAt;
    }
  }

  // ---------------------------------------------------------------
  // AskUserQuestion picker banner (option chips)
  // ---------------------------------------------------------------
  // #660: the old always-on quick-reply row (canned "go / stop / show plan"
  // chips + numbered-option guesses) is gone — it was never used and hid
  // the fact that a real picker had no tappable options. Chips now exist only inside the picker
  // banner, driven by the structured payload the server sends.

  function makeQuickChip(label, onClick) {
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "qr-chip";
    btn.textContent = label;
    btn.addEventListener("click", onClick);
    return btn;
  }

  // B2 (remote AskUserQuestion fix): renders tappable option chips from the provider-neutral picker
  // payload emitted by notify.py (`{questions: [{prompt, options,
  // multiSelect}, ...]}`, always a list even for a single question) instead
  // of forcing the phone user to answer on the desktop. Tapping a chip only
  // *stages* a selection locally — nothing is sent to Lead until every
  // question has one, at which point "ส่งคำตอบ" submits all of them in one
  // /api/lead/answer-picker call (submitPickerAnswers), which replays the
  // real key presses the terminal picker needs (proven live — see
  // docs/audit/2026-08-20-remote-askuserquestion.md; multiSelect proven
  // 2026-09-18, #660). Providers without structured options fall back to
  // the plain "answer on desktop" banner.
  function showPickerBanner(payload) {
    var el = $("lead-picker-banner");
    if (!el) return;
    el.innerHTML = "";
    // The `{questions: [...]}` list shape is claude-only (notify.py's
    // `_ask_question_options`, remote AskUserQuestion fix) and is the only shape the key-
    // injection answer path (`current_ask_state` server-side) understands.
    // Other providers with their own structured picker (e.g. opencode's
    // "question" tool, `opencode_helper.poll_opencode_delta`) still push
    // the older flat `{prompt, options, multiSelect}` shape — keep that
    // path byte-for-byte on the pre-fix `sendLeadMessage` flow instead of
    // routing it through an endpoint that can only answer claude's picker
    // (must-not-regress, per the task spec: non-claude keeps its existing
    // behavior untouched).
    if (payload && typeof payload === "object" && Array.isArray(payload.questions)) {
      showMultiQuestionPickerBanner(el, payload.questions);
    } else {
      showLegacyPickerBanner(el, payload);
    }
  }

  // remote AskUserQuestion fix: claude-shaped multi-question picker. Tapping a chip only *stages*
  // a selection locally — nothing is sent to Lead until every question has
  // one, at which point "ส่งคำตอบ" submits all of them in one
  // /api/lead/answer-picker call (submitPickerAnswers), which replays the
  // real key presses the terminal picker needs (single-select: a bare
  // digit; multiSelect: digits toggle, Right-arrow advances, Enter confirms
  // the review screen — all proven live, see
  // docs/audit/2026-08-20-remote-askuserquestion.md, #660). A multiSelect
  // question stages a SET of indices (toggle chips) and needs at least one.
  function showMultiQuestionPickerBanner(el, questions) {
    var isControl = state.mode === "control";
    var hasOptions = questions.some(function (q) {
      return q && Array.isArray(q.options) && q.options.length;
    });
    var interactive = hasOptions;

    var main = document.createElement("span");
    main.textContent = interactive
      ? (isControl ? "⏸️ Lead ถามคำถาม — แตะเพื่อตอบ" : "⏸️ Lead รอคำตอบ — เปิด control mode เพื่อตอบ")
      : "⏸️ Lead รอคำตอบจาก picker บน desktop — ตอบบนจอคอมก่อน";
    el.appendChild(main);

    if (!interactive) {
      questions.forEach(function (q) {
        var prompt = q && typeof q.prompt === "string" ? q.prompt.trim() : "";
        if (!prompt) return;
        var qEl = document.createElement("span");
        qEl.className = "q";
        qEl.textContent = prompt;
        el.appendChild(qEl);
      });
      el.classList.add("show");
      return;
    }

    // selections[i] = list of 0-based option indices staged for
    // questions[i] (exactly one for single-select, one or more for
    // multiSelect); empty until tapped. Already in the API's `answers`
    // shape so submitPickerAnswers posts it as-is.
    var selections = questions.map(function () { return []; });
    var submitBtn = null;
    function allAnswered() {
      return selections.every(function (s) { return s.length > 0; });
    }
    function refreshSubmit() {
      if (!submitBtn) return;
      submitBtn.disabled = !isControl || !allAnswered();
    }

    questions.forEach(function (q, qi) {
      var multi = !!q.multiSelect;
      var prompt = (q.prompt || "").trim();
      if (prompt || multi) {
        var qEl = document.createElement("span");
        qEl.className = "q";
        qEl.textContent = prompt + (multi ? " (เลือกได้หลายข้อ)" : "");
        el.appendChild(qEl);
      }
      var chipsWrap = document.createElement("div");
      chipsWrap.className = "picker-chips";
      var chipEls = [];
      q.options.forEach(function (opt, i) {
        var label = String((opt && opt.label) || "");
        if (!label) return;
        var idx = opt && typeof opt.index === "number" ? opt.index : i;
        var chip = makeQuickChip((idx + 1) + ". " + label, function () {
          if (state.mode !== "control") return;
          if (multi) {
            var pos = selections[qi].indexOf(idx);
            if (pos === -1) selections[qi].push(idx); else selections[qi].splice(pos, 1);
            chip.classList.toggle("picked", pos === -1);
          } else {
            selections[qi] = [idx];
            chipEls.forEach(function (c) { c.classList.remove("picked"); });
            chip.classList.add("picked");
          }
          refreshSubmit();
        });
        if (!isControl) chip.disabled = true;
        chipEls.push(chip);
        chipsWrap.appendChild(chip);
      });
      el.appendChild(chipsWrap);
    });

    submitBtn = makeQuickChip("ส่งคำตอบ", function () {
      if (state.mode !== "control" || !allAnswered()) return;
      submitPickerAnswers(selections);
    });
    submitBtn.className += " picker-confirm";
    refreshSubmit();
    el.appendChild(submitBtn);

    el.classList.add("show");
  }

  // Pre-fix behavior, unchanged: a flat `{prompt, options, multiSelect}`
  // (or bare string) payload, answered by typing the tapped label as a
  // chat message (`sendLeadMessage`). Never reached for claude (which only
  // ever emits the `{questions: [...]}` list shape) — this exists purely so
  // non-claude structured pickers (opencode's "question" tool today) keep
  // behaving exactly as they did before this change.
  function showLegacyPickerBanner(el, payload) {
    var prompt = "";
    var options = [];
    var multiSelect = false;
    if (payload && typeof payload === "object") {
      prompt = typeof payload.prompt === "string" ? payload.prompt : "";
      if (Array.isArray(payload.options)) options = payload.options;
      multiSelect = !!payload.multiSelect;
    } else if (typeof payload === "string") {
      prompt = payload;
    }
    var isControl = state.mode === "control";
    var main = document.createElement("span");
    main.textContent = options.length
      ? (isControl ? "⏸️ Lead ถามคำถาม — แตะเพื่อตอบ" : "⏸️ Lead รอคำตอบ — เปิด control mode เพื่อตอบ")
      : "⏸️ Lead รอคำตอบจาก picker บน desktop — ตอบบนจอคอมก่อน";
    el.appendChild(main);
    if (prompt.trim()) {
      var q = document.createElement("span");
      q.className = "q";
      q.textContent = prompt.trim();
      el.appendChild(q);
    }
    if (options.length) {
      var chipsWrap = document.createElement("div");
      chipsWrap.className = "picker-chips";
      var selected = [];
      options.forEach(function (opt, i) {
        var label = String((opt && opt.label) || "");
        if (!label) return;
        var idx = opt && typeof opt.index === "number" ? opt.index : i;
        var chip = makeQuickChip((idx + 1) + ". " + label, function () {
          if (state.mode !== "control") return;
          if (multiSelect) {
            chip.classList.toggle("picked");
            var pos = selected.indexOf(label);
            if (pos === -1) selected.push(label); else selected.splice(pos, 1);
          } else {
            sendLeadMessage(label);
          }
        });
        if (!isControl) chip.disabled = true;
        chipsWrap.appendChild(chip);
      });
      el.appendChild(chipsWrap);
      if (multiSelect) {
        var confirmBtn = makeQuickChip("ยืนยัน", function () {
          if (state.mode !== "control" || !selected.length) return;
          sendLeadMessage(selected.join(", "));
        });
        confirmBtn.className += " picker-confirm";
        confirmBtn.disabled = !isControl;
        el.appendChild(confirmBtn);
      }
    }
    el.classList.add("show");
  }

  // Submits every question's staged selection in one call — the endpoint
  // re-derives the picker's actual current state server-side and rejects
  // (409) if it's already been answered/dismissed on desktop, so a stale
  // banner can't type stray keys into a live chat turn.
  function submitPickerAnswers(selections) {
    if (state.mode !== "control") return;
    var project = visibleProject();
    var targetLead = projectLeadState(project);
    if (targetLead) {
      targetLead.picker = null;
      beginOptimisticWorking(project);
    }
    hidePickerBanner();
    showThinking();
    // selections is already [[idx, ...], ...] — one index list per question.
    var answers = selections.map(function (s) { return s.slice(); });
    apiFetch("api/lead/answer-picker", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answers: answers, project: project }),
    })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (!data || data.ok !== true) {
          if (targetLead) setProjectWorking(project, false, null, false);
          appendProjectMessage(
            project,
            "sys",
            "ตอบคำถามไม่สำเร็จ" + ((data && data.msg) ? " — " + data.msg : "") + " — ลองตอบจากเดสก์ท็อป"
          );
        }
      })
      .catch(function (err) {
        if (targetLead) setProjectWorking(project, false, null, false);
        toast(errMsg(err, "ส่งคำตอบไม่สำเร็จ"));
      });
  }

  function hidePickerBanner() {
    var el = $("lead-picker-banner");
    if (el) el.classList.remove("show");
  }

  // Shared send path for the composer submit and the legacy picker chips.
  function sendLeadMessage(text) {
    if (state.mode !== "control") return;
    text = (text || "").trim();
    if (!text) return;
    var project = visibleProject();
    appendProjectMessage(project, "me", text);
    var targetLead = projectLeadState(project);
    if (targetLead) {
      targetLead.picker = null;
      beginOptimisticWorking(project);
    }
    showThinking();
    var sayBody = { text: text, project: project };
    apiFetch("api/lead/say", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(sayBody),
    })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        // The message reached Lead regardless (cli_server writes straight
        // into the pane) — `mirror_supported: false` only means this
        // provider (opencode/cursor — no JSONL/rollout scanner
        // registered, see notify.supports_remote_history) can never produce
        // a live reply here. Say so immediately instead of leaving the "…"
        // spinner up for a reply that will never arrive (2026-08-13
        // remote-mirror fix — was a silent indefinite hang).
        if (data && data.mirror_supported === false && targetLead) {
          clearOptimisticWorkingTimer(targetLead);
          setProjectWorking(project, false, null, false);
          appendProjectMessage(
            project,
            "sys",
            data.lead_provider_note || "ส่งถึง Lead แล้ว — โหมด remote ยังไม่รองรับดูคำตอบสดของ provider นี้ ดูคำตอบที่เดสก์ท็อป"
          );
        }
      })
      .catch(function (err) {
        if (targetLead) setProjectWorking(project, false, null, false);
        toast(errMsg(err, "ส่งข้อความไม่สำเร็จ"));
      });
  }

  function sendLeadImage(file) {
    if (state.mode !== "control" || !file) return;
    if (file.size > MAX_IMAGE_BYTES) {
      toast("รูปใหญ่เกิน 8 MB");
      return;
    }
    if (["image/png", "image/jpeg", "image/webp", "image/gif"].indexOf(file.type) === -1) {
      toast("รองรับ PNG, JPEG, WebP และ GIF");
      return;
    }
    var project = visibleProject();
    var input = $("lead-input");
    var caption = input.value.trim();
    var attach = $("lead-attach");
    attach.disabled = true;
    toast("กำลังส่งรูป…");
    var reader = new FileReader();
    reader.onerror = function () {
      attach.disabled = false;
      toast("อ่านรูปไม่สำเร็จ");
    };
    reader.onload = function () {
      var dataUrl = typeof reader.result === "string" ? reader.result : "";
      apiFetch("api/lead/upload", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          data_url: dataUrl,
          name: file.name || "image",
          caption: caption,
          project: project,
        }),
      })
        .then(function (r) {
          return r.json().then(function (data) { return { status: r.status, data: data }; });
        })
        .then(function (res) {
          if (res.status !== 200 || !res.data || !res.data.ok) {
            throw new Error((res.data && res.data.msg) || "upload failed");
          }
          if (caption) {
            input.value = "";
            autosizeInput();
          }
          appendProjectMessage(
            project,
            "me",
            (caption ? caption + "\n" : "") + "![" + (file.name || "image") + "](" + dataUrl + ")"
          );
          var targetLead = projectLeadState(project);
          if (targetLead) {
            beginOptimisticWorking(project);
          }
          showThinking();
          toast("ส่งรูปแล้ว");
        })
        .catch(function (err) {
          if (err instanceof Error && (err.message === "password_required" || err.message === "unauthorized")) return;
          toast(errMsg(err, err instanceof Error && err.message ? err.message : "ส่งรูปไม่สำเร็จ"));
        })
        .then(function () {
          attach.disabled = state.mode !== "control";
        });
    };
    reader.readAsDataURL(file);
  }

  function setLeadEmptyText(text) {
    ensureLeadEmpty(text);
  }

  // Load each project's history exactly once per authenticated app lifetime.
  // Project switches render this cache and never repeat the request.
  // jumpToBottom only matters on the force=true path — a plain (non-force)
  // load only ever runs once per project while historyLoaded is still false,
  // i.e. it's always a first-ever load, so it jumps regardless. force=true
  // covers both an explicit user refresh (jump is expected) and a silent
  // backgrounded-app catch-up refresh (#198 — must NOT yank the view; the
  // caller passes jumpToBottom=false for that case).
  function loadHistory(project, force, jumpToBottom) {
    var lead = projectLeadState(project);
    if (!lead) return Promise.resolve();
    if (force) {
      // Invalidate any older in-flight snapshot. Keep rendering the existing
      // cache until the fresh response lands, avoiding a blank/flickering UI.
      lead.historyGeneration += 1;
      lead.historyLoaded = false;
      lead.historyLoading = null;
    }
    if (lead.historyLoaded) return Promise.resolve();
    if (lead.historyLoading) return lead.historyLoading;
    var generation = lead.historyGeneration;
    var preserveFrom = force ? lead.messages.length : 0;
    var path = "api/lead/history?limit=200";
    path += "&project=" + encodeURIComponent(project);
    var refreshError = null;
    var request = apiFetch(path, { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (state.leadByProject[project] !== lead || lead.historyGeneration !== generation) return;
        var resProvider = (data && data.provider) || "claude";
        var resAccount = (data && data.account) || null;
        var providerChanged = lead.currentProvider && lead.currentProvider !== resProvider;
        var accountChanged =
          lead.currentAccount !== undefined &&
          lead.currentAccount !== null &&
          lead.currentAccount !== resAccount;
        lead.currentProvider = resProvider;
        lead.currentAccount = resAccount;
        setProvider(resProvider, project);
        var messages = Array.isArray(data && data.messages) ? data.messages : [];
        // #192: a blank chat must say why instead of staying silent — only
        // meaningful when history actually came back empty (a populated
        // chat never needs this, and the field is null in that case anyway).
        lead.emptyReason =
          data && data.empty_reason && typeof data.empty_reason.text === "string"
            ? data.empty_reason.text
            : null;
        // The composer can be used while history is still in flight. Preserve
        // those optimistic project-scoped messages instead of replacing them
        // when the older history snapshot arrives (unless provider/account changed).
        var pending = (providerChanged || accountChanged) ? [] : lead.messages.slice(preserveFrom);
        lead.messages = [];
        messages.forEach(function (m) {
          var text = m && typeof m.text === "string" ? m.text : null;
          var ts = m && typeof m.ts === "number" && isFinite(m.ts) ? m.ts : null;
          if (text) lead.messages.push({ kind: historyKind(m), text: text, ts: ts });
        });
        pending.forEach(function (message) {
          var duplicate = lead.messages.slice(-10).some(function (stored) {
            return stored.kind === message.kind && stored.text === message.text;
          });
          if (!duplicate) lead.messages.push(message);
        });
        // A freshly opened phone (or a manual refresh) must converge on the
        // pane's real status even when it missed the working/idle SSE edge.
        // Do not clobber a message that this phone has just submitted while
        // the history request was already in flight.
        if (!lead.optimisticWorkingTimer) {
          setProjectWorking(project, !!(data && data.working), null, true);
        }
        lead.historyLoaded = true;
        if (project === visibleProject()) renderSelectedProject(!force || jumpToBottom);
      })
      .catch(function (err) {
        if (state.leadByProject[project] !== lead || lead.historyGeneration !== generation) return;
        // Best-effort — a live stream is still useful when provider history
        // is unavailable. Mark the attempt complete so tab switches do not
        // hammer the same failed endpoint.
        lead.historyLoaded = true;
        refreshError = err;
        if (project === visibleProject()) renderSelectedProject(!force || jumpToBottom);
      })
      .then(function () {
        if (state.leadByProject[project] === lead && lead.historyGeneration === generation) {
          lead.historyLoading = null;
        }
        if (force && refreshError) throw refreshError;
      });
    lead.historyLoading = request;
    return lead.historyLoading;
  }

  function refreshProjectHistory(project, announce) {
    if (!project) return Promise.resolve();
    var btn = $("lead-refresh-btn");
    if (announce && btn) btn.disabled = true;
    // announce=true is an explicit user tap on the refresh button (jump is
    // expected); announce=false is the silent backgrounded-app catch-up
    // fetch (visibilitychange) — must not jump the reader (#198).
    return loadHistory(project, true, announce)
      .then(function () {
        if (announce) toast("โหลดข้อความล่าสุดแล้ว");
      })
      .catch(function () {
        if (announce) toast("โหลดข้อความล่าสุดไม่สำเร็จ");
      })
      .then(function () {
        if (announce && btn) btn.disabled = false;
      });
  }

  function refreshOpenProjectHistories() {
    var ordered = [];
    var selected = visibleProject();
    if (selected) ordered.push(selected);
    (state.openTabs || []).forEach(function (project) {
      if (project && ordered.indexOf(project) === -1) ordered.push(project);
    });
    return Promise.all(ordered.slice(0, MAX_PROJECT_STREAMS).map(function (project) {
      return refreshProjectHistory(project, false);
    }));
  }

  function startLeadStream(project) {
    updateControlNote();
    if (project) {
      startProjectStream(project);
      return;
    }
    syncProjectStreams();
  }

  function syncProjectStreams() {
    var ordered = [];
    var selected = visibleProject();
    if (selected) ordered.push(selected);
    (state.openTabs || []).forEach(function (project) {
      if (project && ordered.indexOf(project) === -1) ordered.push(project);
    });
    var wanted = ordered.slice(0, MAX_PROJECT_STREAMS);
    wanted.forEach(startProjectStream);
    Object.keys(state.leadByProject).forEach(function (project) {
      if (wanted.indexOf(project) === -1) stopProjectTransport(project);
    });
  }

  function startProjectStream(project) {
    var lead = projectLeadState(project);
    if (!lead || lead.es || lead.esTimer || lead.historyLoading || lead.ticketPending) return;
    if (!lead.historyLoaded) {
      if (project === visibleProject()) setLeadEmptyText("กำลังเชื่อมต่อ…");
      loadHistory(project).then(function () {
        if (state.leadByProject[project] === lead && !lead.es && !lead.esTimer) {
          requestTicketAndConnect(project);
        }
      });
      return;
    }
    requestTicketAndConnect(project);
  }

  function requestTicketAndConnect(project) {
    var lead = projectLeadState(project);
    if (!lead || lead.es || lead.ticketPending || lead.polling) return;
    if (state.sseBlocked) {
      // This network already proved SSE is held back (#967) — skip the wait.
      if (!lead.handlers) connectSse(null, project, true);
      startLongPoll(project);
      return;
    }
    lead.ticketPending = true;
    var generation = lead.transportGeneration;
    apiFetch("api/sse-ticket", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project: project }),
    })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        var ticket = data && data.ticket;
        if (!ticket) throw new Error("no ticket");
        if (state.leadByProject[project] !== lead || lead.transportGeneration !== generation) {
          return;
        }
        lead.ticketPending = false;
        connectSse(ticket, project);
      })
      .catch(function () {
        if (state.leadByProject[project] !== lead || lead.transportGeneration !== generation) {
          return;
        }
        lead.ticketPending = false;
        scheduleEsRetry(project);
      });
  }

  // data-min: only ever surface the Lead's own text field, whether the
  // server sends a bare string or a JSON-wrapped {text|message} payload.
  function parseSseData(raw, project) {
    try {
      var payload = JSON.parse(raw);
      if (typeof payload === "string") return payload;
      if (payload && typeof payload === "object") {
        if (payload.provider) {
          setProvider(payload.provider, project);
        }
        var text = payload.text || payload.message;
        return typeof text === "string" ? text : null;
      }
      return null;
    } catch (e) {
      return typeof raw === "string" ? raw : null;
    }
  }

  // #517: every live SSE event is server-stamped with the wall-clock time it
  // was actually sent (`SSEBroadcaster.push`) — read it back instead of
  // letting the render site fall back to its own clock.
  function parseSseTs(raw) {
    try {
      var payload = JSON.parse(raw);
      var ts = payload && typeof payload === "object" ? payload.ts : null;
      return typeof ts === "number" && isFinite(ts) ? ts : null;
    } catch (e) {
      return null;
    }
  }

  // handlersOnly: build the shared handler table without opening a stream
  // (this browser already fell back to long-poll, #967).
  function connectSse(ticket, project, handlersOnly) {
    var lead = projectLeadState(project);
    if (!lead) return;
    lead.transportGeneration += 1;
    var es = handlersOnly
      ? { addEventListener: function () {}, close: function () {} }
      : new EventSource(apiUrl("api/lead?ticket=" + encodeURIComponent(ticket)));
    if (!handlersOnly) lead.es = es;
    // #967: one handler table shared by both transports — the long-poll
    // fallback below replays its events through exactly these functions.
    var handlers = {};
    lead.handlers = handlers;
    function on(type, fn) {
      handlers[type] = fn;
      es.addEventListener(type, fn);
    }
    // A buffering proxy (Cloudflare quick tunnel) "opens" the stream but holds
    // every event until it ends. The server's first frame is `hello`; without
    // it the stream is useless, so switch this browser to long-poll.
    var helloTimer = handlersOnly ? null : setTimeout(function () {
      if (lead.es !== es) return;
      state.sseBlocked = true;
      es.close();
      lead.es = null;
      startLongPoll(project);
    }, SSE_HELLO_TIMEOUT_MS);
    lead.helloTimer = helloTimer;
    es.addEventListener("hello", function () {
      clearTimeout(helloTimer);
      lead.helloTimer = null;
    });
    es.onopen = function () {
      lead.esRetries = 0;
      lead.connected = true;
      setOffline(false);
      // Preserve an in-progress turn across transport reconnects. The server
      // emits working/idle only on pane-state transitions, so reconnecting in
      // the middle of a turn may not receive another working edge.
      // No forceScroll (#198): a reconnect happens silently and often, and
      // must not yank a user reading old messages down to the bottom.
      if (project === visibleProject()) renderSelectedProject();
    };
    // Backend sends 'working' whenever the Lead is actively doing something
    // (tool_use/thinking) with no reply text yet — payload is a JSON
    // {text: category} where category is one of reading/editing/running/
    // web/delegating/skill/working, mapped to a Thai label so the remote
    // shows *what* the Lead is doing, not just a bare "…".
    on("working", function (evt) {
      setProjectWorking(project, true, parseSseData(evt.data, project), true);
    });
    // Lead pane went idle (turn finished) — drop the "…" the instant the
    // desktop spinner stops, so the phone never shows a stale "working" state.
    on("idle", function () {
      setProjectWorking(project, false, null, true);
    });
    on("lead", function (evt) {
      // A very fast turn may produce reply text between notifier polls, with
      // no observable pane-state edge. Reply text is enough to retire only
      // the local optimistic spinner; a confirmed working state stays until
      // the authoritative idle event arrives.
      if (!lead.workingConfirmed) setProjectWorking(project, false, null, false);
      appendLeadLive(parseSseData(evt.data, project), project, parseSseTs(evt.data));
    });
    // Mirror prompts typed in the desktop Lead pane to every connected
    // phone. Messages originating from this same Remote client are already
    // painted optimistically, so suppress that one immediate echo only.
    on("user", function (evt) {
      var payload = null;
      try {
        payload = JSON.parse(evt.data);
      } catch (e) {
        payload = null;
      }
      var text = payload && typeof payload.text === "string"
        ? payload.text
        : parseSseData(evt.data, project);
      if (!text) return;
      var last = lead.messages.length ? lead.messages[lead.messages.length - 1] : null;
      if (payload && payload.remote && last && last.kind === "me" && last.text === text) return;
      appendProjectMessage(project, "me", text, parseSseTs(evt.data));
    });
    on("done", function (evt) {
      setProjectWorking(project, false, null, true);
      appendProjectMessage(project, "done", parseSseData(evt.data, project), parseSseTs(evt.data));
    });
    on("notice", function (evt) {
      appendProjectMessage(project, "sys", parseSseData(evt.data, project), parseSseTs(evt.data));
    });
    on("report", function (evt) {
      try {
        var payload = JSON.parse(evt.data);
        var report = payload.data || payload;
        if (typeof report.url !== "string") return;
        var url = new URL(report.url, location.href);
        var root = new URL("./r/", location.href);
        if (url.origin !== root.origin || url.pathname.indexOf(root.pathname) !== 0) return;
        var label = String(report.label || report.name || "ไฟล์แนบ").replace(/[\[\]\r\n]/g, " ");
        appendProjectMessage(project, "lead", "[" + label + "](" + url.href + ")", parseSseTs(evt.data));
      } catch (_) { /* malformed report event */ }
    });
    // A session was resumed/replaced on the desktop while this project's SSE
    // remained connected. Invalidate only this project's history request and
    // reload the newly resolved provider transcript; other projects keep
    // streaming untouched.
    on("session_changed", function (evt) {
      parseSseData(evt.data, project);
      setProjectWorking(project, false, null, true);
      lead.historyGeneration += 1;
      lead.historyLoading = null;
      lead.historyLoaded = false;
      lead.messages = [];
      lead.lastLeadAt = 0;
      if (project === visibleProject()) renderSelectedProject(true);
      loadHistory(project);
    });
    // W2a/B2: a real AskUserQuestion picker fired on the desktop — surface a
    // banner with tappable option chips instead of hanging silently; cleared
    // by the next 'lead' text event (appendMsg/appendLeadLive both call
    // hidePickerBanner). Payload is the structured
    // {prompt, options[], multiSelect} shape (server: notify.py), not the
    // generic {text} shape parseSseData understands, so it's parsed directly.
    on("blocked_on_picker", function (evt) {
      var payload = null;
      try {
        payload = JSON.parse(evt.data);
      } catch (e) {
        payload = null;
      }
      lead.picker = payload;
      if (project === visibleProject()) showPickerBanner(payload);
    });
    es.onerror = function () {
      clearTimeout(helloTimer);
      es.close();
      lead.es = null;
      lead.connected = false;
      if (project === visibleProject() && !lead.messages.length) {
        setLeadEmptyText("การเชื่อมต่อขัดข้อง — กำลังพยายามเชื่อมต่อใหม่…");
      }
      scheduleEsRetry(project);
    };
  }

  // #967 long-poll transport: POST api/lead/poll holds up to ~20 s and
  // returns the same events SSE would have pushed. Used only when the SSE
  // `hello` never arrives (proxy buffering), never as the default.
  function startLongPoll(project) {
    var lead = projectLeadState(project);
    if (!lead || lead.polling) return;
    lead.polling = true;
    lead.connected = true;
    lead.esRetries = 0;
    setOffline(false);
    var generation = lead.transportGeneration;
    var since = -1;
    var failures = 0;
    function alive() {
      return state.leadByProject[project] === lead && lead.transportGeneration === generation;
    }
    function step() {
      if (!alive()) { lead.polling = false; return; }
      apiFetch("api/lead/poll", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project: project, since: since }),
      })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (!alive()) { lead.polling = false; return; }
          failures = 0;
          var first = since < 0;
          if (data && typeof data.seq === "number") since = data.seq;
          var events = (data && Array.isArray(data.events)) ? data.events : [];
          events.forEach(function (ev) {
            if (!ev || typeof ev.event !== "string") return;
            if (ev.event === "resync") { loadHistory(project, true, false); return; }
            var fn = lead.handlers && lead.handlers[ev.event];
            if (fn) fn({ data: ev.data });
          });
          // The cursor starts "now": fill whatever landed between the last
          // history load and this first poll from history, quietly.
          if (first) loadHistory(project, true, false);
          step();
        })
        .catch(function () {
          if (!alive()) { lead.polling = false; return; }
          failures += 1;
          lead.connected = failures < 3;
          setTimeout(step, Math.min(1000 * Math.pow(2, failures), 15000));
        });
    }
    step();
  }

  function scheduleEsRetry(project) {
    var lead = projectLeadState(project);
    if (!lead || lead.esTimer) return;
    lead.esRetries += 1;
    if (lead.esRetries === ES_RETRY_WARNING_THRESHOLD + 1) {
      if (project === visibleProject()) {
        setLeadEmptyText("การเชื่อมต่อยังไม่กลับมา — ระบบจะลองใหม่อัตโนมัติ…");
      }
      appendProjectMessage(
        project,
        "sys",
        "การเชื่อมต่อ " + providerMeta(state.providersByProject[project]).name + " ขาดช่วง — กำลังลองใหม่อัตโนมัติ"
      );
    }
    // Never give up after a fixed retry count. A phone can spend minutes on
    // another network or in the background and should heal when it returns.
    var delay = Math.min(1000 * Math.pow(2, lead.esRetries), 15000);
    lead.esTimer = setTimeout(function () {
      lead.esTimer = null;
      requestTicketAndConnect(project);
    }, delay);
  }

  function stopProjectTransport(project) {
    var lead = state.leadByProject[project];
    if (!lead) return;
    // Invalidate an in-flight ticket request before clearing its marker.  A
    // late response must never resurrect a stream that was intentionally
    // stopped because its tab closed or fell outside the background limit.
    lead.transportGeneration += 1;
    if (lead.es) { lead.es.close(); lead.es = null; }
    if (lead.esTimer) { clearTimeout(lead.esTimer); lead.esTimer = null; }
    if (lead.helloTimer) { clearTimeout(lead.helloTimer); lead.helloTimer = null; }
    lead.polling = false;
    lead.ticketPending = false;
    lead.connected = false;
    lead.esRetries = 0;
  }

  function stopLeadStream(project, discard) {
    if (project) {
      stopProjectTransport(project);
      if (discard) {
        clearOptimisticWorkingTimer(state.leadByProject[project]);
        delete state.leadByProject[project];
      }
    } else {
      Object.keys(state.leadByProject).forEach(stopProjectTransport);
    }
    if (!project || project === visibleProject()) {
      state.leadWorking = false;
      hideThinking();
      hidePickerBanner();
    }
  }

  function updateControlNote() {
    var isControl = state.mode === "control";
    $("view-control-note").textContent = isControl
      ? ""
      : "โหมด view — ส่งข้อความไม่ได้ · เปิด control ได้จาก cockpit บนเดสก์ท็อป";
    $("lead-send").disabled = !isControl;
    $("lead-attach").disabled = !isControl;
    var input = $("lead-input");
    input.disabled = !isControl;
    input.placeholder = isControl
      ? "พิมพ์ถึง " + providerMeta(state.provider).name + "…"
      : "อ่านอย่างเดียว (view mode)";
    var modePill = $("status-mode");
    modePill.textContent = isControl ? "CONTROL" : "VIEW";
    modePill.classList.toggle("control", isControl);
    // Picker chips (B2) were rendered with isControl baked in at showPickerBanner
    // time — if the mode toggles while a banner is still showing (no new picker
    // event to re-render it), flip their disabled state directly instead of
    // leaving stale-enabled chips a view-mode user could still tap.
    document.querySelectorAll("#lead-picker-banner button").forEach(function (btn) {
      btn.disabled = !isControl;
    });
    updateLeadActionVisibility();
  }

  // ---------------------------------------------------------------
  // Resume / session picker (W3) — control-mode only. Lists recent Lead
  // sessions for the selected project (GET api/lead/sessions) and lets the
  // user pick one to resume (POST api/lead/resume), which closes + respawns
  // the project's Lead pane using that provider's native resume command.
  // ---------------------------------------------------------------

  function updateLeadActionVisibility() {
    var resumeBtn = $("lead-resume-btn");
    var refreshBtn = $("lead-refresh-btn");
    var inLead = state.view === "lead";
    if (resumeBtn) resumeBtn.classList.toggle("show", inLead && state.mode === "control");
    if (refreshBtn) refreshBtn.classList.toggle("show", inLead);
  }

  function resumeTimeLabel(mtime) {
    var ms = Number(mtime) * 1000;
    if (!isFinite(ms) || ms <= 0) return "";
    var d = new Date(ms);
    var hh = String(d.getHours()).padStart(2, "0");
    var mm = String(d.getMinutes()).padStart(2, "0");
    return d.toLocaleDateString() + " " + hh + ":" + mm;
  }

  function openResumeSheet() {
    var sheet = $("resume-sheet");
    var list = $("resume-sheet-list");
    if (!sheet || !list) return;
    var project = visibleProject();
    if (!project) return;
    state.resumeProject = project;
    sheet.classList.add("show");
    list.innerHTML = '<div class="resume-empty">กำลังโหลด…</div>';
    var providerLabel = $("resume-sheet-provider");
    if (providerLabel) providerLabel.textContent = "· " + providerMeta(state.providersByProject[project]).name;
    var path = "api/lead/sessions?limit=10&project=" + encodeURIComponent(project);
    apiFetch(path)
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (state.resumeProject !== project) return;
        setProvider(data && data.provider, project);
        if (providerLabel) providerLabel.textContent = "· " + providerMeta(data && data.provider).name;
        renderResumeList(Array.isArray(data && data.sessions) ? data.sessions : [], project);
      })
      .catch(function () {
        list.innerHTML = '<div class="resume-empty">โหลดรายการไม่สำเร็จ ลองใหม่</div>';
      });
  }

  function closeResumeSheet() {
    var sheet = $("resume-sheet");
    if (sheet) sheet.classList.remove("show");
    state.resumeProject = "";
    state.resumePending = false;
  }

  function renderResumeList(sessions, project) {
    var list = $("resume-sheet-list");
    if (!list) return;
    list.innerHTML = "";
    if (!sessions.length) {
      list.innerHTML = '<div class="resume-empty">ยังไม่มี session ก่อนหน้าให้ resume</div>';
      return;
    }
    sessions.forEach(function (s) {
      if (!s || typeof s.uuid !== "string") return;
      var row = document.createElement("div");
      row.className = "resume-row";
      var time = document.createElement("span");
      time.className = "resume-time";
      time.textContent = resumeTimeLabel(s.mtime);
      row.appendChild(time);
      var preview = document.createElement("span");
      preview.className = "resume-preview";
      preview.textContent = (typeof s.preview === "string" && s.preview) || "(ไม่มี preview)";
      row.appendChild(preview);
      row.addEventListener("click", function () { confirmResume(s.uuid, project, row); });
      list.appendChild(row);
    });
  }

  function confirmResume(sessionUuid, project, row) {
    if (state.resumePending || !project) return;
    if (!window.confirm("Resume session นี้? Lead pane ปัจจุบันจะถูกปิดแล้วโหลด session นี้กลับมา")) return;
    state.resumePending = true;
    if (row) row.classList.add("opening");
    var body = { session_uuid: sessionUuid, project: project };
    apiFetch("api/lead/resume", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    })
      .then(function (r) { return r.json().then(function (data) { return { status: r.status, data: data }; }); })
      .then(function (res) {
        if (res.status === 200 && res.data && res.data.ok) {
          closeResumeSheet();
          toast("กำลัง resume " + providerMeta(state.providersByProject[project]).name + " session…");
          // Reset only the resumed project's cache/transport. Other projects
          // remain connected and keep receiving messages in the background.
          stopLeadStream(project, true);
          var resumedLead = projectLeadState(project);
          var resumedMessages = Array.isArray(res.data.messages) ? res.data.messages : [];
          resumedLead.messages = [];
          resumedMessages.forEach(function (message) {
            var text = message && typeof message.text === "string" ? message.text : "";
            if (!text) return;
            var ts = message && typeof message.ts === "number" && isFinite(message.ts)
              ? message.ts
              : null;
            resumedLead.messages.push({
              kind: historyKind(message),
              text: text,
              ts: ts,
            });
          });
          resumedLead.historyLoaded = resumedLead.messages.length > 0;
          setProjectWorking(project, false, null, true);
          setProvider(res.data.provider, project);
          if (project === visibleProject()) renderSelectedProject(true);
          startLeadStream(project);
          return;
        }
        toast((res.data && res.data.msg) || "resume ไม่สำเร็จ");
      })
      .catch(function (err) {
        if (err instanceof Error && (err.message === "password_required" || err.message === "unauthorized")) return;
        toast(errMsg(err, "resume ไม่สำเร็จ ลองใหม่"));
      })
      .then(function () {
        state.resumePending = false;
        if (row) row.classList.remove("opening");
      });
  }

  $("lead-refresh-btn").addEventListener("click", function () {
    refreshProjectHistory(visibleProject(), true);
  });

  // #198 floating "new messages" affordance: tapping it jumps to the
  // bottom; the log itself also hides it the instant the user scrolls back
  // down on their own, without waiting for the next message to arrive.
  $("new-msg-btn").addEventListener("click", function () {
    scrollToBottom($("lead-log"));
  });
  $("lead-log").addEventListener("scroll", function () {
    if (isPinnedToBottom(this)) hideNewMessagesButton();
  });
  $("lead-resume-btn").addEventListener("click", openResumeSheet);
  $("resume-sheet-close").addEventListener("click", closeResumeSheet);
  $("resume-sheet").addEventListener("click", function (evt) {
    if (evt.target === $("resume-sheet")) closeResumeSheet();
  });

  $("lead-attach").addEventListener("click", function () {
    if (state.mode === "control") $("lead-image-input").click();
  });
  $("lead-image-input").addEventListener("change", function () {
    var file = this.files && this.files[0];
    this.value = "";
    if (file) sendLeadImage(file);
  });

  $("lead-composer").addEventListener("submit", function (evt) {
    evt.preventDefault();
    // View-mode is read-only: never optimistically echo a `me` bubble that a
    // control-gated backend will reject — a stale/async mode or programmatic
    // submit could otherwise make a view-only remote look like it accepted a
    // command (codex x-check).
    if (state.mode !== "control") return;
    var input = $("lead-input");
    if (input.disabled) return;
    var text = input.value.trim();
    if (!text) return;
    input.value = "";
    autosizeInput();
    sendLeadMessage(text);
  });

  var leadInput = $("lead-input");
  function autosizeInput() {
    leadInput.style.height = "auto";
    leadInput.style.height = Math.min(leadInput.scrollHeight, 100) + "px";
  }
  leadInput.addEventListener("input", autosizeInput);
  leadInput.addEventListener("keydown", function (evt) {
    if (evt.key === "Enter" && !evt.shiftKey) {
      evt.preventDefault();
      $("lead-composer").dispatchEvent(new Event("submit", { cancelable: true }));
    }
  });

  // ---------------------------------------------------------------
  // Pulse
  // ---------------------------------------------------------------

  function startPulsePolling() {
    fetchPulse();
    stopPulsePolling();
    state.pulseTimer = setInterval(fetchPulse, 5000);
    startUpdatePolling();
  }

  // ---------------------------------------------------------------
  // Cockpit update (GET/POST api/update) — the desktop update button,
  // reachable from the phone. GET is view-safe; POST needs control mode.
  // An older cockpit answers 404: the banner simply never shows.
  // ---------------------------------------------------------------

  var updateState = { timer: null, busy: false, from: "" };
  var UPDATE_POLL_MS = 5 * 60 * 1000;
  var UPDATE_BUSY_POLL_MS = 5000;

  function renderUpdateBanner(data) {
    var btn = $("update-banner");
    if (!btn) return;
    var busy = !!(data && data.busy);
    if (updateState.busy && data && !busy && !data.error && data.current !== updateState.from) {
      toast("อัปเดตเป็น v" + data.current + " แล้ว");
    }
    updateState.busy = busy;
    if (!data || !data.supported || (!data.available && !busy && !data.error)) {
      btn.classList.remove("show");
      return;
    }
    btn.classList.add("show");
    btn.classList.toggle("error", !busy && !!data.error);
    btn.disabled = busy || state.mode !== "control";
    if (busy) btn.textContent = "กำลังอัปเดต cockpit… เสร็จแล้วจะเริ่มใหม่เอง";
    else if (data.error) btn.textContent = "อัปเดตไม่สำเร็จ — แตะเพื่อลองใหม่ (v" + data.latest + ")";
    else if (state.mode !== "control") btn.textContent = "มี cockpit v" + data.latest + " — อัปเดตได้ในโหมด CONTROL";
    else btn.textContent = "มี cockpit v" + data.latest + " (ตอนนี้ v" + data.current + ") — แตะเพื่ออัปเดต";
    btn.dataset.latest = data.latest || "";
    btn.dataset.current = data.current || "";
  }

  function fetchUpdateStatus() {
    apiFetch("api/update")
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(renderUpdateBanner)
      .catch(function () { /* restarting or offline — the next tick retries */ });
  }

  function startUpdatePolling(fast) {
    if (updateState.timer) clearInterval(updateState.timer);
    fetchUpdateStatus();
    updateState.timer = setInterval(function () {
      fetchUpdateStatus();
      if (fast && !updateState.busy) startUpdatePolling(false);
    }, fast ? UPDATE_BUSY_POLL_MS : UPDATE_POLL_MS);
  }

  function onUpdateBannerClick() {
    var btn = $("update-banner");
    var latest = btn.dataset.latest;
    if (!window.confirm("อัปเดต cockpit เป็น v" + latest + " ?\n\ncockpit จะเริ่มใหม่เอง งานของ pane ที่กำลังทำจะหยุดชั่วคราวแล้วทีมกลับมาต่อ")) return;
    updateState.from = btn.dataset.current || "";
    btn.disabled = true;
    apiFetch("api/update", { method: "POST" })
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
      .then(function (res) {
        if (!res.ok) { toast((res.d && res.d.msg) || "เริ่มอัปเดตไม่ได้"); fetchUpdateStatus(); return; }
        renderUpdateBanner(res.d);
        startUpdatePolling(true);
      })
      .catch(function () { toast("เริ่มอัปเดตไม่ได้ — เชื่อมต่อ cockpit ไม่สำเร็จ"); fetchUpdateStatus(); });
  }

  if ($("update-banner")) $("update-banner").addEventListener("click", onUpdateBannerClick);

  function stopPulsePolling() {
    if (state.pulseTimer) { clearInterval(state.pulseTimer); state.pulseTimer = null; }
  }

  var ROLE_COLORS = {
    frontend: "#38bdf8",
    backend: "#a78bfa",
    mobile: "#fb923c",
    devops: "#f472b6",
    qa: "#4ade80",
    reviewer: "#facc15",
    critic: "#f87171",
    codex: "#93c5fd",
    gemini: "#67e8f9",
    designer: "#f0abfc",
    tester: "#a3e635",
  };

  function roleColor(role) {
    var base = String(role || "").split("#")[0].toLowerCase();
    return ROLE_COLORS[base] || "var(--accent)";
  }

  function fmtRuntime(sec) {
    sec = Math.max(0, Math.floor(Number(sec) || 0));
    var m = Math.floor(sec / 60);
    var s = sec % 60;
    return m + ":" + (s < 10 ? "0" : "") + s;
  }

  function fetchPulse() {
    var path = "api/activity";
    apiFetch(path)
      .then(function (r) { return r.json(); })
      .then(function (data) {
        // tolerant: unknown/missing fields are skipped, never break the view.
        var projects = (data && Array.isArray(data.projects)) ? data.projects : [];
        renderPulse(projects);
      })
      .catch(function () { /* keep last known value on transient failure */ });
  }

  // #103 (2026-08-31): `context` is the optional {prompt, limit, pct, status}
  // block /api/activity's DATA-MIN summary carries — see remote/api.py's
  // `_pane_context`. Omitted/None (a pane whose provider never armed the
  // token meter, or hasn't resolved a session yet) renders nothing extra;
  // "unsupported" (a provider confirmed to carry no token data) renders a
  // muted "n/a" rather than staying silent, mirroring the cockpit pane
  // header's own badge treatment for the same status.
  function makeContextChip(context) {
    if (!context || !context.status) return null;
    var el = document.createElement("span");
    el.className = "role-chip-ctx";
    if (context.status === "ok" && typeof context.pct === "number") {
      el.textContent = context.pct + "%";
      if (context.pct >= 95) el.classList.add("danger");
      else if (context.pct >= 80) el.classList.add("warn");
    } else if (context.status === "unsupported") {
      el.textContent = "n/a";
      el.classList.add("muted");
    } else {
      return null; // "no_data" — first turn hasn't landed yet, nothing to show
    }
    return el;
  }

  function makeRoleChip(role, runtimeSec, idle, provider, context) {
    var chip = document.createElement("div");
    chip.className = "role-chip" + (idle ? " idle" : "");
    chip.style.setProperty("--role-color", provider ? providerMeta(provider).color : roleColor(role));

    var name = document.createElement("span");
    name.className = "role-chip-name";
    name.textContent = provider
      ? (role === "lead" ? providerIdentity(provider) : String(role) + " · " + providerIdentity(provider))
      : String(role);
    chip.appendChild(name);

    var badge = document.createElement("span");
    badge.className = "role-chip-time";
    badge.textContent = idle ? "idle" : fmtRuntime(runtimeSec);
    chip.appendChild(badge);

    var ctxChip = makeContextChip(context);
    if (ctxChip) chip.appendChild(ctxChip);

    return chip;
  }

  function renderPulse(projects) {
    var wrap = $("pulse-list");
    if (!wrap) return;
    wrap.innerHTML = "";

    // #200: `roles` now lists every open teammate pane (working or idle),
    // not just working ones — so the headline count is `working` (spinner
    // chips) counted separately from `visible` (any card worth drawing,
    // working or idle). An idle-only project still earns a card: the point
    // of Pulse is to show what's *open*, not only what's mid-task.
    var totalWorking = 0;
    var visible = 0;
    projects.forEach(function (p) {
      if (!p) return;
      if (p.lead && p.lead.provider) setProvider(p.lead.provider, p.project);
      var roles = Array.isArray(p.roles) ? p.roles : [];
      var roleCount = roles.length;
      roles.forEach(function (r) {
        if (r && r.state === "working") totalWorking += 1;
      });
      if (p.lead && p.lead.state === "working") totalWorking += 1;
      if (p.lead || roleCount) visible += 1;
    });

    if (!projects.length || visible === 0) {
      var empty = document.createElement("div");
      empty.className = "pulse-empty";
      empty.innerHTML = '<span class="icon">🌙</span><span class="text">ไม่มี pane เปิดอยู่</span>';
      wrap.appendChild(empty);
      $("pulse-count").textContent = "0 ตำแหน่งกำลังทำงาน";
      return;
    }

    $("pulse-count").textContent =
      totalWorking > 0
        ? totalWorking + " ตำแหน่งกำลังทำงาน"
        : providerMeta(state.provider).name + " ว่าง";

    projects.forEach(function (p) {
      if (!p || !p.project) return;
      var roles = Array.isArray(p.roles) ? p.roles : [];
      if (!roles.length && !p.lead) return;
      var card = document.createElement("div");
      card.className = "pulse-card";

      var header = document.createElement("div");
      header.className = "pulse-card-header";
      header.textContent = String(p.project);
      card.appendChild(header);

      var chips = document.createElement("div");
      chips.className = "pulse-chips";

      if (p.lead && p.lead.state) {
        chips.appendChild(makeRoleChip("lead", p.lead.runtime_sec, p.lead.state !== "working", p.lead.provider, p.lead.context));
      }
      roles.forEach(function (r) {
        if (!r || !r.role) return;
        chips.appendChild(makeRoleChip(r.role, r.runtime_sec, r.state !== "working", r.provider, r.context));
      });
      card.appendChild(chips);

      wrap.appendChild(card);
    });
  }

  // ---------------------------------------------------------------
  // Usage page (bottom-nav tab) — two sub-tabs:
  //  - "เหลือ" (remaining): per-provider quota/rate-limit cards, same shape
  //    as the pre-#507 usage-chip drawer. Reads GET /api/usage only, which
  //    itself only reads provider_usage's background-poller cache (see
  //    remote/api.py usage()). Never triggers a live provider fetch from
  //    the phone — a widely-spaced poll here would otherwise become an
  //    extra hit against a rate-limited provider endpoint. Missing numbers
  //    stay "—", never 0% (docs/audit/2026-08-13-provider-usage-impl.md).
  //  - "ภาพรวม" (overview): aggregate turns/tokens per provider over the
  //    default 7-day window, reading GET /api/usage/history (view-mode-safe,
  //    refresh=False — never writes/prunes the ledger, see remote/api.py
  //    usage_history()). No range picker / sparkline — a simpler summary
  //    than the desktop Settings > Usage page.
  // ---------------------------------------------------------------

  var USAGE_POLL_MS = 5 * 60 * 1000; // deliberately sparse — see note above
  var USAGE_WARN_PCT = 75;
  var USAGE_DANGER_PCT = 90;
  var usageState = { data: null, timer: null, cockpitVersion: null };

  function fmtPct(v) {
    return Math.round(v) + "%";
  }

  function fmtResetsAt(iso) {
    var d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    var diffMs = d.getTime() - Date.now();
    if (diffMs <= 0) return "รีเซ็ตแล้ว";
    var mins = Math.round(diffMs / 60000);
    if (mins < 60) return "รีเซ็ตใน " + mins + " นาที";
    var hrs = Math.round(mins / 60);
    if (hrs < 48) return "รีเซ็ตใน " + hrs + " ชม.";
    return "รีเซ็ตใน " + Math.round(hrs / 24) + " วัน";
  }

  function fmtAge(iso) {
    var d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    var diffMs = Math.max(0, Date.now() - d.getTime());
    var mins = Math.round(diffMs / 60000);
    if (mins < 1) return "อัปเดตล่าสุด";
    if (mins < 60) return "อัปเดตเมื่อ " + mins + " นาทีก่อน";
    var hrs = Math.round(mins / 60);
    if (hrs < 48) return "อัปเดตเมื่อ " + hrs + " ชม.ก่อน";
    var days = Math.round(hrs / 24);
    if (days < 60) return "อัปเดตเมื่อ " + days + " วันก่อน";
    return "อัปเดตเมื่อ ~" + Math.round(days / 30) + " เดือนก่อน";
  }

  // #204: each provider's rolling quota periods (claude's five_hour/
  // seven_day/seven_day_sonnet, codex's primary/secondary weekly window).
  // Unrecognized names still render — fall back to the raw name rather than
  // dropping a window the backend didn't silently swallow (see provider_usage
  // module docstring: "never drop a window quietly").
  var USAGE_WINDOW_LABELS = {
    five_hour: "5 ชม.",
    seven_day: "7 วัน",
    seven_day_sonnet: "7 วัน (Sonnet)",
    primary: "หลัก",
    secondary: "รายสัปดาห์",
    quota: "โควต้า",
  };

  function buildUsageWindowRow(w) {
    var row = document.createElement("div");
    row.className = "usage-window-row";

    var head = document.createElement("div");
    head.className = "usage-window-row-head";
    var label = document.createElement("span");
    label.className = "usage-window-label";
    label.textContent = USAGE_WINDOW_LABELS[w.name] || w.name;
    head.appendChild(label);

    // Missing utilization for a window that DOES exist on this provider
    // renders "—", never a fabricated 0% (see provider_usage module
    // docstring's own contract, mirrored here).
    var hasPct = typeof w.utilization === "number";
    var pctEl = document.createElement("span");
    pctEl.className = "usage-window-pct" + (hasPct
      ? (w.utilization >= USAGE_DANGER_PCT ? " danger" : w.utilization >= USAGE_WARN_PCT ? " warn" : "")
      : " unknown");
    pctEl.textContent = hasPct ? fmtPct(w.utilization) : "—";
    head.appendChild(pctEl);
    row.appendChild(head);

    if (hasPct) {
      var track = document.createElement("div");
      track.className = "usage-window-bar-track";
      var fill = document.createElement("div");
      fill.className = "usage-window-bar-fill" +
        (w.utilization >= USAGE_DANGER_PCT ? " danger" : w.utilization >= USAGE_WARN_PCT ? " warn" : "");
      fill.style.width = Math.max(0, Math.min(100, w.utilization)) + "%";
      track.appendChild(fill);
      row.appendChild(track);
    }

    if (w.resets_at) {
      var resetLabel = fmtResetsAt(w.resets_at);
      if (resetLabel) {
        var reset = document.createElement("div");
        reset.className = "usage-window-reset";
        reset.textContent = resetLabel;
        row.appendChild(reset);
      }
    }
    return row;
  }

  // One account block inside its provider zone (buildUsageZone). The zone
  // header already names the provider, so the block's own head carries the
  // account (email) instead — same layout as the desktop meter popup.
  function buildUsageCard(p) {
    var card = document.createElement("div");
    card.className = "usage-acct" + (p.status === "unsupported" ? " unsupported" : "");

    var head = document.createElement("div");
    head.className = "usage-card-head";

    var left = document.createElement("div");
    if (p.account) {
      var nameEl = document.createElement("div");
      nameEl.className = "usage-card-name";
      nameEl.textContent = p.account;
      left.appendChild(nameEl);
    }
    if (p.plan) {
      var planEl = document.createElement("div");
      planEl.className = "usage-card-plan";
      planEl.textContent = p.plan;
      left.appendChild(planEl);
    }
    head.appendChild(left);

    // A quota-percentage meter only ever applies to active/stale reads with a
    // real number — opencode's spend field must never render here (design
    // contract: self-tallied spend is not quota and must stay visually
    // distinct, never a blended % bar). When the provider carries multiple
    // rolling windows (#204), each one gets its own row below instead of one
    // headline number here, so the same figure never shows twice.
    var isLive = p.status === "active" || p.status === "stale";
    // Claude's per-account rows carry their windows in raw_data (the
    // desktop meter reads the same field) — fall back to it.
    var rawWindows = p.raw_data && Array.isArray(p.raw_data.windows) ? p.raw_data.windows : null;
    if (!(Array.isArray(p.windows) && p.windows.length) && rawWindows) p.windows = rawWindows;
    var hasWindows = isLive && Array.isArray(p.windows) && p.windows.length > 0;
    var hasPct = isLive && !hasWindows && typeof p.utilization === "number";
    var pctEl = document.createElement("div");
    pctEl.className = "usage-card-pct";
    if (hasPct) {
      pctEl.textContent = fmtPct(p.utilization);
      pctEl.style.color = p.utilization >= USAGE_DANGER_PCT ? "var(--danger)"
        : p.utilization >= USAGE_WARN_PCT ? "var(--work)" : "var(--fg)";
    } else if (!hasWindows) {
      pctEl.textContent = "—";
      pctEl.style.color = "var(--faint)";
    }
    if (!hasWindows) head.appendChild(pctEl);
    // No account, no plan and no number → the zone header already says it
    // all; skip an empty head row holding a lone "—".
    if (p.account || p.plan || hasPct) card.appendChild(head);

    if (hasPct) {
      var track = document.createElement("div");
      track.className = "usage-bar-track";
      var fill = document.createElement("div");
      fill.className = "usage-bar-fill" +
        (p.utilization >= USAGE_DANGER_PCT ? " danger" : p.utilization >= USAGE_WARN_PCT ? " warn" : "");
      fill.style.width = Math.max(0, Math.min(100, p.utilization)) + "%";
      track.appendChild(fill);
      card.appendChild(track);
    }

    if (hasWindows) {
      var windowsWrap = document.createElement("div");
      windowsWrap.className = "usage-windows";
      p.windows.forEach(function (w) {
        if (!w || !w.name) return;
        windowsWrap.appendChild(buildUsageWindowRow(w));
      });
      card.appendChild(windowsWrap);
    }

    var metaBits = [];
    if (hasPct && p.resets_at) {
      var resetLabel = fmtResetsAt(p.resets_at);
      if (resetLabel) metaBits.push(resetLabel);
    }
    if (p.fetched_at) {
      var ageLabel = fmtAge(p.fetched_at);
      if (ageLabel) metaBits.push(ageLabel);
    }
    if (metaBits.length || p.status === "stale") {
      var metaLine = document.createElement("div");
      metaLine.className = "usage-card-meta";
      if (metaBits.length) metaLine.appendChild(document.createTextNode(metaBits.join(" · ")));
      if (p.status === "stale") {
        if (metaBits.length) metaLine.appendChild(document.createTextNode(" · "));
        var tag = document.createElement("span");
        tag.className = "stale-tag";
        tag.textContent = "ข้อมูลอาจไม่ใหม่";
        metaLine.appendChild(tag);
      }
      card.appendChild(metaLine);
    }

    var note = document.createElement("div");
    note.className = "usage-card-note";
    var noteText = "";
    if (p.status === "loading") {
      noteText = "กำลังโหลด…";
    } else if (p.status === "unsupported") {
      noteText = p.error || "provider นี้ยังไม่มีข้อมูล usage ให้ดู";
    } else if (p.status === "error") {
      // #454: `p.error` is already a short, human sentence (cause + fix,
      // e.g. "codex: login หมดอายุ ... รัน codex login ใหม่") — never a raw
      // subprocess/HTTP error body. The raw text (if any) rides in
      // `p.detail`, tucked inside a collapsed <details> so it never crowds
      // out the actionable line by default.
      noteText = p.error || "ดึงข้อมูลไม่สำเร็จ";
    } else if (p.status === "stale" && p.error) {
      // #423: a stale snapshot ships WHY it is stale (gemini: agy never
      // writes the Antigravity quota cache, only the desktop app does) —
      // without this line the card read as a broken clock ("~6 เดือนก่อน").
      noteText = p.error;
    } else if (p.provider === "opencode" && p.spend) {
      var s = p.spend;
      var cost = typeof s.cost_usd === "number" ? "$" + s.cost_usd.toFixed(2) : "—";
      noteText = "ยอดที่ opencode นับเอง (ไม่ใช่โควต้า): " + cost + " · " +
        (Number(s.input_tokens) || 0).toLocaleString() + " in / " +
        (Number(s.output_tokens) || 0).toLocaleString() + " out tokens · " +
        (Number(s.message_count) || 0) + " ข้อความ";
    } else if (p.provider === "claude" && (hasPct || hasWindows)) {
      noteText = "ตัวเลขของทั้งบัญชี ไม่ใช่ของ pane นี้เพียงตัวเดียว";
    }
    if (noteText) {
      note.textContent = noteText;
      card.appendChild(note);
    }

    // #454: raw error text (subprocess stderr, an HTTP body) only ever goes
    // in this collapsed section — never in `noteText` above, which must
    // stay a short actionable sentence a phone user can read at a glance.
    if (p.status === "error" && p.detail) {
      var details = document.createElement("details");
      details.className = "usage-card-detail";
      var summary = document.createElement("summary");
      summary.textContent = "รายละเอียด";
      details.appendChild(summary);
      var detailBody = document.createElement("div");
      detailBody.className = "usage-card-detail-body";
      detailBody.textContent = p.detail;
      details.appendChild(detailBody);
      card.appendChild(details);
    }

    return card;
  }

  function renderUsageRemaining() {
    var list = $("usage-remaining-list");
    if (!list) return;
    var providers = usageState.data;
    list.innerHTML = "";
    if (!providers) {
      list.innerHTML = '<div class="resume-empty">กำลังโหลด…</div>';
      return;
    }
    if (!providers.length) {
      list.innerHTML = '<div class="resume-empty">ไม่มีข้อมูล usage</div>';
      return;
    }
    // Group every account under its provider, in the order the cockpit
    // sends them (claude, codex, gemini, opencode, cursor).
    var zones = [];
    var byProvider = {};
    providers.forEach(function (p) {
      if (!p || !p.provider) return;
      if (!byProvider[p.provider]) {
        byProvider[p.provider] = [];
        zones.push(p.provider);
      }
      byProvider[p.provider].push(p);
    });
    zones.forEach(function (name) {
      list.appendChild(buildUsageZone(name, byProvider[name]));
    });
  }

  function buildUsageZone(provider, rows) {
    var meta = providerMeta(provider);
    var zone = document.createElement("div");
    zone.className = "usage-card usage-zone";
    var head = document.createElement("div");
    head.className = "usage-zone-head";
    var title = document.createElement("div");
    title.className = "usage-zone-title";
    // "Codex", not the app-wide "OpenAI" — match the desktop meter's zones.
    title.textContent = meta.logo + " " + (provider === "codex" ? "Codex" : meta.name);
    head.appendChild(title);
    if (rows.length > 1) {
      var count = document.createElement("div");
      count.className = "usage-card-plan";
      count.textContent = rows.length + " บัญชี";
      head.appendChild(count);
    }
    zone.appendChild(head);
    rows.forEach(function (p) {
      zone.appendChild(buildUsageCard(p));
    });
    return zone;
  }

  // #192: the phone previously had no way to tell it was talking to an old
  // cockpit build — surfaced here since the PWA already polls /api/usage on
  // this interval, no extra request.
  var USAGE_CAPTION_BASE = "อัปเดตจากค่าที่ cockpit บนเดสก์ท็อปดึงมาแล้ว — ไม่ยิงขอเพิ่มจาก provider";

  function renderUsageRemainingCaption() {
    var caption = $("usage-remaining-caption");
    if (!caption) return;
    caption.textContent = usageState.cockpitVersion
      ? USAGE_CAPTION_BASE + " · cockpit v" + usageState.cockpitVersion
      : USAGE_CAPTION_BASE;
  }

  function fetchUsage() {
    apiFetch("api/usage")
      .then(function (r) { return r.json(); })
      .then(function (data) {
        usageState.data = Array.isArray(data && data.providers) ? data.providers : [];
        usageState.cockpitVersion = typeof (data && data.cockpit_version) === "string" ? data.cockpit_version : null;
        renderUsageRemaining();
        renderUsageRemainingCaption();
      })
      .catch(function () { /* keep last known snapshot — offline banner already covers this */ });
  }

  function startUsagePolling() {
    fetchUsage();
    stopUsagePolling();
    usageState.timer = setInterval(fetchUsage, USAGE_POLL_MS);
  }

  function stopUsagePolling() {
    if (usageState.timer) { clearInterval(usageState.timer); usageState.timer = null; }
  }

  // ---- "ภาพรวม" (overview) sub-tab: aggregate turns/tokens per provider,
  // grouped from the flat provider/account/model rows GET /api/usage/history
  // returns for its default (7-day) window. Fetched fresh each time the
  // sub-tab opens — the endpoint is a cheap ledger read (refresh=False), not
  // a live provider hit, same data-minimization spirit as fetchUsage above.
  var usageOverviewState = { loading: false };

  function fmtTokenCount(n) {
    n = Number(n) || 0;
    if (n >= 1e6) return (n / 1e6).toFixed(1) + "M";
    if (n >= 1e3) return (n / 1e3).toFixed(1) + "K";
    return String(n);
  }

  function buildUsageOverviewProviderCard(provider, rows) {
    var meta = providerMeta(provider);
    var card = document.createElement("div");
    card.className = "usage-card";

    var head = document.createElement("div");
    head.className = "usage-card-head";
    var nameEl = document.createElement("div");
    nameEl.className = "usage-card-name";
    nameEl.textContent = meta.logo + " " + meta.name;
    head.appendChild(nameEl);

    var totals = { turns: 0, input: 0, output: 0, total: 0 };
    rows.forEach(function (r) {
      totals.turns += Number(r.turns) || 0;
      totals.input += Number(r.input) || 0;
      totals.output += Number(r.output) || 0;
      totals.total += Number(r.total) || 0;
    });

    var totalEl = document.createElement("div");
    totalEl.className = "usage-card-pct";
    totalEl.style.color = "var(--fg)";
    totalEl.textContent = fmtTokenCount(totals.total);
    head.appendChild(totalEl);
    card.appendChild(head);

    var metaLine = document.createElement("div");
    metaLine.className = "usage-card-meta";
    metaLine.textContent = totals.turns.toLocaleString() + " turns · " +
      fmtTokenCount(totals.input) + " in / " + fmtTokenCount(totals.output) + " out tokens";
    card.appendChild(metaLine);

    return card;
  }

  function renderUsageOverview(result) {
    var list = $("usage-overview-list");
    var rangeEl = $("usage-overview-range");
    if (!list) return;
    list.innerHTML = "";
    if (rangeEl) {
      rangeEl.textContent = result && result.start && result.end
        ? "ช่วง " + result.start + " – " + result.end
        : "";
    }
    var rows = (result && Array.isArray(result.rows)) ? result.rows : [];
    var byProvider = {};
    var order = [];
    rows.forEach(function (r) {
      if (!r || !r.provider) return;
      if (!byProvider[r.provider]) { byProvider[r.provider] = []; order.push(r.provider); }
      byProvider[r.provider].push(r);
    });
    if (!order.length) {
      var empty = document.createElement("div");
      empty.className = "resume-empty";
      empty.textContent = "ไม่มีข้อมูล usage ในช่วงนี้";
      list.appendChild(empty);
    } else {
      order.forEach(function (provider) {
        list.appendChild(buildUsageOverviewProviderCard(provider, byProvider[provider]));
      });
    }
    var uncountable = (result && Array.isArray(result.uncountable)) ? result.uncountable : [];
    uncountable.forEach(function (u) {
      if (!u || !u.provider) return;
      var meta = providerMeta(u.provider);
      var note = document.createElement("div");
      note.className = "usage-card-note";
      note.textContent = meta.logo + " " + meta.name + " — นับไม่ได้ (" + (u.reason || "") + ")";
      list.appendChild(note);
    });
  }

  function fetchUsageOverview() {
    if (usageOverviewState.loading) return;
    usageOverviewState.loading = true;
    var list = $("usage-overview-list");
    if (list && !list.childNodes.length) list.innerHTML = '<div class="resume-empty">กำลังโหลด…</div>';
    apiFetch("api/usage/history")
      .then(function (r) { return r.json(); })
      .then(function (data) {
        usageOverviewState.loading = false;
        renderUsageOverview(data);
      })
      .catch(function () {
        usageOverviewState.loading = false;
        var el = $("usage-overview-list");
        if (el) el.innerHTML = '<div class="resume-empty">โหลดภาพรวมไม่สำเร็จ</div>';
      });
  }

  function switchUsageTab(tab) {
    state.usageTab = tab;
    document.querySelectorAll(".usage-subtab-btn").forEach(function (b) {
      b.classList.toggle("active", b.dataset.usageTab === tab);
    });
    var remainingPanel = $("usage-tab-remaining");
    var overviewPanel = $("usage-tab-overview");
    if (remainingPanel) remainingPanel.classList.toggle("active", tab === "remaining");
    if (overviewPanel) overviewPanel.classList.toggle("active", tab === "overview");
    if (tab === "remaining") {
      startUsagePolling();
    } else {
      stopUsagePolling();
      fetchUsageOverview();
    }
  }

  document.querySelectorAll(".usage-subtab-btn").forEach(function (btn) {
    btn.addEventListener("click", function () { switchUsageTab(btn.dataset.usageTab); });
  });

  // ---------------------------------------------------------------
  // Service worker
  // ---------------------------------------------------------------

  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("sw.js").catch(function () {});
    });
  }

  // Mobile browsers suspend EventSource while backgrounded. SSE does not
  // replay missed output, so refresh every warm project once on return while
  // preserving the fast no-request path for ordinary project switching.
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) {
      state.backgroundedAt = Date.now();
      return;
    }
    if (state.backgroundedAt && Date.now() - state.backgroundedAt >= 30000) {
      refreshOpenProjectHistories();
    }
    state.backgroundedAt = 0;
  });

  // ---------------------------------------------------------------
  // Init
  // ---------------------------------------------------------------

  function enterAuthenticatedApp() {
    showApp();
    fetchProjectsAndMode()
      .catch(function () { /* stay in view mode assumption */ });
  }

  function init() {
    wireLightbox();
    // No token: either never paired, or the cockpit runs URL-only access
    // (plain https://host/<secret>/ link, no #token=). Ask /api/bootstrap
    // first — a URL-only cockpit answers 200 {url_only:true} without a
    // bearer; a token cockpit answers a bare 404 and we fall to pairing.
    var tokenless = !state.token;
    // Check the optional password gate before opening history, SSE and project
    // requests. Previously all three raced ahead and produced expected 403s
    // on every reload before the password prompt appeared.
    apiFetch("api/bootstrap")
      .then(function (r) {
        if (tokenless && !r.ok) throw new Error("no_token");
        return r.json();
      })
      .then(function (data) {
        state.urlOnly = !!(data && data.url_only);
        if (tokenless && !state.urlOnly) {
          showPairing();
          return;
        }
        if (data && data.password_required) {
          showPasswordPrompt();
          return;
        }
        enterAuthenticatedApp();
      })
      .catch(function (err) {
        if (tokenless) {
          showPairing();
          return;
        }
        // forgetToken() already switched to pairing on an auth 404. Keep the
        // normal retry behavior for a transient network failure.
        //
        // Not an auth bypass: `state.token` only decides which client-side
        // *view* renders (app shell vs. pairing screen) — no data and no
        // privileged action lives behind it. `enterAuthenticatedApp()` only
        // toggles CSS/DOM state and kicks off `apiFetch()` calls, and every
        // one of those is independently re-checked server-side (bearer
        // token + optional password session, see `http_server.py`'s
        // `_check_bearer`/`_check_password_gate`) on every request — a
        // forged/stale `state.token` here just means those later fetches
        // 404/403 and bounce back to pairing, same as today.
        if (state.token) enterAuthenticatedApp(); // codeql[js/user-controlled-bypass]
      });
  }

  init();
})();
