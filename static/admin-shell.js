/* Admin: finding your way around. The menu's groups fold away and remember it, a
   folded group shows how many things wait inside it, and on a phone the menu is a
   drawer opened from a bar at the bottom of the screen. Also closes the More menus
   on booking cards. What each section shows is in admin.js and the other admin
   scripts; nothing here talks to the server. */
"use strict";

(() => {
  const side = document.querySelector(".side");
  const nav = side.querySelector(".admin-nav");
  nav.id ||= "admin-nav";
  const STORED = "vihara-menu-folded"; // localStorage: the groups folded on this device

  // Change the page only when something changed, as the watcher below sees every change.
  const put = (node, text) => { if (node.textContent !== text) node.textContent = text; };
  const show = (node, on) => { if (node.hidden === on) node.hidden = !on; };
  const count = (badge) => (badge && !badge.hidden ? Number(badge.textContent) || 0 : 0);

  /* ---------- groups that fold away ---------- */

  // The groups used less often start folded, so the menu fits a laptop screen.
  let folded = new Set(["desk", "business", "admin"]);
  try {
    const saved = JSON.parse(localStorage.getItem(STORED));
    if (Array.isArray(saved)) folded = new Set(saved.filter((key) => typeof key === "string"));
  } catch {
    // storage blocked or unreadable: the usual groups stay folded
  }
  const groups = [...nav.querySelectorAll(".nav-sec")];
  const headOf = (group) => group.querySelector(".nav-group");
  const itemsOf = (group) => group.querySelector(".nav-items");

  function setOpen(group, open) {
    const head = headOf(group);
    if (head.getAttribute("aria-expanded") !== String(open)) head.setAttribute("aria-expanded", String(open));
    show(itemsOf(group), open);
    if (group.classList.contains("folded") === open) group.classList.toggle("folded", !open);
  }

  for (const group of groups) {
    setOpen(group, !folded.has(group.dataset.sec));
    headOf(group).addEventListener("click", () => {
      const open = itemsOf(group).hidden;
      setOpen(group, open);
      if (open) folded.delete(group.dataset.sec);
      else folded.add(group.dataset.sec);
      try {
        localStorage.setItem(STORED, JSON.stringify([...folded]));
      } catch {
        // storage blocked: the choice lasts until the page is left
      }
      update();
    });
  }

  /* ---------- on a phone: a bar at the bottom, and the menu as a drawer ---------- */

  const PLACES = [
    ["dashboard", "dashboard", "Home"],
    ["bookings", "bookings", "Bookings", "badge-pending"],
    ["enquiries", "inbox", "Enquiries", "badge-enquiries"],
    ["calendar", "calendar", "Calendar"],
  ];
  const picture = (name) => el("span", { class: `ico i-${name}`, "aria-hidden": "true" });
  const copies = []; // [badge in the bar, badge in the menu it copies]
  const bar = el("nav", { class: "phone-bar no-print", "aria-label": "Main sections" });
  for (const [view, icon, label, source] of PLACES) {
    const link = el("a", { href: `#${view}`, "data-view": view }, picture(icon), el("span", {}, label));
    if (source) {
      const badge = el("span", { class: "badge", hidden: "" });
      link.append(badge);
      copies.push([badge, document.getElementById(source)]);
    }
    bar.append(link);
  }
  const menuBadge = el("span", { class: "badge", hidden: "" });
  const menuButton = el("button", {
    type: "button", class: "phone-menu", "aria-controls": nav.id, "aria-expanded": "false",
  }, el("span", { class: "menu-lines", "aria-hidden": "true" }), el("span", {}, "Menu"), menuBadge);
  bar.append(menuButton);

  const close = el("button", { type: "button", class: "menu-close", "aria-label": "Close the menu" });
  side.prepend(close);
  const scrim = el("div", { class: "scrim no-print", hidden: "" });
  document.getElementById("signed-in").append(bar, scrim);

  const isOpen = () => side.classList.contains("menu-open");
  const page = document.querySelector(".main-col");
  function openMenu(open) {
    side.classList.toggle("menu-open", open);
    scrim.hidden = !open;
    // While the drawer is open, the keys stay in it.
    page.inert = open;
    bar.inert = open;
    menuButton.setAttribute("aria-expanded", String(open));
    document.body.classList.toggle("menu-locked", open);
    if (!open) return;
    // Wait for the drawer to be drawn, then start from where you are.
    requestAnimationFrame(() => requestAnimationFrame(() => {
      (nav.querySelector('a[aria-current="page"]') || nav.querySelector("a")).focus({ preventScroll: true });
    }));
  }
  menuButton.addEventListener("click", () => openMenu(!isOpen()));
  close.addEventListener("click", () => {
    openMenu(false);
    menuButton.focus();
  });
  scrim.addEventListener("click", () => openMenu(false));
  nav.addEventListener("click", (event) => { if (event.target.closest("a")) openMenu(false); });
  // Turned to a wider screen, the menu is a sidebar again.
  window.matchMedia("(min-width: 900px)").addEventListener("change", (event) => {
    if (event.matches) openMenu(false);
  });

  /* ---------- counts and where you are, kept in step with the menu ---------- */

  // A long menu scrolls by itself, so the section you are in is never out of sight:
  // to the middle, which near either end of the menu shows that end in full.
  function bringIntoSight(link) {
    const box = nav.getBoundingClientRect();
    const item = link.getBoundingClientRect();
    if (item.top >= box.top && item.bottom <= box.bottom) return;
    nav.scrollTop += (item.top + item.bottom) / 2 - (box.top + box.bottom) / 2;
  }

  let shownView = "";
  function update() {
    const current = nav.querySelector('a[aria-current="page"]');
    const view = current ? current.id.replace("tab-", "") : "";
    if (view !== shownView) {
      // A new section: the groups go back to how they were left, except that the
      // group of the section you are in opens (without changing what is remembered).
      for (const group of groups) {
        setOpen(group, !folded.has(group.dataset.sec) || Boolean(current && group.contains(current)));
      }
      if (current) requestAnimationFrame(() => bringIntoSight(current));
      shownView = view;
    }

    // A folded group says how many things wait inside it.
    for (const group of groups) {
      const waiting = [...itemsOf(group).querySelectorAll(".badge")].reduce((all, badge) => all + count(badge), 0);
      const sum = headOf(group).querySelector(".nav-sum");
      put(sum, String(waiting));
      show(sum, waiting > 0 && group.classList.contains("folded"));
    }
    let shown = 0;
    for (const [copy, source] of copies) {
      put(copy, source.textContent);
      show(copy, !source.hidden && source.textContent !== "");
      shown += count(source);
    }
    // The menu button counts what waits in the sections the bar does not have.
    const elsewhere = [...nav.querySelectorAll(".badge:not(.nav-sum)")]
      .reduce((all, badge) => all + count(badge), 0) - shown;
    put(menuBadge, String(elsewhere));
    show(menuBadge, elsewhere > 0);

    let inBar = false;
    for (const link of bar.querySelectorAll("a")) {
      const here = link.dataset.view === view;
      inBar ||= here;
      if (here !== (link.getAttribute("aria-current") === "page")) {
        if (here) link.setAttribute("aria-current", "page");
        else link.removeAttribute("aria-current");
      }
    }
    // Somewhere the bar has no place for: the menu button is where you are.
    menuButton.classList.toggle("here", Boolean(view) && !inBar);
  }
  new MutationObserver(update).observe(nav, {
    subtree: true, childList: true, characterData: true, attributes: true,
    attributeFilter: ["hidden", "aria-current"],
  });
  update();

  /* ---------- More menus on booking cards ---------- */

  const closeMenus = (keep) => {
    for (const menu of document.querySelectorAll("details.more-menu[open]")) {
      if (menu !== keep) menu.open = false;
    }
  };
  // A choice made in a menu closes it; a press or a move anywhere else closes them all.
  document.addEventListener("click", (event) => {
    const menu = event.target.closest?.("details.more-menu");
    if (menu && event.target.closest(".more-list button")) menu.open = false;
    else closeMenus(menu);
  });
  document.addEventListener("focusin", (event) => closeMenus(event.target.closest?.("details.more-menu")));
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    const menu = document.querySelector("details.more-menu[open]");
    if (menu) {
      menu.open = false;
      menu.querySelector("summary").focus();
    } else if (isOpen()) {
      openMenu(false);
      menuButton.focus();
    }
  });
})();
