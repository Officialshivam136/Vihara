/* Movement and feedback shared by every page: sections ease in as they scroll into
   view, a pressed button shows it is working until the server answers, messages
   slide in, form fields say whether what was typed will be accepted, and the admin
   figures count up and its charts draw in. Nothing here changes what a page does.
   People who ask their device for less movement get the feedback without motion. */
"use strict";

(() => {
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ---------- sections and cards ease in as they come into view ---------- */
  const REVEAL = [".block > h2", ".block > .lead", ".ideas li", ".packages li", ".join-band .wrap",
    ".card", ".panel", ".stat", ".chart-card", ".booking", ".todo li", ".foot-top > *",
    ".lines li", "#recent li", ".report-card"].join(",");
  const seen = new WeakSet();
  const watcher = still || !("IntersectionObserver" in window) ? null
    : new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add("shown");
        watcher.unobserve(entry.target);
      }
    }, { rootMargin: "0px 0px -6% 0px" });

  function prepare(root) {
    if (!watcher) return;
    const found = root.matches?.(REVEAL) ? [root] : [];
    found.push(...(root.querySelectorAll?.(REVEAL) || []));
    for (const node of found) {
      if (seen.has(node) || !node.isConnected || !node.parentElement) continue;
      seen.add(node);
      // Only what is still below the fold moves; what is on screen stays put.
      const top = node.getBoundingClientRect().top;
      if (node.offsetParent !== null && top < window.innerHeight) continue;
      const place = Math.min([...node.parentElement.children].indexOf(node), 5);
      node.style.setProperty("--reveal-delay", `${place * 60}ms`);
      node.classList.add("reveal");
      watcher.observe(node);
    }
  }

  /* ---------- a pressed button shows it is working ---------- */
  let pressed = null;
  let pressedAt = 0;
  function remember(button) {
    if (!button || button.disabled) return;
    pressed = button;
    pressedAt = performance.now();
  }
  document.addEventListener("click", (event) => remember(event.target.closest?.("button")), true);
  document.addEventListener("submit", (event) => {
    remember(event.submitter || event.target.querySelector("button[type=submit], button:not([type])"));
  }, true);

  const send = window.fetch.bind(window);
  window.fetch = (...args) => {
    // Every request a press starts within a moment belongs to that button.
    const button = pressed && performance.now() - pressedAt < 800 && pressed.isConnected ? pressed : null;
    if (button) {
      button.dataset.waiting = String(Number(button.dataset.waiting || 0) + 1);
      button.classList.add("busy");
      button.setAttribute("aria-busy", "true");
    }
    const request = send(...args);
    if (button) {
      request.finally(() => {
        const left = Number(button.dataset.waiting || 1) - 1;
        button.dataset.waiting = String(left);
        if (left > 0) return;
        button.classList.remove("busy");
        button.removeAttribute("aria-busy");
      }).catch(() => {});
    }
    return request;
  };

  /* ---------- messages slide in when they appear or change ---------- */
  const MESSAGE = ".error, .success, .notice, .email-note, [role=alert], [role=status]";
  function announce(node) {
    const message = node.nodeType === 1 ? node.closest(MESSAGE) : node.parentElement?.closest(MESSAGE);
    if (!message || message.hidden || !message.textContent.trim() || still) return;
    message.classList.remove("pop");
    void message.offsetWidth; // start the animation again
    message.classList.add("pop");
  }

  /* ---------- fields say whether they will be accepted ---------- */
  const CHECKED = "input:not([type=checkbox]):not([type=radio]):not([type=hidden]):not([type=file]):not([type=range]), select, textarea";
  function hasRules(field) {
    return field.required || field.pattern || field.minLength > 0 || field.min || field.max
      || ["email", "url", "number", "date"].includes(field.type);
  }
  function judge(field) {
    if (!field.matches?.(CHECKED) || !field.dataset.touched || !hasRules(field)) return;
    const empty = field.value.trim() === "";
    const good = !empty && field.checkValidity() && field.getAttribute("aria-invalid") !== "true";
    field.classList.toggle("field-ok", good);
    field.classList.toggle("field-bad", !empty && !field.validity.valid);
  }
  document.addEventListener("focusout", (event) => {
    if (!event.target.matches?.(CHECKED)) return;
    event.target.dataset.touched = "1";
    judge(event.target);
  });
  document.addEventListener("input", (event) => judge(event.target));
  document.addEventListener("change", (event) => judge(event.target));
  document.addEventListener("reset", (event) => {
    for (const field of event.target.querySelectorAll(".field-ok, .field-bad")) {
      field.classList.remove("field-ok", "field-bad");
      delete field.dataset.touched;
    }
  });

  /* ---------- admin figures count up ---------- */
  const counting = new WeakMap();
  function countUp(figure) {
    if (still || counting.get(figure) === figure.textContent) return;
    const final = figure.textContent;
    const parts = final.match(/^(\D*?)(\d[\d,]*)(\.\d+)?(\D*)$/);
    if (!parts) return;
    const target = Number((parts[2] + (parts[3] || "")).replaceAll(",", ""));
    if (!target) return;
    const decimals = parts[3] ? parts[3].length - 1 : 0;
    const grouped = parts[2].includes(",");
    const start = performance.now();
    const length = 700;
    const step = (now) => {
      if (figure.textContent !== counting.get(figure)) return; // the page changed it again
      const done = Math.min((now - start) / length, 1);
      const value = target * (1 - (1 - done) ** 3);
      const text = done === 1 ? final : parts[1] + (grouped
        ? value.toLocaleString("en-IN", { minimumFractionDigits: decimals, maximumFractionDigits: decimals })
        : value.toFixed(decimals)) + parts[4];
      figure.textContent = text;
      counting.set(figure, text);
      if (done < 1) requestAnimationFrame(step);
    };
    const first = parts[1] + (decimals ? (0).toFixed(decimals) : "0") + parts[4];
    figure.textContent = first;
    counting.set(figure, first);
    requestAnimationFrame(step);
  }

  /* ---------- admin charts draw in ---------- */
  function draw(root) {
    if (still || !root.querySelectorAll) return;
    for (const line of root.querySelectorAll(".chart path.line:not(.drawn)")) {
      line.setAttribute("pathLength", "1");
      line.classList.add("drawn");
    }
  }

  /* ---------- watch the page for new content ---------- */
  const changes = new MutationObserver((records) => {
    for (const record of records) {
      if (record.type === "attributes") {
        if (record.attributeName === "hidden" && !record.target.hidden) {
          announce(record.target);
          prepare(record.target);
        }
        continue;
      }
      announce(record.target);
      for (const node of record.addedNodes) {
        if (node.nodeType !== 1) continue;
        prepare(node);
        draw(node);
        if (node.matches("dd.figure")) countUp(node);
        for (const figure of node.querySelectorAll("dd.figure")) countUp(figure);
      }
    }
  });

  function start() {
    prepare(document.body);
    draw(document.body);
    changes.observe(document.body, {
      childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["hidden"],
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();

  /* ---------- the admin menu folds away on a phone ---------- */
  const side = document.querySelector(".side");
  const menu = side?.querySelector(".admin-nav");
  if (menu) {
    menu.id ||= "admin-nav";
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "menu-toggle";
    toggle.setAttribute("aria-controls", menu.id);
    toggle.setAttribute("aria-expanded", "false");
    toggle.append(document.createElement("span"), "Menu");
    side.insertBefore(toggle, menu);
    const close = () => {
      side.classList.remove("menu-open");
      toggle.setAttribute("aria-expanded", "false");
    };
    toggle.addEventListener("click", () => {
      const open = side.classList.toggle("menu-open");
      toggle.setAttribute("aria-expanded", String(open));
    });
    menu.addEventListener("click", (event) => { if (event.target.closest("a")) close(); });
    document.addEventListener("keydown", (event) => { if (event.key === "Escape") close(); });
  }
})();
