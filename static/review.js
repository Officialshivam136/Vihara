/* Families rate their vendors after the wedding, from a private link we send.
   Text from the server is only ever set as text, never as HTML. */
"use strict";

const STAR_WORDS = ["Poor", "Not good", "All right", "Good", "Excellent"];

const linkKey = () => location.hash.slice(1);
const sentence = (text) => text.charAt(0).toUpperCase() + text.slice(1);

function question(item) {
  const name = `stars-${item.vendor_id}`;
  const stars = STAR_WORDS.map((word, index) => el("label", {},
    el("input", { type: "radio", name, value: String(index + 1) }),
    el("span", {}, `${index + 1} ${word}`)));
  const words = el("textarea", { rows: "2", maxlength: "500",
    "aria-label": `Your words about ${item.name}`, placeholder: "A few words (optional)" });
  return el("fieldset", { class: "panel ask", "data-vendor": item.vendor_id },
    el("legend", {}, `${item.name}, ${item.category}`),
    el("div", { class: "star-row" }, ...stars),
    words);
}

function draw(booking) {
  const left = booking.items.filter((item) => !item.reviewed);
  $("about").textContent = `Your wedding in ${booking.city} on ${niceDate(booking.event_date)}. `
    + (left.length ? "Rate any of the vendors below." : "");
  $("review-form").hidden = !left.length;
  $("items").replaceChildren(...left.map(question));
  if (!left.length) {
    $("thanks").textContent = "Thank you. We have your review and will read it before it shows.";
    $("thanks").hidden = false;
  }
}

async function show() {
  showError("err-page", "");
  showError("err-review", "");
  $("thanks").hidden = true;
  $("review-form").hidden = true;
  $("review-form").reset();
  $("about").textContent = "";
  try {
    draw(await api("/api/review", { headers: { "X-Review-Key": linkKey() }, cache: "no-store" }));
  } catch (error) {
    showError("err-page", sentence(error.message));
  }
}

async function send(event) {
  event.preventDefault();
  showError("err-review", "");
  const reviews = [...$("items").children].flatMap((box) => {
    const chosen = box.querySelector("input:checked");
    if (!chosen) return [];
    return [{ vendor_id: box.dataset.vendor, stars: Number(chosen.value),
      comment: box.querySelector("textarea").value }];
  });
  if (!reviews.length) {
    showError("err-review", "Choose stars for at least one vendor.");
    return;
  }
  if (!$("consent").checked) {
    showError("err-review", "Tick the box so that we may show your review.");
    return;
  }
  const button = event.submitter;
  button.disabled = true;
  try {
    const booking = await api("/api/review", {
      method: "POST",
      headers: { "X-Review-Key": linkKey(), "Content-Type": "application/json" },
      body: JSON.stringify({ consent: true, reviews }),
    });
    $("review-form").reset();
    draw(booking);
    $("thanks").textContent = "Thank you. We will read your review before it shows.";
    $("thanks").hidden = false;
    $("thanks").scrollIntoView({ block: "nearest" });
  } catch (error) {
    showError("err-review", sentence(error.message));
  } finally {
    button.disabled = false;
  }
}

$("review-form").addEventListener("submit", send);
window.addEventListener("hashchange", show);
show();
