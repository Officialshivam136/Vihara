/* Vihara Enhancements (100% self-hosted, CSP-safe):
   1. Shareable bundle links (#/share?city=...&date=...&v=id1,id2) + WhatsApp quick-share
   2. Budget Auto-Builder ("Auto-fill for my budget") on #/bundle
   3. Multi-function wedding planner (Haldi, Mehendi, Sangeet, Wedding, Reception)
   4. Side-by-side Vendor Comparison drawer & modal (up to 3 vendors)
   5. Swipeable Photo Lightbox for vendor work photos (.work-grid a)
   6. Hindi / English UI language toggle (#lang-toggle)
   7. Progressive view transitions on hash navigation */
"use strict";

(() => {
  const MAX_COMPARE = 3;
  const FN_KEY = "vihara-functions";
  const LANG_KEY = "vihara-lang";
  const CORE_SERVICES = ["venue", "caterer", "decorator", "photographer", "makeup", "entertainment", "invites", "mehendi"];
  const FUNCTIONS = [
    ["haldi", "Haldi"],
    ["mehendi", "Mehendi"],
    ["sangeet", "Sangeet"],
    ["wedding", "Wedding"],
    ["reception", "Reception"],
  ];

  const hasAppState = () => typeof state !== "undefined" && typeof el === "function";

  /* ---------- 1. Shareable Bundle URL & WhatsApp Share ---------- */
  function shareUrl() {
    if (!hasAppState()) return location.href;
    const ids = Object.values(state.selected || {}).map((v) => v.id).filter(Boolean);
    const params = new URLSearchParams();
    if (state.city) params.set("city", state.city);
    if (state.date) params.set("date", state.date);
    const guests = document.getElementById("guest-count")?.value || "";
    if (guests) params.set("guests", guests);
    if (state.budget) params.set("budget", String(state.budget));
    if (ids.length) params.set("v", ids.join(","));
    return `${location.origin}/app#/share?${params.toString()}`;
  }

  function loadFunctions() {
    try {
      const parsed = JSON.parse(localStorage.getItem(FN_KEY));
      return parsed && typeof parsed === "object" ? parsed : {};
    } catch {
      return {};
    }
  }

  function saveFunctions(data) {
    try { localStorage.setItem(FN_KEY, JSON.stringify(data)); } catch { /* ignore */ }
  }

  function shareText(includeReceipt = false) {
    if (!hasAppState()) return "Check out Vihara wedding vendors";
    const lines = ["Vihara Wedding Plan"];
    if (state.city || state.date) lines.push(`${state.city || ""}${state.city && state.date ? " • " : ""}${state.date ? niceDate(state.date) : ""}`);
    if (includeReceipt && state.sentWith?.id) lines.push(`Booking ID: ${state.sentWith.id}`);
    const picked = Object.values(state.selected || {});
    if (picked.length) {
      lines.push("");
      let total = 0;
      for (const v of picked) {
        total += v.price || 0;
        lines.push(`• ${service(v.category).short}: ${v.name} (₹${Number(v.price || 0).toLocaleString("en-IN")})`);
      }
      lines.push(`Total: ₹${Number(total).toLocaleString("en-IN")}`);
    }
    const fns = loadFunctions();
    const activeFns = FUNCTIONS.filter(([k]) => fns[k]?.on).map(([k, label]) => {
      const d = fns[k]?.date ? ` (${niceDate(fns[k].date)})` : "";
      const g = fns[k]?.guests ? ` • ${fns[k].guests} guests` : "";
      return `  - ${label}${d}${g}`;
    });
    if (activeFns.length) lines.push("", "Functions:", ...activeFns);
    lines.push("", shareUrl());
    return lines.join("\n");
  }

  function buildShareControls(noteId, isReceipt = false) {
    const note = el("p", { class: "share-note", id: noteId, role: "status", hidden: "" });
    const copy = el("button", { type: "button", class: "share-btn" }, "Copy link");
    copy.addEventListener("click", async () => {
      const url = shareUrl();
      try {
        await navigator.clipboard.writeText(url);
        note.textContent = "Share link copied.";
      } catch {
        note.textContent = url;
      }
      note.hidden = false;
    });
    const wa = el("a", {
      class: "share-btn share-btn--wa",
      href: "#",
      target: "_blank",
      rel: "noopener noreferrer",
    }, "WhatsApp");
    wa.addEventListener("click", () => {
      wa.href = `https://wa.me/?text=${encodeURIComponent(shareText(isReceipt))}`;
    });
    return el("div", { class: "share-wrap" }, el("div", { class: "share-actions" }, copy, wa), note);
  }

  async function handleShareHash() {
    if (!hasAppState() || !location.hash.startsWith("#/share")) return;
    const query = location.hash.split("?")[1] || "";
    const params = new URLSearchParams(query);
    const city = params.get("city") || "";
    const date = params.get("date") || "";
    const guests = params.get("guests") || "";
    const budget = Number(params.get("budget") || 0);
    const ids = (params.get("v") || "").split(",").map((s) => s.trim()).filter(Boolean);

    if (city && document.getElementById("city")) document.getElementById("city").value = city;
    if (date && document.getElementById("date")) document.getElementById("date").value = date;
    if (guests && document.getElementById("guest-count")) document.getElementById("guest-count").value = guests;
    if (budget > 0 && document.getElementById("budget")) {
      state.budget = budget;
      document.getElementById("budget").value = String(budget);
    }
    if (city && date) {
      state.city = city;
      state.date = date;
      if (typeof search === "function") await search(false);
      else if (typeof loadVendors === "function") await loadVendors();
      const byId = new Map();
      for (const list of Object.values(state.vendors || {})) {
        for (const v of list) byId.set(v.id, v);
      }
      state.selected = {};
      let missing = 0;
      for (const id of ids) {
        const v = byId.get(id);
        if (v) state.selected[v.category] = v;
        else missing += 1;
      }
      if (typeof syncSelection === "function") syncSelection();
      if (missing > 0 && document.getElementById("notice")) {
        const n = document.getElementById("notice");
        n.textContent = `${missing} vendor${missing === 1 ? "" : "s"} from that link ${missing === 1 ? "is" : "are"} no longer free on ${niceDate(date)}.`;
        n.hidden = false;
      }
    }
    location.hash = "#/bundle";
  }

  /* ---------- 2. Budget Auto-Builder & Share Controls in #view-bundle ---------- */
  function enhanceBundleView() {
    const summary = document.querySelector("#view-bundle .summary");
    if (summary && !summary.querySelector(".share-wrap")) {
      summary.append(buildShareControls("bundle-share-note", false));
    }
    const budgetInput = document.getElementById("budget");
    if (budgetInput && !document.getElementById("budget-fit-btn")) {
      const msg = el("p", { class: "budget-fit-msg", id: "budget-fit-msg", role: "status", hidden: "" });
      const fitBtn = el("button", { type: "button", class: "budget-fit-btn", id: "budget-fit-btn" },
        "Auto-fill best bundle for my budget");
      fitBtn.addEventListener("click", () => {
        if (!state.ready) {
          msg.textContent = "Choose your city and wedding date first.";
          msg.hidden = false;
          return;
        }
        const budget = Number(budgetInput.value || 0);
        if (!budget || budget < 10000) {
          msg.textContent = "Enter a budget (for example, 500000).";
          msg.hidden = false;
          return;
        }
        const pool = CORE_SERVICES.filter((c) => (state.vendors[c] || []).length);
        // Cheapest vendor first, then upgrade ratings within budget
        const picks = {};
        let sum = 0;
        for (const cat of [...pool].sort((a, b) =>
          Math.min(...state.vendors[a].map((v) => v.price)) - Math.min(...state.vendors[b].map((v) => v.price)))) {
          const cheapest = [...state.vendors[cat]].sort((a, b) => a.price - b.price || b.rating - a.rating)[0];
          if (cheapest && sum + cheapest.price <= budget) {
            picks[cat] = cheapest;
            sum += cheapest.price;
          }
        }
        for (;;) {
          let best = null;
          for (const [cat, chosen] of Object.entries(picks)) {
            for (const v of state.vendors[cat]) {
              const gain = (v.rating || 0) - (chosen.rating || 0);
              const extra = v.price - chosen.price;
              if (gain <= 0 || sum + extra > budget) continue;
              if (!best || gain > best.gain || (gain === best.gain && extra < best.extra)) {
                best = { cat, v, gain, extra };
              }
            }
          }
          if (!best) break;
          picks[best.cat] = best.v;
          sum += best.extra;
        }
        const count = Object.keys(picks).length;
        if (!count) {
          msg.textContent = "No free vendor fits that budget yet. Try raising it.";
          msg.hidden = false;
          return;
        }
        state.selected = picks;
        state.extras = {};
        state.budget = budget;
        if (typeof syncSelection === "function") syncSelection();
        if (typeof drawBuilder === "function") drawBuilder();
        msg.textContent = `Picked ${count} vendor${count === 1 ? "" : "s"} for ₹${sum.toLocaleString("en-IN")} (₹${(budget - sum).toLocaleString("en-IN")} left).`;
        msg.hidden = false;
      });
      budgetInput.parentElement.after(fitBtn, msg);
    }

    // Multi-function wedding planner
    const bundleView = document.getElementById("view-bundle");
    if (bundleView && !document.getElementById("functions-card")) {
      const saved = loadFunctions();
      const grid = el("div", { class: "functions-grid" });
      for (const [key, label] of FUNCTIONS) {
        const entry = saved[key] || { on: key === "wedding", date: "", guests: "" };
        const tick = el("input", { type: "checkbox" });
        tick.checked = Boolean(entry.on);
        const day = el("input", { type: "date", "aria-label": `${label} date` });
        day.value = entry.date || (key === "wedding" ? state.date || "" : "");
        const g = el("input", { type: "number", inputmode: "numeric", min: "1", max: "100000", placeholder: "Guests", "aria-label": `${label} guests` });
        g.value = entry.guests || "";
        const persist = () => {
          const cur = loadFunctions();
          cur[key] = { on: tick.checked, date: day.value, guests: g.value };
          saveFunctions(cur);
        };
        tick.addEventListener("change", persist);
        day.addEventListener("change", persist);
        g.addEventListener("input", persist);
        grid.append(el("div", { class: "fn-row" },
          el("label", { class: "fn-toggle" }, tick, label),
          day,
          g));
      }
      bundleView.append(el("details", { class: "functions-card", id: "functions-card" },
        el("summary", {}, "Plan multiple functions (Haldi, Mehendi, Sangeet, Reception)"),
        el("p", { class: "hint small" }, "Track dates and guest counts for each ceremony. Included automatically when you share on WhatsApp."),
        grid));
    }

    // Share button on confirmation receipt
    const conf = document.querySelector("#view-confirmation .receipt");
    if (conf && !conf.querySelector(".share-wrap")) {
      conf.append(buildShareControls("receipt-share-note", true));
    }
  }

  /* ---------- 3. Side-by-side Vendor Comparison ---------- */
  const compareIds = new Set();
  let compareBar = null;

  function findVendorById(id) {
    if (!hasAppState()) return null;
    for (const list of Object.values(state.vendors || {})) {
      const hit = list.find((v) => v.id === id);
      if (hit) return hit;
    }
    return (state.directory || []).find((v) => v.id === id) || null;
  }

  function compareBarAllowed() {
    const h = location.hash || "#/";
    return !(h.startsWith("#/bundle") || h.startsWith("#/confirmation") || h.startsWith("#/join") || h.startsWith("#/my-booking") || h.startsWith("#/vendor/"));
  }

  function updateCompareBar() {
    if (!compareIds.size || !compareBarAllowed()) {
      if (compareBar) compareBar.hidden = true;
      return;
    }
    if (!compareBar) {
      const label = el("span", { id: "compare-count" });
      const go = el("button", { type: "button", class: "compare-go" }, "Compare");
      go.addEventListener("click", openCompareModal);
      const clear = el("button", { type: "button", class: "compare-clear" }, "Clear");
      clear.addEventListener("click", () => {
        compareIds.clear();
        for (const box of document.querySelectorAll(".compare-toggle input")) box.checked = false;
        updateCompareBar();
      });
      compareBar = el("div", { class: "compare-bar", role: "region", "aria-label": "Compare vendors" }, label, go, clear);
      document.body.append(compareBar);
    }
    compareBar.querySelector("#compare-count").textContent = `${compareIds.size} selected to compare`;
    compareBar.hidden = false;
  }

  function attachCompareToggles() {
    for (const card of document.querySelectorAll("#categories .card, #honeymoon-list .card")) {
      if (card.querySelector(".compare-toggle")) continue;
      const input = card.querySelector(".pick input");
      const id = input?.value;
      if (!id) continue;
      const box = el("input", { type: "checkbox" });
      box.checked = compareIds.has(id);
      box.addEventListener("change", () => {
        if (box.checked) {
          if (compareIds.size >= MAX_COMPARE) {
            box.checked = false;
            return;
          }
          compareIds.add(id);
        } else {
          compareIds.delete(id);
        }
        updateCompareBar();
      });
      card.querySelector(".card-info")?.append(el("label", { class: "compare-toggle" }, box, "Compare"));
    }
  }

  function openCompareModal() {
    const vendors = [...compareIds].map(findVendorById).filter(Boolean);
    if (!vendors.length) return;
    const close = () => overlay.remove();
    const closeBtn = el("button", { type: "button", class: "v-modal-close", "aria-label": "Close" }, "×");
    closeBtn.addEventListener("click", close);
    const cols = vendors.map((v) => el("div", { class: "compare-col" },
      el("img", { src: typeof photoOf === "function" ? photoOf(v.category, v) : pictureFor(v.category, v.id), alt: "" }),
      el("h3", {}, v.name),
      el("dl", {},
        el("div", {}, el("dt", {}, "Service"), el("dd", {}, service(v.category).short)),
        el("div", {}, el("dt", {}, "Price"), el("dd", {}, `₹${Number(v.price).toLocaleString("en-IN")}`)),
        el("div", {}, el("dt", {}, "Rating"), el("dd", {}, v.rating ? `★ ${v.rating.toFixed(1)}` : "New")),
        el("div", {}, el("dt", {}, "City"), el("dd", {}, v.city)),
        el("div", {}, el("dt", {}, "Packages"), el("dd", {}, String((v.packages || []).length))),
        el("div", {}, el("dt", {}, "Extras"), el("dd", {}, String((v.options || []).length)))),
      el("a", { class: "outline", href: `#/vendor/${v.id}` }, "View details")));
    cols.forEach((c) => c.querySelector("a").addEventListener("click", close));

    const overlay = el("div", { class: "v-modal", role: "dialog", "aria-modal": "true", "aria-label": "Compare vendors" },
      el("div", { class: "v-modal-box" },
        el("div", { class: "v-modal-head" }, el("h2", {}, "Compare vendors"), closeBtn),
        el("div", { class: "compare-grid" }, ...cols)));
    overlay.addEventListener("click", (e) => { if (e.target === overlay) close(); });
    document.body.append(overlay);
  }

  /* ---------- 4. Swipeable Photo Lightbox ---------- */
  function bindLightbox() {
    document.addEventListener("click", (e) => {
      const link = e.target.closest?.(".work-grid a");
      if (!link) return;
      const grid = link.closest(".work-grid");
      const items = [...grid.querySelectorAll("a")].map((a) => ({
        href: a.getAttribute("href"),
        alt: a.querySelector("img")?.alt || "Vendor work photo",
      }));
      let idx = [...grid.querySelectorAll("a")].indexOf(link);
      if (idx < 0) return;
      e.preventDefault();

      const img = el("img", { class: "lightbox-img", src: items[idx].href, alt: items[idx].alt });
      const count = el("span", {}, `${idx + 1} / ${items.length}`);
      const show = (next) => {
        idx = (next + items.length) % items.length;
        img.src = items[idx].href;
        img.alt = items[idx].alt;
        count.textContent = `${idx + 1} / ${items.length}`;
      };
      const prev = el("button", { type: "button" }, "← Prev");
      const next = el("button", { type: "button" }, "Next →");
      const closeBtn = el("button", { type: "button" }, "Close ×");
      const close = () => {
        document.removeEventListener("keydown", onKey);
        overlay.remove();
      };
      const onKey = (ev) => {
        if (ev.key === "Escape") close();
        else if (ev.key === "ArrowLeft") show(idx - 1);
        else if (ev.key === "ArrowRight") show(idx + 1);
      };
      prev.addEventListener("click", () => show(idx - 1));
      next.addEventListener("click", () => show(idx + 1));
      closeBtn.addEventListener("click", close);
      document.addEventListener("keydown", onKey);

      const overlay = el("div", { class: "v-modal", role: "dialog", "aria-modal": "true", "aria-label": "Photo viewer" },
        el("div", { class: "lightbox-box" },
          img,
          el("div", { class: "lightbox-nav" }, ...(items.length > 1 ? [prev, count, next] : [count]), closeBtn)));
      overlay.addEventListener("click", (ev) => { if (ev.target === overlay) close(); });
      document.body.append(overlay);
    });
  }

  /* ---------- 5. Hindi / English UI Language Toggle ---------- */
  const HI = {
    "#nav-services": "सेवाएं",
    "#nav-packages": "पैकेज",
    "#nav-bundle": "बंडल बनाएं",
    "#nav-vendors": "वेंडर बनें",
    "#nav-booking .signin-text": "मेरी बुकिंग",
    "#install": "ऐप इंस्टॉल करें",
    ".hero .eyebrow-3d": "दिल्ली NCR · बिजनौर · एक अनुरोध",
    ".hero-lead": "दिल्ली NCR और बिजनौर के कैटरर, फोटोग्राफर, डेकोरेटर और अन्य सेवाएं — अपनी पसंद चुनें और एक ही अनुरोध भेजें।",
    ".hero-pills li:nth-child(1)": "कीमत पहले दिखें",
    ".hero-pills li:nth-child(2)": "ऑनलाइन पेमेंट नहीं",
    ".hero-pills li:nth-child(3)": "टीम कॉल पर कन्फर्म करेगी",
    ".hero-float--top strong": "पक्की तारीखें",
    ".hero-float--top span": "सिर्फ उस दिन उपलब्ध वेंडर",
    ".hero-float--bot strong": "एक बंडल",
    ".hero-float--bot span": "एक ही कन्फर्मेशन कॉल",
    "label[for='city']": "शहर",
    "label[for='date']": "शादी की तारीख",
    "label[for='guest-count']": "मेहमान",
    "#explore": "कौन उपलब्ध है देखें →",
    "#services-title": "शादी की सेवाएं देखें",
    "#packages-title": "चुनिंदा वेडिंग पैकेज",
    "#styles-title": "पसंदीदा स्टाइल देखें",
    "#gallery-3d-title": "शादी की झलकियां",
    "#join-band-title": "दिल्ली NCR या बिजनौर में वेडिंग सेवा देते हैं?",
    "#for-vendors .band-action": "वेंडर के रूप में जुड़ें →",
    "#foot-plan": "प्लान",
    "#foot-services": "सेवाएं",
    "#foot-information": "जानकारी",
    ".tabbar a[data-tab='home'] span:last-child": "होम",
    ".tabbar a[data-tab='services'] span:last-child": "वेंडर",
    ".tabbar a[data-tab='plan'] span:nth-child(2)": "बंडल",
    ".tabbar a[data-tab='booking'] span:last-child": "बुकिंग",
  };
  const EN_CACHE = new Map();

  function applyLang(lang) {
    const isHi = lang === "hi";
    document.documentElement.lang = isHi ? "hi" : "en";
    const toggle = document.getElementById("lang-toggle");
    if (toggle) {
      toggle.textContent = isHi ? "EN" : "हिं";
      toggle.setAttribute("aria-label", isHi ? "Switch language to English" : "Switch language to Hindi");
    }
    const h1 = document.querySelector(".hero h1");
    if (h1 && !h1.classList.contains("own-words")) {
      if (!EN_CACHE.has("hero-h1")) EN_CACHE.set("hero-h1", h1.innerHTML);
      if (isHi) h1.textContent = "आपकी तारीख पर उपलब्ध वेडिंग वेंडर";
      else h1.innerHTML = EN_CACHE.get("hero-h1");
    }
    for (const [sel, hiText] of Object.entries(HI)) {
      const node = document.querySelector(sel);
      if (!node) continue;
      // Only update plain text nodes so nested icon/caret spans stay intact.
      const textNode = [...node.childNodes].find((n) => n.nodeType === Node.TEXT_NODE && n.nodeValue.trim());
      if (textNode) {
        if (!EN_CACHE.has(sel)) EN_CACHE.set(sel, textNode.nodeValue);
        textNode.nodeValue = isHi ? hiText : EN_CACHE.get(sel);
      } else {
        if (!EN_CACHE.has(sel)) EN_CACHE.set(sel, node.textContent);
        node.textContent = isHi ? hiText : EN_CACHE.get(sel);
      }
    }
  }

  function bindLangToggle() {
    const btn = document.getElementById("lang-toggle");
    if (!btn) return;
    let saved = "en";
    try { saved = localStorage.getItem(LANG_KEY) || "en"; } catch { /* ignore */ }
    if (saved === "hi") applyLang("hi");
    btn.addEventListener("click", () => {
      const next = document.documentElement.lang === "hi" ? "en" : "hi";
      try { localStorage.setItem(LANG_KEY, next); } catch { /* ignore */ }
      applyLang(next);
    });
  }

  /* ---------- 6. Progressive View Transitions ---------- */
  function bindShareListener() {
    window.addEventListener("hashchange", () => {
      if (location.hash.startsWith("#/share")) handleShareHash();
      updateCompareBar();
    });
  }

  function init() {
    enhanceBundleView();
    attachCompareToggles();
    bindLightbox();
    bindLangToggle();
    bindShareListener();
    if (location.hash.startsWith("#/share")) setTimeout(handleShareHash, 250);

    if ("MutationObserver" in window) {
      let queued = false;
      const mo = new MutationObserver(() => {
        if (queued) return;
        queued = true;
        requestAnimationFrame(() => {
          queued = false;
          enhanceBundleView();
          attachCompareToggles();
        });
      });
      mo.observe(document.body, { childList: true, subtree: true });
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
