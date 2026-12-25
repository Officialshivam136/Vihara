/* Vihara Spatial 3D Interaction Engine (zero external deps, CSP-safe).
   - Ambient golden bokeh & zari geometry canvas inside velvet stages
   - Pointer-tracking 3D perspective tilt + specular spotlight glare on cards
   - Scroll-driven 3D perspective gallery ribbon parallax
   - Dynamic tilt attachment for dynamically rendered vendor/package cards
   - Scroll reveal for .reveal-3d sections
   Respects prefers-reduced-motion and pauses when tab is hidden. */
"use strict";

(() => {
  const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  const finePointer = window.matchMedia?.("(hover: hover) and (pointer: fine)").matches;

  /* ---------- 1. Interactive 3D Ambient Canvas (marigold/zari embers) ---------- */
  function startCanvas(canvas) {
    if (!canvas || reduced) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let w = 0;
    let h = 0;
    let dpr = Math.min(window.devicePixelRatio || 1, 2);
    let pointerX = 0;
    let pointerY = 0;
    let raf = 0;

    const count = window.innerWidth < 760 ? 28 : 54;
    const particles = Array.from({ length: count }, (_, i) => {
      const z = 0.25 + Math.random() * 0.85;
      return {
        x: Math.random(),
        y: Math.random(),
        z,
        r: 1.1 + z * 2.8,
        vx: (Math.random() - 0.5) * 0.00018 * z,
        vy: -(0.00016 + Math.random() * 0.00032) * z,
        phase: Math.random() * Math.PI * 2,
        diamond: i % 5 === 0,
        hue: i % 4 === 0 ? "255, 168, 190" : "238, 198, 118",
      };
    });

    function resize() {
      const rect = canvas.parentElement?.getBoundingClientRect();
      if (!rect) return;
      w = Math.max(1, Math.round(rect.width));
      h = Math.max(1, Math.round(rect.height));
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function draw(now) {
      if (document.hidden) {
        raf = requestAnimationFrame(draw);
        return;
      }
      ctx.clearRect(0, 0, w, h);

      // Soft arched geometric wireframe ring rotating slowly in depth
      const cx = w * (window.innerWidth >= 760 ? 0.7 : 0.5) + pointerX * 18;
      const cy = h * 0.48 + pointerY * 14;
      const t = now * 0.00022;
      ctx.save();
      ctx.translate(cx, cy);
      ctx.strokeStyle = "rgba(230, 194, 122, 0.11)";
      ctx.lineWidth = 1;
      for (let ring = 0; ring < 3; ring++) {
        ctx.save();
        ctx.rotate(t * (ring % 2 ? -1 : 1) + ring * 0.8);
        const rx = Math.min(w, h) * (0.28 + ring * 0.09);
        const ry = rx * (0.48 + Math.sin(t * 2 + ring) * 0.14);
        ctx.beginPath();
        ctx.ellipse(0, 0, rx, ry, 0, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
      }
      ctx.restore();

      // Floating golden zari particles & bokeh diamonds
      for (const p of particles) {
        p.x += p.vx;
        p.y += p.vy;
        if (p.y < -0.05) { p.y = 1.05; p.x = Math.random(); }
        if (p.x < -0.05) p.x = 1.05;
        if (p.x > 1.05) p.x = -0.05;

        const twinkle = 0.35 + 0.5 * (0.5 + 0.5 * Math.sin(now * 0.0014 + p.phase));
        const px = p.x * w + pointerX * p.z * 26;
        const py = p.y * h + pointerY * p.z * 20;

        ctx.save();
        ctx.globalAlpha = twinkle * (0.45 + p.z * 0.4);
        if (p.diamond) {
          ctx.translate(px, py);
          ctx.rotate(Math.PI / 4 + now * 0.0005);
          ctx.fillStyle = `rgb(${p.hue})`;
          ctx.fillRect(-p.r, -p.r, p.r * 2, p.r * 2);
        } else {
          const grad = ctx.createRadialGradient(px, py, 0, px, py, p.r * 2.2);
          grad.addColorStop(0, `rgba(${p.hue}, 0.95)`);
          grad.addColorStop(1, `rgba(${p.hue}, 0)`);
          ctx.fillStyle = grad;
          ctx.beginPath();
          ctx.arc(px, py, p.r * 2.2, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      }
      raf = requestAnimationFrame(draw);
    }

    const host = canvas.parentElement;
    if (finePointer && host) {
      host.addEventListener("pointermove", (e) => {
        const r = host.getBoundingClientRect();
        pointerX = ((e.clientX - r.left) / r.width - 0.5) * 2;
        pointerY = ((e.clientY - r.top) / r.height - 0.5) * 2;
      }, { passive: true });
      host.addEventListener("pointerleave", () => {
        pointerX = 0;
        pointerY = 0;
      }, { passive: true });
    }

    resize();
    window.addEventListener("resize", resize, { passive: true });
    raf = requestAnimationFrame(draw);

    window.addEventListener("pagehide", () => cancelAnimationFrame(raf));
  }

  /* ---------- 2. 3D Pointer Tilt + Specular Glare ---------- */
  const TILT_SELECTORS = [
    ".service-card",
    ".packages > li",
    ".ideas button",
    ".card",
    ".hero-deck-stage",
    ".join-collage-card",
    ".stat",
    ".today-card",
    ".booking",
  ].join(",");

  function markTiltCards(root = document) {
    for (const node of root.querySelectorAll(TILT_SELECTORS)) {
      if (!node.hasAttribute("data-tilt-card")) node.setAttribute("data-tilt-card", "");
    }
  }

  function bindTiltEvents() {
    if (reduced || !finePointer) return;
    let activeCard = null;

    document.addEventListener("pointermove", (e) => {
      const card = e.target.closest?.("[data-tilt-card]");
      if (!card) {
        if (activeCard) {
          resetCard(activeCard);
          activeCard = null;
        }
        return;
      }
      if (activeCard && activeCard !== card) resetCard(activeCard);
      activeCard = card;

      const r = card.getBoundingClientRect();
      if (!r.width || !r.height) return;
      const x = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
      const y = Math.max(0, Math.min(1, (e.clientY - r.top) / r.height));
      const maxDeg = card.classList.contains("hero-deck-stage") ? 10 : card.classList.contains("today-card") ? 3.5 : 7.5;
      const rx = ((0.5 - y) * 2 * maxDeg).toFixed(2);
      const ry = ((x - 0.5) * 2 * maxDeg).toFixed(2);

      card.classList.add("is-tilting");
      card.style.setProperty("--rx", `${rx}deg`);
      card.style.setProperty("--ry", `${ry}deg`);
      card.style.setProperty("--mx", `${(x * 100).toFixed(1)}%`);
      card.style.setProperty("--my", `${(y * 100).toFixed(1)}%`);
      card.style.setProperty("--lift-z", card.classList.contains("today-card") ? "4px" : "10px");
      card.style.setProperty("--glare-op", "1");
    }, { passive: true });

    document.addEventListener("pointerleave", () => {
      if (activeCard) {
        resetCard(activeCard);
        activeCard = null;
      }
    }, { passive: true });
  }

  function resetCard(card) {
    card.classList.remove("is-tilting");
    card.style.setProperty("--rx", "0deg");
    card.style.setProperty("--ry", "0deg");
    card.style.setProperty("--lift-z", "0px");
    card.style.setProperty("--glare-op", "0");
  }

  /* ---------- 3. Scroll-driven 3D Parallax Ribbon ---------- */
  function bindGalleryParallax() {
    const section = document.querySelector(".gallery-3d");
    if (!section || reduced) return;
    const stage = section.querySelector(".gallery-3d__stage");
    const rows = [...section.querySelectorAll(".gallery-3d__row")];
    if (!stage || !rows.length) return;

    let ticking = false;
    function update() {
      ticking = false;
      const r = section.getBoundingClientRect();
      const vh = window.innerHeight || 900;
      const progress = Math.max(-1, Math.min(1, (vh * 0.5 - (r.top + r.height * 0.5)) / (vh * 0.8)));
      const tilt = Math.max(0, 14 - Math.abs(progress) * 14);
      stage.style.setProperty("--stage-rx", `${tilt.toFixed(2)}deg`);
      rows.forEach((row, idx) => {
        const dir = idx % 2 === 0 ? -1 : 1;
        const shift = (progress * 90 * dir) - (idx % 2 === 0 ? 40 : 140);
        row.style.setProperty("--row-tx", `${shift.toFixed(1)}px`);
      });
    }
    window.addEventListener("scroll", () => {
      if (!ticking) {
        ticking = true;
        requestAnimationFrame(update);
      }
    }, { passive: true });
    update();
  }

  /* ---------- 4. 3D Scroll Reveal ---------- */
  function bindReveals() {
    const nodes = document.querySelectorAll(".block, .band-section, .gallery-3d, .join-band");
    if (reduced || !("IntersectionObserver" in window)) return;
    nodes.forEach((n) => n.classList.add("reveal-3d"));
    const io = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add("is-visible");
        io.unobserve(entry.target);
      }
    }, { threshold: 0.08, rootMargin: "0px 0px -40px 0px" });
    nodes.forEach((n) => io.observe(n));
  }

  /* ---------- 5. Boot & observe dynamically inserted cards ---------- */
  function init() {
    for (const c of document.querySelectorAll(".spatial-canvas")) startCanvas(c);
    markTiltCards();
    bindTiltEvents();
    bindGalleryParallax();
    bindReveals();

    if ("MutationObserver" in window) {
      let pending = false;
      const mo = new MutationObserver(() => {
        if (pending) return;
        pending = true;
        requestAnimationFrame(() => {
          pending = false;
          markTiltCards();
        });
      });
      mo.observe(document.body, { childList: true, subtree: true });
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
