# Manual test script (build step 25)

Thirteen scenarios to run by hand. They use a separate database,
`wedding_bundle_manual` on the MongoDB at `localhost:27017`, so your normal data
is not touched. Variables set in the terminal take priority over `.env`. Allow
about 40 minutes. Run them in order: later ones use bookings from earlier ones.

## Setup

In a PowerShell terminal in the project folder:

```powershell
# the MongoDB on port 27017, not the app's own database
$env:MONGODB_URI = (.venv\Scripts\python -c "import config; print(config.test_uri())")
$env:WEDDINGBUNDLE_ENV_FILE = "none"   # no SMS codes or admin password from .env
$env:MONGODB_DB = "wedding_bundle_manual"
$env:BOOKINGS_PER_HOUR = "100"
$env:PENDING_PER_PHONE = "10"   # the same test phone is used repeatedly
$env:ADMIN_KEY = (.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(24))")
$env:ADMIN_KEY   # copy this: you sign in to the admin page with it
.venv\Scripts\python db.py
.venv\Scripts\python app.py
```

- Customer page: http://127.0.0.1:5000
- Admin page: http://127.0.0.1:5000/admin

Some scenarios also send requests the pages will not let you make. For those,
open a **second** terminal and paste this once:

```powershell
$base = "http://127.0.0.1:5000/api"
function Get-Id($name) {
  ((Invoke-RestMethod "$base/vendors").vendors | Where-Object name -eq $name).id
}
function Send-Booking($changes) {
  $body = @{
    customer_name = "Test Family"; customer_phone = "0000000000"; city = "Delhi"
    event_date = (Get-Date).AddDays(200).ToString("yyyy-MM-dd")
    items = @(@{ vendor_id = (Get-Id "Sample Photographer B") })
    consent = $true
  }
  foreach ($key in $changes.Keys) { $body[$key] = $changes[$key] }
  try {
    Invoke-RestMethod "$base/bookings" -Method Post -ContentType "application/json" `
      -Body ($body | ConvertTo-Json -Depth 3)
  } catch { $_.ErrorDetails.Message }
}
```

To see vendors: on the home page choose **Delhi** as the city (unless a step
names another) and the date in the search bar, then press **Explore Services**. **Add to plan** on a vendor is what "tick" means below.
**Continue** is in the bar at the bottom (on a very wide screen, **Continue to
Book** in the plan on the right).

Dates below: **Date A** is about 2 months from today, **Date B** about 3 months,
**Date C** about 4 months.

## 1. Happy path

1. On the customer page choose **Delhi** and **Date A**, and type `250` as the guest
   count.
2. Tick Sample Photographer A, Sample Caterer A and Sample Decorator A.
3. Check the total is **₹4,30,000**, then press Continue.
4. Enter a name and the phone number `0000000000`, tick the privacy box, then
   send. (Tick it before every send from now on.)

Expected: "Request received", a booking ID and status **pending**.

5. On the admin page, sign in and open **Bookings**. Check the booking is listed,
   then press Confirm.

Expected: the booking shows 250 guests and status **confirmed**; on **Reports**, commission for that month is
**₹43,000**.

## 2. Conflict

1. Open the customer page in **two** tabs. In both, choose **Date B**, tick
   Sample Photographer C and press Continue.
2. Fill in both forms. Send the first tab, then the second.

Expected: the first succeeds. The second shows "Sample Photographer C is not
available on …" under that vendor.

3. In the second tab, press "Change vendors".

Expected: a notice says Sample Photographer C was removed.

## 3. Cancellation

1. On the admin page, cancel the booking from scenario 1 and accept the question.
2. On the customer page, reload and choose **Date A** again.

Expected: Sample Photographer A is listed again. The commission table on
**Reports** no longer includes the ₹43,000.

## 4. Honeymoon add-on

1. On the customer page choose **Date C** and tick Sample Photographer A.
2. In the Honeymoon section at the bottom of the list, set the travel date to 5
   days after Date C.
3. Tick Sample Honeymoon Partner A.

Expected: total **₹1,35,000**.

4. Send the request. Then choose **Date C** again and set the travel date to
   Date C.

Expected: Sample Photographer A is gone, but Sample Honeymoon Partner A is
listed.

5. Set the travel date to 5 days after Date C.

Expected: Sample Honeymoon Partner A is gone.

## 5. Invalid input

1. Make a bundle, press Continue, enter the phone number `12345` and send.

Expected: an error under the phone number. No booking appears in admin.

2. On the admin Vendors tab, try to add a vendor with rating `9`.

Expected: "Rating must be a number from 0 to 5". The vendor is not added.

## 6. Wrong city

1. On the admin Vendors tab, add: name `Sample Noida Caterer`, category
   Caterer, city **Noida** (leave "Other cities they serve" empty), price
   `100000`, rating `4`.
2. Reload the customer page, choose city Delhi and any date.

Expected: the Noida caterer is not listed.

3. In the second terminal:

```powershell
Send-Booking @{ items = @(@{ vendor_id = (Get-Id "Sample Noida Caterer") }) }
```

Expected: `Sample Noida Caterer does not operate in Delhi`.

## 7. Past date

1. On the customer page, type yesterday's date as the wedding date.

Expected: "Choose today or a later date." and no vendors.

2. In the second terminal:

```powershell
Send-Booking @{ event_date = "2020-01-01" }
```

Expected: `event_date cannot be in the past`.

## 8. Missing phone

1. Make a bundle, press Continue, enter a name, leave the phone empty and send.

Expected: "Phone number is required" under the phone number.

2. In the second terminal:

```powershell
Send-Booking @{ customer_phone = "" }
```

Expected: `customer_phone is required`.

## 9. Duplicate category

1. On the customer page, tick one photographer.

Expected: the other photographers cannot be ticked, with a line saying why.

2. In the second terminal:

```powershell
Send-Booking @{ items = @(@{ vendor_id = (Get-Id "Sample Photographer A") },
                          @{ vendor_id = (Get-Id "Sample Photographer B") }) }
```

Expected: `a bundle can only have one photographer`.

## 10. Admin without the key

1. Open the admin page in a private window.

Expected: only the sign-in form, with no booking details.

2. Enter `wrong-key-wrong-key`.

Expected: "That key was not accepted."

3. In the second terminal:

```powershell
try { Invoke-RestMethod "$base/admin/bookings" } catch { $_.ErrorDetails.Message }
```

Expected: `admin key is missing or wrong`.

## 11. A vendor registers

1. On the customer page press **For Vendors**. Enter business name
   `Sample Meerut Studio`, service Photography, starting price `52000`, city
   **Meerut**, press **Tick all main cities**, enter your name and the number
   `0000000001`, tick the agreement and send.

Expected: a thank-you message saying you will be called.

2. Go to the home page, choose **Meerut** and any date, and look at Photography.

Expected: `Sample Meerut Studio` is **not** listed yet.

3. On the admin Vendors tab, find it under "Waiting for your approval". Leave the
   rating empty and press **Approve and list**.
4. Reload the customer page, choose **Meerut** and a date again.

Expected: `Sample Meerut Studio` is listed, marked "New on Vihara", with no phone
number shown anywhere.

## 12. A wedding package

1. On the home page, under "Curated Wedding Packages", open **Classic Wedding**.
2. Choose **Delhi** and **Date C**.

Expected: seven services, each with a vendor and a price, and a total of no more
than ₹8,00,000.

3. Press **Use this package**.

Expected: Build Your Bundle shows those seven vendors, and each can be changed.

## 13. The booking ID and invoice by email

Test mode: emails are printed in the server window and nothing is sent.

1. Stop the server with Ctrl+C, then in the same terminal:

```powershell
$env:EMAIL_PROVIDER = "console"
.venv\Scripts\python app.py
```

2. Reload the customer page and build a bundle with **Delhi**, **Date C** and a
   vendor that is free. Leave **Email** empty and send.

Expected: a message asks for your email, and nothing is saved.

3. Enter `family@example.com`, tick the box and send.

Expected: "Request received", with a line saying the ID and invoice were emailed
there. The server window shows the email, with the same booking ID and "Pro forma
invoice".

4. On the admin page, confirm that booking.

Expected: the card shows the address and "Invoice emailed", and the server window
shows a second email headed "Invoice".

Sending a real email is a separate check: run `set_email.py`, restart, and book
with your own address.

## Clean up

Stop the server with Ctrl+C, then:

```powershell
.venv\Scripts\python -c "import db; db.get_database(name='wedding_bundle_manual').client.drop_database('wedding_bundle_manual')"
Remove-Item Env:\MONGODB_URI, Env:\MONGODB_DB, Env:\ADMIN_KEY, Env:\BOOKINGS_PER_HOUR, Env:\PENDING_PER_PHONE, Env:\EMAIL_PROVIDER
```

## Results

| # | Scenario | Pass / fail | Notes |
|---|---|---|---|
| 1 | Happy path | | |
| 2 | Conflict | | |
| 3 | Cancellation | | |
| 4 | Honeymoon add-on | | |
| 5 | Invalid input | | |
| 6 | Wrong city | | |
| 7 | Past date | | |
| 8 | Missing phone | | |
| 9 | Duplicate category | | |
| 10 | Admin without the key | | |
| 11 | A vendor registers | | |
| 12 | A wedding package | | |
| 13 | Booking ID and invoice by email | | |

Tested by: ____________  Date: ____________
