/* Admin page: dashboard, bookings, customers, vendors, blocked dates, reports. */
"use strict";

const STORED_KEY = "adminKey"; // sessionStorage: gone when the tab closes
const STORED_NAME = "adminName";
const VIEWS = ["dashboard", "bookings", "customers", "vendors", "reports"];

// Buttons offered for a booking in each status: [label, new status].
const ACTIONS = {
  pending: [["Confirm", "confirmed"], ["Cancel booking", "cancelled"]],
  confirmed: [["Mark completed", "completed"], ["Cancel booking", "cancelled"]],
  completed: [["Back to confirmed", "confirmed"], ["Cancel booking", "cancelled"]],
  cancelled: [["Reopen as pending", "pending"]],
};

let adminKey = sessionStorage.getItem(STORED_KEY) || "";
let dataRequest = 0; // newest request, so slower older ones are ignored
let blockedRequest = 0;
let records = null; // { bookings, months } once loaded
let allVendors = [];
let categories = [];
let cities = []; // every city we serve
let applications = []; // vendors waiting for approval
let statusFilter = ""; // "" shows every booking
let metric = "requests"; // what the trend chart shows
let highlight = ""; // booking opened from elsewhere on the page
let editorShows = ""; // the vendor whose values fill the edit form
let byPassword = false; // sign in with a username and password, not the key
let emailOn = false; // the server can email invoices
let emailTrouble = ""; // a booking whose email did not go

// Ask the server which way of signing in it offers.
const settled = api("/api/settings").then((settings) => {
  byPassword = Boolean(settings.admin_login);
  emailOn = Boolean(settings.email);
  if (!byPassword) return;
  $("user-field").hidden = false;
  $("key-label").textContent = "Password";
  $("login-hint").textContent =
    "You are signed out after 12 hours, or when you close the app or tab.";
}).catch(() => {});

const capital = (text) => text.charAt(0).toUpperCase() + text.slice(1);
const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;
const digits = (text) => text.replace(/\D/g, "");
const sum = (list, field) => list.reduce((all, item) => all + item[field], 0);
// Confirmed and completed bookings are the ones that earn.
const earns = (booking) => ["confirmed", "completed"].includes(booking.status);
const familyName = (booking) => (booking.erased ? "Details erased" : booking.customer_name);
const initial = (name) =>
  el("span", { class: "initial", "aria-hidden": "true" }, ([...name.trim()][0] || "?").toUpperCase());
const icon = (name) => el("span", { class: `ico i-${name}`, "aria-hidden": "true" });

/* ---------- days, counted as the server counts them ---------- */

const indiaDay = (moment) =>
  new Date(Date.parse(moment) + 5.5 * 3600 * 1000).toISOString().slice(0, 10);
const addDays = (day, count) =>
  new Date(Date.parse(`${day}T00:00:00Z`) + count * 86400000).toISOString().slice(0, 10);
const shortDay = (day) =>
  new Date(`${day}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
const monthName = (month) =>
  new Date(`${month}-01T00:00:00`).toLocaleDateString("en-IN", { month: "short", year: "numeric" });

function message(text) {
  const readable = text
    .replace("portfolio_url", "portfolio link")
    .replace(/\d{4}-\d{2}-\d{2}/g, (iso) => niceDate(iso));
  // A message that opens with a vendor's name keeps the name as typed.
  const startsWithName = / (is already|has not blocked|has already) /.test(readable);
  return startsWithName ? readable : capital(readable);
}

// Call an admin route. A refused key sends the founder back to sign in.
async function adminApi(path, { method = "GET", body } = {}) {
  const headers = { "X-Admin-Key": adminKey };
  if (body) headers["Content-Type"] = "application/json";
  try {
    return await api(`/api/admin${path}`, {
      method,
      headers,
      body: body && JSON.stringify(body),
    });
  } catch (error) {
    if (error.status === 401) {
      signOut(byPassword ? "Please sign in again." : "That key was not accepted.");
    }
    throw error;
  }
}

/* ---------- signing in and out ---------- */

async function signIn(key, name) {
  // Anything else cannot be sent in a request header.
  if (!/^[\x20-\x7e]+$/.test(key)) {
    signOut(key ? "That key was not accepted." : "Enter the admin key.");
    return;
  }
  adminKey = key;
  try {
    await adminApi("/bookings?status=pending");
  } catch (error) {
    if (error.status !== 401) signOut(error.message);
    return;
  }
  sessionStorage.setItem(STORED_KEY, key);
  if (name) sessionStorage.setItem(STORED_NAME, name);
  const who = capital(sessionStorage.getItem(STORED_NAME) || "admin");
  $("who-name").textContent = who;
  for (const id of ["who-initial", "top-initial"]) $(id).textContent = initial(who).textContent;
  $("view-login").hidden = true; // hidden first, so the browser offers to save
  $("signed-in").hidden = false;
  $("key").value = "";
  document.body.classList.add("in");
  $("top-actions").prepend($("install")); // the page header is out of sight now
  route();
}

// Swap a username and password for a session, then sign in with that.
async function signInByPassword(username, password) {
  if (!username || !password) {
    showError("err-key", "Enter your username and password.");
    return;
  }
  showError("err-key", "");
  try {
    const { session } = await api("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    await signIn(session, username);
  } catch (error) {
    showError("err-key", message(error.message));
  }
}

function signOut(reason = "") {
  adminKey = "";
  sessionStorage.removeItem(STORED_KEY);
  sessionStorage.removeItem(STORED_NAME);
  // Leave no customer details behind on screen.
  dataRequest += 1;
  blockedRequest += 1;
  records = null;
  allVendors = [];
  applications = [];
  highlight = "";
  emailTrouble = "";
  editorShows = "";
  for (const id of ["stats", "trend", "trend-table", "donut", "actions", "recent", "top-vendors",
    "bookings", "commission", "customers", "search-results", "vendor-list", "vendor",
    "vendor-city", "add-serves", "edit-serves", "applications", "blocked"]) {
    $(id).replaceChildren();
  }
  for (const id of ["greeting", "who-name", "who-initial", "top-initial", "customers-about",
    "search-about", "badge-pending", "badge-applications", "vendor-added", "edit-saved",
    "application-done"]) {
    $(id).textContent = "";
  }
  for (const id of ["badge-pending", "badge-applications", "bell-dot", "vendor-added",
    "edit-saved", "edit-vendor", "application-done"]) {
    $(id).hidden = true;
  }
  for (const id of ["add-vendor", "edit-vendor", "block"]) $(id).reset();
  for (const id of ["err-edit", "err-block", "err-vendor", "err-application"]) showError(id, "");
  $("search").value = "";
  for (const chip of $("status-filter").children) chip.textContent = capital(chip.dataset.status || "all");
  $("signed-in").hidden = true;
  $("view-login").hidden = false;
  document.body.classList.remove("in");
  document.querySelector("header.site").append($("install"));
  showError("app-error", "");
  showError("err-key", reason);
}

/* ---------- loading ---------- */

async function load() {
  const request = ++dataRequest;
  try {
    const [booked, listed, waiting, kinds, places] = await Promise.all([
      adminApi("/bookings"),
      adminApi("/vendors"), // includes hidden ones
      adminApi("/applications"),
      api("/api/categories"),
      api("/api/cities"),
    ]);
    if (request !== dataRequest) return;
    showError("app-error", "");
    records = { bookings: booked.bookings, months: booked.commission_by_month };
    allVendors = listed.vendors;
    categories = kinds.categories;
    applications = waiting.applications;
    cities = [...places.main, ...places.beyond, ...places.other];
    draw();
  } catch (error) {
    if (request === dataRequest && error.status !== 401) {
      showError("app-error", message(error.message));
    }
  }
}

function draw() {
  drawWaiting();
  drawDashboard();
  drawBookings();
  drawCustomers();
  drawVendors();
  drawApplications();
  drawCommission(records.months);
  if (!$("view-search").hidden) drawSearch();
}

// The badge, the bell and the counts on the filters.
function drawWaiting() {
  const count = (status) => records.bookings.filter((b) => !status || b.status === status).length;
  const waiting = count("pending");
  $("badge-pending").textContent = String(waiting);
  $("badge-pending").hidden = !waiting;
  $("bell-dot").hidden = !waiting;
  $("bell").setAttribute("aria-label", `${plural(waiting, "booking request")} waiting`);
  $("badge-applications").textContent = String(applications.length);
  $("badge-applications").hidden = !applications.length;
  for (const chip of $("status-filter").children) {
    const { status } = chip.dataset;
    chip.textContent = `${capital(status || "all")} (${count(status)})`;
  }
}

/* ---------- dashboard ---------- */

// The days chosen at the top, and the same number of days before them.
function chosenPeriod() {
  const days = Number($("period").value);
  if (!days) return { days, now: () => true, before: null };
  const start = addDays(today(), 1 - days);
  const earlier = addDays(start, -days);
  return {
    days,
    now: (day) => day >= start,
    before: (day) => day >= earlier && day < start,
  };
}

function figuresFor(people, within) {
  const asked = records.bookings.filter((b) => within(indiaDay(b.created_at)));
  const earned = asked.filter(earns);
  return {
    requests: asked.length,
    earned: earned.length,
    value: sum(earned, "total"),
    commission: sum(earned, "commission"),
    customers: people.filter((p) => within(indiaDay(p.first))).length,
    conversion: asked.length ? Math.round((earned.length / asked.length) * 100) : null,
  };
}

// "12% up" against the days before, only when there is something to compare.
function change(now, before, days, unit) {
  if (before === null || before === undefined || (unit === "%" && !before)) return [];
  const difference = unit === "points" ? now - before : Math.round(((now - before) / before) * 100);
  const arrow = ["↓ ", "", "↑ "][Math.sign(difference) + 1];
  const direction = ["down", "level", "up"][Math.sign(difference) + 1];
  const amount = `${Math.abs(difference)}${unit === "points" ? " points" : "%"}`;
  return [el("dd", { class: `delta ${direction}` }, `${arrow}${amount} on the ${days} days before`)];
}

function drawStats(people, period) {
  const now = figuresFor(people, period.now);
  const before = period.before && figuresFor(people, period.before);
  const compare = (field, unit = "%") =>
    change(now[field] ?? 0, before ? before[field] : null, period.days, unit);
  const hidden = allVendors.filter((v) => v.hidden).length;
  const cards = [
    ["bookings", "Booking value", rupees.format(now.value),
      `from ${plural(now.earned, "confirmed booking")}`, compare("value")],
    ["customers", "New customers", String(now.customers),
      `from ${plural(now.requests, "request")}`, compare("customers")],
    ["vendors", "Total vendors", String(allVendors.length),
      hidden ? `${hidden} hidden from families` : "all shown to families", []],
    ["rupee", "Platform revenue", rupees.format(now.commission),
      "your commission", compare("commission")],
    ["percent", "Booking conversion", now.conversion === null ? "None yet" : `${now.conversion}%`,
      `${now.earned} of ${plural(now.requests, "request")} confirmed`,
      now.conversion === null ? [] : compare("conversion", "points")],
  ];
  $("stats").replaceChildren(...cards.map(([picture, label, value, note, delta]) =>
    el("div", { class: "stat" },
      icon(picture),
      el("dt", {}, label),
      el("dd", { class: "figure" }, value),
      ...delta,
      el("dd", { class: "note" }, note))));
}

// One bucket per day, week or month, oldest first, ending today.
function buckets(days) {
  const end = today();
  if (days && days <= 30) {
    return {
      each: "day",
      list: Array.from({ length: days }, (_, i) => {
        const day = addDays(end, i - days + 1);
        return { from: day, to: day, label: shortDay(day) };
      }),
    };
  }
  if (days) {
    const start = addDays(end, 1 - days);
    const weeks = Math.ceil(days / 7);
    return {
      each: "week",
      list: Array.from({ length: weeks }, (_, i) => {
        const to = addDays(end, -7 * (weeks - 1 - i));
        const first = addDays(to, -6);
        const from = first < start ? start : first;
        return { from, to, label: shortDay(from) };
      }),
    };
  }
  // All time: from the first request, and never fewer than six months.
  const first = records.bookings.reduce((oldest, b) => {
    const month = indiaDay(b.created_at).slice(0, 7);
    return month < oldest ? month : oldest;
  }, end.slice(0, 7));
  const list = [];
  const month = new Date(`${end.slice(0, 7)}-01T00:00:00Z`);
  while (list.length < 6 || month.toISOString().slice(0, 7) >= first) {
    const name = month.toISOString().slice(0, 7);
    list.unshift({ from: `${name}-01`, to: `${name}-31`, label: monthName(name) });
    month.setUTCMonth(month.getUTCMonth() - 1);
  }
  return { each: "month", list };
}

const METRICS = {
  requests: {
    name: "Requests",
    about: (each) => `Requests received each ${each}.`,
    value: (asked) => asked.length,
    format: (value) => plural(value, "request"),
    axis: String,
    whole: true,
  },
  commission: {
    name: "Revenue",
    about: (each) => `Your commission on confirmed and completed bookings, by the ${each} they were asked for.`,
    value: (asked) => sum(asked.filter(earns), "commission"),
    format: (value) => rupees.format(value),
    axis: shortRupees,
    whole: true,
  },
  customers: {
    name: "New customers",
    about: (each) => `Families asking for the first time, each ${each}.`,
    value: (asked, joined) => joined.length,
    format: (value) => plural(value, "new customer"),
    axis: String,
    whole: true,
  },
};

function drawTrend(people) {
  const { each, list } = buckets(Number($("period").value));
  const shown = METRICS[metric];
  const inside = (moment, bucket) => {
    const day = indiaDay(moment);
    return day >= bucket.from && day <= bucket.to;
  };
  const points = list.map((bucket) => ({
    label: each === "week" ? `Week from ${bucket.label}` : bucket.label,
    short: bucket.label,
    value: shown.value(
      records.bookings.filter((b) => inside(b.created_at, bucket)),
      people.filter((p) => inside(p.first, bucket))),
  }));
  $("trend-about").textContent = shown.about(each);
  lineChart($("trend"), {
    points: points.map((p) => ({ label: p.short, value: p.value })),
    format: shown.format,
    axis: shown.axis,
    whole: shown.whole,
    name: `${shown.name} each ${each}`,
  });
  $("trend-table").replaceChildren(table(
    [capital(each), shown.name],
    points.map((p) => [p.label, metric === "commission" ? rupees.format(p.value) : String(p.value)])));
}

// Counted together in the chart.
const SMALL_SERVICES = ["mehendi", "honeymoon"];

// The picture shown beside a vendor of each service.
const THUMBNAILS = {
  photographer: "photography", caterer: "catering", decorator: "decor", venue: "venues",
  makeup: "makeup", entertainment: "entertainment", invites: "invites", mehendi: "mehendi",
  honeymoon: "honeymoon",
};

function drawDonut(period) {
  const items = records.bookings
    .filter((b) => b.status !== "cancelled" && period.now(indiaDay(b.created_at)))
    .flatMap((b) => b.items);
  if (!items.length) {
    $("donut").replaceChildren(el("p", { class: "hint" }, "No services asked for in this time."));
    return;
  }
  // A chart can tell eight colours apart, so the smaller services share one.
  const own = categories.filter((category) => !SMALL_SERVICES.includes(category));
  const asked = (match) => items.filter((item) => match(item.category)).length;
  donutChart($("donut"), [
    ...own.map((key) => ({ key, label: capital(key), value: asked((c) => c === key) })),
    { key: "more", label: "More services", value: asked((c) => SMALL_SERVICES.includes(c)) },
  ], items.length === 1 ? "service" : "services");
}

// The last day on which anything in the booking happens.
const lastDay = (booking) =>
  [booking.event_date, ...booking.items.map((item) => item.service_date)].sort().pop();

function drawActions() {
  const waiting = records.bookings.filter((b) => b.status === "pending");
  const soon = addDays(today(), 2);
  const actions = [
    ["inbox", "New booking requests", waiting.length, () => openBookings("pending")],
    ["clock", "Requests lapsing within 2 days",
      waiting.filter((b) => b.confirm_by && b.confirm_by <= soon).length,
      () => openBookings("pending")],
    ["check", "Weddings to mark completed",
      records.bookings.filter((b) => b.status === "confirmed" && lastDay(b) < today()).length,
      () => openBookings("confirmed")],
    ["hidden", "Vendors hidden from families",
      allVendors.filter((v) => v.hidden).length, () => go("vendors")],
    ["vendors", "Vendor applications to approve", applications.length, () => go("vendors")],
  ];
  $("actions").replaceChildren(...actions.map(([picture, label, count, open]) => {
    const button = el("button", { type: "button", class: count ? "" : "none" },
      icon(picture),
      el("span", { class: "what" }, label),
      el("span", { class: "count" }, String(count)),
      icon("chevron"));
    button.addEventListener("click", open);
    return el("li", {}, button);
  }));
}

function drawRecent() {
  const recent = records.bookings.slice(0, 5);
  if (!recent.length) {
    $("recent").replaceChildren(el("p", { class: "hint" }, "No bookings yet."));
    return;
  }
  $("recent").replaceChildren(table(
    ["#", "Customer", "Service", "Vendor", "Amount", "Status"],
    recent.map((booking) => {
      const open = el("button", {
        type: "button",
        class: "link",
        title: booking.id,
        "aria-label": `Open the booking of ${familyName(booking)}`,
      }, booking.id.slice(0, 6));
      open.addEventListener("click", () => openBookings("", booking.id));
      const [first, ...others] = booking.items;
      return [
        open,
        el("span", { class: "person" }, initial(familyName(booking)),
          el("span", { class: "long clamp", title: familyName(booking) }, familyName(booking))),
        capital(booking.items.map((item) => item.category).join(", ")),
        el("span", { title: booking.items.map((item) => item.vendor_name).join(", ") },
          el("span", { class: "long clamp" }, first.vendor_name),
          ...(others.length ? [el("span", { class: "more" }, `and ${others.length} more`)] : [])),
        el("span", { class: "amount" }, rupees.format(booking.total)),
        el("span", { class: `status ${booking.status}` }, booking.status),
      ];
    })));
}

function drawTopVendors(period) {
  const earned = new Map();
  for (const booking of records.bookings) {
    if (!earns(booking) || !period.now(indiaDay(booking.created_at))) continue;
    for (const item of booking.items) {
      const vendor = earned.get(item.vendor_id)
        || { id: item.vendor_id, name: item.vendor_name, category: item.category, count: 0, value: 0 };
      vendor.count += 1;
      vendor.value += item.price;
      earned.set(item.vendor_id, vendor);
    }
  }
  const best = [...earned.values()].sort((a, b) => b.value - a.value).slice(0, 5);
  if (!best.length) {
    $("top-vendors").replaceChildren(
      el("p", { class: "hint" }, "Vendors appear here once a booking is confirmed."));
    return;
  }
  $("top-vendors").replaceChildren(el("ol", { class: "ranking" }, ...best.map((vendor, i) => {
    const rating = allVendors.find((v) => v.id === vendor.id)?.rating;
    return el("li", {},
      el("span", { class: "rank" }, String(i + 1)),
      el("img", {
        src: `/static/photos/${THUMBNAILS[vendor.category] || "venues"}.jpg`,
        alt: "", width: 44, height: 44,
      }),
      el("div", {},
        el("strong", { class: "clamp", title: vendor.name }, vendor.name),
        el("span", {}, `${rating ? `★ ${rating.toFixed(1)}` : "Not rated"} (${plural(vendor.count, "booking")})`)),
      el("span", { class: "amount" }, rupees.format(vendor.value)));
  })));
}

function drawDashboard() {
  const hour = new Date().getHours();
  const part = hour < 12 ? "Morning" : hour < 17 ? "Afternoon" : "Evening";
  $("greeting").textContent = `Good ${part}, ${$("who-name").textContent} 👋`;
  const people = customersFrom(records.bookings);
  const period = chosenPeriod();
  drawStats(people, period);
  drawTrend(people);
  drawDonut(period);
  drawActions();
  drawRecent();
  drawTopVendors(period);
}

/* ---------- customers ---------- */

// One entry for each phone number, the newest request first.
function customersFrom(bookings) {
  const people = new Map();
  for (const booking of [...bookings].reverse()) { // oldest first
    if (booking.erased) continue;
    const number = digits(booking.customer_phone).slice(-10);
    const person = people.get(number)
      || { requests: 0, value: 0, first: booking.created_at };
    person.name = booking.customer_name;
    person.phone = booking.customer_phone;
    person.city = booking.city;
    person.last = booking.created_at;
    person.latest = booking.id;
    person.requests += 1;
    if (earns(booking)) person.value += booking.total;
    people.set(number, person);
  }
  return [...people.values()].sort((a, b) => Date.parse(b.last) - Date.parse(a.last));
}

const phoneLink = (phone) =>
  el("a", { href: `tel:${phone.replace(/[ -]/g, "")}` }, phone);

function drawCustomers() {
  const people = customersFrom(records.bookings);
  const erased = records.bookings.filter((b) => b.erased).length;
  $("customers-about").textContent = "Everyone who has asked for a booking, one line for each phone number."
    + (erased ? ` ${plural(erased, "booking")} with erased details ${erased === 1 ? "is" : "are"} not listed.` : "");
  if (!people.length) {
    $("customers").replaceChildren(el("p", { class: "hint" }, "No customers yet."));
    return;
  }
  $("customers").replaceChildren(table(
    ["Customer", "Phone", "Requests", "Confirmed value", "Last request"],
    people.map((person) => {
      const open = el("button", { type: "button", class: "link long" }, person.name);
      open.addEventListener("click", () => openBookings("", person.latest));
      return [
        el("span", { class: "person" }, initial(person.name), open),
        phoneLink(person.phone),
        String(person.requests),
        el("span", { class: "amount" }, rupees.format(person.value)),
        niceDate(indiaDay(person.last)),
      ];
    })));
}

/* ---------- tables ---------- */

// data-label names the value when narrow screens stack the cells.
function table(headings, rows) {
  return el("div", { class: "table-box" },
    el("table", {},
      el("thead", {}, el("tr", {}, ...headings.map((heading) => el("th", {}, heading)))),
      el("tbody", {}, ...rows.map((row) =>
        el("tr", {}, ...row.map((value, i) =>
          el("td", { "data-label": headings[i] }, value)))))));
}

function drawCommission(months) {
  if (!months.length) {
    $("commission").replaceChildren(
      el("p", { class: "hint" }, "Nothing yet. Confirmed and completed bookings count here."));
    return;
  }
  $("commission").replaceChildren(table(
    ["Month", "Bookings", "Value", "Commission"],
    months.map((m) => [monthName(m.month), String(m.bookings),
      rupees.format(m.total), rupees.format(m.commission)])));
}

/* ---------- bookings ---------- */

function drawBookings() {
  const shown = records.bookings.filter((b) => !statusFilter || b.status === statusFilter);
  $("bookings").replaceChildren(
    ...(shown.length
      ? shown.map(bookingCard)
      : [el("p", { class: "hint" }, "No bookings to show.")]),
  );
}

function setFilter(status) {
  statusFilter = status;
  for (const chip of $("status-filter").children) {
    chip.setAttribute("aria-pressed", String(chip.dataset.status === status));
  }
}

// Go to the bookings, filtered, and to one booking in particular if given.
function openBookings(status, id = "") {
  setFilter(status);
  go("bookings", id);
}

function bookingCard(booking) {
  const error = el("p", { class: "error", role: "alert" });
  error.hidden = true;
  // With the family's details erased there is nobody to confirm with.
  const open = ACTIONS[booking.status]
    .filter(([, status]) => !booking.erased || !["pending", "confirmed"].includes(status));
  const buttons = open.map(([label, status]) => {
    // The usual next step stands out.
    const next = status === "confirmed" && booking.status === "pending"
      || status === "completed";
    const button = el("button", { type: "button", class: next ? "primary" : "secondary" }, label);
    button.addEventListener("click", () => changeStatus(booking, status, buttons, error));
    return button;
  });
  const created = new Date(booking.created_at).toLocaleString("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
  });
  // Only once a booking is over: until then we need to reach the family.
  if (!booking.erased && ["completed", "cancelled"].includes(booking.status)) {
    const erase = el("button", { type: "button", class: "secondary" }, "Erase family details");
    erase.addEventListener("click", () => eraseDetails(booking, erase, error));
    buttons.push(erase);
  }
  let waiting = "";
  if (booking.confirm_by) waiting = `Lapses if not confirmed by ${niceDate(booking.confirm_by)}`;
  if (booking.lapsed) waiting = "Lapsed: it was not confirmed in time";
  const phone = booking.erased ? "Family details erased" : phoneLink(booking.customer_phone);
  const email = booking.erased ? "" : booking.customer_email || "";
  const mailed = booking.emailed_at
    ? `${booking.emailed_kind === "invoice" ? "Invoice" : "Pro forma invoice"} emailed ${
      niceDate(indiaDay(booking.emailed_at))}`
    : "No email has been sent";
  if (email && emailOn && booking.status !== "cancelled") {
    const send = el("button", { type: "button", class: "secondary" }, "Email invoice");
    send.addEventListener("click", () => emailInvoice(booking, send, error));
    buttons.push(send);
  }
  if (booking.id === emailTrouble) {
    error.textContent = "Confirmed, but the invoice email did not go. Try Email invoice.";
    error.hidden = false;
  }

  return el("article", {
    class: booking.id === highlight ? "booking found" : "booking",
    "data-id": booking.id,
  },
  el("h3", {},
    el("span", {}, booking.customer_name),
    el("span", { class: `status ${booking.status}` }, booking.status)),
  el("p", {}, phone,
    booking.phone_verified && !booking.erased ? " (number checked by code)" : ""),
  ...(email ? [
    el("p", { class: "email" }, el("a", { href: `mailto:${encodeURIComponent(email).replace("%40", "@")}` }, email)),
    el("p", { class: "small" }, mailed),
  ] : []),
  ...(waiting ? [el("p", { class: "small waiting" }, waiting)] : []),
  el("p", { class: "when-where" }, `Wedding in ${booking.city} on ${niceDate(booking.event_date)}`
      + (booking.guests ? `, ${plural(booking.guests, "guest")}` : "")),
  el("p", { class: "small" }, `Booking ID ${booking.id}, requested ${created}`),
  el("ul", { class: "lines" }, ...booking.items.map((item) =>
    el("li", {},
      el("span", { class: "what" }, item.vendor_name),
      el("span", { class: "amount" }, rupees.format(item.price)),
      el("span", { class: "when" }, `${item.category}, ${niceDate(item.service_date)}`),
      ...(item.vendor_phone
        ? [el("span", { class: "vendor-phone" }, "Vendor: ", phoneLink(item.vendor_phone))] : []),
    ))),
  el("p", { class: "money" },
    `Total ${rupees.format(booking.total)}, commission ${rupees.format(booking.commission)}`),
  el("div", { class: "actions" }, ...buttons),
  error,
  );
}

async function changeStatus(booking, status, buttons, errorLine) {
  if (status === "cancelled" && !window.confirm(
    `Cancel the booking for ${booking.customer_name}? Its vendor dates become free.`)) {
    return;
  }
  errorLine.hidden = true;
  for (const button of buttons) button.disabled = true;
  try {
    const reply = await adminApi(`/bookings/${encodeURIComponent(booking.id)}/status`, {
      method: "POST",
      body: { status },
    });
    emailTrouble = reply.email_sent === false ? booking.id : "";
    await load();
  } catch (error) {
    errorLine.textContent = message(error.message);
    errorLine.hidden = false;
    for (const button of buttons) button.disabled = false;
  }
}

async function emailInvoice(booking, button, errorLine) {
  errorLine.hidden = true;
  button.disabled = true;
  button.textContent = "Sending…";
  try {
    await adminApi(`/bookings/${encodeURIComponent(booking.id)}/email`, { method: "POST" });
    emailTrouble = "";
    await load();
  } catch (error) {
    errorLine.textContent = message(error.message);
    errorLine.hidden = false;
    button.disabled = false;
    button.textContent = "Email invoice";
  }
}

async function eraseDetails(booking, button, errorLine) {
  if (!window.confirm(`Erase the name, phone and email of ${booking.customer_name}? ${
    booking.customer_email ? "Also delete the emails to them from your mailbox. " : ""}`
    + "This cannot be undone, and the booking cannot be reopened.")) {
    return;
  }
  button.disabled = true;
  try {
    await adminApi(`/bookings/${encodeURIComponent(booking.id)}/erase`, { method: "POST" });
    await load();
  } catch (error) {
    errorLine.textContent = message(error.message);
    errorLine.hidden = false;
    button.disabled = false;
  }
}

/* ---------- vendors ---------- */

const cityBoxes = (ticked) => cities.map((city) => {
  const box = el("input", { type: "checkbox", value: city });
  box.checked = ticked.includes(city);
  return el("label", {}, box, city);
});
const tickedIn = (id) => [...$(id).querySelectorAll("input:checked")].map((input) => input.value);
const ratingText = (rating) => (rating ? `rated ${rating.toFixed(1)}` : "not rated yet");

function drawVendors() {
  const category = $("category").value;
  $("category").replaceChildren(
    el("option", { value: "" }, "Choose a category"),
    ...categories.map((name) => el("option", { value: name }, capital(name))),
  );
  $("category").value = category;

  const base = $("vendor-city").value;
  $("vendor-city").replaceChildren(el("option", { value: "" }, "Choose a city"),
    ...cities.map((city) => el("option", { value: city }, city)));
  $("vendor-city").value = base;
  if (!$("add-serves").children.length) $("add-serves").replaceChildren(...cityBoxes([]));

  const chosen = $("vendor").value;
  $("vendor").replaceChildren(
    el("option", { value: "" }, "Choose a vendor"),
    ...categories.map((name) =>
      el("optgroup", { label: capital(name) },
        ...allVendors.filter((v) => v.category === name)
          .map((v) => el("option", { value: v.id },
            `${v.name} (${v.city})${v.hidden ? " - hidden" : ""}`)))),
  );
  $("vendor").value = chosen;
  drawVendorList();
  drawEditor();
  if (currentView() === "vendors") loadBlocked();
}

// Put one vendor into the "Change a vendor" form.
function manageVendor(id) {
  $("vendor").value = id;
  $("vendor").dispatchEvent(new Event("change"));
  $("manage").scrollIntoView({ block: "start" });
  $("vendor").focus({ preventScroll: true });
}

function drawVendorList() {
  if (!allVendors.length) {
    $("vendor-list").replaceChildren(el("li", { class: "hint" }, "No vendors yet. Add the first one."));
    return;
  }
  $("vendor-list").replaceChildren(...allVendors.map((vendor) => {
    const manage = el("button", {
      type: "button",
      class: "secondary",
      "aria-label": `Manage ${vendor.name}`,
    }, "Manage");
    manage.addEventListener("click", () => manageVendor(vendor.id));
    return el("li", {},
      el("div", {},
        el("strong", {}, vendor.name),
        el("span", {}, `${capital(vendor.category)} in ${vendor.city}, ${ratingText(vendor.rating)}`),
        ...(vendor.serves.length > 1
          ? [el("span", {}, `Serves ${vendor.serves.length} cities`)] : []),
        ...(vendor.phone ? [el("span", {}, phoneLink(vendor.phone))] : []),
        ...(vendor.hidden ? [el("span", { class: "status cancelled" }, "hidden")] : []),
      ),
      el("span", { class: "amount" }, rupees.format(vendor.price)),
      manage,
    );
  }));
}

async function addVendor(event) {
  event.preventDefault();
  const fields = ["name", "category", "city", "phone", "email", "price", "rating",
    "portfolio_url", "vendor"];
  for (const field of fields) showError(`err-${field}`, "");
  $("vendor-added").hidden = true;

  // An empty number box is sent as null, so the server explains what is needed.
  const number = (id) => ($(id).value === "" ? null : Number($(id).value));
  const button = event.submitter;
  button.disabled = true;
  try {
    const vendor = await adminApi("/vendors", {
      method: "POST",
      body: {
        name: $("name").value,
        category: $("category").value,
        city: $("vendor-city").value,
        serves: tickedIn("add-serves"),
        phone: $("vendor-phone").value,
        email: $("vendor-email").value,
        price: number("price"),
        rating: number("rating"),
        portfolio_url: $("portfolio_url").value,
      },
    });
    $("add-vendor").reset();
    $("vendor-added").textContent = `Added ${vendor.name}. Families can see them now.`;
    $("vendor-added").hidden = false;
    await load();
  } catch (error) {
    // API messages start with the field they are about.
    const first = error.message.split(" ")[0];
    const field = fields.includes(first) && first !== "vendor" ? first : "vendor";
    showError(`err-${field}`, message(error.message));
  } finally {
    button.disabled = false;
  }
}

/* ---------- changing a vendor ---------- */

const chosenVendor = () => allVendors.find((v) => v.id === $("vendor").value);

function drawEditor() {
  const vendor = chosenVendor();
  $("edit-vendor").hidden = !vendor;
  // Fresh data with nothing new must not wipe what is being typed.
  const shows = vendor ? JSON.stringify(vendor) : "";
  if (shows === editorShows) return;
  editorShows = shows;
  showError("err-edit", "");
  if (!vendor) return;
  $("edit-price").value = vendor.price;
  $("edit-rating").value = vendor.rating;
  $("edit-link").value = vendor.portfolio_url || "";
  $("edit-phone").value = vendor.phone || "";
  $("edit-email").value = vendor.email || "";
  $("edit-serves-box").hidden = vendor.category === "venue";
  $("edit-serves").replaceChildren(...cityBoxes(vendor.serves));
  $("toggle-hidden").textContent = vendor.hidden
    ? "Show to families again"
    : "Hide from families";
}

async function saveVendor(changes, button, done) {
  const vendor = chosenVendor();
  showError("err-edit", "");
  $("edit-saved").hidden = true;
  button.disabled = true;
  try {
    await adminApi(`/vendors/${vendor.id}`, { method: "PATCH", body: changes });
    editorShows = ""; // show what the server now holds
    await load();
    $("edit-saved").textContent = done;
    $("edit-saved").hidden = false;
  } catch (error) {
    showError("err-edit", message(error.message));
  } finally {
    button.disabled = false;
  }
}

/* ---------- vendors who registered themselves ---------- */

function applicationCard(application) {
  const rating = el("input", {
    type: "number", min: "0", max: "5", step: "0.1", inputmode: "decimal",
    placeholder: "Not rated",
  });
  const approve = el("button", { type: "button", class: "primary" }, "Approve and list");
  const reject = el("button", { type: "button", class: "secondary" }, "Reject");
  approve.addEventListener("click", () => decide(application, [approve, reject], () =>
    adminApi(`/applications/${application.id}/approve`, {
      method: "POST",
      body: { rating: Number(rating.value || 0) },
    }), `${application.name} is now listed.`));
  reject.addEventListener("click", () => {
    if (!window.confirm(`Reject ${application.name}? Their details are deleted.`)) return;
    decide(application, [approve, reject],
      () => adminApi(`/applications/${application.id}`, { method: "DELETE" }),
      `${application.name} was rejected and their details deleted.`);
  });
  const applied = new Date(application.created_at).toLocaleDateString("en-IN", { dateStyle: "medium" });
  const link = /^https?:\/\//.test(application.portfolio_url || "")
    ? [el("p", {}, el("a", {
      href: application.portfolio_url, target: "_blank", rel: "noopener noreferrer",
    }, "See their work"))] : [];

  return el("article", { class: "booking application", "data-id": application.id },
    el("h3", {}, el("span", {}, application.name)),
    el("p", {}, `${capital(application.category)} in ${application.city}, from `
      + rupees.format(application.price)),
    el("p", { class: "small" }, `Serves ${application.serves.join(", ")}`),
    ...(application.about ? [el("p", {}, application.about)] : []),
    ...link,
    el("p", {}, `${application.contact_name}, `, phoneLink(application.phone),
      application.phone_verified ? " (number checked by code)" : ""),
    // Applications made before email was asked for have none.
    ...(application.email ? [el("p", { class: "email" },
      el("a", { href: `mailto:${encodeURIComponent(application.email).replace("%40", "@")}` },
        application.email))] : []),
    el("p", { class: "small" }, `Applied ${applied}, agreed to `
      + `${application.commission_percent}% commission`),
    el("label", { class: "rate" }, "Your rating, 0 to 5 (optional)", rating),
    el("div", { class: "actions" }, approve, reject),
  );
}

function drawApplications() {
  $("applications").replaceChildren(...(applications.length
    ? applications.map(applicationCard)
    : [el("p", { class: "hint" }, "No applications waiting.")]));
}

async function decide(application, buttons, call, done) {
  showError("err-application", "");
  $("application-done").hidden = true;
  for (const button of buttons) button.disabled = true;
  try {
    await call();
    await load();
    $("application-done").textContent = done;
    $("application-done").hidden = false;
  } catch (error) {
    showError("err-application", message(error.message));
    for (const button of buttons) button.disabled = false;
  }
}

/* ---------- blocked dates ---------- */

async function loadBlocked() {
  const request = ++blockedRequest;
  const id = $("vendor").value;
  if (!id) {
    $("blocked").replaceChildren();
    return;
  }
  try {
    const data = await adminApi(`/vendors/${id}/blackouts`);
    if (request === blockedRequest) drawBlocked(id, data.blocked_dates);
  } catch (error) {
    if (request === blockedRequest) showError("err-block", message(error.message));
  }
}

function drawBlocked(id, days) {
  if (!days.length) {
    $("blocked").replaceChildren(el("p", { class: "hint" }, "No upcoming blocked dates."));
    return;
  }
  $("blocked").replaceChildren(el("ul", { class: "lines" }, ...days.map((day) => {
    const button = el("button", {
      type: "button",
      class: "link",
      "aria-label": `Unblock ${niceDate(day)}`,
    }, "Unblock");
    button.addEventListener("click", () => unblock(id, day, button));
    return el("li", { "data-day": day }, el("span", { class: "what" }, niceDate(day)), button);
  })));
}

async function block(event) {
  event.preventDefault();
  showError("err-block", "");
  const id = $("vendor").value;
  const day = $("block-date").value;
  if (!id || !day) {
    showError("err-block", id ? "Choose a date." : "Choose a vendor first.");
    return;
  }
  const button = event.submitter;
  button.disabled = true;
  try {
    const data = await adminApi(`/vendors/${id}/blackouts`, {
      method: "POST",
      body: { dates: [day] },
    });
    $("block-date").value = "";
    if ($("vendor").value === id) drawBlocked(id, data.blocked_dates);
  } catch (error) {
    showError("err-block", message(error.message.replace(/^dates /, "the date ")));
  } finally {
    button.disabled = false;
  }
}

async function unblock(id, day, button) {
  showError("err-block", "");
  button.disabled = true;
  try {
    const data = await adminApi(`/vendors/${id}/blackouts/${day}`, { method: "DELETE" });
    if ($("vendor").value === id) drawBlocked(id, data.blocked_dates);
  } catch (error) {
    showError("err-block", message(error.message));
    button.disabled = false;
  }
}

/* ---------- search ---------- */

function drawSearch() {
  const words = $("search").value.trim().toLowerCase();
  if (!words || !records) return;
  const has = (...texts) => texts.some((text) => text.toLowerCase().includes(words));
  // Three digits or more also look inside phone numbers, however they were typed.
  const number = /^[\d +()-]+$/.test(words) && digits(words).length >= 3 ? digits(words) : "";
  const phoneHas = (phone) => Boolean(number) && digits(phone).includes(number);

  const groups = [
    ["Bookings", records.bookings.filter((b) =>
      has(familyName(b), b.city, b.id, b.customer_email || "",
        ...b.items.map((item) => item.vendor_name))
        || (!b.erased && phoneHas(b.customer_phone)))
      .map((b) => [familyName(b),
        `${b.city}, ${niceDate(b.event_date)}, ${rupees.format(b.total)}, ${b.status}`,
        () => openBookings("", b.id)])],
    ["Customers", customersFrom(records.bookings).filter((p) => has(p.name) || phoneHas(p.phone))
      .map((p) => [p.name, `${p.phone}, ${plural(p.requests, "request")}`,
        () => openBookings("", p.latest)])],
    ["Vendors", allVendors.filter((v) => has(v.name, v.city, v.category))
      .map((v) => [v.name, `${capital(v.category)} in ${v.city}${v.hidden ? ", hidden" : ""}`,
        () => {
          go("vendors");
          manageVendor(v.id);
        }])],
  ];
  const found = groups.reduce((all, [, list]) => all + list.length, 0);
  $("search-about").textContent = found ? `${plural(found, "result")}.` : "Nothing matches.";
  $("search-results").replaceChildren(...groups.filter(([, list]) => list.length).map(([title, list]) =>
    el("div", { class: "panel" },
      el("h2", {}, title),
      el("ul", { class: "found-list" }, ...list.slice(0, 8).map(([name, detail, open]) => {
        const button = el("button", { type: "button" },
          el("strong", {}, name), el("span", {}, detail));
        button.addEventListener("click", open);
        return el("li", {}, button);
      })),
      ...(list.length > 8
        ? [el("p", { class: "hint small" }, `and ${list.length - 8} more: type more to narrow them down.`)]
        : []))));
}

function search() {
  const searching = Boolean($("search").value.trim());
  showView(searching ? "search" : currentView());
  if (searching) drawSearch();
  else if (records) drawDashboard(); // the chart needs the width it now has
}

/* ---------- views ---------- */

function currentView() {
  const name = location.hash.slice(1);
  return VIEWS.includes(name) ? name : "dashboard";
}

function showView(shown) {
  for (const name of [...VIEWS, "search"]) {
    $(`view-${name}`).hidden = name !== shown;
    $(`tab-${name}`)?.setAttribute("aria-current", name === shown ? "page" : "false");
  }
}

function route(found = "") {
  if (!adminKey) return;
  highlight = typeof found === "string" ? found : "";
  $("search").value = "";
  showView(currentView());
  showError("app-error", "");
  window.scrollTo(0, 0);
  $("block-date").min = today();
  if (records) draw(); // what we have, at once; fresh figures follow
  document.querySelector(".booking.found")?.scrollIntoView({ block: "center" });
  load();
}

// Change view now, not after the browser reports the new address.
function go(view, found = "") {
  history.pushState(null, "", `#${view}`);
  route(found);
}

$("login").addEventListener("submit", async (event) => {
  event.preventDefault();
  await settled;
  if (byPassword) signInByPassword($("username").value.trim(), $("key").value);
  else signIn($("key").value.trim());
});
$("sign-out").addEventListener("click", () => signOut());
for (const chip of $("status-filter").children) {
  chip.addEventListener("click", () => {
    highlight = "";
    setFilter(chip.dataset.status);
    if (records) drawBookings();
    load();
  });
}
for (const button of $("metric").children) {
  button.addEventListener("click", () => {
    metric = button.dataset.metric;
    for (const other of $("metric").children) {
      other.setAttribute("aria-pressed", String(other === button));
    }
    if (records) drawTrend(customersFrom(records.bookings));
  });
}
$("period").addEventListener("change", () => records && drawDashboard());
$("refresh").addEventListener("click", load);
$("search").addEventListener("input", search);
// The longer hint does not fit a phone.
if (window.matchMedia("(max-width: 599px)").matches) $("search").placeholder = "Search";
$("bell").addEventListener("click", () => openBookings("pending"));
$("quick-requests").addEventListener("click", () => openBookings("pending"));
$("quick-reports").addEventListener("click", () => go("reports"));
$("quick-add").addEventListener("click", () => {
  go("vendors");
  $("name").focus();
});
$("quick-block").addEventListener("click", () => {
  go("vendors");
  $("manage").scrollIntoView({ block: "start" });
  $("vendor").focus({ preventScroll: true });
});
$("add-vendor").addEventListener("submit", addVendor);
$("block").addEventListener("submit", block);
$("edit-vendor").addEventListener("submit", (event) => {
  event.preventDefault();
  const number = (id) => ($(id).value === "" ? null : Number($(id).value));
  saveVendor({
    price: number("edit-price"),
    rating: number("edit-rating"),
    portfolio_url: $("edit-link").value,
    phone: $("edit-phone").value,
    email: $("edit-email").value,
    ...($("edit-serves-box").hidden ? {} : { serves: tickedIn("edit-serves") }),
  }, event.submitter, "Saved.");
});
$("toggle-hidden").addEventListener("click", () => {
  const hide = !chosenVendor().hidden;
  saveVendor({ hidden: hide }, $("toggle-hidden"),
    hide ? "Hidden: families no longer see this vendor." : "Families can see this vendor again.");
});
$("vendor").addEventListener("change", () => {
  showError("err-block", "");
  $("edit-saved").hidden = true;
  $("blocked").replaceChildren();
  drawEditor();
  loadBlocked();
});
window.addEventListener("hashchange", () => route());

// The trend chart is drawn to fit: draw it again when its width changes.
let trendWidth = 0;
new ResizeObserver(([entry]) => {
  const width = Math.round(entry.contentRect.width);
  if (!width || width === trendWidth) return;
  trendWidth = width;
  if (records) requestAnimationFrame(() => records && drawTrend(customersFrom(records.bookings)));
}).observe($("trend"));

if (adminKey) signIn(adminKey);
else signOut();
