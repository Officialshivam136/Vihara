"use strict";

/* Quotes sent to families, the printable day sheet for a wedding, and the
   enquiries, help desk tickets and quotes found by the search box. */

let quoteData = null; // [quote] as last read
let quoteRequest = 0;

const QUOTE_WORDS = { open: "Open", accepting: "Being accepted", accepted: "Accepted",
  withdrawn: "Withdrawn", expired: "Expired" };
const QUOTE_STATUS = { open: "pending", accepting: "pending", accepted: "completed",
  withdrawn: "cancelled", expired: "cancelled" };

const quoteUrl = (id) => `${location.origin}/quote/${id}`;
const quoteWords = (quote) => `Your wedding quote from Vihara, ${rupees.format(quote.total)}`
  + ` for ${niceDate(quote.event_date)}. See it and book here:`;

/* ---------- quotes ---------- */

async function saveQuote(body) {
  const days = Number($("new-quote-days").value) || 14;
  const reply = await adminApi("/quotes", {
    method: "POST",
    body: { ...body, valid_days: days, note: $("new-quote-note").value,
      ...(fromEnquiry ? { enquiry_id: fromEnquiry } : {}) },
  });
  fromEnquiry = "";
  quoteData = reply.quotes;
  const { quote } = reply;
  resetNewBooking();
  $("new-quote-note").value = "";
  $("quote-made-box").hidden = false;
  $("quote-made-about").textContent = `${quote.name}: ${rupees.format(quote.total)} for ${
    plural(quote.lines.length, "vendor")}, good until ${niceDate(quote.valid_until)}.`;
  showLink("quote-made", quoteUrl(quote.id), quote.phone, quoteWords(quote));
  // The line under the link speaks of review links: this one can be copied again later.
  $("quote-made").lastChild.textContent = "The link is also kept under Enquiries, in Quotes sent.";
  $("quote-made-box").scrollIntoView({ block: "center" });
  enquiryData = null;
}

async function loadQuotes() {
  const request = ++quoteRequest;
  try {
    const { quotes } = await adminApi("/quotes");
    if (request !== quoteRequest) return;
    quoteData = quotes;
    drawQuotes();
  } catch (error) {
    if (request === quoteRequest && error.status !== 401) showError("err-quotes", message(error.message));
  }
}

function drawQuotes() {
  if (!quoteData) return;
  $("quote-list").replaceChildren(quoteData.length ? table(
    ["Family", "Wedding", "Total", "Status", "Good until", "Made by", ""],
    quoteData.slice(0, 50).map((quote) => {
      const actions = el("span", { class: "row-actions" });
      if (quote.status === "open") {
        const copy = el("button", { type: "button", class: "link" }, "Copy link");
        copy.addEventListener("click", async () => {
          try {
            await navigator.clipboard.writeText(quoteUrl(quote.id));
            copy.textContent = "Copied";
          } catch {
            window.prompt("Copy this link:", quoteUrl(quote.id));
          }
        });
        actions.append(copy);
        const number = whatsappNumber(quote.phone);
        if (number) {
          actions.append(el("a", {
            href: `https://wa.me/${number}?text=${encodeURIComponent(`${quoteWords(quote)} ${quoteUrl(quote.id)}`)}`,
            target: "_blank", rel: "noopener noreferrer" }, "WhatsApp"));
        }
        const withdraw = el("button", { type: "button", class: "link" }, "Withdraw");
        withdraw.addEventListener("click", () => {
          if (!window.confirm(`Withdraw the quote for ${quote.name}? Its link stops working.`)) return;
          attempt(withdraw, "err-quotes", async () => {
            ({ quotes: quoteData } = await adminApi(`/quotes/${quote.id}`, { method: "DELETE" }));
            drawQuotes();
          });
        });
        actions.append(withdraw);
      }
      if (quote.booking_id) {
        const open = el("button", { type: "button", class: "link" }, "Open the booking");
        open.addEventListener("click", () => openBookings("", quote.booking_id));
        actions.append(open);
      }
      return [el("span", { class: "long clamp", title: quote.name }, quote.name),
        `${quote.city}, ${niceDate(quote.event_date)}`,
        el("span", { class: "amount" }, rupees.format(quote.total)),
        el("span", { class: `status ${QUOTE_STATUS[quote.status]}` }, QUOTE_WORDS[quote.status]),
        niceDate(quote.valid_until), personName(quote.made_by), actions];
    })) : el("p", { class: "hint" },
    "No quotes yet. Open an enquiry, choose Book or quote, and send it as a quote."));
}

/* ---------- the day sheet: one wedding on one page ---------- */

// What to check with each kind of vendor in the days before.
const DAY_CHECKS = {
  venue: ["Hall, rooms and parking booked for the right times", "Power backup and generator fuel"],
  catering: ["Final guest count given", "Menu and tasting done", "Serving staff and counters"],
  photography: ["Shot list and family names shared", "Arrival time for the haldi and the wedding"],
  decoration: ["Theme, colours and flowers agreed", "Set-up and take-down times with the venue"],
  makeup: ["Trial done", "Arrival time and room to get ready"],
  music: ["Song list and sound check time", "Permission for loud music after 10 pm"],
  mehndi: ["Number of guests for mehndi", "Time and place"],
  honeymoon: ["Tickets and hotel confirmed", "ID and visas ready"],
};
const EVERY_WEDDING = ["Every vendor called the day before", "Balance payments ready as agreed",
  "Family's main contact on the day noted"];

function drawDaySheet() {
  const id = aboutBooking();
  const booking = records?.bookings.find((b) => b.id === id);
  if (!booking) {
    $("daysheet").replaceChildren(el("p", { class: "hint" }, records ? "Booking not found." : "Loading…"));
    return;
  }
  const days = [...new Set([booking.haldi_day, booking.event_date,
    ...booking.items.map((i) => i.service_date)].filter(Boolean))].sort();
  const on = (day) => [
    ...(day === booking.haldi_day ? ["Haldi and mehndi"] : []),
    ...(day === booking.event_date ? ["Wedding"] : []),
    ...booking.items.filter((i) => i.service_date === day).map((i) => `${capital(i.category)}: ${i.vendor_name}`),
  ];
  const checks = [...EVERY_WEDDING,
    ...booking.items.flatMap((i) => (DAY_CHECKS[i.category] || []).map((c) => `${capital(i.category)}: ${c}`))];
  const field = (label, value) => el("p", {}, el("strong", {}, `${label}: `), value);

  $("daysheet").replaceChildren(
    el("header", {},
      el("div", {},
        el("h1", {}, `${familyName(booking)}'s wedding`),
        el("p", {}, `${booking.city}, ${niceDate(booking.event_date)}`
          + (booking.guests ? `, ${plural(booking.guests, "guest")}` : ""))),
      el("div", { class: "invoice-title" },
        el("p", {}, `Booking ID ${booking.id}`),
        el("p", {}, `Looked after by ${personName(booking.assigned_to)}`))),
    el("div", { class: "invoice-parties" },
      el("div", {}, el("h2", {}, "Family"),
        field("Name", booking.customer_name),
        field("Phone", booking.customer_phone),
        ...(booking.customer_email ? [field("Email", booking.customer_email)] : [])),
      el("div", {}, el("h2", {}, "Days"),
        ...days.map((day) => field(niceDate(day), on(day).join(", "))))),
    el("h2", {}, "Vendors"),
    table(["Service", "Vendor", "Phone", "Day", "Package and extras"], booking.items.map((item) => [
      capital(item.category), item.vendor_name, item.vendor_phone || "Not shared",
      niceDate(item.service_date),
      [item.package ? `${item.package.name} package` : "",
        ...(item.options || []).map((o) => `+ ${o.name}`)].filter(Boolean).join(", ") || "-",
    ])),
    ...(canMoney() && booking.balance ? [el("p", {}, el("strong", {}, "Still to come from the family: "),
      rupees.format(booking.balance))] : []),
    ...(booking.notes?.length ? [el("h2", {}, "Notes"),
      el("ul", {}, ...booking.notes.map((n) => el("li", {}, `${n.text} (${n.by})`)))] : []),
    el("h2", {}, "Checklist"),
    el("ul", { class: "checklist" }, ...checks.map((c) => el("li", {},
      el("label", {}, el("input", { type: "checkbox" }), ` ${c}`)))),
  );
  document.title = `Day sheet ${booking.id}`;
}

$("daysheet-print").addEventListener("click", () => window.print());

/* ---------- more for the search box ---------- */

// Enquiries, tickets and quotes that match, in the same shape as drawSearch's groups.
function moreSearchGroups(has, phoneHas) {
  const enquiriesFound = (enquiryData?.enquiries || []).filter((e) =>
    has(e.name, e.city || "", e.details || "") || phoneHas(e.phone))
    .map((e) => [e.name, `Enquiry, ${STAGE_WORDS[e.stage].toLowerCase()}${
      e.wedding_date ? `, wedding ${niceDate(e.wedding_date)}` : ""}`, () => go("enquiries")]);
  const ticketsFound = (canMoney() ? tickets : []).filter((t) =>
    has(t.subject, t.name, t.details || "", t.booking_id || "") || phoneHas(t.phone))
    .map((t) => [t.subject, `${t.name}, ${STATUS_WORDS[t.status].toLowerCase()}`,
      () => go(t.kind === "support" ? "support" : "disputes")]);
  const quotesFound = (quoteData || []).filter((q) => has(q.name, q.id) || phoneHas(q.phone))
    .map((q) => [q.name, `Quote, ${rupees.format(q.total)}, ${QUOTE_WORDS[q.status].toLowerCase()}`,
      () => go("enquiries")]);
  return [["Enquiries", enquiriesFound], ["Help desk", ticketsFound], ["Quotes", quotesFound]];
}

// The search box looks in these too: read them once if they are not here yet.
let searchLoading = false;
async function loadForSearch() {
  if (searchLoading || (enquiryData && quoteData)) return;
  searchLoading = true;
  try {
    if (!enquiryData) await loadEnquiries();
    if (!quoteData) await loadQuotes();
  } finally {
    searchLoading = false;
  }
  if (!$("view-search").hidden) drawSearch();
}

/* ---------- routing ---------- */

function routeExtra() {
  const view = currentView();
  if (view !== "newbooking") $("quote-made-box").hidden = true;
  showError("err-quotes", "");
  if (view === "enquiries") loadQuotes();
  if (view === "daysheet" && records) drawDaySheet();
}

function forgetExtra() {
  quoteData = null;
  quoteRequest += 1;
  for (const id of ["quote-list", "quote-made", "daysheet"]) $(id).replaceChildren();
  $("quote-made-box").hidden = true;
}
