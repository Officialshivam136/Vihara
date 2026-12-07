/* A vendor's own page, opened from the private link we send. The key sits after
   "#" in the address, so it is never written to a server's logs.
   Text from the server is only ever set as text, never as HTML. */
"use strict";

const METHOD_NAMES = { cash: "cash", upi: "UPI", bank: "bank transfer", card: "card",
  cheque: "cheque" };

let me = null; // what the server last said about this vendor
let month = ""; // "YYYY-MM" shown in the calendar

const key = () => location.hash.slice(1);
const line = (label, value) => el("div", {}, el("dt", {}, label), el("dd", {}, value));
const monthOf = (day) => day.slice(0, 7);
const photoName = (url) => url.replace(/^\/work\//, "").replace(/\.jpg$/, "");

function shiftMonth(value, by) {
  const [year, number] = value.split("-").map(Number);
  return new Date(Date.UTC(year, number - 1 + by, 1)).toISOString().slice(0, 7);
}

const monthTitle = (value) =>
  new Date(`${value}-01T00:00:00`).toLocaleDateString("en-IN", { month: "long", year: "numeric" });

// Calls the server as this vendor; the answer is the whole page's data.
function vendorApi(path, { method = "GET", body } = {}) {
  return api(path, {
    method, cache: "no-store",
    headers: { "X-Vendor-Key": key(), ...(body ? { "Content-Type": "application/json" } : {}) },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
}

/* ---------- bookings ---------- */

function card(row) {
  const money = (amount) => rupees.format(amount);
  const status = row.status.charAt(0).toUpperCase() + row.status.slice(1);
  return el("article", { class: "booking" },
    el("h3", {}, el("span", {}, niceDate(row.date)),
      el("span", { class: `status ${row.status}` }, status)),
    el("p", {}, `${row.city}${row.guests ? `, ${row.guests} guests` : ""}. Booking ${row.booking_id}.`),
    ...(row.package ? [packageLine(row.package)] : []),
    ...(row.extras.length ? [el("p", { class: "small" }, `With: ${row.extras.join(", ")}`)] : []),
    el("dl", { class: "sums" },
      line("Price to the family", money(row.price)),
      line("Our commission", `- ${money(row.commission)}`),
      line("Your share", money(row.share)),
      line("Sent to you", money(row.paid)),
      line("Still due to you", money(row.due))),
    ...(row.payments.length
      ? [el("ul", { class: "paid-list" }, ...row.payments.map((p) => el("li", {},
        `${money(p.amount)} on ${niceDate(p.date)} by ${METHOD_NAMES[p.method] || p.method}`
        + (p.reference ? `, reference ${p.reference}` : ""))))]
      : []));
}

function packageLine(chosen) {
  return el("p", { class: "small" }, `Package: ${chosen.name} (${chosen.includes.join(", ")})`);
}

/* ---------- requests waiting for an answer ---------- */

const ANSWER_WORDS = { accepted: "You accepted", declined: "You declined" };

function requestCard(row) {
  const note = el("textarea", { rows: "2", maxlength: "200",
    "aria-label": "Why you cannot do it (for us, not the family)",
    placeholder: "If you decline: why, for us (optional)" });
  const accept = el("button", { type: "button", class: "primary" },
    row.answer === "accepted" ? "Accepted" : "Accept");
  const decline = el("button", { type: "button", class: "secondary" },
    row.answer === "declined" ? "Declined" : "Decline");
  accept.disabled = row.answer === "accepted";
  accept.addEventListener("click", () => answer(row, "accepted", "", [accept, decline]));
  decline.addEventListener("click", () => answer(row, "declined", note.value.trim(),
    [accept, decline]));
  return el("article", { class: "booking request", "data-id": row.booking_id },
    el("h3", {}, el("span", {}, niceDate(row.date)),
      el("span", { class: `status ${row.answer || "pending"}` },
        ANSWER_WORDS[row.answer] || "Waiting for you")),
    el("p", {}, `${row.city}${row.guests ? `, ${row.guests} guests` : ""}. Booking ${row.booking_id}.`),
    ...(row.package ? [packageLine(row.package)] : []),
    ...(row.extras.length ? [el("p", { class: "small" }, `With: ${row.extras.join(", ")}`)] : []),
    el("dl", { class: "sums" },
      line("Price to the family", rupees.format(row.price)),
      line("Your share", rupees.format(row.share))),
    ...(row.confirm_by && !row.answer
      ? [el("p", { class: "hint small" }, `Please answer by ${niceDate(row.confirm_by)}.`)] : []),
    ...(row.answer === "accepted"
      ? [el("p", { class: "hint small" }, "We are waiting for the other vendors in this booking.")]
      : []),
    note,
    el("div", { class: "answer-row" }, accept, decline));
}

async function answer(row, choice, note, buttons) {
  if (choice === "declined" && !window.confirm("Decline this request? We will tell the family.")) {
    return;
  }
  showError("err-answer", "");
  buttons.forEach((button) => { button.disabled = true; });
  try {
    me = await vendorApi(`/api/vendor/bookings/${row.booking_id}/answer`,
      { method: "POST", body: { answer: choice, ...(note ? { note } : {}) } });
    drawBookings();
    drawCalendar();
  } catch (error) {
    buttons.forEach((button) => { button.disabled = false; });
    showError("err-answer", capitalise(error.message));
  }
}

function drawBookings() {
  const waiting = me.bookings.filter((r) => r.status === "pending");
  $("requests-part").hidden = !waiting.length;
  $("requests").replaceChildren(...waiting.map(requestCard));
  const settled = me.bookings.filter((r) => r.status !== "pending");
  const sum = (field) => settled.reduce((all, row) => all + row[field], 0);
  const upcoming = settled.filter((r) => r.status === "confirmed" && r.date >= today());
  $("totals").replaceChildren(
    line("Upcoming bookings", String(upcoming.length)),
    line("Sent to you", rupees.format(sum("paid"))),
    line("Still due to you", rupees.format(sum("due"))));
  // what is coming first, then what is past, newest first
  const ordered = [...upcoming, ...settled.filter((r) => !upcoming.includes(r)).reverse()];
  $("bookings").replaceChildren(...(ordered.length ? ordered.map(card)
    : [el("p", { class: "hint" }, "No confirmed bookings yet.")]));
}

/* ---------- dates they cannot work ---------- */

function drawCalendar() {
  if (!month) month = monthOf(today());
  $("cal-month").textContent = monthTitle(month);
  $("cal-prev").disabled = month <= monthOf(today());
  const blocked = new Set(me.blocked_dates);
  const booked = new Set(me.booked_dates);
  const [year, number] = month.split("-").map(Number);
  const days = new Date(Date.UTC(year, number, 0)).getUTCDate();
  const first = (new Date(Date.UTC(year, number - 1, 1)).getUTCDay() + 6) % 7; // Monday first
  const cells = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    .map((d) => el("span", { class: "dow", "aria-hidden": "true" }, d));
  for (let i = 0; i < first; i += 1) cells.push(el("span", { class: "blank" }));
  for (let d = 1; d <= days; d += 1) {
    const day = `${month}-${String(d).padStart(2, "0")}`;
    const taken = booked.has(day);
    const shut = blocked.has(day);
    const words = taken ? "Booked through us" : shut ? "Blocked by you" : "Open";
    const button = el("button", {
      type: "button", class: taken ? "booked" : shut ? "blocked" : "",
      "aria-label": `${niceDate(day)}: ${words}`, "aria-pressed": String(shut), title: words,
    }, String(d), el("small", {}, taken ? "Booked" : shut ? "Blocked" : ""));
    button.disabled = day < today() || taken;
    button.addEventListener("click", () => toggleDay(day, shut, button));
    cells.push(button);
  }
  $("calendar").replaceChildren(...cells);
}

async function toggleDay(day, shut, button) {
  showError("err-dates", "");
  button.disabled = true;
  try {
    me = shut
      ? await vendorApi(`/api/vendor/blackouts/${day}`, { method: "DELETE" })
      : await vendorApi("/api/vendor/blackouts", { method: "POST", body: { dates: [day] } });
    drawCalendar();
  } catch (error) {
    button.disabled = false;
    showError("err-dates", capitalise(error.message));
  }
}

/* ---------- photos of their work ---------- */

function photoItem(url, waiting) {
  const remove = el("button", { type: "button", class: "link" }, waiting ? "Withdraw" : "Remove");
  remove.addEventListener("click", async () => {
    const question = waiting ? "Withdraw this photo? We will not see it."
      : "Remove this photo? Families will no longer see it.";
    if (!window.confirm(question)) return;
    showError("err-photo", "");
    try {
      me = await vendorApi(`/api/vendor/photos/${photoName(url)}`, { method: "DELETE" });
      drawPhotos();
    } catch (error) {
      showError("err-photo", capitalise(error.message));
    }
  });
  return el("li", {}, el("img", { src: url, alt: waiting ? "Your photo, waiting" : "Your work" }), remove);
}

function drawPhotos() {
  $("shown-photos").replaceChildren(...(me.work_photos.length
    ? me.work_photos.map((url) => photoItem(url, false))
    : [el("li", { class: "hint" }, "None yet.")]));
  $("waiting-part").hidden = !me.waiting_photos.length;
  $("waiting-photos").replaceChildren(...me.waiting_photos.map((url) => photoItem(url, true)));
  $("photo-form").hidden = me.waiting_photos.length >= me.max_photos;
}

async function sendPhoto(event) {
  event.preventDefault();
  showError("err-photo", "");
  $("photo-done").hidden = true;
  const [file] = $("photo-file").files;
  if (!file) {
    showError("err-photo", "Choose a picture first.");
    return;
  }
  if (!$("photo-rights").checked) {
    showError("err-photo", "Tick the box: only send your own work, shown with permission.");
    return;
  }
  const button = event.submitter;
  button.disabled = true;
  try {
    const { data } = await shrinkPicture(file);
    me = await vendorApi("/api/vendor/photos",
      { method: "POST", body: { data, photo_rights: true } });
    $("photo-form").reset();
    drawPhotos();
    $("photo-done").textContent = "Sent. We will look at it, and families see it once we have.";
    $("photo-done").hidden = false;
  } catch (error) {
    showError("err-photo", capitalise(error.message));
  } finally {
    button.disabled = false;
  }
}

/* ---------- what they offer ---------- */

function packageRow(entry = {}) {
  const row = el("fieldset", { class: "offer-row package-row" },
    el("legend", {}, "Package"),
    el("div", { class: "offer-pair" },
      el("label", {}, "Name", el("input", { class: "p-name", maxlength: "40", value: entry.name || "" })),
      el("label", {}, "Price (₹)", el("input", { class: "p-price", type: "number", min: "1",
        step: "1", inputmode: "numeric", value: entry.price ?? "" }))),
    el("label", {}, "What it includes, one thing to a line",
      el("textarea", { class: "p-includes", rows: "4" }, (entry.includes || []).join("\n"))));
  if (entry.id) row.dataset.id = entry.id;
  row.append(removeButton(row, "Remove package"));
  return row;
}

function extraRow(entry = {}) {
  const row = el("div", { class: "offer-row offer-pair extra-row" },
    el("label", {}, "Extra", el("input", { class: "x-name", maxlength: "60", value: entry.name || "" })),
    el("label", {}, "Price (₹)", el("input", { class: "x-price", type: "number", min: "0",
      step: "1", inputmode: "numeric", value: entry.price ?? "" })));
  if (entry.id) row.dataset.id = entry.id;
  row.append(removeButton(row, "Remove extra"));
  return row;
}

function removeButton(row, words) {
  const button = el("button", { type: "button", class: "link" }, words);
  button.addEventListener("click", () => { row.remove(); showPriceField(); });
  return button;
}

function showPriceField() {
  $("price-field").hidden = $("package-rows").children.length > 0;
  $("add-package").hidden = $("package-rows").children.length >= 6;
  $("add-extra").hidden = $("extra-rows").children.length >= 12;
}

function drawOffer() {
  const shown = me.proposed || me.profile;
  $("package-rows").replaceChildren(...shown.packages.map(packageRow));
  $("extra-rows").replaceChildren(...shown.options.map(extraRow));
  $("offer-price").value = shown.price;
  $("offer-about").value = shown.about;
  $("offer-drive").value = shown.drive_url;
  $("offer-site").value = shown.portfolio_url;
  $("offer-waiting").hidden = !me.proposed;
  if (me.proposed) {
    $("offer-waiting-text").textContent = "Your changes sent on "
      + `${niceDate(me.proposed.sent_at.slice(0, 10))} are waiting for us to look. `
      + "Families still see what you offered before. You can change them below.";
  }
  showPriceField();
}

const wholeRupees = (value) => (value.trim() === "" ? null : Number(value));

function offerBody() {
  const packages = [...$("package-rows").children].map((row) => ({
    ...(row.dataset.id ? { id: row.dataset.id } : {}),
    name: row.querySelector(".p-name").value.trim(),
    price: wholeRupees(row.querySelector(".p-price").value),
    includes: row.querySelector(".p-includes").value.split("\n").map((t) => t.trim()).filter(Boolean),
  }));
  const options = [...$("extra-rows").children].map((row) => ({
    ...(row.dataset.id ? { id: row.dataset.id } : {}),
    name: row.querySelector(".x-name").value.trim(),
    price: wholeRupees(row.querySelector(".x-price").value),
  }));
  return {
    packages, options,
    ...(packages.length ? {} : { price: wholeRupees($("offer-price").value) }),
    about: $("offer-about").value.trim(),
    drive_url: $("offer-drive").value.trim(),
    portfolio_url: $("offer-site").value.trim(),
  };
}

async function sendOffer(event) {
  event.preventDefault();
  showError("err-offer", "");
  $("offer-done").hidden = true;
  const button = event.submitter;
  button.disabled = true;
  try {
    me = await vendorApi("/api/vendor/profile", { method: "PUT", body: offerBody() });
    drawOffer();
    $("offer-done").textContent = me.proposed
      ? "Sent. Families see your changes once we have looked at them."
      : "Nothing has changed from what families see now.";
    $("offer-done").hidden = false;
  } catch (error) {
    showError("err-offer", capitalise(error.message));
  } finally {
    button.disabled = false;
  }
}

async function withdrawOffer() {
  if (!window.confirm("Withdraw your changes? Families keep seeing what they see now.")) return;
  showError("err-offer", "");
  try {
    me = await vendorApi("/api/vendor/profile", { method: "DELETE" });
    drawOffer();
  } catch (error) {
    showError("err-offer", capitalise(error.message));
  }
}

/* ---------- the page ---------- */

const capitalise = (text) => text.charAt(0).toUpperCase() + text.slice(1);

const PARTS = ["totals", "bookings-part", "dates-part", "offer-part", "photos-part"];

async function show() {
  const asked = key();
  showError("err-page", "");
  for (const id of PARTS) $(id).hidden = true;
  $("requests-part").hidden = true;
  $("bookings").replaceChildren();
  me = null;
  month = "";
  try {
    const data = await vendorApi("/api/vendor/me");
    if (asked !== key()) return;
    me = data;
    $("who").textContent = me.name;
    drawBookings();
    drawCalendar();
    drawPhotos();
    drawOffer();
    for (const id of PARTS) $(id).hidden = false;
  } catch (error) {
    $("who").textContent = "Your page";
    showError("err-page", capitalise(error.message));
  }
}

$("cal-prev").addEventListener("click", () => { month = shiftMonth(month, -1); drawCalendar(); });
$("cal-next").addEventListener("click", () => { month = shiftMonth(month, 1); drawCalendar(); });
$("photo-form").addEventListener("submit", sendPhoto);
$("offer-form").addEventListener("submit", sendOffer);
$("offer-withdraw").addEventListener("click", withdrawOffer);
$("add-package").addEventListener("click", () => {
  $("package-rows").append(packageRow());
  showPriceField();
  $("package-rows").lastElementChild.querySelector("input").focus();
});
$("add-extra").addEventListener("click", () => {
  $("extra-rows").append(extraRow());
  showPriceField();
  $("extra-rows").lastElementChild.querySelector("input").focus();
});
window.addEventListener("hashchange", show);
show();
