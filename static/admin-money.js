/* Admin: money received from families, and invoices.
   Loaded before admin.js, whose helpers are used once the page runs.
   Text from the server is only ever set as text, never as HTML. */
"use strict";

const METHOD_NAMES = {
  upi: "UPI", cash: "Cash", bank: "Bank transfer", card: "Card", cheque: "Cheque",
};
const PAGE_TITLE = document.title;

let moneyFilter = "due"; // which bookings the Payments list shows
let moneyFor = ""; // the booking the entry form was filled in for
let invoiceRequest = 0; // newest invoice asked for
let invoiceShown = null; // the invoice on screen

const entryWord = (entry) => (entry.kind === "refund" ? "Refunded" : "Received");

// One line saying where a booking's money stands.
function moneyLine(booking) {
  if (booking.status === "cancelled") {
    return booking.paid ? `${rupees.format(booking.paid)} still held` : "No money held";
  }
  if (!booking.paid) return "Nothing received yet";
  if (!booking.balance) return `Paid in full, ${rupees.format(booking.paid)}`;
  return `Received ${rupees.format(booking.paid)}, balance ${rupees.format(booking.balance)}`;
}

// The package and extras chosen with one vendor of a booking.
const extraLines = (item) => [
  ...(item.package ? [el("span", { class: "extra" }, `${item.package.name} package`)] : []),
  ...(item.options || []).map((extra) => el("span", { class: "extra" },
    `+ ${extra.name}, ${extra.price ? rupees.format(extra.price) : "free"}`)),
];

// What a vendor said to a request from their own page.
function answerLine(item, status) {
  if (item.answer === "accepted") {
    return [el("span", { class: "answer accepted" }, "Vendor accepted")];
  }
  if (item.answer === "declined") {
    return [el("span", { class: "answer declined" },
      `Vendor declined${item.answer_note ? `: ${item.answer_note}` : ""}`)];
  }
  return status === "pending" ? [el("span", { class: "answer" }, "Vendor has not answered")] : [];
}

// The buttons a booking's card has for its money and invoice.
function moneyLinks(booking) {
  const link = (label, view) => {
    const button = el("button", { type: "button", class: "secondary" }, label);
    button.addEventListener("click", () => go(`${view}/${booking.id}`));
    return button;
  };
  return [
    link("Payments", "payments"),
    ...(booking.status === "cancelled" ? [] : [link("Invoice", "invoice")]),
  ];
}

const tile = (label, amount) => el("div", {},
  el("dt", {}, label), el("dd", {}, rupees.format(amount)));

/* ---------- the list of bookings and their money ---------- */

const MONEY_FILTERS = {
  due: (b) => b.balance > 0 && (earns(b) || b.paid > 0),
  overdue: (b) => b.overdue > 0,
  paid: (b) => b.paid > 0,
  "": (b) => b.status !== "cancelled" || b.payments.length > 0,
};

function setMoneyFilter(name) {
  moneyFilter = name;
  for (const chip of $("money-filter").children) {
    chip.setAttribute("aria-pressed", String(chip.dataset.money === name));
  }
}

function openPayments(filter) {
  setMoneyFilter(filter);
  go("payments");
}

function drawPayments() {
  const id = currentView() === "payments" ? aboutBooking() : "";
  $("money-all").hidden = Boolean(id);
  $("money-one").hidden = !id;
  if (id) {
    drawMoneyOne(records.bookings.find((b) => b.id === id));
    return;
  }
  const { bookings } = records;
  $("money-totals").replaceChildren(
    tile("Received from families", sum(bookings, "paid")),
    tile("Sent to vendors", sum(bookings, "paid_out")),
    tile("Left with you", sum(bookings, "held")),
    tile("Still to collect on confirmed bookings", sum(bookings.filter(earns), "balance")),
    tile("Held on cancelled bookings",
      sum(bookings.filter((b) => b.status === "cancelled"), "paid")),
  );
  const shown = bookings.filter(MONEY_FILTERS[moneyFilter])
    .sort((a, b) => a.event_date.localeCompare(b.event_date));
  if (!shown.length) {
    $("money-list").replaceChildren(el("p", { class: "hint" }, "No bookings to show."));
    return;
  }
  $("money-list").replaceChildren(table(
    ["Customer", "Wedding", "Total", "Received", "Balance", "Status"],
    shown.map((booking) => {
      const open = el("button", {
        type: "button",
        class: "link long",
        "aria-label": `Open the payments of ${familyName(booking)}`,
      }, familyName(booking));
      open.addEventListener("click", () => go(`payments/${booking.id}`));
      return [
        open,
        niceDate(booking.event_date),
        el("span", { class: "amount" }, rupees.format(booking.total)),
        el("span", { class: "amount" }, rupees.format(booking.paid)),
        el("span", { class: "amount" }, rupees.format(booking.balance)),
        el("span", { class: `status ${booking.status}` }, booking.status),
      ];
    })));
}

/* ---------- one booking's money ---------- */

function drawMoneyOne(booking) {
  $("pay").closest(".money-layout").hidden = !booking;
  drawShare(booking);
  if (!booking) {
    $("money-title").textContent = "Booking not found";
    $("money-about").textContent = "";
    $("money-figures").replaceChildren();
    $("money-links").replaceChildren();
    return;
  }
  $("money-title").textContent = familyName(booking);
  $("money-about").textContent = `${capital(booking.status)} booking. Wedding in ${booking.city} `
    + `on ${niceDate(booking.event_date)}. Booking ID ${booking.id}.`;
  $("money-figures").replaceChildren(
    tile(booking.payable > booking.total ? "Total with GST" : "Total", booking.payable),
    tile("Received", booking.paid),
    tile("Balance due", booking.balance),
  );

  const inList = el("button", { type: "button", class: "secondary" }, "See the booking");
  inList.addEventListener("click", () => openBookings("", booking.id));
  const plan = el("button", { type: "button", class: "secondary" }, "Payment plan");
  plan.addEventListener("click", () => go(`manage/${booking.id}`));
  const links = [inList, ...(booking.status === "cancelled" ? [] : [plan])];
  if (booking.status !== "cancelled") {
    const bill = el("button", { type: "button", class: "primary" }, "View invoice");
    bill.addEventListener("click", () => go(`invoice/${booking.id}`));
    links.unshift(bill);
  }
  $("money-links").replaceChildren(...links);

  // A cancelled booking can only have money given back.
  const cancelled = booking.status === "cancelled";
  $("pay-kind").options[0].disabled = cancelled;
  if (cancelled) $("pay-kind").value = "refund";
  $("pay-date").max = today();

  if (!booking.payments.length) {
    $("money-entries").replaceChildren(el("p", { class: "hint" }, "Nothing recorded yet."));
    return;
  }
  $("money-entries").replaceChildren(table(
    ["Date", "Entry", "How", "Reference", "Amount", ""],
    booking.payments.map((entry) => {
      const cell = (text) => el("span", { class: entry.voided ? "struck" : "" }, text);
      let action = el("span", { class: "hint small" }, "Struck out");
      if (!entry.voided) {
        action = el("button", {
          type: "button",
          class: "link",
          "aria-label": `Strike out ${rupees.format(entry.amount)} of ${niceDate(entry.date)}`,
        }, "Strike out");
        action.addEventListener("click", () => strike(booking, entry, action));
      }
      return [
        cell(niceDate(entry.date)),
        cell(entryWord(entry)),
        cell(METHOD_NAMES[entry.method]),
        cell(entry.reference || "-"),
        cell(rupees.format(entry.amount)),
        action,
      ];
    })));
}

async function strike(booking, entry, button) {
  if (!window.confirm(`Strike out the ${rupees.format(entry.amount)} entry? `
    + "Use this for a mistake. It stays on record but no longer counts.")) {
    return;
  }
  showError("err-strike", "");
  $("pay-done").hidden = true;
  button.disabled = true;
  try {
    await adminApi(
      `/bookings/${encodeURIComponent(booking.id)}/payments/${entry.id}/void`, { method: "POST" });
    await load();
  } catch (error) {
    showError("err-strike", message(error.message));
    button.disabled = false;
  }
}

async function savePayment(event) {
  event.preventDefault();
  showError("err-pay", "");
  showError("err-strike", "");
  $("pay-done").hidden = true;
  const kind = $("pay-kind").value;
  const amount = $("pay-amount").value === "" ? null : Number($("pay-amount").value);
  const button = event.submitter;
  button.disabled = true; // a second click must not record it twice
  try {
    await adminApi(`/bookings/${encodeURIComponent(moneyFor)}/payments`, {
      method: "POST",
      body: {
        kind,
        amount,
        method: $("pay-method").value,
        date: $("pay-date").value,
        reference: $("pay-reference").value,
      },
    });
    $("pay-amount").value = "";
    $("pay-reference").value = "";
    await load();
    $("pay-done").textContent =
      `Saved: ${rupees.format(amount)} ${kind === "refund" ? "refunded" : "received"}.`;
    $("pay-done").hidden = false;
  } catch (error) {
    showError("err-pay", message(error.message));
  } finally {
    button.disabled = false;
  }
}

/* ---------- the invoice ---------- */

function clearInvoice() {
  invoiceRequest += 1;
  invoiceShown = null;
  document.title = PAGE_TITLE;
  $("invoice-sheet").replaceChildren();
  $("gst-box").hidden = true;
  $("invoice-print").hidden = true;
  $("invoice-email").hidden = true;
  $("invoice-sent").hidden = true;
  showError("err-invoice", "");
}

async function loadInvoice(id) {
  clearInvoice();
  const request = invoiceRequest;
  $("invoice-money").setAttribute("href", `#payments/${id}`);
  try {
    const [reply, config] = await Promise.all([
      adminApi(`/bookings/${encodeURIComponent(id)}/invoice`, { method: "POST" }),
      adminApi("/settings"),
    ]);
    if (request !== invoiceRequest) return;
    drawInvoice(reply);
    drawGstBox(reply.booking, config.invoice);
  } catch (error) {
    if (request === invoiceRequest && error.status !== 401) {
      showError("err-invoice", message(error.message));
    }
  }
}

function drawInvoice(reply) {
  const { booking, business } = reply;
  invoiceShown = reply;
  const money = (amount) => rupees.format(amount);
  const row = (label, amount, kind = "") => el("tr", kind ? { class: kind } : {},
    el("td", {}, label), el("td", {}, amount));

  const discount = booking.discount
    ? [row("Discount", `- ${money(booking.discount)}`)] : [];
  const plan = booking.balance && booking.schedule ? booking.schedule.map((part) => row(
    `${part.label}, by ${niceDate(part.due_date)}${part.due ? "" : " (paid)"}`,
    money(part.amount), "extra")) : [];
  const lines = booking.items.flatMap((item) => {
    const extras = item.options || [];
    const own = item.price - sum(extras, "price"); // the vendor's own price
    return [
      row(el("div", {},
        el("strong", {}, item.vendor_name),
        el("span", {}, `${reply.services[item.category] || capital(item.category)}`
          + (item.package ? `, ${item.package.name} package` : "")
          + `, ${niceDate(item.service_date)}`)), money(own)),
      ...extras.map((extra) => row(`+ ${extra.name}`, money(extra.price), "extra")),
    ];
  });
  const entries = booking.payments.filter((entry) => !entry.voided);
  const { gst } = booking;
  const taxes = gst ? [
    ...(gst.mode === "included" ? [row("Of which taxable value", money(gst.taxable), "extra")] : []),
    ...gst.parts.map((part) => row(
      gst.mode === "included" ? `${part.name} (included)` : part.name,
      money(part.amount), "extra")),
    ...(gst.mode === "extra" ? [row("Total with GST", money(booking.payable), "grand")] : []),
  ] : [];
  const settled = entries.length ? [
    ...entries.map((entry) => row(
      `${entryWord(entry)} ${niceDate(entry.date)}, ${METHOD_NAMES[entry.method]}`,
      `${entry.kind === "refund" ? "+ " : ""}${money(entry.amount)}`)),
    row("Balance due", money(booking.balance), "grand"),
  ] : [];

  const billed = booking.erased ? [el("p", {}, "Family details erased")] : [
    el("p", {}, el("strong", {}, booking.customer_name)),
    el("p", {}, booking.customer_phone),
    ...(booking.customer_email ? [el("p", {}, booking.customer_email)] : []),
  ];

  $("invoice-sheet").replaceChildren(
    el("header", {},
      el("div", {},
        business.name === "Vihara"
          ? el("img", { src: "/static/art/logo-paper.svg", alt: "Vihara", width: "163", height: "40" })
          : el("strong", { class: "seller" }, business.name),
        ...(gst ? [el("p", {}, el("strong", {}, gst.legal_name)), el("p", {}, gst.address),
          el("p", {}, `GSTIN ${gst.gstin}${gst.sac ? `, SAC ${gst.sac}` : ""}`)] : []),
        ...(business.contact ? [el("p", {}, business.contact)] : [])),
      el("div", { class: "invoice-title" },
        el("h1", {}, reply.title),
        ...(booking.invoice_number
          ? [el("p", {}, el("strong", { id: "invoice-number" }, booking.invoice_number))] : []),
        el("p", {}, `Dated ${niceDate(reply.dated)}`))),
    el("div", { class: "invoice-parties" },
      el("div", {}, el("h2", {}, "Billed to"), ...billed),
      el("div", {},
        el("h2", {}, "Wedding"),
        el("p", {}, `${booking.city}, ${niceDate(booking.event_date)}`),
        ...(booking.guests ? [el("p", {}, plural(booking.guests, "guest"))] : []),
        el("p", {}, `Booking ID ${booking.id}`))),
    el("table", {},
      el("tbody", {}, ...lines, ...discount, row("Total", money(booking.total), "grand"),
        ...taxes, ...settled,
        ...(plan.length ? [row("Payment plan", "", "grand"), ...plan] : []))),
    el("p", {}, el("strong", {}, reply.payment_note),
      reply.tax_note ? ` ${reply.tax_note}` : ""),
    ...(reply.cancel_note ? [el("p", { class: "small" }, reply.cancel_note)] : []),
  );

  document.title = `${business.name} ${booking.invoice_number || "pro forma"} ${booking.id}`;
  $("invoice-print").hidden = false;
  $("invoice-email").hidden = !(emailOn && booking.customer_email && !booking.erased);
  // The list of bookings learns the new number without being fetched again.
  if (records) {
    records.bookings = records.bookings.map((b) => (b.id === booking.id ? booking : b));
  }
}

async function emailShownInvoice() {
  const { booking } = invoiceShown;
  const request = invoiceRequest;
  showError("err-invoice", "");
  $("invoice-sent").hidden = true;
  $("invoice-email").disabled = true;
  try {
    await adminApi(`/bookings/${encodeURIComponent(booking.id)}/email`, { method: "POST" });
    if (request !== invoiceRequest) return;
    $("invoice-sent").textContent = `Emailed to ${booking.customer_email}.`;
    $("invoice-sent").hidden = false;
  } catch (error) {
    if (request === invoiceRequest) showError("err-invoice", message(error.message));
  } finally {
    $("invoice-email").disabled = false;
  }
}

/* ---------- moving around, and signing out ---------- */

// Called on every change of page, before it is drawn.
function routeMoney() {
  const view = currentView();
  const id = aboutBooking();
  showError("err-strike", "");
  showError("err-pay", "");
  $("pay-done").hidden = true;
  if (view === "payments" && id !== moneyFor) {
    moneyFor = id;
    $("pay").reset();
    $("pay-date").value = today();
  }
  if (view === "invoice") loadInvoice(id);
  else clearInvoice();
}

// Leave no customer details behind on screen.
function forgetMoney() {
  moneyFor = "";
  setMoneyFilter("due");
  $("pay").reset();
  for (const id of ["money-totals", "money-list", "money-entries", "money-figures",
    "money-links", "money-title", "money-about"]) {
    $(id).replaceChildren();
  }
  $("pay-done").hidden = true;
  showError("err-pay", "");
  showError("err-strike", "");
  clearInvoice();
}

for (const chip of $("money-filter").children) {
  chip.addEventListener("click", () => {
    setMoneyFilter(chip.dataset.money);
    if (records) drawPayments();
    load();
  });
}
$("pay").addEventListener("submit", savePayment);
$("invoice-print").addEventListener("click", () => window.print());
$("invoice-email").addEventListener("click", emailShownInvoice);
