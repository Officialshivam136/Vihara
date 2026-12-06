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

function drawBookings() {
  const sum = (field) => me.bookings.reduce((all, row) => all + row[field], 0);
  const upcoming = me.bookings.filter((r) => r.status === "confirmed" && r.date >= today());
  $("totals").replaceChildren(
    line("Upcoming bookings", String(upcoming.length)),
    line("Sent to you", rupees.format(sum("paid"))),
    line("Still due to you", rupees.format(sum("due"))));
  // what is coming first, then what is past, newest first
  const ordered = [...upcoming, ...me.bookings.filter((r) => !upcoming.includes(r)).reverse()];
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

/* ---------- the page ---------- */

const capitalise = (text) => text.charAt(0).toUpperCase() + text.slice(1);

async function show() {
  const asked = key();
  showError("err-page", "");
  for (const id of ["totals", "bookings-part", "dates-part", "photos-part"]) $(id).hidden = true;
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
    for (const id of ["totals", "bookings-part", "dates-part", "photos-part"]) $(id).hidden = false;
  } catch (error) {
    $("who").textContent = "Your page";
    showError("err-page", capitalise(error.message));
  }
}

$("cal-prev").addEventListener("click", () => { month = shiftMonth(month, -1); drawCalendar(); });
$("cal-next").addEventListener("click", () => { month = shiftMonth(month, 1); drawCalendar(); });
$("photo-form").addEventListener("submit", sendPhoto);
window.addEventListener("hashchange", show);
show();
