/* Wedding tips, vendor spotlights and common questions, written in the admin
   panel. The page, its footer link and the home page's questions only show once
   something is published. Text is only ever set as text, never as HTML.
   Loaded before app.js, which shows the page. */
"use strict";

let ARTICLES = []; // published ones, newest first
const ARTICLE_KIND_WORDS = { tip: "Wedding tip", spotlight: "Vendor spotlight", faq: "Common question" };

api("/api/articles").then(({ articles }) => {
  ARTICLES = articles;
  showArticles();
}).catch(() => {});

function showArticles() {
  const questions = ARTICLES.filter((a) => a.kind === "faq");
  $("faq").hidden = !questions.length;
  $("faq-list").replaceChildren(...questions.map((a) => el("details", {},
    el("summary", {}, a.title), ...a.body.map((part) => el("p", {}, part)))));
  $("foot-tips").hidden = !ARTICLES.length;
  drawTips();
}

function drawTips() {
  $("tips-list").replaceChildren(...(ARTICLES.length ? ARTICLES.map((a) => el("article", {},
    el("p", { class: "kind" }, ARTICLE_KIND_WORDS[a.kind]
      + (a.vendor_name ? `: ${a.vendor_name}` : "")),
    el("h2", {}, a.title),
    ...a.body.map((part) => el("p", {}, part)),
    ...(a.vendor_id ? [el("p", {}, el("a", { href: `#/vendor/${a.vendor_id}` },
      `See ${a.vendor_name}`))] : []))) : [el("p", { class: "hint" }, "Nothing here yet.")]));
}
