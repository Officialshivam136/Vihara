/* Customer pages: home, vendors, bundle, checkout and confirmation. No framework.
   Packages are in packages.js and vendor registration in join.js.
   Text from the server is only ever set as text, never as HTML. */
"use strict";

// The installed app lives at /app, so that it never overlaps the other one.
if (location.pathname === "/") history.replaceState(null, "", `/app${location.hash}`);

const HONEYMOON = "honeymoon";

// What each service is called, and the pictures shown for it. The pictures are
// for illustration: they are not any vendor's own work. "kinds" is the line under
// the service's picture on the home page: the styles ideas.js shows for it.
const SERVICES = {
  photographer: {
    icon: "camera",
    short: "Photography", label: "Photography", title: "Photographers", one: "photographer",
    about: "Wedding photography and films of your day.",
    kinds: "Photos, films and pre-wedding shoots",
    photos: ["photography", "couple", "package-classic"],
  },
  caterer: {
    icon: "food",
    short: "Catering", label: "Catering & Food", title: "Caterers", one: "caterer",
    about: "Food and service for your guests.",
    kinds: "Thalis, buffets, tandoor and sweets",
    photos: ["catering"],
  },
  decorator: {
    icon: "lamp",
    short: "Decor", label: "Decor & Lighting", title: "Decorators", one: "decorator",
    about: "Mandap, stage, flowers and lighting.",
    kinds: "Mandap, stage, flowers and lights",
    photos: ["decor", "decor-2", "package-premium"],
  },
  venue: {
    icon: "venue",
    short: "Venue", label: "Venues", title: "Venues", one: "venue",
    about: "A place for your celebration.",
    kinds: "Banquet halls, heritage and palace venues",
    photos: ["venues", "package-royal"],
  },
  makeup: {
    icon: "brush",
    short: "Makeup", label: "Makeup & Beauty", title: "Makeup artists", one: "makeup artist",
    about: "Bridal and groom looks for your functions.",
    kinds: "Bridal looks, soft glam and jewellery",
    photos: ["makeup"],
  },
  entertainment: {
    icon: "music",
    short: "Music", label: "Entertainment", title: "Entertainment", one: "entertainment act",
    about: "Music and performers for your functions.",
    kinds: "Dhol, DJ, live bands and dancers",
    photos: ["entertainment"],
  },
  invites: {
    icon: "envelope",
    short: "Invites", label: "Invites & Gifting", title: "Invitation makers", one: "invitation maker",
    about: "Invitations, favors and gifts.",
    kinds: "Cards, mithai boxes and hampers",
    photos: ["invites"],
  },
  mehendi: {
    icon: "sparkle",
    short: "Mehendi", label: "Mehendi", title: "Mehendi artists", one: "mehendi artist",
    about: "Mehendi for the bride and family.",
    photos: ["mehendi", "more"],
  },
  honeymoon: {
    icon: "pin",
    short: "Honeymoon", label: "Honeymoon", title: "Honeymoon partners", one: "honeymoon partner",
    about: "Help with your first trip together.",
    photos: ["honeymoon"],
  },
};
const MORE = ["mehendi", HONEYMOON]; // listed together on the "More Services" page

const service = (category) => SERVICES[category]
  || { short: category, label: category, title: category, one: category, about: "", photos: ["venues"] };

// The same vendor always gets the same picture.
function pictureFor(category, id = "") {
  const { photos } = service(category);
  const start = Number.parseInt(id.slice(-4), 16) || 0;
  return `/static/photos/${photos[start % photos.length]}.jpg`;
}

// The slider's stops. The last one means any price.
const PRICE_STOPS = [25000, 50000, 100000, 200000, 500000, 0];

const state = {
  categories: [],
  cities: { main: [], other: [], beyond: [] },
  commission: 10,
  pack: "",         // the package page being shown
  directory: [],    // every vendor, whatever the date
  vendors: {},      // category -> vendors free on the relevant date
  selected: {},     // category -> vendor
  extras: {},       // vendor id -> ids of the extras ticked
  packages: {},     // vendor id -> id of the package chosen; the cheapest until then
  city: "",
  date: "",
  honeymoonDate: "",
  honeymoonDateChosen: false, // false: it follows the wedding date
  ready: false,     // the lists match the current city and dates
  maxPrice: 0,      // filters: 0 means any
  minRating: 0,
  sort: "rating",
  words: "",        // part of a vendor's name
  view: "home",
  finderOpen: false, // a phone shows the search made in full, not in one line
  category: "",     // listing: one service, "more", or "" for all
  vendor: "",       // the vendor page being shown
  budget: 0,
  request: 0,       // newest search, so slower older ones are ignored
  phoneCheck: false, // the server wants a code sent to the phone
  channels: ["sms"], // how that code can be sent, the first offered first
  email: false,     // the server emails the booking ID and invoice
  sentWith: null,   // { id, email } of the booking just sent from this page
  codeFor: "",      // the phone number the code was sent to
  token: "",        // proof that a code was entered
  tokenFor: "",     // for this phone number
  discount: null,   // { discount, code, words } from the server, before booking
};

// Turn an API error into readable text and say which field it belongs to.
function explain(message) {
  const rules = [
    [/^customer_name/, "customer_name"],
    [/^customer_phone/, "customer_phone"],
    [/^customer_email is required/, "customer_email",
      "Enter your email: we send your booking ID there."],
    [/^customer_email/, "customer_email", "Enter an email address, like name@gmail.com"],
    [/^consent /, "consent", "Please tick the box to agree to the privacy notice."],
    [/^guests /, "guests"],
    [/^discount_code/, "discount_code", null],
    [/^code /, "code"],
    [/^phone_token/, "general", "Please check your phone number with a new code."],
    [/^(.+) is no longer taking bookings$/, "vendor"],
    [/^(.+) no longer offers an extra you chose$/, "vendor",
      "One of the extras you chose is no longer offered. Please check your bundle and send it again."],
    [/service_date/, "honeymoon"],
    [/^event_date/, "event_date"],
    [/^city/, "city"],
    [/^date /, "date"],
    [/^(.+) is not available on /, "vendor"],
    [/^(.+) does not operate in /, "vendor"],
    [/can only have one (\w+)$/, "category"],
    [/^items /, "items", "Choose at least one vendor."],
    [/vendor_id|^vendor .+ does not exist/, "items",
      "Something in your bundle is out of date. Remove it and choose again."],
  ];
  const labels = {
    customer_name: "your name",
    customer_phone: "phone number",
    event_date: "wedding date",
    service_date: "travel date",
    discount_code: "discount code",
  };
  let text = message
    .replace(/[a-z]+_[a-z]+/g, (word) => labels[word] || word)
    .replace(/\d{4}-\d{2}-\d{2}/g, (iso) => niceDate(iso));
  // A message that opens with a vendor's name keeps the name as typed.
  if (!/ (is not available on|does not operate in|is no longer taking|no longer offers) /.test(message)) {
    text = text.charAt(0).toUpperCase() + text.slice(1);
  }

  for (const [pattern, field, replacement] of rules) {
    const match = message.match(pattern);
    if (match) return { field, match: match[1], text: replacement || text };
  }
  return { field: "general", text };
}

/* ---------- search ---------- */

// The same limits as the server.
const plusDays = (iso, days) =>
  new Date(Date.parse(`${iso}T00:00:00Z`) + days * 86400000).toISOString().slice(0, 10);
const latestWedding = () => plusDays(today(), 3 * 365 + 1);

function fillCities(select, first) {
  const group = (label, names) => el("optgroup", { label },
    ...names.map((name) => el("option", { value: name }, name)));
  select.replaceChildren(el("option", { value: "" }, first),
    group("Main cities", state.cities.main),
    group("Beyond Delhi NCR", state.cities.beyond),
    group("More of Delhi NCR", state.cities.other));
}

const worksIn = (vendor, city) => (vendor.serves || [vendor.city])
  .some((name) => name.toLowerCase() === city.toLowerCase());

// With email set up, the address is needed; without, it is not asked for.
function askForEmail(sends) {
  state.email = sends;
  if (!sends) return;
  $("email-field").hidden = false;
  $("consent-what").textContent = "name, phone number and email";
  $("lookup-lead").textContent = "Enter your booking ID. It is in the email we sent you.";
}

// With sign-in set up, "My booking" also offers an account.
function askForAccount(settings) {
  $("account-card").hidden = !settings;
}

async function start() {
  $("date").min = today();
  $("date").max = latestWedding();
  try {
    const [categories, cities, directory, settings] = await Promise.all([
      api("/api/categories"),
      api("/api/cities"),
      api("/api/vendors"),
      api("/api/settings"),
    ]);
    state.categories = categories.categories;
    state.cities = cities;
    state.directory = directory.vendors;
    state.phoneCheck = settings.phone_check;
    offerChannels(settings.code_channels);
    askForEmail(Boolean(settings.email));
    askForAccount(settings.accounts);
    state.commission = settings.commission_percent;
    fillCities($("city"), "Choose your city");
    $("city").value = sessionStorage.getItem("city") || "";
    state.city = $("city").value;
  } catch (error) {
    showError("app-error", error.message);
  }
  // The browser may have kept a date or filters from before a reload.
  state.date = $("date").value;
  state.maxPrice = PRICE_STOPS[$("max-price").value - 1];
  state.minRating = Number(document.querySelector("#min-rating input:checked").value);
  state.sort = $("sort").value;
  state.words = $("find-name").value.trim().toLowerCase();
  showSite(await siteDetails);
  // The cancellation rule, so a family knows it before they book.
  api("/api/pricing").then((pricing) => {
    $("refund-rule").textContent = pricing.refund_words || "";
    $("refund-rule").hidden = !pricing.refund_words;
  }).catch(() => {});
  drawMenu();
  drawPackageCards();
  showPrice();
  route();
}

// Load the vendors free on the chosen dates, then redraw.
async function search() {
  const request = ++state.request;
  state.ready = false;
  showError("err-date", "");
  showError("err-honeymoon-date", "");

  const past = Boolean(state.date) && state.date < today();
  const tooFar = Boolean(state.date) && state.date > latestWedding();
  if (past) showError("err-date", "Choose today or a later date.");
  if (tooFar) showError("err-date", "Choose a date within the next 3 years.");
  if (!state.city || !state.date || past || tooFar) {
    $("results").hidden = true;
    $("hint").hidden = past || tooFar;
    $("hint").textContent = state.city
      ? "Choose your wedding date to see who is free."
      : "Choose your city and wedding date to see who is free.";
    refresh();
    return;
  }

  // The travel date follows the wedding date until the family picks one.
  if (!state.honeymoonDateChosen || state.honeymoonDate < state.date) {
    state.honeymoonDate = state.date;
    state.honeymoonDateChosen = false;
  }
  $("honeymoon-date").min = state.date;
  $("honeymoon-date").max = plusDays(state.date, 365);
  $("honeymoon-date").value = state.honeymoonDate;
  if ($("results").hidden) {
    $("hint").textContent = "Looking for free vendors…";
    $("hint").hidden = false;
  }
  updateBar();

  const url = (params) => `/api/vendors?${new URLSearchParams(params)}`;
  try {
    const [wedding, travel] = await Promise.all([
      api(url({ city: state.city, date: state.date })),
      api(url({ city: state.city, date: state.honeymoonDate, category: HONEYMOON })),
    ]);
    if (request !== state.request) return; // a newer search has started

    for (const category of state.categories) {
      const source = category === HONEYMOON ? travel : wedding;
      state.vendors[category] = source.vendors.filter((v) => v.category === category);
    }
    dropUnavailable();
    state.ready = true;
    $("hint").hidden = true;
    $("results").hidden = false;
    showError("app-error", "");
    drawLists();
  } catch (error) {
    if (request !== state.request) return;
    $("results").hidden = true;
    $("hint").hidden = true;
    const { field, text } = explain(error.message);
    showError(field === "date" ? "err-date" : "app-error", text);
  }
  refresh();
}

// The search button asks to see who is free until there is a result to update.
const labelSearch = () => {
  $("explore").firstChild.textContent = state.view === "home" || !state.ready
    ? "See who is free " : "Update ";
};

// On a phone, a search already made shrinks to one line: city, date and guests.
// Change opens the form again; it shuts after Update and on another page.
function drawFinder() {
  const made = state.view !== "home" && state.ready;
  const shut = made && !state.finderOpen;
  $("finder-summary").hidden = !made;
  $("finder-summary").setAttribute("aria-expanded", String(!shut));
  $("finder").classList.toggle("compact", shut);
  $("finder-change").textContent = shut ? "Change" : "Close";
  const guests = Number($("guest-count").value);
  $("finder-text").textContent = [state.city, niceDate(state.date),
    guests > 0 ? `${guests} guests` : ""].filter(Boolean).join(", ");
}

// Whatever page is showing, bring its figures up to date.
function refresh() {
  drawHeading();
  labelSearch();
  drawFinder();
  updateBar();
  if (state.view === "bundle") drawBuilder();
  if (state.view === "vendor") drawVendorPage();
  if (state.view === "package") drawPackage();
}

// Unselect anyone who is no longer in the lists, and say so.
function dropUnavailable() {
  const dropped = [];
  for (const [category, chosen] of Object.entries(state.selected)) {
    const current = state.vendors[category].find((v) => v.id === chosen.id);
    if (current) {
      state.selected[category] = current;
    } else {
      delete state.selected[category];
      dropped.push(chosen.name);
    }
  }
  if (dropped.length) {
    $("notice").textContent =
      `Removed from your bundle because they are not free: ${dropped.join(", ")}.`;
    $("notice").hidden = false;
  }
}

/* ---------- vendor lists ---------- */

// The filters hide vendors, but never one the family has already chosen.
function shown(category) {
  const chosen = state.selected[category]?.id;
  // Featured vendors (labelled as such) lead the usual order, not a price order the
  // family picked themselves.
  const order = {
    rating: (a, b) => Boolean(b.featured) - Boolean(a.featured) || b.rating - a.rating,
    low: (a, b) => a.price - b.price,
    high: (a, b) => b.price - a.price,
  }[state.sort];
  return state.vendors[category]
    .filter((v) => v.id === chosen
      || ((!state.maxPrice || v.price <= state.maxPrice) && v.rating >= state.minRating
        && v.name.toLowerCase().includes(state.words)))
    .sort(order);
}

function showPrice() {
  const text = state.maxPrice ? `Up to ${rupees.format(state.maxPrice)}` : "Any price";
  $("price-text").textContent = text;
  $("max-price").setAttribute("aria-valuetext", text);
}

function clearFilters() {
  state.maxPrice = 0;
  state.minRating = 0;
  state.words = "";
  $("max-price").value = String(PRICE_STOPS.length);
  $("find-name").value = "";
  document.querySelector('#min-rating input[value="0"]').checked = true;
  showPrice();
  drawLists();
}

const icon = (name) => el("span", { class: `ico i-${name}`, "aria-hidden": "true" });
const webLink = (vendor) => /^https?:\/\//.test(vendor.portfolio_url || "");
const workLink = (vendor, text) => el("a", {
  href: vendor.portfolio_url,
  class: "work",
  target: "_blank",
  rel: "noopener noreferrer",
  "aria-label": `View work by ${vendor.name} (opens in a new tab)`,
}, text);
// Photos of their own work, which the vendor shared with us.
const ownPhotos = (vendor) => vendor?.work_photos || [];
const hasWork = (vendor) => ownPhotos(vendor).length > 0 || Boolean(vendor?.drive_url);
const photoOf = (category, vendor) => ownPhotos(vendor)[0] || pictureFor(category, vendor?.id);
const workWords = (vendor) => (ownPhotos(vendor).length
  ? `See ${ownPhotos(vendor).length} ${ownPhotos(vendor).length === 1 ? "photo" : "photos"} of their work`
  : "See their work");
const outLink = (href, text, label) => el("a", {
  href, class: "outline", target: "_blank", rel: "noopener noreferrer nofollow", "aria-label": label,
}, text);

function workSection(vendor) {
  const photos = ownPhotos(vendor);
  const links = [
    ...(vendor.drive_url ? [outLink(vendor.drive_url, "Open their Google Drive ↗",
      `Open the Google Drive of ${vendor.name} (opens in a new tab)`)] : []),
    ...(webLink(vendor) ? [outLink(vendor.portfolio_url, "More of their work ↗",
      `More work by ${vendor.name} (opens in a new tab)`)] : []),
  ];
  if (!photos.length && !links.length) return [];
  return [el("section", { class: "panel work-panel", id: "their-work" },
    el("h2", {}, "Their work"),
    el("p", { class: "hint small" }, "Photos and links the vendor shared with us, so you can "
      + "judge the quality you get for the price."),
    ...(photos.length ? [el("ul", { class: "work-grid" }, ...photos.map((url, place) => el("li", {},
      el("a", { href: url, target: "_blank", rel: "noopener" },
        el("img", { src: url, alt: `Work by ${vendor.name}, photo ${place + 1} of ${photos.length}`,
          loading: "lazy" })))))] : []),
    ...(links.length ? [el("div", { class: "actions" }, ...links)] : []))];
}

// A rating of 0 means nobody has rated them yet.
const stars = (vendor) => (vendor.rating
  ? el("span", { class: "meta" },
    el("span", { class: "star", "aria-hidden": "true" }, "★"), `${vendor.rating.toFixed(1)} out of 5`)
  : el("span", { class: "meta" }, el("span", { class: "new-badge" }, "New on Vihara")));
const basedIn = (vendor) => (!state.city || vendor.city === state.city
  ? vendor.city : `Based in ${vendor.city}`);

function vendorCard(category, vendor) {
  const box = el("input", { type: "checkbox", value: vendor.id });
  box.addEventListener("change", () => {
    if (box.checked) state.selected[category] = vendor;
    else delete state.selected[category];
    $("notice").hidden = true;
    syncSelection();
  });
  const page = `#/vendor/${vendor.id}`;
  return el("li", { class: "card" },
    el("a", { class: "card-photo", href: page, tabindex: "-1", "aria-hidden": "true" },
      el("img", { src: photoOf(category, vendor), alt: "", loading: "lazy" })),
    el("div", { class: "card-info" },
      el("span", { class: "name" }, vendor.name,
        ...(vendor.featured ? [el("span", { class: "featured-tag" }, "Featured")] : [])),
      el("span", { class: "meta" }, icon("pin"), basedIn(vendor)),
      stars(vendor),
      ...(state.date ? [el("span", { class: "free-chip" }, `Free on ${niceDate(state.date)}`)] : []),
      ...(vendor.packages ? [el("span", { class: "meta" },
        `${vendor.packages.length} ${vendor.packages.length === 1 ? "package" : "packages"}`)] : []),
      ...(vendor.options ? [el("span", { class: "meta" },
        `${vendor.options.length} ${vendor.options.length === 1 ? "extra" : "extras"} to add`)] : []),
      ...(hasWork(vendor) ? [el("a", { class: "see-work", href: `${page}/work` }, workWords(vendor))] : []),
      ...(webLink(vendor) ? [workLink(vendor, "View work ↗")] : []),
    ),
    el("div", { class: "card-side" },
      el("span", { class: "price-box" },
        el("span", { class: "price-label" }, vendor.packages ? "From" : "Price"),
        el("span", { class: "price" }, rupees.format(vendor.price))),
      el("label", { class: "pick" }, box,
        el("span", { class: "pick-text", "aria-hidden": "true" }),
        el("span", { class: "trap" }, `Add ${vendor.name} to your plan`)),
      el("a", { class: "details", href: page, "aria-label": `View details of ${vendor.name}` },
        "View details"),
    ),
  );
}

// Is anyone listed for this service in the city, free or not?
const listed = (category) => state.directory.some((v) => v.category === category
  && worksIn(v, state.city));

const registerHint = (text) => el("p", { class: "hint empty" }, `${text} `,
  el("a", { href: "#/join" }, "Offer this service? Register."));

function categoryList(category) {
  if (!state.vendors[category].length) {
    if (!listed(category)) {
      return [registerHint(
        `No ${service(category).title.toLowerCase()} are listed in ${state.city} yet.`)];
    }
    const day = category === HONEYMOON ? state.honeymoonDate : state.date;
    return [el("p", { class: "hint" }, `No one is free on ${niceDate(day)}. Try another date.`)];
  }
  const vendors = shown(category);
  if (!vendors.length) {
    const clear = el("button", { type: "button", class: "link" }, "Clear filters");
    clear.addEventListener("click", clearFilters);
    return [el("p", { class: "hint" }, "No one here matches your filters. "), clear];
  }
  return [
    el("ul", { class: "cards", "data-category": category },
      ...vendors.map((vendor) => vendorCard(category, vendor))),
    el("p", { class: "one-only", "data-note": category }),
  ];
}

// The services on the listing page. "All" leaves out those nobody offers.
function onPage() {
  if (state.category === "more") return MORE.filter((c) => state.categories.includes(c));
  if (state.category) return [state.category];
  return state.categories.filter(listed);
}

function drawLists() {
  if (!state.ready) return;
  const wanted = onPage();
  $("categories").replaceChildren(
    ...wanted
      .filter((category) => category !== HONEYMOON)
      .map((category) =>
        el("section", { id: `cat-${category}` },
          el("h2", { tabindex: "-1" }, service(category).title),
          ...categoryList(category))),
  );
  if (!wanted.length) {
    $("categories").replaceChildren(
      registerHint(`No vendors are listed in ${state.city} yet.`));
  }
  $("cat-honeymoon").hidden = !wanted.includes(HONEYMOON);
  $("honeymoon-list").replaceChildren(...categoryList(HONEYMOON));
  drawRatingCounts(wanted);
  syncSelection();
}

function drawRatingCounts(wanted) {
  const vendors = wanted.flatMap((category) => state.vendors[category]);
  for (const input of document.querySelectorAll("#min-rating input")) {
    const count = vendors.filter((v) => v.rating >= Number(input.value)).length;
    input.parentElement.querySelector("span").textContent = `(${count})`;
  }
}

function drawHeading() {
  if (state.view !== "search") return;
  const { category, city } = state;
  let title = "All wedding services";
  if (category === "more") title = "More wedding services";
  else if (category === HONEYMOON) title = service(category).title;
  else if (category === "entertainment") title = "Wedding entertainment";
  else if (category) title = `Wedding ${service(category).title.toLowerCase()}`;
  $("listing-title").textContent = city ? `${title} in ${city}` : title;
  const count = state.ready
    ? onPage().reduce((all, name) => all + state.vendors[name].length, 0) : 0;
  $("listing-count").textContent = state.ready
    ? `${count} ${count === 1 ? "vendor" : "vendors"} free on ${niceDate(state.date)}`
    : "";
  $("crumb").textContent = category === "more" ? "More services"
    : category ? service(category).label : "All services";

  const tabs = [["", "All"], ...state.categories.map((name) => [name, service(name).label])];
  const row = $("service-tabs");
  row.replaceChildren(...tabs.map(([name, label]) => el("a", {
    href: name ? `#/services/${name}` : "#/services",
    "aria-current": name === category ? "page" : "false",
  }, label)));
  // On a phone the row scrolls sideways: keep the chosen service in view.
  const current = row.querySelector('[aria-current="page"]');
  if (current) row.scrollLeft = current.offsetLeft - (row.clientWidth - current.offsetWidth) / 2;
}

// One vendor per category: ticking another one swaps it in.
function syncSelection() {
  for (const list of document.querySelectorAll("ul[data-category]")) {
    const category = list.dataset.category;
    const chosen = state.selected[category];
    for (const box of list.querySelectorAll("input")) {
      box.checked = chosen?.id === box.value;
      const card = box.closest(".card");
      card.classList.toggle("chosen", box.checked);
      card.classList.toggle("other", Boolean(chosen) && !box.checked);
    }
    document.querySelector(`[data-note="${category}"]`).textContent = chosen
      ? `One ${service(category).one} per plan. Swap in another to replace ${chosen.name}.`
      : "";
  }
  updateBar();
}

/* ---------- a vendor's extras ---------- */

// The ticked extras that the vendor still offers.
const extrasOf = (vendor) => (vendor.options || [])
  .filter((option) => state.extras[vendor.id]?.has(option.id));
// The package chosen with a vendor, or their cheapest. None if they have none.
const packageOf = (vendor) => (vendor.packages || [])
  .find((p) => p.id === state.packages[vendor.id]) || vendor.packages?.[0];
const priceOf = (vendor) => extrasOf(vendor)
  .reduce((all, option) => all + option.price, packageOf(vendor)?.price ?? vendor.price);
const extraPrice = (option) => (option.price ? `+ ${rupees.format(option.price)}` : "Free");

// Tick boxes for what a vendor offers on top of their price.
function extraChoices(vendor, changed) {
  return el("fieldset", { class: "extra-choices" },
    el("legend", {}, "Add extras"),
    ...vendor.options.map((option) => {
      const box = el("input", { type: "checkbox", value: option.id });
      box.checked = Boolean(state.extras[vendor.id]?.has(option.id));
      box.addEventListener("change", () => {
        if (!state.extras[vendor.id]) state.extras[vendor.id] = new Set();
        if (box.checked) state.extras[vendor.id].add(option.id);
        else state.extras[vendor.id].delete(option.id);
        updateBar();
        changed();
      });
      return el("label", {}, box, el("span", {}, option.name),
        el("span", { class: "amount" }, extraPrice(option)));
    }));
}

// One choice between a vendor's packages, each with what it includes.
function packageChoices(vendor, changed) {
  const group = `package-${vendor.id}-${Math.random().toString(36).slice(2, 7)}`;
  return el("fieldset", { class: "package-choices" },
    el("legend", {}, "Choose a package"),
    ...vendor.packages.map((choice) => {
      const radio = el("input", { type: "radio", name: group, value: choice.id });
      radio.checked = packageOf(vendor).id === choice.id;
      radio.addEventListener("change", () => {
        state.packages[vendor.id] = choice.id;
        updateBar();
        changed();
      });
      return el("label", {}, radio,
        el("span", { class: "package-name" }, choice.name),
        el("span", { class: "amount" }, rupees.format(choice.price)),
        el("ul", { class: "includes" }, ...choice.includes.map((text) => el("li", {}, text))));
    }));
}

const packageWords = (vendor) => (packageOf(vendor) ? [`${packageOf(vendor).name} package`] : []);

/* ---------- bundle ---------- */

// The chosen vendors in category order, each with its service date.
function bundle() {
  return state.categories
    .filter((category) => state.selected[category])
    .map((category) => ({
      category,
      vendor: state.selected[category],
      date: category === HONEYMOON ? state.honeymoonDate : state.date,
    }));
}

const total = () => bundle().reduce((sum, item) => sum + priceOf(item.vendor), 0);

function updateBar() {
  const items = bundle();
  $("bar-total").textContent = rupees.format(total());
  $("bar-names").textContent = items.length
    ? items.map((item) => item.vendor.name).join(", ")
    : "Choose at least one vendor";
  $("continue").disabled = !items.length || !state.ready;
  // The count on My plan gives a small jump when someone is added.
  const badge = $("tab-count");
  const before = Number(badge.textContent) || 0;
  badge.textContent = String(items.length);
  badge.hidden = !items.length;
  if (items.length > before) {
    badge.classList.remove("bump");
    void badge.offsetWidth; // start the animation again
    badge.classList.add("bump");
  }
  $("tab-plan").setAttribute("aria-label", items.length
    ? `Bundle, ${items.length} ${items.length === 1 ? "vendor" : "vendors"}` : "Bundle");
  // No bar until there are vendors to choose from: it would cover the search box.
  $("bar").hidden = state.view !== "search" || $("results").hidden;
  drawPlan(items);
}

// Wide screens show the bundle beside the vendors instead of in the bar.
function drawPlan(items) {
  $("plan-empty").hidden = items.length > 0;
  $("plan-list").replaceChildren(...items.map(({ category, vendor, date }) => {
    const remove = el("button", {
      type: "button",
      class: "link",
      "aria-label": `Remove ${vendor.name}`,
    }, "Remove");
    remove.addEventListener("click", () => {
      delete state.selected[category];
      $("notice").hidden = true;
      syncSelection();
    });
    return el("li", {},
      el("span", { class: "what" }, vendor.name),
      el("span", { class: "amount" }, rupees.format(priceOf(vendor))),
      el("span", { class: "when" }, `${service(category).label}, ${niceDate(date)}`),
      ...packageWords(vendor).map((words) => el("span", { class: "extra" }, words)),
      ...extrasOf(vendor).map((option) => el("span", { class: "extra" }, `+ ${option.name}`)),
      remove,
    );
  }));
  $("plan-total").textContent = rupees.format(total());
  $("plan-continue").disabled = $("continue").disabled;
}

/* ---------- moving around ---------- */

const smooth = () =>
  (window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth");

function goToElement(node, focus = node) {
  node.scrollIntoView({ behavior: smooth(), block: "start" });
  focus.focus({ preventScroll: true });
}

// Say what is missing before vendors can be shown, and go there.
function askForSearch() {
  const field = $(state.city ? "date" : "city");
  if (!state.date || !state.city) {
    showError("err-date", state.city ? "Choose your wedding date first."
      : "Choose your city and wedding date first.");
  }
  goToElement($("search-form"), field);
}

// Run something once the page asked for has been drawn.
function afterMove(address, then) {
  window.addEventListener("hashchange", then, { once: true });
  location.hash = address;
}

// A section of the home page, from wherever we are.
function showOnHome(id) {
  const go = () => goToElement($(id), $(id).querySelector("h2"));
  if (state.view === "home") go();
  else afterMove("#/", go);
}

// A service tile or an empty row of the bundle: open those vendors.
function pickService(category) {
  if (state.date && state.city) location.hash = `#/services/${category}`;
  else afterMove(`#/services/${category}`, askForSearch);
}

// The services, listed in the Explore menu, on the home page and in the footer.
function drawMenu() {
  const entry = (href, ...content) => el("li", {}, el("a", { href }, ...content));
  $("explore-menu").replaceChildren(
    entry("#/services", icon("bundle"), "All services"),
    ...state.categories.map((category) => entry(`#/services/${category}`,
      icon(service(category).icon || "sparkle"), service(category).label)));
  $("foot-service-list").replaceChildren(...state.categories.map((category) =>
    entry(`#/services/${category}`, service(category).label)));
  // The home page: a picture for each service. Mehendi and honeymoon share one.
  const card = (href, photo, name, label, words) => el("li", {},
    el("a", { class: "service-card", href },
      el("img", { src: `/static/photos/${photo}.jpg`, alt: "", width: "480", height: "360",
        loading: "lazy" }),
      el("span", { class: "service-text" }, icon(name), el("strong", {}, label),
        el("span", {}, words))));
  const more = MORE.filter((category) => state.categories.includes(category));
  const moreWords = more.map((category) => service(category).label.toLowerCase()).join(" and ");
  $("quick-services").replaceChildren(
    ...state.categories.filter((category) => !MORE.includes(category)).map((category) => card(
      `#/services/${category}`, service(category).photos[0], service(category).icon || "sparkle",
      service(category).label, service(category).kinds || service(category).about)),
    ...(more.length ? [card("#/services/more", "more", "sparkle", "More services",
      moreWords.charAt(0).toUpperCase() + moreWords.slice(1))] : []));
}

function openMenu(open) {
  $("explore-menu").hidden = !open;
  $("nav-services").setAttribute("aria-expanded", String(open));
}

/* ---------- header ---------- */

const header = document.querySelector("header.site");

// The drop-down menu on phones. Wide screens show its links in the header.
function openSiteMenu(open) {
  header.classList.toggle("open", open);
  $("menu-toggle").setAttribute("aria-expanded", String(open));
  if (!open) openMenu(false);
}

// Which header button leads to the page being shown.
const NAV_FOR = {
  search: "nav-services",
  vendor: "nav-services",
  package: "nav-packages",
  bundle: "nav-bundle",
  checkout: "nav-bundle",
  join: "nav-vendors",
  lookup: "nav-booking",
  confirmation: "nav-booking",
};

// The app's sections at the bottom of a phone, and the pages each one covers.
const TAB_FOR = { home: "home", search: "services", vendor: "services", bundle: "plan",
  package: "plan", checkout: "plan", lookup: "booking", confirmation: "booking" };

function markNav(view) {
  for (const id of new Set(Object.values(NAV_FOR))) {
    if (NAV_FOR[view] === id) $(id).setAttribute("aria-current", "page");
    else $(id).removeAttribute("aria-current");
  }
  for (const tab of document.querySelectorAll("#tabbar a")) {
    if (TAB_FOR[view] === tab.dataset.tab) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
  // While the booking form is filled in, it has the screen to itself.
  $("tabbar").hidden = view === "checkout";
}

/* ---------- vendor page ---------- */

function drawVendorPage() {
  const page = $("vendor-page");
  const known = state.directory.find((v) => v.id === state.vendor);
  if (!known) {
    $("vendor-crumbs").replaceChildren(el("a", { href: "#/" }, "Home"));
    page.replaceChildren(
      el("h1", { tabindex: "-1" }, "Vendor not found"),
      el("p", {}, el("a", { href: "#/services" }, "See all services")));
    return;
  }
  const { category } = known;
  const free = state.ready && state.vendors[category].find((v) => v.id === known.id);
  const vendor = free || known;
  const chosen = state.selected[category]?.id === vendor.id;
  $("vendor-crumbs").replaceChildren(
    el("a", { href: "#/" }, "Home"),
    el("a", { href: `#/services/${category}` }, service(category).label),
    el("span", {}, vendor.name));

  const book = el("button", { type: "button", class: "primary wide", id: "vendor-book" },
    chosen ? "In your plan" : "Add to my plan");
  book.addEventListener("click", () => {
    if (!state.ready) {
      askForSearch();
      return;
    }
    state.selected[category] = vendor;
    $("notice").hidden = true;
    syncSelection();
    location.hash = "#/bundle";
  });
  let status = "Choose your wedding date above to check that they are free.";
  if (state.ready) {
    const day = niceDate(category === HONEYMOON ? state.honeymoonDate : state.date);
    status = free ? `Free on ${day}.` : `Not free on ${day}. Try another date.`;
    book.disabled = !free;
    const other = state.selected[category];
    if (free && other && !chosen) status += ` Adding them replaces ${other.name} in your plan.`;
  }

  const price = el("strong", {}, rupees.format(priceOf(vendor)));
  page.replaceChildren(
    el("div", { class: "vendor-top" },
      el("div", {},
        el("img", { class: "vendor-banner", src: photoOf(category, vendor),
          alt: ownPhotos(vendor).length ? `Work by ${vendor.name}` : "" }),
        el("p", { class: "hint small" }, ownPhotos(vendor).length
          ? "From their own work. More below."
          : "The picture is for illustration. It is not this vendor's own work.")),
      el("div", { class: "vendor-box panel" },
        el("h1", { tabindex: "-1" }, vendor.name),
        el("p", { class: "meta" }, icon("pin"), `Based in ${vendor.city}`),
        el("p", {}, stars(vendor)),
        el("p", {}, vendor.about || `${service(category).label}. ${service(category).about}`),
        el("p", { class: "serves" }, el("strong", {}, "Works in "), (vendor.serves || [vendor.city]).join(", ")),
        ...(vendor.packages ? [packageChoices(vendor, () => {
          price.textContent = rupees.format(priceOf(vendor));
        })] : []),
        ...(vendor.options ? [extraChoices(vendor, () => {
          price.textContent = rupees.format(priceOf(vendor));
        })] : []),
        el("p", { class: "vendor-price" },
          el("span", {}, "Price"), price),
        el("p", { class: "hint", role: "status" }, status),
        book,
        ...(hasWork(vendor)
          ? [el("p", { class: "centred" }, el("a", { href: `#/vendor/${vendor.id}/work`, class: "see-work" },
            workWords(vendor)))]
          : webLink(vendor) ? [el("p", { class: "centred" }, workLink(vendor, "View their work ↗"))] : []),
      )),
    ...workSection(vendor),
    el("section", { class: "panel" },
      el("h2", {}, "How booking works"),
      el("ol", { class: "steps" },
        el("li", {}, "Add the vendors you want and send one request."),
        el("li", {}, "We phone you and check with each vendor."),
        el("li", {}, "Once confirmed, we explain how to pay. Nothing is paid online."))),
  );
  if (state.toWork && $("their-work")) {
    state.toWork = false;
    $("their-work").scrollIntoView({ block: "start" });
  }
}

/* ---------- what families said ---------- */

let reviewsFor = ""; // the vendor whose reviews were asked for last

// Only reviews from finished bookings that we have read. Nothing if there are none.
async function showReviews(id) {
  const box = $("vendor-reviews");
  box.hidden = true;
  box.replaceChildren();
  reviewsFor = id;
  const found = await api(`/api/vendors/${id}/reviews`).catch(() => null);
  if (!found?.count || reviewsFor !== id) return;
  const month = (value) => new Date(`${value}-01T00:00:00`)
    .toLocaleDateString("en-IN", { month: "long", year: "numeric" });
  box.replaceChildren(
    el("h2", {}, "What families said"),
    el("p", {}, `${found.average} out of 5, from ${found.count} `
      + `${found.count === 1 ? "review" : "reviews"} after weddings booked through us.`),
    el("ul", { class: "family-reviews" }, ...found.reviews.map((review) => el("li", {},
      el("span", { class: "family-stars", role: "img", "aria-label": `${review.stars} out of 5` },
        "★".repeat(review.stars) + "☆".repeat(5 - review.stars)),
      ...(review.comment ? [el("p", {}, review.comment)] : []),
      el("p", { class: "hint small" }, `${review.city}, ${month(review.month)}`)))));
  box.hidden = false;
}

/* ---------- bundle builder ---------- */

function drawBuilder() {
  const services = state.categories.filter((c) => listed(c) || state.selected[c]);
  $("builder-list").replaceChildren(...services.map((category) => {
    const vendor = state.selected[category];
    const { label } = service(category);
    const box = el("input", { type: "checkbox", "aria-label": `Include ${label}` });
    box.checked = Boolean(vendor);
    box.addEventListener("change", () => {
      if (!box.checked) {
        delete state.selected[category];
        syncSelection();
        drawBuilder();
      } else {
        pickService(category); // choose someone for it
      }
    });
    return el("li", { "data-service": category, class: vendor ? "chosen" : "" },
      box,
      el("img", { src: pictureFor(category, vendor?.id), alt: "" }),
      el("span", { class: "what" },
        el("strong", {}, label),
        el("span", {}, vendor ? vendor.name : "Not chosen yet"),
        ...(vendor ? packageWords(vendor).map((words) => el("span", {}, words)) : []),
        ...(vendor ? extrasOf(vendor).map((option) => el("span", {}, `+ ${option.name}`)) : [])),
      el("span", { class: "amount" }, vendor ? rupees.format(priceOf(vendor)) : ""),
      el("a", {
        href: `#/services/${category}`,
        class: "edit",
        "aria-label": vendor ? `Change ${label}` : `Choose ${label}`,
      }, ...(vendor ? [icon("pencil")] : ["Choose"])));
  }));
  const count = bundle().length;
  $("bundle-count").textContent = `Total (${count} ${count === 1 ? "service" : "services"})`;
  $("bundle-total").textContent = rupees.format(total());
  $("bundle-continue").disabled = !count || !state.ready;
  drawRemaining();
}

function drawRemaining() {
  const line = $("remaining");
  line.hidden = !state.budget;
  if (!state.budget) return;
  const left = state.budget - total();
  line.classList.toggle("over", left < 0);
  line.querySelector("span").textContent = left < 0 ? "Over budget by" : "Remaining";
  line.querySelector("strong").textContent = rupees.format(Math.abs(left));
}

/* ---------- checkout ---------- */

function drawCheckout() {
  $("trip").textContent = `Wedding in ${state.city} on ${niceDate(state.date)}`;
  $("review").replaceChildren(...bundle().map(({ category, vendor, date }) => {
    const remove = el("button", {
      type: "button",
      class: "link",
      "aria-label": `Remove ${vendor.name}`,
    }, "Remove");
    remove.addEventListener("click", () => {
      delete state.selected[category];
      clearCheckoutErrors();
      if (bundle().length) drawCheckout();
      else location.hash = "#/services";
    });
    const amount = el("span", { class: "amount" }, rupees.format(priceOf(vendor)));
    return el("li", { "data-name": vendor.name, "data-category": category },
      el("span", { class: "what" }, vendor.name),
      amount,
      el("span", { class: "when" }, `${service(category).label}, ${niceDate(date)}`),
      remove,
      ...(vendor.packages ? [packageChoices(vendor, () => {
        amount.textContent = rupees.format(priceOf(vendor));
        checkDiscount(false);
      })] : []),
      ...(vendor.options ? [extraChoices(vendor, () => {
        amount.textContent = rupees.format(priceOf(vendor));
        checkDiscount(false);
      })] : []),
    );
  }));
  checkDiscount(false);
  showPhoneStep();
}

/* ---------- discount: a code, or money off a bigger bundle ---------- */

// Ask what comes off. Only when there may be something, as each ask is counted.
async function checkDiscount(asked = true) {
  const code = $("discount_code").value.trim();
  const bigEnough = bundleRule && bundle().length >= bundleRule.min_services;
  if (asked) showError("err-discount_code", "");
  if (!code && !bigEnough) {
    state.discount = null;
    drawDiscount();
    return;
  }
  if (!asked && code && !state.discount?.code) {
    drawDiscount(); // a code typed but not applied yet
    return;
  }
  try {
    const reply = await post("/api/discount", { code, total: total(), services: bundle().length });
    state.discount = reply.discount ? reply : null;
  } catch (error) {
    state.discount = null;
    showError("err-discount_code", explain(error.message).text);
  }
  drawDiscount();
}

function drawDiscount() {
  const found = state.discount;
  $("discount-note").hidden = !found;
  if (found) {
    $("discount-note").textContent = `${found.words}: ${rupees.format(found.discount)} off. `
      + "Your booking shows the final amount.";
  }
  $("review-total").textContent = rupees.format(total() - (found?.discount || 0));
}

/* ---------- phone check ---------- */

const typedPhone = () => $("customer_phone").value.trim();

// What the button at the bottom will do next.
/* ---------- how the code is sent: SMS, WhatsApp or a choice ---------- */

const CHANNEL_WORDS = { sms: "by SMS", whatsapp: "on WhatsApp" };

function offerChannels(channels) {
  if (channels) state.channels = channels;
  for (const name of ["channel", "v-channel"]) {
    const first = document.querySelector(`input[name="${name}"][value="${state.channels[0]}"]`);
    first.checked = first.defaultChecked = true; // also after the form is reset
  }
}

const chosenChannel = (name) => (state.channels.length > 1
  ? document.querySelector(`input[name="${name}"]:checked`).value : state.channels[0]);

const sendButtonText = () => (state.channels.join() === "whatsapp"
  ? "Send code on WhatsApp" : "Send code to my phone");

function showPhoneStep() {
  const phone = typedPhone();
  const checked = state.tokenFor !== "" && state.tokenFor === phone;
  const waiting = !checked && state.codeFor !== "" && state.codeFor === phone;
  $("code-field").hidden = !waiting;
  $("code-channel").hidden = !state.phoneCheck || checked || state.channels.length < 2;
  $("submit").textContent = !state.phoneCheck || checked ? "Send booking request"
    : waiting ? "Confirm booking" : sendButtonText();
}

const post = (path, body) => api(path, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

async function sendCode() {
  const channel = chosenChannel("channel");
  await post("/api/otp/send", { customer_phone: typedPhone(), channel });
  state.codeFor = typedPhone();
  $("code").value = "";
  $("code-label").textContent = `Code we sent ${CHANNEL_WORDS[channel]}`;
  $("code-status").textContent =
    `Code sent to ${state.codeFor} ${CHANNEL_WORDS[channel]}. It can take a minute.`;
  showPhoneStep();
  $("code").focus();
}

// True once the booking can be sent; false while a code is still needed.
async function phoneIsChecked() {
  const phone = typedPhone();
  if (!state.phoneCheck || state.tokenFor === phone) return true;
  if (state.codeFor !== phone) {
    // Each code costs a message, so ask for the rest of the form first.
    const email = $("customer_email");
    if (!$("customer_name").value.trim()) showCheckoutError("customer_name is required");
    else if (state.email && !email.value.trim()) showCheckoutError("customer_email is required");
    // The same rough shape the server insists on, checked before an SMS is spent.
    else if (state.email && !/^[^\s@]+@[^\s@]+\.[a-z]{2,}$/i.test(email.value.trim())) {
      showCheckoutError("customer_email is not valid");
    }
    else if (!$("consent").checked) showCheckoutError("consent is required");
    else await sendCode();
    return false;
  }
  if (!$("code").value.trim()) {
    showCheckoutError("code is needed: type the digits we sent you");
    return false;
  }
  const reply = await post("/api/otp/verify", { customer_phone: phone, code: $("code").value });
  state.token = reply.phone_token;
  state.tokenFor = phone;
  return true;
}

function forgetPhoneCheck() {
  state.codeFor = "";
  state.token = "";
  state.tokenFor = "";
}

function clearCheckoutErrors() {
  for (const field of ["city", "event_date", "items", "general", "customer_name", "customer_phone",
    "customer_email", "consent", "code", "guests", "discount_code"]) {
    showError(`err-${field}`, "");
  }
  for (const node of document.querySelectorAll("#review .error")) node.remove();
}

// Put the message next to the vendor or field it is about.
function showCheckoutError(message) {
  const { field, match, text } = explain(message);
  const rows = [...document.querySelectorAll("#review li")];
  const row = {
    vendor: () => rows.find((li) => li.dataset.name === match),
    category: () => rows.find((li) => li.dataset.category === match),
    honeymoon: () => rows.find((li) => li.dataset.category === HONEYMOON),
  }[field]?.();

  if (row) {
    row.append(el("p", { class: "error", role: "alert" }, text));
    row.scrollIntoView({ block: "center" });
  } else if ($(`err-${field}`) && field !== "date") {
    showError(`err-${field}`, text);
    const input = $(field);
    if (input) input.focus();
    else $(`err-${field}`).scrollIntoView({ block: "center" });
  } else {
    showError("err-general", text);
    $("err-general").scrollIntoView({ block: "center" });
  }
}

async function submit(event) {
  event.preventDefault();
  clearCheckoutErrors();
  $("submit").disabled = true;
  $("submit").textContent = "Sending…";
  try {
    if (!await phoneIsChecked()) return;
    const address = $("customer_email").value.trim();
    const booking = await post("/api/bookings", {
      customer_name: $("customer_name").value,
      customer_phone: $("customer_phone").value,
      customer_email: address,
      consent: $("consent").checked,
      website: $("website").value,
      city: state.city,
      event_date: state.date,
      ...($("guests").value ? { guests: Number($("guests").value) } : {}),
      items: bundle().map(({ vendor, date }) => ({
        vendor_id: vendor.id,
        service_date: date,
        ...(packageOf(vendor) ? { package_id: packageOf(vendor).id } : {}),
        ...(extrasOf(vendor).length ? { option_ids: extrasOf(vendor).map((o) => o.id) } : {}),
      })),
      expected_total: total(),
      ...($("discount_code").value.trim() ? { discount_code: $("discount_code").value.trim() } : {}),
      ...(state.phoneCheck ? { phone_token: state.token } : {}),
    });
    state.selected = {};
    state.extras = {};
    state.packages = {};
    state.sentWith = { id: booking.id, email: address };
    state.discount = null;
    forgetPhoneCheck();
    $("checkout").reset();
    $("guest-count").value = "";
    location.replace(`#/booking/${encodeURIComponent(booking.id)}`);
  } catch (error) {
    if (error.message.startsWith("phone_token")) forgetPhoneCheck();
    // Show the new prices and extras before the family decides again.
    if (/^prices have changed|no longer offers an extra/.test(error.message)) {
      await search();
      drawCheckout();
    }
    showCheckoutError(error.message);
  } finally {
    $("submit").disabled = false;
    showPhoneStep();
  }
}

/* ---------- confirmation ---------- */

// Where else the family can find the ID.
function emailNote(booking) {
  const sent = state.sentWith?.id === booking.id ? state.sentWith.email : "";
  if (booking.emailed) {
    return el("p", { class: "email-note" }, `We emailed your booking ID and invoice to ${
      sent || "you"}. If you cannot see it, look in spam.`);
  }
  if (sent && state.email) {
    return el("p", { class: "error", role: "alert" },
      "We could not email this to you. Save your booking ID now, or take a screenshot.");
  }
  return el("p", { class: "hint" }, "Save your booking ID, or take a screenshot.");
}

async function drawConfirmation(id) {
  $("confirmation-title").textContent = "Loading your booking…";
  $("confirmation").replaceChildren();
  let booking;
  try {
    booking = await api(`/api/bookings/${id}`);
  } catch (error) {
    $("confirmation-title").textContent = "We could not show this booking";
    $("confirmation").replaceChildren(
      el("p", { class: "error", role: "alert" }, explain(error.message).text));
    return;
  }
  const pending = booking.status === "pending";
  $("confirmation-title").textContent = pending ? "Request received" : "Your booking";
  const next = [];
  if (pending) {
    next.push(
      el("h2", {}, "What happens next"),
      el("p", {}, "No payment is taken online. We will phone you to confirm your "
        + "booking and explain how to pay. Keep your booking ID for that call."),
    );
    if (booking.confirm_by) {
      next.push(el("p", {}, `If it is not confirmed by ${niceDate(booking.confirm_by)}, `
        + "the request lapses and the dates are released."));
    }
  } else if (booking.lapsed) {
    next.push(el("p", {}, "This request was not confirmed in time, so it has lapsed. "
      + "You can send a new one."));
  }
  $("confirmation").replaceChildren(
    el("p", { class: "hint" }, "Booking ID"),
    el("p", { class: "booking-id" }, booking.id),
    emailNote(booking),
    el("p", {}, "Status: ", el("span", { class: "status" }, booking.status)),
    el("p", {}, `Wedding in ${booking.city} on ${niceDate(booking.event_date)}`
      + (booking.guests ? `, ${booking.guests} guests` : "")),
    el("ul", { class: "lines" }, ...booking.items.map((item) =>
      el("li", {},
        el("span", { class: "what" }, item.vendor_name),
        el("span", { class: "amount" }, rupees.format(item.price)),
        el("span", { class: "when" },
          `${service(item.category).label}, ${niceDate(item.service_date)}`),
        ...(item.package ? [el("span", { class: "extra" },
          `${item.package.name} package: ${item.package.includes.join(", ")}`)] : []),
        ...(item.options || []).map((option) => el("span", { class: "extra" },
          `Includes ${option.name} (${option.price ? rupees.format(option.price) : "free"})`)),
      ))),
    ...(booking.discount
      ? [el("p", {}, `Discount: ${rupees.format(booking.discount)}`)] : []),
    el("p", { class: "total-line" },
      el("span", {}, "Total"), el("strong", {}, rupees.format(booking.total))),
    ...(booking.payable ? [
      el("p", {}, `GST added: ${rupees.format(booking.gst_added)}. `
        + `Total with GST: ${rupees.format(booking.payable)}.`),
    ] : []),
    ...next,
  );
}

/* ---------- views ---------- */

const VIEWS = ["home", "search", "vendor", "bundle", "package", "join", "lookup", "checkout",
  "confirmation", "tips"];

function addressed() {
  const { hash } = location;
  let match = hash.match(/^#\/booking\/([A-Za-z0-9_-]+)$/); // booking IDs use only these
  if (match) return { view: "confirmation", id: match[1] };
  match = hash.match(/^#\/services(?:\/([a-z]+))?$/);
  if (match) {
    const name = match[1] || "";
    const known = !name || name === "more" || state.categories.includes(name);
    return { view: "search", category: known ? name : "" };
  }
  match = hash.match(/^#\/vendor\/([0-9a-f]{24})(\/work)?$/);
  if (match) return { view: "vendor", id: match[1], work: Boolean(match[2]) };
  match = hash.match(/^#\/package\/([a-z]+)$/);
  if (match && packageNamed(match[1])) return { view: "package", id: match[1] };
  const plain = { "#/bundle": "bundle", "#/my-booking": "lookup", "#/checkout": "checkout",
    "#/join": "join", "#/tips": "tips" };
  return { view: plain[hash] || "home" };
}

function route() {
  let { view, id = "", category = "", work = false } = addressed();
  if (view === "checkout" && !(bundle().length && state.ready)) {
    history.replaceState(null, "", "#/bundle");
    view = "bundle";
  }
  state.view = view;
  state.category = category;
  if (view === "vendor") {
    state.vendor = id;
    state.toWork = work; // #/vendor/<id>/work opens at their photos
    showReviews(id);
  }
  if (view === "package") {
    state.pack = id;
    const pack = packageNamed(id);
    $("package-title").textContent = pack.name;
    $("package-crumb").textContent = pack.name;
    $("package-about").textContent = `${pack.about}. Up to ${inLakh(pack.budget)}.`;
  }
  openSiteMenu(false);
  markNav(view);

  for (const name of VIEWS) $(`view-${name}`).hidden = name !== view;
  // The one search bar goes to whichever page needs it.
  const slot = $(`slot-${view}`);
  $("finder").hidden = !slot;
  if (slot) slot.append($("finder"));
  state.finderOpen = false;
  labelSearch();
  drawFinder();
  if (view !== "search") $("bar").hidden = true; // on search, updateBar decides
  $("checkout-bar").hidden = view !== "checkout";
  window.scrollTo(0, 0);

  if (view === "join") drawJoin();
  if (view === "tips") drawTips();
  if (["home", "search", "vendor", "bundle", "package"].includes(view)) {
    if (view === "search") drawLists(); // what we have, at once
    refresh();
    search(); // again each time: availability may have changed
  }
  if (view === "checkout") {
    clearCheckoutErrors();
    if (!$("guests").value) $("guests").value = $("guest-count").value;
    drawCheckout();
  }
  if (view === "confirmation") drawConfirmation(id);
  document.querySelector(`#view-${view} h1`)?.focus({ preventScroll: true });
}

$("city").addEventListener("change", () => {
  state.finderOpen = true; // being changed: it stays open until Update
  state.city = $("city").value;
  sessionStorage.setItem("city", state.city);
  state.selected = {}; // not everyone chosen may work in the new city
  $("notice").hidden = true;
  search();
});
$("date").addEventListener("change", () => {
  state.finderOpen = true;
  state.date = $("date").value;
  $("notice").hidden = true;
  search();
});
$("guest-count").addEventListener("input", () => { $("guests").value = $("guest-count").value; });
$("honeymoon-date").addEventListener("change", () => {
  const value = $("honeymoon-date").value;
  if (value && value < state.date) {
    state.request += 1; // forget any search still running
    state.ready = false;
    showError("err-honeymoon-date", "The travel date cannot be before the wedding date.");
    updateBar();
    return;
  }
  if (value > plusDays(state.date, 365)) {
    state.request += 1;
    state.ready = false;
    showError("err-honeymoon-date", "The travel date must be within a year of the wedding.");
    updateBar();
    return;
  }
  state.honeymoonDate = value || state.date;
  state.honeymoonDateChosen = Boolean(value);
  $("notice").hidden = true;
  search();
});
for (const id of ["continue", "plan-continue", "bundle-continue"]) {
  $(id).addEventListener("click", () => { location.hash = "#/checkout"; });
}
$("search-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!state.date || !state.city || !$("err-date").hidden) askForSearch();
  else if (state.view === "home") location.hash = "#/services";
  else {
    state.finderOpen = false; // done: back to one line on a phone
    search();
  }
});
$("finder-summary").addEventListener("click", () => {
  state.finderOpen = !state.finderOpen;
  drawFinder();
});
for (const tile of document.querySelectorAll("[data-go]")) {
  tile.addEventListener("click", () => pickService(tile.dataset.go));
}
$("budget").addEventListener("input", () => {
  state.budget = Math.max(0, Number($("budget").value) || 0);
  drawRemaining();
});
$("nav-services").addEventListener("click", () => openMenu($("explore-menu").hidden));
$("menu-toggle").addEventListener("click", () => {
  openSiteMenu(!header.classList.contains("open"));
});
document.addEventListener("click", (event) => {
  if (!event.target.closest(".explore")) openMenu(false);
  if (!event.target.closest("header.site")) openSiteMenu(false);
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  if (!$("explore-menu").hidden) {
    openMenu(false);
    $("nav-services").focus();
  } else if (header.classList.contains("open")) {
    openSiteMenu(false);
    $("menu-toggle").focus();
  }
});
// Choosing something closes the menus, even if the page does not change.
$("site-menu").addEventListener("click", (event) => {
  if (event.target.closest("a, #nav-packages, #install")) openSiteMenu(false);
});
$("nav-booking").addEventListener("click", () => openSiteMenu(false));
window.matchMedia("(min-width: 960px)").addEventListener("change", () => openSiteMenu(false));
const shadeHeader = () => header.classList.toggle("scrolled", window.scrollY > 8);
window.addEventListener("scroll", shadeHeader, { passive: true });
shadeHeader();
$("nav-packages").addEventListener("click", () => showOnHome("packages"));
$("nav-search").addEventListener("click", () => {
  openSiteMenu(false);
  const focus = () => {
    $("filter-box").open = true;
    if (state.date && state.city) $("find-name").focus();
    else askForSearch();
  };
  if (state.view === "search" && !state.category) focus();
  else afterMove("#/services", () => setTimeout(focus, 300));
});
$("max-price").addEventListener("input", () => {
  state.maxPrice = PRICE_STOPS[$("max-price").value - 1];
  showPrice();
  drawLists();
});
$("min-rating").addEventListener("change", () => {
  state.minRating = Number(document.querySelector("#min-rating input:checked").value);
  drawLists();
});
$("find-name").addEventListener("input", () => {
  state.words = $("find-name").value.trim().toLowerCase();
  drawLists();
});
$("clear-filters").addEventListener("click", clearFilters);
$("sort").addEventListener("change", () => {
  state.sort = $("sort").value;
  drawLists();
});
$("lookup").addEventListener("submit", (event) => {
  event.preventDefault();
  const id = $("lookup-id").value.trim();
  const fine = /^[A-Za-z0-9_-]+$/.test(id);
  showError("err-lookup", fine ? "" : "Enter the booking ID exactly as you were given it.");
  if (fine) location.hash = `#/booking/${id}`;
});
$("checkout").addEventListener("submit", submit);
$("discount-apply").addEventListener("click", () => checkDiscount(true));
$("discount_code").addEventListener("input", () => {
  if (!state.discount?.code) return;
  state.discount = null; // the code shown no longer matches what is typed
  drawDiscount();
});
$("discount_code").addEventListener("keydown", (event) => {
  if (event.key !== "Enter") return;
  event.preventDefault(); // not the whole booking: just this code
  checkDiscount(true);
});
// A message about a field goes as soon as the family changes it.
$("checkout").addEventListener("input", (event) => {
  if ($(`err-${event.target.id}`)) showError(`err-${event.target.id}`, "");
});
$("customer_phone").addEventListener("input", showPhoneStep);
$("resend").addEventListener("click", async () => {
  clearCheckoutErrors();
  $("resend").disabled = true;
  try {
    await sendCode();
  } catch (error) {
    showCheckoutError(error.message);
  } finally {
    $("resend").disabled = false;
  }
});
window.addEventListener("hashchange", route);
// On a wide screen the filters sit beside the list and are always open.
const roomy = window.matchMedia("(min-width: 900px)");
const openFilters = () => { $("filter-box").open = roomy.matches; };
roomy.addEventListener("change", openFilters);
openFilters();

start();

/* A family who agreed to the notice but does not send the form is noted, once,
   so the team can call them back. Only after the box is ticked: before that
   nothing typed leaves the page. */
let startedFor = "";
function noteStarted() {
  const phone = typedPhone();
  const name = $("customer_name").value.trim();
  if (!$("consent").checked || !name || phone.replace(/\D/g, "").length < 10
    || startedFor === phone) return;
  startedFor = phone;
  post("/api/checkout/started", {
    customer_name: name,
    customer_phone: phone,
    consent: true,
    website: $("website").value,
    city: state.city,
    event_date: state.date,
    services: bundle().map(({ vendor }) => vendor.category),
  }).catch(() => { startedFor = ""; });
}
$("consent").addEventListener("change", noteStarted);
$("customer_phone").addEventListener("change", noteStarted);
