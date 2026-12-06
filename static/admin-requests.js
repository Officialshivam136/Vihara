/* Admin: families asking to see, correct or erase their details. Loaded before
   admin.js. Text from the server is only ever set as text, never as HTML. */
"use strict";

let privacyRequests = []; // as last read from the server

const REQUEST_KINDS = {
  see: "See their details",
  correct: "Correct their details",
  withdraw: "Withdraw their agreement",
  erase: "Have their details erased",
};
// What to do for each, in this admin panel.
const REQUEST_STEPS = {
  see: "Send them what their bookings hold: open a booking to read it.",
  correct: "Change the booking under Manage.",
  withdraw: "Cancel bookings that have not happened yet.",
  erase: "Cancel the booking if it is still on, then use Erase family details on it.",
};

const daysSince = (day) => Math.round((Date.parse(today()) - Date.parse(day)) / 86400000);

function drawRequests() {
  const open = privacyRequests.filter((r) => r.status === "open").length;
  $("badge-requests").textContent = String(open);
  $("badge-requests").hidden = !open;
  $("request-list").replaceChildren(...(privacyRequests.length
    ? privacyRequests.map(requestCard)
    : [el("p", { class: "hint" }, "No requests yet.")]));
}

function requestCard(asked) {
  const waited = daysSince(asked.received);
  const when = `Received ${niceDate(asked.received)}`
    + (asked.status === "open" ? `, ${waited === 0 ? "today" : `${plural(waited, "day")} ago`}` : "");
  const card = el("article", { class: "booking" },
    el("h3", {}, el("span", { class: "long" }, asked.name),
      el("span", { class: `status ${asked.status === "open" ? "pending" : "completed"}` },
        asked.status === "open" ? "open" : "done")),
    el("p", {}, el("strong", {}, REQUEST_KINDS[asked.kind])),
    el("p", { class: "small" }, phoneLink(asked.phone), `. ${when}.`),
    ...(asked.details ? [el("p", {}, asked.details)] : []));
  if (asked.status === "done") {
    card.append(el("p", { class: "small" }, `Done on ${niceDate(asked.done_on)}.`
      + (asked.answer ? ` ${asked.answer}` : "")));
    card.append(el("div", { class: "actions" }, answerButton(asked, "open", "Reopen", "secondary")));
    return card;
  }
  card.append(el("p", { class: "hint small" }, REQUEST_STEPS[asked.kind]));
  card.append(asked.bookings.length
    ? el("p", { class: "small" }, "Their bookings: ", ...asked.bookings.flatMap((id, i) => {
      const open = el("button", { type: "button", class: "link", title: id }, id.slice(0, 6));
      open.addEventListener("click", () => openBookings("", id));
      return i ? [", ", open] : [open];
    }))
    : el("p", { class: "small" }, "No bookings with this phone number."));
  const answer = el("input", { maxlength: "300", "aria-label": "What you did (optional)",
    placeholder: "What you did (optional)" });
  card.append(answer, el("div", { class: "actions" },
    answerButton(asked, "done", "Mark done", "primary", answer)));
  return card;
}

function answerButton(asked, status, label, kind, answer = null) {
  const button = el("button", { type: "button", class: kind }, label);
  button.addEventListener("click", () => attempt(button, "err-requests", async () => {
    const reply = await adminApi(`/requests/${asked.id}`, {
      method: "PATCH", body: { status, ...(answer ? { answer: answer.value } : {}) },
    });
    privacyRequests = reply.requests;
    drawRequests();
    if (records) drawActions();
  }));
  return button;
}

function saveRequest(event) {
  event.preventDefault();
  say("request-done", "");
  attempt(event.submitter, "err-request", async () => {
    const reply = await adminApi("/requests", {
      method: "POST",
      body: {
        name: $("request-name").value, phone: $("request-phone").value,
        kind: $("request-kind").value, received: $("request-received").value,
        details: $("request-details").value,
      },
    });
    privacyRequests = reply.requests;
    $("request-form").reset();
    $("request-received").value = today();
    drawRequests();
    if (records) drawActions();
    say("request-done", "Saved. Call the number on their booking to check it is them.");
  });
}

function routeRequests() {
  showError("err-request", "");
  showError("err-requests", "");
  say("request-done", "");
  $("request-received").max = today();
  if (!$("request-received").value) $("request-received").value = today();
}

function forgetRequests() {
  privacyRequests = [];
  $("request-form").reset();
  $("badge-requests").hidden = true;
}

$("request-form").addEventListener("submit", saveRequest);
