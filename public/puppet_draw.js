// AI 皮套 · Canvas 2D 绘制：画布适配 + 皮套逐部件绘制（零依赖）
// 从 puppet.js 按职责拆出；运行期读取 window.PuppetState（由 puppet.js 提供）。
(function () {
  'use strict';

  var W = 1080, H = 1350;
  var canvas = document.getElementById('stage');
  var ctx = canvas.getContext('2d');
  var view = { scale: 1, dx: 0, dy: 0 };

  function resize() {
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var cw = window.innerWidth, ch = window.innerHeight;
    canvas.width = Math.floor(cw * dpr);
    canvas.height = Math.floor(ch * dpr);
    canvas.style.width = cw + 'px';
    canvas.style.height = ch + 'px';
    var s = Math.min(cw / W, ch / H);
    view.scale = s * dpr;
    view.dx = (cw * dpr - W * s * dpr) / 2;
    view.dy = (ch * dpr - H * s * dpr) / 2;
  }
  window.addEventListener('resize', resize);

  function rr(c, x, y, w, h, r) {
    c.beginPath();
    c.moveTo(x + r, y);
    c.arcTo(x + w, y, x + w, y + h, r);
    c.arcTo(x + w, y + h, x, y + h, r);
    c.arcTo(x, y + h, x, y, r);
    c.arcTo(x, y, x + w, y, r);
    c.closePath();
  }

  var SKIN = '#ffe3d6', SKIN_D = '#f2c3af', HAIR = '#3a3050', HAIR_L = '#5b4d78';
  var CLOTH = '#4a5c85', CLOTH_D = '#2a3550';

  function drawPuppet() {
    var state = window.PuppetState || { mouth: 0, blink: 0, breath: 0, sway: 0, tilt: 0, gaze: { x: 0, y: 0 } };
    var m = state.mouth;
    var breathe = Math.sin(state.breath) * 5;
    var sway = Math.sin(state.sway);
    var headX = 540 + sway * 8;
    var headY = 490 + breathe * 0.5;
    var tilt = state.tilt + sway * 0.01;
    var eyeOpen = 1 - state.blink;

    ctx.save();
    ctx.translate(view.dx, view.dy);
    ctx.scale(view.scale, view.scale);
    ctx.clearRect(-view.dx / view.scale, -view.dy / view.scale, W + 2, H + 2);

    // 后发（先画，下半截被身体压住）
    ctx.save();
    ctx.translate(headX, headY);
    ctx.rotate(tilt);
    ctx.fillStyle = HAIR;
    ctx.beginPath();
    ctx.moveTo(0, -336);
    ctx.bezierCurveTo(214, -336, 330, -196, 322, 30);
    ctx.bezierCurveTo(316, 250, 336, 520, 276, 720);
    ctx.quadraticCurveTo(140, 776, 0, 748);
    ctx.quadraticCurveTo(-140, 776, -276, 720);
    ctx.bezierCurveTo(-336, 520, -316, 250, -322, 30);
    ctx.bezierCurveTo(-330, -196, -214, -336, 0, -336);
    ctx.closePath();
    ctx.fill();
    ctx.restore();

    // 身体
    ctx.save();
    ctx.translate(0, breathe);
    var cg = ctx.createLinearGradient(0, 820, 0, 1350);
    cg.addColorStop(0, CLOTH);
    cg.addColorStop(1, CLOTH_D);
    ctx.fillStyle = cg;
    ctx.beginPath();
    ctx.moveTo(540 - 336, 1350);
    ctx.bezierCurveTo(540 - 326, 1010, 540 - 224, 872, 540 - 104, 838);
    ctx.quadraticCurveTo(540, 884, 540 + 104, 838);
    ctx.bezierCurveTo(540 + 224, 872, 540 + 326, 1010, 540 + 336, 1350);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = '#f2f5ff';
    ctx.beginPath();
    ctx.moveTo(540 - 108, 830);
    ctx.quadraticCurveTo(540 - 60, 900, 540, 918);
    ctx.quadraticCurveTo(540 + 60, 900, 540 + 108, 830);
    ctx.quadraticCurveTo(540 + 40, 856, 540, 856);
    ctx.quadraticCurveTo(540 - 40, 856, 540 - 108, 830);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = '#e2607d';
    ctx.beginPath();
    ctx.ellipse(540, 906, 32, 24, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();

    // 脖子
    ctx.fillStyle = SKIN_D;
    rr(ctx, 540 - 54, 690, 108, 150, 40);
    ctx.fill();

    // 头
    ctx.save();
    ctx.translate(headX, headY);
    ctx.rotate(tilt);

    [-1, 1].forEach(function (s) {
      ctx.fillStyle = SKIN;
      ctx.beginPath();
      ctx.ellipse(s * 246, 44, 28, 44, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = 'rgba(210,150,138,.45)';
      ctx.lineWidth = 5;
      ctx.beginPath();
      ctx.ellipse(s * 246, 44, 12, 23, 0, 0, Math.PI * 2);
      ctx.stroke();
    });

    var fg = ctx.createRadialGradient(0, -50, 40, 0, 30, 300);
    fg.addColorStop(0, '#fff1ea');
    fg.addColorStop(0.72, SKIN);
    fg.addColorStop(1, SKIN_D);
    ctx.fillStyle = fg;
    ctx.beginPath();
    ctx.moveTo(0, -262);
    ctx.bezierCurveTo(172, -262, 250, -140, 250, 24);
    ctx.bezierCurveTo(250, 168, 132, 268, 0, 268);
    ctx.bezierCurveTo(-132, 268, -250, 168, -250, 24);
    ctx.bezierCurveTo(-250, -140, -172, -262, 0, -262);
    ctx.closePath();
    ctx.fill();

    [-1, 1].forEach(function (s) {
      var g = ctx.createRadialGradient(s * 168, 138, 4, s * 168, 138, 66);
      g.addColorStop(0, 'rgba(255,132,146,.5)');
      g.addColorStop(1, 'rgba(255,132,146,0)');
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.ellipse(s * 168, 138, 66, 42, 0, 0, Math.PI * 2);
      ctx.fill();
    });

    [-1, 1].forEach(function (s) {
      ctx.save();
      ctx.translate(s * 110, 26);
      ctx.scale(1, Math.max(0.05, eyeOpen));
      ctx.fillStyle = '#fffefd';
      ctx.beginPath();
      ctx.ellipse(0, 0, 58, 64, 0, 0, Math.PI * 2);
      ctx.fill();
      var ig = ctx.createRadialGradient(0, 14, 6, 0, 8, 48);
      ig.addColorStop(0, '#a68cff');
      ig.addColorStop(0.55, '#6246cf');
      ig.addColorStop(1, '#2a1d63');
      ctx.fillStyle = ig;
      ctx.beginPath();
      ctx.ellipse(state.gaze.x * 12, 6 + state.gaze.y * 8, 42, 48, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = '#140e2c';
      ctx.beginPath();
      ctx.ellipse(state.gaze.x * 12, 8 + state.gaze.y * 8, 18, 23, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = 'rgba(255,255,255,.94)';
      ctx.beginPath();
      ctx.ellipse(-15 + state.gaze.x * 6, -16, 13, 15, -0.4, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = 'rgba(255,255,255,.5)';
      ctx.beginPath();
      ctx.ellipse(17, 24, 6, 7, 0.3, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = '#241a38';
      ctx.lineWidth = 10;
      ctx.lineCap = 'round';
      ctx.beginPath();
      ctx.arc(0, 8, 60, Math.PI * 1.04, Math.PI * 1.96);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(s * 56, -22);
      ctx.quadraticCurveTo(s * 74, -34, s * 82, -48);
      ctx.stroke();
      ctx.restore();

      ctx.strokeStyle = '#4c4064';
      ctx.lineWidth = 8;
      ctx.lineCap = 'round';
      ctx.beginPath();
      ctx.moveTo(s * 70, -62 - m * 6);
      ctx.quadraticCurveTo(s * 112, -84 - m * 8, s * 152, -60 - m * 4);
      ctx.stroke();
    });

    ctx.strokeStyle = 'rgba(198,140,126,.7)';
    ctx.lineWidth = 6;
    ctx.lineCap = 'round';
    ctx.beginPath();
    ctx.moveTo(-3, 112);
    ctx.quadraticCurveTo(9, 124, -3, 132);
    ctx.stroke();

    var mw = 28 + 34 * m;
    var mh = 5 + 48 * m;
    var my = 176;
    if (m < 0.05) {
      ctx.strokeStyle = '#c8697a';
      ctx.lineWidth = 8;
      ctx.beginPath();
      ctx.moveTo(-22, my - 2);
      ctx.quadraticCurveTo(0, my + 14, 22, my - 2);
      ctx.stroke();
    } else {
      var mg = ctx.createLinearGradient(0, my - mh, 0, my + mh);
      mg.addColorStop(0, '#8e3044');
      mg.addColorStop(1, '#571325');
      ctx.fillStyle = mg;
      ctx.beginPath();
      ctx.ellipse(0, my, mw, mh, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = 'rgba(255,255,255,.92)';
      ctx.beginPath();
      ctx.ellipse(0, my - mh * 0.7, mw * 0.78, Math.max(2, mh * 0.24), 0, 0, Math.PI * 2);
      ctx.fill();
      if (m > 0.34) {
        ctx.fillStyle = '#e07d88';
        ctx.beginPath();
        ctx.ellipse(0, my + mh * 0.52, mw * 0.58, mh * 0.34, 0, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.strokeStyle = '#a8434f';
      ctx.lineWidth = 5;
      ctx.beginPath();
      ctx.ellipse(0, my, mw, mh, 0, 0, Math.PI * 2);
      ctx.stroke();
    }

    // 前发（刘海）
    ctx.fillStyle = HAIR;
    ctx.beginPath();
    ctx.moveTo(-252, 10);
    ctx.bezierCurveTo(-262, -206, -150, -302, 0, -302);
    ctx.bezierCurveTo(150, -302, 262, -206, 252, 10);
    ctx.lineTo(214, -44);
    ctx.quadraticCurveTo(178, -128, 126, -152);
    ctx.quadraticCurveTo(74, -108, 32, -168);
    ctx.quadraticCurveTo(-18, -116, -66, -158);
    ctx.quadraticCurveTo(-128, -118, -184, -146);
    ctx.lineTo(-252, 10);
    ctx.closePath();
    ctx.fill();

    ctx.strokeStyle = 'rgba(150,132,190,.5)';
    ctx.lineWidth = 7;
    ctx.lineCap = 'round';
    ctx.beginPath();
    ctx.moveTo(-152, -214);
    ctx.quadraticCurveTo(-64, -256, 44, -242);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(116, -232);
    ctx.quadraticCurveTo(178, -204, 206, -152);
    ctx.stroke();

    // 侧发
    [-1, 1].forEach(function (s) {
      ctx.fillStyle = HAIR;
      ctx.beginPath();
      ctx.moveTo(s * 250, -40);
      ctx.bezierCurveTo(s * 268, 120, s * 252, 280, s * 216, 400);
      ctx.quadraticCurveTo(s * 178, 420, s * 168, 372);
      ctx.bezierCurveTo(s * 200, 250, s * 214, 110, s * 198, -30);
      ctx.closePath();
      ctx.fill();
      ctx.fillStyle = HAIR_L;
      ctx.beginPath();
      ctx.ellipse(s * 210, 60, 7, 40, s * 0.08, 0, Math.PI * 2);
      ctx.fill();
    });

    ctx.strokeStyle = HAIR;
    ctx.lineWidth = 11;
    ctx.beginPath();
    ctx.moveTo(8, -300);
    ctx.quadraticCurveTo(44, -364 + sway * 8, 100, -352);
    ctx.stroke();

    ctx.restore();
    ctx.restore();
  }

  window.PuppetDraw = { W: W, H: H, resize: resize, draw: drawPuppet };
})();
