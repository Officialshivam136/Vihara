/* Wedding packages: a set of services and a budget. The vendors are picked from
   those really free on the family's date, so a package is never an empty promise.
   Loaded before app.js, whose state and helpers are used once the page runs. */
"use strict";

const PACKAGES = [
  {
    key: "intimate", name: "Intimate Wedding", about: "For close family and friends",
    budget: 400000, picture: "package-intimate",
    services: ["photographer", "caterer", "decorator", "makeup"],
  },
  {
    key: "classic", name: "Classic Wedding", about: "The full ceremony, with a venue",
    budget: 800000, picture: "package-classic",
    services: ["venue", "photographer", "caterer", "decorator", "makeup", "mehendi", "invites"],
  },
  {
    key: "premium", name: "Premium Wedding", about: "A bigger celebration, with music",
    budget: 1500000, picture: "package-premium",
    services: ["venue", "photographer", "caterer", "decorator", "makeup", "mehendi", "invites",
      "entertainment"],
  },
  {
    key: "royal", name: "Royal Wedding", about: "Every service, and a honeymoon",
    budget: 2500000, picture: "package-royal",
    services: ["venue", "photographer", "caterer", "decorator", "makeup", "mehendi", "invites",
      "entertainment", "honeymoon"],
  },
];

const packageNamed = (key) => PACKAGES.find((pack) => pack.key === key);
const inLakh = (amount) => `₹${amount / 100000} Lakh`;

function drawPackageCards() {
  $("package-list").replaceChildren(...PACKAGES.map((pack) => el("li", {},
    el("img", { src: `/static/photos/${pack.picture}.jpg`, alt: "", loading: "lazy" }),
    el("div", { class: "package-text" },
      el("h3", {}, pack.name),
      el("p", {}, pack.about),
      el("strong", {}, `Up to ${inLakh(pack.budget)}`),
      el("ul", { class: "chips", "aria-label": "Services included" },
        ...pack.services.map((category) => el("li", {}, service(category).short))),
      el("a", { class: "outline", href: `#/package/${pack.key}` },
        "See who is in it", icon("arrow"))))));
}

/* Take the cheapest free vendor for each service, then spend what is left of the
   budget on the biggest steps up in rating. */
function fitPackage(pack) {
  const free = (category) => state.vendors[category] || [];
  const have = pack.services.filter((category) => free(category).length);
  const picks = Object.fromEntries(have.map((category) => [category,
    [...free(category)].sort((a, b) => a.price - b.price || b.rating - a.rating)[0]]));
  let sum = have.reduce((all, category) => all + picks[category].price, 0);
  for (;;) {
    let best = null;
    for (const category of have) {
      for (const vendor of free(category)) {
        const gain = vendor.rating - picks[category].rating;
        const extra = vendor.price - picks[category].price;
        if (gain <= 0 || sum + extra > pack.budget) continue;
        if (!best || gain > best.gain || (gain === best.gain && extra < best.extra)) {
          best = { category, vendor, gain, extra };
        }
      }
    }
    if (!best) break;
    picks[best.category] = best.vendor;
    sum += best.extra;
  }
  return { picks, sum, missing: pack.services.filter((category) => !have.includes(category)) };
}

function packageRow(category, vendor, note) {
  return el("li", { "data-service": category, class: vendor ? "" : "missing" },
    el("img", { src: pictureFor(category), alt: "" }),
    el("span", { class: "what" },
      el("strong", {}, service(category).label),
      el("span", {}, vendor ? vendor.name : note)),
    el("span", { class: "amount" }, vendor ? rupees.format(vendor.price) : ""),
    vendor
      ? el("a", { class: "edit", href: `#/vendor/${vendor.id}` }, "View")
      : el("span", { class: "edit" }));
}

function drawPackage() {
  const pack = packageNamed(state.pack);
  if (!pack) return;
  const fit = state.ready ? fitPackage(pack) : null;
  const rows = pack.services.map((category) => packageRow(category, fit?.picks[category],
    fit ? `No one free in ${state.city} yet` : "Choose your city and date"));

  const count = fit ? Object.keys(fit.picks).length : 0;
  const use = el("button", { type: "button", class: "primary wide", id: "package-use" },
    "Use this package");
  use.disabled = !count;
  use.addEventListener("click", () => {
    state.selected = { ...fit.picks };
    state.budget = pack.budget;
    $("budget").value = String(pack.budget);
    $("notice").hidden = true;
    syncSelection();
    location.hash = "#/bundle";
  });

  const left = fit ? pack.budget - fit.sum : 0;
  $("package-page").replaceChildren(
    el("div", { class: "builder" },
      el("ul", { class: "builder-list plain" }, ...rows),
      el("div", { class: "summary panel" },
        el("h2", {}, "This package"),
        el("p", { class: "summary-line" }, el("span", {}, "Budget"),
          el("strong", {}, rupees.format(pack.budget))),
        ...(fit ? [
          el("p", { class: "summary-line" },
            el("span", {}, `Total (${count} of ${pack.services.length} services)`),
            el("strong", { id: "package-total" }, rupees.format(fit.sum))),
          el("p", { class: `summary-line remaining${left < 0 ? " over" : ""}` },
            el("span", {}, left < 0 ? "Over budget by" : "Left over"),
            el("strong", {}, rupees.format(Math.abs(left)))),
        ] : [el("p", { class: "hint" }, "Choose your city and wedding date to see the vendors.")]),
        use,
        el("p", { class: "hint small" }, "You can change any vendor before you book."))));
}
