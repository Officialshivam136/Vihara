<p align="center">
  <img src="static/art/logo.svg" alt="Vihara" height="56">
</p>

<h1 align="center">Vihara</h1>

<p align="center">
  Book a whole wedding's vendors in one request.<br>
  Photographers, caterers, decorators, venues, makeup, entertainment, invites, mehendi and honeymoon, across Delhi NCR and Bijnor.
</p>

<p align="center">
  <a href="https://vihara-in.vercel.app"><b>Live site</b></a> ·
  <a href="DEPLOY.md">Deploy</a> ·
  <a href="MANUAL_TESTS.md">Manual tests</a> ·
  <a href="ANDROID.md">Android apps</a>
</p>

<p align="center">
  <img src="docs/screenshots/desktop-light-home.png" alt="Vihara home page on a laptop" width="900">
</p>

## What it does

A family picks a **city and a wedding date** and sees only the vendors who are free that day, with their prices. They add one vendor per service to a **bundle**, check the total and send **one request**. The team phones them and confirms with each vendor. Nothing is paid online.

- **Families:** search by city and date, browse services and ready-made packages, build a bundle, track a booking from its booking ID, light and dark mode, installable as a phone app.
- **Vendors:** register themselves, add packages and photos, and are listed once the team approves them.
- **Team (admin):** bookings with one next step each, money (20/50/30 plan, invoices, GST, refunds, payouts), reminders to families, enquiries and quotes, reports, staff roles.

## Screenshots

| Services | Vendors free on your date | Your bundle |
| :---: | :---: | :---: |
| <img src="docs/screenshots/desktop-light-services.png" width="300" alt="Services"> | <img src="docs/screenshots/desktop-light-vendors.png" width="300" alt="Vendor list"> | <img src="docs/screenshots/desktop-light-bundle.png" width="300" alt="Bundle"> |

On a phone (the same pages, with a bottom tab bar), and in dark mode:

| Home | Vendors | Bundle | Dark mode |
| :---: | :---: | :---: | :---: |
| <img src="docs/screenshots/phone-light-home.png" width="170" alt="Phone home"> | <img src="docs/screenshots/phone-light-vendors.png" width="170" alt="Phone vendors"> | <img src="docs/screenshots/phone-light-bundle.png" width="170" alt="Phone bundle"> | <img src="docs/screenshots/phone-dark-home.png" width="170" alt="Phone dark mode"> |

The vendors, names and prices in these pictures are sample data. The photos are for illustration, not a vendor's own work.

## Built with

Python 3.12 and Flask, MongoDB, plain JavaScript and CSS (no framework, no build step), Waitress for serving, deployed on Vercel. Fonts (Playfair Display and Poppins) are served from the site itself, and a strict Content-Security-Policy allows no inline scripts or styles.

## Quick start

You need Python 3.12 or newer and MongoDB Community Server (tested with 7.0).

```bash
git clone https://github.com/Officialshivam136/Vihara.git
cd Vihara
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt   # Windows: .venv\Scripts\python
.venv/bin/python mongo_local.py setup                 # protected local database, writes .env
.venv/bin/python db.py                                # collections, indexes, sample vendors
.venv/bin/python app.py                               # http://127.0.0.1:5000
```

Open <http://127.0.0.1:5000>, pick a city and a date, and add a vendor. The admin is at `/admin`. The sections below cover each step in detail: [Setup](#setup), [Database](#database), [Configuration](#configuration) (including email, WhatsApp codes and reminders) and [Test](#test).

To see emails without sending them, put `EMAIL_PROVIDER=console` in `.env`. To send real ones through Gmail, run `python set_email.py` (see [Email](#email)).

## Run the tests

```bash
.venv/bin/python -m pytest
```

Each test uses a temporary `wedding_bundle_test_...` database and drops it afterwards. Details under [Test](#test).

## Project layout

| Path | What is in it |
| --- | --- |
| `app.py`, `serve.py` | The Flask app and the production server |
| `*.py` (bookings, money, invoices, reminders, mailer, whatsapp, ...) | One module per area of the business |
| `static/` | The family pages, admin and vendor pages, styles, fonts, photos, service worker |
| `templates/` | Email and invoice templates |
| `seed/` | Sample vendors loaded by `db.py` |
| `tests/` | The automated tests |
| `android/` | The Android app wrappers ([ANDROID.md](ANDROID.md)) |
| `docs/screenshots/` | The pictures in this file |

Secrets never go in the repository: `.env`, backups and login files are ignored by git.

## Setup

Windows (PowerShell):

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

macOS / Linux:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

## Database

The app has its own password-protected MongoDB on this computer (port 27018,
this computer only). Other MongoDB servers are not changed.

Once:

```powershell
.venv\Scripts\python mongo_local.py setup
.venv\Scripts\python db.py
```

`setup` creates the database logins, writes `MONGODB_URI`, `MONGODB_DB` and
`ADMIN_KEY` to `.env`, and copies any existing `wedding_bundle` data from
`localhost:27017`. `db.py` creates the collections and indexes and loads the
placeholder vendors from `seed/vendors.json`; it is safe to run more than once.

After every restart of the computer:

```powershell
.venv\Scripts\python mongo_local.py start
```

Also `stop` and `status`. On macOS or Linux use `.venv/bin/python`.

Database files, the database administrator's password and backups are in
`%LOCALAPPDATA%\WeddingBundle`. **`.env` holds passwords: never commit or share
it.**

## Configuration

Set these in `.env`, one `NAME=value` per line, or as environment variables, which
take priority. `.env` is read by `app.py`, `serve.py` and the tools, **not** by
`flask run`.

| Setting | Default |
|---|---|
| `MONGODB_URI` | `mongodb://localhost:27017` (written by `setup`) |
| `MONGODB_DB` | `wedding_bundle` |
| `ADMIN_KEY` | none: admin routes refuse everyone until a key or a login is set; 16+ characters |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH` | none; written by `set_admin_login.py` |
| `COMMISSION_PERCENT` | `10` |
| `BUSINESS_NAME` | `Vihara`, shown in the privacy notice |
| `PRIVACY_CONTACT` | none; required when online |
| `PENDING_EXPIRY_DAYS` | `7`: unconfirmed requests lapse; `0` never |
| `RETENTION_MONTHS` | `12`: after the wedding, names, phones and emails are erased |
| `BOOKINGS_PER_HOUR` | `10` saved bookings per internet address |
| `PENDING_PER_PHONE` | `3` unconfirmed requests per phone number |
| `TRUST_PROXY` | `0`; set `1` behind one HTTPS proxy or hosting service |
| `ALLOWED_HOSTS` | only this computer's names; required online, e.g. `bookings.example.com` (comma separated) |
| `EMAIL_PROVIDER` | `off`: no email. `smtp` (see "Email" below) or `console` (test mode, this computer only) |
| `SMTP_USERNAME`, `SMTP_PASSWORD` | needed for `smtp`; written by `set_email.py` |
| `SMTP_HOST`, `SMTP_PORT` | `smtp.gmail.com`, `587` (`465` also works) |
| `MAIL_FROM` | the `SMTP_USERNAME` address |
| `EMAIL_DAILY_LIMIT` | `200` emails a day in all |
| `SITE_URL` | where links in emails point; online it defaults to the first `ALLOWED_HOSTS` name |
| `OTP_PROVIDER` | none: no phone check. `twilio`, `console` (test mode) or `off`; required online |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_VERIFY_SERVICE_SID` | needed for `twilio` |
| `OTP_SECRET` | random on this computer; required online, 32+ characters |
| `OTP_COUNTRY_CODES` | `91`: only these countries are sent codes |
| `OTP_CHANNELS` | `sms`. `whatsapp`, or `whatsapp,sms` to offer both (see "Codes on WhatsApp") |
| `OTP_DAILY_LIMIT` | `100` codes a day in all |
| `CRON_SECRET` | none: reminders go only when sent from the admin page. Set it (16+ random characters) and Vercel's daily cron sends them by themselves |
| `WHATSAPP_PROVIDER` | `off`. `twilio` to send reminders on WhatsApp (see "Reminders on WhatsApp"), or `console` (test mode) |
| `TWILIO_WHATSAPP_FROM`, `TWILIO_TEMPLATE_PAYMENT`, `TWILIO_TEMPLATE_WEDDING` | needed for `WHATSAPP_PROVIDER=twilio` |
| `SHARED_LIMITS` | `1` counts limits in the database (always so on Vercel) |
| `HOST`, `PORT` (`serve.py` only) | `127.0.0.1`, `8000` |
| `WEDDINGBUNDLE_HOME`, `WEDDINGBUNDLE_MONGO_PORT` | see `config.py`, `mongo_local.py` |
| `TEST_MONGODB_URI` (tests only; also read from `.env`) | `mongodb://localhost:27017` |

## Run

Windows:

```powershell
.venv\Scripts\python app.py
```

macOS / Linux:

```bash
.venv/bin/python app.py
```

The server listens on http://127.0.0.1:5000. Stop it with Ctrl+C.

Open http://127.0.0.1:5000 for the customer pages: pick a city and date, press
**See who is free**, add vendors (one for each service: **Swap in** on another
card replaces the one chosen), check the bundle and send the request. **My booking** shows a request again from its booking ID.

### Email

With email set up, the checkout form asks for the family's email address and the
app sends them:

- when they send a request: their booking ID, a link to it and a **pro forma
  invoice**;
- when you press Confirm: an **invoice**.

The invoice is in the email itself, not a PDF, and says it is not a tax invoice.
No money is taken or recorded as paid.

To set it up with Gmail, use a mailbox for the business, because families see the
address:

1. Turn on 2-Step Verification for that Google account.
2. Create an app password at https://myaccount.google.com/apppasswords.
3. In your own terminal, run the command below and restart the app. It sends a
   test email first, and saves the settings only if that works.

```powershell
.venv\Scripts\python set_email.py
```

`set_email.py --off` stops it. Without email set up, the form does not ask for an
address and none is stored. To try it with nothing sent, add
`EMAIL_PROVIDER=console` to `.env`: each email is printed in the server window.

A booking is saved even if its email fails; the family is then told to save the
ID, and you can press **Email invoice** under **More** on the booking. One
address is sent at most 5 emails a day.

### Customer sign-in (optional, Clerk)

Booking never needs an account. With sign-in set up, **My booking** offers a
**Sign in** button; on `/account` a family sees the bookings made with their
verified email. Without the keys there is no sign-in anywhere.

Set up email first (above), because bookings only keep an address then.

1. Create an account at <https://dashboard.clerk.com> and an application. Turn on
   **Email** (verification code) and, if you like, **Google**. Leave
   **Organizations** off. If it is on, set it to **Membership optional**
   ([Organization settings](https://dashboard.clerk.com/~/organizations-settings));
   otherwise Clerk asks every family to create an organization before showing
   anything.
2. Open **API keys** and keep the page open: the publishable key (`pk_test_...`)
   and the secret key (`sk_test_...`).
3. In PowerShell, in the project folder, type them in when asked:

   ```powershell
   .venv\Scripts\python set_clerk.py
   ```

4. Restart the app, open <http://127.0.0.1:5000/account> and sign in.

`set_clerk.py --off` removes the keys. `/account` is the only page that loads
anything from Clerk, and the only one with looser security rules.

**Test keys only, for now.** Clerk's production keys need a domain you own; they
do not work on a `vercel.app` address. Test (development) keys do, but Clerk
limits them to 100 users and says they are not for real production.

### Cities

The city list is in `cities.py`: Delhi NCR (six main cities, then the other towns
and districts of the region) plus Bijnor, which is outside the NCR and so is shown
under "Beyond Delhi NCR". Each vendor has a base city and a list of
cities served; a venue serves only the city it stands in. The owner can add more
cities under **Settings**; wording on the pages that names Delhi NCR and Bijnor
does not change by itself.

### Packages

The packages on the home page (edited under **Settings**; the five starting ones, up to Ultra Premium at 50 lakh,
are in `content.py`) are filled from the vendors free in the chosen city on the chosen date: the cheapest
for each service first, then better-rated ones while the budget allows. A service
with nobody free is shown as such. **Use this package** puts the vendors in the
bundle, where each can be changed.

### Codes on WhatsApp

The booking and vendor forms can send the code on WhatsApp, with SMS as the
other choice. It is **off** until you set `OTP_CHANNELS`, because Twilio must
first be able to send from your own WhatsApp number
([Twilio's guide](https://www.twilio.com/docs/verify/whatsapp/byo)):

1. Upgrade the Twilio account. A trial account cannot register a WhatsApp sender.
2. Get a phone number that is **not** already on WhatsApp or WhatsApp Business.
3. Register it as a WhatsApp sender
   ([self sign-up](https://www.twilio.com/docs/whatsapp/self-sign-up)). This needs
   admin access to a Meta Business Portfolio, and Meta's business verification
   before real use, which can take weeks.
4. In Twilio, create a Messaging Service, add that sender to it, and choose the
   service on the **WhatsApp** tab of your Verify service.
5. Set `OTP_CHANNELS=whatsapp,sms` (the first is offered first) and restart, or
   add it in Vercel and redeploy.

Meta and Twilio charge for each WhatsApp code. With `OTP_PROVIDER=console` you
can try the choice on this computer without any of this.

### Reminders on WhatsApp

Families get one reminder before each payment is due and one a week before the
wedding (see "Reminders to families" under Admin). By email that needs only
email set up. On WhatsApp a business may only start a chat with a template Meta
has approved, so:

1. Register a WhatsApp sender in Twilio, as in steps 1 to 3 above.
2. In Twilio's **Content Template Builder**, make two templates of the
   **Utility** category, in English, with these words (the numbers in braces are
   filled in for each family, in this order):
   - Payment: `Namaste {{1}}, the {{2}} of {{3}} for your wedding booking {{4}} is due on {{5}}. Please pay as agreed with us. If you have already paid, thank you, and please ignore this.`
   - Wedding: `Namaste {{1}}, your wedding on {{2}} is a week away. Booking {{3}}. Your vendors: {{4}}. If anything has changed, please tell us now.`
3. Submit both for WhatsApp approval and wait until they are approved.
4. Set `WHATSAPP_PROVIDER=twilio`, `TWILIO_WHATSAPP_FROM` (the sender, such as
   `+919876543210`), `TWILIO_TEMPLATE_PAYMENT` and `TWILIO_TEMPLATE_WEDDING` (each
   template's Content SID, starting `HX`), with `TWILIO_ACCOUNT_SID` and
   `TWILIO_AUTH_TOKEN`. Restart, or add them in Vercel and redeploy.

Meta and Twilio charge for each message. Only Indian mobile numbers are sent
one. With `WHATSAPP_PROVIDER=console` the messages are printed in the server
window instead, to try it on this computer.

### Vendor registration

**For Vendors** (`/app#/join`) is the sign-up form. The vendor agrees to the
commission rate (`COMMISSION_PERCENT`) and must give an email address; with a
phone check on, they also confirm their mobile number by code. The email is not
confirmed and nothing is sent to it. Nothing is shown to families until you press
**Approve and list** on the admin Vendors tab; **Reject** deletes their details.
Applications nobody decides on are deleted after 90 days. Phone numbers and email
addresses are shown only to you.

Vendors have no password sign-in: you change their price, cities and blocked
dates for them, and can give each a private page (see **Admin**).

### Pictures

The pictures in `static/photos/` are photos from Wikimedia Commons, cropped and
resized. They are shown as illustration, not as any vendor's work. Their licences
require the authors to be named: that is the page at `/credits`
(`static/credits.html`). **If you replace a picture, update that page too.** To
replace one, save a JPEG under the same name: 960 x 480 for services, 720 x 400
for packages, 2400 x 760 for `hero.jpg` and 960 x 620 for `couple.jpg` (the phone
header).

The family and vendor pages follow the founder's Stitch designs: maroon `#64122f`
on a blush-white page, pill buttons, a maroon band behind the banner, a pill nav
and, on phones, a flush bottom tab bar. Fonts: headings in Playfair Display and everything else in Poppins, both
from `static/fonts` (SIL Open Font License, `OFL-playfair-display.txt` and
`OFL.txt`). The admin keeps Poppins headings. Buttons share one shape, with the
same corners and type everywhere (48px high, 44px inside cards), and sit at the
foot of their cards so cards side by side line up. The header of the family pages is white and styled
by `static/header.css`; below 960px its links sit in a menu behind the three-line
button. The logo files are `static/art/logo*.svg`; the wordmark is the Rozha One
typeface turned into shapes.

The home banner's pictures take turns every six seconds (`static/hero.js` and
`hero.css`), with a pause button and dots at the foot of the picture; they start
paused for people who ask their device for less movement. Photos uploaded under
**Settings** (up to six,
kept in the database) replace the built-in ones. To add a built-in one, put a
`<picture>` in
`static/index.html` (a 2400×760 file for wide screens, 960×620 for phones) and
credit it in `static/credits.html`. Under the headline a fine gold line with a
bead, like the border of a wedding card, is the page's one ornament; the search
card (city, date, guests) rests on the lower edge of the banner. Below it come
four plain promises that hold for every booking, **Explore wedding services** (a
picture for each service, with mehendi and honeymoon sharing **More services**),
**Packages by budget**, **How booking works** (three steps on a thread of gold),
**Styles you can ask for**, the questions families ask and the invitation to
vendors.

On a phone (narrower than 760px) the family pages work like an app. A bar at the
bottom holds **Home**, **Services**, **My plan** (with the number of vendors
added, which gives a small jump when someone is added) and **My booking**, and
steps aside on the booking form. Packages swipe sideways. Once a search is made it
folds into one line (city, date and guests) with **Change** to open it again, and
the plan's total with **Continue** sits just above the bar. The styles are in
`static/site.css`, the wiring in `static/app.js`.

**Styles you can ask for** on the home page shows, one service at a time behind
a row of tabs, three or four styles a family can ask for (`static/ideas.js`,
pictures `static/photos/style-*.jpg`). They are illustrations, not vendors' work,
and every tile opens that service's vendors; bookings do not record a style. A
service with three styles gets a fourth tile that leads to all of them. Credit
any new picture in `static/credits.html`.

The footer of the family pages is one block in `static/index.html`, styled by
`static/footer.css`. Its list of services comes from the same list as the
Services menu, in `static/app.js`.

The licences cover the photographers' rights, not the consent of the people shown.
Before advertising with these pictures, consider using photos from your own
vendors, with their clients' permission.

API:

- `GET /api/categories`
- `GET /api/settings` (whether a phone check is on, and the commission rate)
- `GET /api/cities`
- `GET /api/site` (contact, banner words, offer, packages and banner photos)
- `GET /api/vendors/{id}/reviews` (approved reviews; no names)
- `GET /api/vendor/me` (a vendor's private page: `X-Vendor-Key` header)
- `GET` and `POST /api/review` (a family's review: `X-Review-Key` header)
- `POST /api/vendor-applications` (a vendor registering)
- `POST /api/otp/send` and `POST /api/otp/verify` (only with a phone check)
- `GET /api/vendors?city=&category=&max_price=&date=` (`city` means vendors who
  serve it; with `date` as `YYYY-MM-DD`, only vendors free on that day are
  listed)
- `POST /api/bookings`
- `GET /api/bookings/{id}`
- `POST /api/login` (only with an admin login: returns a session, sent like the key)
- `GET /api/admin/bookings?status=` (needs the admin key)
- `POST /api/admin/bookings/{id}/status` (needs the admin key)
- `POST /api/admin/bookings/{id}/email` sends the invoice again (needs the admin key)
- `POST /api/admin/bookings/{id}/erase` (needs the admin key)
- `GET /api/admin/applications` (needs the admin key)
- `POST /api/admin/applications/{id}/approve` with `{"rating": 0}`, which is
  optional (needs the admin key)
- `DELETE /api/admin/applications/{id}` rejects (needs the admin key)
- `GET /api/admin/vendors` (needs the admin key; includes hidden vendors)
- `POST /api/admin/vendors` (needs the admin key)
- `PATCH /api/admin/vendors/{id}` (needs the admin key)
- `GET /api/admin/vendors/{id}/blackouts` (needs the admin key)
- `POST /api/admin/vendors/{id}/blackouts` (needs the admin key)
- `DELETE /api/admin/vendors/{id}/blackouts/{date}` (needs the admin key)
- `DELETE /api/admin/vendors/{id}`, only for a vendor never booked (needs the
  admin key)
- `POST /api/admin/bookings/{id}/payments` and `.../payments/{entry}/void` (needs
  the admin key)
- `POST /api/admin/bookings/{id}/payouts`, `.../payouts/{entry}/void` and
  `.../payouts/{entry}/email` (needs the admin key)
- `POST /api/admin/bookings/{id}/invoice`; `PUT` and `DELETE .../gst` (needs the
  admin key)
- `GET` and `PATCH /api/admin/settings` (needs the admin key)
- `GET /api/admin/me` (who is signed in, and their role)
- `POST /api/admin/bookings` and `PATCH /api/admin/bookings/{id}` add and change
  a booking; `PUT .../schedule`, `.../follow-up`; `POST` and `DELETE .../notes`
- `POST /api/admin/bookings/{id}/review-link`; `GET /api/admin/reviews`,
  `PATCH /api/admin/reviews/{id}`
- `POST` and `DELETE /api/admin/vendors/{id}/link`
- `GET /api/admin/reports`, `/api/admin/export/{bookings|payments|payouts|gst}.csv`
  and `/api/admin/backup`
- `GET` and `PATCH /api/admin/content`; `POST` and `DELETE /api/admin/photos`
- `GET`, `POST`, `PATCH`, `DELETE /api/admin/staff`; `GET /api/admin/activity`

### Try a booking (PowerShell)

With the server running, in a second terminal. This saves a real booking in your
database.

```powershell
$base = "http://127.0.0.1:5000/api"
$vendor = (Invoke-RestMethod "$base/vendors?category=photographer&city=Delhi").vendors[0]
$body = @{
  customer_name  = "Test Family"
  customer_phone = "0000000000"
  customer_email = "test@example.com"   # kept only when email is set up
  city           = "Delhi"
  event_date     = (Get-Date).AddDays(90).ToString("yyyy-MM-dd")
  items          = @(@{ vendor_id = $vendor.id })
  consent        = $true
} | ConvertTo-Json -Depth 3
$booking = Invoke-RestMethod "$base/bookings" -Method Post -ContentType "application/json" -Body $body
Invoke-RestMethod "$base/bookings/$($booking.id)" | ConvertTo-Json -Depth 3
```

### Booking rules

- `customer_name`, `customer_phone`, `city`, `event_date` and at least one item
  are required. Each item has a `vendor_id`.
- With a phone check on, the booking also needs `phone_token`, which
  `/api/otp/verify` gives for the right code. It lasts 30 minutes.
- With email set up, `customer_email` is required: one plain address. Without, it
  is ignored.
- `guests` is optional: a whole number from 1 to 100000.
- An item may list `option_ids`: extras that vendor offers. Their prices are
  added to the item's price.
- `expected_total` is optional: the total the family saw. If prices have changed
  since, the booking is refused. The booking page always sends it.
- `consent` must be `true`: the family agreed to the privacy notice at
  `/privacy`. The time and notice version are stored.
- The phone number has 10 to 15 digits; spaces, dashes and a leading `+` are
  allowed.
- `event_date` is today (India time) or later, at most 3 years ahead. A
  honeymoon date is at most 1 year after it.
- Text fields may not contain line breaks or other hidden control characters.
- One vendor per category, each serving the booking's city, which must be in
  Delhi NCR or be Bijnor.
- Only a honeymoon item may set its own `service_date`, on or after
  `event_date`.
- Commission is rounded to the nearest rupee, half up.
- A request not confirmed within 7 days lapses (status `cancelled`).
- Against fake requests: limits per internet address and per phone number, and a
  hidden field that only automated form fillers fill in.
- The public booking response leaves out the name, phone number, email and
  commission.
- Errors are `{"error": "..."}` with status 400, 401, 404, 413 (request over
  64 KB), 429 (too many requests) or 500.

## Admin

Choose a username and password once, then restart the app:

```powershell
.venv\Scripts\python set_admin_login.py
```

Open http://127.0.0.1:5000/admin and sign in with them. You stay signed in for 12
hours, or until the tab closes. Without a login set up, the page asks for the
`ADMIN_KEY` from `.env` instead. Scripts can still send the key.
The first screen is a dashboard: what is waiting for you (press one to open it),
buttons to add a booking or block a date, totals, a trend chart, bookings by
service, recent bookings and top vendors, all worked out from your own data.
You can also confirm, complete, cancel and reopen bookings, erase a family's
details, look up customers, see commission by month, add, change, hide and
delete vendors, approve or reject vendors who registered, and block or unblock
dates. The search box covers bookings, customers and vendors. The customer page
does not link to admin.

The menu is in groups. Press a group's name to fold it away; this browser
remembers it, and a folded group shows how many things in it are waiting. On a
booking the next step is the main button (**Confirm**, then **Mark completed**)
beside **Manage**; the day sheet, payments, invoice, cancelling, reopening and
erasing are under **More**. On a phone the menu opens from **Menu** in the bar at
the bottom.

### Money, invoices and GST

The site never moves money. You take it and send it yourself (UPI, bank, cash,
card or cheque) and write it down under **Payments**.

- Open a booking there to record what the family paid or what you refunded. A
  mistake is struck out, not deleted. A request money has been taken for does
  not lapse.
- **Share with vendors** splits what has come in. A vendor's share is their price
  less their part of your commission. **Work out amounts** fills in a percentage
  of each share; you can change any figure. You cannot give out more than has
  come in, or give a vendor more than their share.
- Each payment to a vendor has a **Receipt** to print, email or send on WhatsApp.
  It names the booking, not the family. **Vendors** shows one vendor's account
  across all bookings.
- **Invoice** shows a numbered invoice (a pro forma until confirmed) to print or
  save as PDF, and to email.
- GST is off until you save your registered name, address and GSTIN under
  **Settings**. You then add or remove it on each invoice, on top of the price or
  included in it. An invoice with GST is headed "Tax invoice". Have your
  accountant check the format and your SAC code before relying on it.

### Bookings by hand, changes and follow-up

- **Add booking** saves one taken on the phone or in person, as pending. Ask the
  family first and tick that they agreed. It does not lapse.
- **Manage** on a booking changes the family's details, city, date, vendors,
  extras and agreed prices. Only pending and confirmed bookings can be changed.
  Money already recorded must still add up.
- A discount comes out of your commission, so vendors' shares do not change. It
  cannot be more than the commission.
- **Payment plan**: every booking has the usual plan: 20% when the booking comes
  in, 50% on the haldi and mehndi, and 30% three days after the wedding. It
  follows the price, so a discount or GST changes the parts. The **haldi and
  mehndi date** is written under Manage or when adding a booking; left empty,
  two days before the wedding is used. A booking can be given its own plan of up
  to 12 parts, and **Back to the usual 20 / 50 / 30** undoes that. The plan shows
  on the invoice; overdue parts show on the dashboard.
- **Notes and follow-up**: private notes and a date to call back.
- **Looked after by**: each booking can be handed to one person on the team, on
  its card under Bookings or under Manage. A booking added by hand is handed to
  whoever added it. Bookings can be filtered by who looks after them.
- **My work**: each person's own bookings, the families they are to call today,
  and the open bookings nobody looks after yet.

### Reminders to families

Each part of the payment plan that is not yet paid gets **one** reminder, two
days before it is due, and each confirmed wedding gets one a week before. Nothing
else is sent, so families are not chased. Reminders go by email to families who
gave an address, and on WhatsApp once that is set up ("Reminders on WhatsApp").
Each booking records what went; **Reminders to families** in the admin shows what
is coming in the next two weeks and what went lately.

They are sent every morning at 9:30 by Vercel's cron (`vercel.json`), which calls
`/api/cron/reminders` with `CRON_SECRET`. Without that setting, or on this
computer, press **Send what is due today now** on that page. A reminder that does
not go is tried again on the next run, while it is still timely (until the day
after it is due).

### The team's morning email

With the reminders, the owner and every staff member who has an email address get
one email a morning listing what needs doing: requests waiting for vendors,
requests about to lapse, vendors who declined, calls due, overdue payments and,
for the owner and managers, vendor changes and photos to check, applications and
vendors to pay. Someone who takes bookings only sees the bookings given to them.
Nobody gets it twice in a day, and nobody gets an empty one. The owner's address
is under **Settings > Morning email**; staff addresses are under **Settings >
Staff**. **Reminders to families** shows your own list for today and has a
button to send it now.

### Enquiries, quotes and the contact page

- **Enquiries**: families who called or messaged but have not booked. Note the
  name, phone, wedding date, budget, where they heard of us (Instagram, Google,
  a referral and so on) and a date to call back; the call shows on the dashboard,
  under My work and in the morning email. Mark each one quoted, booked or lost.
  **Where families come from** shows, per channel, how many asked, booked and were
  lost, and the commission those bookings earned. An enquiry untouched for a year
  is deleted.
- **Booking forms left unsent**: a family who ticks the privacy box on the
  booking form but does not send it is noted as an enquiry from "Our website",
  to call the next day. If they book after all, it is marked booked.
- **Quotes**: on an enquiry, choose **Book or quote**, pick the vendors and press
  **Send as a quote**. The family gets a private link (copy it or send it on
  WhatsApp) showing the vendors, packages, total and the cancellation rule, and
  books with one tap. Prices and free dates are checked again then. A quote is
  good for 14 days unless you choose otherwise, and can be withdrawn under
  **Enquiries > Quotes sent**.
- **Same family twice**: when a phone number typed for a new booking or enquiry
  already has an open booking or enquiry, a warning names it; booking cards and
  the dashboard show families with two open bookings.
- **Contact us** (`/contact`, linked in the footer) opens a support ticket under
  **Support**, marked "Sent from the contact page". Five messages an hour from one
  address, and a hidden field that only robots fill in.

### Cancellations, costs and the money to come

- **Cancellation rule** (**Pricing**): the share of what a family paid that comes
  back, by days before the wedding. The usual rule is a full refund 60 or more
  days before, half from 30 to 59 days, nothing after. Families see it at
  checkout, on quotes and on the invoice. Cancelling a booking shows what the
  rule gives back and writes it on the booking, so a later change of rule does
  not change it; the card then shows what is still to refund.
- **Costs and profit** (**Reports**, owner only): note monthly costs such as ads,
  salaries and tools; the table shows each month's commission less its costs.
- **Money to come** (**Reports**): the next eight weeks, what families owe by
  their payment plans and what vendors are owed on the day they work, and what is
  already late.
- **Review request**: three days after a booking is marked completed the family
  gets one email asking them to review their vendors, with their own link.
  Not if a review link was already made for them.

### Vendors' packages, answers and payouts

- **Packages**: any vendor (photographer, caterer, mehendi and so on) can have up
  to 6 packages, each with a name, a price and what it includes, such as "Gold:
  two days, one album, a film". Families choose one when they book; its price is
  the vendor's price in the booking, and extras go on top. A vendor with packages
  is listed "From" the cheapest. A booking keeps its package as it was, even if
  the vendor changes it later. Edit them under **Vendors > Packages**, or choose
  one for a booking by hand in the booking form.
- **From their private link** vendors can send changes to their packages,
  extras, price, words, Google Drive folder and website. These wait under
  **Vendors** ("Changes the vendor asked for", and on the dashboard) until you
  approve them or turn them down.
- **Accept or decline**: a vendor sees each new request on their page, and gets
  an email about it if they have an address (with nothing about the family).
  Once every vendor in a request has accepted, it is confirmed and the family is
  emailed. A decline, with the vendor's reason, shows on the booking, on the
  dashboard and in the morning email, for you to find another vendor.
- **Performance** shows, per vendor, how often they said yes to a request and how
  many hours they took to answer, beside cancellations, stars and complaints.
- **Documents** under a vendor can carry the date one runs out (a licence, a GST
  certificate); the morning email warns a month before.
- **Day sheet**, under **More** on a confirmed booking: one printable page with
  the family, the days, each vendor's phone, packages and extras, notes and a
  checklist.
- **Vendors to pay** lists each vendor's share of confirmed and completed
  bookings less what you have sent them, with their UPI ID, and opens the
  booking's payments to record what you send.

### Vendors' details and pages, reviews

- **Their work**: when registering, a vendor may add a link, a Google Drive link
  (Google Drive or Google Photos only) and up to 6 photos, after ticking that
  they may be shown. The browser shrinks each photo and drops its camera data.
  Families see them on the vendor's card and page once you approve; rejected or
  lapsed registrations have their photos deleted. Under **Vendors** you can add
  or remove photos and change the Drive link.

- Under **Vendors**, keep each one's UPI ID or bank account, PAN, agreement date
  and own commission rate. They are stored unencrypted.
- **Their private page** is a link showing that vendor their bookings and what
  you have sent them, with nothing about the families. Anyone with the link can
  open it; a new link ends the old one. From it the vendor can also **block the
  dates** they cannot work (not a day they are booked) and **send photos** of
  their work. Their photos wait under Vendors, and on the dashboard as "Vendor
  photos to check", until you show them to families or turn them down.
- For a completed booking, **Make a review link** and send it to the family.
  Reviews wait under **Reviews** until you show or hide them. Hide only abusive
  or private text.

### Reports and the website

- **Bookings** can be narrowed by status, city and wedding month.
- **Customer requests**: note a family asking to see, correct or erase their
  details, find their bookings by phone number, and mark it done. A done request
  is deleted a year later.
- **Applications**: vendors who registered themselves, to approve or turn down.
- **Packages and cities**: the services and how many vendors each has, the
  packages on the home page, and more cities (owner only).
- **Applications** also has a checklist of documents seen (ID proof, business
  proof, GST certificate, bank proof). No copy is kept, only who saw which one
  and when. A vendor cannot be approved until their ID proof is ticked.
- **Wedding calendar**: every booking in one month view, on the days its
  vendors work, coloured by status (cancelled ones left out). Filter by city or
  status; click a day to see each family, the vendors working that day and a
  link to the booking. Staff who handle bookings can open it too.
- **Availability**: a month calendar for each vendor. Click a day to block or
  open it; days booked through us are marked.
- **Performance**: each vendor's bookings, cancellations, completions, days to
  confirm, review stars and complaints.
- **Disputes** and **Support**: tickets noted from calls and messages, given to
  someone on the team, with notes and a decision when closed. Closed tickets are
  deleted after a year.
- **Pricing and commission**: the usual rate, a discount for bigger bundles and
  the usual featured listing fee.
- **Promotions**: discount codes (always out of our commission, never more than
  it) and featured vendors, shown first with a "Featured" label.
- **Content**: wedding tips, vendor spotlights and common questions. Published
  ones show on the Wedding tips page; questions also on the home page.
- **Activity log**: every change made in the admin panel, with a search.
- **Reports**: commission by wedding month, money in and out, GST by month, and
  CSV files for your accountant.
- **Settings**: theme, GST details, contact phone and email, banner words, an
  offer, banner photos, staff, and a backup to download. An
  offer is only words: it changes no price.

### Staff

Needs the username and password sign-in. Add people under **Settings**.

| Role | Can |
| --- | --- |
| Owner | everything |
| Manager | everything except settings, staff, backups and the activity log |
| Bookings only | add and change bookings (not prices), notes, status, who looks after a booking, blocked dates; sees no commission, payments or reminders |

The server enforces this. Changing or removing someone signs them out. The
activity log records who changed what and is kept for a year.

**Targets**: under Settings, give someone a target of bookings a month. My work
shows bookings confirmed this month by whoever looks after them, against it.

**Two-step sign-in**: with the phone code service on (`OTP_PROVIDER=twilio`),
anyone with a mobile number gets an SMS code when they sign in on a new phone or
computer; that device is then trusted for 30 days. Give staff a number under
Settings > Staff. For your own sign-in set `ADMIN_PHONE` (your mobile number) on
the server. A new number signs the person out of trusted devices.

The search box at the top finds bookings, customers, vendors, enquiries, quotes
and help desk tickets by name, phone or booking ID.

### Extras and themes

Under **Vendors**, give a vendor up to 12 extras with prices (0 for a free
choice). Families tick them on the vendor page or at checkout. Under
**Settings**, choose the accent colour of the whole site (maroon, the usual one, or rani pink, kesar, peacock, neelam or jamun).

The key must be at least 16 characters; the server will not start with a shorter
one. Ten wrong keys from one address lock it out for 15 minutes. To change the
key, edit `.env` and restart.

### Admin API

The page uses these routes, which you can also call yourself. Send the key in the
`X-Admin-Key` header. In a second terminal:

```powershell
$base = "http://127.0.0.1:5000/api"
$auth = @{ "X-Admin-Key" = "paste-your-key-here" }

# bookings and monthly commission
Invoke-RestMethod "$base/admin/bookings" -Headers $auth | ConvertTo-Json -Depth 5

# add a vendor
$new = @{ name = "Sample Decorator D"; category = "decorator"; city = "Noida"
          serves = @("Noida", "Delhi"); price = 95000; rating = 4.4
          portfolio_url = "https://example.com/decorator-d" } | ConvertTo-Json
$added = Invoke-RestMethod "$base/admin/vendors" -Headers $auth -Method Post -ContentType "application/json" -Body $new

# block dates for that vendor
$dates = @{ dates = @((Get-Date).AddDays(30).ToString("yyyy-MM-dd")) } | ConvertTo-Json
Invoke-RestMethod "$base/admin/vendors/$($added.id)/blackouts" -Headers $auth -Method Post -ContentType "application/json" -Body $dates
```

To change a booking's status (`pending`, `confirmed`, `completed` or
`cancelled`), with `$id` set to the booking ID:

```powershell
Invoke-RestMethod "$base/admin/bookings/$id/status" -Headers $auth -Method Post -ContentType "application/json" -Body '{"status": "cancelled"}'
```

### Admin rules

- `portfolio_url` is optional and must start with `http://` or `https://`. It
  shows as "View work" on the vendor's card.
- Everything about a vendor can be changed except their category. Bookings keep
  the price they were made at.
- A rating of 0 shows as "New on Vihara".
- Family details can be erased only from a cancelled or completed booking, and an
  erased booking cannot be reopened or confirmed again.
- Cancelling a booking frees its vendors' dates at once. A cancelled booking can
  be reopened only if all its dates are still free.
- A date on which a vendor has a booking cannot be blocked. If any date in a
  request is booked, none of them are blocked.
- Monthly commission counts confirmed and completed bookings, by wedding month.
- Unblocking a date makes the vendor bookable on it again.

## Going online (HTTPS)

For Vercel, which is the chosen host, follow [DEPLOY.md](DEPLOY.md). The rest of
this section is for running on your own server instead; the settings in the table
above, including the phone check, apply there too.

`python app.py` is for development. Plain HTTP works only from the same computer;
anyone else must use HTTPS.

HTTPS needs a certificate, which a reverse proxy or hosting service provides. On
your own server with a domain pointing at it, [Caddy](https://caddyserver.com)
gets and renews the certificate itself. Its whole `Caddyfile`:

```
bookings.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

Then run the app behind it with these environment variables:

```
ADMIN_KEY=<generated key>
MONGODB_URI=<address of a password-protected database, including its login>
TRUST_PROXY=1
ALLOWED_HOSTS=bookings.example.com
PRIVACY_CONTACT=<how families reach you about their data>
BUSINESS_NAME=<your business name>
OTP_PROVIDER=twilio
TWILIO_ACCOUNT_SID=<from Twilio>
TWILIO_AUTH_TOKEN=<from Twilio>
TWILIO_VERIFY_SERVICE_SID=<from Twilio>
OTP_SECRET=<long random text>
EMAIL_PROVIDER=smtp
SMTP_USERNAME=<the sending address>
SMTP_PASSWORD=<its app password>
```

The app refuses to start online without a database login, a privacy contact or
`ALLOWED_HOSTS`.

```bash
python serve.py
```

On a hosting service, set `HOST=0.0.0.0` and the `PORT` it asks for, but only if
its HTTPS proxy is the sole way to reach the app.

This was tested with a stand-in proxy and a throwaway certificate, not with
Caddy or a particular host.

## Pilot tools

```powershell
.venv\Scripts\python import_vendors.py my_vendors.csv   # see vendors_template.csv
.venv\Scripts\python import_vendors.py --hide-samples
.venv\Scripts\python import_vendors.py --check          # ready for the pilot?
.venv\Scripts\python report.py --since 2027-01-01 --out pilot-report.md
.venv\Scripts\python backup.py                          # keeps 30 days
.venv\Scripts\python backup.py restore <file>           # into an empty database
```

Backups hold names, phone numbers and email addresses and are not encrypted.

## Test

Windows:

```powershell
.venv\Scripts\python -m pytest
```

macOS / Linux:

```bash
.venv/bin/python -m pytest
```

Tests need a MongoDB that allows them to create databases: by default the one on
`localhost:27017`, not the app's protected one. Each test creates a temporary
`wedding_bundle_test_...` database and drops it afterwards.
