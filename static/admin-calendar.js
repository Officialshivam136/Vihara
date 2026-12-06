/* Wedding calendar: every booking in one month, on the days its vendors work. */

let weddingMonth = ""; // "YYYY-MM" on show
let weddingDay = ""; // the day whose bookings are listed below the month

const CAL_STATUSES = ["pending", "confirmed", "completed"];

// Bookings on each day of the shown month, after the city and status choices.
function weddingsByDay() {
  const city = $("cal-city").value;
  const status = $("cal-status").value;
  const days = new Map();
  for (const booking of records?.bookings || []) {
    if (!CAL_STATUSES.includes(booking.status)) continue;
    if (status && booking.status !== status) continue;
    if (city && booking.city !== city) continue;
    for (const item of booking.items) {
      if (!item.service_date?.startsWith(weddingMonth)) continue;
      if (!days.has(item.service_date)) days.set(item.service_date, new Map());
      const onDay = days.get(item.service_date);
      if (!onDay.has(booking.id)) onDay.set(booking.id, { booking, items: [] });
      onDay.get(booking.id).items.push(item);
    }
  }
  return days;
}

// The colour of a day follows its most settled booking: confirmed, then pending.
function dayTone(entries) {
  const statuses = entries.map((entry) => entry.booking.status);
  return ["confirmed", "pending", "completed"].find((s) => statuses.includes(s));
}

function drawWeddingCalendar() {
  if (!records) return;
  if (!weddingMonth) weddingMonth = monthOf(today());
  const cities = [...new Set(records.bookings.map((b) => b.city))].sort();
  fillFilter($("cal-city"), "All cities", cities);
  $("cal-month").textContent = monthName(weddingMonth);

  const days = weddingsByDay();
  const [year, month] = weddingMonth.split("-").map(Number);
  const count = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const first = (new Date(Date.UTC(year, month - 1, 1)).getUTCDay() + 6) % 7; // Monday first
  const cells = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    .map((d) => el("span", { class: "dow", "aria-hidden": "true" }, d));
  for (let i = 0; i < first; i += 1) cells.push(el("span", { class: "blank" }));
  for (let d = 1; d <= count; d += 1) {
    const day = `${weddingMonth}-${String(d).padStart(2, "0")}`;
    const entries = [...(days.get(day)?.values() || [])];
    const classes = [entries.length ? `has ${dayTone(entries)}` : "",
      day === today() ? "today" : "", day === weddingDay ? "chosen" : ""].filter(Boolean);
    const words = entries.length ? plural(entries.length, "booking") : "No bookings";
    const names = entries.slice(0, 2).map(({ booking }) =>
      el("span", { class: `cal-name ${booking.status}` }, familyName(booking)));
    if (entries.length > 2) names.push(el("span", { class: "more" }, `${entries.length - 2} more`));
    const button = el("button", {
      type: "button", class: classes.join(" "),
      "aria-label": `${niceDate(day)}: ${words}`, "aria-pressed": String(day === weddingDay),
    }, el("span", { class: "num" }, String(d)),
    entries.length ? el("small", { class: "count" }, String(entries.length)) : "",
    ...names);
    button.disabled = !entries.length;
    button.addEventListener("click", () => {
      weddingDay = day;
      drawWeddingCalendar();
      $("cal-day-panel").scrollIntoView({ behavior: "smooth", block: "start" });
    });
    cells.push(button);
  }
  $("wedding-calendar").replaceChildren(...cells);

  const families = new Set();
  let vendorDays = 0;
  for (const onDay of days.values()) {
    for (const [id, entry] of onDay) {
      families.add(id);
      vendorDays += entry.items.length;
    }
  }
  $("cal-about").textContent = families.size
    ? `${plural(families.size, "booking")} on ${plural(days.size, "day")} this month, `
      + `${plural(vendorDays, "vendor booking")} in all.`
    : "No bookings on any day of this month.";

  if (!weddingDay.startsWith(weddingMonth)) weddingDay = "";
  drawWeddingDay(weddingDay ? [...(days.get(weddingDay)?.values() || [])] : []);
}

function drawWeddingDay(entries) {
  const panel = $("cal-day-panel");
  panel.hidden = !weddingDay;
  if (!weddingDay) return;
  $("cal-day-title").textContent = `${niceDate(weddingDay)}: ${plural(entries.length, "booking")}`;
  if (!entries.length) {
    $("cal-day").replaceChildren(el("p", { class: "hint" }, "No bookings on this day now."));
    return;
  }
  const order = (entry) => CAL_STATUSES.indexOf(entry.booking.status);
  $("cal-day").replaceChildren(...entries.sort((a, b) => order(b) - order(a)).map(({ booking, items }) => {
    const vendors = el("ul", { class: "cal-vendors" }, ...items.map((item) =>
      el("li", {}, el("strong", {}, item.vendor_name), ` ${capital(item.category)}`)));
    const open = el("button", { type: "button", class: "secondary" }, "Open booking");
    open.addEventListener("click", () => openBookings("", booking.id));
    const wedding = booking.event_date === weddingDay
      ? "Wedding day" : `Wedding on ${niceDate(booking.event_date)}`;
    return el("article", { class: "booking cal-booking", "data-id": booking.id },
      el("h3", {},
        el("span", {}, familyName(booking)),
        el("span", { class: `status ${booking.status}` }, booking.status)),
      el("p", { class: "hint" }, `${booking.city}. ${wedding}.`),
      el("p", { class: "small" }, `Working this day: ${plural(items.length, "vendor")}`),
      vendors,
      open);
  }));
}

function moveWeddingMonth(by) {
  weddingMonth = shiftMonth(weddingMonth || monthOf(today()), by);
  drawWeddingCalendar();
}

$("cal-prev").addEventListener("click", () => moveWeddingMonth(-1));
$("cal-next").addEventListener("click", () => moveWeddingMonth(1));
$("cal-city").addEventListener("change", drawWeddingCalendar);
$("cal-status").addEventListener("change", drawWeddingCalendar);

function routeCalendar() {
  if (currentView() === "calendar") drawWeddingCalendar();
}

function forgetCalendar() {
  weddingMonth = "";
  weddingDay = "";
  $("cal-city").value = "";
  $("cal-status").value = "";
  $("wedding-calendar").replaceChildren();
  $("cal-day").replaceChildren();
  $("cal-day-panel").hidden = true;
}
