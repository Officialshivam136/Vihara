/* Admin: who looks after each booking, each person's own work for today, and the
   reminders that go to families. Loaded before admin.js.
   Text from the server is only ever set as text, never as HTML. */
"use strict";

let myId = ""; // "owner" or this staff member's id
let teamPeople = []; // everyone a booking can be handed to: [{ id, name }]
let remindRequest = 0;

const OPEN_STATUSES = ["pending", "confirmed"];

function personName(id) {
  if (!id) return "Nobody";
  if (id === myId) return "You";
  return teamPeople.find((p) => p.id === id)?.name || "Someone no longer on the team";
}

/* ---------- who looks after a booking ---------- */

function handlerChoice(booking) {
  const select = el("select", { "aria-label": `Who looks after ${familyName(booking)}` },
    el("option", { value: "" }, "Nobody yet"),
    ...teamPeople.map((p) => el("option", { value: p.id }, p.id === myId ? `${p.name} (you)` : p.name)));
  // Someone who has left still shows, until it is handed on.
  if (booking.assigned_to && !teamPeople.some((p) => p.id === booking.assigned_to)) {
    select.append(el("option", { value: booking.assigned_to }, personName(booking.assigned_to)));
  }
  select.value = booking.assigned_to || "";
  const error = el("span", { class: "error", role: "alert" });
  error.hidden = true;
  select.addEventListener("change", async () => {
    select.disabled = true;
    error.hidden = true;
    try {
      await adminApi(`/bookings/${encodeURIComponent(booking.id)}/assign`,
        { method: "PUT", body: { to: select.value } });
      await load();
    } catch (err) {
      error.textContent = message(err.message);
      error.hidden = false;
      select.disabled = false;
    }
  });
  return el("p", { class: "handler" }, el("label", {}, "Looked after by ", select), error);
}

// The choices of the "Looked after by" filter on Bookings.
function fillHandlerFilter() {
  const select = $("filter-who");
  const chosen = select.value;
  select.replaceChildren(el("option", { value: "" }, "Anyone"),
    el("option", { value: "me" }, "Me"),
    el("option", { value: "nobody" }, "Nobody yet"),
    ...teamPeople.filter((p) => p.id !== myId).map((p) => el("option", { value: p.id }, p.name)));
  select.value = [...select.options].some((o) => o.value === chosen) ? chosen : "";
}

function handledBy(booking, choice) {
  if (!choice) return true;
  if (choice === "me") return booking.assigned_to === myId;
  if (choice === "nobody") return !booking.assigned_to;
  return booking.assigned_to === choice;
}

/* ---------- my work ---------- */

function workRow(booking, { showFollow = false } = {}) {
  const open = el("button", { type: "button", class: "link" }, familyName(booking));
  open.addEventListener("click", () => go(`manage/${booking.id}`));
  return [
    open,
    booking.erased ? "" : phoneLink(booking.customer_phone),
    `${niceDate(booking.event_date)}, ${booking.city}`,
    el("span", { class: `status ${booking.status}` }, booking.status),
    ...(showFollow ? [el("span", { class: booking.follow_up < today() ? "overdue" : "" },
      booking.follow_up < today() ? `${niceDate(booking.follow_up)}, late` : "Today")] : []),
  ];
}

// Bookings confirmed this month (India time) by each person, against their target.
function drawTargets() {
  const month = today().slice(0, 7);
  const won = (id) => records.bookings.filter((b) => b.assigned_to === id && b.confirmed_at
    && ["confirmed", "completed"].includes(b.status)
    && indiaDay(b.confirmed_at).slice(0, 7) === month);
  // Someone taking bookings sees their own line; a manager or the owner sees everyone with a target.
  const shown = teamPeople.filter((p) => p.target && (canMoney() || p.id === myId));
  $("targets-box").hidden = !shown.length;
  $("targets").replaceChildren(shown.length ? table(
    ["Who", "Confirmed", "Target", "Done", ...(canMoney() ? ["Commission"] : [])],
    shown.map((p) => {
      const mine = won(p.id);
      const done = Math.round((mine.length * 100) / p.target);
      const fill = el("span");
      fill.style.width = `${Math.min(done, 100)}%`; // set in script: the page allows no inline styles
      const bar = el("span", { class: "target-bar", title: `${done}%` }, fill);
      return [p.id === myId ? `${p.name} (you)` : p.name, String(mine.length), String(p.target),
        el("span", { class: "target-done" }, bar, `${done}%`),
        ...(canMoney() ? [rupees.format(mine.reduce((all, b) => all + b.commission, 0))] : [])];
    })) : "");
}

function drawMyWork() {
  if (!records) return;
  const mine = records.bookings.filter((b) => b.assigned_to === myId);
  const calls = mine.filter((b) => b.follow_up && b.follow_up <= today() && !b.erased)
    .sort((a, b) => a.follow_up.localeCompare(b.follow_up));
  const active = mine.filter((b) => OPEN_STATUSES.includes(b.status))
    .sort((a, b) => a.event_date.localeCompare(b.event_date));
  const nobody = records.bookings.filter((b) => !b.assigned_to && OPEN_STATUSES.includes(b.status))
    .sort((a, b) => a.event_date.localeCompare(b.event_date));

  $("my-calls-about").textContent = calls.length
    ? `${plural(calls.length, "family")} to call today.`
    : "No calls due today. Set a call-back date under Manage on any booking.";
  $("my-calls").replaceChildren(calls.length
    ? table(["Family", "Phone", "Wedding", "Status", "Call back"],
      calls.map((b) => workRow(b, { showFollow: true }))) : "");
  $("my-bookings-about").textContent = active.length
    ? `${plural(active.length, "booking")} pending or confirmed, soonest wedding first.`
    : "No pending or confirmed bookings are handed to you.";
  $("my-bookings").replaceChildren(active.length
    ? table(["Family", "Phone", "Wedding", "Status"], active.map((b) => workRow(b))) : "");
  $("nobody-about").textContent = nobody.length
    ? `${plural(nobody.length, "booking")} with nobody looking after them. Open one to choose who looks after it.`
    : "Every open booking has someone looking after it.";
  $("nobody-list").replaceChildren(nobody.length
    ? table(["Family", "Phone", "Wedding", "Status"], nobody.map((b) => workRow(b))) : "");
  drawTargets();
  const due = calls.length;
  $("badge-mywork").textContent = String(due);
  $("badge-mywork").hidden = !due;
}

/* ---------- reminders to families ---------- */

async function loadReminders() {
  const request = ++remindRequest;
  showError("err-remind", "");
  try {
    const [data, morning] = await Promise.all([adminApi("/reminders"), adminApi("/alerts")]);
    if (request !== remindRequest) return;
    drawReminders(data);
    drawAlerts(morning);
  } catch (error) {
    if (request === remindRequest) showError("err-remind", message(error.message));
  }
}

function drawReminders(data) {
  const way = (on, yes, no) => el("li", { class: on ? "on" : "off" }, on ? yes : no);
  $("remind-ways").replaceChildren(
    way(data.email, "Email: on, for families who gave an address.",
      "Email: off. Set it up to email reminders (see set_email.py)."),
    way(data.whatsapp, "WhatsApp: on, for Indian mobile numbers.",
      "WhatsApp: off. It needs a Twilio WhatsApp sender and two approved templates (see the README)."),
    way(data.daily, "Sent by themselves every morning at 9:30.",
      "Not sent by themselves yet: CRON_SECRET is not set. Use the button below meanwhile."));
  $("remind-run").disabled = !data.email && !data.whatsapp;
  const channels = (list) => list.map((c) => (c === "email" ? "Email" : "WhatsApp")).join(", ");
  const open = (id, name) => {
    const button = el("button", { type: "button", class: "link" }, name);
    button.addEventListener("click", () => go(`manage/${id}`));
    return button;
  };
  $("remind-coming").replaceChildren(data.coming.length
    ? table(["Goes on", "Family", "About", "By"], data.coming.map((r) => [
      r.day === today() ? "Today" : niceDate(r.day), open(r.booking_id, r.name), r.about,
      channels(r.channels)]))
    : el("p", { class: "hint" }, data.email || data.whatsapp
      ? "Nothing is due in the next two weeks."
      : "Nothing can go until email or WhatsApp is set up."));
  $("remind-recent").replaceChildren(data.recent.length
    ? table(["Sent", "Family", "About", "By"], data.recent.map((r) => [
      niceDate(indiaDay(r.at)), open(r.booking_id, r.name), r.about, channels([r.channel])]))
    : el("p", { class: "hint" }, "None sent yet."));
}

async function runReminders(event) {
  const button = event.currentTarget;
  button.disabled = true;
  $("remind-done").hidden = true;
  showError("err-remind", "");
  try {
    const sent = await adminApi("/reminders/run", { method: "POST" });
    const parts = [plural(sent.email, "email"), `${sent.whatsapp} on WhatsApp`];
    $("remind-done").textContent = `Sent ${parts.join(" and ")}.`
      + (sent.failed ? ` ${sent.failed} did not go: they are tried again on the next run.` : "");
    $("remind-done").hidden = false;
    await loadReminders();
    load();
  } catch (error) {
    showError("err-remind", message(error.message));
  } finally {
    button.disabled = false;
  }
}

/* ---------- the team's morning email ---------- */

function drawAlerts(data) {
  const names = data.people.map((p) => p.name);
  const sentNote = data.sent_today ? ` ${plural(data.sent_today, "email")} sent today.` : "";
  $("alerts-who").textContent = !data.email
    ? "Email is not set up, so no morning email goes (see set_email.py)."
    : names.length ? `Goes to: ${names.join(", ")}.${sentNote}`
      : "Nobody gets it yet: add your address in Settings, or staff addresses there.";
  $("alerts-run").disabled = !data.email || !names.length;
  $("alerts-preview").replaceChildren(...(data.sections.length
    ? data.sections.map((section) => el("div", { class: "alert-section" },
      el("h4", {}, `${section.heading} (${section.count})`),
      el("ul", {}, ...section.lines.map((text) => el("li", {}, text)),
        ...(section.more ? [el("li", { class: "hint" }, `and ${section.more} more`)] : []))))
    : [el("p", { class: "hint" }, "Nothing needs doing today.")]));
}

async function runAlerts(event) {
  const button = event.currentTarget;
  button.disabled = true;
  $("alerts-done").hidden = true;
  showError("err-alerts", "");
  try {
    const sent = await adminApi("/alerts/run", { method: "POST" });
    $("alerts-done").textContent = `Sent ${plural(sent.sent, "email")}.`
      + (sent.already ? ` ${sent.already} already had today's.` : "")
      + (sent.nothing ? ` ${sent.nothing} had nothing to do.` : "")
      + (sent.failed ? ` ${sent.failed} did not go.` : "");
    $("alerts-done").hidden = false;
    await loadReminders();
  } catch (error) {
    showError("err-alerts", message(error.message));
  } finally {
    button.disabled = false;
  }
}

async function saveAlertsEmail(event) {
  event.preventDefault();
  showError("err-alerts-email", "");
  $("alerts-email-saved").hidden = true;
  const button = event.submitter;
  button.disabled = true;
  try {
    savedSettings = await adminApi("/settings", { method: "PATCH",
      body: { alerts_email: $("set-alerts_email").value.trim() } });
    $("alerts-email-saved").textContent = savedSettings.alerts_email
      ? `Saved. Your list goes to ${savedSettings.alerts_email} each morning.`
      : "Saved. You get no morning email.";
    $("alerts-email-saved").hidden = false;
  } catch (error) {
    showError("err-alerts-email", message(error.message));
  } finally {
    button.disabled = false;
  }
}

$("alerts-run").addEventListener("click", runAlerts);
$("alerts-form").addEventListener("submit", saveAlertsEmail);
$("remind-run").addEventListener("click", runReminders);
$("filter-who").addEventListener("change", () => drawBookings());

/* ---------- moving around, and signing out ---------- */

function routeTeam() {
  if (currentView() === "reminders") loadReminders();
  if (currentView() === "mywork") drawMyWork();
}

function forgetTeam() {
  myId = "";
  teamPeople = [];
  remindRequest += 1;
  for (const id of ["my-calls", "my-bookings", "nobody-list", "remind-ways", "remind-coming",
    "remind-recent", "alerts-preview"]) {
    $(id).replaceChildren();
  }
  for (const id of ["my-calls-about", "my-bookings-about", "nobody-about", "badge-mywork"]) {
    $(id).textContent = "";
  }
  $("badge-mywork").hidden = true;
  $("alerts-done").hidden = true;
  $("alerts-who").textContent = "";
  showError("err-alerts", "");
  $("remind-done").hidden = true;
  showError("err-remind", "");
  $("filter-who").replaceChildren(el("option", { value: "" }, "Anyone"));
}
