/* A vendor's packages, and the changes a vendor asked for from their own link. */

const MAX_PACKAGES = 6; // the server's limit
let packagesFor = ""; // the vendor and list the rows were filled from

// Names the admin page uses for what a vendor may change about themselves.
const OFFER_FIELDS = {
  price: "Price", packages: "Packages", options: "Extras", about: "About them",
  drive_url: "Google Drive folder", portfolio_url: "Website or Instagram",
};

function drawOffers(vendor) {
  $("packages-box").hidden = !vendor;
  if (vendor) drawPackages(vendor);
  drawProposal(vendor);
}

/* ---------- packages ---------- */

function drawPackages(vendor) {
  const shows = JSON.stringify([vendor.id, vendor.packages || []]);
  if (shows === packagesFor) return;
  packagesFor = shows;
  showError("err-offer-packages", "");
  $("offer-packages-saved").hidden = true;
  $("offer-package-rows").replaceChildren(...(vendor.packages || []).map(offerPackageRow));
  countPackages();
}

function offerPackageRow(entry = {}) {
  const name = el("input", { class: "package-name", maxlength: "40",
    placeholder: "For example, Gold", "aria-label": "Name of the package" });
  const price = el("input", { class: "package-price", type: "number", inputmode: "numeric",
    min: "1", step: "1", placeholder: "Rupees", "aria-label": "Price of the package in rupees" });
  const includes = el("textarea", { class: "package-includes", rows: "3",
    placeholder: "Two days\nOne album\nA short film",
    "aria-label": "What the package includes, one thing to a line" });
  name.value = entry.name || "";
  price.value = entry.price ?? "";
  includes.value = (entry.includes || []).join("\n");
  const remove = el("button", { type: "button", class: "link" }, "Remove");
  const row = el("div", { class: "package-row", ...(entry.id ? { "data-id": entry.id } : {}) },
    name, price, remove, includes);
  remove.addEventListener("click", () => {
    row.remove();
    $("offer-packages-saved").hidden = true;
    countPackages();
  });
  return row;
}

function countPackages() {
  $("offer-package-add").disabled = $("offer-package-rows").children.length >= MAX_PACKAGES;
}

async function savePackages(event) {
  event.preventDefault();
  const vendor = chosenVendor();
  showError("err-offer-packages", "");
  $("offer-packages-saved").hidden = true;
  const packages = [...$("offer-package-rows").children].map((row) => {
    const price = row.querySelector(".package-price").value;
    return {
      ...(row.dataset.id ? { id: row.dataset.id } : {}),
      name: row.querySelector(".package-name").value,
      price: price === "" ? null : Number(price),
      includes: row.querySelector(".package-includes").value.split("\n")
        .map((text) => text.trim()).filter(Boolean),
    };
  });
  const button = event.submitter;
  button.disabled = true;
  try {
    await adminApi(`/vendors/${vendor.id}`, { method: "PATCH", body: { packages } });
    packagesFor = ""; // show what the server now holds
    await load();
    $("offer-packages-saved").textContent = packages.length
      ? "Saved. Families choose one of these when they book."
      : "Saved. This vendor has no packages now: families pay the price.";
    $("offer-packages-saved").hidden = false;
  } catch (error) {
    showError("err-offer-packages", message(error.message));
  } finally {
    button.disabled = false;
  }
}

/* ---------- changes the vendor asked for ---------- */

function offerValue(field, value) {
  if (field === "price") return rupees.format(value);
  if (field === "packages") {
    return el("ul", {}, ...value.map((p) =>
      el("li", {}, `${p.name}, ${rupees.format(p.price)}: ${p.includes.join(", ")}`)));
  }
  if (field === "options") {
    return el("ul", {}, ...value.map((o) =>
      el("li", {}, `${o.name}, ${o.price ? rupees.format(o.price) : "free"}`)));
  }
  if (field.endsWith("_url")) {
    return el("a", { href: value, target: "_blank", rel: "noopener noreferrer" }, value);
  }
  return value;
}

function drawProposal(vendor) {
  const proposal = vendor?.proposal;
  $("proposal-box").hidden = !proposal;
  if (!proposal) return;
  $("proposal-when").textContent = `Sent from their private link on ${
    niceDate(indiaDay(proposal.sent_at))}. Families see none of it until you approve. `
    + "Open any link to check it works and shows their own work.";
  const rows = [
    ...Object.entries(proposal.changes).map(([field, value]) => el("div", { class: "proposal-row" },
      el("h3", {}, OFFER_FIELDS[field] || field),
      el("p", { class: "small" }, "Now: ",
        vendor[field] === undefined ? "nothing" : offerValue(field, vendor[field])),
      el("div", { class: "proposed" }, "Asked for: ", offerValue(field, value)))),
    ...proposal.removed.map((field) => el("div", { class: "proposal-row" },
      el("h3", {}, OFFER_FIELDS[field] || field),
      el("p", { class: "small" }, "Asked to remove it."))),
  ];
  $("proposal-list").replaceChildren(...rows);
}

async function decideProposal(approve) {
  const vendor = chosenVendor();
  if (!approve && !window.confirm(`Turn down ${vendor.name}'s changes?`)) return;
  showError("err-proposal", "");
  $("proposal-done").hidden = true;
  const buttons = [$("proposal-yes"), $("proposal-no")];
  buttons.forEach((button) => { button.disabled = true; });
  try {
    await adminApi(`/vendors/${vendor.id}/proposal`, { method: approve ? "POST" : "DELETE" });
    packagesFor = "";
    extrasFor = "";
    editorShows = "";
    await load();
    $("application-done").textContent = approve
      ? `${vendor.name}'s changes are live: families see them now.`
      : `${vendor.name}'s changes were turned down.`;
    $("application-done").hidden = false;
  } catch (error) {
    showError("err-proposal", message(error.message));
  } finally {
    buttons.forEach((button) => { button.disabled = false; });
  }
}

$("offer-packages").addEventListener("submit", savePackages);
$("offer-package-add").addEventListener("click", () => {
  $("offer-package-rows").append(offerPackageRow());
  countPackages();
  $("offer-package-rows").lastElementChild.querySelector("input").focus();
});
$("proposal-yes").addEventListener("click", () => decideProposal(true));
$("proposal-no").addEventListener("click", () => decideProposal(false));

function forgetOffers() {
  packagesFor = "";
  $("offer-package-rows").replaceChildren();
  $("proposal-list").replaceChildren();
  for (const id of ["packages-box", "proposal-box", "offer-packages-saved", "proposal-done"]) {
    $(id).hidden = true;
  }
  showError("err-offer-packages", "");
  showError("err-proposal", "");
}
