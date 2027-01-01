// AI 皮套渲染 + 音频驱动口型（Canvas 2D，零依赖）
// 结构：AudioBus(取 RMS, puppet_audio.js) -> Puppet(绘制, puppet_draw.js) -> Bridge(SSE 收播报)
// 换真 Live2D 时只需实现同一套适配器接口：setMouth(v) / setSpeaking(b) / setText(t) / tick(dt)
// 本文件是门面：状态 + 主循环 + SSE 桥；音频与绘制在 puppet_audio.js / puppet_draw.js。
(function () {
  'use strict';

  var params = new URLSearchParams(location.search);
  var CLEAN = params.get('clean') === '1';
  var MOUTH_GAIN = Number(params.get('gain') || 1.9);
  if (CLEAN) document.body.classList.add('clean');

  var audio = window.PuppetAudio;
  var drawMod = window.PuppetDraw;

  var state = {
    mouth: 0, speaking: false, blink: 0, breath: 0, sway: 0,
    gaze: { x: 0, y: 0 }, tilt: 0, nextBlinkAt: 0, energy: 0
  };
  window.PuppetState = state;

  var last = 0;
  function frame(now) {
    var dt = last ? Math.min(0.05, (now - last) / 1000) : 0.016;
    last = now;
    var t = now / 1000;
    state.breath += dt * 1.5;
    state.sway += dt * 0.9;
    if (now > state.nextBlinkAt) {
      state.blink = 1;
      state.nextBlinkAt = now + 2600 + Math.random() * 3600;
      setTimeout(function () { state.blink = 0; }, 130);
    }
    var lv = audio.playing ? audio.level() : 0;
    state.energy = state.energy * 0.8 + lv * 0.2;
    var target = 0;
    if (audio.playing) target = Math.min(1, Math.pow(Math.max(0, lv) * MOUTH_GAIN, 0.75));
    else target = Math.max(0, Math.sin(t * 2) * 0.02);
    if (typeof window.FORCE_MOUTH === 'number') target = window.FORCE_MOUTH;
    var k = target > state.mouth ? 0.55 : 0.2;
    state.mouth += (target - state.mouth) * k;
    state.tilt = -state.mouth * 0.018 + state.energy * 0.14;
    drawMod.draw();
    requestAnimationFrame(frame);
  }

  var Bridge = {
    es: null,
    onStart: function (text, dur) {
      this.showSubtitle(text, dur);
      this.setChip('播报中', 'ok');
    },
    onIdle: function () {
      this.setChip('已连接', 'ok');
      var el = document.getElementById('subtitle');
      setTimeout(function () { if (!audio.playing) el.classList.remove('show'); }, 600);
    },
    showSubtitle: function (text, dur) {
      var el = document.getElementById('subtitle');
      el.textContent = text;
      el.classList.add('show');
      clearTimeout(this._t);
      this._t = setTimeout(function () { el.classList.remove('show'); }, (dur + 1.2) * 1000);
    },
    pushDanmaku: function (user, text) {
      var box = document.getElementById('danmaku');
      if (!box) return;
      var el = document.createElement('div');
      el.className = 'dm';
      var b = document.createElement('b');
      b.textContent = (user || '观众') + '：';
      el.appendChild(b);
      el.appendChild(document.createTextNode(text || ''));
      box.appendChild(el);
      while (box.childNodes.length > 6) box.removeChild(box.firstChild);
      setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 22000);
    },
    setChip: function (txt, cls) {
      var chip = document.getElementById('chip');
      if (!chip) return;
      document.getElementById('chipText').textContent = txt;
      chip.className = cls || '';
    },
    connect: function () {
      var self = this;
      if (this.es) this.es.close();
      fetch('/session', { credentials:'same-origin', cache:'no-store' })
        .then(function (r) { if (!r.ok) throw new Error('会话授权失败 ' + r.status); })
        .then(function () {
          var es = new EventSource('/events');
          self.es = es;
          es.onopen = function () { self.setChip('已连接', 'ok'); };
          es.onerror = function () { self.setChip('连接断开，重试中…', 'bad'); };
          es.onmessage = function (ev) {
            var msg;
            try { msg = JSON.parse(ev.data); } catch (e) { return; }
            if (msg.type === 'hello') { self.setChip('已连接 · ' + (msg.voice || ''), 'ok'); return; }
            if (msg.type === 'say') { audio.resume().then(function () { audio.push(msg.url, msg.text, msg.id); }); return; }
            if (msg.type === 'danmaku') { self.pushDanmaku(msg.user, msg.text); return; }
            if (msg.type === 'error') { self.setChip('服务端错误: ' + msg.message, 'bad'); }
          };
        }).catch(function (e) { self.setChip(e.message, 'bad'); });
    }
  };
  window.PuppetBridge = Bridge;

  function boot() {
    var gate = document.getElementById('gate');
    if (gate) gate.classList.add('hide');
    audio.ensure();
    audio.resume();
    Bridge.connect();
  }
  var bs = document.getElementById('btnStart');
  if (bs) bs.addEventListener('click', boot);
  var bt = document.getElementById('btnTest');
  if (bt) bt.addEventListener('click', function () {
    audio.resume();
    fetch('/say', {
      credentials: 'same-origin',
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: '大家好，我是 AI 主播，这是一条测试播报。' })
    }).catch(function (e) { Bridge.setChip('请求失败: ' + e.message, 'bad'); });
  });

  drawMod.resize();
  requestAnimationFrame(frame);
  if (params.get('auto') === '1' || CLEAN) boot();
  setTimeout(function () { if (!Bridge.es) Bridge.connect(); }, 800);
})();
