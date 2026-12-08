# Putting Vihara on Vercel

**Live since 2026-12-05 at <https://vihara-in.vercel.app>**, in the Vercel project
`vihara-in`. (`vihara.vercel.app` belongs to someone else.)

The project is connected to the GitHub repository: **every push to `main`
publishes to the live site.** Nothing runs the tests first, so run them yourself:

```powershell
.venv\Scripts\python -m pytest
git status                      # check that only what you mean to publish is listed
git add -A
git commit -m "What changed"
git push
```

If a deployment fails to build, the previous one stays live. A push to any other
branch makes a preview copy, which will not work because the settings exist only
for production.

Keep `"framework": "flask"` in `vercel.json`. Without it a new project serves the
folder as plain files: the app does not run and the source code can be downloaded.

Admin is at <https://vihara-in.vercel.app/admin>, with the same username and
password as on this computer. The live admin key is `LIVE_ADMIN_KEY` in `.env`.

The steps below are how it was set up, for doing it again.

## Before you start

- **Vercel plan.** The free Hobby plan is for non-commercial use only
  ([fair use rules](https://vercel.com/docs/limits/fair-use-guidelines)). A service
  that earns commission needs the Pro plan. Hobby is reasonable for your own
  testing, before real families.
- **SMS costs money** for each code. The app sends at most 100 a day unless you
  change `OTP_DAILY_LIMIT`.
- Type passwords and keys into Vercel yourself. Do not put them in chat, in git or
  in screenshots.

## 1. Database: MongoDB Atlas

1. Create an account at mongodb.com/atlas and a cluster in a Mumbai region.
2. Add a database user with the roles `readWrite` and `dbAdmin` on the database
   `wedding_bundle`, and a long generated password.
3. Under network access, allow `0.0.0.0/0`. Vercel has no fixed address, so the
   password is what protects the database.
4. Copy the connection string (`mongodb+srv://...`) and put the password in it.

## 2. SMS codes: Twilio Verify

1. Create a Twilio account. The **Account SID** and **Auth Token** are on the
   Console home page.
2. Get a Verify service SID (starts `VA`):
   - **Trial account:** it cannot create its own service. Open **Identity >
     Verify > Overview > Try out Verify** and copy the service SID from the code
     block there
     ([Twilio's trial guide](https://www.twilio.com/docs/usage/trials/try-out-verify)).
   - **Upgraded account:** create a service under **Identity > Verify >
     Services**.
3. Check that India is allowed under **Identity > Verify > Fraud & Geo
   Permissions**.
4. A trial only sends to numbers you have verified in Twilio, with Twilio's test
   wording, for a limited time and number of codes. The message is labelled
   "SAMPLE TEST", not with your business name. Upgrade before families use it.

Twilio's [India SMS rules](https://www.twilio.com/en-us/guidelines/in/sms) describe
an international route without DLT registration (messages arrive from a random
number) and a branded domestic route that needs it. Send yourself a code on an
Indian number before relying on either.

## 3. Settings and first deployment

In PowerShell, in the project folder:

```powershell
vercel link          # create a new project called vihara-in
```

Add each setting; it asks for the value:

```powershell
vercel env add MONGODB_URI production
vercel env add TWILIO_ACCOUNT_SID production
vercel env add TWILIO_AUTH_TOKEN production
vercel env add TWILIO_VERIFY_SERVICE_SID production
vercel env add ADMIN_KEY production        # a new one, not your local key
vercel env add ADMIN_USERNAME production   # from set_admin_login.py
vercel env add ADMIN_PASSWORD_HASH production
vercel env add OTP_SECRET production
vercel env add OTP_PROVIDER production     # twilio
vercel env add OTP_CHANNELS production     # optional: whatsapp,sms (see README first)
vercel env add ALLOWED_HOSTS production    # vihara-in.vercel.app
vercel env add PRIVACY_CONTACT production  # how families reach you
vercel env add BUSINESS_NAME production    # shown in the privacy notice
vercel env add MONGODB_DB production       # wedding_bundle
vercel env add EMAIL_PROVIDER production   # smtp
vercel env add SMTP_USERNAME production    # the address that sends invoices
vercel env add SMTP_PASSWORD production    # its app password
vercel env add SITE_URL production         # https://vihara-in.vercel.app
vercel env add CLERK_PUBLISHABLE_KEY production   # optional: customer sign-in
vercel env add CLERK_SECRET_KEY production        # optional: both or neither
vercel env add CRON_SECRET production      # optional: reminders, the review email and the team's morning email
vercel env add ADMIN_PHONE production      # optional: your mobile, for a code when you sign in on a new device
vercel env add WHATSAPP_PROVIDER production       # optional: twilio (README first)
```

The last four send families their booking ID and invoice ("Email" in the
[README](README.md) says how to get a Gmail app password). Leave them all out to
run without email.

To get `ADMIN_USERNAME` and `ADMIN_PASSWORD_HASH` without changing your local
login, run `set_admin_login.py --env live.env`, copy the two lines from
`live.env`, then delete that file.

To make a random value for `ADMIN_KEY` and `OTP_SECRET` (run it once for each):

```powershell
.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(36))"
```

Save the admin key in a password manager. Then:

```powershell
vercel --prod
```

Environment variables take effect at the next deployment. If the app shows an
error, `vercel logs` names the setting that is missing.

## 4. Check it

- `/app` shows the home page and `/privacy` shows your contact.
- `/api/settings` shows `"phone_check":true`, `"admin_login":true` and, if you set
  up email, `"email":true`. Email left out by mistake does not stop the app.
- Send a booking to your own phone: the SMS arrives and the code works.
- That booking's email arrives with the booking ID, and its link opens the live
  site. Look in spam too. Confirm it: a second email, the invoice, arrives.
- Sign in at `/admin` with the username and password. The booking says "number checked by code".
- Enter five wrong passwords from your phone and five more from the computer on
  the same Wi-Fi: the next try should be refused. This shows limits are counted
  per internet address, shared between copies of the app.

## 5. Vendors

The live database starts empty. Vendors can register on the **For Vendors** page,
and you approve them on the admin **Vendors** tab. You can also load them from this
computer:

```powershell
$env:MONGODB_URI = Read-Host "Atlas connection string"
$env:MONGODB_DB = "wedding_bundle"
.venv\Scripts\python import_vendors.py my_vendors.csv
.venv\Scripts\python import_vendors.py --check
```

Close that PowerShell window afterwards. **Do not run `db.py` against the live
database**: it adds the sample vendors.

`backup.py` works the same way, with the same two lines first. Nothing backs up the
live database automatically yet.

## 6. Android apps

```powershell
.venv\Scripts\python android\build_apk.py --server https://vihara-in.vercel.app --version 2
```

A phone that already has `localhost` saved keeps it: press and hold the app icon
and choose **Change server**.

## Trying the code step on this computer, without Twilio

Add `OTP_PROVIDER=console` to `.env` and restart. The code appears in the window
where the app is running, and no SMS is sent. Remove the line to switch it off.

## What has not been tested

Checked on the live site on 2026-12-05: pages and security headers, the source
files are not downloadable, admin sign-in, the connection to Atlas, and that
faking the visitor's address does not get past the limit on wrong passwords.

**Not yet tried on the live site:** a booking, an SMS code, a vendor registration
and sending an email. Section 4 covers them. On this computer, one booking was
confirmed with a real SMS from a Twilio trial account. An upgraded account and
other mobile networks have not been tried.
