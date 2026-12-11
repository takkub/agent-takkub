/* Office 3D view: the real team as characters in a small office.
   Loaded lazily by chrome.js the first time the 3D view is entered, after
   ../vendor/three/{three.min.js,OrbitControls.js}. Data arrives with the normal
   state push (S.office) — nothing here polls. Room geometry comes from the
   owner's prototype; characters, binding and lifecycle are the cockpit's. */
(function () {
'use strict';
var DISPOSE_AFTER_MS = 5 * 60 * 1000;
var FRAME_MS = 1000 / 60;   // 30 read as choppy on the owner's machine; a frame costs ~8 ms there
var hooks = {};          // set by chrome.js: onTerminal(role), onFail(message)
var world = null;        // everything WebGL; null = nothing allocated
var PIP = !!window.OFFICE_PIP;   // the small corner view: 30 fps, 1x, no controls
var host = null, card = null, last = null, rafId = 0, disposeTimer = 0, building = 0;

// ── permanent frame meter: summary to events.log every 10 s in 3D ──
var PERF_MS = 10000, perf = newPerf();
function newPerf() { return { since: 0, prev: 0, gaps: [], frame: [], applyMax: 0, chromeMax: 0, pushes: 0, warps: 0, warpWhy: [] }; }
function warp(role, cause) {
  perf.warps++;
  if (perf.warpWhy.length < 8) perf.warpWhy.push(role + ':' + cause);
}
function round1(n) { return Math.round(n * 10) / 10; }
function pct(list, p) { return list.length ? round1(list[Math.floor((list.length - 1) * p)]) : 0; }
function perfSummary() {
  var g = perf.gaps.sort(function (a, b) { return a - b; }), f = perf.frame.sort(function (a, b) { return a - b; });
  return {
    frames: f.length, gap_p50: pct(g, 0.5), gap_p95: pct(g, 0.95), gap_max: pct(g, 1),
    gaps_over_100ms: g.filter(function (x) { return x > 100; }).length,
    frame_ms_p95: pct(f, 0.95), apply_ms_max: round1(perf.applyMax), chrome_render_ms_max: round1(perf.chromeMax),
    pushes: perf.pushes, warps: perf.warps, warp_why: perf.warpWhy.join(', ')
  };
}
function meter(ms) {  // called for every frame that is drawn
  if (perf.prev) perf.gaps.push(ms - perf.prev);
  perf.prev = ms;
  var t = performance.now();
  world.frame(ms);
  perf.frame.push(performance.now() - t);
  if (!perf.since) perf.since = ms;
  else if (ms - perf.since >= PERF_MS) {
    if (hooks.onPerf) hooks.onPerf(perfSummary());
    perf = newPerf();
    perf.since = perf.prev = ms;
  }
}

function createWorld(container) {
  var scene = new THREE.Scene();
  var camera = new THREE.PerspectiveCamera(46, 1, 0.1, 140);
  var renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'low-power' });
  // no GPU (SwiftShader & co) = every pixel on the CPU: no shadows, 1x, 20 fps
  var gl = renderer.getContext(), dbg = gl.getExtension('WEBGL_debug_renderer_info');
  var gpu = String(gl.getParameter(dbg ? dbg.UNMASKED_RENDERER_WEBGL : gl.RENDERER));
  var software = /swiftshader|llvmpipe|software|basic render/i.test(gpu);
  renderer.setPixelRatio(software || PIP ? 1 : Math.min(window.devicePixelRatio || 1, 1.5));
  renderer.shadowMap.enabled = !software;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.08;
  container.appendChild(renderer.domElement);
  var controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.07;
  controls.maxPolarAngle = Math.PI / 2 - 0.05;
  controls.minDistance = 2.6;
  controls.maxDistance = 36;
  function resetCamera() {
    camera.position.set(-1.0, 8.6, 11.4);
    controls.target.set(-1.0, 0.4, 1.2);
    controls.update();
  }
  resetCamera();
  var screens = {};          // role -> desk screen texture
  var tvData = { panes: 0, running: 0, pending: 0, quota: '—' };
  var tvObj = null;
        // ==========================================
        // 3. PROCEDURAL TEXTURES
        // ==========================================
        // Bright glossy 60x60cm white ceramic tile floor
        function createCeramicTileTexture() {
            const canvas = document.createElement('canvas');
            canvas.width = 512;
            canvas.height = 512;
            const ctx = canvas.getContext('2d');

            ctx.fillStyle = '#f3f5f8';
            ctx.fillRect(0, 0, 512, 512);

            const tiles = 4;
            const size = 512 / tiles;
            for (let x = 0; x < tiles; x++) {
                for (let y = 0; y < tiles; y++) {
                    const shade = 242 + ((x * 7 + y * 13) % 7);
                    ctx.fillStyle = `rgb(${shade}, ${shade + 1}, ${shade + 3})`;
                    ctx.fillRect(x * size + 1.5, y * size + 1.5, size - 3, size - 3);
                }
            }

            // Subtle grout lines
            ctx.strokeStyle = 'rgba(148, 163, 184, 0.32)';
            ctx.lineWidth = 2;
            for (let i = 0; i <= tiles; i++) {
                ctx.beginPath();
                ctx.moveTo(i * size, 0);
                ctx.lineTo(i * size, 512);
                ctx.stroke();

                ctx.beginPath();
                ctx.moveTo(0, i * size);
                ctx.lineTo(512, i * size);
                ctx.stroke();
            }

            const tex = new THREE.CanvasTexture(canvas);
            tex.wrapS = THREE.RepeatWrapping;
            tex.wrapT = THREE.RepeatWrapping;
            tex.repeat.set(5, 4.5);
            tex.colorSpace = THREE.SRGBColorSpace;
            return tex;
        }

        // Light-oak wood grain for developer desks
        function createLightOakTexture() {
            const canvas = document.createElement('canvas');
            canvas.width = 256;
            canvas.height = 256;
            const ctx = canvas.getContext('2d');
            ctx.fillStyle = '#d8b48a';
            ctx.fillRect(0, 0, 256, 256);

            ctx.strokeStyle = 'rgba(130, 88, 45, 0.14)';
            ctx.lineWidth = 1.2;
            for (let i = 0; i < 40; i++) {
                const y = (i / 40) * 256;
                ctx.beginPath();
                ctx.moveTo(0, y);
                ctx.bezierCurveTo(85, y + (Math.random() - 0.5) * 8, 170, y + (Math.random() - 0.5) * 8, 256, y);
                ctx.stroke();
            }
            const tex = new THREE.CanvasTexture(canvas);
            tex.wrapS = THREE.RepeatWrapping;
            tex.wrapT = THREE.RepeatWrapping;
            tex.colorSpace = THREE.SRGBColorSpace;
            return tex;
        }

        // Thai has no spaces: break by character, up to maxLines
        function wrapLines(ctx, text, width, maxLines) {
            const out = [''];
            for (const ch of String(text)) {
                if (ctx.measureText(out[out.length - 1] + ch).width > width) {
                    if (out.length === maxLines) { out[maxLines - 1] += '…'; return out; }
                    out.push('');
                }
                out[out.length - 1] += ch;
            }
            return out;
        }

        // Desk monitor: the pane's latest progress note (never raw PTY output)
        function createDevScreenTexture(role, accentColor) {
            if (screens[role]) return screens[role];
            const canvas = document.createElement('canvas');
            canvas.width = 256;
            canvas.height = 160;
            const ctx = canvas.getContext('2d');
            const tex = new THREE.CanvasTexture(canvas);
            tex.colorSpace = THREE.SRGBColorSpace;
            let shown = null;
            function set(title, note) {
                const key = title + '|' + note;
                if (key === shown) return;
                shown = key;
                ctx.fillStyle = '#16202f';
                ctx.fillRect(0, 0, 256, 160);
                ctx.fillStyle = accentColor;
                ctx.fillRect(0, 0, 256, 8);
                ctx.textBaseline = 'top';
                ctx.font = '600 20px "Noto Sans Thai", Inter, sans-serif';
                ctx.fillStyle = '#e8eef7';
                ctx.fillText(title, 14, 22, 228);
                ctx.font = '16px "Noto Sans Thai", Inter, sans-serif';
                ctx.fillStyle = '#9fb0c8';
                wrapLines(ctx, note, 228, 4).forEach((l, i) => ctx.fillText(l, 14, 56 + i * 24));
                tex.needsUpdate = true;
            }
            set('', '');
            screens[role] = { texture: tex, set: set, update: () => {} };
            return screens[role];
        }

        // the first monitor shows the desk's own note; the side ones are shared decor
        function role_(own, kind) { return own === kind ? own : kind; }

        // Wall TV: real numbers only
        function createGrafanaTVTexture() {
            const canvas = document.createElement('canvas');
            canvas.width = 512;
            canvas.height = 288;
            const ctx = canvas.getContext('2d');
            const tex = new THREE.CanvasTexture(canvas);
            tex.colorSpace = THREE.SRGBColorSpace;
            let shown = null;
            function draw() {
                const key = JSON.stringify(tvData);
                if (key === shown) return;
                shown = key;
                ctx.fillStyle = '#16202f';
                ctx.fillRect(0, 0, 512, 288);
                const cells = [['pane ที่เปิด', tvData.panes], ['กำลังทำ', tvData.running], ['งานค้าง', tvData.pending], ['โควตา', tvData.quota]];
                cells.forEach((c, i) => {
                    const x = 28 + (i % 2) * 240, y = 32 + Math.floor(i / 2) * 124;
                    ctx.textBaseline = 'top';
                    ctx.font = '22px "Noto Sans Thai", Inter, sans-serif';
                    ctx.fillStyle = '#9fb0c8';
                    ctx.fillText(c[0], x, y);
                    ctx.font = '600 44px Inter, "Noto Sans Thai", sans-serif';
                    ctx.fillStyle = '#e8eef7';
                    ctx.fillText(String(c[1]), x, y + 36, 220);
                });
                tex.needsUpdate = true;
            }
            draw();
            tvObj = { texture: tex, update: draw, g: ctx, mesh: null };
            return tvObj;
        }


        // ==========================================
        // 4. LIGHTING SYSTEM (DAY / NIGHT OVERTIME)
        // ==========================================
        const ambientLight = new THREE.AmbientLight('#ffffff', 0.72);
        scene.add(ambientLight);

        const hemiLight = new THREE.HemisphereLight('#ffffff', '#cbd5e1', 0.65);
        scene.add(hemiLight);

        const sunLight = new THREE.DirectionalLight('#fffdf5', 1.45);
        sunLight.position.set(12.0, 18.0, 10.0);
        sunLight.castShadow = true;
        sunLight.shadow.mapSize.width = 2048;
        sunLight.shadow.mapSize.height = 2048;
        sunLight.shadow.camera.near = 1;
        sunLight.shadow.camera.far = 52;
        sunLight.shadow.camera.left = -18;
        sunLight.shadow.camera.right = 18;
        sunLight.shadow.camera.top = 16;
        sunLight.shadow.camera.bottom = -16;
        sunLight.shadow.bias = -0.0004;
        scene.add(sunLight);

        const rimLight = new THREE.DirectionalLight('#bae6fd', 0.45);
        rimLight.position.set(-10, 8, -10);
        scene.add(rimLight);

        // Desk lamps / night overtime accent lights
        const nightAccentLights = [];
        [
            new THREE.Vector3(-1.0, 2.6, 1.6),
            new THREE.Vector3(-1.0, 2.6, -1.8),
            new THREE.Vector3(4.2, 2.4, 0.2),
            new THREE.Vector3(-10.2, 3.0, 4.4),
            new THREE.Vector3(9.5, 3.0, 0.5)
        ].forEach(pos => {
            const pt = new THREE.PointLight('#7dd3fc', 0.0, 13);
            pt.position.copy(pos);
            scene.add(pt);
            nightAccentLights.push(pt);
        });

        const monitorMaterials = [];

        // ==========================================
        // 5. OPEN-PLAN 3D DIORAMA FLOOR & PROPS
        // ==========================================
        const officeGroup = new THREE.Group();
        scene.add(officeGroup);

        // Expanded Floating Diorama Base Slab (Office + 10 Sports Park + Dining Zone, No Walls!)
        const baseSlab = new THREE.Mesh(
            new THREE.BoxGeometry(29.2, 0.32, 22.8),
            new THREE.MeshStandardMaterial({ color: '#1e293b', roughness: 0.45, metalness: 0.25 })
        );
        baseSlab.position.set(0.0, -0.17, -0.6);
        baseSlab.receiveShadow = true;
        officeGroup.add(baseSlab);

        // Outer Park Turf / Concrete Deck
        const outerDeck = new THREE.Mesh(
            new THREE.PlaneGeometry(28.8, 22.4),
            new THREE.MeshStandardMaterial({ color: '#cbd5e1', roughness: 0.78, metalness: 0.05 })
        );
        outerDeck.rotation.x = -Math.PI / 2;
        outerDeck.position.set(0.0, -0.006, -0.6);
        outerDeck.receiveShadow = true;
        officeGroup.add(outerDeck);

        // Glossy 60x60cm White Ceramic Tile Floor (Main Tech Office Zone)
        const tileTex = createCeramicTileTexture();
        const tileFloor = new THREE.Mesh(
            new THREE.PlaneGeometry(11.6, 10.6),
            new THREE.MeshStandardMaterial({
                map: tileTex,
                roughness: 0.18,
                metalness: 0.08
            })
        );
        tileFloor.rotation.x = -Math.PI / 2;
        tileFloor.position.set(0.4, 0.002, 0.0);
        tileFloor.receiveShadow = true;
        officeGroup.add(tileFloor);

        // Shared Materials
        const oakTex = createLightOakTexture();
        const oakMat = new THREE.MeshStandardMaterial({ map: oakTex, roughness: 0.42, metalness: 0.04 });
        const frameMat = new THREE.MeshStandardMaterial({ color: '#334155', roughness: 0.4, metalness: 0.6 });
        const matteBlackMat = new THREE.MeshStandardMaterial({ color: '#181c22', roughness: 0.55, metalness: 0.15 });
        const screenUpdaters = [];

        // Build Back-to-Back Developer Workstation Island with Matte-Black Semi-Circular End-Cap

        // Create 2 Parallel Developer Workstation Islands

        // Helper: Place Dual/Triple Monitors + Laptop + Desk Props at a seat
        function createDeskSetup(x, z, facingZ, screenType, accentColor, isTriple = false) {
            const setup = new THREE.Group();
            const plasticDark = new THREE.MeshStandardMaterial({ color: '#0f172a', roughness: 0.38, metalness: 0.25 });
            const silverMat = new THREE.MeshStandardMaterial({ color: '#cbd5e1', roughness: 0.3, metalness: 0.65 });

            const monitorOffsets = isTriple ? [-0.52, 0, 0.52] : [-0.30, 0.30];
            monitorOffsets.forEach((mx, idx) => {
                const stand = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.16, 0.05), plasticDark);
                stand.position.set(mx, 0.84, -0.22);
                setup.add(stand);

                const base = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.014, 0.14), plasticDark);
                base.position.set(mx, 0.77, -0.22);
                setup.add(base);

                const frame = new THREE.Mesh(new THREE.BoxGeometry(0.50, 0.31, 0.024), plasticDark);
                frame.position.set(mx, 1.03, -0.22);
                if (mx < 0) frame.rotation.y = 0.16;
                if (mx > 0) frame.rotation.y = -0.16;
                frame.castShadow = true;
                setup.add(frame);

                const sType = idx === 0 ? screenType : (idx === 1 ? 'terminal' : 'graph');
                const screenObj = createDevScreenTexture(role_(screenType, sType), accentColor);
                screenUpdaters.push(screenObj);

                const mat = new THREE.MeshStandardMaterial({
                    map: screenObj.texture,
                    emissiveMap: screenObj.texture,
                    emissive: '#ffffff',
                    emissiveIntensity: 0.72
                });
                monitorMaterials.push(mat);

                const screen = new THREE.Mesh(new THREE.PlaneGeometry(0.47, 0.28), mat);
                screen.position.z = 0.014;
                screen.userData.screen = screenType;
                clickable.push(screen);
                frame.add(screen);
            });

            // Laptop angled on the side
            const laptopBase = new THREE.Mesh(new THREE.BoxGeometry(0.30, 0.014, 0.21), silverMat);
            laptopBase.position.set(0.56, 0.77, 0.04);
            laptopBase.rotation.y = -0.35;
            setup.add(laptopBase);

            const laptopLid = new THREE.Mesh(new THREE.BoxGeometry(0.30, 0.19, 0.012), silverMat);
            laptopLid.position.set(0, 0.095, -0.10);
            laptopLid.rotation.x = -0.22;
            laptopBase.add(laptopLid);

            const lapScreenObj = createDevScreenTexture('code', accentColor);
            screenUpdaters.push(lapScreenObj);
            const lapMat = new THREE.MeshStandardMaterial({
                map: lapScreenObj.texture,
                emissiveMap: lapScreenObj.texture,
                emissive: '#ffffff',
                emissiveIntensity: 0.65
            });
            monitorMaterials.push(lapMat);
            const lapDisp = new THREE.Mesh(new THREE.PlaneGeometry(0.28, 0.17), lapMat);
            lapDisp.position.z = 0.008;
            laptopLid.add(lapDisp);

            // Mechanical keyboard & mouse
            const kb = new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.016, 0.12), plasticDark);
            kb.position.set(-0.06, 0.77, 0.10);
            setup.add(kb);

            const mouse = new THREE.Mesh(new THREE.BoxGeometry(0.055, 0.02, 0.095), plasticDark);
            mouse.position.set(0.20, 0.772, 0.10);
            setup.add(mouse);

            // Water tumbler & notebook
            const tumbler = new THREE.Mesh(
                new THREE.CylinderGeometry(0.036, 0.030, 0.16, 12),
                new THREE.MeshStandardMaterial({ color: accentColor, roughness: 0.3, metalness: 0.35 })
            );
            tumbler.position.set(-0.56, 0.84, 0.12);
            tumbler.castShadow = true;
            setup.add(tumbler);

            const notebook = new THREE.Mesh(
                new THREE.BoxGeometry(0.16, 0.014, 0.22),
                new THREE.MeshStandardMaterial({ color: '#f8fafc', roughness: 0.85 })
            );
            notebook.position.set(-0.40, 0.77, 0.14);
            notebook.rotation.y = 0.12;
            setup.add(notebook);

            setup.position.set(x, 0, z);
            setup.rotation.y = facingZ > 0 ? 0 : Math.PI;
            officeGroup.add(setup);
        }

        // Ergonomic Black Leather Office Chair (with optional draped jacket or backpack)
        function createErgonomicChair(x, z, rotY, extraProp = null) {
            const chair = new THREE.Group();
            const leatherMat = new THREE.MeshStandardMaterial({ color: '#181c22', roughness: 0.42, metalness: 0.12 });
            const metalMat = new THREE.MeshStandardMaterial({ color: '#64748b', roughness: 0.3, metalness: 0.8 });

            const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.032, 0.032, 0.38, 10), metalMat);
            stem.position.y = 0.22;
            chair.add(stem);

            for (let i = 0; i < 5; i++) {
                const leg = new THREE.Mesh(new THREE.BoxGeometry(0.038, 0.028, 0.32), metalMat);
                const angle = (i / 5) * Math.PI * 2;
                leg.position.set(Math.sin(angle) * 0.15, 0.05, Math.cos(angle) * 0.15);
                leg.rotation.y = angle;
                chair.add(leg);
            }

            const seat = new THREE.Mesh(new THREE.BoxGeometry(0.50, 0.085, 0.48), leatherMat);
            seat.position.y = 0.44;
            seat.castShadow = true;
            chair.add(seat);

            const back = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.68, 0.085), leatherMat);
            back.position.set(0, 0.80, -0.21);
            back.rotation.x = -0.08;
            back.castShadow = true;
            chair.add(back);

            [-0.25, 0.25].forEach(ax => {
                const arm = new THREE.Mesh(new THREE.BoxGeometry(0.055, 0.22, 0.34), leatherMat);
                arm.position.set(ax, 0.58, -0.02);
                chair.add(arm);
            });

            // Realistic draped yellow jacket on backrest (as seen in video)
            if (extraProp === 'jacket') {
                const jacket = new THREE.Mesh(
                    new THREE.BoxGeometry(0.48, 0.42, 0.13),
                    new THREE.MeshStandardMaterial({ color: '#facc15', roughness: 0.85 })
                );
                jacket.position.set(0, 0.78, -0.23);
                jacket.rotation.x = -0.08;
                jacket.castShadow = true;
                chair.add(jacket);
            }

            // Realistic black tech backpack hanging on backrest
            if (extraProp === 'backpack') {
                const bag = new THREE.Mesh(
                    new THREE.BoxGeometry(0.32, 0.40, 0.14),
                    new THREE.MeshStandardMaterial({ color: '#0f172a', roughness: 0.75 })
                );
                bag.position.set(0, 0.72, -0.32);
                bag.castShadow = true;
                chair.add(bag);

                const logo = new THREE.Mesh(
                    new THREE.BoxGeometry(0.08, 0.08, 0.01),
                    new THREE.MeshStandardMaterial({ color: '#38bdf8', emissive: '#38bdf8', emissiveIntensity: 0.4 })
                );
                logo.position.set(0, 0.76, -0.395);
                chair.add(logo);
            }

            chair.position.set(x, 0, z);
            chair.rotation.y = rotY;
            officeGroup.add(chair);
        }

        // ==========================================
        // 6. RIGHT AISLE: 75" ROLLING TV, AIR PURIFIER & FIRE EXTINGUISHER
        // ==========================================
        const tvGroup = new THREE.Group();
        const tvStandMat = new THREE.MeshStandardMaterial({ color: '#111827', roughness: 0.35, metalness: 0.7 });

        // Rolling base frame + caster wheels
        const tvBaseBar = new THREE.Mesh(new THREE.BoxGeometry(0.10, 0.06, 1.35), tvStandMat);
        tvBaseBar.position.y = 0.09;
        tvBaseBar.castShadow = true;
        tvGroup.add(tvBaseBar);

        [-0.58, 0.58].forEach(fz => {
            const foot = new THREE.Mesh(new THREE.BoxGeometry(0.68, 0.05, 0.08), tvStandMat);
            foot.position.set(0, 0.08, fz);
            tvGroup.add(foot);
            [-0.30, 0.30].forEach(wx => {
                const wheel = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.04, 0.03, 12), matteBlackMat);
                wheel.rotation.x = Math.PI / 2;
                wheel.position.set(wx, 0.04, fz);
                tvGroup.add(wheel);
            });
            // Dual vertical poles
            const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.032, 0.032, 1.55, 12), tvStandMat);
            pole.position.set(0, 0.88, fz * 0.6);
            pole.castShadow = true;
            tvGroup.add(pole);
        });

        // 75-inch TV bezel & Grafana live screen
        const tvFrame = new THREE.Mesh(new THREE.BoxGeometry(0.07, 1.12, 1.92), matteBlackMat);
        tvFrame.position.set(-0.04, 1.56, 0);
        tvFrame.castShadow = true;
        tvGroup.add(tvFrame);

        const grafanaObj = createGrafanaTVTexture();
        screenUpdaters.push(grafanaObj);
        const tvScreenMat = new THREE.MeshStandardMaterial({
            map: grafanaObj.texture,
            emissiveMap: grafanaObj.texture,
            emissive: '#ffffff',
            emissiveIntensity: 0.85
        });
        monitorMaterials.push(tvScreenMat);

        const tvScreen = new THREE.Mesh(new THREE.PlaneGeometry(1.84, 1.04), tvScreenMat);
        tvScreen.rotation.y = -Math.PI / 2;
        tvScreen.position.set(-0.078, 1.56, 0);
        tvGroup.add(tvScreen);
        grafanaObj.mesh = tvScreen;

        tvGroup.position.set(4.55, 0, 0.25);
        tvGroup.rotation.y = 0.12;
        officeGroup.add(tvGroup);

        // White Rectangular Floor-Standing Air Purifier next to TV
        const purifier = new THREE.Group();
        const purifierBody = new THREE.Mesh(
            new THREE.BoxGeometry(0.42, 0.82, 0.42),
            new THREE.MeshStandardMaterial({ color: '#f8fafc', roughness: 0.32, metalness: 0.05 })
        );
        purifierBody.position.y = 0.41;
        purifierBody.castShadow = true;
        purifierBody.receiveShadow = true;
        purifier.add(purifierBody);

        // Dark top control panel
        const purifierTop = new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.02, 0.36), matteBlackMat);
        purifierTop.position.y = 0.825;
        purifier.add(purifierTop);

        // Front intake vent grille
        const grille = new THREE.Mesh(
            new THREE.BoxGeometry(0.02, 0.40, 0.30),
            new THREE.MeshStandardMaterial({ color: '#cbd5e1', roughness: 0.6 })
        );
        grille.position.set(-0.205, 0.34, 0);
        purifier.add(grille);

        purifier.position.set(4.65, 0, -1.45);
        officeGroup.add(purifier);

        // Small Red Fire Extinguisher
        const extinguisher = new THREE.Group();
        const extBody = new THREE.Mesh(
            new THREE.CylinderGeometry(0.075, 0.075, 0.42, 16),
            new THREE.MeshStandardMaterial({ color: '#dc2626', roughness: 0.3, metalness: 0.35 })
        );
        extBody.position.y = 0.21;
        extBody.castShadow = true;
        extinguisher.add(extBody);

        const extNeck = new THREE.Mesh(new THREE.CylinderGeometry(0.025, 0.035, 0.08, 12), matteBlackMat);
        extNeck.position.y = 0.45;
        extinguisher.add(extNeck);

        extinguisher.position.set(4.72, 0, -2.15);
        officeGroup.add(extinguisher);

        // Clean Open-Plan Glass-Framed Low Partition Accent in Back Zone (transparent, never blocks view)
        const glassPart = new THREE.Group();
        const glassMat = new THREE.MeshPhysicalMaterial({
            color: '#e0f2fe',
            transparent: true,
            opacity: 0.22,
            roughness: 0.08,
            metalness: 0.1
        });
        const glassPane = new THREE.Mesh(new THREE.BoxGeometry(5.2, 1.05, 0.03), glassMat);
        glassPane.position.y = 0.56;
        glassPart.add(glassPane);

        const alumMat = new THREE.MeshStandardMaterial({ color: '#94a3b8', roughness: 0.3, metalness: 0.75 });
        const topBar = new THREE.Mesh(new THREE.BoxGeometry(5.26, 0.04, 0.05), alumMat);
        topBar.position.y = 1.10;
        glassPart.add(topBar);
        [-2.6, 0, 2.6].forEach(px => {
            const post = new THREE.Mesh(new THREE.BoxGeometry(0.04, 1.12, 0.05), alumMat);
            post.position.set(px, 0.56, 0);
            glassPart.add(post);
        });
        glassPart.position.set(-0.6, 0, -4.35);
        officeGroup.add(glassPart);

        // ==========================================
        // 6B. 10 SPORTS ARENA + SWIMMING POOL + DINING ZONE
        // ==========================================
        const sportAnimProps = {
            poolWater: null,
            basketball: null,
            pingPongBall: null,
            punchBagPivot: null,
            shuttlecock: null
        };

        // Helper: Floating Station Label

        // Zone Floors: Sports Turf (Left), Gym Mat (Back), Warm Wood Cafeteria (Right)
        const sportsGrass = new THREE.Mesh(
            new THREE.PlaneGeometry(8.6, 20.6),
            new THREE.MeshStandardMaterial({ color: '#4ade80', roughness: 0.9 })
        );
        sportsGrass.rotation.x = -Math.PI / 2;
        sportsGrass.position.set(-9.8, 0.001, -0.6);
        sportsGrass.receiveShadow = true;
        officeGroup.add(sportsGrass);

        const gymFloor = new THREE.Mesh(
            new THREE.PlaneGeometry(11.6, 5.8),
            new THREE.MeshStandardMaterial({ color: '#334155', roughness: 0.72 })
        );
        gymFloor.rotation.x = -Math.PI / 2;
        gymFloor.position.set(0.4, 0.002, -8.5);
        gymFloor.receiveShadow = true;
        officeGroup.add(gymFloor);

        const diningFloor = new THREE.Mesh(
            new THREE.PlaneGeometry(7.8, 12.6),
            new THREE.MeshStandardMaterial({ map: oakTex, roughness: 0.48 })
        );
        diningFloor.rotation.x = -Math.PI / 2;
        diningFloor.position.set(10.2, 0.002, 0.2);
        diningFloor.receiveShadow = true;
        officeGroup.add(diningFloor);

        // --- SPORT 1: SWIMMING POOL (ว่ายน้ำ) ---
        {
            const poolG = new THREE.Group();
            const deckMat = new THREE.MeshStandardMaterial({ color: '#f1f5f9', roughness: 0.4 });
            const deck = new THREE.Mesh(new THREE.BoxGeometry(5.6, 0.14, 3.8), deckMat);
            deck.position.y = 0.07;
            deck.receiveShadow = true;
            poolG.add(deck);

            // Pool Basin Blue Interior
            const basin = new THREE.Mesh(
                new THREE.BoxGeometry(4.8, 0.16, 3.0),
                new THREE.MeshStandardMaterial({ color: '#0284c7', roughness: 0.25 })
            );
            basin.position.y = 0.075;
            poolG.add(basin);

            // Animated Shimmering Water Surface
            const waterMat = new THREE.MeshPhysicalMaterial({
                color: '#38bdf8',
                transparent: true,
                opacity: 0.78,
                roughness: 0.08,
                metalness: 0.1
            });
            const water = new THREE.Mesh(new THREE.PlaneGeometry(4.75, 2.95, 14, 10), waterMat);
            water.rotation.x = -Math.PI / 2;
            water.position.y = 0.165;
            poolG.add(water);
            sportAnimProps.poolWater = water;

            // Floating Lane Divider Rope
            for (let i = -8; i <= 8; i++) {
                const buoy = new THREE.Mesh(
                    new THREE.SphereGeometry(0.055, 8, 8),
                    new THREE.MeshStandardMaterial({ color: i % 2 === 0 ? '#facc15' : '#ef4444' })
                );
                buoy.position.set(i * 0.26, 0.17, 0);
                poolG.add(buoy);
            }

            // Stainless Pool Ladder
            const chrome = new THREE.MeshStandardMaterial({ color: '#e2e8f0', metalness: 0.85, roughness: 0.2 });
            [-0.22, 0.22].forEach(lz => {
                const rail = new THREE.Mesh(new THREE.CylinderGeometry(0.025, 0.025, 0.65, 8), chrome);
                rail.position.set(2.35, 0.35, lz);
                poolG.add(rail);
            });

            poolG.position.set(-10.4, 0, 5.2);
            officeGroup.add(poolG);
        }

        // --- SPORT 2: TABLE TENNIS (ปิงปอง) ---
        {
            const tt = new THREE.Group();
            const ttTop = new THREE.Mesh(
                new THREE.BoxGeometry(2.3, 0.06, 1.35),
                new THREE.MeshStandardMaterial({ color: '#1d4ed8', roughness: 0.35 })
            );
            ttTop.position.y = 0.76;
            ttTop.castShadow = true;
            tt.add(ttTop);

            const line = new THREE.Mesh(new THREE.BoxGeometry(2.28, 0.065, 0.03), new THREE.MeshStandardMaterial({ color: '#ffffff' }));
            line.position.y = 0.76;
            tt.add(line);

            const net = new THREE.Mesh(new THREE.BoxGeometry(0.03, 0.16, 1.42), new THREE.MeshStandardMaterial({ color: '#f8fafc', transparent: true, opacity: 0.75 }));
            net.position.y = 0.86;
            tt.add(net);

            [-0.9, 0.9].forEach(lx => [-0.5, 0.5].forEach(lz => {
                const leg = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.75, 0.06), frameMat);
                leg.position.set(lx, 0.375, lz);
                tt.add(leg);
            }));

            const ball = new THREE.Mesh(new THREE.SphereGeometry(0.045, 10, 10), new THREE.MeshStandardMaterial({ color: '#fb923c', emissive: '#ea580c', emissiveIntensity: 0.3 }));
            ball.position.set(0, 1.05, 0);
            tt.add(ball);
            sportAnimProps.pingPongBall = ball;

            tt.position.set(-7.1, 0, 1.4);
            officeGroup.add(tt);
        }

        // --- SPORT 3: BASKETBALL HALF-COURT (บาสเกตบอล) ---
        {
            const bb = new THREE.Group();
            const court = new THREE.Mesh(
                new THREE.PlaneGeometry(4.4, 3.8),
                new THREE.MeshStandardMaterial({ color: '#ea580c', roughness: 0.65 })
            );
            court.rotation.x = -Math.PI / 2;
            court.position.y = 0.015;
            bb.add(court);

            const keyPaint = new THREE.Mesh(
                new THREE.PlaneGeometry(1.6, 1.8),
                new THREE.MeshStandardMaterial({ color: '#2563eb', roughness: 0.65 })
            );
            keyPaint.rotation.x = -Math.PI / 2;
            keyPaint.position.set(-1.3, 0.02, 0);
            bb.add(keyPaint);

            // Hoop Pole & Backboard
            const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.08, 2.6, 10), matteBlackMat);
            pole.position.set(-2.0, 1.3, 0);
            pole.castShadow = true;
            bb.add(pole);

            const board = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.85, 1.25), new THREE.MeshStandardMaterial({ color: '#f8fafc', roughness: 0.25 }));
            board.position.set(-1.75, 2.45, 0);
            bb.add(board);

            const rim = new THREE.Mesh(new THREE.TorusGeometry(0.24, 0.028, 8, 20), new THREE.MeshStandardMaterial({ color: '#ef4444' }));
            rim.rotation.x = Math.PI / 2;
            rim.position.set(-1.46, 2.22, 0);
            bb.add(rim);

            const bball = new THREE.Mesh(new THREE.SphereGeometry(0.14, 14, 14), new THREE.MeshStandardMaterial({ color: '#f97316', roughness: 0.6 }));
            bball.position.set(-0.2, 0.4, 0);
            bball.castShadow = true;
            bb.add(bball);
            sportAnimProps.basketball = bball;

            bb.position.set(-11.2, 0, -0.6);
            officeGroup.add(bb);
        }

        // --- SPORT 4: TREADMILL (ลู่วิ่งไฟฟ้า) ---
        {
            const tm = new THREE.Group();
            const deck = new THREE.Mesh(new THREE.BoxGeometry(0.9, 0.14, 1.85), matteBlackMat);
            deck.position.y = 0.08;
            deck.castShadow = true;
            tm.add(deck);
            const belt = new THREE.Mesh(new THREE.BoxGeometry(0.68, 0.02, 1.55), new THREE.MeshStandardMaterial({ color: '#334155' }));
            belt.position.y = 0.155;
            tm.add(belt);
            [-0.4, 0.4].forEach(px => {
                const post = new THREE.Mesh(new THREE.BoxGeometry(0.06, 1.15, 0.08), frameMat);
                post.position.set(px, 0.65, -0.78);
                tm.add(post);
            });
            const consoleBox = new THREE.Mesh(new THREE.BoxGeometry(0.86, 0.24, 0.34), matteBlackMat);
            consoleBox.position.set(0, 1.22, -0.76);
            consoleBox.rotation.x = 0.3;
            tm.add(consoleBox);

            tm.position.set(-3.4, 0, -7.8);
            officeGroup.add(tm);
        }

        // --- SPORT 5: WEIGHTLIFTING BENCH (ยกน้ำหนัก) ---
        {
            const wl = new THREE.Group();
            const bench = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.1, 1.25), new THREE.MeshStandardMaterial({ color: '#dc2626', roughness: 0.5 }));
            bench.position.y = 0.44;
            bench.castShadow = true;
            wl.add(bench);
            [-0.45, 0.45].forEach(bz => {
                const leg = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.44, 0.08), frameMat);
                leg.position.set(0, 0.22, bz);
                wl.add(leg);
            });
            // Barbell on rack
            const bar = new THREE.Mesh(new THREE.CylinderGeometry(0.025, 0.025, 1.65, 10), new THREE.MeshStandardMaterial({ color: '#cbd5e1', metalness: 0.85 }));
            bar.rotation.z = Math.PI / 2;
            bar.position.set(0, 0.92, -0.45);
            wl.add(bar);
            [-0.68, 0.68].forEach(wx => {
                const plate = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.22, 0.07, 16), matteBlackMat);
                plate.rotation.z = Math.PI / 2;
                plate.position.set(wx, 0.92, -0.45);
                wl.add(plate);
            });
            wl.position.set(-1.1, 0, -7.8);
            officeGroup.add(wl);
        }

        // --- SPORT 6: BOXING PUNCHING BAG (ชกมวย) ---
        {
            const bx = new THREE.Group();
            const base = new THREE.Mesh(new THREE.BoxGeometry(1.1, 0.08, 1.1), frameMat);
            base.position.y = 0.04;
            bx.add(base);
            const stand = new THREE.Mesh(new THREE.BoxGeometry(0.09, 2.25, 0.09), frameMat);
            stand.position.set(0, 1.12, -0.46);
            stand.castShadow = true;
            bx.add(stand);
            const arm = new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.09, 0.65), frameMat);
            arm.position.set(0, 2.2, -0.18);
            bx.add(arm);

            const bagPivot = new THREE.Group();
            bagPivot.position.set(0, 2.15, 0.08);
            const bag = new THREE.Mesh(
                new THREE.CylinderGeometry(0.18, 0.18, 0.95, 16),
                new THREE.MeshStandardMaterial({ color: '#dc2626', roughness: 0.4 })
            );
            bag.position.y = -0.68;
            bag.castShadow = true;
            bagPivot.add(bag);
            bx.add(bagPivot);
            sportAnimProps.punchBagPivot = bagPivot;

            bx.position.set(1.4, 0, -7.8);
            officeGroup.add(bx);
        }

        // --- SPORT 7: YOGA MATS (โยคะ) ---
        {
            const yogaColors = ['#a855f7', '#ec4899', '#14b8a6'];
            yogaColors.forEach((col, i) => {
                const mat = new THREE.Mesh(
                    new THREE.BoxGeometry(0.75, 0.025, 1.75),
                    new THREE.MeshStandardMaterial({ color: col, roughness: 0.8 })
                );
                mat.position.set(-0.9 + i * 0.95, 0.018, -10.2);
                officeGroup.add(mat);
            });
        }

        // --- SPORT 8: SPIN BIKE (ปั่นจักรยาน) ---
        {
            const sb = new THREE.Group();
            const sBase = new THREE.Mesh(new THREE.BoxGeometry(0.55, 0.06, 1.15), matteBlackMat);
            sBase.position.y = 0.04;
            sb.add(sBase);
            const wheel = new THREE.Mesh(new THREE.CylinderGeometry(0.26, 0.26, 0.07, 16), new THREE.MeshStandardMaterial({ color: '#eab308', metalness: 0.5 }));
            wheel.rotation.z = Math.PI / 2;
            wheel.position.set(0, 0.35, -0.35);
            sb.add(wheel);
            const seatPost = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, 0.72, 8), frameMat);
            seatPost.position.set(0, 0.42, 0.28);
            sb.add(seatPost);
            const saddle = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.06, 0.28), matteBlackMat);
            saddle.position.set(0, 0.80, 0.28);
            sb.add(saddle);
            const handlePost = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, 0.88, 8), frameMat);
            handlePost.position.set(0, 0.52, -0.32);
            sb.add(handlePost);
            const handleBar = new THREE.Mesh(new THREE.CylinderGeometry(0.022, 0.022, 0.52, 8), matteBlackMat);
            handleBar.rotation.z = Math.PI / 2;
            handleBar.position.set(0, 0.96, -0.32);
            sb.add(handleBar);

            sb.position.set(3.8, 0, -7.8);
            officeGroup.add(sb);
        }

        // --- SPORT 9: MINI PUTTING GREEN (กอล์ฟพัตต์) ---
        {
            const golf = new THREE.Group();
            const green = new THREE.Mesh(
                new THREE.BoxGeometry(2.2, 0.04, 4.2),
                new THREE.MeshStandardMaterial({ color: '#16a34a', roughness: 0.9 })
            );
            green.position.y = 0.02;
            golf.add(green);
            const hole = new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.09, 0.05, 12), matteBlackMat);
            hole.position.set(0, 0.022, -1.55);
            golf.add(hole);
            const flagPole = new THREE.Mesh(new THREE.CylinderGeometry(0.015, 0.015, 1.3, 8), new THREE.MeshStandardMaterial({ color: '#f8fafc' }));
            flagPole.position.set(0, 0.65, -1.55);
            golf.add(flagPole);
            const flag = new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.22, 0.02), new THREE.MeshStandardMaterial({ color: '#ef4444' }));
            flag.position.set(0.18, 1.18, -1.55);
            golf.add(flag);

            golf.position.set(-7.1, 0, -3.5);
            officeGroup.add(golf);
        }

        // --- SPORT 10: BADMINTON COURT (แบดมินตัน) ---
        {
            const bad = new THREE.Group();
            const bCourt = new THREE.Mesh(
                new THREE.PlaneGeometry(4.6, 3.6),
                new THREE.MeshStandardMaterial({ color: '#059669', roughness: 0.7 })
            );
            bCourt.rotation.x = -Math.PI / 2;
            bCourt.position.y = 0.016;
            bad.add(bCourt);

            [-1.75, 1.75].forEach(pz => {
                const p = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, 1.55, 8), frameMat);
                p.position.set(0, 0.78, pz);
                bad.add(p);
            });
            const bNet = new THREE.Mesh(
                new THREE.BoxGeometry(0.02, 0.65, 3.5),
                new THREE.MeshStandardMaterial({ color: '#ffffff', transparent: true, opacity: 0.65 })
            );
            bNet.position.set(0, 1.15, 0);
            bad.add(bNet);

            const shuttle = new THREE.Mesh(new THREE.ConeGeometry(0.06, 0.12, 8), new THREE.MeshStandardMaterial({ color: '#ffffff' }));
            shuttle.position.set(0, 1.75, 0);
            bad.add(shuttle);
            sportAnimProps.shuttlecock = shuttle;

            bad.position.set(-10.8, 0, -7.2);
            officeGroup.add(bad);
        }

        // --- DINING & CAFETERIA ZONE (โซนพักกินข้าว) ---
        {
            // Pantry Counter + Coffee Machine
            const counter = new THREE.Mesh(
                new THREE.BoxGeometry(1.1, 0.92, 4.6),
                new THREE.MeshStandardMaterial({ color: '#f8fafc', roughness: 0.35 })
            );
            counter.position.set(12.8, 0.46, -1.2);
            counter.castShadow = true;
            officeGroup.add(counter);

            const coffeeMach = new THREE.Mesh(new THREE.BoxGeometry(0.45, 0.52, 0.45), matteBlackMat);
            coffeeMach.position.set(12.75, 1.18, -2.4);
            officeGroup.add(coffeeMach);

            const cooler = new THREE.Mesh(new THREE.BoxGeometry(0.45, 1.05, 0.45), new THREE.MeshStandardMaterial({ color: '#e2e8f0' }));
            cooler.position.set(12.75, 0.525, 1.8);
            officeGroup.add(cooler);
            const jug = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.16, 0.42, 12), new THREE.MeshStandardMaterial({ color: '#38bdf8', transparent: true, opacity: 0.72 }));
            jug.position.set(12.75, 1.26, 1.8);
            officeGroup.add(jug);

            // 3 Dining Tables with Food Bowls & Drinks
            [
                { x: 8.6, z: 2.5 },
                { x: 8.6, z: -1.8 },
                { x: 11.0, z: 3.4 }
            ].forEach(pos => {
                const tbl = new THREE.Group();
                const top = new THREE.Mesh(new THREE.CylinderGeometry(0.75, 0.75, 0.05, 24), new THREE.MeshStandardMaterial({ color: '#f8fafc', roughness: 0.3 }));
                top.position.y = 0.74;
                top.castShadow = true;
                tbl.add(top);

                const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.08, 0.74, 12), frameMat);
                leg.position.y = 0.37;
                tbl.add(leg);

                // Food Bowls & Plates
                [[-0.25, 0.18], [0.25, -0.18]].forEach(([fx, fz]) => {
                    const bowl = new THREE.Mesh(new THREE.CylinderGeometry(0.13, 0.08, 0.08, 12), new THREE.MeshStandardMaterial({ color: '#fbbf24' }));
                    bowl.position.set(fx, 0.80, fz);
                    tbl.add(bowl);
                    const drink = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.035, 0.14, 10), new THREE.MeshStandardMaterial({ color: '#38bdf8' }));
                    drink.position.set(fx + 0.18, 0.83, fz);
                    tbl.add(drink);
                });

                // 2 Stools
                [-1.05, 1.05].forEach(sx => {
                    const stool = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.22, 0.46, 14), new THREE.MeshStandardMaterial({ color: '#f97316', roughness: 0.6 }));
                    stool.position.set(sx, 0.23, 0);
                    stool.castShadow = true;
                    tbl.add(stool);
                });

                tbl.position.set(pos.x, 0, pos.z);
                officeGroup.add(tbl);
            });
        }


        // All 11 Break Activities (10 Sports + Dining)
        const BREAK_ACTIVITIES = [
            { id: 'swim',      pos: new THREE.Vector3(-10.4, 0, 5.2),  rotY: Math.PI / 2 },
            { id: 'dining1',   pos: new THREE.Vector3(7.55, 0, 2.5),   rotY: Math.PI / 2 },
            { id: 'pingpong',  pos: new THREE.Vector3(-8.45, 0, 1.4),  rotY: Math.PI / 2 },
            { id: 'basketball',pos: new THREE.Vector3(-10.2, 0, -0.6), rotY: -Math.PI / 2 },
            { id: 'treadmill', pos: new THREE.Vector3(-3.4, 0.16, -7.8), rotY: Math.PI },
            { id: 'weights',   pos: new THREE.Vector3(-1.1, 0, -7.1),  rotY: Math.PI },
            { id: 'boxing',    pos: new THREE.Vector3(1.4, 0, -7.0),   rotY: Math.PI },
            { id: 'yoga',      pos: new THREE.Vector3(0.05, 0, -10.2), rotY: 0 },
            { id: 'spinbike',  pos: new THREE.Vector3(3.8, 0.12, -7.6), rotY: Math.PI },
            { id: 'golf',      pos: new THREE.Vector3(-7.1, 0, -2.0),  rotY: Math.PI },
            { id: 'badminton', pos: new THREE.Vector3(-9.5, 0, -7.2),  rotY: -Math.PI / 2 },
            { id: 'dining2',   pos: new THREE.Vector3(7.55, 0, -1.8),  rotY: Math.PI / 2 }
        ];

  // ── desks ─────────────────────────────────────────────────────────
  var COLS = [-4.3, -2.15, 0, 2.15], ROWS = [-3.6, -1.0, 1.6, 4.2, 6.8, 9.0];
  var SPOTS = [];
  ROWS.forEach(function (z) { COLS.forEach(function (x) { SPOTS.push({ x: x, z: z }); }); });
  // centre-out, so a small team sits together in the middle
  SPOTS.sort(function (a, b) { return Math.hypot(a.x + 1, (a.z - 1) * 0.9) - Math.hypot(b.x + 1, (b.z - 1) * 0.9); });
  var STATUS = {
    running: { color: '#10b981', label: 'กำลังทำ' },
    waiting: { color: '#f59e0b', label: 'รอคำตอบ' },
    error: { color: '#ef4444', label: 'ล้มเหลว' },
    done: { color: '#22c55e', label: 'เสร็จแล้ว' },
    idle: { color: '#38bdf8', label: 'พัก' },
    away: { color: '#94a3b8', label: 'ว่าง' },
    off: { color: '#94a3b8', label: 'ปิดตำแหน่ง' }
  };
  var desks = {}, actors = {}, clickable = [], beams = [], spotNext = 0;

  function mat(color, rough) { return new THREE.MeshStandardMaterial({ color: color, roughness: rough == null ? 0.5 : rough }); }
  function mesh(geo, m, x, y, z, parent) {
    var o = new THREE.Mesh(geo, m);
    o.position.set(x, y, z);
    o.castShadow = true;
    parent.add(o);
    return o;
  }

  // Labels are HTML over the canvas (crisp 12px at every zoom); an empty
  // Object3D marks where each one hangs in the scene.
  var layer = document.createElement('div');
  layer.className = 'o3-labels';
  container.appendChild(layer);
  var labels = [];
  function makeLabel(actorId) {
    var el = document.createElement(actorId ? 'button' : 'span');
    el.className = 'o3-tag';
    el.hidden = true;
    if (actorId) el.setAttribute('data-actor', actorId);
    layer.appendChild(el);
    var shown = null;
    var label = {
      sprite: new THREE.Object3D(),
      el: el,
      w: 0, h: 20, at: '',     // measured size and last transform
      set: function (text, color) {
        var key = text + '|' + color;
        if (key === shown) return;
        shown = key;
        label.w = 0;
        el.innerHTML = '<i style="background:' + esc(color) + '"></i>' + esc(text);
      }
    };
    labels.push(label);
    return label;
  }
  function dropLabel(label) {
    var i = labels.indexOf(label);
    if (i >= 0) labels.splice(i, 1);
    label.el.remove();
  }
  var at = new THREE.Vector3(), viewW = 0, viewH = 0;
  function placeLabels() {
    var w = viewW, h = viewH, placed = [], show = [];
    labels.forEach(function (l) {
      var on = l.sprite.visible && !!l.sprite.parent;
      if (on) {
        l.sprite.getWorldPosition(at).project(camera);
        on = at.z < 1 && Math.abs(at.x) < 1.05 && Math.abs(at.y) < 1.05;
      }
      if (l.el.hidden === on) l.el.hidden = !on;
      if (on) show.push({ l: l, x: (at.x + 1) / 2 * w, y: (1 - at.y) / 2 * h });
    });
    // measure only new/changed labels, all before any write (one layout at most)
    show.forEach(function (p) {
      if (!p.l.w) { p.l.w = p.l.el.offsetWidth; p.l.h = p.l.el.offsetHeight || 20; }
    });
    // nearest-to-the-floor first; later ones move up until they are clear
    show.sort(function (p, q) { return q.y - p.y; }).forEach(function (p) {
      var width = p.l.w, height = p.l.h, moved = true;
      while (moved) {
        moved = false;
        placed.forEach(function (o) {
          if (Math.abs(o.x - p.x) < (o.w + width) / 2 && Math.abs(o.y - p.y) < height + 2) { p.y = o.y - height - 2; moved = true; }
        });
      }
      placed.push({ x: p.x, y: p.y, w: width });
      var to = 'translate(' + Math.round(p.x - width / 2) + 'px,' + Math.round(p.y - height) + 'px)';
      if (to !== p.l.at) p.l.el.style.transform = p.l.at = to;
    });
  }

  function makeDesk(pos) {
    var spot = SPOTS[spotNext++] || { x: -4.3 + (spotNext % 4) * 2.15, z: 9.0 };
    var g = new THREE.Group();
    scene.add(g);
    mesh(new THREE.BoxGeometry(1.9, 0.05, 0.8), oakMat, spot.x, 0.74, spot.z - 0.05, g).receiveShadow = true;
    [-0.85, 0.85].forEach(function (dx) {
      mesh(new THREE.BoxGeometry(0.05, 0.72, 0.6), mat('#cbd5e1', 0.4), spot.x + dx, 0.37, spot.z - 0.05, g);
    });
    createDeskSetup(spot.x, spot.z, 1, pos.role, pos.color, false);
    createErgonomicChair(spot.x, spot.z + 0.74, Math.PI, null);
    var sign = makeLabel(null);
    sign.sprite.position.set(spot.x, 1.45, spot.z - 0.2);
    sign.sprite.visible = false;
    g.add(sign.sprite);
    return { seat: new THREE.Vector3(spot.x, 0, spot.z + 0.74), sign: sign, pos: pos, group: g, spot: spot };
  }

  // ── characters ────────────────────────────────────────────────────
  var SKIN = ['#f1c29b', '#f5cba7', '#e8b892', '#e5b288'];
  var HAIR = ['#1e293b', '#3b2416', '#18181b', '#271911'];

  var removedAt = {};   // where a removed actor stood: coming back elsewhere is a warp
  function makeActor(id, pos, seat, n) {
    var root = new THREE.Group();
    root.position.copy(seat);
    if (removedAt[id] && removedAt[id].distanceTo(seat) > 0.5) warp(id, 'respawn(applyData removed+recreated)');
    scene.add(root);
    var body = new THREE.Group();
    body.position.y = 0.52;
    root.add(body);
    var shirt = mat(pos.color, 0.45), pants = mat('#334155', 0.65), skin = mat(SKIN[n % 4], 0.6), hair = mat(HAIR[(n >> 1) % 4], 0.7);
    var torso = mesh(new THREE.CapsuleGeometry(0.16, 0.28, 8, 16), shirt, 0, 0.24, 0, body);
    var headG = new THREE.Group();
    headG.position.set(0, 0.58, 0);
    body.add(headG);
    var head = mesh(new THREE.SphereGeometry(0.132, 20, 20), skin, 0, 0, 0, headG);
    var cap = mesh(new THREE.SphereGeometry(0.138, 18, 14, 0, Math.PI * 2, 0, Math.PI * 0.58), hair, 0, 0.015, -0.01, headG);
    cap.rotation.x = -0.22;
    var eye = new THREE.MeshBasicMaterial({ color: '#0f172a' });
    [-0.044, 0.044].forEach(function (x) { mesh(new THREE.SphereGeometry(0.015, 8, 8), eye, x, 0.01, 0.12, headG); });
    function limb(geo, m, x, y, z) { return mesh(geo, m, x, y, z, body); }
    var armGeo = new THREE.CapsuleGeometry(0.045, 0.25, 6, 10), legGeo = new THREE.CapsuleGeometry(0.052, 0.36, 6, 10);
    var a = {
      id: id, root: root, body: body, head: headG, shirt: shirt, hair: hair, cap: cap,
      la: limb(armGeo, shirt, -0.21, 0.28, 0.11), ra: limb(armGeo, shirt, 0.21, 0.28, 0.11),
      ll: limb(legGeo, pants, -0.095, -0.14, 0.14), rl: limb(legGeo, pants, 0.095, -0.14, 0.14),
      tag: makeLabel(id), phase: n * 1.7, goal: null, mode: 'away', activity: null, until: 0, data: null
    };
    root.add(a.tag.sprite);
    a.stars = new THREE.Group();
    a.stars.position.y = 0.85;
    a.stars.visible = false;
    var starMat = new THREE.MeshBasicMaterial({ color: '#facc15' });
    [0, 1, 2].forEach(function (i) {
      var ang = i / 3 * Math.PI * 2;
      mesh(new THREE.OctahedronGeometry(0.065, 0), starMat, Math.cos(ang) * 0.26, 0, Math.sin(ang) * 0.26, a.stars);
    });
    root.add(a.stars);
    if (id === 'lead') {
      var staff = a.staff = new THREE.Group();
      staff.position.set(0.24, 0.24, 0.16);
      staff.visible = false;
      body.add(staff);
      var gold = new THREE.MeshStandardMaterial({ color: '#facc15', roughness: 0.25, metalness: 0.85, emissive: '#ca8a04', emissiveIntensity: 0.35 });
      mesh(new THREE.CylinderGeometry(0.026, 0.030, 2.15, 12), mat('#92400e', 0.55), 0, 0.08, 0.62, staff).rotation.x = Math.PI / 2.2;
      mesh(new THREE.CylinderGeometry(0.036, 0.036, 0.14, 12), gold, 0, 0.22, 1.56, staff).rotation.x = Math.PI / 2.2;
      mesh(new THREE.OctahedronGeometry(0.085, 0), new THREE.MeshStandardMaterial({ color: '#38bdf8', emissive: '#0ea5e9', emissiveIntensity: 1.2, roughness: 0.15 }), 0, 0.24, 1.72, staff);
    }
    [torso, head].forEach(function (o) { o.userData.actor = id; clickable.push(o); });
    return a;
  }

  function removeActor(id) {
    var a = actors[id];
    if (!a) return;
    removedAt[id] = a.root.position.clone();
    scene.remove(a.root);
    dropLabel(a.tag);
    disposeTree(a.root);
    for (var i = clickable.length - 1; i >= 0; i--) if (clickable[i].userData.actor === id) clickable.splice(i, 1);
    delete actors[id];
  }

  // ── data beams ────────────────────────────────────────────────────
  function beam(from, to, color) {
    if (!from || !to || from === to) return;
    var s = from.root.position.clone().add(new THREE.Vector3(0, 1.35, 0));
    var e = to.root.position.clone().add(new THREE.Vector3(0, 1.35, 0));
    var mid = s.clone().lerp(e, 0.5); mid.y += 1.05;
    var curve = new THREE.QuadraticBezierCurve3(s, mid, e);
    var tube = new THREE.Mesh(new THREE.TubeGeometry(curve, 24, 0.022, 8, false), new THREE.MeshBasicMaterial({ color: color, transparent: true, opacity: 0.85 }));
    var dot = new THREE.Mesh(new THREE.SphereGeometry(0.075, 12, 12), new THREE.MeshBasicMaterial({ color: color }));
    scene.add(tube); scene.add(dot);
    beams.push({ tube: tube, dot: dot, curve: curve, t: 0 });
  }

  // ── binding: positions + panes -> characters ──────────────────────
  var first = true;
  function leadActor() { return actors.lead; }

  function setMode(a, mode, now) {
    if (a.mode === mode) return;
    var prev = a.mode;
    a.mode = mode;
    a.activity = null;
    a.until = mode === 'report' ? 0 : now;
    var lead = leadActor();
    if (!first && lead) {
      if (mode === 'work' && prev !== 'ask') beam(lead, a, '#38bdf8');
      if (mode === 'report') beam(a, lead, '#22c55e');
      if (mode === 'error') beam(a, lead, '#ef4444');
    }
  }

  function modeFor(a, pane, isLead, now) {
    var st = pane ? pane.status : null;
    if (st === 'exited') st = null;
    var wasBusy = a.mode === 'work' || a.mode === 'ask';
    if (st === 'running') return 'work';
    if (st === 'waiting') return isLead ? 'work' : 'ask';
    if (st === 'error') return 'error';
    if (isLead) return pane ? 'rest' : 'work';
    if (wasBusy || (a.mode === 'report' && (a.until === 0 || now < a.until))) return 'report';
    return pane ? 'rest' : 'away';
  }

  function statusKey(mode) {
    return { work: 'running', ask: 'waiting', error: 'error', report: 'done', rest: 'idle', away: 'away' }[mode];
  }

  function applyData(data, now) {
    // a diff, never a rebuild: positions and walk state belong to step() alone.
    // No positions = not loaded yet; keep who is there instead of respawning them.
    if (!data.positions.length) return;
    var panes = {}, shards = {};
    data.panes.forEach(function (p) {
      var base = p.role.split('#')[0];
      if (p.role !== base) (shards[base] = shards[base] || []).push(p);
      else panes[base] = p;
    });
    var wanted = {};
    data.positions.forEach(function (pos, i) {
      var d = desks[pos.role] || (desks[pos.role] = makeDesk(pos));
      d.pos = pos;
      var pane = panes[pos.role], extra = shards[pos.role] || [];
      var off = !pos.enabled && !pane && !extra.length;
      if (off) {
        d.sign.sprite.visible = false; // empty desk: no label
        screens[pos.role] && screens[pos.role].set(pos.label, '');
        return;
      }
      var list = [{ id: pos.role, pane: pane, seat: d.seat }];
      extra.forEach(function (p, k) {
        list.push({ id: p.role, pane: p, seat: d.seat.clone().add(new THREE.Vector3(0.62 * (k + 1), 0, 0.35)) });
      });
      var failed = false;
      list.forEach(function (it) {
        var a = actors[it.id] || (actors[it.id] = makeActor(it.id, pos, it.seat, i));
        wanted[it.id] = true;
        a.seat = it.seat;
        a.pos = pos;
        a.data = it.pane || null;
        var mode = modeFor(a, it.pane, pos.role === 'lead', now);
        plugins.forEach(function (x) { if (x.mode) mode = x.mode(a, it.pane, mode, data) || mode; });
        setMode(a, mode, now);
        if (mode === 'error') failed = true;
        if (!a.knock) retag(a);
      });
      d.sign.sprite.visible = failed;
      if (failed) d.sign.set('FAILED', STATUS.error.color);
      var p0 = pane || extra[0];
      if (screens[pos.role]) screens[pos.role].set(p0 ? (p0.task || pos.label) : pos.label, p0 ? (p0.note || '') : '');
    });
    Object.keys(actors).forEach(function (id) { if (!wanted[id]) removeActor(id); });
    Object.assign(tvData, data.tv || {});
    first = false;
  }

  // ── movement & poses ──────────────────────────────────────────────
  function turn(a, angle, dt) {
    var d = Math.atan2(Math.sin(angle - a.root.rotation.y), Math.cos(angle - a.root.rotation.y));
    a.root.rotation.y += d * Math.min(1, dt * 12);
  }

  function walk(a, target, dt, el) {
    var dx = target.x - a.root.position.x, dz = target.z - a.root.position.z, d = Math.hypot(dx, dz);
    if (d < 0.14) { a.root.position.set(target.x, target.y || 0, target.z); return true; }
    var k = Math.min(1, dt * 2.6 / d);
    a.root.position.x += dx * k; a.root.position.z += dz * k; a.root.position.y = 0;
    turn(a, Math.atan2(dx, dz), dt);
    stride(a, el);
    return false;
  }

  function stride(a, el) {
    stand(a, el);
    var s = Math.sin(el * 9.5 + a.phase);
    a.ll.rotation.x = s * 0.48; a.rl.rotation.x = -s * 0.48;
    a.la.rotation.x = -s * 0.35; a.ra.rotation.x = s * 0.35;
  }

  function stand(a, el) {
    a.body.rotation.set(0, 0, 0);
    a.body.position.y = 0.84 + Math.sin(el * 1.8 + a.phase) * 0.008;
    a.ll.position.set(-0.095, -0.34, 0); a.rl.position.set(0.095, -0.34, 0);
    a.ll.rotation.x = a.rl.rotation.x = 0;
    a.la.rotation.set(0, 0, 0); a.ra.rotation.set(0, 0, 0);
    a.head.rotation.set(0, Math.sin(el * 0.7 + a.phase) * 0.2, 0);
    a.tag.sprite.position.y = 1.98;
  }

  function sit(a) {
    a.body.rotation.set(0, 0, 0);
    a.body.position.y = 0.52;
    a.ll.position.set(-0.095, -0.14, 0.14); a.rl.position.set(0.095, -0.14, 0.14);
    a.ll.rotation.x = a.rl.rotation.x = Math.PI / 3;
    a.la.rotation.set(Math.PI / 3.2, 0, 0); a.ra.rotation.set(Math.PI / 3.2, 0, 0);
    a.head.rotation.set(0, 0, 0);
    a.tag.sprite.position.y = 1.66;
  }

  function pickActivity(a, now) {
    var busy = Object.keys(actors).map(function (id) { return actors[id].activity && actors[id].activity.id; });
    var free = BREAK_ACTIVITIES.filter(function (x) { return busy.indexOf(x.id) < 0; });
    var pool = free.length ? free : BREAK_ACTIVITIES;
    a.activity = pool[Math.floor(Math.random() * pool.length)];
    a.until = now + 25000 + Math.random() * 20000;
  }

  function perform(a, act, el, dt) {
    var t = el + a.phase;
    turn(a, act.rotY, dt);
    if (act.id === 'dining1' || act.id === 'dining2') {
      sit(a);
      a.ra.rotation.x = Math.PI / 2.2 + Math.sin(t * 5.5) * 0.38;
      return;
    }
    stand(a, el);
    if (act.id === 'swim') {
      // swim up to the moving lane point, never jump onto it
      var gx = act.pos.x + Math.sin(el * 0.9) * 1.55 - a.root.position.x, gz = act.pos.z + Math.cos(el * 1.4) * 0.55 - a.root.position.z;
      var gk = Math.min(1, dt * 2.6 / (Math.hypot(gx, gz) || 1));
      a.root.position.set(a.root.position.x + gx * gk, 0.16, a.root.position.z + gz * gk);
      turn(a, Math.cos(el * 0.9) >= 0 ? Math.PI / 2 : -Math.PI / 2, dt);
      a.body.position.y = 0.22; a.body.rotation.x = Math.PI / 2.2;
      a.la.rotation.x = Math.sin(t * 7) * 1.2; a.ra.rotation.x = -a.la.rotation.x;
      a.tag.sprite.position.y = 1.25;
    } else if (act.id === 'yoga') {
      a.body.position.y = 0.38 + Math.sin(t * 2.2) * 0.08;
      a.la.rotation.z = -1.1 + Math.sin(t * 2.2) * 0.5; a.ra.rotation.z = -a.la.rotation.z;
    } else {
      a.body.rotation.y = Math.sin(t * 3) * 0.22;
      a.la.rotation.x = Math.PI / 2.2 + Math.sin(t * 6) * 0.45; a.ra.rotation.x = Math.PI / 2.2 - Math.sin(t * 6) * 0.45;
      a.ll.rotation.x = Math.sin(t * 4.5) * 0.2; a.rl.rotation.x = -a.ll.rotation.x;
    }
  }

  function leadSide(a) {
    var l = leadActor(), n = Object.keys(actors).indexOf(a.id);
    var base = l ? l.seat : a.seat;
    return new THREE.Vector3(base.x + 0.7 + (n % 3) * 0.45, 0, base.z + 0.35 + (n % 2) * 0.45);
  }

  // ── play: the owner drives the Lead and bonks the team ────────────
  // Picture only: nothing here talks to a pane or changes its status.
  var CONTROL_MS = 20000, SWING = 0.38;
  var play = { keys: {}, until: 0, swing: 0, cool: 0, hit: true }, slashes = [];
  var UP = new THREE.Vector3(0, 1, 0), PHRASES = ['💥 BONK! กลับไปทำงาน!', '⚡ -99 HP! เลิกอู้!', '🔥 CRIT! ส่งงานด้วย!', '💫 โป๊ก! ลุกไปโค้ด!'];

  function attack() {
    var lead = leadActor();
    if (!lead || play.cool > 0) return;
    play.swing = SWING; play.cool = 0.45; play.hit = false;
    var m = new THREE.Mesh(new THREE.RingGeometry(0.75, 2.05, 24, 1, -Math.PI * 0.65, Math.PI * 1.3),
      new THREE.MeshBasicMaterial({ color: '#fbbf24', side: THREE.DoubleSide, transparent: true, opacity: 0.92 }));
    m.rotation.set(-Math.PI / 2, 0, lead.root.rotation.y - Math.PI / 2);
    m.position.set(lead.root.position.x, 1.02, lead.root.position.z);
    scene.add(m);
    slashes.push({ mesh: m, t: 0 });
  }

  function floatText(pos, text) {
    var p = pos.clone().add(new THREE.Vector3(0, 1.85, 0)).project(camera);
    if (p.z > 1) return;
    var el = document.createElement('span');
    el.className = 'o3-pop';
    el.textContent = text;
    el.style.left = (p.x * 0.5 + 0.5) * renderer.domElement.clientWidth + 'px';
    el.style.top = (0.5 - p.y * 0.5) * renderer.domElement.clientHeight + 'px';
    layer.appendChild(el);
    setTimeout(function () { el.remove(); }, 1150);
  }

  function bonk(lead) {
    Object.keys(actors).forEach(function (id) {
      var a = actors[id];
      if (a === lead || a.knock || a.root.position.distanceTo(lead.root.position) > 2.45) return;
      var v = a.root.position.clone().sub(lead.root.position).setY(0);
      if (v.lengthSq() < 0.001) v.set(0, 0, 1);
      a.knock = { t: 3.2, vel: v.normalize().multiplyScalar(3.6) };
      a.activity = null;
      a.tag.set(tagName(a) + ' · 💫 ล้มอยู่!', STATUS.error.color);
      var words = play.phrases || PHRASES;
      floatText(a.root.position, words[Math.floor(Math.random() * words.length)]);
    });
  }

  function knocked(a, dt, el) {
    var k = a.knock;
    k.t -= dt;
    a.root.position.addScaledVector(k.vel, dt);
    a.root.position.y = 0;
    k.vel.multiplyScalar(Math.pow(0.86, dt * 60));
    a.body.rotation.x += (-Math.PI / 2 - a.body.rotation.x) * 0.35;
    a.body.position.y += (0.20 - a.body.position.y) * 0.35;
    a.la.rotation.set(0.2, 0, 0); a.ra.rotation.set(0.2, 0, 0);
    a.ll.rotation.x = a.rl.rotation.x = 0;
    a.stars.visible = true;
    a.stars.rotation.y = el * 5.5;
    a.tag.sprite.position.y = 1.25;
    if (k.t > 0) return;
    a.knock = null;
    a.stars.visible = false;
    a.body.rotation.set(0, 0, 0);
    retag(a);   // the normal step() now walks it back to what its pane is doing
  }

  function drive(a, dt, el, now) {
    var k = play.keys, mx = (k.right ? 1 : 0) - (k.left ? 1 : 0), mz = (k.down ? 1 : 0) - (k.up ? 1 : 0);
    a.staff.visible = true;
    a.root.position.y = 0;
    if (play.fp) {
      play.until = now + CONTROL_MS;
      a.root.rotation.y -= mx * 2.4 * dt;
      if (mz) {
        a.root.position.x = THREE.MathUtils.clamp(a.root.position.x - Math.sin(a.root.rotation.y) * mz * 4 * dt, -13.8, 13.8);
        a.root.position.z = THREE.MathUtils.clamp(a.root.position.z - Math.cos(a.root.rotation.y) * mz * 4 * dt, -11.2, 9.8);
        stride(a, el);
      } else stand(a, el);
    } else if (mx || mz) {
      play.until = now + CONTROL_MS;
      var fwd = camera.getWorldDirection(new THREE.Vector3()).setY(0).normalize();
      var move = new THREE.Vector3().crossVectors(fwd, UP).multiplyScalar(mx).addScaledVector(fwd, -mz).normalize();
      a.root.position.addScaledVector(move, 5.4 * dt);
      a.root.position.x = THREE.MathUtils.clamp(a.root.position.x, -13.8, 13.8);
      a.root.position.z = THREE.MathUtils.clamp(a.root.position.z, -11.2, 9.8);
      turn(a, Math.atan2(move.x, move.z), dt);
      stride(a, el);
    } else stand(a, el);
    var shift = new THREE.Vector3(a.root.position.x, 1.05, a.root.position.z).sub(controls.target).multiplyScalar(0.14);
    if (!play.fp) {
      controls.target.add(shift);
      camera.position.add(shift);   // follow camera, as in the prototype
    }
    play.cool = Math.max(0, play.cool - dt);
    play.swing = Math.max(0, play.swing - dt);
    if (play.swing > 0) {
      var p = 1 - play.swing / SWING, wave = Math.sin(p * Math.PI);
      a.staff.rotation.set(wave * 0.45, -1.6 + p * 3.4, 0);
      a.body.rotation.y = wave * 0.65;
      a.ra.rotation.x = -wave * 1.5;
      if (p > 0.32 && !play.hit) { play.hit = true; bonk(a); }
    } else a.staff.rotation.set(0, 0, 0);
  }

  function step(a, dt, el, now) {
    var t = el + a.phase;
    if (a.id === 'lead') {
      if (now < play.until) return drive(a, dt, el, now);
      a.staff.visible = false;
    }
    if (a.knock) return knocked(a, dt, el);
    for (var q = 0; q < plugins.length; q++) if (plugins[q].step && plugins[q].step(a, dt, el, now)) return;
    if (a.mode === 'work' || a.mode === 'error') {
      if (!walk(a, a.seat, dt, el)) return;
      sit(a);
      turn(a, Math.PI, dt);
      if (a.mode === 'work') {
        a.la.rotation.x = Math.PI / 2.6 + Math.sin(t * 15) * 0.12;
        a.ra.rotation.x = Math.PI / 2.6 + Math.cos(t * 15) * 0.12;
        a.head.rotation.set(0.07, Math.sin(t * 1.3) * 0.14, 0);
      } else {
        a.head.rotation.x = 0.5;
      }
    } else if (a.mode === 'rest') {
      var spot = a.seat.clone().add(new THREE.Vector3(0.55, 0, 0.4));
      if (!walk(a, spot, dt, el)) return;
      stand(a, el);
    } else if (a.mode === 'ask' || a.mode === 'report') {
      if (!walk(a, leadSide(a), dt, el)) return;
      stand(a, el);
      var l = leadActor();
      if (l) turn(a, Math.atan2(l.root.position.x - a.root.position.x, l.root.position.z - a.root.position.z), dt);
      if (a.mode === 'ask') a.ra.rotation.set(Math.PI, 0, 0);
      else {
        a.la.rotation.x = Math.PI / 3 + Math.sin(t * 5) * 0.2;
        if (!a.until) a.until = now + 4000;
        else if (now > a.until) { setMode(a, a.data ? 'rest' : 'away', now); retag(a); }
      }
    } else {
      if (!a.activity || now > a.until) pickActivity(a, now);
      var act = a.activity;
      var far = Math.hypot(act.pos.x - a.root.position.x, act.pos.z - a.root.position.z) > (act.id === 'swim' ? 2.4 : 0.2);
      if (far) walk(a, act.pos, dt, el);
      else perform(a, act, el, dt);
    }
  }

  function tagName(a) {
    var name = a.nick || a.pos.label;
    return a.id === a.pos.role ? name : name + ' #' + a.id.split('#')[1];
  }
  function retag(a) {
    a.tag.set(tagName(a), STATUS[statusKey(a.mode)].color);
  }

  var lastT = 0, elapsed = 0, was = new THREE.Vector3();
  // which function moves this actor right now (names the culprit of a warp)
  function mover(a, now) {
    if (a.id === 'lead' && now < play.until) return 'drive';
    if (a.knock) return 'knocked';
    return 'step(' + a.mode + (a.activity ? ' ' + a.activity.id : '') + ')';
  }
  function frame(ms) {
    // after a stall move one small step, never the whole gap
    var dt = lastT ? Math.min((ms - lastT) / 1000, 0.05) : 0.033;
    lastT = ms;
    elapsed += dt;
    var now = Date.now();
    Object.keys(actors).forEach(function (id) {
      var a = actors[id];
      was.copy(a.root.position);
      step(a, dt, elapsed, now);
      if (was.distanceTo(a.root.position) > 0.5) warp(id, mover(a, now));
    });
    for (var j = slashes.length - 1; j >= 0; j--) {
      var sl = slashes[j];
      sl.t += dt;
      if (sl.t >= 0.32) {
        scene.remove(sl.mesh); sl.mesh.geometry.dispose(); sl.mesh.material.dispose();
        slashes.splice(j, 1);
      } else {
        sl.mesh.material.opacity = 0.92 * (1 - sl.t / 0.32);
        sl.mesh.scale.setScalar(1 + sl.t);
      }
    }
    for (var i = beams.length - 1; i >= 0; i--) {
      var b = beams[i];
      b.t += dt;
      var p = b.t / 2.4;
      if (p >= 1) {
        [b.tube, b.dot].forEach(function (o) { scene.remove(o); o.geometry.dispose(); o.material.dispose(); });
        beams.splice(i, 1);
      } else {
        b.dot.position.copy(b.curve.getPointAt((p * 2) % 1));
        b.tube.material.opacity = Math.sin(p * Math.PI) * 0.85;
      }
    }
    controls.update();
    var other = null;
    plugins.forEach(function (x) {
      if (x.frame) x.frame(dt, elapsed, now);
      if (x.view) other = x.view() || other;
    });
    if (tvObj) tvObj.update();
    // another scene (the building) replaces the room, labels included
    layer.style.display = other ? 'none' : '';
    renderer.render(other || scene, camera);
    if (!other) placeLabels();
  }

  function disposeTree(rootObj) {
    rootObj.traverse(function (o) {
      if (o.geometry) o.geometry.dispose();
      [].concat(o.material || []).forEach(function (m) {
        Object.keys(m).forEach(function (k) { if (m[k] && m[k].isTexture) m[k].dispose(); });
        m.dispose();
      });
      if (o.shadow && o.shadow.map) o.shadow.map.dispose();
    });
  }

  function theme(dark) {
    var bg = dark ? '#1b2232' : '#eef3f9';
    scene.background = new THREE.Color(bg);
    scene.fog = new THREE.Fog(bg, 30, 68);
    ambientLight.intensity = dark ? 0.42 : 0.78;
    hemiLight.intensity = dark ? 0.4 : 0.65;
    sunLight.intensity = dark ? 0.85 : 1.3;
  }

  sunLight.shadow.mapSize.set(1024, 1024);

  var ray = new THREE.Raycaster(), down = null;
  function pick(e) {
    var r = renderer.domElement.getBoundingClientRect();
    ray.setFromCamera(new THREE.Vector2((e.clientX - r.left) / r.width * 2 - 1, -(e.clientY - r.top) / r.height * 2 + 1), camera);
    var hit = ray.intersectObjects(clickable, false)[0];
    return hit ? actors[hit.object.userData.actor] || null : null;
  }
  function onDown(e) {
    renderer.domElement.focus({ preventScroll: true });
    down = { x: e.clientX, y: e.clientY };
  }
  // keys reach the scene only while its canvas has focus, so typing is never taken
  var DIR = { KeyW: 'up', ArrowUp: 'up', KeyS: 'down', ArrowDown: 'down', KeyA: 'left', ArrowLeft: 'left', KeyD: 'right', ArrowRight: 'right' };
  function onKey(e) {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    for (var q = 0; q < plugins.length; q++) if (plugins[q].key && plugins[q].key(e)) { e.preventDefault(); return; }
    var pressed = e.type === 'keydown', dir = DIR[e.code], hit = e.code === 'Space' || e.code === 'KeyF' || e.code === 'KeyJ';
    if (!dir && !hit) return;
    e.preventDefault();
    if (dir) play.keys[dir] = pressed;
    if (!pressed || !leadActor()) return;
    play.until = Date.now() + CONTROL_MS;
    if (hit) attack();
  }
  function onBlur() { play.keys = {}; }
  renderer.domElement.tabIndex = 0;
  renderer.domElement.setAttribute('aria-label', 'ฉากออฟฟิศ 3D — WASD หรือลูกศรเดิน, Space ตี');
  renderer.domElement.addEventListener('keydown', onKey);
  renderer.domElement.addEventListener('keyup', onKey);
  renderer.domElement.addEventListener('blur', onBlur);
  function onUp(e) {
    if (!down || Math.hypot(e.clientX - down.x, e.clientY - down.y) > 6) return;
    ray3(e);
    for (var q = 0; q < plugins.length; q++) if (plugins[q].click && plugins[q].click(ray, e)) { if (card) card.hidden = true; return; }
    showCard(pick(e), e);
  }
  function ray3(e) {
    var r = renderer.domElement.getBoundingClientRect();
    ray.setFromCamera(new THREE.Vector2((e.clientX - r.left) / r.width * 2 - 1, -(e.clientY - r.top) / r.height * 2 + 1), camera);
    return ray;
  }
  // double click on a character or its screen: that pane's terminal
  function onDouble(e) {
    var hit = ray3(e).intersectObjects(clickable, false)[0];
    var id = hit && (hit.object.userData.actor || hit.object.userData.screen);
    if (id && actors[id] && actors[id].data && hooks.onTerminal) { if (card) card.hidden = true; hooks.onTerminal(id); }
  }
  function onLost(e) {
    e.preventDefault();
    dispose();
    hooks.onFail && hooks.onFail('การ์ดจอหยุดทำงาน (WebGL context lost) — สลับกลับมุมมองข้อความ');
  }
  renderer.domElement.addEventListener('pointerdown', onDown);
  renderer.domElement.addEventListener('pointerup', onUp);
  if (!PIP) renderer.domElement.addEventListener('dblclick', onDouble);
  if (PIP) controls.enabled = false;
  renderer.domElement.addEventListener('webglcontextlost', onLost);

  var ctx = {
    scene: scene, group: officeGroup, camera: camera, controls: controls, renderer: renderer,
    container: container, layer: layer, actors: actors, desks: desks, screens: screens, clickable: clickable,
    mat: mat, mesh: mesh, makeLabel: makeLabel, dropLabel: dropLabel, walk: walk, stand: stand, sit: sit,
    turn: turn, stride: stride, retag: retag, tagName: tagName, play: play, leadActor: leadActor,
    floatText: floatText, attack: attack, disposeTree: disposeTree, resetCamera: resetCamera, ray: ray3,
    tv: function () { return tvObj; }, tvData: tvData, hooks: hooks, pip: PIP,
    lights: { ambient: ambientLight, hemi: hemiLight, sun: sunLight },
    dark: function () { return !!themed; }, retheme: function () { theme(themed); },
    // the project on screen rides along: Python refuses a command meant for another one
    send: function (name, args) { if (hooks.onCommand) hooks.onCommand(name, Object.assign({ project: project }, args || {})); }
  };
  var plugins = (window.OfficePlugins || []).map(function (make) { return make(ctx); });

  var applied = '', themed = null, project = null;
  // another project: the same roles are different people, so start them afresh
  function resetProject() {
    Object.keys(actors).forEach(removeActor);
    removedAt = {};
    first = true;
  }
  return {
    gpu: gpu,
    software: software,
    frameMs: software ? 50 : PIP ? 1000 / 30 : FRAME_MS,
    // shaders are the slow part: let the driver build them off the page thread
    compile: function () { return renderer.compileAsync(scene, camera); },
    apply: function (data, dark) {
      var key = JSON.stringify(data) + dark;
      if (key === applied) return;   // the page re-renders on every state push
      applied = key;
      // only on a real switch: a new Fog object makes three re-check every
      // material's program on the next frame
      if (project !== null && data.project !== project) resetProject();
      project = data.project;
      var retint = themed !== !!dark;
      if (retint) theme(themed = !!dark);
      applyData(data, Date.now());
      plugins.forEach(function (x) { if (x.apply) x.apply(data, retint); });
    },
    frame: frame,
    rewind: function () { lastT = 0; play.keys = {}; },
    resize: function (w, h) {
      if (!w || !h) return;
      viewW = w; viewH = h;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    },
    resetCamera: resetCamera,
    actor: function (id) { return actors[id] || null; },
    count: function () { return Object.keys(actors).length; },
    info: function () {
      return {
        actors: Object.keys(actors).map(function (id) { return id + ':' + actors[id].mode + (actors[id].knock ? ':knocked' : ''); }),
        lead: leadActor() && leadActor().root.position.toArray().map(function (n) { return Math.round(n * 100) / 100; }),
        cam: camera.position.toArray().map(function (n) { return Math.round(n * 100) / 100; }),
        pos: Object.keys(actors).reduce(function (o, id) { o[id] = actors[id].root.position.toArray(); return o; }, {}),
        desks: Object.keys(desks).length,
        geometries: renderer.info.memory.geometries,
        textures: renderer.info.memory.textures
      };
    },
    destroy: function () {
      plugins.forEach(function (x) { if (x.destroy) x.destroy(); });
      renderer.domElement.removeEventListener('webglcontextlost', onLost);
      controls.dispose();
      disposeTree(scene);
      Object.keys(screens).forEach(function (k) { screens[k].texture.dispose(); });
      renderer.dispose();
      renderer.forceContextLoss();
      renderer.domElement.remove();
      layer.remove();
    }
  };
}

// ── page side: card, loop, lifecycle ────────────────────────────────
function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }

function showCard(a, e) {
  if (!card) return;
  if (!a) { card.hidden = true; return; }
  var p = a.data, pos = a.pos;
  card.innerHTML = '<div class="o3-t"><span class="rl" style="background:' + esc(pos.color) + '"></span>' + esc(pos.label) + '</div>' +
    (p ? '<div>' + esc(p.statusText || 'ว่าง') + '</div>' + (p.task ? '<div>' + esc(p.task) + '</div>' : '') + (p.note ? '<div class="me">' + esc(p.note) + '</div>' : '') + '<div class="me">' + esc(p.model) + '</div><button class="b s" data-o3="go" data-role="' + esc(p.role) + '">ไปที่ terminal</button>'
       : '<div class="me">' + (pos.enabled ? 'ยังไม่มี pane' : 'ปิดตำแหน่ง') + '</div><div class="me">' + esc(pos.provider) + ' · ' + esc(pos.model) + '</div>');
  card.hidden = false;
  var box = host.getBoundingClientRect();
  card.style.left = Math.max(8, Math.min(e.clientX - box.left + 12, box.width - card.offsetWidth - 8)) + 'px';
  card.style.top = Math.max(8, Math.min(e.clientY - box.top + 12, box.height - card.offsetHeight - 8)) + 'px';
}

function mount(slot) {
  if (host) return;
  host = document.createElement('div');
  host.id = 'office';
  host.innerHTML = '<div class="o3-stage"></div><div class="o3-load" role="status">กำลังโหลดฉาก…</div>' +
    (PIP ? '' : '<div class="o3-dock" role="toolbar" aria-label="เครื่องมือฉาก"><button class="b s" data-o3="reset" title="กลับมุมกล้องเริ่มต้น" aria-label="รีเซ็ตกล้อง">⟲</button></div><div class="o3-hint" aria-hidden="true">WASD เดิน · Space ตี</div>') +
    '<div class="o3-card cd" hidden></div>';
  slot.appendChild(host);
  card = host.querySelector('.o3-card');
  host.addEventListener('click', function (e) {
    var tag = e.target.closest('[data-actor]');
    if (tag) { world && showCard(world.actor(tag.getAttribute('data-actor')), e); return; }
    var b = e.target.closest('[data-o3]');
    if (!b) return;
    e.stopPropagation();
    if (b.getAttribute('data-o3') === 'reset') world && world.resetCamera();
    else { card.hidden = true; hooks.onTerminal && hooks.onTerminal(b.getAttribute('data-role')); }
  });
  document.addEventListener('pointerdown', function (e) { if (card && !host.contains(e.target)) card.hidden = true; });
  if (window.ResizeObserver) new ResizeObserver(function () { world && world.resize(host.clientWidth, host.clientHeight); }).observe(host);
}

var lastFrame = 0;
function loop(ms) {
  rafId = requestAnimationFrame(loop);
  if (!world || ms - lastFrame < world.frameMs - 2) return;
  lastFrame = ms;
  meter(ms);
}

function stop() {
  if (rafId) cancelAnimationFrame(rafId);
  rafId = 0;
  perf.prev = perf.since = 0;   // a pause is not a frame gap
}

/* Entered / state pushed while the 3D view is on screen. */
function show(slot, data, dark) {
  mount(slot);
  clearTimeout(disposeTimer);
  disposeTimer = 0;
  host.hidden = false;
  last = { data: data, dark: dark };
  if (!world || building) {
    // building the scene blocks the page: paint the loading text first
    host.querySelector('.o3-load').hidden = false;
    if (!world && !building) building = requestAnimationFrame(function () { setTimeout(build, 0); });
    return true;
  }
  var t = performance.now();
  world.apply(data, dark);
  perf.applyMax = Math.max(perf.applyMax, performance.now() - t);
  perf.pushes++;
  if (!rafId && !document.hidden) { world.rewind(); rafId = requestAnimationFrame(loop); }
  return true;
}

function build() {
  if (world || !host || host.hidden || document.hidden) { building = 0; return; }   // left meanwhile
  var t0 = performance.now(), t1, w;
  function fail(err) {
    console.error(err);
    building = 0;
    dispose();
    hooks.onFail && hooks.onFail('เครื่องนี้ใช้ WebGL ไม่ได้ — สลับกลับมุมมองข้อความ');
  }
  try {
    w = world = createWorld(host.querySelector('.o3-stage'));
    w.resize(host.clientWidth, host.clientHeight);
    w.apply(last.data, last.dark);
  } catch (err) { return fail(err); }
  t1 = performance.now();
  w.compile().then(function () {
    if (world !== w) { building = 0; return; }
    var t2 = performance.now();
    try { w.rewind(); w.frame(t2); } catch (err) { return fail(err); }
    building = 0;
    host.querySelector('.o3-load').hidden = true;
    hooks.onReady && hooks.onReady({ gpu: w.gpu, software: w.software, buildMs: Math.round(t1 - t0),
      compileMs: Math.round(t2 - t1), firstFrameMs: Math.round(performance.now() - t2) });
    if (!host.hidden) show(host.parentNode, last.data, last.dark);
  }, fail);
}

/* Left the 3D view, or the window is minimised / hidden: no frames at all, and
   after 5 minutes give the memory back. */
function pause() {
  stop();
  if (world && !disposeTimer) disposeTimer = setTimeout(dispose, DISPOSE_AFTER_MS);
}

function dispose() {
  stop();
  clearTimeout(disposeTimer);
  disposeTimer = 0;
  if (card) card.hidden = true;
  if (world) { var w = world; world = null; w.destroy(); }
}

function hide() {
  if (host) host.hidden = true;
  pause();
}

document.addEventListener('visibilitychange', function () {
  if (document.hidden) pause();
  else if (host && !host.hidden && last) show(host.parentNode, last.data, last.dark);
});

window.Office = {
  hooks: hooks,
  show: show,
  hide: hide,
  pause: pause,
  resume: function () { if (host && !host.hidden && last) show(host.parentNode, last.data, last.dark); },
  chromeRender: function (ms) { if (rafId) perf.chromeMax = Math.max(perf.chromeMax, ms); },
  perf: perfSummary,
  dispose: dispose,
  info: function () { return world ? Object.assign({ running: !!rafId }, world.info()) : { running: !!rafId, world: null }; }
};
})();
