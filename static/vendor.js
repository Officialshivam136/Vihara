/* A vendor's own page, opened from the private link we send. The key sits after
   "#" in the address, so it is never written to a server's logs.
   Text from the server is only ever set as text, never as HTML. */
"use strict";

const METHOD_NAMES = { cash: "cash", upi: "UPI", bank: "bank transfer", card: "card",
  cheque: "cheque" };

const line = (label, value) => el("div", {}, el("dt", {}, label), el("dd", {}, value));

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

async function show() {
  const key = location.hash.slice(1);
  showError("err-page", "");
  $("totals").hidden = true;
  $("bookings").replaceChildren();
  try {
    const me = await api("/api/vendor/me", { headers: { "X-Vendor-Key": key }, cache: "no-store" });
    if (key !== location.hash.slice(1)) return;
    $("who").textContent = me.name;
    const sum = (field) => me.bookings.reduce((all, row) => all + row[field], 0);
    const upcoming = me.bookings.filter((r) => r.status === "confirmed" && r.date >= today());
    $("totals").replaceChildren(
      line("Upcoming bookings", String(upcoming.length)),
      line("Sent to you", rupees.format(sum("paid"))),
      line("Still due to you", rupees.format(sum("due"))));
    $("totals").hidden = false;
    // what is coming first, then what is past, newest first
    const ordered = [...upcoming, ...me.bookings.filter((r) => !upcoming.includes(r)).reverse()];
    $("bookings").replaceChildren(...(ordered.length ? ordered.map(card)
      : [el("p", { class: "hint" }, "No confirmed bookings yet.")]));
  } catch (error) {
    $("who").textContent = "Your bookings";
    showError("err-page", error.message.charAt(0).toUpperCase() + error.message.slice(1));
  }
}

window.addEventListener("hashchange", show);
show();
