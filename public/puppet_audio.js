// AI 皮套 · 音频总线：WebAudio 解码播放 + RMS 电平（驱动口型）
// 从 puppet.js 按职责拆出；依赖运行期的 window.PuppetBridge（由 puppet.js 提供）。
(function () {
  'use strict';

  var audio = {
    ctx: null, analyser: null, buf: null, queue: [], playing: false,
    ensure: function () {
      if (this.ctx) return this.ctx;
      var AC = window.AudioContext || window.webkitAudioContext;
      this.ctx = new AC();
      this.analyser = this.ctx.createAnalyser();
      this.analyser.fftSize = 1024;
      this.analyser.smoothingTimeConstant = 0.55;
      this.analyser.connect(this.ctx.destination);
      this.buf = new Uint8Array(this.analyser.fftSize);
      return this.ctx;
    },
    resume: function () {
      this.ensure();
      if (this.ctx.state === 'suspended') return this.ctx.resume();
      return Promise.resolve();
    },
    level: function () {
      if (!this.analyser) return 0;
      this.analyser.getByteTimeDomainData(this.buf);
      var sum = 0, n = this.buf.length;
      for (var i = 0; i < n; i++) { var v = (this.buf[i] - 128) / 128; sum += v * v; }
      return Math.sqrt(sum / n);
    },
    push: function (url, text, id) {
      this.queue.push({ url: url, text: text, id: id });
      if (!this.playing) this.next();
    },
    next: function () {
      var self = this;
      var bridge = window.PuppetBridge;
      if (!this.queue.length) { this.playing = false; if (bridge) bridge.onIdle(); return; }
      this.playing = true;
      var item = this.queue.shift();
      this.ensure();
      self.resume().then(function () { return fetch(item.url, {credentials:'same-origin'}); })
        .then(function (r) { if (!r.ok) throw new Error('音频 ' + r.status); return r.arrayBuffer(); })
        .then(function (ab) { return self.ctx.decodeAudioData(ab); })
        .then(function (buf) {
          var src = self.ctx.createBufferSource();
          src.buffer = buf;
          src.connect(self.analyser);
          function report(phase) {
            return fetch('/pilot/playback', { credentials:'same-origin', method:'POST', headers:{'Content-Type':'application/json'},
              body:JSON.stringify({id:item.id, phase:phase, at:Date.now()}) }).catch(function () {});
          }
          src.onended = function () { report('ended'); self.next(); };
          if (bridge) bridge.onStart(item.text, buf.duration);
          src.start();
          if (self.ctx.state === 'running') report('started');
        }).catch(function (e) {
          console.warn('[audio]', e.message);
          if (bridge) bridge.setChip('音频失败: ' + e.message, 'bad');
          self.next();
        });
    }
  };

  window.PuppetAudio = audio;
})();
