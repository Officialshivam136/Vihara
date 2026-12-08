/* Admin: documents seen, disputes and support tickets, pricing rules, discount
   codes and featured vendors, articles for families, and the availability
   calendar. Loaded before admin.js. Text from the server is only ever set as
   text, never as HTML. */
"use strict";

let tickets = []; // disputes and support, as last read
let teamNames = []; // who a ticket can be given to
let promos = null; // codes, pricing rules and featured vendors
let articles = [];
let editingArticle = ""; // the article in the form, or "" for a new one
let availMonth = ""; // "YYYY-MM" shown in the calendar
let availRequest = 0;
const ticketFilter = { disputes: "", support: "" }; // "" shows all but closed

const ISSUE_WORDS = {
  no_show: "Did not turn up", cancellation: "Cancelled", quality: "Poor work",
  payment: "Money", behaviour: "Behaviour", other: "Something else",
};
const TICKET_KINDS = {
  vendor_complaint: "Family's complaint about a vendor",
  customer_complaint: "Vendor's complaint about a family",
  support: "Question or request for help",
};
const STATUS_WORDS = { open: "Open", working: "Being handled", closed: "Closed" };
const ARTICLE_KINDS = { tip: "Wedding tip", spotlight: "Vendor spotlight", faq: "Common question" };

/* ---------- documents seen ---------- */

const idChecked = (documents) => documents.some((d) => d.key === "id_proof" && d.checked_by);

// Tick boxes for each document, saved as soon as one changes.
function documentList(documents, path, errorId, changed) {
  const list = el("ul", { class: "docs" });
  const draw = (rows) => list.replaceChildren(...rows.map((doc) => {
    const tick = el("input", { type: "checkbox", "aria-label": doc.label });
    tick.checked = Boolean(doc.checked_by);
    const note = el("input", { class: "doc-note", maxlength: "120",
      placeholder: "Which one, or what you noticed (optional)",
      "aria-label": `Note about ${doc.label}` });
    note.hidden = Boolean(doc.checked_by);
    // Only for papers that run out, such as a licence: the morning email warns a month before.
    const expires = el("input", { type: "date", class: "doc-expires",
      "aria-label": `${doc.label}: expires on (optional)`, title: "Expires on (optional)" });
    expires.hidden = Boolean(doc.checked_by);
    tick.addEventListener("change", () => attempt(null, errorId, async () => {
      tick.disabled = true;
      try {
        const reply = await adminApi(`${path}/documents/${doc.key}`, {
          method: "PUT", body: { checked: tick.checked, note: note.value, expires: expires.value },
        });
        draw(reply.documents);
        changed(reply.documents);
      } catch (error) {
        tick.checked = !tick.checked;
        throw error;
      } finally {
        tick.disabled = false;
      }
    }));
    return el("li", {}, tick, el("span", {}, doc.label),
      ...(doc.checked_by
        ? [el("span", { class: "meta" }, `Seen by ${doc.checked_by} on ${niceDate(doc.checked_on)}`
          + (doc.note ? `: ${doc.note}` : "")),
        ...(doc.expires ? [el("span", { class: doc.expires <= today() ? "meta overdue" : "meta" },
          `${doc.expires < today() ? "Ran out" : "Runs out"} on ${niceDate(doc.expires)}`)] : [])]
        : [note, el("label", { class: "small doc-expires-label" }, "Expires on (optional) ", expires)]));
  }));
  draw(documents);
  return list;
}

function drawVendorDocs(vendor) {
  $("vendor-docs-box").hidden = !vendor || !canMoney();
  if (!vendor || !canMoney()) return;
  // Fresh data with nothing new must not wipe a note being typed.
  const shows = JSON.stringify([vendor.id, vendor.documents]);
  if ($("vendor-docs").dataset.shows === shows) return;
  $("vendor-docs").dataset.shows = shows;
  $("vendor-docs").replaceChildren(documentList(vendor.documents, `/vendors/${vendor.id}`,
    "err-vendor-docs", (documents) => {
      vendor.documents = documents;
      $("vendor-docs").dataset.shows = JSON.stringify([vendor.id, documents]);
    }));
}

/* ---------- disputes and support ---------- */

const DESKS = {
  disputes: { kinds: ["vendor_complaint", "customer_complaint"], badge: "badge-disputes" },
  support: { kinds: ["support"], badge: "badge-support" },
};

function select(options, value = "", label = "") {
  const box = el("select", label ? { "aria-label": label } : {},
    ...options.map(([key, words]) => el("option", { value: key }, words)));
  if (options.some(([key]) => key === value)) box.value = value;
  return box;
}

function vendorOptions(first) {
  return [["", first], ...allVendors.map((v) => [v.id, `${v.name} (${capital(v.category)})`])];
}

function ticketForm(desk) {
  const disputes = desk === "disputes";
  const kind = select(DESKS[desk].kinds.map((k) => [k, TICKET_KINDS[k]]));
  const from = select([["family", "A family"], ["vendor", "A vendor"]]);
  const fields = {
    name: el("input", { maxlength: "100", autocomplete: "off" }),
    phone: el("input", { type: "tel", maxlength: "20", autocomplete: "off" }),
    subject: el("input", { maxlength: "120" }),
    details: el("input", { maxlength: "1000" }),
    booking_id: el("input", { maxlength: "40", spellcheck: "false", autocomplete: "off" }),
  };
  const issue = select(Object.entries(ISSUE_WORDS));
  const vendor = select(vendorOptions(disputes ? "Choose the vendor" : "No vendor"));
  const assigned = select([["", "Nobody yet"], ...teamNames.map((n) => [n, n])]);
  const error = el("p", { class: "error", role: "alert" });
  const done = el("p", { class: "success", role: "status" });
  error.hidden = true;
  done.hidden = true;
  const field = (label, control) => el("div", { class: "field" }, el("label", {}, label, control));
  const form = el("form", { novalidate: "" },
    el("div", { class: "gst-fields" },
      ...(disputes ? [field("Kind", kind)] : [field("From", from)]),
      field(disputes ? "Who complained" : "Their name", fields.name),
      field("Their phone", fields.phone),
      ...(disputes ? [field("What went wrong", issue)] : []),
      field(disputes ? "Vendor it is about" : "Vendor it is about (optional)", vendor),
      field("Booking ID (optional)", fields.booking_id),
      field("Give it to", assigned)),
    field("In a few words", fields.subject),
    field("What they said (optional)", fields.details),
    error, done,
    el("button", { type: "submit", class: "primary" }, disputes ? "Save dispute" : "Save ticket"));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    done.hidden = true;
    error.hidden = true;
    const button = event.submitter;
    button.disabled = true;
    adminApi("/tickets", {
      method: "POST",
      body: {
        kind: disputes ? kind.value : "support",
        ...(disputes ? { issue: issue.value } : { from: from.value }),
        vendor_id: vendor.value, assigned_to: assigned.value,
        ...Object.fromEntries(Object.entries(fields).map(([k, input]) => [k, input.value])),
      },
    }).then((reply) => {
      tickets = reply.tickets;
      teamNames = reply.team;
      form.reset();
      drawTickets();
      done.textContent = "Saved.";
      done.hidden = false;
    }).catch((problem) => {
      if (problem.status === 401) return;
      error.textContent = message(problem.message);
      error.hidden = false;
    }).finally(() => { button.disabled = false; });
  });
  return form;
}

function ticketCard(ticket, errorId) {
  const change = (body, button) => attempt(button, errorId, async () => {
    const reply = await adminApi(`/tickets/${ticket.id}`, { method: "PATCH", body });
    tickets = reply.tickets;
    drawTickets();
  });
  const assigned = select([["", "Nobody yet"], ...teamNames.map((n) => [n, n])],
    ticket.assigned_to || "", "Given to");
  if (ticket.assigned_to && !teamNames.includes(ticket.assigned_to)) {
    assigned.append(el("option", { value: ticket.assigned_to }, ticket.assigned_to));
    assigned.value = ticket.assigned_to;
  }
  assigned.addEventListener("change", () => change({ assigned_to: assigned.value }, null));
  const note = el("input", { maxlength: "500", placeholder: "Add a note: who you called, what they said",
    "aria-label": "Add a note" });
  const addNote = el("button", { type: "button", class: "secondary" }, "Add note");
  addNote.addEventListener("click", () => attempt(addNote, errorId, async () => {
    const reply = await adminApi(`/tickets/${ticket.id}/notes`,
      { method: "POST", body: { text: note.value } });
    tickets = reply.tickets;
    drawTickets();
  }));
  const actions = [];
  let resolution = null;
  if (ticket.status === "closed") {
    const reopen = el("button", { type: "button", class: "secondary" }, "Reopen");
    reopen.addEventListener("click", () => change({ status: "working" }, reopen));
    actions.push(reopen);
  } else {
    if (ticket.status === "open") {
      const start = el("button", { type: "button", class: "secondary" }, "Mark as being handled");
      start.addEventListener("click", () => change({ status: "working" }, start));
      actions.push(start);
    }
    resolution = el("input", { maxlength: "500", placeholder: "What was decided (needed to close)",
      "aria-label": "What was decided" });
    const close = el("button", { type: "button", class: "primary" }, "Close");
    close.addEventListener("click", () => change({ status: "closed", resolution: resolution.value }, close));
    actions.push(close);
  }
  const booking = ticket.booking_id ? el("button", { type: "button", class: "link" }, ticket.booking_id) : null;
  booking?.addEventListener("click", () => openBookings("", ticket.booking_id));
  const status = { open: "pending", working: "confirmed", closed: "completed" }[ticket.status];
  return el("article", { class: "booking ticket", "data-id": ticket.id },
    el("h3", {}, el("span", { class: "long" }, ticket.subject),
      el("span", { class: `status ${status}` }, STATUS_WORDS[ticket.status])),
    el("p", { class: "small" }, TICKET_KINDS[ticket.kind]
      + (ticket.issue ? `: ${ISSUE_WORDS[ticket.issue].toLowerCase()}` : "")
      + `. ${ticket.source === "website" ? "Sent from the contact page" : "Noted"} ${
        niceDate(indiaDay(ticket.created_at))}.`),
    el("p", {}, `${ticket.name} (${ticket.from}), `, phoneLink(ticket.phone)),
    ...(ticket.email ? [el("p", { class: "email" }, el("a", {
      href: `mailto:${encodeURIComponent(ticket.email).replace("%40", "@")}` }, ticket.email))] : []),
    ...(ticket.vendor_name ? [el("p", {}, `Vendor: ${ticket.vendor_name}`)] : []),
    ...(booking ? [el("p", { class: "small" }, "Booking ", booking)] : []),
    ...(ticket.details ? [el("p", {}, ticket.details)] : []),
    ...(ticket.notes.length ? [el("ul", { class: "notes" }, ...ticket.notes.map((n) => el("li", {},
      `${n.text} (${n.by}, ${niceDate(indiaDay(n.at))})`)))] : []),
    ...(ticket.resolution ? [el("p", {}, el("strong", {}, "Decided: "), ticket.resolution)] : []),
    el("label", { class: "small" }, "Given to", assigned),
    note, el("div", { class: "actions" }, addNote),
    ...(resolution ? [resolution] : []),
    el("div", { class: "actions" }, ...actions));
}

function drawTickets() {
  for (const [desk, { kinds, badge }] of Object.entries(DESKS)) {
    const mine = tickets.filter((t) => kinds.includes(t.kind));
    const waiting = mine.filter((t) => t.status !== "closed").length;
    $(badge).textContent = String(waiting);
    $(badge).hidden = !waiting;
    const box = $(`${desk}-box`);
    if (!box.firstChild) {
      const errorId = `err-${desk}`;
      const chips = el("div", { class: "chips ticket-filter", role: "group", "aria-label": "Show" },
        ...[["", "Not closed"], ["closed", "Closed"], ["all", "All"]].map(([key, words]) => {
          const chip = el("button", { type: "button", "data-filter": key,
            "aria-pressed": String(ticketFilter[desk] === key) }, words);
          chip.addEventListener("click", () => {
            ticketFilter[desk] = key;
            for (const other of chips.children) {
              other.setAttribute("aria-pressed", String(other === chip));
            }
            drawTickets();
          });
          return chip;
        }));
      const error = el("p", { class: "error", role: "alert", id: errorId });
      error.hidden = true;
      box.append(
        el("div", { class: "panel" }, el("h2", {}, desk === "disputes" ? "Note a dispute" : "Note a ticket"),
          el("div", { class: "ticket-form" })),
        el("div", { class: "panel" }, el("h2", {}, desk === "disputes" ? "Disputes" : "Tickets"),
          chips, error, el("div", { class: "booking-grid ticket-list" })));
    }
    // The form needs today's vendors and team: build it again when they change.
    const formBox = box.querySelector(".ticket-form");
    const shape = JSON.stringify([allVendors.map((v) => v.id), teamNames]);
    if (formBox.dataset.shape !== shape) {
      formBox.dataset.shape = shape;
      formBox.replaceChildren(ticketForm(desk));
    }
    const filter = ticketFilter[desk];
    const shown = mine.filter((t) => filter === "all" || (filter === "closed"
      ? t.status === "closed" : t.status !== "closed"));
    box.querySelector(".ticket-list").replaceChildren(...(shown.length
      ? shown.map((t) => ticketCard(t, `err-${desk}`))
      : [el("p", { class: "hint" }, filter === "closed" ? "None closed yet." : "Nothing here.")]));
  }
}

/* ---------- pricing, codes and featured vendors ---------- */

async function loadPromos() {
  await attempt(null, "err-code", async () => {
    promos = await adminApi("/promos");
    drawPromos();
  });
}

function drawPromos() {
  if (!promos) return;
  const rule = promos.bundle_rule;
  if (document.activeElement?.closest("#bundle-form") == null) {
    $("bundle-count").value = rule ? rule.min_services : "";
    $("bundle-percent").value = rule ? rule.percent : "";
  }
  if (document.activeElement !== $("fee-usual")) $("fee-usual").value = promos.featured_fee || "";
  if (document.activeElement?.closest("#refund-form") == null) {
    for (let i = 0; i < REFUND_ROWS; i += 1) {
      const tier = (promos.refund_rule || [])[i];
      $(`refund-days-${i}`).value = tier ? tier.days : "";
      $(`refund-percent-${i}`).value = tier ? tier.percent : "";
    }
  }
  $("refund-words").textContent = promos.refund_words || "";
  if (!$("feature-fee").value) $("feature-fee").value = promos.featured_fee || "";
  $("vendor-rates").replaceChildren((() => {
    const own = allVendors.filter((v) => v.commission_percent !== undefined);
    return own.length ? table(["Vendor", "Service", "Their rate"], own.map((v) =>
      [v.name, capital(v.category), `${v.commission_percent}%`]))
      : el("p", { class: "hint" }, "Every vendor has the usual rate.");
  })());
  $("code-list").replaceChildren(promos.codes.length ? table(
    ["Code", "Takes off", "Used", "Rules", "", ""],
    promos.codes.map((c) => {
      const toggle = el("button", { type: "button", class: "link" }, c.active ? "Turn off" : "Turn on");
      toggle.addEventListener("click", () => attempt(toggle, "err-code", async () => {
        promos = await adminApi(`/promos/${encodeURIComponent(c.code)}`,
          { method: "PATCH", body: { active: !c.active } });
        drawPromos();
      }));
      const rules = [
        c.until ? `until ${niceDate(c.until)}` : "",
        c.max_uses ? `${c.max_uses} uses` : "",
        c.min_total ? `bundles from ${rupees.format(c.min_total)}` : "",
        c.package_key ? `shown on ${c.package_key}` : "",
        c.note || "",
      ].filter(Boolean).join(", ") || "None";
      return [el("strong", {}, c.code),
        c.kind === "percent" ? `${c.value}%` : rupees.format(c.value),
        String(c.used), rules, c.active ? "On" : "Off", toggle];
    })) : el("p", { class: "hint" }, "No codes yet."));
  const now = allVendors.filter((v) => v.featured_until && v.featured_until >= today());
  $("featured-now").replaceChildren(...(now.length ? now.map((v) => {
    const stop = el("button", { type: "button", class: "link" }, "Stop featuring");
    stop.addEventListener("click", () => attempt(stop, "err-feature", async () => {
      promos = await adminApi(`/vendors/${v.id}/featured`, { method: "DELETE" });
      await load();
      drawPromos();
    }));
    return el("li", {}, el("span", { class: "what" }, v.name),
      el("span", { class: "when" }, `until ${niceDate(v.featured_until)}`), stop);
  }) : [el("li", { class: "hint" }, "Nobody is featured now.")]));
  $("featured-fees").replaceChildren(promos.featured.length ? table(
    ["Vendor", "From", "Until", "Fee"],
    promos.featured.map((f) => [f.vendor_name, niceDate(f.from), niceDate(f.until),
      el("span", { class: "amount" }, rupees.format(f.fee))]))
    : el("p", { class: "hint" }, "No fees yet."));
  fillFilter($("feature-vendor"), "Choose a vendor", allVendors.filter((v) => !v.hidden).map((v) => v.id),
    (id) => allVendors.find((v) => v.id === id).name);
  if (siteContent) {
    fillFilter($("code-package"), "No package", siteContent.packages.map((p) => p.key).filter(Boolean),
      (key) => siteContent.packages.find((p) => p.key === key).name);
  }
}

function savePricing(body, button, errorId, doneId, done) {
  say(doneId, "");
  attempt(button, errorId, async () => {
    promos = await adminApi("/pricing", { method: "PATCH", body });
    drawPromos();
    say(doneId, done);
  });
}

const wholeOrNothing = (id) => ($(id).value === "" ? undefined : Number($(id).value));
const REFUND_ROWS = 4;

// The lines of the refund rule that were filled in.
function refundTiers() {
  const tiers = [];
  for (let i = 0; i < REFUND_ROWS; i += 1) {
    const days = wholeOrNothing(`refund-days-${i}`);
    const percent = wholeOrNothing(`refund-percent-${i}`);
    if (days !== undefined || percent !== undefined) tiers.push({ days, percent });
  }
  return tiers;
}

/* ---------- articles ---------- */

async function loadArticles() {
  await attempt(null, "err-articles", async () => {
    ({ articles } = await adminApi("/articles"));
    drawArticles();
  });
}

function drawArticleForm() {
  const kind = $("article-kind").value;
  $("article-vendor-box").hidden = kind !== "spotlight";
  $("article-title-label").textContent = kind === "faq" ? "Question" : "Title";
  $("article-body-label").textContent = kind === "faq"
    ? "Answer (leave an empty line between paragraphs)"
    : "Text (leave an empty line between paragraphs)";
  fillFilter($("article-vendor"), "Choose the vendor", allVendors.map((v) => v.id),
    (id) => allVendors.find((v) => v.id === id).name);
}

function drawArticles() {
  drawArticleForm();
  $("article-list").replaceChildren(...(articles.length ? articles.map((a) => {
    const edit = el("button", { type: "button", class: "secondary" }, "Change");
    edit.addEventListener("click", () => {
      editingArticle = a.id;
      $("article-kind").value = a.kind;
      drawArticleForm();
      $("article-vendor").value = a.vendor_id || "";
      $("article-title").value = a.title;
      $("article-body").value = a.body.join("\n\n");
      $("article-published").checked = a.published;
      $("article-head").textContent = "Change it";
      $("article-new").hidden = false;
      say("article-done", "");
      $("article-title").focus();
    });
    const remove = el("button", { type: "button", class: "link" }, "Delete");
    remove.addEventListener("click", () => {
      if (!window.confirm(`Delete "${a.title}"?`)) return;
      attempt(remove, "err-articles", async () => {
        ({ articles } = await adminApi(`/articles/${a.id}`, { method: "DELETE" }));
        if (editingArticle === a.id) newArticle();
        drawArticles();
      });
    });
    return el("article", { class: "booking" },
      el("h3", {}, el("span", { class: "long" }, a.title),
        el("span", { class: `status ${a.published ? "confirmed" : "pending"}` },
          a.published ? "shown" : "draft")),
      el("p", { class: "small" }, `${ARTICLE_KINDS[a.kind]}`
        + (a.vendor_name ? ` about ${a.vendor_name}` : "") + `. Changed ${niceDate(a.updated)}.`),
      el("div", { class: "article-body" }, ...a.body.slice(0, 2).map((p) => el("p", {}, p))),
      el("div", { class: "actions" }, edit, remove));
  }) : [el("p", { class: "hint" }, "Nothing written yet.")]));
}

function newArticle() {
  editingArticle = "";
  $("article-form").reset();
  $("article-head").textContent = "Write something";
  $("article-new").hidden = true;
  drawArticleForm();
}

function saveArticle(event) {
  event.preventDefault();
  say("article-done", "");
  attempt(event.submitter, "err-article", async () => {
    const body = {
      kind: $("article-kind").value, title: $("article-title").value,
      body: $("article-body").value, published: $("article-published").checked,
      vendor_id: $("article-vendor").value,
    };
    ({ articles } = editingArticle
      ? await adminApi(`/articles/${editingArticle}`, { method: "PUT", body })
      : await adminApi("/articles", { method: "POST", body }));
    const shown = body.published;
    newArticle();
    drawArticles();
    say("article-done", shown ? "Saved. Families can read it now." : "Saved as a draft.");
  });
}

/* ---------- availability ---------- */

function drawAvailabilityChoices() {
  const ids = allVendors.map((v) => v.id);
  fillFilter($("avail-vendor"), "Choose a vendor", ids, (id) => {
    const v = allVendors.find((x) => x.id === id);
    return `${v.name} (${capital(v.category)})`;
  });
  if (!$("view-availability").hidden) loadAvailability();
}

const monthOf = (day) => day.slice(0, 7);
function shiftMonth(month, by) {
  const [year, number] = month.split("-").map(Number);
  const date = new Date(Date.UTC(year, number - 1 + by, 1));
  return date.toISOString().slice(0, 7);
}

async function loadAvailability() {
  if (!availMonth) availMonth = monthOf(today());
  $("avail-month").textContent = monthName(availMonth);
  $("avail-prev").disabled = availMonth <= monthOf(today());
  const id = $("avail-vendor").value;
  if (!id) {
    $("avail-calendar").replaceChildren(el("p", { class: "hint blank-note" },
      "Choose a vendor to see their month."));
    return;
  }
  const request = ++availRequest;
  await attempt(null, "err-avail", async () => {
    const { blocked_dates: blocked } = await adminApi(`/vendors/${id}/blackouts`);
    if (request === availRequest) drawCalendar(id, new Set(blocked));
  });
}

function drawCalendar(id, blocked) {
  const booked = new Map();
  for (const booking of records?.bookings || []) {
    if (!["pending", "confirmed"].includes(booking.status)) continue;
    for (const item of booking.items) {
      if (item.vendor_id === id) booked.set(item.service_date, booking);
    }
  }
  const [year, month] = availMonth.split("-").map(Number);
  const days = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const first = (new Date(Date.UTC(year, month - 1, 1)).getUTCDay() + 6) % 7; // Monday first
  const cells = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    .map((d) => el("span", { class: "dow", "aria-hidden": "true" }, d));
  for (let i = 0; i < first; i += 1) cells.push(el("span", { class: "blank" }));
  for (let d = 1; d <= days; d += 1) {
    const day = `${availMonth}-${String(d).padStart(2, "0")}`;
    const taken = booked.get(day);
    const shut = blocked.has(day);
    const past = day < today();
    const words = taken ? `Booked: ${familyName(taken)}` : shut ? "Blocked" : "Free";
    const button = el("button", { type: "button", class: taken ? "booked" : shut ? "blocked" : "",
      "aria-label": `${niceDate(day)}: ${words}`, title: words },
    String(d), el("small", {}, taken ? "Booked" : shut ? "Blocked" : ""));
    button.disabled = past || Boolean(taken);
    button.addEventListener("click", () => attempt(button, "err-avail", async () => {
      const data = shut
        ? await adminApi(`/vendors/${id}/blackouts/${day}`, { method: "DELETE" })
        : await adminApi(`/vendors/${id}/blackouts`, { method: "POST", body: { dates: [day] } });
      if ($("avail-vendor").value === id) drawCalendar(id, new Set(data.blocked_dates));
      if ($("vendor").value === id) loadBlocked();
    }));
    cells.push(button);
  }
  $("avail-calendar").replaceChildren(...cells);
}

/* ---------- moving around, and signing out ---------- */

function routeDesk() {
  const view = currentView();
  for (const id of ["err-bundle", "err-refund", "err-fee", "err-code", "err-feature", "err-article",
    "err-articles", "err-avail"]) {
    showError(id, "");
  }
  for (const id of ["bundle-done", "refund-done", "fee-done", "code-done", "feature-done", "article-done"]) {
    say(id, "");
  }
  if (view === "pricing" || view === "promotions") loadPromos();
  if (view === "content") loadArticles();
  if (view === "availability") loadAvailability();
  $("feature-until").min = today();
  $("code-until").min = today();
}

function forgetDesk() {
  tickets = [];
  teamNames = [];
  promos = null;
  articles = [];
  editingArticle = "";
  availMonth = "";
  availRequest += 1;
  for (const id of ["disputes-box", "support-box", "code-list", "featured-now", "featured-fees",
    "vendor-rates", "article-list", "avail-calendar", "vendor-docs"]) {
    $(id).replaceChildren();
  }
  for (const form of ["bundle-form", "refund-form", "fee-form", "code-form", "feature-form", "article-form"]) {
    $(form).reset();
  }
  for (const badge of ["badge-disputes", "badge-support"]) $(badge).hidden = true;
  $("vendor-docs").dataset.shows = "";
}

$("bundle-form").addEventListener("submit", (event) => {
  event.preventDefault();
  savePricing({ bundle_rule: { min_services: wholeOrNothing("bundle-count"),
    percent: wholeOrNothing("bundle-percent") } }, event.submitter, "err-bundle", "bundle-done",
  "Saved. New bookings get this discount.");
});
$("bundle-off").addEventListener("click", () => savePricing({ bundle_rule: null },
  $("bundle-off"), "err-bundle", "bundle-done", "Bundles no longer get a discount."));
$("refund-form").addEventListener("submit", (event) => {
  event.preventDefault();
  savePricing({ refund_rule: refundTiers() }, event.submitter, "err-refund", "refund-done",
    "Saved. Families see the new rule; bookings already cancelled keep theirs.");
});
$("refund-usual").addEventListener("click", () => savePricing({ refund_rule: null },
  $("refund-usual"), "err-refund", "refund-done", "Back to the usual rule."));
$("fee-form").addEventListener("submit", (event) => {
  event.preventDefault();
  savePricing({ featured_fee: wholeOrNothing("fee-usual") ?? 0 }, event.submitter, "err-fee",
    "fee-done", "Saved.");
});
$("code-form").addEventListener("submit", (event) => {
  event.preventDefault();
  say("code-done", "");
  attempt(event.submitter, "err-code", async () => {
    promos = await adminApi("/promos", {
      method: "POST",
      body: {
        code: $("code-name").value, kind: $("code-kind").value, value: wholeOrNothing("code-value"),
        until: $("code-until").value, max_uses: wholeOrNothing("code-uses"),
        min_total: wholeOrNothing("code-min"), package_key: $("code-package").value,
        note: $("code-note").value,
      },
    });
    const made = $("code-name").value.trim().toUpperCase();
    $("code-form").reset();
    drawPromos();
    say("code-done", `Made ${made}. Families can use it now.`);
  });
});
$("feature-form").addEventListener("submit", (event) => {
  event.preventDefault();
  say("feature-done", "");
  const id = $("feature-vendor").value;
  if (!id) {
    showError("err-feature", "Choose a vendor first.");
    return;
  }
  attempt(event.submitter, "err-feature", async () => {
    promos = await adminApi(`/vendors/${id}/featured`, {
      method: "POST",
      body: { until: $("feature-until").value, fee: wholeOrNothing("feature-fee") ?? 0 },
    });
    const name = allVendors.find((v) => v.id === id)?.name;
    $("feature-form").reset();
    await load();
    drawPromos();
    say("feature-done", `${name} is featured now.`);
  });
});
$("article-form").addEventListener("submit", saveArticle);
$("article-kind").addEventListener("change", drawArticleForm);
$("article-new").addEventListener("click", newArticle);
$("avail-vendor").addEventListener("change", loadAvailability);
$("avail-prev").addEventListener("click", () => {
  availMonth = shiftMonth(availMonth, -1);
  loadAvailability();
});
$("avail-next").addEventListener("click", () => {
  availMonth = shiftMonth(availMonth, 1);
  loadAvailability();
});
