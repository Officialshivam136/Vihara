/* The contact form: each message opens a support ticket for our team. */
"use strict";

const FIELDS = ["name", "phone", "email", "booking_id", "message"];
const capitalFirst = (text) => text.charAt(0).toUpperCase() + text.slice(1);

// Our phone and email, if the owner has written them on the site.
api("/api/site").then((site) => {
  const ways = [site.phone, site.email].filter(Boolean);
  if (!ways.length) return;
  $("contact-direct").textContent = `Or reach us directly: ${ways.join(", ")}.`;
  $("contact-direct").hidden = false;
}).catch(() => {});

$("contact-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  for (const field of [...FIELDS, "contact"]) showError(`err-${field}`, "");
  const body = {
    from: document.querySelector('input[name="from"]:checked').value,
    name: $("contact-name").value.trim(),
    phone: $("contact-phone").value.trim(),
    message: $("contact-message").value.trim(),
    ...($("contact-email").value.trim() ? { email: $("contact-email").value.trim() } : {}),
    ...($("contact-booking").value.trim() ? { booking_id: $("contact-booking").value.trim() } : {}),
    ...($("contact-website").value ? { website: $("contact-website").value } : {}),
  };
  if (!body.name) return showError("err-name", "Write your name.");
  if (!body.phone) return showError("err-phone", "Write a phone number we can call.");
  if (!body.message) return showError("err-message", "Write your message.");
  const button = event.submitter;
  button.disabled = true;
  try {
    await api("/api/contact", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    $("contact-form").hidden = true;
    $("contact-sent").hidden = false;
    $("contact-sent").scrollIntoView({ block: "start" });
  } catch (error) {
    const field = FIELDS.find((name) => error.message.startsWith(name));
    showError(field ? `err-${field}` : "err-contact", capitalFirst(error.message));
  } finally {
    button.disabled = false;
  }
  return undefined;
});
