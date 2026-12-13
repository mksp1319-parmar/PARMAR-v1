/* PARMAR Home spatial environment.
 * Procedural Canvas 2D perspective renderer adapted to the existing Home UI.
 * It is not WebGL/true 3D. Existing globe, knot, state, composer and APIs stay intact.
 */
(() => {
  "use strict";
  if (window.matchMedia?.("(max-width: 760px)").matches) return;
  const root = document.getElementById("section-home");
  const architecture = root?.querySelector(".home-reference-architecture");
  const hall = document.getElementById("parmar-home-environment");
  const orb = document.getElementById("parmar-home-intelligence-orb");
  if (!root || !architecture || !hall || !orb) return;
  const hallCtx = hall.getContext("2d"), orbCtx = orb.getContext("2d");
  if (!hallCtx || !orbCtx) return;
  const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
  const seeded = (seed) => { let n = seed >>> 0; return () => ((n = (n * 1664525 + 1013904223) >>> 0) / 4294967296); };
  const random = seeded(248273);
  const stars = Array.from({ length: 110 }, () => ({ x: random(), y: random() * .68, r: .25 + random() * .85, a: .12 + random() * .35 }));
  const land = Array.from({ length: 720 }, () => {
    const lat = Math.asin(random() * 2 - 1), lon = random() * Math.PI * 2;
    const shape = Math.sin(lon * 1.7 + Math.sin(lat * 3.1)) + Math.cos(lat * 4.2 - lon * .8) + Math.sin(lon * 3.2 + lat * 2.4);
    return { lat, lon, land: shape > .45, size: .55 + random() * 1.15 };
  });
  let width = 1, height = 1, dpr = 1, frame = 0, angle = 0, visible = true;
  const resize = () => {
    const rect = architecture.getBoundingClientRect();
    width = Math.max(1, rect.width); height = Math.max(1, rect.height);
    dpr = Math.min(window.devicePixelRatio || 1, 1.6);
    hall.width = Math.round(width * dpr); hall.height = Math.round(height * dpr);
    hallCtx.setTransform(dpr, 0, 0, dpr, 0, 0); drawHall();
  };
  function drawHall() {
    const c = hallCtx, w = width, h = height, horizon = h * .49;
    c.clearRect(0, 0, w, h);
    const sky = c.createLinearGradient(0, 0, 0, h);
    sky.addColorStop(0, "rgba(5,8,9,.10)"); sky.addColorStop(.5, "rgba(7,12,13,.24)"); sky.addColorStop(1, "rgba(3,5,6,.68)");
    c.fillStyle = sky; c.fillRect(0, 0, w, h);
    const glow = c.createRadialGradient(w * .5, horizon * .75, 2, w * .5, horizon, w * .55);
    glow.addColorStop(0, "rgba(173,196,184,.15)"); glow.addColorStop(.45, "rgba(87,125,112,.055)"); glow.addColorStop(1, "rgba(4,7,8,0)");
    c.fillStyle = glow; c.fillRect(0, 0, w, h);
    c.save(); c.lineWidth = 1;
    for (let i = -7; i <= 7; i++) {
      const x = w * .5 + i * w * .105;
      c.strokeStyle = i % 2 ? "rgba(176,194,185,.11)" : "rgba(205,174,137,.15)";
      c.beginPath(); c.moveTo(w * .5 + i * w * .018, -h * .08); c.lineTo(x, horizon + h * .13); c.stroke();
    }
    for (let j = 0; j < 8; j++) {
      const y = -h * .04 + j * h * .073, spread = w * (.18 + j * .12);
      c.strokeStyle = "rgba(176,194,185," + (.12 - j * .009) + ")";
      c.beginPath(); c.moveTo(w * .5 - spread, y); c.lineTo(w * .5 + spread, y); c.stroke();
    }
    for (const side of [-1, 1]) for (let i = 0; i < 4; i++) {
      const x = w * (.5 + side * (.25 + i * .075)), top = h * (.08 + i * .025), base = horizon + h * (.18 + i * .018);
      c.fillStyle = "rgba(8,13,14,.48)"; c.fillRect(x - w * .009, top, w * .018, base - top);
      c.strokeStyle = "rgba(172,193,183,.22)"; c.strokeRect(x - w * .009, top, w * .018, base - top);
      c.beginPath(); c.moveTo(x - w * .035, top); c.lineTo(x + w * .035, top); c.stroke();
    }
    // Layered ceiling trusses and diagonal braces create a deeper command-hall silhouette.
    for (const side of [-1, 1]) {
      for (let i = 0; i < 5; i++) {
        const nearX = w * (.5 + side * (.24 + i * .105));
        const farX = w * (.5 + side * (.075 + i * .058));
        const topY = h * (.035 + i * .026);
        const baseY = horizon + h * (.035 + i * .026);
        c.lineWidth = 1.4 + i * .22;
        c.strokeStyle = "rgba(4,8,9,.92)";
        c.beginPath(); c.moveTo(farX, topY); c.lineTo(nearX, baseY); c.stroke();
        c.lineWidth = 1;
        c.strokeStyle = "rgba(172,194,184," + (.19 - i * .018) + ")";
        c.beginPath(); c.moveTo(farX, topY); c.lineTo(nearX, baseY); c.stroke();
        c.strokeStyle = "rgba(179,205,191,.13)";
        c.beginPath();
        c.moveTo(farX, topY + h * .012);
        c.lineTo(nearX, baseY - h * .018);
        c.stroke();
      }
      for (let j = 0; j < 4; j++) {
        const y = h * (.11 + j * .085);
        const inner = w * (.5 + side * (.12 + j * .035));
        const outer = w * (.5 + side * (.43 + j * .035));
        c.lineWidth = 3.5;
        c.strokeStyle = "rgba(3,6,7,.86)";
        c.beginPath(); c.moveTo(inner, y); c.lineTo(outer, y + h * .11); c.stroke();
        c.lineWidth = 1;
        c.strokeStyle = "rgba(167,192,181,.19)";
        c.beginPath(); c.moveTo(inner, y); c.lineTo(outer, y + h * .11); c.stroke();
      }
      // Recessed tower faces and narrow illuminated window bands.
      for (let i = 0; i < 5; i++) {
        const x = w * (.5 + side * (.27 + i * .047));
        const top = h * (.28 + (4 - i) * .012);
        const bottom = horizon + h * (.19 - i * .012);
        const towerW = w * (.018 + i * .002);
        c.fillStyle = "rgba(5,9,10,.58)";
        c.fillRect(x - towerW / 2, top, towerW, bottom - top);
        c.strokeStyle = "rgba(157,184,173,.18)";
        c.strokeRect(x - towerW / 2, top, towerW, bottom - top);
        c.fillStyle = "rgba(156,198,176,.12)";
        for (let row = 0; row < 5; row++) {
          c.fillRect(x - towerW * .28, top + h * (.025 + row * .032), towerW * .56, Math.max(1, h * .003));
        }
      }
    }
    c.restore();
    const floor = c.createLinearGradient(0, horizon, 0, h);
    floor.addColorStop(0, "rgba(15,22,22,.10)"); floor.addColorStop(.35, "rgba(13,18,19,.35)"); floor.addColorStop(1, "rgba(2,4,5,.78)");
    c.fillStyle = floor; c.beginPath(); c.moveTo(0, horizon); c.lineTo(w, horizon); c.lineTo(w, h); c.lineTo(0, h); c.closePath(); c.fill();
    c.save(); c.beginPath(); c.rect(0, horizon, w, h - horizon); c.clip();
    for (let i = -10; i <= 10; i++) {
      c.strokeStyle = "rgba(166,190,179,.13)"; c.beginPath(); c.moveTo(w * .5 + i * 2, horizon); c.lineTo(w * .5 + i * w * .105, h); c.stroke();
    }
    for (let k = 1; k <= 13; k++) {
      const p = k / 13, y = horizon + (h - horizon) * p * p;
      c.strokeStyle = "rgba(166,190,179," + (.04 + p * .055) + ")";
      c.beginPath(); c.moveTo(0, y); c.lineTo(w, y); c.stroke();
    }
    // Soft elongated floor reflections anchor the distant architecture to the polished deck.
    for (let side = -1; side <= 1; side += 2) {
      const reflection = c.createLinearGradient(w * (.5 + side * .12), horizon, w * (.5 + side * .12), h);
      reflection.addColorStop(0, "rgba(169,202,184,.12)");
      reflection.addColorStop(.35, "rgba(147,181,164,.045)");
      reflection.addColorStop(1, "rgba(147,181,164,0)");
      c.fillStyle = reflection;
      c.beginPath();
      c.moveTo(w * (.5 + side * .105), horizon);
      c.lineTo(w * (.5 + side * .13), h);
      c.lineTo(w * (.5 + side * .18), h);
      c.lineTo(w * (.5 + side * .13), horizon);
      c.closePath();
      c.fill();
    }
    c.restore();
    for (const star of stars) {
      c.fillStyle = "rgba(210,220,214," + star.a + ")";
      c.beginPath(); c.arc(star.x * w, star.y * h, star.r, 0, Math.PI * 2); c.fill();
    }
    const vignette = c.createRadialGradient(w * .5, h * .42, h * .12, w * .5, h * .45, w * .72);
    vignette.addColorStop(.55, "rgba(0,0,0,0)"); vignette.addColorStop(1, "rgba(0,0,0,.42)");
    c.fillStyle = vignette; c.fillRect(0, 0, w, h);
  }
  function drawOrb() {
    const c = orbCtx, w = orb.width, h = orb.height, cx = w / 2, cy = h / 2, r = Math.min(w, h) * .32;
    c.clearRect(0, 0, w, h);
    const aura = c.createRadialGradient(cx, cy, r * .7, cx, cy, r * 1.5);
    aura.addColorStop(0, "rgba(158,193,177,.18)"); aura.addColorStop(1, "rgba(158,193,177,0)");
    c.fillStyle = aura; c.fillRect(0, 0, w, h);
    c.save(); c.translate(cx, cy); c.rotate(-.38); c.strokeStyle = "rgba(190,211,201,.42)"; c.lineWidth = 1.2;
    c.beginPath(); c.ellipse(0, 0, r * 1.42, r * .38, 0, Math.PI, Math.PI * 2); c.stroke(); c.restore();
    const sphere = c.createRadialGradient(cx - r * .35, cy - r * .4, 2, cx, cy, r);
    sphere.addColorStop(0, "#52615b"); sphere.addColorStop(.48, "#1b2422"); sphere.addColorStop(1, "#070a0b");
    c.fillStyle = sphere; c.beginPath(); c.arc(cx, cy, r, 0, Math.PI * 2); c.fill();
    c.save(); c.beginPath(); c.arc(cx, cy, r, 0, Math.PI * 2); c.clip();
    for (const p of land) {
      const lon = p.lon + angle, x = Math.cos(p.lat) * Math.sin(lon), z = Math.cos(p.lat) * Math.cos(lon);
      if (z <= 0) continue;
      c.fillStyle = p.land ? "rgba(207,220,212," + (.22 + z * .58) + ")" : "rgba(125,157,143," + (.08 + z * .22) + ")";
      c.fillRect(cx + x * r * .94, cy - Math.sin(p.lat) * r * .94, p.size, p.size);
    }
    c.restore(); c.strokeStyle = "rgba(205,220,211,.42)"; c.lineWidth = 1;
    c.beginPath(); c.arc(cx, cy, r, 0, Math.PI * 2); c.stroke();
    c.save(); c.translate(cx, cy); c.rotate(-.38); c.strokeStyle = "rgba(205,220,211,.68)"; c.lineWidth = 1.3;
    c.beginPath(); c.ellipse(0, 0, r * 1.42, r * .38, 0, 0, Math.PI); c.stroke();
    c.fillStyle = "#a6c9b2"; c.beginPath(); c.arc(Math.cos(angle * 2) * r * 1.42, Math.sin(angle * 2) * r * .38, 2.5, 0, Math.PI * 2); c.fill(); c.restore();
  }
  const systemStatusSources = {
    runtime: document.getElementById("home-readiness-state"),
    provider: document.getElementById("provider-status"),
    review: document.getElementById("approval-state")
  };
  const systemStatusValues = {
    runtime: root.querySelector('[data-home-status-value="runtime"]'),
    provider: root.querySelector('[data-home-status-value="provider"]'),
    review: root.querySelector('[data-home-status-value="review"]')
  };
  const syncSystemStatus = () => {
    for (const key of Object.keys(systemStatusSources)) {
      const source = systemStatusSources[key];
      const target = systemStatusValues[key];
      const value = source?.textContent?.trim();
      const next = value && value !== "—" ? value : "Unavailable";
      if (target && target.textContent !== next) target.textContent = next;
    }
  };
  const statusObserver = new MutationObserver(syncSystemStatus);
  statusObserver.observe(root, { childList: true, subtree: true, characterData: true });
  syncSystemStatus();
  let observer;
  const start = () => {
    if (frame || reduced || !visible || document.hidden) return;
    const tick = () => {
      frame = 0; if (!visible || document.hidden) return;
      angle += .004; drawOrb(); frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
  };
  const stop = () => { if (frame) cancelAnimationFrame(frame); frame = 0; };
  const onVisibility = () => document.hidden ? stop() : start();
  if ("IntersectionObserver" in window) {
    observer = new IntersectionObserver((entries) => { visible = entries.some((entry) => entry.isIntersecting); if (visible) start(); else stop(); });
    observer.observe(root);
  }
  const resizeObserver = "ResizeObserver" in window ? new ResizeObserver(resize) : null;
  resizeObserver?.observe(architecture); window.addEventListener("resize", resize);
  document.addEventListener("visibilitychange", onVisibility);
  resize(); drawOrb(); start();
  window.addEventListener("pagehide", () => {
    stop(); observer?.disconnect(); resizeObserver?.disconnect(); statusObserver.disconnect();
    window.removeEventListener("resize", resize); document.removeEventListener("visibilitychange", onVisibility);
  }, { once: true });
})();