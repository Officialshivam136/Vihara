/* The My account page: Clerk's sign-in, then the bookings made with the signed-in
   email. This is the only page that loads anything from Clerk.
   Text from the server is only ever set as text, never as HTML. */
"use strict";

let clerk = null;
let shownFor; // whose page is drawn: a user id, or null when signed out

function loadScript(src, attributes = {}) {
  return new Promise((resolve, reject) => {
    const script = el("script", { src, crossorigin: "anonymous", ...attributes });
    script.addEventListener("load", resolve);
    script.addEventListener("error", () => reject(new Error("sign-in did not load")));
    document.head.append(script);
  });
}

function bookingCard(booking) {
  return el("li", {},
    el("h3", {}, `Wedding in ${booking.city}, ${niceDate(booking.event_date)}`,
      el("span", { class: `status ${booking.status}` }, booking.status)),
    ...booking.items.map((item) =>
      el("p", {}, `${item.vendor_name}: ${rupees.format(item.price)}`
        + (item.package ? `, ${item.package.name} package` : "")
        + (item.options ? `, including ${item.options.map((o) => o.name).join(", ")}` : ""))),
    el("p", {}, el("strong", {}, `Total ${rupees.format(booking.total)}`),
      booking.discount ? `, after ${rupees.format(booking.discount)} discount` : "",
      booking.payable ? `, ${rupees.format(booking.payable)} with GST` : ""),
    el("p", {}, el("a", { href: `/app#/booking/${encodeURIComponent(booking.id)}` },
      `Open booking ${booking.id}`)),
  );
}

async function drawBookings() {
  const list = $("my-bookings");
  list.replaceChildren(el("li", {}, "Looking for your bookings…"));
  showError("account-error", "");
  try {
    const token = await clerk.session.getToken();
    const reply = await api("/api/my/bookings", { headers: { Authorization: `Bearer ${token}` } });
    const email = reply.emails[0] || "";
    $("who").textContent = reply.emails.join(", ");
    if ($("account-card-name")) $("account-card-name").textContent = email.split("@")[0] || "Your Account";
    if ($("account-card-handle")) $("account-card-handle").textContent = email || "Verified family account";
    if ($("account-card-initials")) $("account-card-initials").textContent = email ? [...email][0].toUpperCase() : "V";
    if ($("account-card-count")) $("account-card-count").textContent = String(reply.bookings.length);
    list.replaceChildren(...reply.bookings.map(bookingCard));
    if (!reply.bookings.length) {
      list.replaceChildren(el("li", {}, reply.emails.length
        ? "No bookings were made with this email yet."
        : "Your email is not verified yet, so we cannot show bookings."));
    }
  } catch (error) {
    list.replaceChildren();
    showError("account-error", error.message);
  }
}

function draw() {
  // Clerk may still want a step, such as a new password. Until it is done the server
  // refuses the session, so leave Clerk's own form up to ask for it.
  const user = clerk.session?.currentTask ? null : clerk.user?.id || null;
  if (user === shownFor) return;
  shownFor = user;
  $("account-status").hidden = true;
  $("signed-in").hidden = !user;
  $("sign-in").hidden = Boolean(user);
  if (user) {
    clerk.mountUserButton($("user-button"));
    drawBookings();
    if (window.AuthFlow && $("account-stage")) {
      window.AuthFlow.slidePanel($("account-stage"), "signup");
    }
  } else {
    clerk.mountSignIn($("sign-in"), {
      withSignUp: true, // one form for new and returning families
      fallbackRedirectUrl: "/account",
      signUpFallbackRedirectUrl: "/account",
    });
    if (window.AuthFlow && $("account-stage")) {
      window.AuthFlow.enterPage($("account-stage"), "login");
    }
  }
}

async function startAccount() {
  try {
    const { accounts } = await api("/api/settings");
    if (!accounts) throw new Error("Sign-in is not set up.");
    const clerkFiles = `https://${accounts.host}/npm/@clerk`;
    await loadScript(`${clerkFiles}/ui@1/dist/ui.browser.js`); // must come first
    await loadScript(`${clerkFiles}/clerk-js@6/dist/clerk.browser.js`,
      { "data-clerk-publishable-key": accounts.publishable_key });
    clerk = window.Clerk;
    await clerk.load({
      ui: { ClerkUI: window.__internal_ClerkUICtor },
      signInUrl: "/account",
      signUpUrl: "/account",
      telemetry: false,
    });
    clerk.addListener(draw);
    draw();
  } catch {
    $("account-status").hidden = true;
    showError("account-error", "Sign-in could not be loaded. Check your connection and reload "
      + "the page. You can still open a booking with its ID.");
  }
}

if (window.AuthFlow && $("account-stage")) {
  window.AuthFlow.enterPage($("account-stage"), "login");
}

$("sign-out").addEventListener("click", () => clerk.signOut({ redirectUrl: "/account" }));
startAccount();
