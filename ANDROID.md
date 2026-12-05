# The Android apps

There are two apps, each with its own icon:

| App | APK file | Opens | For |
|---|---|---|---|
| Vihara (gold rings on maroon) | `android/dist/vihara.apk` | `/app` | families |
| Vihara Admin (white rings on dark) | `android/dist/vihara-admin.apk` | `/admin` | you |

**The APK is only the screen.** Vendors and bookings stay on your server, so the
app needs a connection to it: a USB cable to this computer for now, or an
`https://` address once the app is online. Without a connection it cannot show
vendors or take a booking. Bookings and customer details are never stored on the
phone.

Android 7.0 or newer. Not in the Play Store.

## Install on your phone

1. Copy the APK files to the phone (USB cable, or any way you move files).
2. Open each file on the phone. Android asks you to allow installing from that
   source (for example "Files"). Allow it, install, then turn it off again.
3. Play Protect may warn that it does not know the developer. That is expected
   for an app you built yourself.

Send the admin APK to nobody. It holds no key, but families have no use for it.

## Use it now, with a USB cable

Nothing is put on the internet. The apps work only while the cable is connected
and the server is running on this computer.

**This uses your real database.** Cancel your test bookings afterwards, then press
**Erase family details** on them.

1. On the phone: Settings, About phone, tap **Build number** seven times. Then in
   Settings, Developer options, turn on **USB debugging**.
2. Connect the cable and accept the question on the phone.
3. On the computer, in PowerShell in the project folder:

   ```powershell
   .venv\Scripts\python mongo_local.py start
   .venv\Scripts\python app.py
   ```

4. In a second PowerShell window:

   ```powershell
   $adb = "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe"
   & $adb devices                      # your phone should be listed
   & $adb reverse tcp:5000 tcp:5000    # lets the phone reach this computer
   ```

5. Open the app. For the server address type `localhost:5000`, then **Connect**.
   In Vihara Admin, sign in with the `ADMIN_KEY` from `.env`.
6. When you finish: `& $adb reverse --remove tcp:5000`, and turn USB debugging
   off again.

Run the `reverse` command again each time you reconnect the cable.

## Use it with the app online

Put the app online first: see "Going online" in the [README](README.md). Then
press and hold the app icon, choose **Change server**, and type
`https://your-domain`. Plain `http://` is refused for any address except
`localhost`.

Before giving the app to families, build the address in so they never see that
screen:

```powershell
.venv\Scripts\python android\build_apk.py --server https://your-domain --version 2
```

A phone that already has an address saved keeps it.

## Updating, and the signing key

Changes to the pages or the server reach the apps by themselves. You only rebuild
the APKs to change the app itself (name, icon, built-in address). Raise
`--version` each time.

```powershell
.venv\Scripts\python android\build_apk.py --version 2
```

The first build made a signing key in
`%LOCALAPPDATA%\WeddingBundle\android-signing`. **Copy that whole folder somewhere
safe and keep it private.** An update must be signed with the same key. Without it,
people have to uninstall and install again.

Building needs the Android SDK (build-tools 34, platform 34) and a Java JDK. Both
are on this computer; Android Studio is not needed.

## Admin on a phone

- You sign in again each time the app has been closed.
- Use only a phone with a screen lock that only you use. If the phone is lost,
  change `ADMIN_KEY` in `.env` and restart.
- Tap a family's phone number to open the dialer.

## Without an APK

The same pages can also be installed from Chrome. Open `/app` or `/admin` and tap
**Install app** (or Chrome's menu, **Add to Home screen**). Online this needs
`https://`; over the USB cable use `http://localhost:5000/app`. Use the APK or
this, not both, or you get two icons.

## What was tested

On an Android 13 emulator, over the same `adb reverse` method:

- both APKs install, take an address, and remember it;
- a plain `http://` address is refused, and an unreachable one is explained;
- a family sent a booking; admin signed in, confirmed it and saw the
  "are you sure?" box before cancelling;
- the back button, the privacy notice (opens in the browser) and the phone number
  (opens the dialer);
- **Change server** from the app icon, and installing a newer version over an
  older one.

**Not tested:** a physical phone, a real `https://` address, or Android versions
other than 13. iPhones cannot install an APK.
