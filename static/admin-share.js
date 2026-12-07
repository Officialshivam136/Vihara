/* Admin: passing money on to vendors, vendor receipts and statements, GST on an
   invoice, and the settings page. Loaded before admin.js, like admin-money.js.
   Text from the server is only ever set as text, never as HTML. */
"use strict";

let shareFor = ""; // the booking the sharing form was filled in for
let shareShows = ""; // the vendor money the rows were drawn from
let receiptRequest = 0;
let receiptShown = null; // { booking, entry, vendor }
let savedSettings = null; // as last read from the server
let settingsFilled = false; // do not overwrite what is being typed

const asNumber = (id) => ($(id).value === "" ? null : Number($(id).value));
const itemFor = (booking, vendorId) => booking.items.find((i) => i.vendor_id === vendorId);
// A struck out payment can name a vendor since taken off the booking.
const vendorName = (booking, vendorId) => itemFor(booking, vendorId)?.vendor_name
  || allVendors.find((v) => v.id === vendorId)?.name || "A vendor taken off";

// Where to send their money, if it has been noted.
function payTo(vendorId) {
  const v = allVendors.find((each) => each.id === vendorId);
  if (!v) return "";
  if (v.upi_id) return `UPI ${v.upi_id}`;
  return v.bank_account ? `Account ${v.bank_account}, ${v.bank_ifsc || "no IFSC"}` : "";
}

/* ---------- sharing with vendors ---------- */

function drawShare(booking) {
  $("share-box").hidden = !booking || booking.status === "pending" && !booking.payouts.length;
  if ($("share-box").hidden) return;
  $("share-about").textContent = `Received from the family: ${rupees.format(booking.paid)}. `
    + `Sent to vendors: ${rupees.format(booking.paid_out)}. `
    + (booking.held >= 0 ? `Left with you: ${rupees.format(booking.held)}.`
      : `You have sent ${rupees.format(-booking.held)} more than you hold.`);
  $("share").hidden = booking.status === "pending";
  $("share-date").max = today();

  // Amounts being typed are only replaced when the figures themselves change.
  const shows = JSON.stringify([booking.id, booking.paid, booking.payable, booking.vendor_money]);
  if (shows !== shareShows) {
    shareShows = shows;
    $("share-rows").replaceChildren(table(
      ["Vendor", "Price", "Their share", "Sent", "Still due", "Send now"],
      booking.vendor_money.map((money) => {
        const item = itemFor(booking, money.vendor_id);
        const input = el("input", {
          type: "number", inputmode: "numeric", min: "0", step: "1", class: "share-amount",
          "data-vendor": money.vendor_id, "aria-label": `Send now to ${item.vendor_name}`,
        });
        input.disabled = !money.due;
        return [
          el("span", { class: "long" }, item.vendor_name,
            ...(payTo(money.vendor_id)
              ? [el("small", { class: "pay-to" }, payTo(money.vendor_id))] : [])),
          rupees.format(item.price),
          rupees.format(money.share),
          rupees.format(money.paid),
          rupees.format(money.due),
          input,
        ];
      })));
    // Start from the part of the price the family has paid so far.
    $("share-percent").value = booking.payable
      ? String(Math.min(100, Math.floor((booking.paid * 1000) / booking.payable) / 10)) : "";
  }
  drawPayouts(booking);
}

// Fill each box with what brings that vendor up to the percentage.
function fillShares(booking) {
  showError("err-share", "");
  const percent = asNumber("share-percent");
  if (percent === null || !(percent >= 0 && percent <= 100)) {
    showError("err-share", "Enter a percentage from 0 to 100.");
    return;
  }
  let left = Math.max(booking.held, 0);
  for (const input of document.querySelectorAll(".share-amount")) {
    const money = booking.vendor_money.find((m) => m.vendor_id === input.dataset.vendor);
    const wanted = Math.floor((money.share * percent) / 100) - money.paid;
    const amount = Math.max(0, Math.min(wanted, money.due, left));
    input.value = amount ? String(amount) : "";
    left -= amount;
  }
  if (![...document.querySelectorAll(".share-amount")].some((input) => input.value)) {
    showError("err-share", booking.held > 0
      ? "Everyone already has that much." : "Nothing is left to share out.");
  }
}

async function saveShares(event) {
  event.preventDefault();
  showError("err-share", "");
  $("share-done").hidden = true;
  const splits = [...document.querySelectorAll(".share-amount")]
    .filter((input) => input.value !== "")
    .map((input) => ({ vendor_id: input.dataset.vendor, amount: Number(input.value) }))
    .filter((split) => split.amount !== 0);
  if (!splits.length) {
    showError("err-share", "Enter an amount for at least one vendor.");
    return;
  }
  const all = splits.reduce((total, split) => total + split.amount, 0);
  const button = event.submitter;
  button.disabled = true;
  try {
    await adminApi(`/bookings/${encodeURIComponent(shareFor)}/payouts`, {
      method: "POST",
      body: {
        splits,
        method: $("share-method").value,
        date: $("share-date").value,
        reference: $("share-reference").value,
      },
    });
    $("share-reference").value = "";
    shareShows = "";
    await load();
    $("share-done").textContent = `Saved: ${rupees.format(all)} to `
      + `${plural(splits.length, "vendor")}. Send each one their receipt below.`;
    $("share-done").hidden = false;
  } catch (error) {
    showError("err-share", message(error.message));
  } finally {
    button.disabled = false;
  }
}

function drawPayouts(booking) {
  if (!booking.payouts.length) {
    $("payout-entries").replaceChildren(el("p", { class: "hint" }, "Nothing sent yet."));
    return;
  }
  $("payout-entries").replaceChildren(table(
    ["Date", "Vendor", "How", "Reference", "Amount", ""],
    booking.payouts.map((entry) => {
      const name = vendorName(booking, entry.vendor_id);
      const cell = (text) => el("span", { class: entry.voided ? "struck" : "" }, text);
      const actions = el("span", { class: "row-actions" });
      if (entry.voided) {
        actions.append(el("span", { class: "hint small" }, "Struck out"));
      } else {
        const receipt = el("button", {
          type: "button", class: "link", "aria-label": `Receipt for ${name}`,
        }, "Receipt");
        receipt.addEventListener("click", () => go(`receipt/${booking.id}/${entry.id}`));
        const strikeOut = el("button", {
          type: "button", class: "link", "aria-label": `Strike out the payment to ${name}`,
        }, "Strike out");
        strikeOut.addEventListener("click", () => strikePayout(booking, entry, name, strikeOut));
        actions.append(receipt, strikeOut);
      }
      return [
        cell(niceDate(entry.date)),
        cell(name),
        cell(METHOD_NAMES[entry.method]),
        cell(entry.reference || "-"),
        cell(rupees.format(entry.amount)),
        actions,
      ];
    })));
}

async function strikePayout(booking, entry, name, button) {
  if (!window.confirm(`Strike out the ${rupees.format(entry.amount)} sent to ${name}? `
    + "Use this for a mistake. It stays on record but no longer counts.")) {
    return;
  }
  showError("err-payout", "");
  $("share-done").hidden = true;
  button.disabled = true;
  try {
    await adminApi(`/bookings/${encodeURIComponent(booking.id)}/payouts/${entry.id}/void`,
      { method: "POST" });
    shareShows = "";
    await load();
  } catch (error) {
    showError("err-payout", message(error.message));
    button.disabled = false;
  }
}

/* ---------- the receipt for a vendor ---------- */

function clearReceipt() {
  receiptRequest += 1;
  receiptShown = null;
  $("receipt-sheet").replaceChildren();
  for (const id of ["receipt-print", "receipt-email", "receipt-whatsapp", "receipt-sent"]) {
    $(id).hidden = true;
  }
  $("receipt-whatsapp").removeAttribute("href");
  showError("err-receipt", "");
}

// What a receipt says. Nothing about who the family is.
function receiptRows(booking, entry) {
  const item = itemFor(booking, entry.vendor_id);
  const money = booking.vendor_money.find((m) => m.vendor_id === entry.vendor_id);
  return [
    ["Booking ID", booking.id],
    ["Service", capital(item.category)],
    ["Date of work", `${niceDate(item.service_date)}, ${booking.city}`],
    ["Sent now", rupees.format(entry.amount)],
    ["Sent on", `${niceDate(entry.date)}, ${METHOD_NAMES[entry.method]}`],
    ...(entry.reference ? [["Reference", entry.reference]] : []),
    ["Your price", rupees.format(item.price)],
    ["Our commission", rupees.format(item.price - money.share)],
    ["Your share", rupees.format(money.share)],
    ["Sent so far", rupees.format(money.paid)],
    ["Still to come", rupees.format(money.due)],
  ];
}

// wa.me wants the country code and digits only.
function whatsappNumber(phone) {
  const number = digits(phone || "").replace(/^0+/, "");
  if (number.length === 10) return `91${number}`;
  return number.length > 10 ? number : "";
}

async function loadReceipt(bookingId, entryId) {
  clearReceipt();
  const request = receiptRequest;
  $("receipt-money").setAttribute("href", `#payments/${bookingId}`);
  try {
    const [booked, listed, config] = await Promise.all([
      adminApi("/bookings"), adminApi("/vendors"), adminApi("/settings")]);
    if (request !== receiptRequest) return;
    const booking = booked.bookings.find((b) => b.id === bookingId);
    const entry = booking?.payouts.find((p) => p.id === entryId && !p.voided);
    if (!entry) {
      showError("err-receipt", "There is no receipt here: the payment may have been struck out.");
      return;
    }
    const vendor = listed.vendors.find((v) => v.id === entry.vendor_id);
    drawReceipt(booking, entry, vendor, config);
  } catch (error) {
    if (request === receiptRequest && error.status !== 401) {
      showError("err-receipt", message(error.message));
    }
  }
}

function drawReceipt(booking, entry, vendor, config) {
  receiptShown = { booking, entry, vendor };
  const name = itemFor(booking, entry.vendor_id).vendor_name;
  const rows = receiptRows(booking, entry);
  const seller = config.invoice.legal_name;
  $("receipt-sheet").replaceChildren(
    el("header", {},
      el("div", {},
        el("img", { src: "/static/art/logo-paper.svg", alt: "Vihara", width: "163", height: "40" }),
        ...(seller ? [el("p", {}, seller)] : [])),
      el("div", { class: "invoice-title" },
        el("h1", {}, "Payment to vendor"),
        el("p", {}, el("strong", {}, name)))),
    el("table", {}, el("tbody", {}, ...rows.map(([label, value]) =>
      el("tr", label === "Sent now" ? { class: "grand" } : {},
        el("td", {}, label), el("td", {}, value))))),
  );
  $("receipt-print").hidden = false;
  $("receipt-email").hidden = !(emailOn && vendor?.email);
  const number = whatsappNumber(vendor?.phone);
  const words = [`Payment for ${name}`, ...rows.map(([label, value]) => `${label}: ${value}`)];
  if (number) {
    $("receipt-whatsapp").setAttribute("href",
      `https://wa.me/${number}?text=${encodeURIComponent(words.join("\n"))}`);
    $("receipt-whatsapp").hidden = false;
  }
}

async function emailReceipt() {
  const { booking, entry, vendor } = receiptShown;
  const request = receiptRequest;
  showError("err-receipt", "");
  $("receipt-sent").hidden = true;
  $("receipt-email").disabled = true;
  try {
    await adminApi(`/bookings/${encodeURIComponent(booking.id)}/payouts/${entry.id}/email`,
      { method: "POST" });
    if (request !== receiptRequest) return;
    $("receipt-sent").textContent = `Emailed to ${vendor.email}.`;
    $("receipt-sent").hidden = false;
  } catch (error) {
    if (request === receiptRequest) showError("err-receipt", message(error.message));
  } finally {
    $("receipt-email").disabled = false;
  }
}

/* ---------- one vendor's money across bookings ---------- */

function drawStatement(vendor) {
  $("statement-box").hidden = !vendor;
  if (!vendor) return;
  $("statement-title").textContent = `Money with ${vendor.name}`;
  const theirs = records.bookings
    .filter((b) => itemFor(b, vendor.id))
    .map((booking) => ({
      booking, ...booking.vendor_money.find((m) => m.vendor_id === vendor.id),
    }));
  const working = theirs.filter((row) => earns(row.booking));
  $("statement-totals").replaceChildren(
    tile("Their share of confirmed bookings", sum(working, "share")),
    tile("Sent to them", sum(theirs, "paid")),
    tile("Still due on confirmed bookings", sum(working, "due")),
  );
  if (!theirs.length) {
    $("statement").replaceChildren(el("p", { class: "hint" }, "No bookings yet."));
    return;
  }
  $("statement").replaceChildren(table(
    ["Booking", "Date", "Status", "Share", "Sent", "Due"],
    theirs.map(({ booking, share, paid, due }) => {
      const open = el("button", {
        type: "button", class: "link",
        "aria-label": `Open the money of booking ${booking.id}`,
      }, booking.id.slice(0, 6));
      open.addEventListener("click", () => go(`payments/${booking.id}`));
      return [
        open,
        niceDate(itemFor(booking, vendor.id).service_date),
        el("span", { class: `status ${booking.status}` }, booking.status),
        rupees.format(share),
        rupees.format(paid),
        rupees.format(earns(booking) ? due : 0),
      ];
    })));
}

/* ---------- GST on the invoice being shown ---------- */

function drawGstBox(booking, defaults) {
  $("gst-box").hidden = false;
  const ready = ["legal_name", "address", "gstin"].every((name) => defaults[name]);
  const { gst } = booking;
  $("gst").hidden = !ready && !gst;
  $("gst-hint").textContent = ready ? (gst
    ? `This invoice has GST at ${gst.rate}%.`
    : "This invoice has no GST.")
    : "To add GST, first save your business name, address and GSTIN under Settings.";
  $("gst-rate").value = gst?.rate ?? defaults.rate ?? "";
  $("gst-mode").value = gst?.mode || defaults.mode || "extra";
  $("gst-type").value = gst?.tax_type || defaults.tax_type || "cgst_sgst";
  $("gst-apply").textContent = gst ? "Update GST" : "Add GST";
  $("gst-apply").hidden = !ready;
  $("gst-remove").hidden = !gst;
}

async function changeGst(method, body) {
  const id = aboutBooking();
  showError("err-gst", "");
  for (const button of [$("gst-apply"), $("gst-remove")]) button.disabled = true;
  try {
    await adminApi(`/bookings/${encodeURIComponent(id)}/gst`, { method, body });
    await loadInvoice(id);
  } catch (error) {
    showError("err-gst", message(error.message));
  } finally {
    for (const button of [$("gst-apply"), $("gst-remove")]) button.disabled = false;
  }
}

/* ---------- settings ---------- */

const DETAIL_FIELDS = ["legal_name", "address", "gstin", "sac", "rate", "mode", "tax_type"];

async function loadSettings() {
  try {
    savedSettings = await adminApi("/settings");
    drawSettings();
  } catch (error) {
    if (error.status !== 401) showError("err-details", message(error.message));
  }
}

function drawSettings() {
  $("themes").replaceChildren(...savedSettings.themes.map(({ key, name }) => {
    const button = el("button", {
      type: "button", class: `theme-choice theme-${key}`,
      "aria-pressed": String(key === savedSettings.theme),
    }, el("span", { class: "swatch", "aria-hidden": "true" }), name);
    button.addEventListener("click", () => chooseTheme(key, button));
    return button;
  }));
  if (settingsFilled) return;
  settingsFilled = true;
  $("set-alerts_email").value = savedSettings.alerts_email || "";
  for (const name of DETAIL_FIELDS) {
    const field = $(`set-${name}`);
    field.value = savedSettings.invoice[name] ?? (field.tagName === "SELECT"
      ? field.options[0].value : "");
  }
}

async function chooseTheme(key, button) {
  showError("err-theme", "");
  button.disabled = true;
  try {
    savedSettings = await adminApi("/settings", { method: "PATCH", body: { theme: key } });
    drawSettings();
    applyTheme();
  } catch (error) {
    showError("err-theme", message(error.message));
    button.disabled = false;
  }
}

// Fetch the colours and logos again, without reloading and signing in again.
function applyTheme() {
  const stamp = Date.now();
  document.querySelector('link[href^="/theme.css"]').setAttribute("href", `/theme.css?${stamp}`);
  for (const image of document.querySelectorAll('img[src^="/theme/"]')) {
    image.setAttribute("src", `${image.getAttribute("src").split("?")[0]}?${stamp}`);
  }
}

async function saveDetails(event) {
  event.preventDefault();
  showError("err-details", "");
  $("details-saved").hidden = true;
  const invoice = Object.fromEntries(DETAIL_FIELDS.map((name) => [name, $(`set-${name}`).value]));
  invoice.rate = asNumber("set-rate");
  const button = event.submitter;
  button.disabled = true;
  try {
    savedSettings = await adminApi("/settings", { method: "PATCH", body: { invoice } });
    settingsFilled = false;
    drawSettings();
    $("details-saved").textContent = "Saved. Invoices that already have GST keep what they had.";
    $("details-saved").hidden = false;
  } catch (error) {
    showError("err-details", message(error.message));
  } finally {
    button.disabled = false;
  }
}

/* ---------- moving around, and signing out ---------- */

function routeShare() {
  const view = currentView();
  const [, id, entryId] = location.hash.slice(1).split("/");
  showError("err-share", "");
  showError("err-payout", "");
  showError("err-gst", "");
  showError("err-theme", "");
  showError("err-details", "");
  $("share-done").hidden = true;
  $("details-saved").hidden = true;
  if (view === "payments" && (id || "") !== shareFor) {
    shareFor = id || "";
    shareShows = "";
    $("share").reset();
    $("share-date").value = today();
  }
  if (view === "receipt") loadReceipt(id, entryId);
  else clearReceipt();
  if (view === "settings") {
    settingsFilled = false;
    loadSettings();
  }
}

function forgetShare() {
  shareFor = "";
  shareShows = "";
  savedSettings = null;
  settingsFilled = false;
  $("share").reset();
  $("gst").reset();
  $("gst-details").reset();
  $("gst-box").hidden = true;
  $("statement-box").hidden = true;
  for (const id of ["share-about", "share-rows", "payout-entries", "statement",
    "statement-totals", "statement-title", "themes"]) {
    $(id).replaceChildren();
  }
  clearReceipt();
}

$("share").addEventListener("submit", saveShares);
$("share-fill").addEventListener("click", () => {
  const booking = records?.bookings.find((b) => b.id === shareFor);
  if (booking) fillShares(booking);
});
$("gst").addEventListener("submit", (event) => {
  event.preventDefault();
  changeGst("PUT", {
    rate: asNumber("gst-rate"), mode: $("gst-mode").value, tax_type: $("gst-type").value,
  });
});
$("gst-remove").addEventListener("click", () => changeGst("DELETE"));
$("gst-details").addEventListener("submit", saveDetails);
$("receipt-print").addEventListener("click", () => window.print());
$("receipt-email").addEventListener("click", emailReceipt);
