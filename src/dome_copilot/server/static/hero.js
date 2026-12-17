/* The moving network behind the home page's title, as on DOME Observatory (hero-network.ts there).
   Decoration only. It stops off screen and in a hidden tab, and stays still for a person who asked
   their system for less motion. */
(() => {
  'use strict';

  const canvas = document.getElementById('hero-network');
  const ctx = canvas && canvas.getContext('2d');
  if (!ctx) return;

  const PRIMARY = '16, 51, 68';
  const ACCENT = '246, 103, 41';
  const LINK = 150;
  const REACH = 190;
  const CALM_OVER = 'a, button, h1, h2, p';
  const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  let nodes = [];
  let width = 0;
  let height = 0;
  let pointer = null;
  let frame = 0;
  let visible = true;

  // The same field on every visit.
  function generator(seed) {
    let a = seed;
    return () => {
      a = (a + 0x6d2b79f5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function seed() {
    const random = generator(20260907);
    const count = Math.min(195, Math.round((width * height) / 4000));
    nodes = Array.from({ length: count }, (_, i) => ({
      x: random() * width,
      y: random() * height,
      vx: (random() - 0.5) * 0.3,
      vy: (random() - 0.5) * 0.3,
      r: 1.6 + random() * 1.8,
      accent: i % 9 === 0,
    }));
  }

  // 1 at the pointer, falling to 0 at REACH.
  function near(x, y) {
    if (!pointer) return 0;
    const distance = Math.hypot(pointer.x - x, pointer.y - y);
    return distance < REACH ? 1 - distance / REACH : 0;
  }

  function step() {
    for (const node of nodes) {
      const pull = near(node.x, node.y) * 0.035;
      if (pull) {
        const distance = Math.hypot(pointer.x - node.x, pointer.y - node.y) || 1;
        node.vx += ((pointer.x - node.x) / distance) * pull;
        node.vy += ((pointer.y - node.y) / distance) * pull;
      }
      if (Math.hypot(node.vx, node.vy) > 0.22) {
        node.vx *= 0.97;
        node.vy *= 0.97;
      }
      node.x += node.vx;
      node.y += node.vy;
      if (node.x < 0 || node.x > width) node.vx = -node.vx;
      if (node.y < 0 || node.y > height) node.vy = -node.vy;
      node.x = Math.max(0, Math.min(width, node.x));
      node.y = Math.max(0, Math.min(height, node.y));
    }
  }

  function line(x1, y1, x2, y2, colour) {
    ctx.strokeStyle = colour;
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();
  }

  function dot(x, y, radius, colour) {
    ctx.fillStyle = colour;
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.fill();
  }

  function draw() {
    ctx.clearRect(0, 0, width, height);
    ctx.lineWidth = 1;
    nodes.forEach((a, i) => {
      for (const b of nodes.slice(i + 1)) {
        const distance = Math.hypot(a.x - b.x, a.y - b.y);
        if (distance > LINK) continue;
        const strength = 1 - distance / LINK;
        const glow = near((a.x + b.x) / 2, (a.y + b.y) / 2);
        const colour = glow ? `rgba(${ACCENT}, ${(0.15 + 0.55 * glow) * strength})` : `rgba(${PRIMARY}, ${0.26 * strength})`;
        line(a.x, a.y, b.x, b.y, colour);
      }
    });
    for (const node of nodes) {
      const glow = near(node.x, node.y);
      if (glow) line(node.x, node.y, pointer.x, pointer.y, `rgba(${ACCENT}, ${0.4 * glow})`);
      if (node.accent) dot(node.x, node.y, node.r + 5, `rgba(${ACCENT}, 0.16)`);
      const lit = node.accent || glow > 0.35;
      dot(node.x, node.y, node.r + glow * 1.2, lit ? `rgba(${ACCENT}, ${0.7 + 0.3 * glow})` : `rgba(${PRIMARY}, 0.36)`);
    }
  }

  function tick() {
    frame = 0;
    if (!visible || document.hidden || !width) return;
    step();
    draw();
    frame = requestAnimationFrame(tick);
  }

  function run() {
    if (!still && !frame) frame = requestAnimationFrame(tick);
  }

  function leave() {
    pointer = null;
    if (still) draw();
  }

  function move(event) {
    if (event.pointerType === 'touch') return;
    if (event.target.closest(CALM_OVER)) {
      leave();
      return;
    }
    const box = canvas.getBoundingClientRect();
    pointer = { x: event.clientX - box.left, y: event.clientY - box.top };
    if (still) draw();
  }

  new ResizeObserver(() => {
    const box = canvas.getBoundingClientRect();
    if (!box.width || !box.height) return;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    ({ width, height } = box);
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    seed();
    draw();
    run();
  }).observe(canvas);
  new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    run();
  }).observe(canvas);
  canvas.parentElement.addEventListener('pointermove', move, { passive: true });
  canvas.parentElement.addEventListener('pointerleave', leave, { passive: true });
  document.addEventListener('visibilitychange', run);
})();
