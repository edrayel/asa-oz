/* Asa-OZ™ confetti — a lightweight canvas confetti burst.
   No dependencies. window.AsaConfetti.burst(canvas, opts) fires a short,
   self-cleaning shower of paper pieces in the brand palette. */
(function () {
  var COLORS = ['#2b2118', '#a67b5b', '#8a9a7b', '#c96f4a', '#faf5ec', '#d4a373'];

  function burst(canvas, opts) {
    opts = opts || {};
    var count = opts.count || 140;
    var ctx = canvas.getContext('2d');
    var dpr = window.devicePixelRatio || 1;
    var w = canvas.clientWidth || window.innerWidth;
    var h = canvas.clientHeight || window.innerHeight;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    var pieces = [];
  for (var i = 0; i < count; i++) {
    pieces.push({
      x: Math.random() * w,
      y: -20 - Math.random() * h * 0.4,
      r: 4 + Math.random() * 6,
      vx: -1.5 + Math.random() * 3,
      vy: 2 + Math.random() * 3.5,
      rot: Math.random() * Math.PI,
      vr: -0.2 + Math.random() * 0.4,
      color: COLORS[(Math.random() * COLORS.length) | 0],
      shape: Math.random() < 0.5 ? 'rect' : 'circle'
    });
  }

  var start = null;
  var duration = opts.duration || 4200;

  function frame(ts) {
    if (start === null) start = ts;
    var elapsed = ts - start;
    ctx.clearRect(0, 0, w, h);
    for (var i = 0; i < pieces.length; i++) {
      var p = pieces[i];
      p.x += p.vx;
      p.y += p.vy;
      p.vy += 0.03;      // gravity
      p.vx *= 0.995;     // drag
      p.rot += p.vr;
      ctx.save();
      ctx.translate(p.x, p.y);
      ctx.rotate(p.rot);
      ctx.fillStyle = p.color;
      if (p.shape === 'rect') {
        ctx.fillRect(-p.r, -p.r * 0.6, p.r * 2, p.r * 1.2);
      } else {
        ctx.beginPath();
        ctx.arc(0, 0, p.r, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
    }
    if (elapsed < duration) {
      requestAnimationFrame(frame);
    } else {
      ctx.clearRect(0, 0, w, h);
    }
  }
  requestAnimationFrame(frame);
  }

  window.AsaConfetti = { burst: burst };
})();