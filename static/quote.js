/* A quote the team sent: the vendors, the total, and a way to book them. */
"use strict";

const key = decodeURIComponent(location.pathname.split("/")[2] || "");

function bookedWords(id) {
  $("quote-done-words").textContent = `Your booking ID is ${id}. Keep it: you can see your `
    + "booking with it any time. Each vendor now confirms your date, and we call you soon.";
  $("quote-booking-link").href = `/app#/booking/${encodeURIComponent(id)}`;
  $("quote-done").hidden = false;
}

function drawQuote(quote) {
  $("quote-title").textContent = `Wedding quote for ${quote.name}`;
  $("quote-about").textContent = `${quote.city}, ${niceDate(quote.event_date)}`
    + (quote.guests ? `, ${quote.guests} guests` : "")
    + (quote.status === "open" ? `. This quote is good until ${niceDate(quote.valid_until)}.` : ".");
  if (quote.note) {
    $("quote-note").textContent = quote.note;
    $("quote-note").hidden = false;
  }
  $("quote-lines").replaceChildren(...quote.lines.map((line) => el("li", {},
    el("div", {},
      el("strong", {}, line.vendor),
      el("span", { class: "hint small" }, ` ${line.service}, ${niceDate(line.date)}`),
      ...(line.package ? [el("p", { class: "small" }, `${line.package} package`
        + (line.includes?.length ? `: ${line.includes.join(", ")}` : ""))] : []),
      ...(line.extras ? [el("p", { class: "small" }, `With ${line.extras.join(", ")}`)] : [])),
    el("span", { class: "amount" }, rupees.format(line.price)))));
  $("quote-total").textContent = rupees.format(quote.total);
  if (quote.refund_words) {
    $("quote-refund").textContent = quote.refund_words;
    $("quote-refund").hidden = false;
  }
  if (quote.status === "open") $("quote-accept").hidden = false;
  else if (quote.status === "accepted" && quote.booking_id) bookedWords(quote.booking_id);
  else {
    showError("quote-error", quote.status === "expired"
      ? "This quote has expired. Contact us and we will send you a new one."
      : "This quote was withdrawn. Contact us for a new one.");
  }
  $("quote").hidden = false;
}

async function start() {
  try {
    drawQuote(await api(`/api/quotes/${encodeURIComponent(key)}`));
  } catch (error) {
    showError("quote-error", error.message.charAt(0).toUpperCase() + error.message.slice(1));
  } finally {
    $("quote-loading").hidden = true;
  }
}

$("quote-accept").addEventListener("submit", async (event) => {
  event.preventDefault();
  showError("err-quote", "");
  if (!$("quote-consent").checked) {
    showError("err-quote", "Tick the box to agree, so we can share your details with the vendors.");
    return;
  }
  const button = event.submitter;
  button.disabled = true;
  try {
    const reply = await api(`/api/quotes/${encodeURIComponent(key)}/accept`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ consent: true }),
    });
    $("quote-accept").hidden = true;
    bookedWords(reply.booking_id);
    $("quote-done").scrollIntoView({ block: "center" });
  } catch (error) {
    showError("err-quote", error.message.charAt(0).toUpperCase() + error.message.slice(1));
    button.disabled = false;
  }
});

start();
