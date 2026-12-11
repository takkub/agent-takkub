/* The corner view of the office (view mode "pip"): same scene, 30 fps at 1x.
   Python feeds it through window.pipShow(). Drag moves it to another corner,
   double click opens the full 3D view. */
(function () {
  'use strict';
  var bridge = null, corner = 3, down = null, project = '';
  var stage = document.getElementById('stage');
  function send(name, args) { if (bridge) bridge.command(name, JSON.stringify(args || {})); }
  window.pipShow = function (data, dark) {
    document.body.className = dark ? 'cp' : 'cp light';
    corner = data.look.pipCorner;
    project = data.project;
    window.Office.show(stage, data, dark);
  };
  window.Office.hooks.onFail = function () { send('viewMode', { mode: 'text' }); };
  document.addEventListener('dblclick', function () { send('viewMode', { mode: '3d' }); });
  document.addEventListener('pointerdown', function (e) { down = { x: e.screenX, y: e.screenY }; document.body.setPointerCapture(e.pointerId); });
  document.addEventListener('pointerup', function (e) {
    if (!down) return;
    var dx = e.screenX - down.x, dy = e.screenY - down.y, to = corner;
    down = null;
    if (Math.abs(dx) > 40) to = dx > 0 ? to | 1 : to & ~1;
    if (Math.abs(dy) > 40) to = dy > 0 ? to | 2 : to & ~2;
    if (to !== corner) send('officePipCorner', { corner: corner = to, project: project });
  });
  new QWebChannel(qt.webChannelTransport, function (ch) { bridge = ch.objects.Cockpit; send('pipReady'); });
})();
