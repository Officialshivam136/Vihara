/* Light or dark pages, chosen with the moon and sun button at the top and kept on
   this device. Loaded in <head>, before the page is drawn, so it never flashes. */
"use strict";

(() => {
  const KEY = "vihara-mode";
  const root = document.documentElement;
  let mode = "light";
  try {
    if (localStorage.getItem(KEY) === "dark") mode = "dark";
  } catch {
    // storage blocked: stay light
  }
  root.dataset.mode = mode;

  function show() {
    const dark = root.dataset.mode === "dark";
    // The dark-lettered logo on light headers swaps for the light-lettered one.
    for (const img of document.querySelectorAll("img[data-logo-swap]")) {
      img.src = dark ? "/theme/logo-light.svg" : "/theme/logo.svg";
    }
    for (const button of document.querySelectorAll(".mode-toggle")) {
      button.setAttribute("aria-pressed", String(dark));
      button.title = dark ? "Light mode" : "Dark mode";
    }
  }

  function choose(next) {
    root.dataset.mode = next;
    try {
      localStorage.setItem(KEY, next);
    } catch {
      // storage blocked: the choice lasts until the page is left
    }
    show();
  }

  function button() {
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "mode-toggle";
    toggle.setAttribute("aria-label", "Dark mode");
    const icon = document.createElement("span");
    icon.className = "ico";
    icon.setAttribute("aria-hidden", "true");
    toggle.append(icon);
    return toggle;
  }

  function start() {
    for (const img of document.querySelectorAll('img[src="/theme/logo.svg"]')) {
      img.dataset.logoSwap = "";
    }
    // Pages with a simple header get the button next to their links.
    for (const header of document.querySelectorAll("header.site")) {
      if (header.querySelector(".mode-toggle")) continue;
      const before = header.querySelector(".back-home, #install");
      header.insertBefore(button(), before);
    }
    document.addEventListener("click", (event) => {
      if (!event.target.closest?.(".mode-toggle")) return;
      choose(root.dataset.mode === "dark" ? "light" : "dark");
    });
    // Another tab changed it.
    window.addEventListener("storage", (event) => {
      if (event.key !== KEY) return;
      root.dataset.mode = event.newValue === "dark" ? "dark" : "light";
      show();
    });
    show();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
