/* Styles you can ask for: for each service, some styles a family can ask for,
   one service at a time behind a row of tabs. The pictures show styles, not any
   listed vendor's work; every tile opens that service's vendors. All the panels
   are drawn at once, so app.js finds every [data-go] tile when it starts. */
"use strict";

const IDEAS = [
  {
    category: "caterer", tab: "Catering", title: "Catering & Food", about: "How your guests are served",
    see: "See caterers",
    styles: [
      { name: "Thali meals", picture: "style-thali" },
      { name: "Buffet", picture: "style-buffet" },
      { name: "Tandoor and grills", picture: "style-tandoor" },
      { name: "Sweets and desserts", picture: "style-sweets" },
    ],
  },
  {
    category: "photographer", tab: "Photography", title: "Photography", about: "How your day is remembered",
    see: "See photographers",
    styles: [
      { name: "Candid moments", picture: "style-candid" },
      { name: "Wedding rituals", picture: "style-rituals" },
      { name: "Pre-wedding shoots", picture: "style-prewedding" },
      { name: "Wedding films", picture: "style-films" },
    ],
  },
  {
    category: "decorator", tab: "Decor", title: "Decor & Lighting", about: "Mandap, stage and flowers",
    see: "See decorators",
    styles: [
      { name: "Floral stage", picture: "style-floral-stage" },
      { name: "Open-air mandap", picture: "style-open-mandap" },
      { name: "Fresh flower work", picture: "style-fresh-flowers" },
    ],
  },
  {
    category: "venue", tab: "Venues", title: "Venues", about: "Where you celebrate",
    see: "See venues",
    styles: [
      { name: "Banquet halls", picture: "style-banquet" },
      { name: "Heritage venues", picture: "style-fort" },
      { name: "Palace style", picture: "style-palace" },
    ],
  },
  {
    category: "makeup", tab: "Makeup", title: "Makeup & Beauty", about: "Looks for every function",
    see: "See makeup artists",
    styles: [
      { name: "Traditional bridal", picture: "style-bridal-look" },
      { name: "Soft glam", picture: "style-soft-glam" },
      { name: "Jewellery styling", picture: "style-jewellery" },
      { name: "Bride and groom", picture: "style-couple-look" },
    ],
  },
  {
    category: "entertainment", tab: "Entertainment", title: "Entertainment", about: "Music and dancing",
    see: "See entertainers",
    styles: [
      { name: "Dhol players", picture: "style-dhol" },
      { name: "Live band", picture: "style-live-band" },
      { name: "DJ", picture: "style-dj" },
      { name: "Dance troupe", picture: "style-dance" },
    ],
  },
  {
    category: "invites", tab: "Invites", title: "Invites & Gifting", about: "What your guests take home",
    see: "See invite and gift makers",
    styles: [
      { name: "Printed cards", picture: "style-cards" },
      { name: "Mithai boxes", picture: "style-mithai-box" },
      { name: "Gift hampers", picture: "style-hamper" },
    ],
  },
  {
    category: "mehendi", tab: "Mehendi", title: "Mehendi", about: "Henna for hands and feet",
    see: "See mehendi artists",
    styles: [
      { name: "Full hands", picture: "style-full-hands" },
      { name: "Palm designs", picture: "style-palms" },
      { name: "Arabic style", picture: "style-arabic" },
      { name: "Feet", picture: "style-feet" },
    ],
  },
  {
    category: "honeymoon", tab: "Honeymoon", title: "Honeymoon", about: "Time away afterwards",
    see: "See honeymoon planners",
    styles: [
      { name: "Beaches", picture: "style-beach" },
      { name: "Backwaters", picture: "style-backwaters" },
      { name: "Mountains", picture: "style-mountains" },
      { name: "Lake cities", picture: "style-lake-city" },
    ],
  },
];

(() => {
  // Four tiles for every service: one with three styles gets a tile for all of them.
  const tiles = (service) => [
    ...service.styles.map((style) => el("li", {},
      el("button", { type: "button", "data-go": service.category },
        el("img", {
          src: `/static/photos/${style.picture}.jpg`, alt: "", width: "640", height: "420",
          loading: "lazy",
        }),
        el("span", {}, style.name)))),
    ...(service.styles.length < 4 ? [el("li", {},
      el("button", { type: "button", class: "idea-all", "data-go": service.category },
        el("span", { class: "ico i-arrow", "aria-hidden": "true" }),
        el("span", {}, service.see)))] : []),
  ];
  const tabs = IDEAS.map((service, place) => el("button", {
    type: "button",
    role: "tab",
    id: `idea-tab-${service.category}`,
    "aria-controls": `idea-${service.category}`,
    "aria-selected": String(!place),
    tabindex: place ? "-1" : "0",
  }, service.tab));
  const panels = IDEAS.map((service, place) => {
    const panel = el("article", {
      class: "idea-row",
      id: `idea-${service.category}`,
      role: "tabpanel",
      "aria-labelledby": `idea-tab-${service.category}`,
    },
    el("div", { class: "idea-head" },
      el("div", {},
        el("h3", {}, service.title),
        el("p", {}, service.about)),
      el("button", { type: "button", class: "idea-see", "data-go": service.category },
        service.see)),
    el("ul", { class: "ideas" }, ...tiles(service)));
    panel.hidden = place > 0;
    return panel;
  });

  function choose(place, focus) {
    tabs.forEach((tab, index) => {
      tab.setAttribute("aria-selected", String(index === place));
      tab.tabIndex = index === place ? 0 : -1;
      panels[index].hidden = index !== place;
    });
    if (focus) tabs[place].focus();
    tabs[place].scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  tabs.forEach((tab, place) => {
    tab.addEventListener("click", () => choose(place, false));
    // Arrow keys move along the tabs, Home and End go to the ends.
    tab.addEventListener("keydown", (event) => {
      const next = { ArrowRight: place + 1, ArrowLeft: place - 1, Home: 0, End: tabs.length - 1 }[event.key];
      if (next === undefined) return;
      event.preventDefault();
      choose((next + tabs.length) % tabs.length, true);
    });
  });

  $("idea-rows").replaceChildren(
    el("div", { class: "idea-tablist", role: "tablist", "aria-label": "Services" }, ...tabs),
    ...panels);
})();
