/* Admin: enquiries from families who have not booked yet, where families come
   from, and the warning when one family already has an open booking.
   Loaded before admin.js. Text from the server is only ever set as text. */
"use strict";

let enquiryData = null; // { enquiries, by_source, sources, stages } as last read
let enquiryFilter = "open";
let enquiryRequest = 0;
let fromEnquiry = ""; // the enquiry being turned into a booking

const STAGE_WORDS = { new: "New", quoted: "Quoted", booked: "Booked", lost: "Lost" };

/* ---------- the same family twice ---------- */

const phoneDigits = (phone) => (phone || "").replace(/\D/g, "").slice(-10);

// Open bookings (waiting or confirmed) with this phone number.
function openBookingsWithPhone(phone, exceptId = "") {
  const wanted = phoneDigits(phone);
  if (wanted.length < 10) return [];
  return (records?.bookings || []).filter((b) => b.id !== exceptId && !b.erased
    && ["pending", "confirmed"].includes(b.status) && phoneDigits(b.customer_phone) === wanted);
}

// The line on a booking's card when the same family has another open booking.
function samePhoneLine(booking) {
  if (!["pending", "confirmed"].includes(booking.status) || booking.erased) return [];
  const others = openBookingsWithPhone(booking.customer_phone, booking.id);
  if (!others.length) return [];
  return [el("p", { class: "warning" }, "Same phone as ",
    ...others.flatMap((other, index) => {
      const open = el("button", { type: "button", class: "link" }, `booking ${other.id.slice(0, 6)}`);
      open.addEventListener("click", () => openBookings("", other.id));
      return [index ? ", " : "", open,
        ` (${other.status}, looked after by ${personName(other.assigned_to).toLowerCase()})`];
    }), ". Check it is not the same family handled twice.")];
}

// The warning under a phone number being typed for a new booking or enquiry.
function warnSamePhone(input, line) {
  const others = openBookingsWithPhone(input.value);
  const asked = (enquiryData?.enquiries || []).filter((e) => ["new", "quoted"].includes(e.stage)
    && phoneDigits(e.phone) === phoneDigits(input.value) && phoneDigits(input.value).length === 10);
  const parts = [
    ...others.map((b) => `booking ${b.id.slice(0, 6)} for ${familyName(b)} (${b.status}, `
      + `looked after by ${personName(b.assigned_to).toLowerCase()})`),
    ...asked.map((e) => `an enquiry from ${e.name} (${STAGE_WORDS[e.stage].toLowerCase()}, `
      + `looked after by ${personName(e.assigned_to).toLowerCase()})`),
  ];
  line.hidden = !parts.length;
  line.textContent = parts.length
    ? `This number already has ${parts.join(" and ")}. Talk to them before adding another.` : "";
}

// Families with more than one open booking, counted once each.
function familiesBookedTwice() {
  const seen = new Map();
  for (const booking of records?.bookings || []) {
    if (!["pending", "confirmed"].includes(booking.status) || booking.erased) continue;
    const key = phoneDigits(booking.customer_phone);
    if (key.length === 10) seen.set(key, [...(seen.get(key) || []), booking]);
  }
  return [...seen.values()].filter((list) => list.length > 1);
}

/* ---------- the list ---------- */

const ENQUIRY_FILTERS = {
  open: (e) => ["new", "quoted"].includes(e.stage),
  calls: (e) => ["new", "quoted"].includes(e.stage) && e.follow_up && e.follow_up <= today(),
  booked: (e) => e.stage === "booked",
  lost: (e) => e.stage === "lost",
  "": () => true,
};

async function loadEnquiries() {
  const request = ++enquiryRequest;
  try {
    const data = await adminApi("/enquiries");
    if (request !== enquiryRequest) return;
    enquiryData = data;
    drawEnquiries();
    if (records) drawActions(); // the dashboard counts the calls due
  } catch (error) {
    if (request === enquiryRequest && error.status !== 401) {
      showError("err-enquiries", message(error.message));
    }
  }
}

function countTile(label, count) {
  return el("div", {}, el("dt", {}, label), el("dd", {}, String(count)));
}

function drawEnquiries() {
  if (!enquiryData) return;
  const rows = enquiryData.enquiries;
  const calls = rows.filter(ENQUIRY_FILTERS.calls);
  $("badge-enquiries").textContent = String(calls.length);
  $("badge-enquiries").hidden = !calls.length;
  $("enquiry-tiles").replaceChildren(
    countTile("Open", rows.filter(ENQUIRY_FILTERS.open).length),
    countTile("Calls due today", calls.length),
    countTile("Booked", rows.filter(ENQUIRY_FILTERS.booked).length),
    countTile("Lost", rows.filter(ENQUIRY_FILTERS.lost).length));
  const source = $("enq-source");
  if (!source.options.length) {
    source.replaceChildren(...Object.entries(enquiryData.sources).map(([key, name]) =>
      el("option", { value: key }, name)));
  }
  for (const chip of $("enquiry-filter").children) {
    chip.setAttribute("aria-pressed", String(chip.dataset.enquiries === enquiryFilter));
  }
  const shown = rows.filter(ENQUIRY_FILTERS[enquiryFilter])
    .sort((a, b) => (a.follow_up || "9999").localeCompare(b.follow_up || "9999"));
  $("enquiry-list").replaceChildren(...(shown.length ? shown.map(enquiryCard)
    : [el("p", { class: "hint" }, enquiryFilter === "calls" ? "No calls are due."
      : "No enquiries here yet.")]));
  drawSources();
}

function drawSources() {
  const rows = enquiryData.by_source;
  const money = canMoney();
  $("enquiry-sources").replaceChildren(rows.length ? table(
    ["From", "Enquiries", "Booked", "Lost", "Still open", "Booking rate",
      ...(money ? ["Commission earned"] : [])],
    rows.map((r) => [r.name, String(r.enquiries), String(r.booked), String(r.lost),
      String(r.open), r.rate === null ? "-" : `${r.rate}%`,
      ...(money ? [rupees.format(r.commission)] : [])]))
    : el("p", { class: "hint" }, "No enquiries noted yet."));
}

function enquiryCard(row) {
  const error = el("p", { class: "error", role: "alert" });
  error.hidden = true;
  const call = (path, options) => async () => {
    error.hidden = true;
    try {
      enquiryData = await adminApi(path, options());
      drawEnquiries();
    } catch (err) {
      error.textContent = message(err.message);
      error.hidden = false;
    }
  };
  const path = `/enquiries/${row.id}`;

  const stage = el("select", { "aria-label": `Stage of ${row.name}` },
    ...Object.entries(STAGE_WORDS).map(([key, words]) => el("option", { value: key }, words)));
  stage.value = row.stage;
  stage.addEventListener("change", () => {
    const body = { stage: stage.value };
    if (stage.value === "lost") {
      const why = window.prompt("Why did the family not book? For example: chose another planner, budget, date taken.");
      if (!why) {
        stage.value = row.stage;
        return;
      }
      body.lost_reason = why;
    }
    if (stage.value === "booked") {
      const id = window.prompt("The booking ID this enquiry became:", row.booking_id || "");
      if (!id) {
        stage.value = row.stage;
        return;
      }
      body.booking_id = id.trim();
    }
    call(path, () => ({ method: "PATCH", body }))();
  });

  const follow = el("input", { type: "date", "aria-label": `Call ${row.name} back on` });
  follow.value = row.follow_up || "";
  follow.min = today();
  follow.addEventListener("change", call(path, () => ({ method: "PATCH", body: { follow_up: follow.value } })));

  const who = el("select", { "aria-label": `Who looks after ${row.name}` },
    el("option", { value: "" }, "Nobody yet"),
    ...teamPeople.map((p) => el("option", { value: p.id }, p.id === myId ? `${p.name} (you)` : p.name)));
  who.value = row.assigned_to || "";
  who.addEventListener("change", call(path, () => ({ method: "PATCH", body: { assigned_to: who.value } })));

  const note = el("button", { type: "button", class: "secondary" }, "Add a note");
  note.addEventListener("click", () => {
    const text = window.prompt(`A note about ${row.name}, such as what was quoted:`);
    if (text?.trim()) call(`${path}/notes`, () => ({ method: "POST", body: { text: text.trim() } }))();
  });
  const buttons = [note];
  if (["new", "quoted"].includes(row.stage)) {
    const book = el("button", { type: "button", class: "primary" }, "Book or quote");
    book.addEventListener("click", () => startBookingFrom(row));
    buttons.unshift(book);
  }
  if (row.booking_id) {
    const open = el("button", { type: "button", class: "secondary" }, "Open the booking");
    open.addEventListener("click", () => openBookings("", row.booking_id));
    buttons.push(open);
  }
  if (canMoney()) {
    const remove = el("button", { type: "button", class: "link" }, "Delete");
    remove.addEventListener("click", () => {
      if (window.confirm(`Delete the enquiry from ${row.name}? This cannot be undone.`)) {
        call(path, () => ({ method: "DELETE" }))();
      }
    });
    buttons.push(remove);
  }

  const facts = [
    row.wedding_date ? `Wedding ${niceDate(row.wedding_date)}` : "",
    row.city || "",
    row.budget ? `budget ${rupees.format(row.budget)}` : "",
    `from ${enquiryData.sources[row.source]}`,
  ].filter(Boolean).join(", ");
  const late = row.follow_up && row.follow_up < today() && ["new", "quoted"].includes(row.stage);
  return el("article", { class: "booking enquiry", "data-id": row.id },
    el("h3", {}, el("span", {}, row.name),
      el("span", { class: `status ${row.stage}` }, STAGE_WORDS[row.stage])),
    el("p", {}, phoneLink(row.phone)),
    el("p", { class: "small" }, `${capital(facts)}. Noted ${niceDate(indiaDay(row.created_at))}.`),
    ...(row.details ? [el("p", {}, row.details)] : []),
    ...(row.lost_reason ? [el("p", { class: "small" }, `Lost: ${row.lost_reason}`)] : []),
    ...(late ? [el("p", { class: "small waiting" }, `Call was due ${niceDate(row.follow_up)}`)] : []),
    ...(row.notes.length ? [el("ul", { class: "enquiry-notes" }, ...row.notes.slice(-3).map((n) =>
      el("li", {}, `${n.by}, ${niceDate(indiaDay(n.at))}: ${n.text}`)))] : []),
    el("div", { class: "enquiry-controls" },
      el("label", {}, "Stage", stage),
      ...(["new", "quoted"].includes(row.stage) ? [el("label", {}, "Call back on", follow)] : []),
      el("label", {}, "Looked after by", who)),
    el("div", { class: "actions" }, ...buttons),
    error);
}

/* ---------- adding one, and turning one into a booking ---------- */

async function saveEnquiry(event) {
  event.preventDefault();
  showError("err-enquiry", "");
  $("enquiry-done").hidden = true;
  const budget = $("enq-budget").value;
  const button = event.submitter;
  button.disabled = true;
  try {
    enquiryData = await adminApi("/enquiries", {
      method: "POST",
      body: {
        name: $("enq-name").value, phone: $("enq-phone").value, source: $("enq-source").value,
        city: $("enq-city").value, details: $("enq-details").value,
        ...($("enq-date").value ? { wedding_date: $("enq-date").value } : {}),
        ...($("enq-follow").value ? { follow_up: $("enq-follow").value } : {}),
        ...(budget ? { budget: Number(budget) } : {}),
        consent: $("enq-consent").checked,
      },
    });
    const name = $("enq-name").value.trim();
    $("enquiry-form").reset();
    $("enq-same-phone").hidden = true;
    $("enquiry-done").textContent = `Saved. ${name} is looked after by you.`;
    $("enquiry-done").hidden = false;
    enquiryFilter = "open";
    drawEnquiries();
  } catch (error) {
    showError("err-enquiry", message(error.message
      .replace("consent is required: ask", "Tick the box: ask")));
  } finally {
    button.disabled = false;
  }
}

// The new-booking form, filled in from the enquiry; saving it marks the enquiry booked.
function startBookingFrom(row) {
  fromEnquiry = row.id;
  go("newbooking");
  $("new-name").value = row.name;
  $("new-phone").value = row.phone;
  if (row.wedding_date && row.wedding_date >= today()) $("new-date").value = row.wedding_date;
  if (row.city && cities.includes(row.city)) {
    $("new-city").value = row.city;
    $("new-city").dispatchEvent(new Event("change"));
  }
  $("new-phone").dispatchEvent(new Event("input"));
}

// Called once a booking is saved from the new-booking form.
async function linkEnquiry(bookingId) {
  if (!fromEnquiry) return;
  const id = fromEnquiry;
  fromEnquiry = "";
  try {
    enquiryData = await adminApi(`/enquiries/${id}`,
      { method: "PATCH", body: { stage: "booked", booking_id: bookingId } });
  } catch (error) {
    showError("app-error", `The booking was saved, but the enquiry was not marked booked: ${
      message(error.message)}`);
  }
}

for (const chip of $("enquiry-filter").children) {
  chip.addEventListener("click", () => {
    enquiryFilter = chip.dataset.enquiries;
    drawEnquiries();
  });
}
$("enquiry-form").addEventListener("submit", saveEnquiry);
$("enq-phone").addEventListener("input", () => warnSamePhone($("enq-phone"), $("enq-same-phone")));

function routeEnquiries() {
  if (currentView() !== "newbooking") fromEnquiry = "";
  if (currentView() === "enquiries" || !enquiryData) loadEnquiries();
}

function forgetEnquiries() {
  enquiryData = null;
  enquiryRequest += 1;
  enquiryFilter = "open";
  fromEnquiry = "";
  for (const id of ["enquiry-tiles", "enquiry-list", "enquiry-sources"]) $(id).replaceChildren();
  $("enq-source").replaceChildren();
  $("enquiry-form").reset();
  $("badge-enquiries").hidden = true;
  for (const id of ["enquiry-done", "enq-same-phone"]) $(id).hidden = true;
  showError("err-enquiry", "");
  showError("err-enquiries", "");
}
