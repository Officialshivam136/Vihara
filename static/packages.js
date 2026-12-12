/* Wedding packages: a set of services and a budget. The vendors are picked from
   those really free on the family's date, so a package is never an empty promise.
   Also what else can be changed from the admin page: words, contact and offer.
   Loaded before app.js, whose state and helpers are used once the page runs. */
"use strict";

const PACKAGES = []; // filled from the server by showSite
let bundleRule = null; // { min_services, percent }: money off bigger bundles
// Asked for once; hero.js uses it too. Without it the page keeps its own words.
const siteDetails = api("/api/site").catch(() => ({}));

function showSite(site) {
  PACKAGES.splice(0, PACKAGES.length, ...(site.packages || []));
  bundleRule = site.bundle_rule || null;
  $("packages").hidden = !PACKAGES.length;
  if (site.headline) {
    const headline = document.querySelector(".hero h1");
    headline.textContent = site.headline;
    headline.classList.add("own-words"); // wraps before it reaches the picture
  }
  if (site.lead) document.querySelector(".hero-lead").textContent = site.lead;
  if (site.about) document.querySelector(".foot-about").textContent = site.about;
  if (site.offer) {
    $("offer").textContent = site.offer
      + (site.offer_until ? ` (until ${niceDate(site.offer_until)})` : "");
    $("offer").hidden = false;
  }
  const contact = [
    ...(site.phone ? [el("a", { href: `tel:${site.phone.replace(/[^0-9+]/g, "")}` }, site.phone)] : []),
    ...(site.email ? [el("a", { href: `mailto:${site.email}` }, site.email)] : []),
  ];
  $("foot-contact").replaceChildren(...contact);
  $("foot-contact").hidden = !contact.length;
}

const packageNamed = (key) => PACKAGES.find((pack) => pack.key === key);
const inLakh = (amount) => `₹${Number((amount / 100000).toFixed(2))} Lakh`;

function drawPackageCards() {
  $("package-list").replaceChildren(...PACKAGES.map((pack) => el("li", {},
    el("div", { class: "package-text" },
      el("h3", {}, pack.name),
      el("p", {}, pack.about),
      el("strong", {}, `Up to ${inLakh(pack.budget)}`),
      ...(pack.offer ? [el("p", { class: "pack-offer" }, pack.offer)] : []),
      // Four services by name, so the cards stay close in height; the rest as a count.
      el("ul", { class: "chips", "aria-label": "Services included" },
        ...pack.services.slice(0, 4).map((category) => el("li", {}, service(category).short)),
        ...(pack.services.length > 4 ? [el("li", { class: "chip-more" },
          `+${pack.services.length - 4} more`,
          el("span", { class: "trap" },
            `: ${pack.services.slice(4).map((category) => service(category).short).join(", ")}`))]
          : [])),
      el("div", { class: "package-foot" },
        el("a", { class: "outline", href: `#/package/${pack.key}` },
          "See who is in it", icon("arrow")))))));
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
    el("img", { src: vendor ? photoOf(category, vendor) : pictureFor(category), alt: "" }),
    el("span", { class: "what" },
      el("strong", {}, service(category).label),
      el("span", {}, vendor ? vendor.name : note)),
    el("span", { class: "amount" }, vendor ? rupees.format(vendor.price) : ""),
    vendor
      ? el("a", { class: "edit", href: `#/vendor/${vendor.id}${hasWork(vendor) ? "/work" : ""}` },
        hasWork(vendor) ? "See work" : "View")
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
    state.extras = {};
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
