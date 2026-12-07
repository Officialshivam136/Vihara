/* Vendors to pay: each vendor's share of a booking less what was sent to them. */

let payoutFilter = "done"; // "done": the work date has passed; "": everything still due

// One row for each vendor of each booking that still has money coming.
function payoutRows() {
  const names = new Map(allVendors.map((v) => [v.id, v]));
  const rows = [];
  for (const booking of records?.bookings || []) {
    if (!earns(booking) || !booking.vendor_money) continue;
    for (const money of booking.vendor_money) {
      if (!money.due) continue;
      const item = booking.items.find((i) => i.vendor_id === money.vendor_id);
      rows.push({ booking, item, vendor: names.get(money.vendor_id), ...money,
        done: item.service_date < today() });
    }
  }
  return rows.sort((a, b) => a.item.service_date.localeCompare(b.item.service_date));
}

// How the vendor can be paid, from what is written on their page.
function payWay(vendor) {
  if (vendor?.upi_id) return `UPI ${vendor.upi_id}`;
  if (vendor?.bank_account) return "Bank transfer";
  return "No UPI or bank details yet";
}

function drawPayouts() {
  if (!records) return;
  const rows = payoutRows();
  const done = rows.filter((r) => r.done);
  $("payout-totals").replaceChildren(
    tile("Due for work done", sum(done, "due")),
    tile("Due for weddings still to come", sum(rows.filter((r) => !r.done), "due")),
    tile("Family money held on these bookings",
      [...new Set(rows.map((r) => r.booking))].reduce((all, b) => all + Math.max(b.held, 0), 0)));
  for (const chip of $("payout-filter").children) {
    chip.setAttribute("aria-pressed", String(chip.dataset.payouts === payoutFilter));
  }
  const shown = payoutFilter === "done" ? done : rows;
  if (!shown.length) {
    $("payout-list").replaceChildren(el("p", { class: "hint" }, payoutFilter === "done"
      ? "Nobody is waiting to be paid for work already done." : "Nothing is due to any vendor."));
    return;
  }
  $("payout-list").replaceChildren(table(
    ["Vendor", "Work on", "Booking", "Their share", "Sent", "Due", "How to pay", ""],
    shown.map((row) => {
      const pay = el("button", { type: "button", class: "secondary" }, "Record payment");
      pay.addEventListener("click", () => go(`payments/${row.booking.id}`));
      return [
        row.vendor?.name || row.item.vendor_name,
        `${niceDate(row.item.service_date)}${row.done ? "" : " (to come)"}`,
        `${familyName(row.booking)}, ${row.booking.id.slice(0, 6)}`,
        rupees.format(row.share),
        rupees.format(row.paid),
        el("strong", {}, rupees.format(row.due)),
        payWay(row.vendor),
        pay,
      ];
    })));
}

for (const chip of $("payout-filter").children) {
  chip.addEventListener("click", () => {
    payoutFilter = chip.dataset.payouts;
    drawPayouts();
  });
}

function forgetPayouts() {
  payoutFilter = "done";
  $("payout-totals").replaceChildren();
  $("payout-list").replaceChildren();
}
