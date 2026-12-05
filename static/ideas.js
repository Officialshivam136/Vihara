/* Explore Wedding Services: for each service, some styles a family can ask for.
   The pictures show styles, not any listed vendor's work; every tile opens that
   service's vendors. Loaded before app.js, which makes the [data-go] tiles work. */
"use strict";

const IDEAS = [
  {
    category: "caterer", title: "Catering & Food", about: "How your guests are served",
    see: "See caterers",
    styles: [
      { name: "Thali meals", picture: "style-thali" },
      { name: "Buffet", picture: "style-buffet" },
      { name: "Tandoor and grills", picture: "style-tandoor" },
      { name: "Sweets and desserts", picture: "style-sweets" },
    ],
  },
  {
    category: "photographer", title: "Photography", about: "How your day is remembered",
    see: "See photographers",
    styles: [
      { name: "Candid moments", picture: "style-candid" },
      { name: "Wedding rituals", picture: "style-rituals" },
      { name: "Pre-wedding shoots", picture: "style-prewedding" },
      { name: "Wedding films", picture: "style-films" },
    ],
  },
  {
    category: "decorator", title: "Decor & Lighting", about: "Mandap, stage and flowers",
    see: "See decorators",
    styles: [
      { name: "Floral stage", picture: "style-floral-stage" },
      { name: "Open-air mandap", picture: "style-open-mandap" },
      { name: "Fresh flower work", picture: "style-fresh-flowers" },
    ],
  },
  {
    category: "venue", title: "Venues", about: "Where you celebrate",
    see: "See venues",
    styles: [
      { name: "Banquet halls", picture: "style-banquet" },
      { name: "Heritage venues", picture: "style-fort" },
      { name: "Palace style", picture: "style-palace" },
    ],
  },
  {
    category: "makeup", title: "Makeup & Beauty", about: "Looks for every function",
    see: "See makeup artists",
    styles: [
      { name: "Traditional bridal", picture: "style-bridal-look" },
      { name: "Soft glam", picture: "style-soft-glam" },
      { name: "Jewellery styling", picture: "style-jewellery" },
      { name: "Bride and groom", picture: "style-couple-look" },
    ],
  },
  {
    category: "entertainment", title: "Entertainment", about: "Music and dancing",
    see: "See entertainers",
    styles: [
      { name: "Dhol players", picture: "style-dhol" },
      { name: "Live band", picture: "style-live-band" },
      { name: "DJ", picture: "style-dj" },
      { name: "Dance troupe", picture: "style-dance" },
    ],
  },
  {
    category: "invites", title: "Invites & Gifting", about: "What your guests take home",
    see: "See invite and gift makers",
    styles: [
      { name: "Printed cards", picture: "style-cards" },
      { name: "Mithai boxes", picture: "style-mithai-box" },
      { name: "Gift hampers", picture: "style-hamper" },
    ],
  },
  {
    category: "mehendi", title: "Mehendi", about: "Henna for hands and feet",
    see: "See mehendi artists",
    styles: [
      { name: "Full hands", picture: "style-full-hands" },
      { name: "Palm designs", picture: "style-palms" },
      { name: "Arabic style", picture: "style-arabic" },
      { name: "Feet", picture: "style-feet" },
    ],
  },
  {
    category: "honeymoon", title: "Honeymoon", about: "Time away afterwards",
    see: "See honeymoon planners",
    styles: [
      { name: "Beaches", picture: "style-beach" },
      { name: "Backwaters", picture: "style-backwaters" },
      { name: "Mountains", picture: "style-mountains" },
      { name: "Lake cities", picture: "style-lake-city" },
    ],
  },
];

$("idea-rows").replaceChildren(...IDEAS.map((service) => el("article", { class: "idea-row" },
  el("div", { class: "idea-head" },
    el("h3", {}, service.title),
    el("p", {}, service.about),
    el("button", { type: "button", class: "idea-see", "data-go": service.category },
      service.see)),
  el("ul", { class: "ideas" }, ...service.styles.map((style) => el("li", {},
    el("button", { type: "button", "data-go": service.category },
      el("img", {
        src: `/static/photos/${style.picture}.jpg`, alt: "", width: "640", height: "420",
        loading: "lazy",
      }),
      el("span", {}, style.name))))),
)));
