/* Admin: adding a booking taken on the phone, and managing one: the family's
   details, services and price, payment plan, notes, follow-up and review link.
   Loaded before admin.js, like admin-money.js.
   Text from the server is only ever set as text, never as HTML. */
"use strict";

let newPicker = null; // the services being chosen for a new booking
let editPicker = null; // the services of the booking being managed
let manageShows = ""; // what the manage page was filled from
let manageFor = "";

const ownPrice = (item) => item.price - sum(item.options || [], "price");
const optionText = (option) => `${option.name} (${option.price ? rupees.format(option.price) : "free"})`;

/* ---------- choosing services ---------- */

// One row for each service. `booked` are the items a booking already has.
function servicePicker(box, { city, booked = [], priced, onChange }) {
  const rows = categories.map((category) => {
    const had = booked.find((item) => item.category === category);
    const offered = allVendors.filter((v) => v.category === category
      && ((!v.hidden && city && v.serves.includes(city)) || v.id === had?.vendor_id));
    const select = el("select", { "data-category": category },
      el("option", { value: "" }, "Not needed"),
      ...offered.map((v) => el("option", { value: v.id }, `${v.name} (${rupees.format(v.price)})`)));
    select.value = had?.vendor_id || "";
    const extras = el("div", { class: "pick-extras" });
    const plan = el("select", { class: "pick-package", "aria-label": `Package for ${category}` });
    const price = el("input", {
      type: "number", inputmode: "numeric", min: "1", step: "1", class: "pick-price",
      "aria-label": `Agreed price for ${category}, without extras`,
    });
    const travel = el("input", { type: "date", "aria-label": "Honeymoon travel date" });
    if (category === "honeymoon" && had) travel.value = had.service_date;

    // The extras and price that go with the vendor now chosen.
    function fill() {
      const vendor = allVendors.find((v) => v.id === select.value);
      const kept = had && vendor?.id === had.vendor_id ? had.options || [] : [];
      const all = new Map([...(vendor?.options || []), ...kept].map((o) => [o.id, o]));
      extras.replaceChildren(...[...all.values()].map((option) => {
        const tick = el("input", { type: "checkbox", value: option.id });
        tick.checked = kept.some((o) => o.id === option.id);
        tick.addEventListener("change", onChange);
        return el("label", {}, tick, ` ${optionText(option)}`);
      }));
      extras.dataset.prices = JSON.stringify(Object.fromEntries([...all].map(([id, o]) => [id, o.price])));
      // The vendor's packages, and the one this booking has even if no longer offered.
      const keptPackage = had && vendor?.id === had.vendor_id && had.package_id
        ? { id: had.package_id, name: had.package.name } : null;
      const packages = [...(vendor?.packages || [])];
      if (keptPackage && !packages.some((p) => p.id === keptPackage.id)) {
        packages.unshift({ ...keptPackage, price: ownPrice(had), old: true });
      }
      plan.replaceChildren(...packages.map((p) => el("option", { value: p.id, "data-price": p.price },
        `${p.name} (${rupees.format(p.price)})${p.old ? ", no longer offered" : ""}`)));
      plan.value = keptPackage?.id || packages[0]?.id || "";
      plan.hidden = !packages.length;
      price.value = vendor && had && vendor.id === had.vendor_id ? String(ownPrice(had)) : "";
      price.placeholder = packages.length ? plan.selectedOptions[0].dataset.price
        : vendor ? String(vendor.price) : "";
      price.hidden = !priced || !vendor;
      travel.hidden = category !== "honeymoon" || !vendor;
    }

    select.addEventListener("change", () => { fill(); onChange(); });
    // Another package brings its own price, unless one is typed.
    plan.addEventListener("change", () => {
      price.value = "";
      price.placeholder = plan.selectedOptions[0]?.dataset.price || "";
      onChange();
    });
    price.addEventListener("input", onChange);
    fill();
    const row = el("div", { class: "pick-row" },
      el("label", {}, el("span", {}, capital(category)), select), price, travel, plan, extras);
    row.hidden = !offered.length;

    return {
      read() {
        if (!select.value) return null;
        const ticked = [...extras.querySelectorAll("input:checked")].map((input) => input.value);
        return {
          vendor_id: select.value,
          option_ids: ticked,
          ...(plan.value ? { package_id: plan.value } : {}),
          ...(priced && price.value !== "" ? { price: Number(price.value) } : {}),
          ...(category === "honeymoon" && travel.value ? { service_date: travel.value } : {}),
        };
      },
      amount() {
        const chosen = this.read();
        if (!chosen) return 0;
        const prices = JSON.parse(extras.dataset.prices);
        return (chosen.price ?? Number(price.placeholder || 0))
          + chosen.option_ids.reduce((all, id) => all + prices[id], 0);
      },
      row,
    };
  });
  box.replaceChildren(...rows.map((r) => r.row),
    ...(rows.every((r) => r.row.hidden)
      ? [el("p", { class: "hint" }, "Choose a city to see its vendors.")] : []));
  return {
    read: () => rows.map((r) => r.read()).filter(Boolean),
    total: () => rows.reduce((all, r) => all + r.amount(), 0),
  };
}

function cityOptions(select, chosen) {
  select.replaceChildren(el("option", { value: "" }, "Choose a city"),
    ...cities.map((city) => el("option", { value: city }, city)));
  select.value = chosen || "";
}

/* ---------- a new booking ---------- */

function drawNewTotal() {
  $("new-total").textContent = rupees.format(newPicker ? newPicker.total() : 0);
}

// Called with fresh records. Choices already made stay until the city changes.
function drawNewBooking() {
  if (currentView() !== "newbooking" || newPicker) return;
  cityOptions($("new-city"), $("new-city").value);
  $("new-date").min = today();
  newPicker = servicePicker($("new-services"),
    { city: $("new-city").value, priced: false, onChange: drawNewTotal });
  drawNewTotal();
}

// What the new-booking form holds, for a booking or a quote.
function newBookingBody() {
  const guests = asNumber("new-guests");
  return {
    customer_name: $("new-name").value,
    customer_phone: $("new-phone").value,
    customer_email: $("new-email").value,
    city: $("new-city").value,
    event_date: $("new-date").value,
    ...($("new-haldi").value ? { haldi_date: $("new-haldi").value } : {}),
    ...(guests === null ? {} : { guests }),
    items: newPicker ? newPicker.read() : [],
    consent: $("new-consent").checked,
  };
}

async function saveNewBooking(event) {
  event.preventDefault();
  showError("err-new", "");
  const button = event.submitter;
  button.disabled = true;
  try {
    if (button.id === "new-as-quote") {
      await saveQuote(newBookingBody());
      return;
    }
    const booking = await adminApi("/bookings", { method: "POST", body: newBookingBody() });
    resetNewBooking();
    await linkEnquiry(booking.id);
    await load();
    openBookings("", booking.id);
  } catch (error) {
    showError("err-new", message(error.message
      .replace("consent is required: ask", "Tick the box: ask")
      .replace(/^customer_name/, "the family's name")
      .replace(/^customer_phone/, "the phone number")
      .replace(/^customer_email/, "the email address")
      .replace(/^event_date/, "the wedding date")
      .replace(/^city/, "the city")));
  } finally {
    button.disabled = false;
  }
}

function resetNewBooking() {
  $("new-booking").reset();
  $("new-same-phone").hidden = true;
  newPicker = null;
  $("new-services").replaceChildren();
  showError("err-new", "");
}

/* ---------- managing one booking ---------- */

const managed = () => records?.bookings.find((b) => b.id === manageFor);

function drawManage() {
  if (currentView() !== "manage") return;
  const booking = managed();
  $("manage-body").hidden = !booking;
  if (!booking) {
    $("manage-title").textContent = "Booking not found";
    $("manage-about").textContent = "";
    return;
  }
  // Fresh data with nothing new must not wipe what is being typed.
  const shows = JSON.stringify([booking, allVendors]);
  if (shows === manageShows) return;
  manageShows = shows;
  $("manage-title").textContent = familyName(booking);
  $("manage-about").textContent = `${capital(booking.status)} booking`
    + `${booking.added_by_admin ? ", added by you" : ""}. Booking ID ${booking.id}.`;

  $("manage-handler").replaceChildren(booking.status === "cancelled" ? "" : handlerChoice(booking));
  $("family-box").hidden = booking.erased || booking.status === "cancelled";
  $("family-name").value = booking.erased ? "" : booking.customer_name;
  $("family-phone").value = booking.erased ? "" : booking.customer_phone;
  $("family-email").value = booking.customer_email || "";
  $("family-guests").value = booking.guests || "";
  drawServices(booking);
  if (canMoney()) drawPlan(booking);
  drawNotes(booking);
  drawReviewBox(booking);
}

function drawServices(booking) {
  const open = !booking.erased && ["pending", "confirmed"].includes(booking.status);
  $("edit-services").hidden = !open;
  let hint = "A price left as it is stays as it was agreed, even if the vendor's price has changed.";
  if (!open) {
    hint = booking.status === "completed"
      ? "To change a completed booking, move it back to confirmed first."
      : "This booking cannot be changed.";
  } else if (booking.invoice_number) {
    hint += ` Invoice ${booking.invoice_number} exists: after a change, send the new one, and ask `
      + "your accountant whether a credit note is needed.";
  }
  $("change-hint").textContent = hint;
  if (!open) return;
  cityOptions($("change-city"), booking.city);
  $("change-date").value = booking.event_date;
  $("change-haldi").value = booking.haldi_date || "";
  $("change-haldi").placeholder = booking.haldi_day;
  $("change-haldi-hint").textContent = booking.haldi_date ? "Empty: two days before the wedding."
    : `Not written down: ${niceDate(booking.haldi_day)}, two days before the wedding, is used.`;
  $("change-discount").value = booking.discount || "";
  $("change-rate").value = "";
  pickServices(booking);
}

function pickServices(booking) {
  editPicker = servicePicker($("change-services"),
    { city: $("change-city").value, booked: booking.items, priced: canMoney(), onChange: drawChangeTotal });
  drawChangeTotal();
}

function drawChangeTotal() {
  const discount = canMoney() ? Number($("change-discount").value || 0) : managed()?.discount || 0;
  $("change-total").textContent = rupees.format(Math.max(editPicker.total() - discount, 0));
}

// Save, show what the server now holds and say so.
async function saveManaged(button, errorId, done, call) {
  showError(errorId, "");
  $("manage-done").hidden = true;
  button.disabled = true;
  try {
    await call();
    manageShows = "";
    await load();
    $("manage-done").textContent = done;
    $("manage-done").hidden = false;
    $("manage-done").scrollIntoView({ block: "nearest" });
  } catch (error) {
    showError(errorId, message(error.message));
  } finally {
    button.disabled = false;
  }
}

const patchBooking = (body) =>
  adminApi(`/bookings/${encodeURIComponent(manageFor)}`, { method: "PATCH", body });

function saveFamily(event) {
  event.preventDefault();
  saveManaged(event.submitter, "err-family", "Details saved.", () => patchBooking({
    customer_name: $("family-name").value,
    customer_phone: $("family-phone").value,
    customer_email: $("family-email").value,
    guests: asNumber("family-guests"),
  }));
}

function saveServices(event) {
  event.preventDefault();
  const rate = asNumber("change-rate");
  saveManaged(event.submitter, "err-services", "Booking changed. Tell the family and vendors.",
    () => patchBooking({
      city: $("change-city").value,
      event_date: $("change-date").value,
      haldi_date: $("change-haldi").value,
      items: editPicker.read(),
      ...(canMoney() ? {
        discount: asNumber("change-discount") || 0,
        ...(rate === null ? {} : { commission_percent: rate }),
      } : {}),
    }));
}

/* ---------- the payment plan ---------- */

function planRow(part = {}) {
  const label = el("input", { class: "plan-label", maxlength: "60", "aria-label": "What this part is" });
  const due = el("input", { class: "plan-date", type: "date", "aria-label": "Due on" });
  const amount = el("input", {
    class: "plan-amount", type: "number", inputmode: "numeric", min: "1", step: "1",
    "aria-label": "Amount in rupees", placeholder: "Rupees",
  });
  label.value = part.label || "";
  due.value = part.due_date || "";
  amount.value = part.amount ?? "";
  const remove = el("button", { type: "button", class: "link" }, "Remove");
  const row = el("div", { class: "plan-row" }, label, due, amount, remove);
  remove.addEventListener("click", () => row.remove());
  return row;
}

function drawPlan(booking) {
  $("plan-box").hidden = booking.status === "cancelled";
  const parts = booking.schedule || [];
  $("plan-rows").replaceChildren(...parts.map(planRow));
  const planned = sum(parts, "amount");
  const about = [`To be paid: ${rupees.format(booking.payable)}.`];
  about.push(booking.plan === "standard"
    ? "This is the usual plan: 20% when the booking comes in, 50% on the haldi and mehndi, "
      + "30% three days after the wedding. It follows the price and the haldi date. "
      + "Change a part and save to give this booking its own plan."
    : "This booking has its own plan.");
  $("plan-suggest").hidden = booking.plan === "standard";
  if (parts.length && planned !== booking.payable) {
    about.push(planned > booking.payable
      ? `The parts add up to ${rupees.format(planned)}, more than that: please correct them.`
      : `${rupees.format(booking.payable - planned)} is not in any part.`);
  }
  if (booking.overdue) about.push(`Overdue: ${rupees.format(booking.overdue)}.`);
  $("plan-about").textContent = about.join(" ");
  const sent = booking.reminders || [];
  $("plan-reminders").replaceChildren(...(sent.length ? sent.map((r) => el("li", {},
    el("span", { class: "what" }, r.about),
    el("span", { class: "when" }, `${r.channel === "email" ? "Email" : "WhatsApp"}, `
      + niceDate(indiaDay(r.at))))) : [el("li", { class: "hint" },
    "None yet. One goes two days before each part is due, and one a week before the wedding.")]));

  if (!parts.length) {
    $("plan-status").replaceChildren();
    return;
  }
  $("plan-status").replaceChildren(table(
    ["Part", "Due on", "Amount", "Still to pay", ""],
    parts.map((part) => {
      let remind = el("span", { class: "hint small" }, part.due ? "" : "Paid");
      const number = booking.erased ? "" : whatsappNumber(booking.customer_phone);
      if (part.due && number) {
        const words = `Hello ${booking.customer_name}, ${part.label} of ${rupees.format(part.due)} `
          + `for your wedding booking ${booking.id} ${part.overdue ? "was due" : "is due"} on `
          + `${niceDate(part.due_date)}. Please send it, or call us if you have already paid.`;
        remind = el("a", {
          href: `https://wa.me/${number}?text=${encodeURIComponent(words)}`,
          target: "_blank", rel: "noopener noreferrer",
        }, "Remind on WhatsApp");
      }
      return [
        el("span", { class: "long" }, part.label),
        el("span", { class: part.overdue ? "overdue" : "" },
          `${niceDate(part.due_date)}${part.overdue ? ", overdue" : ""}`),
        rupees.format(part.amount),
        rupees.format(part.due),
        remind,
      ];
    })));
}

// Drop this booking's own plan: the usual 20 / 50 / 30 applies again.
function suggestPlan() {
  saveManaged($("plan-suggest"), "err-plan", "Back to the usual plan.",
    () => adminApi(`/bookings/${encodeURIComponent(manageFor)}/schedule`,
      { method: "PUT", body: { installments: [] } }));
}

function savePlan(event) {
  event.preventDefault();
  const installments = [...$("plan-rows").children].map((row) => {
    const amount = row.querySelector(".plan-amount").value;
    return {
      label: row.querySelector(".plan-label").value,
      due_date: row.querySelector(".plan-date").value,
      amount: amount === "" ? null : Number(amount),
    };
  });
  saveManaged(event.submitter, "err-plan",
    installments.length ? "Payment plan saved. It shows on the invoice."
      : "Back to the usual plan.",
    () => adminApi(`/bookings/${encodeURIComponent(manageFor)}/schedule`,
      { method: "PUT", body: { installments } }));
}

/* ---------- notes and follow-up ---------- */

function drawNotes(booking) {
  $("notes-box").hidden = booking.erased;
  $("follow-date").value = booking.follow_up || "";
  const notes = [...(booking.notes || [])].reverse();
  $("notes").replaceChildren(...(notes.length ? notes.map((note) => {
    const remove = el("button", { type: "button", class: "link" }, "Delete");
    remove.addEventListener("click", () => {
      if (!window.confirm("Delete this note?")) return;
      saveManaged(remove, "err-note", "Note deleted.", () => adminApi(
        `/bookings/${encodeURIComponent(booking.id)}/notes/${note.id}`, { method: "DELETE" }));
    });
    return el("li", {},
      el("span", { class: "what" }, note.text),
      el("span", { class: "when" },
        `${note.by}, ${niceDate(indiaDay(note.at))}`),
      remove);
  }) : [el("li", { class: "hint" }, "No notes yet.")]));
}

function saveFollowUp(event) {
  event.preventDefault();
  const date = $("follow-date").value;
  saveManaged(event.submitter, "err-note",
    date ? `Call back on ${niceDate(date)}. It shows on the dashboard.` : "Follow-up cleared.",
    () => adminApi(`/bookings/${encodeURIComponent(manageFor)}/follow-up`,
      { method: "PUT", body: { date } }));
}

function saveNote(event) {
  event.preventDefault();
  const text = $("note-text").value;
  saveManaged(event.submitter, "err-note", "Note saved.", async () => {
    await adminApi(`/bookings/${encodeURIComponent(manageFor)}/notes`,
      { method: "POST", body: { text } });
    $("note-text").value = "";
  });
}

/* ---------- asking for a review ---------- */

// A link to copy, and to send on WhatsApp when there is a number.
function showLink(boxId, url, phone, words) {
  const input = el("input", { readonly: "", "aria-label": "Private link" });
  input.value = url;
  const copy = el("button", { type: "button", class: "secondary" }, "Copy");
  copy.addEventListener("click", async () => {
    input.select();
    try {
      await navigator.clipboard.writeText(url);
      copy.textContent = "Copied";
    } catch { /* it is selected, ready to copy by hand */ }
  });
  const number = whatsappNumber(phone);
  $(boxId).replaceChildren(
    el("p", { class: "link-row" }, input, copy),
    ...(number ? [el("p", {}, el("a", {
      href: `https://wa.me/${number}?text=${encodeURIComponent(`${words} ${url}`)}`,
      target: "_blank", rel: "noopener noreferrer",
    }, "Send on WhatsApp"))] : []),
    el("p", { class: "hint small" }, "Shown only now. Making another link ends this one."),
  );
}

function drawReviewBox(booking) {
  $("review-box").hidden = booking.erased || booking.status !== "completed";
  $("review-hint").textContent = booking.review_link
    ? "A link was made before. A new one replaces it."
    : "Send the family a private link where they can rate each vendor.";
}

async function makeReviewLink() {
  const booking = managed();
  showError("err-review-link", "");
  $("review-make").disabled = true;
  try {
    const { url } = await adminApi(`/bookings/${encodeURIComponent(booking.id)}/review-link`,
      { method: "POST" });
    showLink("review-link", url, booking.customer_phone,
      `Hello ${booking.customer_name}, we hope the wedding went well. Please rate your vendors here:`);
  } catch (error) {
    showError("err-review-link", message(error.message));
  } finally {
    $("review-make").disabled = false;
  }
}

/* ---------- moving around, and signing out ---------- */

function routeOffice() {
  const view = currentView();
  const id = view === "manage" ? aboutBooking() : "";
  for (const error of ["err-family", "err-services", "err-plan", "err-note", "err-review-link"]) {
    showError(error, "");
  }
  $("manage-done").hidden = true;
  if (id !== manageFor) {
    manageFor = id;
    manageShows = "";
    $("note-text").value = "";
    $("review-link").replaceChildren();
  }
  if (view !== "newbooking") resetNewBooking();
}

function forgetOffice() {
  manageFor = "";
  manageShows = "";
  editPicker = null;
  resetNewBooking();
  for (const form of ["edit-family", "edit-services", "plan", "follow-up", "add-note"]) {
    $(form).reset();
  }
  for (const id of ["manage-title", "manage-about", "change-services", "plan-rows", "plan-status",
    "plan-reminders", "manage-handler",
    "plan-about", "notes", "review-link", "new-city", "change-city"]) {
    $(id).replaceChildren();
  }
  $("manage-done").hidden = true;
}

$("new-booking").addEventListener("submit", saveNewBooking);
$("new-city").addEventListener("change", () => {
  newPicker = null;
  drawNewBooking();
});
$("edit-family").addEventListener("submit", saveFamily);
$("edit-services").addEventListener("submit", saveServices);
$("change-city").addEventListener("change", () => pickServices(managed()));
$("change-discount").addEventListener("input", drawChangeTotal);
$("plan").addEventListener("submit", savePlan);
$("plan-add").addEventListener("click", () => $("plan-rows").append(planRow()));
$("plan-suggest").addEventListener("click", suggestPlan);
$("follow-up").addEventListener("submit", saveFollowUp);
$("add-note").addEventListener("submit", saveNote);
$("review-make").addEventListener("click", makeReviewLink);
