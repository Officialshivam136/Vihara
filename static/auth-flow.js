/*
 * AuthFlow: Self-contained, CSP-safe animation choreography mirroring the
 * Starloom signup-flow-web timeline (enterPage, slidePanel liquid sweep,
 * stepChange, shake, otpSuccess, flyAvatar arc, takeover with confetti + sheen).
 * Zero external dependencies. Respects prefers-reduced-motion.
 */
"use strict";

(function () {
  const INSET = 14;
  const MOBILE_BP = 940;
  const CONFETTI_COLORS = ["#FFD166", "#FF7A1A", "#C4285A", "#4ADE80", "#FDE68A", "#FFFFFF", "#FF6FB5"];

  // Post card coordinates inside the 540px centered panel box (mirrors layout.ts)
  const POST_SPOTS = {
    login: [
      { x: 138, y: 162, r: -7, s: 0.96, o: 1 },
      { x: 398, y: 140, r: 6, s: 0.92, o: 1 },
      { x: 274, y: 266, r: -1.5, s: 1.02, o: 1 },
      { x: 446, y: 302, r: 9, s: 0.74, o: 0.92 },
      { x: 88, y: 312, r: -11, s: 0.72, o: 0.92 },
    ],
    signup: [
      { x: 86, y: 112, r: -10, s: 0.58, o: 0.95 },
      { x: 458, y: 108, r: 9, s: 0.56, o: 0.95 },
      { x: 450, y: 562, r: -8, s: 0.56, o: 0.95 },
      { x: 88, y: 572, r: 7, s: 0.54, o: 0.95 },
      { x: 270, y: 610, r: 0, s: 0.48, o: 0 },
    ],
    done: [
      { x: -155, y: 190, r: -12, s: 0.74, o: 1 },
      { x: 695, y: 180, r: 11, s: 0.72, o: 1 },
      { x: 725, y: 492, r: -9, s: 0.7, o: 1 },
      { x: -185, y: 492, r: 8, s: 0.7, o: 1 },
      { x: 270, y: 760, r: 0, s: 0.55, o: 0 },
    ],
  };

  const prefersReduced = () =>
    Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const isMobile = () => window.innerWidth <= MOBILE_BP;

  // GSAP-like easing curves
  const easeOutPower3 = (t) => 1 - Math.pow(1 - t, 3);
  const easeInPower2 = (t) => t * t;
  const easeInOutPower3 = (t) =>
    t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
  const easeInOutPower2 = (t) =>
    t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
  const easeOutBack = (t, s = 1.5) => {
    const c = s + 1;
    return 1 + c * Math.pow(t - 1, 3) + s * Math.pow(t - 1, 2);
  };

  function tween(durationMs, onFrame, ease = easeInOutPower3, delayMs = 0) {
    return new Promise((resolve) => {
      const startAt = performance.now() + delayMs;
      function tick(now) {
        if (now < startAt) {
          requestAnimationFrame(tick);
          return;
        }
        const p = Math.min(1, durationMs <= 0 ? 1 : (now - startAt) / durationMs);
        onFrame(ease(p), p);
        if (p < 1) requestAnimationFrame(tick);
        else resolve();
      }
      requestAnimationFrame(tick);
    });
  }

  function seededRandom(seed) {
    let s = seed % 2147483647;
    if (s <= 0) s += 2147483646;
    return {
      next() {
        s = (s * 16807) % 2147483647;
        return (s - 1) / 2147483646;
      },
      range(min, max) {
        return min + this.next() * (max - min);
      },
    };
  }

  function postTransform(s) {
    return `translate(-50%, -50%) translate3d(${s.x}px, ${s.y}px, 0) rotate(${s.r}deg) scale(${s.s})`;
  }

  function getGeometry(root, mode) {
    const W = root.offsetWidth || 1140;
    const panelW = Math.max(380, Math.round(W / 2 - INSET));
    const fullW = Math.max(panelW, W - INSET * 2);
    const leftEdge = mode === "signup" ? W - INSET - panelW : INSET;
    return { W, panelW, fullW, leftEdge, center: leftEdge + panelW / 2 };
  }

  function setPanelBox(panel, center, width) {
    panel.style.left = `${center - width / 2}px`;
    panel.style.width = `${width}px`;
  }

  function ensureConfetti(cardWrap) {
    let holder = cardWrap.querySelector("[data-part='confetti']");
    if (holder) return holder;
    holder = document.createElement("div");
    holder.className = "su-confetti";
    holder.setAttribute("data-part", "confetti");
    holder.setAttribute("aria-hidden", "true");
    for (let i = 0; i < 46; i++) {
      const piece = document.createElement("span");
      piece.style.width = i % 3 ? "10px" : "8px";
      piece.style.height = i % 3 ? "14px" : "8px";
      piece.style.borderRadius = i % 3 ? "2px" : "999px";
      piece.style.background = CONFETTI_COLORS[i % CONFETTI_COLORS.length];
      holder.appendChild(piece);
    }
    cardWrap.appendChild(holder);
    return holder;
  }

  function placePosts(root, layout) {
    const spots = POST_SPOTS[layout] || POST_SPOTS.login;
    root.querySelectorAll("[data-post]").forEach((el, i) => {
      const s = spots[i];
      if (!s) return;
      el.style.transform = postTransform(s);
      el.style.opacity = String(s.o ?? 1);
    });
  }

  function glidePosts(root, toLayout, durationMs = 900) {
    const toSpots = POST_SPOTS[toLayout] || POST_SPOTS.login;
    root.querySelectorAll("[data-post]").forEach((el, i) => {
      const target = toSpots[i];
      if (!target) return;
      const fromKey = el.dataset.spot || "login";
      const from = (POST_SPOTS[fromKey] && POST_SPOTS[fromKey][i]) || target;
      el.dataset.spot = toLayout;
      tween(
        durationMs,
        (e) => {
          const x = from.x + (target.x - from.x) * e;
          const y = from.y + (target.y - from.y) * e;
          const r = from.r + (target.r - from.r) * e;
          const s = from.s + (target.s - from.s) * e;
          const o = (from.o ?? 1) + ((target.o ?? 1) - (from.o ?? 1)) * e;
          el.style.transform = postTransform({ x, y, r, s });
          el.style.opacity = String(o);
        },
        easeInOutPower3,
        i * 35
      );
    });
  }

  function placePanel(root, mode) {
    if (!root) return;
    const panel = root.querySelector("[data-part='panel']");
    if (panel && !isMobile()) {
      const g = getGeometry(root, mode);
      setPanelBox(panel, g.center, g.panelW);
      panel.style.setProperty("--shift", mode === "signup" ? "1" : "0");
    }
    const loginLayer = root.querySelector("[data-layer='login']");
    const signupLayer = root.querySelector("[data-layer='signup']");
    const doneLayer = root.querySelector("[data-layer='done']");
    const cardWrap = root.querySelector("[data-part='card-wrap']");

    if (loginLayer) {
      loginLayer.style.opacity = mode === "login" ? "1" : "0";
      loginLayer.style.transform = "translate3d(0,0,0)";
      if (isMobile()) loginLayer.toggleAttribute("data-mobile-hide", mode !== "login");
    }
    if (signupLayer) {
      signupLayer.style.opacity = mode === "signup" ? "1" : "0";
      signupLayer.style.transform = "translate3d(0,0,0)";
      if (isMobile()) signupLayer.toggleAttribute("data-mobile-hide", mode !== "signup");
    }
    if (doneLayer) {
      doneLayer.style.opacity = "0";
      doneLayer.style.pointerEvents = "none";
      if (isMobile()) doneLayer.toggleAttribute("data-mobile-hide", true);
    }
    if (cardWrap) {
      cardWrap.style.opacity = mode === "signup" ? "1" : "0";
      cardWrap.style.transform = "translate3d(0,0,0) scale(1)";
    }
    root.querySelectorAll("[data-post]").forEach((el) => {
      el.dataset.spot = mode;
    });
    placePosts(root, mode);
    root.dataset.mode = mode;
  }

  function enterPage(root, mode = "login") {
    if (!root) return;
    placePanel(root, mode);
    if (prefersReduced()) return;

    const formRows = [...root.querySelectorAll("[data-rise]")].filter(
      (el) => !el.closest("[data-part='panel']")
    );
    formRows.forEach((el, i) => {
      el.style.opacity = "0";
      el.style.transform = "translate3d(0, 18px, 0)";
      tween(
        520,
        (e) => {
          el.style.opacity = String(e);
          el.style.transform = `translate3d(0, ${(1 - e) * 18}px, 0)`;
        },
        easeOutPower3,
        30 + i * 45
      );
    });

    const layer = root.querySelector(`[data-layer='${mode}']`);
    if (layer) {
      layer.querySelectorAll("[data-rise]").forEach((el, i) => {
        el.style.opacity = "0";
        el.style.transform = "translate3d(0, 22px, 0)";
        tween(
          580,
          (e) => {
            el.style.opacity = String(e);
            el.style.transform = `translate3d(0, ${(1 - e) * 22}px, 0)`;
          },
          easeOutPower3,
          80 + i * 60
        );
      });
    }

    const spots = POST_SPOTS[mode] || POST_SPOTS.login;
    root.querySelectorAll("[data-post]").forEach((el, i) => {
      const s = spots[i];
      if (!s) return;
      el.style.opacity = "0";
      tween(
        680,
        (e) => {
          const y = s.y + (1 - e) * 44;
          const r = s.r - (1 - e) * 6;
          el.style.opacity = String((s.o ?? 1) * e);
          el.style.transform = postTransform({ x: s.x, y, r, s: s.s });
        },
        easeOutPower3,
        50 + i * 65
      );
    });
  }

  function slidePanel(root, toMode) {
    if (!root) return Promise.resolve();
    const fromMode = toMode === "signup" ? "login" : "signup";
    const panel = root.querySelector("[data-part='panel']");
    root.dataset.mode = toMode;

    if (!panel || isMobile() || prefersReduced()) {
      placePanel(root, toMode);
      return Promise.resolve();
    }

    const dir = toMode === "signup" ? 1 : -1;
    const g0 = getGeometry(root, fromMode);
    const g1 = getGeometry(root, toMode);
    const shift0 = fromMode === "signup" ? 1 : 0;
    const shift1 = toMode === "signup" ? 1 : 0;
    const D = 950;

    // Liquid sweep: center glides while width stretches +160px mid-flight
    const sweepDone = tween(
      D,
      (e, raw) => {
        const stretch = Math.min(165, root.offsetWidth * 0.14) * Math.sin(Math.PI * raw);
        setPanelBox(panel, g0.center + (g1.center - g0.center) * e, g0.panelW + stretch);
        panel.style.setProperty("--shift", String(shift0 + (shift1 - shift0) * easeInOutPower2(raw)));
      },
      easeInOutPower3
    );

    const outLayer = root.querySelector(`[data-layer='${fromMode}']`);
    const inLayer = root.querySelector(`[data-layer='${toMode}']`);
    if (outLayer) {
      tween(
        380,
        (e) => {
          outLayer.style.opacity = String(1 - e);
          outLayer.style.transform = `translate3d(${-dir * 42 * e}px, 0, 0)`;
        },
        easeInPower2,
        60
      );
    }
    if (inLayer) {
      inLayer.style.opacity = "0";
      tween(
        520,
        (e) => {
          inLayer.style.opacity = String(e);
          inLayer.style.transform = `translate3d(${dir * 42 * (1 - e)}px, 0, 0)`;
        },
        easeOutPower3,
        460
      );
    }

    glidePosts(root, toMode, 900);

    const card = root.querySelector("[data-part='card-wrap']");
    if (card) {
      if (toMode === "signup") {
        tween(
          580,
          (e) => {
            const b = easeOutBack(e, 1.45);
            card.style.opacity = String(Math.min(1, e * 1.4));
            card.style.transform = `translate3d(0, ${(1 - b) * 26}px, 0) scale(${0.92 + 0.08 * b})`;
          },
          (t) => t,
          500
        );
      } else {
        tween(
          280,
          (e) => {
            card.style.opacity = String(1 - e);
            card.style.transform = `translate3d(0, ${18 * e}px, 0) scale(${1 - 0.06 * e})`;
          },
          easeInPower2,
          40
        );
      }
    }

    return sweepDone;
  }

  function stepChange(root, fromEl, toEl) {
    if (!toEl) return Promise.resolve();
    if (prefersReduced()) {
      if (fromEl) fromEl.hidden = true;
      toEl.hidden = false;
      toEl.style.opacity = "1";
      toEl.style.transform = "translate3d(0,0,0)";
      return Promise.resolve();
    }

    const outPromise = fromEl
      ? tween(
          220,
          (e) => {
            fromEl.style.opacity = String(1 - e);
            fromEl.style.transform = `translate3d(${-36 * e}px, 0, 0)`;
          },
          easeInPower2
        ).then(() => {
          fromEl.hidden = true;
          fromEl.style.transform = "translate3d(0,0,0)";
        })
      : Promise.resolve();

    return outPromise.then(() => {
      toEl.hidden = false;
      toEl.style.opacity = "0";
      toEl.style.transform = "translate3d(38px, 0, 0)";
      return tween(
        420,
        (e) => {
          toEl.style.opacity = String(e);
          toEl.style.transform = `translate3d(${38 * (1 - e)}px, 0, 0)`;
        },
        easeOutPower3
      );
    });
  }

  function shake(el) {
    if (!el || prefersReduced()) return Promise.resolve();
    const stops = [0, -9, 8, -6, 4, -2, 0];
    return tween(440, (_, p) => {
      const seg = p * (stops.length - 1);
      const i = Math.min(stops.length - 2, Math.floor(seg));
      const f = seg - i;
      const x = stops[i] + (stops[i + 1] - stops[i]) * f;
      el.style.transform = `translate3d(${x}px, 0, 0)`;
    }, (t) => t).then(() => {
      el.style.transform = "";
    });
  }

  function otpSuccess(root) {
    const boxes = [...root.querySelectorAll(".su-otp-box")];
    if (!boxes.length) return Promise.resolve();
    const jobs = boxes.map((box, i) => {
      const delay = i * 58;
      return tween(
        220,
        (e) => box.style.setProperty("--ok", String(e)),
        easeOutPower3,
        delay
      ).then(() => {
        if (prefersReduced()) return;
        return tween(
          300,
          (_, p) => {
            const s = p < 0.45 ? 1 + (p / 0.45) * 0.13 : 1.13 - ((p - 0.45) / 0.55) * 0.13;
            box.style.transform = `scale(${s})`;
          },
          (t) => t
        ).then(() => {
          box.style.transform = "";
        });
      });
    });
    return Promise.all(jobs);
  }

  function resetOtpBoxes(root) {
    root.querySelectorAll(".su-otp-box").forEach((box) => {
      box.style.setProperty("--ok", "0");
      box.style.transform = "";
    });
  }

  function flyAvatar(root, fromEl, toEl, src, onLand) {
    const layer = root && root.querySelector("[data-part='flight']");
    if (!layer || !fromEl || !toEl || !src || prefersReduced() || isMobile()) {
      if (onLand) onLand();
      return Promise.resolve();
    }
    const rr = root.getBoundingClientRect();
    const a = fromEl.getBoundingClientRect();
    const b = toEl.getBoundingClientRect();
    const ax = a.left + a.width / 2 - rr.left;
    const ay = a.top + a.height / 2 - rr.top;
    const bx = b.left + b.width / 2 - rr.left;
    const by = b.top + b.height / 2 - rr.top;

    const img = document.createElement("img");
    img.src = src;
    img.alt = "";
    Object.assign(img.style, {
      position: "absolute",
      left: "0px",
      top: "0px",
      width: `${a.width}px`,
      height: `${a.width}px`,
      borderRadius: "50%",
      objectFit: "cover",
      boxShadow: "0 0 0 4px #fff, 0 22px 40px -12px rgba(30,20,60,0.45)",
      transform: `translate(-50%, -50%) translate3d(${ax}px, ${ay}px, 0)`,
      willChange: "transform",
    });
    layer.appendChild(img);

    const p0 = { x: ax, y: ay };
    const p1 = { x: ax + (bx - ax) * 0.3, y: Math.min(ay, by) - 62 };
    const p2 = { x: ax + (bx - ax) * 0.75, y: Math.min(ay, by) - 48 };
    const p3 = { x: bx, y: by };

    const cubic = (t, c0, c1, c2, c3) =>
      Math.pow(1 - t, 3) * c0 +
      3 * Math.pow(1 - t, 2) * t * c1 +
      3 * (1 - t) * t * t * c2 +
      t * t * t * c3;

    const ratio = b.width / (a.width || 1);
    return tween(
      760,
      (e) => {
        const x = cubic(e, p0.x, p1.x, p2.x, p3.x);
        const y = cubic(e, p0.y, p1.y, p2.y, p3.y);
        const sc = 1 + (ratio - 1) * e;
        img.style.transform = `translate(-50%, -50%) translate3d(${x}px, ${y}px, 0) scale(${sc})`;
      },
      easeInOutPower2
    ).then(() => {
      if (onLand) onLand();
      return tween(140, (e) => {
        img.style.opacity = String(1 - e);
      }).then(() => img.remove());
    });
  }

  function takeover(root, { particles = true } = {}) {
    if (!root) return Promise.resolve();
    const panel = root.querySelector("[data-part='panel']");
    const cardWrap = root.querySelector("[data-part='card-wrap']");
    const doneLayer = root.querySelector("[data-layer='done']");
    const sheen = root.querySelector("[data-part='sheen']");

    if (isMobile() || !panel) {
      if (doneLayer) {
        doneLayer.style.opacity = "1";
        doneLayer.style.pointerEvents = "auto";
        doneLayer.removeAttribute("data-mobile-hide");
      }
      root.querySelectorAll("[data-layer='login'], [data-layer='signup']").forEach((el) => {
        el.setAttribute("data-mobile-hide", "");
      });
      if (cardWrap) cardWrap.style.opacity = "1";
      return Promise.resolve();
    }

    const startLeft = parseFloat(panel.style.left) || INSET;
    const startW = parseFloat(panel.style.width) || root.offsetWidth / 2;
    const fullW = Math.max(startW, root.offsetWidth - INSET * 2);
    const startShift = parseFloat(panel.style.getPropertyValue("--shift")) || 0;
    const D = prefersReduced() ? 1 : 860;

    const expandDone = tween(
      D,
      (e) => {
        panel.style.left = `${startLeft + (INSET - startLeft) * e}px`;
        panel.style.width = `${startW + (fullW - startW) * e}px`;
        panel.style.setProperty("--shift", String(startShift + (0.5 - startShift) * e));
      },
      easeInOutPower3
    );

    root.querySelectorAll("[data-layer='login'], [data-layer='signup']").forEach((el) => {
      tween(260, (e) => {
        el.style.opacity = String(1 - e);
      }, easeInPower2);
    });

    if (cardWrap) {
      const fromOp = parseFloat(getComputedStyle(cardWrap).opacity) || 0;
      tween(
        D,
        (e) => {
          cardWrap.style.opacity = String(fromOp + (1 - fromOp) * Math.min(1, e * 1.5));
          cardWrap.style.transform = `translate3d(0, ${14 * e}px, 0) scale(${1 + 0.08 * e})`;
        },
        easeInOutPower3,
        60
      );
    }

    if (doneLayer) {
      doneLayer.style.pointerEvents = "auto";
      tween(420, (e) => {
        doneLayer.style.opacity = String(e);
      }, easeOutPower3, prefersReduced() ? 0 : 480);
    }

    if (!prefersReduced()) {
      glidePosts(root, "done", 960);

      if (sheen) {
        setTimeout(() => {
          sheen.style.opacity = "1";
          tween(850, (e) => {
            sheen.style.backgroundPosition = `${140 - 180 * e}% 0%`;
          }, easeInOutPower2).then(() => {
            sheen.style.opacity = "0";
          });
        }, 880);
      }

      if (particles && cardWrap) {
        const holder = ensureConfetti(cardWrap);
        const rnd = seededRandom(31);
        setTimeout(() => {
          holder.querySelectorAll("span").forEach((piece) => {
            const angle = rnd.range(-Math.PI * 0.95, -Math.PI * 0.05);
            const dist = rnd.range(180, 390);
            const dx = Math.cos(angle) * dist;
            const up = Math.sin(angle) * dist;
            const drop = rnd.range(150, 250);
            const rot = rnd.range(-520, 520);
            const sc = rnd.range(0.8, 1.2);
            const dur = rnd.range(1250, 1650);
            tween(
              dur,
              (_, p) => {
                const eOut = 1 - Math.pow(1 - p, 2);
                const x = dx * eOut;
                const y = p < 0.5
                  ? up * (p * 2) * 0.9
                  : up * 0.9 + drop * Math.pow((p - 0.5) * 2, 1.5);
                const op = p < 0.65 ? 1 : 1 - (p - 0.65) / 0.35;
                piece.style.opacity = String(Math.max(0, op));
                piece.style.transform = `translate3d(${x}px, ${y}px, 0) rotate(${rot * p}deg) scale(${sc})`;
              },
              (t) => t,
              rnd.range(0, 90)
            );
          });
        }, 860);
      }
    }

    return expandDone;
  }

  function wireOtpRow(inputEl, rowEl) {
    if (!inputEl || !rowEl) return;
    const boxes = [...rowEl.querySelectorAll(".su-otp-box")];
    const render = () => {
      const raw = inputEl.value.replace(/\D/g, "").slice(0, boxes.length);
      if (inputEl.value !== raw) inputEl.value = raw;
      const focused = document.activeElement === inputEl;
      boxes.forEach((box, i) => {
        const ch = raw[i] || "";
        box.textContent = ch;
        box.toggleAttribute("data-filled", Boolean(ch));
        box.toggleAttribute("data-active", focused && i === Math.min(raw.length, boxes.length - 1));
      });
    };
    inputEl.addEventListener("input", render);
    inputEl.addEventListener("focus", render);
    inputEl.addEventListener("blur", render);
    rowEl.addEventListener("click", () => inputEl.focus());
    render();
    return render;
  }

  window.AuthFlow = {
    placePanel,
    enterPage,
    slidePanel,
    stepChange,
    shake,
    otpSuccess,
    resetOtpBoxes,
    flyAvatar,
    takeover,
    wireOtpRow,
  };

  window.addEventListener("resize", () => {
    document.querySelectorAll(".su-stage").forEach((stage) => {
      if (stage.hidden || stage.dataset.takeover === "1") return;
      placePanel(stage, stage.dataset.mode || "login");
    });
  });
})();
