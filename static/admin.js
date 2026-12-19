/* Admin page: dashboard, bookings, customers, vendors, blocked dates, reports.
   Money received and invoices are in admin-money.js; paying vendors, GST and
   settings are in admin-share.js. */
"use strict";

const STORED_KEY = "adminKey"; // sessionStorage: gone when the tab closes
const STORED_NAME = "adminName";
const VIEWS = ["dashboard", "mywork", "bookings", "enquiries", "calendar", "payments", "payouts", "customers", "applications", "vendors",
  "availability", "performance", "reviews", "disputes", "support", "reminders", "requests", "pricing",
  "promotions", "catalogue", "content", "reports", "activity", "settings", "newbooking"];
const SUB_VIEWS = ["invoice", "receipt", "manage", "daysheet"]; // pages about one booking, with no tab
// What someone who only handles bookings may not open.
const MONEY_VIEWS = ["payments", "payouts", "reminders", "requests", "applications", "performance", "reviews",
  "disputes", "support", "pricing", "promotions", "catalogue", "content", "reports", "activity",
  "settings", "invoice", "receipt"];
const OWNER_VIEWS = ["pricing", "promotions", "catalogue", "activity", "settings"];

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
let myRole = "owner"; // "owner", "manager" or "bookings"
let waitingReviews = 0;
let allReviews = []; // for each vendor's stars

const canMoney = () => myRole !== "bookings";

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
const sum = (list, field) => list.reduce((all, item) => all + (item[field] || 0), 0);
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
  let me;
  try {
    me = await adminApi("/me");
  } catch (error) {
    if (error.status !== 401) signOut(error.message);
    return;
  }
  sessionStorage.setItem(STORED_KEY, key);
  if (name) sessionStorage.setItem(STORED_NAME, name);
  myRole = me.role;
  myId = me.me;
  teamPeople = me.team;
  document.body.dataset.role = myRole;
  $("who-role").textContent = ROLE_NAMES[myRole];
  $("vendor-panel-title").textContent = canMoney() ? "Change a vendor" : "Choose a vendor";
  const who = capital(me.role === "owner"
    ? sessionStorage.getItem(STORED_NAME) || "admin" : me.name);
  $("who-name").textContent = who;
  for (const id of ["who-initial", "top-initial"]) $(id).textContent = initial(who).textContent;
  const loginStage = $("view-login");
  const showShell = () => {
    loginStage.hidden = true; // hidden first, so the browser offers to save
    delete loginStage.dataset.takeover;
    $("signed-in").hidden = false;
    $("key").value = "";
    document.body.classList.add("in");
    $("top-actions").prepend($("install")); // the page header is out of sight now
    route();
  };
  if (!loginStage.hidden && window.AuthFlow && loginStage.dataset.takeover !== "1") {
    loginStage.dataset.takeover = "1";
    const cardName = $("admin-card-name");
    const cardHandle = $("admin-card-handle");
    const cardInit = $("admin-card-initials");
    const wt = $("admin-welcome-title");
    const ws = $("admin-welcome-sub");
    if (cardName) cardName.textContent = who;
    if (cardHandle) cardHandle.textContent = `${ROLE_NAMES[myRole]} · Signed in`;
    if (cardInit) cardInit.textContent = initial(who).textContent;
    if (wt) wt.textContent = `Welcome back, ${who}`;
    if (ws) ws.textContent = "Opening your Vihara workspace…";
    await window.AuthFlow.takeover(loginStage, { particles: true });
    setTimeout(showShell, 650);
  } else {
    showShell();
  }
}

// A device that typed a sign-in code keeps a signed note, for 30 days.
const deviceNote = (username) => localStorage.getItem(`adminDevice:${username.toLowerCase()}`) || "";
let codeFor = null; // { pending, username } while a code is awaited

// Swap a username and password for a session, then sign in with that.
async function signInByPassword(username, password) {
  if (!username || !password) {
    showError("err-key", "Enter your username and password.");
    return;
  }
  showError("err-key", "");
  try {
    const reply = await api("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password, device: deviceNote(username) }),
    });
    if (reply.needs_code) {
      askForCode(reply, username);
      return;
    }
    await signIn(reply.session, username);
  } catch (error) {
    showError("err-key", message(error.message));
    if (window.AuthFlow) window.AuthFlow.shake($("login"));
  }
}

// The second step: a code sent to the phone on file.
function askForCode(reply, username) {
  codeFor = { pending: reply.pending, username };
  $("code-sent").textContent = `We sent a code to the phone ending ${reply.phone_end}.`;
  showError("err-sign-in-code", "");
  $("sign-in-code").value = "";
  if (window.AuthFlow) {
    window.AuthFlow.resetOtpBoxes($("view-login"));
    window.AuthFlow.stepChange($("view-login"), $("login"), $("login-code")).then(() => {
      if (adminRenderOtp) adminRenderOtp();
      $("sign-in-code").focus();
    });
  } else {
    $("login").hidden = true;
    $("login-code").hidden = false;
    $("sign-in-code").focus();
  }
}

function leaveCodeStep() {
  codeFor = null;
  $("key").value = "";
  if (window.AuthFlow) {
    window.AuthFlow.resetOtpBoxes($("view-login"));
    window.AuthFlow.stepChange($("view-login"), $("login-code"), $("login"));
  } else {
    $("login-code").hidden = true;
    $("login").hidden = false;
  }
}

async function sendCode(event) {
  event.preventDefault();
  const code = $("sign-in-code").value.trim();
  if (!/^[0-9]{4,10}$/.test(code)) {
    showError("err-sign-in-code", "Enter the digits from the SMS.");
    if (window.AuthFlow) {
      $("admin-otp-row").setAttribute("data-wrong", "");
      window.AuthFlow.shake($("admin-otp-row"));
    }
    return;
  }
  const button = event.submitter;
  button.disabled = true;
  showError("err-sign-in-code", "");
  $("admin-otp-row")?.removeAttribute("data-wrong");
  try {
    const reply = await api("/api/login/code", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pending: codeFor.pending, code }),
    });
    localStorage.setItem(`adminDevice:${codeFor.username.toLowerCase()}`, reply.device);
    const { username } = codeFor;
    if (window.AuthFlow) await window.AuthFlow.otpSuccess($("view-login"));
    codeFor = null;
    $("login-code").hidden = true;
    $("login").hidden = false;
    await signIn(reply.session, username);
  } catch (error) {
    if (error.status === 401 && /lapsed/.test(error.message)) {
      leaveCodeStep();
      showError("err-key", message(error.message));
    } else {
      showError("err-sign-in-code", message(error.message));
      if (window.AuthFlow) {
        $("admin-otp-row")?.setAttribute("data-wrong", "");
        window.AuthFlow.shake($("admin-otp-row"));
      }
    }
  } finally {
    button.disabled = false;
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
  extrasFor = "";
  forgetMoney();
  forgetShare();
  forgetOffice();
  forgetSite();
  forgetExtra();
  myRole = "owner";
  waitingReviews = 0;
  delete document.body.dataset.role;
  for (const id of ["stats", "trend", "trend-table", "by-service", "actions", "recent", "top-vendors",
    "bookings", "commission", "customers", "search-results", "vendor-list", "vendor",
    "vendor-city", "add-serves", "edit-serves", "applications", "blocked", "extra-rows",
    "vendor-report", "service-list", "request-list", "filter-about"]) {
    $(id).replaceChildren();
  }
  $("applications").dataset.shows = "";
  for (const id of ["filter-city", "filter-month"]) $(id).replaceChildren(el("option", { value: "" }));
  $("filter-clear").hidden = true;
  forgetRequests();
  forgetDesk();
  forgetCalendar();
  forgetTeam();
  forgetOffers();
  forgetEnquiries();
  forgetPayouts();
  for (const id of ["greeting", "today-date", "today-lead", "who-name", "who-initial", "top-initial", "customers-about",
    "search-about", "badge-pending", "badge-applications", "vendor-added", "edit-saved",
    "application-done"]) {
    $(id).textContent = "";
  }
  for (const id of ["badge-pending", "badge-applications", "bell-dot", "vendor-added",
    "edit-saved", "edit-vendor", "application-done", "extras-box", "extras-saved"]) {
    $(id).hidden = true;
  }
  for (const id of ["add-vendor", "edit-vendor", "block"]) $(id).reset();
  $("vendor-find").value = "";
  $("vendor-kind").value = "";
  $("edit-city").replaceChildren();
  for (const id of ["err-edit", "err-block", "err-vendor", "err-application", "err-extras"]) showError(id, "");
  $("search").value = "";
  for (const chip of $("status-filter").children) chip.textContent = capital(chip.dataset.status || "all");
  $("signed-in").hidden = true;
  const loginStage = $("view-login");
  delete loginStage.dataset.takeover;
  loginStage.hidden = false;
  if (window.AuthFlow) {
    window.AuthFlow.enterPage(loginStage, "signup");
  }
  document.body.classList.remove("in");
  document.querySelector("header.site").append($("install"));
  showError("app-error", "");
  showError("err-key", reason);
  if (reason && window.AuthFlow) window.AuthFlow.shake($("login"));
}

/* ---------- loading ---------- */

async function load() {
  const request = ++dataRequest;
  try {
    const [booked, listed, waiting, kinds, places, reviewed, asked, desk] = await Promise.all([
      adminApi("/bookings"),
      adminApi("/vendors"), // includes hidden ones
      canMoney() ? adminApi("/applications") : { applications: [] },
      api("/api/categories"),
      api("/api/cities"),
      canMoney() ? adminApi("/reviews") : { reviews: [] },
      canMoney() ? adminApi("/requests") : { requests: [] },
      canMoney() ? adminApi("/tickets") : { tickets: [], team: [] },
    ]);
    if (request !== dataRequest) return;
    privacyRequests = asked.requests;
    allReviews = reviewed.reviews;
    tickets = desk.tickets;
    teamNames = desk.team;
    waitingReviews = reviewed.reviews.filter((r) => r.status === "waiting").length;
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
  if (canMoney()) {
    drawPayments();
    drawPayouts();
  }
  drawCustomers();
  drawVendors();
  drawApplications();
  drawCommission(records.months);
  if (canMoney()) {
    drawVendorReport();
    drawRequests();
    drawTickets();
  }
  drawAvailabilityChoices();
  drawWeddingCalendar();
  drawMyWork();
  drawServiceCounts();
  drawNewBooking();
  drawManage();
  if (currentView() === "daysheet") drawDaySheet();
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
  $("badge-reviews").textContent = String(waitingReviews);
  $("badge-reviews").hidden = !waitingReviews;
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
  const shown = cards.filter(([picture]) => canMoney() || picture !== "rupee");
  $("stats").replaceChildren(...shown.map(([, label, value, note, delta]) =>
    el("div", { class: "stat" },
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

// The picture shown beside a vendor of each service.
const THUMBNAILS = {
  photographer: "photography", caterer: "catering", decorator: "decor", venue: "venues",
  makeup: "makeup", entertainment: "entertainment", invites: "invites", mehendi: "mehendi",
  honeymoon: "honeymoon",
};

function drawServices(period) {
  const items = records.bookings
    .filter((b) => b.status !== "cancelled" && period.now(indiaDay(b.created_at)))
    .flatMap((b) => b.items);
  if (!items.length) {
    $("by-service").replaceChildren(el("p", { class: "hint" }, "No services asked for in this time."));
    return;
  }
  shareBars($("by-service"), categories.map((key) => ({
    label: capital(key),
    value: items.filter((item) => item.category === key).length,
  })), plural(items.length, "service"));
}

// The last day on which anything in the booking happens.
const lastDay = (booking) =>
  [booking.event_date, ...booking.items.map((item) => item.service_date)].sort().pop();

// What is waiting, at the top of the dashboard. Only what has something in it is
// shown, each with its count, and each opens the place where it is done.
function drawActions() {
  const waiting = records.bookings.filter((b) => b.status === "pending");
  const soon = addDays(today(), 2);
  const actions = [
    ["New booking requests", waiting.length, () => openBookings("pending")],
    ["Requests lapsing within 2 days",
      waiting.filter((b) => b.confirm_by && b.confirm_by <= soon).length,
      () => openBookings("pending")],
    ["Weddings to mark completed",
      records.bookings.filter((b) => b.status === "confirmed" && lastDay(b) < today()).length,
      () => openBookings("confirmed")],
    ["Enquiries to call back",
      (enquiryData?.enquiries || []).filter(ENQUIRY_FILTERS.calls).length,
      () => { enquiryFilter = "calls"; go("enquiries"); }],
    ["Follow-ups due",
      records.bookings.filter((b) => b.follow_up && b.follow_up <= today()).length,
      openFollowUp],
    ["Requests a vendor declined",
      waiting.filter((b) => b.items.some((i) => i.answer === "declined")).length,
      () => openBookings("pending")],
    ["Families with two open bookings", familiesBookedTwice().length,
      () => { const [first] = familiesBookedTwice(); if (first) openBookings("", first[0].id); }],
    ...(canMoney() ? [
      ["Payments overdue",
        records.bookings.filter((b) => b.overdue).length, () => openPayments("overdue")],
      ["Cancelled bookings with money held",
        records.bookings.filter((b) => b.status === "cancelled" && b.paid).length,
        () => openPayments("paid")],
      ["Vendor applications to approve", applications.length, () => go("applications")],
      ["Vendor photos to check",
        allVendors.filter((v) => v.waiting_photos?.length).length, openWaitingPhotos],
      ["Vendor changes to check",
        allVendors.filter((v) => v.proposal).length, openProposal],
      ["Reviews to read", waitingReviews, () => go("reviews")],
      ["Customer requests to answer",
        privacyRequests.filter((r) => r.status === "open").length, () => go("requests")],
    ] : []),
  ].filter(([, count]) => count);
  $("actions").replaceChildren(...actions.map(([label, count, open]) => {
    const button = el("button", { type: "button" },
      el("span", { class: "count" }, String(count)),
      el("span", { class: "what" }, label),
      icon("chevron"));
    button.addEventListener("click", open);
    return el("li", {}, button);
  }));
  $("today-lead").textContent = actions.length
    ? `${actions.length === 1 ? "One thing is" : `${actions.length} things are`} waiting for you.`
    : "Nothing is waiting for you. New requests, calls and payments due will show up here.";
}

// The first vendor with photos waiting, opened where they are shown.
function openWaitingPhotos() {
  const vendor = allVendors.find((v) => v.waiting_photos?.length);
  if (!vendor) return;
  go("vendors");
  $("vendor").value = vendor.id;
  $("vendor").dispatchEvent(new Event("change"));
  $("waiting-box").scrollIntoView({ block: "center" });
}

// The first vendor who asked for changes, opened where they are shown.
function openProposal() {
  const vendor = allVendors.find((v) => v.proposal);
  if (!vendor) return;
  go("vendors");
  $("vendor").value = vendor.id;
  $("vendor").dispatchEvent(new Event("change"));
  $("proposal-box").scrollIntoView({ block: "center" });
}

// The booking whose call is most overdue.
function openFollowUp() {
  const due = records.bookings.filter((b) => b.follow_up && b.follow_up <= today())
    .sort((a, b) => a.follow_up.localeCompare(b.follow_up));
  if (due.length) go(`manage/${due[0].id}`);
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
  const now = new Date();
  const hour = now.getHours();
  const part = hour < 12 ? "morning" : hour < 17 ? "afternoon" : "evening";
  $("today-date").textContent =
    now.toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" });
  $("greeting").textContent = `Good ${part}, ${$("who-name").textContent}`;
  const people = customersFrom(records.bookings);
  const period = chosenPeriod();
  drawStats(people, period);
  drawTrend(people);
  drawServices(period);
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

// Each vendor's bookings: how many came, were kept, were done or were cancelled.
function drawVendorReport() {
  const rows = new Map();
  for (const booking of records.bookings) {
    const value = sum(booking.items, "price");
    for (const item of booking.items) {
      const row = rows.get(item.vendor_id) || { name: item.vendor_name, category: item.category,
        asked: 0, kept: 0, done: 0, cancelled: 0, value: 0, commission: 0, waits: [],
        answered: 0, accepted: 0, replies: [] };
      row.asked += 1;
      if (item.answer) {
        row.answered += 1;
        if (item.answer === "accepted") row.accepted += 1;
        if (item.answered_at) {
          row.replies.push((Date.parse(item.answered_at) - Date.parse(booking.created_at)) / 3600000);
        }
      }
      if (booking.confirmed_at) {
        row.waits.push((Date.parse(booking.confirmed_at) - Date.parse(booking.created_at)) / 86400000);
      }
      if (booking.status === "cancelled") row.cancelled += 1;
      if (booking.status === "completed") row.done += 1;
      if (earns(booking)) {
        row.kept += 1;
        row.value += item.price;
        // Older bookings have no share per vendor: theirs is split by price.
        row.commission += item.cut ?? (value ? Math.round((booking.commission * item.price) / value) : 0);
      }
      rows.set(item.vendor_id, row);
    }
  }
  const ranked = [...rows.entries()].sort(([, a], [, b]) => b.value - a.value || b.asked - a.asked);
  if (!ranked.length) {
    $("vendor-report").replaceChildren(el("p", { class: "hint" }, "No bookings yet."));
    return;
  }
  const percent = (part, whole) => (whole ? `${Math.round((part * 100) / whole)}%` : "-");
  $("vendor-report").replaceChildren(table(
    ["Vendor", "Service", "Asked for", "Said yes", "Hours to answer", "Cancelled", "Completed",
      "Days to confirm", "Stars",
      "Complaints", "Value", "Commission"],
    ranked.map(([id, row]) => {
      const stars = allReviews.filter((r) => r.vendor_id === id).map((r) => r.stars);
      const complaints = tickets.filter((t) => t.kind === "vendor_complaint" && t.vendor_id === id);
      const wait = row.waits.length
        ? (row.waits.reduce((a, b) => a + b, 0) / row.waits.length).toFixed(1) : "-";
      const reply = row.replies.length
        ? Math.round(row.replies.reduce((a, b) => a + b, 0) / row.replies.length) : "-";
      return [el("span", { class: "long clamp", title: row.name }, row.name), capital(row.category),
        String(row.asked),
        row.answered ? `${row.accepted} of ${row.answered} (${percent(row.accepted, row.answered)})` : "-",
        String(reply), `${row.cancelled} (${percent(row.cancelled, row.asked)})`,
        `${row.done} (${percent(row.done, row.asked)})`, wait,
        stars.length ? `★ ${(stars.reduce((a, b) => a + b, 0) / stars.length).toFixed(1)} (${stars.length})` : "None yet",
        String(complaints.length),
        el("span", { class: "amount" }, rupees.format(row.value)),
        el("span", { class: "amount" }, rupees.format(row.commission))];
    })));
}

// The services families can book, and how many vendors each has.
function drawServiceCounts() {
  $("service-list").replaceChildren(table(["Service", "Vendors families see", "Hidden"],
    categories.map((category) => {
      const of = allVendors.filter((v) => v.category === category);
      const hidden = of.filter((v) => v.hidden).length;
      return [capital(category), String(of.length - hidden), String(hidden)];
    })));
}

/* ---------- bookings ---------- */

// Fill a filter's list, keeping what is chosen if it is still there.
function fillFilter(select, first, values, label = (v) => v) {
  const chosen = select.value;
  select.replaceChildren(el("option", { value: "" }, first),
    ...values.map((value) => el("option", { value }, label(value))));
  select.value = values.includes(chosen) ? chosen : "";
}

function drawBookings() {
  const all = records.bookings;
  fillFilter($("filter-city"), "All cities", [...new Set(all.map((b) => b.city))].sort());
  fillFilter($("filter-month"), "Any month",
    [...new Set(all.map((b) => b.event_date.slice(0, 7)))].sort().reverse(), monthName);
  fillHandlerFilter();
  const city = $("filter-city").value;
  const month = $("filter-month").value;
  const who = $("filter-who").value;
  const shown = all.filter((b) => (!statusFilter || b.status === statusFilter)
    && (!city || b.city === city) && (!month || b.event_date.startsWith(month))
    && handledBy(b, who));
  $("filter-clear").hidden = !city && !month && !who;
  const whoWords = { "": "", me: " looked after by you", nobody: " with nobody looking after them" };
  $("filter-about").textContent = city || month || who
    ? `${plural(shown.length, "booking")}${city ? ` in ${city}` : ""}`
      + `${month ? ` with the wedding in ${monthName(month)}` : ""}`
      + `${who in whoWords ? whoWords[who] : ` looked after by ${personName(who)}`}.`
    : "";
  // A More menu open when fresh figures arrive stays open on the new card.
  const menuOpen = $("bookings").querySelector("details.more-menu[open]")?.closest("article")?.dataset.id;
  $("bookings").replaceChildren(
    ...(shown.length
      ? shown.map(bookingCard)
      : [el("p", { class: "hint" }, "No bookings to show.")]),
  );
  if (menuOpen) {
    const again = $("bookings").querySelector(`article[data-id="${CSS.escape(menuOpen)}"] details.more-menu`);
    if (again) again.open = true;
  }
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
  $("filter-city").value = "";
  $("filter-month").value = "";
  $("filter-who").value = "";
  go("bookings", id);
}

function bookingCard(booking) {
  const error = el("p", { class: "error", role: "alert" });
  error.hidden = true;
  // The usual next step is the one button that stands out; Manage sits beside it
  // and everything else is under More, with the steps that undo or remove last.
  const buttons = []; // every button on the card, held while one of them works
  const shown = [];
  const more = [];
  const last = [];
  const add = (list, label, kind, action) => {
    const button = el("button", { type: "button", class: kind }, label);
    button.addEventListener("click", () => action(button));
    list.push(button);
    buttons.push(button);
  };
  // With the family's details erased there is nobody to confirm with.
  const open = ACTIONS[booking.status]
    .filter(([, status]) => !booking.erased || !["pending", "confirmed"].includes(status));
  for (const [label, status] of open) {
    const next = status === "confirmed" && booking.status === "pending" || status === "completed";
    add(next ? shown : last, label, next ? "primary" : status === "cancelled" ? "danger" : "",
      () => changeStatus(booking, status, buttons, error));
  }
  add(shown, "Manage", "secondary", () => go(`manage/${booking.id}`));
  if (["confirmed", "completed"].includes(booking.status) && !booking.erased) {
    add(more, "Day sheet", "", () => go(`daysheet/${booking.id}`));
  }
  if (canMoney()) {
    add(more, "Payments", "", () => go(`payments/${booking.id}`));
    if (booking.status !== "cancelled") add(more, "Invoice", "", () => go(`invoice/${booking.id}`));
  }
  const created = new Date(booking.created_at).toLocaleString("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
  });
  // Only once a booking is over: until then we need to reach the family.
  if (canMoney() && !booking.erased && ["completed", "cancelled"].includes(booking.status)) {
    add(last, "Erase family details", "danger", (button) => eraseDetails(booking, button, error));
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
  if (canMoney() && email && emailOn && booking.status !== "cancelled") {
    add(more, "Email invoice", "", (button) => emailInvoice(booking, button, error));
  }
  // Cancel goes to the very end, after the other steps that undo.
  last.sort((a, b) => Number(a.textContent === "Cancel booking") - Number(b.textContent === "Cancel booking"));
  const menu = more.length || last.length ? [el("details", { class: "more-menu" },
    el("summary", {}, "More"),
    el("div", { class: "more-list" }, ...more, ...(more.length && last.length ? [el("hr")] : []), ...last))] : [];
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
  ...samePhoneLine(booking),
  el("p", { class: "when-where" }, `Wedding in ${booking.city} on ${niceDate(booking.event_date)}`
      + (booking.guests ? `, ${plural(booking.guests, "guest")}` : "")),
  el("p", { class: "small" }, `Booking ID ${booking.id}, requested ${created}`),
  el("ul", { class: "lines" }, ...booking.items.map((item) =>
    el("li", {},
      el("span", { class: "what" }, item.vendor_name),
      el("span", { class: "amount" }, rupees.format(item.price)),
      el("span", { class: "when" }, `${item.category}, ${niceDate(item.service_date)}`),
      ...extraLines(item),
      ...answerLine(item, booking.status),
      ...(item.vendor_phone
        ? [el("span", { class: "vendor-phone" }, "Vendor: ", phoneLink(item.vendor_phone))] : []),
    ))),
  el("p", { class: "money" }, `Total ${rupees.format(booking.total)}`
    + (booking.discount ? ` after ${rupees.format(booking.discount)} discount` : "")
    + (canMoney() ? `, commission ${rupees.format(booking.commission)}` : "")),
  ...(canMoney() ? [el("p", { class: "held" }, moneyLine(booking)
    + (booking.overdue ? `. Overdue ${rupees.format(booking.overdue)}` : ""))] : []),
  ...(canMoney() && booking.refund ? [el("p", { class: "small" },
    `Refund by the rule: ${rupees.format(booking.refund.owed)} (${booking.refund.words})`
    + (booking.refund.still_to_refund
      ? `, ${rupees.format(booking.refund.still_to_refund)} still to refund` : ", all refunded"))] : []),
  ...(booking.follow_up ? [el("p", { class: "small waiting" },
    `Call back on ${niceDate(booking.follow_up)}`)] : []),
  ...(booking.notes ? [el("p", { class: "small" },
    `Last note: ${booking.notes[booking.notes.length - 1].text}`)] : []),
  ...(booking.status === "cancelled" ? [] : [handlerChoice(booking)]),
  el("div", { class: "actions card-actions" }, ...shown, ...menu),
  error,
  );
}

async function changeStatus(booking, status, buttons, errorLine) {
  let held = booking.paid
    ? ` ${rupees.format(booking.paid)} is held: record the refund under Payments if you return it.`
    : "";
  if (status === "cancelled" && canMoney()) {
    // What the cancellation rule gives back today, so it can be told to the family.
    try {
      const { refund } = await adminApi(`/bookings/${encodeURIComponent(booking.id)}/refund`);
      if (refund) {
        held = ` By the cancellation rule (${refund.days_before} days before the wedding) the`
          + ` family gets back ${refund.percent}%: ${rupees.format(refund.owed)}.`
          + " Record the refund under Payments when you send it.";
      }
    } catch {
      // The usual words are enough when the rule cannot be read.
    }
  }
  if (status === "cancelled" && !window.confirm(
    `Cancel the booking for ${booking.customer_name}? Its vendor dates become free.${held}`)) {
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
    + (booking.status === "cancelled" && booking.paid
      ? `${rupees.format(booking.paid)} is still held: refund it first if it is due back. ` : "")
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
  const kind = $("vendor-kind").value;
  $("vendor-kind").replaceChildren(el("option", { value: "" }, "All categories"),
    ...categories.map((name) => el("option", { value: name }, capital(name))));
  $("vendor-kind").value = kind;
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
  const words = $("vendor-find").value.trim().toLowerCase();
  const kind = $("vendor-kind").value;
  const shown = allVendors.filter((v) => (!kind || v.category === kind)
    && `${v.name} ${v.city} ${v.contact_name || ""}`.toLowerCase().includes(words));
  if (!shown.length) {
    $("vendor-list").replaceChildren(el("li", { class: "hint" }, "No vendor matches."));
    return;
  }
  $("vendor-list").replaceChildren(...shown.map((vendor) => {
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
        ...(vendor.options ? [el("span", {}, plural(vendor.options.length, "extra"))] : []),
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
  $("extras-box").hidden = !vendor;
  drawStatement(canMoney() ? vendor : undefined);
  drawPrivate(vendor);
  drawWork(vendor);
  drawVendorDocs(vendor);
  drawOffers(vendor);
  // Fresh data with nothing new must not wipe what is being typed.
  const shows = vendor ? JSON.stringify(vendor) : "";
  if (shows === editorShows) return;
  editorShows = shows;
  showError("err-edit", "");
  if (!vendor) return;
  $("edit-name").value = vendor.name;
  $("edit-city").replaceChildren(...cities.map((city) => el("option", { value: city }, city)));
  $("edit-city").value = vendor.city;
  $("edit-about").value = vendor.about || "";
  $("edit-contact").value = vendor.contact_name || "";
  $("edit-price").value = vendor.price;
  // With packages, the price is the cheapest of them.
  $("edit-price").disabled = Boolean(vendor.packages);
  $("edit-rating").value = vendor.rating;
  $("edit-link").value = vendor.portfolio_url || "";
  $("edit-drive").value = vendor.drive_url || "";
  $("edit-phone").value = vendor.phone || "";
  $("edit-email").value = vendor.email || "";
  $("edit-serves-box").hidden = vendor.category === "venue";
  $("edit-serves").replaceChildren(...cityBoxes(vendor.serves));
  $("toggle-hidden").textContent = vendor.hidden
    ? "Show to families again"
    : "Hide from families";
  drawExtras(vendor);
}

/* ---------- photos of a vendor's work ---------- */

const photoName = (url) => url.replace(/^\/work\//, "").replace(/\.jpg$/, "");

function drawWork(vendor) {
  $("work-box").hidden = !vendor;
  if (!vendor) return;
  const photos = vendor.work_photos || [];
  $("work-list").replaceChildren(...photos.map((url) => {
    const remove = el("button", { type: "button", class: "link" }, "Remove");
    remove.addEventListener("click", async () => {
      if (!window.confirm("Remove this photo? Families will no longer see it.")) return;
      showError("err-work", "");
      try {
        const reply = await adminApi(`/vendors/${vendor.id}/work-photos/${photoName(url)}`,
          { method: "DELETE" });
        vendor.work_photos = reply.work_photos;
        drawWork(vendor);
      } catch (error) {
        showError("err-work", error.message);
      }
    });
    return el("li", {}, el("img", { src: url, alt: `Work by ${vendor.name}` }), remove);
  }));
  $("work-form").hidden = photos.length >= 6;
  drawWaitingPhotos(vendor);
}

// Photos the vendor sent from their own link: shown to families only once approved.
function drawWaitingPhotos(vendor) {
  const waiting = vendor.waiting_photos || [];
  $("waiting-box").hidden = !waiting.length;
  $("waiting-list").replaceChildren(...waiting.map((url) => {
    const decide = (approve) => async () => {
      if (!approve && !window.confirm("Turn this photo down? It is deleted.")) return;
      showError("err-work", "");
      try {
        const reply = await adminApi(`/vendors/${vendor.id}/waiting-photos/${photoName(url)}`,
          { method: approve ? "POST" : "DELETE" });
        Object.assign(vendor, reply);
        drawWork(vendor);
        drawActions();
      } catch (error) {
        showError("err-work", message(error.message));
      }
    };
    const show = el("button", { type: "button", class: "secondary" }, "Show to families");
    show.addEventListener("click", decide(true));
    const refuse = el("button", { type: "button", class: "link" }, "Turn down");
    refuse.addEventListener("click", decide(false));
    return el("li", {}, el("a", { href: url, target: "_blank", rel: "noopener" },
      el("img", { src: url, alt: `Sent by ${vendor.name}` })), show, refuse);
  }));
}

async function uploadWork(event) {
  event.preventDefault();
  const vendor = chosenVendor();
  showError("err-work", "");
  $("work-done").hidden = true;
  const [file] = $("work-file").files;
  if (!file) {
    showError("err-work", "Choose a picture first.");
    return;
  }
  if (!$("work-rights").checked) {
    showError("err-work", "Tick the box: only upload photos the vendor may show.");
    return;
  }
  try {
    const { data } = await shrinkPicture(file);
    const reply = await adminApi(`/vendors/${vendor.id}/work-photos`, { method: "POST", body: { data } });
    vendor.work_photos = reply.work_photos;
    $("work-form").reset();
    drawWork(vendor);
    $("work-done").textContent = "Added. Families see it on the vendor's page.";
    $("work-done").hidden = false;
  } catch (error) {
    showError("err-work", error.message);
  }
}

/* ---------- a vendor's extras ---------- */

const MAX_EXTRAS = 12; // the server's limit
let extrasFor = ""; // the vendor and list the rows were filled from

// Rows being typed in are only replaced when the saved list itself changes.
function drawExtras(vendor) {
  const shows = JSON.stringify([vendor.id, vendor.options || []]);
  if (shows === extrasFor) return;
  extrasFor = shows;
  showError("err-extras", "");
  $("extra-rows").replaceChildren(...(vendor.options || []).map(extraRow));
  countExtras();
}

function extraRow(option = {}) {
  const name = el("input", {
    class: "extra-name", maxlength: "60", placeholder: "For example, Drone filming",
    "aria-label": "Name of the extra",
  });
  const price = el("input", {
    class: "extra-price", type: "number", inputmode: "numeric", min: "0", step: "1",
    placeholder: "Rupees", "aria-label": "Price of the extra in rupees",
  });
  name.value = option.name || "";
  price.value = option.price ?? "";
  const remove = el("button", { type: "button", class: "link" }, "Remove");
  const row = el("div", { class: "extra-row", ...(option.id ? { "data-id": option.id } : {}) },
    name, price, remove);
  remove.addEventListener("click", () => {
    row.remove();
    $("extras-saved").hidden = true;
    countExtras();
  });
  return row;
}

function countExtras() {
  $("extra-add").disabled = $("extra-rows").children.length >= MAX_EXTRAS;
}

async function saveExtras(event) {
  event.preventDefault();
  const vendor = chosenVendor();
  showError("err-extras", "");
  $("extras-saved").hidden = true;
  const options = [...$("extra-rows").children].map((row) => {
    const price = row.querySelector(".extra-price").value;
    return {
      ...(row.dataset.id ? { id: row.dataset.id } : {}),
      name: row.querySelector(".extra-name").value,
      price: price === "" ? null : Number(price),
    };
  });
  const button = event.submitter;
  button.disabled = true;
  try {
    await adminApi(`/vendors/${vendor.id}`, { method: "PATCH", body: { options } });
    extrasFor = ""; // show what the server now holds
    await load();
    $("extras-saved").textContent = options.length
      ? "Saved. Families can add these when they book."
      : "Saved. This vendor offers no extras now.";
    $("extras-saved").hidden = false;
  } catch (error) {
    showError("err-extras", message(error.message.replace(/^options /, "The list ")));
  } finally {
    button.disabled = false;
  }
}

async function deleteVendor() {
  const vendor = chosenVendor();
  if (!window.confirm(`Delete ${vendor.name}? This cannot be undone.`)) return;
  showError("err-edit", "");
  $("edit-saved").hidden = true;
  $("delete-vendor").disabled = true;
  try {
    await adminApi(`/vendors/${vendor.id}`, { method: "DELETE" });
    $("vendor").value = "";
    $("blocked").replaceChildren();
    await load();
    $("application-done").textContent = `${vendor.name} was deleted.`;
    $("application-done").hidden = false;
    $("application-done").scrollIntoView({ block: "center" });
  } catch (error) {
    showError("err-edit", message(error.message));
  } finally {
    $("delete-vendor").disabled = false;
  }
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
  approve.disabled = !idChecked(application.documents);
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
  if (application.drive_url) {
    link.push(el("p", {}, el("a", {
      href: application.drive_url, target: "_blank", rel: "noopener noreferrer",
    }, "Open their Google Drive")));
  }
  if (application.work_photos?.length) {
    link.push(el("ul", { class: "work-thumbs" }, ...application.work_photos.map((url) =>
      el("li", {}, el("a", { href: url, target: "_blank", rel: "noopener" },
        el("img", { src: url, alt: `Work sent by ${application.name}` }))))));
  }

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
    el("h4", { class: "docs-title" }, "Documents seen"),
    documentList(application.documents, `/applications/${application.id}`, "err-application",
      (documents) => {
        application.documents = documents;
        approve.disabled = !idChecked(documents);
      }),
    el("p", { class: "hint small" }, "Tick each one you have seen on WhatsApp, by email or in "
      + "person. No copy is kept. The ID proof must be ticked before you approve."),
    el("label", { class: "rate" }, "Your rating, 0 to 5 (optional)", rating),
    el("div", { class: "actions" }, approve, reject),
  );
}

function drawApplications() {
  // Fresh data with nothing new must not wipe a note being typed.
  const shows = JSON.stringify(applications);
  if ($("applications").dataset.shows === shows) return;
  $("applications").dataset.shows = shows;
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
      has(familyName(b), b.city, b.id, b.customer_email || "", b.invoice_number || "",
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
    ...moreSearchGroups(has, phoneHas),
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
  if (searching) {
    drawSearch();
    loadForSearch();
  }
  else if (records) drawDashboard(); // the chart needs the width it now has
}

/* ---------- views ---------- */

// "#payments/<booking>" and "#invoice/<booking>" are about one booking.
const aboutBooking = () => location.hash.split("/")[1] || "";

function currentView() {
  const [name, id] = location.hash.slice(1).split("/");
  if (!canMoney() && MONEY_VIEWS.includes(name)) return "dashboard";
  if (myRole !== "owner" && OWNER_VIEWS.includes(name)) return "dashboard";
  if (SUB_VIEWS.includes(name) && id) return name;
  return VIEWS.includes(name) ? name : "dashboard";
}

function showView(shown) {
  const tab = ["manage", "newbooking", "daysheet"].includes(shown) ? "bookings"
    : SUB_VIEWS.includes(shown) ? "payments" : shown;
  for (const name of [...VIEWS, ...SUB_VIEWS, "search"]) {
    $(`view-${name}`).hidden = name !== shown;
    $(`tab-${name}`)?.setAttribute("aria-current", name === tab ? "page" : "false");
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
  routeMoney();
  routeShare();
  routeOffice();
  routeSite();
  routeRequests();
  routeDesk();
  routeCalendar();
  routeTeam();
  routeEnquiries();
  routeExtra();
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
$("login-code").addEventListener("submit", sendCode);
$("new-phone").addEventListener("input", () => warnSamePhone($("new-phone"), $("new-same-phone")));
$("code-back").addEventListener("click", leaveCodeStep);
for (const chip of $("status-filter").children) {
  chip.addEventListener("click", () => {
    highlight = "";
    setFilter(chip.dataset.status);
    if (records) drawBookings();
    load();
  });
}
for (const id of ["filter-city", "filter-month"]) {
  $(id).addEventListener("change", () => {
    highlight = "";
    if (records) drawBookings();
  });
}
$("filter-clear").addEventListener("click", () => {
  $("filter-city").value = "";
  $("filter-month").value = "";
  $("filter-who").value = "";
  if (records) drawBookings();
});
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
$("add-booking").addEventListener("click", () => go("newbooking"));
$("quick-booking").addEventListener("click", () => go("newbooking"));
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
$("delete-vendor").addEventListener("click", deleteVendor);
$("vendor-find").addEventListener("input", drawVendorList);
$("vendor-kind").addEventListener("change", drawVendorList);
$("extras").addEventListener("submit", saveExtras);
$("extra-add").addEventListener("click", () => {
  const row = extraRow();
  $("extra-rows").append(row);
  $("extras-saved").hidden = true;
  countExtras();
  row.querySelector("input").focus();
});
$("block").addEventListener("submit", block);
$("work-form").addEventListener("submit", uploadWork);
$("edit-vendor").addEventListener("submit", (event) => {
  event.preventDefault();
  const number = (id) => ($(id).value === "" ? null : Number($(id).value));
  saveVendor({
    name: $("edit-name").value,
    city: $("edit-city").value,
    about: $("edit-about").value,
    contact_name: $("edit-contact").value,
    ...($("edit-price").disabled ? {} : { price: number("edit-price") }),
    rating: number("edit-rating"),
    portfolio_url: $("edit-link").value,
    drive_url: $("edit-drive").value,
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
  $("extras-saved").hidden = true;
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

// Wire up live preview card, OTP boxes, and password visibility toggle
const adminRenderOtp = window.AuthFlow && $("admin-otp-row")
  ? window.AuthFlow.wireOtpRow($("sign-in-code"), $("admin-otp-row"))
  : null;
if ($("admin-pw-toggle")) {
  $("admin-pw-toggle").addEventListener("click", () => {
    const input = $("key");
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    $("admin-pw-toggle").setAttribute("aria-label", show ? "Hide password" : "Show password");
  });
}
if ($("username")) {
  $("username").addEventListener("input", () => {
    const val = $("username").value.trim();
    const nameEl = $("admin-card-name");
    const handleEl = $("admin-card-handle");
    const initEl = $("admin-card-initials");
    if (nameEl) nameEl.textContent = val ? capital(val) : "Vihara Admin";
    if (handleEl) handleEl.textContent = val ? `@${val.toLowerCase().replace(/\s+/g, ".")} · Team member` : "Ready to sign in";
    if (initEl) initEl.textContent = val ? [...val][0].toUpperCase() : "V";
  });
}

if (adminKey) signIn(adminKey);
else signOut();
