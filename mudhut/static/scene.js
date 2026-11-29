"use strict";
// Painted block-world covers for servers that have no picture of their own. Each canvas carries
// data-k (forest | snow | castle) and data-s (a seed), so the same server always gets the same view.
const Scenes = (() => {
  const SCN = {
    forest: { sky: ["#f4b46c", "#f6dcaa", "#bfdbe4"], sun: [.7, .34, "#fff0c0"], layers: ["#9aa774", "#6c8c52", "#437338"], water: "#4c88a0", land: "#3b6a31", tree: "#2c5b2a", trunk: "#5a3d26", trees: 15 },
    snow: { sky: ["#b7d3ea", "#dbe9f4", "#f4f8fb"], sun: [.25, .3, "#ffffff"], layers: ["#aebfd1", "#d5e1ea", "#f4f8fa"], water: "#6f9cbf", land: "#f1f6f8", tree: "#2c5a47", trunk: "#4d3a2a", trees: 13 },
    castle: { sky: ["#5d4b8c", "#df8a6c", "#f7c68b"], sun: [.28, .52, "#ffe3a9"], layers: ["#74608a", "#4d476c", "#323553"], water: "#3d5079", land: "#2b3a4c", tree: "#1f3a38", trunk: "#2a2230", trees: 7, castle: 1 },
  };
  const B = 4;
  const cache = new Map();
  const rng = (s) => () => (s = (s * 1664525 + 1013904223) >>> 0) / 4294967296;
  const rgb = (h) => [1, 3, 5].map((i) => parseInt(h.substr(i, 2), 16));
  const mix = (a, b, t) => { const x = rgb(a), y = rgb(b); return `rgb(${x.map((v, i) => Math.round(v + (y[i] - v) * t)).join(",")})`; };

  function draw(kind, seed, W, H) {
    const k = SCN[kind] || SCN.forest, r = rng(seed || 7);
    const c = document.createElement("canvas"); c.width = W; c.height = H;
    const x = c.getContext("2d"), wy = Math.round(H * .76 / B) * B;
    for (let j = 0; j < H; j += B) {
      const t = j / wy;
      x.fillStyle = t < .55 ? mix(k.sky[0], k.sky[1], t / .55) : mix(k.sky[1], k.sky[2], Math.min(1, (t - .55) / .45));
      x.fillRect(0, j, W, B);
    }
    const sx = k.sun[0] * W, sy = k.sun[1] * H;
    for (let i = 0; i < W; i += B) for (let j = 0; j < H; j += B) {
      const d = Math.hypot(i - sx, j - sy);
      if (d < 22) { x.fillStyle = k.sun[2]; x.fillRect(i, j, B, B); }
      else if (d < 32) { x.fillStyle = k.sun[2] + "44"; x.fillRect(i, j, B, B); }
    }
    k.layers.forEach((col, L) => {
      const base = H * (.4 + L * .1), p1 = r() * 6, p2 = r() * 6, p3 = r() * 6, a = 34 - L * 8;
      for (let i = 0; i < W; i += B) {
        let h = base - (a * (Math.sin(i * .018 + p1) * .55 + Math.sin(i * .05 + p2) * .3 + Math.sin(i * .13 + p3) * .15) + a * .5);
        h = Math.round(h / B) * B;
        x.fillStyle = col; x.fillRect(i, h, B, wy - h);
        x.fillStyle = mix(col, "#ffffff", .18); x.fillRect(i, h, B, B);
      }
    });
    if (k.castle) {
      const cx = Math.round(W * .58 / B) * B, cy = Math.round(H * .5 / B) * B;
      x.fillStyle = "#26283f";
      [[0, 0, 28, 30], [-20, 10, 18, 20], [28, 8, 16, 22], [-34, 18, 14, 12]].forEach((b) => x.fillRect(cx + b[0], cy + b[1], b[2], b[3]));
      for (let i = -4; i < 30; i += 8) x.fillRect(cx + i, cy - 4, 4, 4);
      x.fillStyle = "#ffd37a"; x.fillRect(cx + 8, cy + 10, 4, 6); x.fillRect(cx + 18, cy + 10, 4, 6); x.fillRect(cx + 34, cy + 20, 4, 4);
      x.fillStyle = "#26283f"; x.fillRect(cx - 36, cy + 30, 84, wy - cy - 30);
    }
    x.fillStyle = k.water; x.fillRect(0, wy, W, H - wy);
    for (let i = 0; i < 40; i++) { x.fillStyle = "#ffffff2e"; x.fillRect(Math.round(r() * W / B) * B, wy + B + Math.round(r() * (H - wy - B * 2) / B) * B, B * (2 + Math.round(r() * 3)), 2); }
    x.fillStyle = k.land; x.fillRect(0, wy - 8, Math.round(W * .2), H - wy + 8); x.fillRect(Math.round(W * .8), wy - 8, W, H - wy + 8);
    for (let i = 0; i < k.trees; i++) {
      const tx = r() < .5 ? Math.round(r() * W * .28 / B) * B : Math.round((W * .72 + r() * W * .28) / B) * B;
      const s = 1 + r() * .9, th = Math.round(12 * s / B) * B, ty = wy - 8;
      x.fillStyle = k.trunk; x.fillRect(tx + B, ty - th, B, th);
      x.fillStyle = k.tree;
      [[20, 8], [14, 8], [8, 8]].forEach((l, n) => { const w = Math.round(l[0] * s / B) * B; x.fillRect(tx + 2 - w / 2 + B / 2, ty - th - n * 8 * s - 4, w, 8); });
    }
    return c;
  }

  function paint(canvas) {
    // data-w / data-h pick the painted size: a wide hero uses more blocks across, so they stay small.
    const W = +canvas.dataset.w || 320, H = +canvas.dataset.h || 180;
    const key = `${canvas.dataset.k}:${canvas.dataset.s}:${W}x${H}`;
    if (!cache.has(key)) cache.set(key, draw(canvas.dataset.k, +canvas.dataset.s, W, H));
    canvas.width = W; canvas.height = H;
    canvas.getContext("2d").drawImage(cache.get(key), 0, 0);
  }
  // The same server always gets the same view, on the player page and in the admin overview.
  const seed = (id) => [...String(id)].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7);
  const kindOf = (joinKind) => ({ vanilla: "forest", loader: "forest", modrinth: "snow", curseforge: "castle", packwiz: "castle" }[joinKind] || "forest");
  const paintAll = (root = document) => root.querySelectorAll("canvas.cv[data-k]").forEach(paint);
  return { paintAll, paint, seed, kindOf };
})();
