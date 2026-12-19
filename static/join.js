/* Vendors registering themselves. The founder approves each one in admin before
   families see it. Loaded before app.js, whose state and helpers are used once
   the page runs. */
"use strict";

const join = { filled: false, codeFor: "", token: "", tokenFor: "", photos: [] };
const MAX_WORK_PHOTOS = 6; // the server's limit

// Server field names -> the box each message belongs beside.
const JOIN_ERRORS = [
  [/^name /, "name", "Enter your business name."],
  [/^contact_name /, "contact", "Enter your name."],
  [/^customer_phone must be a mobile/, "phone", "Enter a mobile number we can send a code to."],
  [/^phone already has/, "phone", "This number already has applications waiting for our call."],
  [/^phone_token/, "general", "Please check your phone number with a new code."],
  [/^phone /, "phone", "Enter a phone number with 10 to 15 digits."],
  [/^category /, "category", "Choose your service."],
  [/^city /, "city", "Choose the city you are based in."],
  [/^serves /, "serves", "Choose cities from the list."],
  [/^price /, "price", "Enter your starting price in whole rupees."],
  [/^portfolio_url /, "link", "Enter a web address starting with https://"],
  [/^drive_url /, "drive", "Paste the link of a Google Drive folder, starting with https://drive.google.com/"],
  [/^(work_photos|each work photo) /, "photos", "One of the photos could not be used. Remove it and try another."],
  [/^photo_rights /, "rights", "Please tick the box to confirm the photos may be shown."],
  [/^about /, "about", "Please keep this under 500 characters."],
  [/^consent /, "consent", "Please tick the box to agree."],
  [/^code /, "code", "Type the digits we sent you."],
  [/^email /, "email", "Enter an email address, like name@gmail.com"],
];
const JOIN_FIELDS = ["name", "category", "city", "serves", "price", "about", "link", "drive",
  "photos", "rights",
  "contact", "phone", "email", "code", "consent", "general"];

const joinValue = (field) => $(`v-${field}`).value.trim();

let joinStep = 0;
let joinRenderOtp = null;

function setJoinStep(nextStep) {
  const target = Math.max(0, Math.min(2, Number(nextStep) || 0));
  const panes = [...document.querySelectorAll("[data-join-pane]")];
  const fromEl = panes[joinStep];
  const toEl = panes[target];
  if (fromEl && toEl && fromEl !== toEl) {
    if (window.AuthFlow) window.AuthFlow.stepChange($("join-stage"), fromEl, toEl);
    else { fromEl.hidden = true; toEl.hidden = false; }
  }
  joinStep = target;
  const counter = $("join-step-counter");
  if (counter) counter.textContent = target === 2 ? "Last step" : `Step ${target + 1} of 3`;
  document.querySelectorAll("[data-step-ind]").forEach((ind) => {
    const idx = Number(ind.dataset.stepInd);
    const stateName = idx < target ? "done" : idx === target ? "active" : "pending";
    ind.dataset.state = stateName;
    const dot = ind.querySelector(".su-step-item__dot");
    if (dot) dot.textContent = stateName === "done" ? "✓" : String(idx + 1);
  });
}

function updateJoinCard() {
  const name = joinValue("name");
  const cat = $("v-category").value;
  const city = $("v-city").value;
  const price = Number(joinValue("price"));
  const nameEl = $("join-card-name");
  const handleEl = $("join-card-handle");
  const priceEl = $("join-card-price");
  const cityEl = $("join-card-city");
  const photosEl = $("join-card-photos");
  const initEl = $("join-card-initials");
  if (nameEl) nameEl.textContent = name || "Your Business";
  if (handleEl) {
    const catLabel = cat && typeof service === "function" ? service(cat).label : "";
    handleEl.textContent = [catLabel, city].filter(Boolean).join(" · ") || "Choose your service & city";
  }
  if (priceEl) priceEl.textContent = price > 0 ? `₹${price.toLocaleString("en-IN")}` : "—";
  if (cityEl) cityEl.textContent = city || "—";
  if (photosEl) photosEl.textContent = `${join.photos.length} / ${MAX_WORK_PHOTOS}`;
  if (initEl) initEl.textContent = name ? [...name][0].toUpperCase() : "V";
}

function drawJoin() {
  $("join-commission").textContent = `${state.commission}%`;
  const stage = $("join-stage");
  if (join.filled || !state.cities.main.length) {
    if (stage && window.AuthFlow && stage.dataset.takeover !== "1") {
      window.AuthFlow.enterPage(stage, stage.dataset.mode || "signup");
    }
    return;
  }
  join.filled = true;
  $("v-category").replaceChildren(el("option", { value: "" }, "Choose your service"),
    ...state.categories.map((name) => el("option", { value: name }, service(name).label)));
  fillCities($("v-city"), "Choose a city");
  const box = (city) => el("label", {},
    el("input", { type: "checkbox", name: "serves", value: city }), city);
  $("v-main-cities").replaceChildren(...state.cities.main.map(box));
  $("v-other-cities").replaceChildren(...state.cities.other.map(box));
  $("v-beyond-cities").replaceChildren(...state.cities.beyond.map(box));
  showServes();
  showJoinStep();
  updateJoinCard();
  if (stage && window.AuthFlow) {
    window.AuthFlow.enterPage(stage, "signup");
  }
}

// A venue stands in one place; everyone else says where they travel.
function showServes() {
  const venue = $("v-category").value === "venue";
  $("v-serves").hidden = venue;
  const base = $("v-city").value;
  for (const input of document.querySelectorAll('#v-serves input[name="serves"]')) {
    if (input.value === base) input.checked = true;
  }
}

function showJoinStep() {
  const phone = joinValue("phone");
  const checked = join.tokenFor !== "" && join.tokenFor === phone;
  const waiting = !checked && join.codeFor !== "" && join.codeFor === phone;
  $("v-code-field").hidden = !waiting;
  $("v-code-channel").hidden = !state.phoneCheck || checked || state.channels.length < 2;
  $("v-submit").textContent = !state.phoneCheck || checked ? "Send my application"
    : waiting ? "Confirm and apply" : sendButtonText();
}

function clearJoinErrors() {
  for (const field of JOIN_FIELDS) showError(`err-v-${field}`, "");
}

function showJoinError(message) {
  const rule = JOIN_ERRORS.find(([pattern]) => pattern.test(message));
  // Messages that name a business are already written for people.
  const field = rule ? rule[1] : / (is already|has already) /.test(message) ? "name" : "general";
  const text = rule ? rule[2] : message.charAt(0).toUpperCase() + message.slice(1);
  showError(`err-v-${field}`, text);
  const node = $(`v-${field}`) || $(`err-v-${field}`);
  const pane = node.closest("[data-join-pane]");
  if (pane && Number(pane.dataset.joinPane) !== joinStep) {
    setJoinStep(Number(pane.dataset.joinPane));
  }
  if (window.AuthFlow && node.closest(".su-field")) {
    window.AuthFlow.shake(node.closest(".su-field"));
  }
  node.scrollIntoView({ block: "center" });
  if (node.matches("input, select, textarea")) node.focus({ preventScroll: true });
}

async function sendJoinCode() {
  const channel = chosenChannel("v-channel");
  await post("/api/otp/send", { customer_phone: joinValue("phone"), channel });
  join.codeFor = joinValue("phone");
  $("v-code").value = "";
  $("v-code-label").textContent = `Code we sent ${CHANNEL_WORDS[channel]}`;
  $("v-code-status").textContent =
    `Code sent to ${join.codeFor} ${CHANNEL_WORDS[channel]}. It can take a minute.`;
  showJoinStep();
  $("v-code").focus();
}

/* ---------- photos of their work ---------- */
function drawJoinPhotos() {
  $("v-photo-list").replaceChildren(...join.photos.map((photo, place) => {
    const remove = el("button", { type: "button", class: "link" }, "Remove");
    remove.addEventListener("click", () => {
      join.photos.splice(place, 1);
      drawJoinPhotos();
    });
    return el("li", {}, thumbnail(photo.canvas), remove);
  }));
  $("v-rights-box").hidden = !join.photos.length;
  $("v-photos").disabled = join.photos.length >= MAX_WORK_PHOTOS;
  const preview = $("join-drop-preview");
  const label = $("join-drop-label");
  const cardAvatar = $("join-card-avatar");
  if (join.photos.length) {
    const firstSrc = join.photos[0].data;
    if (preview) { preview.src = firstSrc; preview.hidden = false; }
    if (label) label.hidden = true;
    if (cardAvatar && !cardAvatar.querySelector("img")) {
      const land = () => {
        const img = document.createElement("img");
        img.src = firstSrc;
        img.alt = "";
        cardAvatar.replaceChildren(img);
      };
      if (window.AuthFlow) window.AuthFlow.flyAvatar($("join-stage"), $("join-photo-drop"), cardAvatar, firstSrc, land);
      else land();
    } else if (cardAvatar && cardAvatar.querySelector("img")) {
      cardAvatar.querySelector("img").src = firstSrc;
    }
  } else {
    if (preview) { preview.hidden = true; preview.removeAttribute("src"); }
    if (label) label.hidden = false;
    if (cardAvatar && !cardAvatar.querySelector("#join-card-initials")) {
      cardAvatar.replaceChildren(el("span", { class: "su-card__initials", id: "join-card-initials" },
        joinValue("name") ? [...joinValue("name")][0].toUpperCase() : "V"));
    }
  }
  updateJoinCard();
}

async function addJoinPhotos(droppedFiles) {
  showError("err-v-photos", "");
  const files = droppedFiles ? [...droppedFiles] : [...$("v-photos").files];
  if (!droppedFiles) $("v-photos").value = "";
  const room = MAX_WORK_PHOTOS - join.photos.length;
  if (files.length > room) showError("err-v-photos", `Only ${MAX_WORK_PHOTOS} photos in all: the first ${room} were added.`);
  for (const file of files.slice(0, room)) {
    try {
      join.photos.push(await shrinkPicture(file));
    } catch (error) {
      showError("err-v-photos", `${file.name}: ${error.message}`);
    }
    drawJoinPhotos();
  }
}

// What is plainly missing, before a code (which costs a message) is sent.
function joinGap() {
  if (!joinValue("name")) return "name is required";
  if (!$("v-category").value) return "category is required";
  if (!$("v-city").value) return "city is required";
  if (!Number(joinValue("price"))) return "price must be given";
  if (!joinValue("contact")) return "contact_name is required";
  if (!joinValue("phone")) return "phone is required";
  // The same rough shape the server insists on, checked before a code is spent.
  if (!/^[^\s@]+@[^\s@]+\.[a-z]{2,}$/i.test(joinValue("email"))) return "email is not valid";
  if (join.photos.length && !$("v-rights").checked) return "photo_rights is required";
  if (!$("v-consent").checked) return "consent is required";
  return "";
}

async function joinPhoneChecked() {
  const phone = joinValue("phone");
  if (!state.phoneCheck || join.tokenFor === phone) return true;
  if (join.codeFor !== phone) {
    await sendJoinCode();
    return false;
  }
  if (!joinValue("code")) {
    showJoinError("code is needed");
    return false;
  }
  const reply = await post("/api/otp/verify", { customer_phone: phone, code: joinValue("code") });
  if (window.AuthFlow && $("join-stage")) await window.AuthFlow.otpSuccess($("join-stage"));
  join.token = reply.phone_token;
  join.tokenFor = phone;
  return true;
}

async function submitJoin(event) {
  event.preventDefault();
  clearJoinErrors();
  const gap = joinGap();
  if (gap) {
    showJoinError(gap);
    return;
  }
  $("v-submit").disabled = true;
  $("v-submit").textContent = "Sending…";
  try {
    if (!await joinPhoneChecked()) return;
    const reply = await post("/api/vendor-applications", {
      name: joinValue("name"),
      category: $("v-category").value,
      city: $("v-city").value,
      serves: [...document.querySelectorAll('#v-serves input[name="serves"]:checked')]
        .map((input) => input.value),
      price: Number(joinValue("price")),
      about: $("v-about").value,
      portfolio_url: joinValue("link"),
      drive_url: joinValue("drive"),
      work_photos: join.photos.map((photo) => photo.data),
      photo_rights: $("v-rights").checked,
      contact_name: joinValue("contact"),
      phone: joinValue("phone"),
      email: joinValue("email"),
      consent: $("v-consent").checked,
      website: $("v-website").value,
      ...(state.phoneCheck ? { phone_token: join.token } : {}),
    });
    const business = reply.business;
    $("join-done-text").textContent = `Thank you. We have ${business}'s details and will `
      + `call ${joinValue("phone")} to check them. Families see you once we approve.`;
    if ($("join-welcome-title")) $("join-welcome-title").textContent = `Welcome to Vihara, ${business}`;
    if ($("join-welcome-sub")) $("join-welcome-sub").textContent = `We will call ${joinValue("phone")} shortly to verify your listing.`;
    $("join-form").reset();
    $("join-form").hidden = true;
    $("join-done").hidden = false;
    join.codeFor = "";
    join.token = "";
    join.tokenFor = "";
    join.photos = [];
    drawJoinPhotos();
    showServes();
    const stage = $("join-stage");
    if (stage && window.AuthFlow) {
      stage.dataset.takeover = "1";
      window.AuthFlow.takeover(stage, { particles: true });
    }
    $("join-done").scrollIntoView({ block: "center" });
    $("join-done-title").focus({ preventScroll: true });
  } catch (error) {
    if (error.message.startsWith("phone_token")) join.tokenFor = "";
    showJoinError(error.message);
  } finally {
    $("v-submit").disabled = false;
    showJoinStep();
  }
}

$("join-form").addEventListener("submit", submitJoin);
// A message goes away as soon as its box is changed.
$("join-form").addEventListener("input", (event) => {
  const { id, name } = event.target;
  const field = name === "serves" ? "serves" : id.replace(/^v-/, "");
  if (JOIN_FIELDS.includes(field)) showError(`err-v-${field}`, "");
  updateJoinCard();
});
$("v-photos").addEventListener("change", () => addJoinPhotos());
$("v-category").addEventListener("change", () => { showServes(); updateJoinCard(); });
$("v-city").addEventListener("change", () => { showServes(); updateJoinCard(); });
$("v-phone").addEventListener("input", showJoinStep);
$("v-all-main").addEventListener("click", () => {
  for (const input of $("v-main-cities").querySelectorAll("input")) input.checked = true;
});
$("v-resend").addEventListener("click", async () => {
  clearJoinErrors();
  $("v-resend").disabled = true;
  try {
    await sendJoinCode();
    if (joinRenderOtp) joinRenderOtp();
  } catch (error) {
    showJoinError(error.message);
  } finally {
    $("v-resend").disabled = false;
  }
});

const resetJoinStage = () => {
  $("join-done").hidden = true;
  $("join-form").hidden = false;
  const stage = $("join-stage");
  if (stage) delete stage.dataset.takeover;
  setJoinStep(0);
  updateJoinCard();
  if (stage && window.AuthFlow) {
    window.AuthFlow.placePanel(stage, "signup");
    window.AuthFlow.resetOtpBoxes(stage);
  }
  $("v-name").focus();
};
$("join-again").addEventListener("click", resetJoinStage);
if ($("join-again-stage")) $("join-again-stage").addEventListener("click", resetJoinStage);

// Step navigation buttons
document.querySelectorAll("[data-join-next]").forEach((btn) => {
  btn.addEventListener("click", () => setJoinStep(Number(btn.dataset.joinNext)));
});
document.querySelectorAll("[data-join-prev]").forEach((btn) => {
  btn.addEventListener("click", () => setJoinStep(Number(btn.dataset.joinPrev)));
});

// Segmented mode switch (Showcase <-> Register liquid sweep!)
document.querySelectorAll("[data-join-mode]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const mode = btn.dataset.joinMode;
    const sw = $("join-mode-switch");
    if (sw) sw.dataset.mode = mode === "signup" ? "right" : "left";
    document.querySelectorAll("[data-join-mode]").forEach((b) => {
      b.setAttribute("aria-pressed", String(b === btn));
    });
    if (window.AuthFlow && $("join-stage")) {
      window.AuthFlow.slidePanel($("join-stage"), mode);
    }
  });
});

// Circular photo drop zone drag & drop + click
const joinDrop = $("join-photo-drop");
if (joinDrop) {
  joinDrop.addEventListener("click", () => !$("v-photos").disabled && $("v-photos").click());
  joinDrop.addEventListener("keydown", (e) => {
    if ((e.key === "Enter" || e.key === " ") && !$("v-photos").disabled) {
      e.preventDefault();
      $("v-photos").click();
    }
  });
  joinDrop.addEventListener("dragenter", (e) => { e.preventDefault(); joinDrop.setAttribute("data-hover", ""); });
  joinDrop.addEventListener("dragover", (e) => e.preventDefault());
  joinDrop.addEventListener("dragleave", () => joinDrop.removeAttribute("data-hover"));
  joinDrop.addEventListener("drop", (e) => {
    e.preventDefault();
    joinDrop.removeAttribute("data-hover");
    if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
      addJoinPhotos(e.dataTransfer.files);
    }
  });
}

// 6-box OTP visual row
if (window.AuthFlow && $("join-otp-row")) {
  joinRenderOtp = window.AuthFlow.wireOtpRow($("v-code"), $("join-otp-row"));
}
