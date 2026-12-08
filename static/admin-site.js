/* Admin: reviews, monthly reports and spreadsheets, the website's words, packages,
   cities and photos, staff, the activity log, backups, and a vendor's private
   details and link. Loaded before admin.js, like admin-money.js.
   Text from the server is only ever set as text, never as HTML. */
"use strict";

let siteContent = null; // as last read from the server
let contentFilled = false; // do not overwrite what is being typed
let privateShows = ""; // the vendor the private form was filled from
let reviewsRequest = 0;
let reportsRequest = 0;

const SITE_FIELDS = ["phone", "email", "headline", "lead", "about", "offer", "offer_until"];
const PRIVATE_FIELDS = ["upi_id", "bank_holder", "bank_account", "bank_ifsc", "pan",
  "agreement_date", "commission_percent"];
const ROLE_NAMES = { owner: "Owner", manager: "Manager", bookings: "Bookings only" };

const field = (label, control) => el("div", { class: "field" },
  el("label", {}, label, control));

const say = (id, text) => {
  $(id).textContent = text;
  $(id).hidden = !text;
};

// Run something a button asked for, showing what went wrong beside it.
async function attempt(button, errorId, call) {
  showError(errorId, "");
  if (button) button.disabled = true;
  try {
    await call();
  } catch (error) {
    if (error.status !== 401) showError(errorId, message(error.message));
  } finally {
    if (button) button.disabled = false;
  }
}

// A file behind the admin key: a link alone could not send it.
async function downloadFile(path, name) {
  const response = await fetch(`/api/admin${path}`, { headers: { "X-Admin-Key": adminKey } });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(body?.error || "The file could not be made. Please try again.");
  }
  const url = URL.createObjectURL(await response.blob());
  const link = el("a", { href: url, download: name });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/* ---------- reviews ---------- */

function drawReviews(reviews) {
  $("badge-reviews").textContent = String(reviews.filter((r) => r.status === "waiting").length);
  $("badge-reviews").hidden = $("badge-reviews").textContent === "0";
  const words = { waiting: "Waiting for you", shown: "Families see it", hidden: "Hidden" };
  $("review-list").replaceChildren(...(reviews.length ? reviews.map((review) => {
    const decide = (label, status, kind) => {
      const button = el("button", { type: "button", class: kind }, label);
      button.addEventListener("click", () => attempt(button, "err-reviews", async () => {
        const reply = await adminApi(`/reviews/${review.id}`,
          { method: "PATCH", body: { status } });
        waitingReviews = reply.reviews.filter((r) => r.status === "waiting").length;
        drawReviews(reply.reviews);
      }));
      return button;
    };
    return el("article", { class: "booking review" },
      el("h3", {}, el("span", {}, review.vendor_name),
        el("span", { class: "stars", "aria-label": `${review.stars} out of 5` },
          "★".repeat(review.stars) + "☆".repeat(5 - review.stars))),
      el("p", {}, review.comment || "No words, only stars."),
      el("p", { class: "small" }, `${review.city}, ${monthName(review.month)}. `
        + `Booking ${review.booking_id}. ${words[review.status]}.`),
      el("div", { class: "actions" },
        ...(review.status === "shown" ? [] : [decide("Show to families", "shown", "primary")]),
        ...(review.status === "hidden" ? [] : [decide("Hide", "hidden", "secondary")])));
  }) : [el("p", { class: "hint" }, "No reviews yet.")]));
}

function loadReviews() {
  const request = ++reviewsRequest;
  attempt(null, "err-reviews", async () => {
    const { reviews } = await adminApi("/reviews");
    if (request === reviewsRequest) drawReviews(reviews);
  });
}

/* ---------- monthly reports and spreadsheets ---------- */

function reportTable(boxId, headings, rows, empty) {
  $(boxId).replaceChildren(rows.length ? table(headings, rows) : el("p", { class: "hint" }, empty));
}

let costData = null; // { costs, kinds, months } as last read

function drawCosts() {
  if (!costData) return;
  const money = (amount) => rupees.format(amount);
  if (!$("cost-kind").options.length) {
    $("cost-kind").replaceChildren(...Object.entries(costData.kinds)
      .map(([key, name]) => el("option", { value: key }, name)));
  }
  if (!$("cost-month").value) $("cost-month").value = today().slice(0, 7);
  $("cost-month").max = today().slice(0, 7);
  reportTable("report-profit", ["Month", "Commission", "Costs", "Profit"],
    costData.months.map((m) => [monthName(m.month), money(m.commission), money(m.costs),
      el("strong", { class: m.profit < 0 ? "loss" : "" }, money(m.profit))]),
    "No commission or costs yet.");
  reportTable("cost-list", ["Month", "What for", "Rupees", "Note", ""],
    costData.costs.slice(0, 60).map((c) => {
      const drop = el("button", { type: "button", class: "link" }, "Delete");
      drop.addEventListener("click", () => {
        if (!window.confirm(`Delete ${money(c.amount)} of ${costData.kinds[c.kind]} for ${
          monthName(c.month)}?`)) return;
        attempt(drop, "err-cost", async () => {
          costData = await adminApi(`/costs/${c.id}`, { method: "DELETE" });
          drawCosts();
        });
      });
      return [monthName(c.month), costData.kinds[c.kind], money(c.amount), c.note || "", drop];
    }),
    "No costs noted yet.");
}

function loadCosts() {
  if (myRole !== "owner") return;
  attempt(null, "err-cost", async () => {
    costData = await adminApi("/costs");
    drawCosts();
  });
}

$("cost-form").addEventListener("submit", (event) => {
  event.preventDefault();
  attempt(event.submitter, "err-cost", async () => {
    costData = await adminApi("/costs", {
      method: "POST",
      body: { month: $("cost-month").value, kind: $("cost-kind").value,
        amount: Number($("cost-amount").value) || 0, note: $("cost-note").value },
    });
    $("cost-amount").value = "";
    $("cost-note").value = "";
    drawCosts();
  });
});

function loadCashFlow() {
  attempt(null, "err-export", async () => {
    const flow = await adminApi("/cashflow");
    const money = (amount) => rupees.format(amount);
    $("cash-late").textContent = flow.late.families || flow.late.vendors
      ? `Already late: ${money(flow.late.families)} from families and ${
        money(flow.late.vendors)} to vendors, across ${plural(flow.late.bookings, "booking")}.`
      : "Nothing is late.";
    reportTable("report-flow", ["Week of", "From families", "To vendors", "Difference", "Bookings"],
      flow.weeks.map((w) => [niceDate(w.week), money(w.families), money(w.vendors),
        el("strong", { class: w.net < 0 ? "loss" : "" }, money(w.net)), String(w.bookings)]),
      "Nothing due.");
  });
}

function loadReports() {
  loadCosts();
  loadCashFlow();
  const request = ++reportsRequest;
  attempt(null, "err-export", async () => {
    const reply = await adminApi("/reports");
    if (request !== reportsRequest) return;
    const money = (amount) => rupees.format(amount);
    reportTable("report-cash", ["Month", "Received", "Refunded", "Sent to vendors", "Kept"],
      reply.cash.map((m) => [monthName(m.month), money(m.received), money(m.refunded),
        money(m.to_vendors), money(m.kept)]),
      "No money recorded yet.");
    reportTable("report-gst", ["Month", "Invoices", "Taxable value", "CGST", "SGST", "IGST"],
      reply.gst.map((m) => [monthName(m.month), String(m.invoices), money(m.taxable),
        money(m.cgst), money(m.sgst), money(m.igst)]),
      "No invoices with GST yet.");
  });
}

/* ---------- the website ---------- */

async function loadContent() {
  await attempt(null, "err-site", async () => {
    siteContent = await adminApi("/content");
    drawContent();
  });
}

function drawContent() {
  if (!siteContent) return;
  drawPhotos();
  if (contentFilled) return;
  contentFilled = true;
  $("rate-usual").value = siteContent.commission_percent;
  for (const name of SITE_FIELDS) $(`site-${name}`).value = siteContent.site[name] || "";
  $("package-rows").replaceChildren(...siteContent.packages.map(packageEditor));
  drawCities(siteContent.cities);
}

// Save one part of the website and show what the server then holds.
function saveContent(button, errorId, doneId, done, body) {
  say(doneId, "");
  attempt(button, errorId, async () => {
    siteContent = await adminApi("/content", { method: "PATCH", body: body() });
    contentFilled = false;
    drawContent();
    say(doneId, done);
  });
}

function packageEditor(pack = {}) {
  const name = el("input", { class: "pack-name", maxlength: "40" });
  const about = el("input", { class: "pack-about", maxlength: "80" });
  const budget = el("input", { class: "pack-budget", type: "number", min: "1", step: "1000" });
  const picture = el("select", { class: "pack-picture" },
    ...siteContent.pictures.map((p) => el("option", { value: p }, p.replace(/-/g, " "))));
  name.value = pack.name || "";
  about.value = pack.about || "";
  budget.value = pack.budget || "";
  picture.value = pack.picture || siteContent.pictures[0];
  const services = el("div", { class: "city-grid" }, ...categories.map((category) => {
    const tick = el("input", { type: "checkbox", value: category });
    tick.checked = (pack.services || []).includes(category);
    return el("label", {}, tick, ` ${capital(category)}`);
  }));
  const remove = el("button", { type: "button", class: "link" }, "Remove this package");
  const box = el("fieldset", { class: "pack-edit", ...(pack.key ? { "data-key": pack.key } : {}) },
    el("legend", {}, pack.name || "New package"),
    el("div", { class: "gst-fields" }, field("Name", name), field("One line about it", about),
      field("Budget, ₹", budget), field("Picture", picture)),
    services, remove);
  remove.addEventListener("click", () => box.remove());
  return box;
}

const readPackages = () => [...$("package-rows").children].map((box) => ({
  ...(box.dataset.key ? { key: box.dataset.key } : {}),
  name: box.querySelector(".pack-name").value,
  about: box.querySelector(".pack-about").value,
  budget: Number(box.querySelector(".pack-budget").value),
  picture: box.querySelector(".pack-picture").value,
  services: [...box.querySelectorAll(".city-grid input:checked")].map((tick) => tick.value),
}));

function drawCities(added) {
  $("city-list").replaceChildren(...(added.length ? added.map((city) => {
    const remove = el("button", { type: "button", class: "link", "aria-label": `Remove ${city}` },
      "Remove");
    remove.addEventListener("click", () => saveContent(remove, "err-cities", "cities-done",
      `Removed ${city}.`, () => ({ cities: added.filter((c) => c !== city) })));
    return el("li", {}, el("span", { class: "what" }, city), remove);
  }) : [el("li", { class: "hint" }, "You have not added any.")]));
}

function addCity(event) {
  event.preventDefault();
  const city = $("city-new").value;
  saveContent(event.submitter, "err-cities", "cities-done", `Added ${city.trim()}.`,
    () => ({ cities: [...siteContent.cities, city] }));
  $("city-new").value = "";
}

/* ---------- banner photos ---------- */

function drawPhotos() {
  $("photo-list").replaceChildren(...siteContent.photos.map((photo) => {
    const remove = el("button", { type: "button", class: "link" }, "Remove");
    remove.addEventListener("click", () => attempt(remove, "err-photo", async () => {
      siteContent = await adminApi(`/photos/${photo.id}`, { method: "DELETE" });
      drawPhotos();
    }));
    return el("li", {}, el("img", { src: photo.url, alt: "Banner photo" }), remove);
  }));
  $("photo-about").textContent = siteContent.photos.length
    ? "The home banner shows these instead of the built-in pictures."
    : "The home banner shows the built-in pictures.";
}

// Make the picture small enough to send: at most 1600 wide and 450 KB.
async function shrink(file) {
  const picture = await createImageBitmap(file).catch(() => {
    throw new Error("That file is not a picture this browser can read.");
  });
  const width = Math.min(1600, picture.width);
  if (width < 1000) throw new Error("Use a picture at least 1000 pixels wide, so it is not blurry.");
  const canvas = el("canvas", { width: String(width),
    height: String(Math.round((picture.height * width) / picture.width)) });
  canvas.getContext("2d").drawImage(picture, 0, 0, canvas.width, canvas.height);
  for (const quality of [0.86, 0.78, 0.7, 0.6]) {
    const data = canvas.toDataURL("image/jpeg", quality).split(",")[1];
    if (data.length * 0.75 <= 450 * 1024) return data;
  }
  throw new Error("That picture is too detailed to make small enough. Try another.");
}

function uploadPhoto(event) {
  event.preventDefault();
  say("photo-done", "");
  const [file] = $("photo-file").files;
  if (!file) {
    showError("err-photo", "Choose a picture first.");
    return;
  }
  if (!$("photo-rights").checked) {
    showError("err-photo", "Tick the box: only upload pictures you may use.");
    return;
  }
  attempt(event.submitter, "err-photo", async () => {
    const data = await shrink(file);
    siteContent = await adminApi("/photos", { method: "POST", body: { data } });
    $("photo-form").reset();
    drawPhotos();
    say("photo-done", "Added. Look at the home page to see how it sits.");
  });
}

/* ---------- staff and activity ---------- */

function drawStaff({ staff, possible, two_step: twoStep }) {
  $("staff-form").hidden = !possible;
  $("two-step-state").textContent = !twoStep?.on
    ? "Two-step sign-in is off: it needs the phone code service (OTP_PROVIDER) and a username and password."
    : twoStep.owner
      ? "Two-step sign-in is on: on a new phone or computer, you and each staff member with a mobile number get a code by SMS."
      : "Two-step sign-in is on for staff with a mobile number. For your own sign-in, set ADMIN_PHONE on the server.";
  $("staff-hint").textContent = possible
    ? "A manager can do everything except settings, staff, backups and the activity log. "
      + "Bookings only: bookings, notes and blocked dates, with no money shown."
    : "To add staff, first set up your own username and password (set_admin_login.py).";
  $("staff-list").replaceChildren(...(staff.length ? staff.map((member) => {
    const change = (label, call, ask) => {
      const button = el("button", { type: "button", class: "link",
        "aria-label": `${label}: ${member.name}` }, label);
      button.addEventListener("click", () => {
        if (ask && !window.confirm(ask)) return;
        attempt(button, "err-staff", async () => {
          await call();
          await loadTeam();
        });
      });
      return button;
    };
    const path = `/staff/${member.id}`;
    return el("li", {},
      el("span", { class: "what" }, `${member.name} (${member.username})`),
      el("span", { class: "when" },
        `${ROLE_NAMES[member.role]}${member.active ? "" : ", turned off"}. `
        + (member.phone ? `Code at sign-in to ${member.phone}. ` : "No phone: no code at sign-in. ")
        + (member.email ? `Morning list to ${member.email}. ` : "No morning list. ")
        + (member.target ? `Target: ${plural(member.target, "booking")} a month` : "No target")),
      change(member.target ? "Change target" : "Set target", async () => {
        const typed = window.prompt(`Bookings a month ${member.name} aims to confirm. `
          + "0 for none.", String(member.target || ""));
        if (typed === null) return;
        const target = Number(typed.trim() || 0);
        await adminApi(path, { method: "PATCH", body: { target: Number.isInteger(target) ? target : -1 } });
        const me = await adminApi("/me");
        teamPeople = me.team;
      }),
      change(member.phone ? "Change phone" : "Add phone", async () => {
        const number = window.prompt(`Mobile number for ${member.name}'s sign-in code. `
          + "Leave it empty for none. They are signed out.", member.phone || "");
        if (number === null) return;
        await adminApi(path, { method: "PATCH", body: { phone: number.trim() } });
      }),
      change(member.email ? "Change email" : "Add email", async () => {
        const address = window.prompt(`Email for ${member.name}'s morning list. `
          + "Leave it empty for none.", member.email || "");
        if (address === null) return;
        await adminApi(path, { method: "PATCH", body: { email: address.trim() } });
      }),
      change(member.active ? "Turn off" : "Turn on",
        () => adminApi(path, { method: "PATCH", body: { active: !member.active } })),
      change("Remove", () => adminApi(path, { method: "DELETE" }),
        `Remove ${member.name}? They are signed out at once.`));
  }) : [el("li", { class: "hint" }, "No staff yet. Only you can sign in.")]));
}

function loadTeam() {
  return attempt(null, "err-staff", async () => {
    const [team, log] = await Promise.all([adminApi("/staff"), adminApi("/activity")]);
    drawStaff(team);
    activityRows = log.activity;
    drawActivity();
  });
}

let activityRows = []; // the activity log as last read

function drawActivity() {
  const find = $("activity-find").value.trim().toLowerCase();
  const rows = activityRows.filter((row) => !find
    || `${row.who} ${row.what} ${row.ref || ""}`.toLowerCase().includes(find));
  $("activity").replaceChildren(rows.length ? table(
    ["When", "Who", "What", "About"],
    rows.map((row) => [
      new Date(row.at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }),
      row.who, row.what, el("span", { class: "long" }, row.ref || "-"),
    ])) : el("p", { class: "hint" }, find ? "Nothing matches." : "Nothing yet."));
}

function addStaff(event) {
  event.preventDefault();
  say("staff-done", "");
  attempt(event.submitter, "err-staff", async () => {
    const member = await adminApi("/staff", {
      method: "POST",
      body: {
        name: $("staff-name").value, username: $("staff-username").value,
        password: $("staff-password").value, role: $("staff-role").value,
        ...($("staff-email").value.trim() ? { email: $("staff-email").value.trim() } : {}),
        ...($("staff-phone").value.trim() ? { phone: $("staff-phone").value.trim() } : {}),
      },
    });
    $("staff-form").reset();
    say("staff-done", `${member.name} can now sign in as ${member.username}. `
      + "Give them the password yourself.");
    await loadTeam();
  });
}

/* ---------- a vendor's private details and link ---------- */

function drawPrivate(vendor) {
  $("private-box").hidden = !vendor || !canMoney();
  const shows = vendor ? JSON.stringify([vendor.id, ...PRIVATE_FIELDS.map((f) => vendor[f]),
    vendor.has_link]) : "";
  if (shows === privateShows) return;
  const another = vendor?.id !== privateShows.split('"')[1];
  privateShows = shows;
  showError("err-private", "");
  showError("err-vendor-link", "");
  if (another) {
    say("private-done", "");
    $("vendor-link").replaceChildren();
  }
  if (!vendor) return;
  for (const name of PRIVATE_FIELDS) $(`private-${name}`).value = vendor[name] ?? "";
  $("link-off").hidden = !vendor.has_link;
  $("link-hint").textContent = vendor.has_link
    ? "They have a link. A new one replaces it."
    : "A page showing their bookings and your payments, with nothing about the families. "
      + "Anyone with the link can open it.";
}

function savePrivate(event) {
  event.preventDefault();
  const vendor = chosenVendor();
  say("private-done", "");
  attempt(event.submitter, "err-private", async () => {
    const body = Object.fromEntries(PRIVATE_FIELDS.map((name) => [name, $(`private-${name}`).value]));
    body.commission_percent = asNumber("private-commission_percent");
    await adminApi(`/vendors/${vendor.id}`, { method: "PATCH", body });
    await load();
    say("private-done", "Saved.");
  });
}

function makeVendorLink() {
  const vendor = chosenVendor();
  attempt($("link-make"), "err-vendor-link", async () => {
    const { url } = await adminApi(`/vendors/${vendor.id}/link`, { method: "POST" });
    await load();
    showLink("vendor-link", url, vendor.phone,
      `Hello ${vendor.contact_name || vendor.name}, your bookings and payments with us are here:`);
  });
}

function endVendorLink() {
  const vendor = chosenVendor();
  attempt($("link-off"), "err-vendor-link", async () => {
    await adminApi(`/vendors/${vendor.id}/link`, { method: "DELETE" });
    $("vendor-link").replaceChildren();
    await load();
  });
}

/* ---------- moving around, and signing out ---------- */

function routeSite() {
  const view = currentView();
  for (const id of ["err-reviews", "err-cost", "err-export", "err-site", "err-rate", "err-packages",
    "err-cities", "err-photo", "err-staff", "err-backup"]) {
    showError(id, "");
  }
  for (const id of ["rate-done", "site-done", "packages-done", "cities-done", "photo-done",
    "staff-done"]) {
    say(id, "");
  }
  if (view === "reviews") loadReviews();
  if (view === "reports") loadReports();
  if (["settings", "catalogue", "pricing", "promotions"].includes(view)) {
    contentFilled = false;
    loadContent();
  }
  if (view === "settings" || view === "activity") loadTeam();
}

function forgetSite() {
  siteContent = null;
  contentFilled = false;
  privateShows = "";
  reviewsRequest += 1;
  reportsRequest += 1;
  for (const form of ["rate-form", "site-form", "packages-form", "city-form", "photo-form",
    "staff-form", "vendor-private"]) {
    $(form).reset();
  }
  costData = null;
  for (const id of ["report-flow", "cash-late", "report-profit", "cost-list", "review-list", "report-cash", "report-gst", "package-rows", "city-list",
    "photo-list", "staff-list", "activity", "vendor-link"]) {
    $(id).replaceChildren();
  }
  $("badge-reviews").hidden = true;
  $("private-box").hidden = true;
}

for (const button of document.querySelectorAll("[data-export]")) {
  button.addEventListener("click", () => attempt(button, "err-export", () => downloadFile(
    `/export/${button.dataset.export}.csv`, `vihara-${button.dataset.export}-${today()}.csv`)));
}
$("backup").addEventListener("click", () => attempt($("backup"), "err-backup",
  () => downloadFile("/backup", `vihara-backup-${today()}.json.gz`)));
$("rate-form").addEventListener("submit", (event) => {
  event.preventDefault();
  saveContent(event.submitter, "err-rate", "rate-done",
    "Saved. New bookings use this rate; earlier ones keep theirs.",
    () => ({ commission_percent: asNumber("rate-usual") }));
});
$("site-form").addEventListener("submit", (event) => {
  event.preventDefault();
  saveContent(event.submitter, "err-site", "site-done", "Saved. The website shows it now.",
    () => ({ site: Object.fromEntries(SITE_FIELDS.map((n) => [n, $(`site-${n}`).value])) }));
});
$("packages-form").addEventListener("submit", (event) => {
  event.preventDefault();
  saveContent(event.submitter, "err-packages", "packages-done", "Saved.",
    () => ({ packages: readPackages() }));
});
$("package-add").addEventListener("click", () => $("package-rows").append(packageEditor()));
$("city-form").addEventListener("submit", addCity);
$("photo-form").addEventListener("submit", uploadPhoto);
$("staff-form").addEventListener("submit", addStaff);
$("activity-find").addEventListener("input", drawActivity);
$("vendor-private").addEventListener("submit", savePrivate);
$("link-make").addEventListener("click", makeVendorLink);
$("link-off").addEventListener("click", endVendorLink);
