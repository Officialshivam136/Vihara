"""WhatsApp messages to families, through Twilio.

A business may only start a WhatsApp chat with a message template that Meta has
approved. Make the two templates in Twilio's Content Template Builder (the README
gives their words), then set:

  WHATSAPP_PROVIDER        twilio, console (test mode on this computer) or off
  TWILIO_WHATSAPP_FROM     your WhatsApp sender, such as +919876543210
  TWILIO_TEMPLATE_PAYMENT  the payment reminder's Content SID, HX...
  TWILIO_TEMPLATE_WEDDING  the wedding reminder's Content SID, HX...

with TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN, as for the phone codes.
"""

import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

TEMPLATES = ("payment", "wedding")


class WhatsAppError(Exception):
    """The message was not accepted. Never quotes the phone number."""


def number_for(phone):
    """"+919876543210" for an Indian mobile number as typed, else None."""
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 10 and digits[0] in "6789":
        return "+91" + digits
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return "+" + digits
    return None


class TwilioWhatsApp:
    """https://www.twilio.com/docs/whatsapp/api: a template message from our sender."""

    URL = "https://api.twilio.com/2010-04-01/Accounts/{}/Messages.json"

    def __init__(self, account_sid, auth_token, sender, templates,
                 opener=urllib.request.urlopen):
        login = f"{account_sid}:{auth_token}".encode()
        self.authorization = "Basic " + base64.b64encode(login).decode()
        self.url = self.URL.format(account_sid)
        self.sender = sender
        self.templates = templates
        self.opener = opener

    def send(self, number, template, values):
        """`values` fill the template's {{1}}, {{2}} and so on, in order."""
        fields = {
            "From": f"whatsapp:{self.sender}",
            "To": f"whatsapp:{number}",
            "ContentSid": self.templates[template],
            "ContentVariables": json.dumps(
                {str(place): str(value) for place, value in enumerate(values, 1)},
                ensure_ascii=False),
        }
        request = urllib.request.Request(
            self.url, data=urllib.parse.urlencode(fields).encode(),
            headers={"Authorization": self.authorization})
        try:
            with self.opener(request, timeout=10) as response:
                json.load(response)
        except urllib.error.HTTPError as error:
            raise WhatsAppError(f"WhatsApp service answered {error.code}{_code(error)}") from None
        except (OSError, ValueError):
            raise WhatsAppError("WhatsApp service could not be reached") from None


def _code(error):
    try:
        return f" (Twilio error {int(json.load(error)['code'])})"
    except (OSError, ValueError, KeyError, TypeError):
        return ""


class ConsoleWhatsApp:
    """Test mode on this computer: the message is printed, not sent."""

    def __init__(self, show=print):
        self.show = show

    def send(self, number, template, values):
        shown = (f"TEST MODE: WhatsApp {template} reminder to the phone ending "
                 f"{number[-4:]}: {' | '.join(map(str, values))}")
        # An old Windows console cannot show every character, such as the rupee sign.
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        self.show(shown.encode(encoding, "replace").decode(encoding))


def from_env(online):
    """The WhatsApp sender the settings ask for, or None to send none."""
    provider = os.environ.get("WHATSAPP_PROVIDER", "").strip().lower()
    if provider in ("", "off"):
        return None
    if provider == "console":
        if online:
            raise ValueError("WHATSAPP_PROVIDER=console shows messages in the log: "
                             "it is only for testing on this computer")
        return ConsoleWhatsApp(show=lambda text: print(text, flush=True))
    if provider != "twilio":
        raise ValueError("WHATSAPP_PROVIDER must be twilio, console or off")
    names = ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_WHATSAPP_FROM",
             "TWILIO_TEMPLATE_PAYMENT", "TWILIO_TEMPLATE_WEDDING")
    values = [os.environ.get(name, "").strip() for name in names]
    missing = [name for name, value in zip(names, values) if not value]
    if missing:
        raise ValueError(f"WHATSAPP_PROVIDER=twilio also needs {', '.join(missing)}")
    sid, token, sender, payment, wedding = values
    sender = sender.removeprefix("whatsapp:")
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", sender):
        raise ValueError("TWILIO_WHATSAPP_FROM must be a number such as +919876543210")
    for name, value in (("TWILIO_TEMPLATE_PAYMENT", payment),
                        ("TWILIO_TEMPLATE_WEDDING", wedding)):
        if not re.fullmatch(r"HX[0-9a-fA-F]{32}", value):
            raise ValueError(f"{name} must be a Content SID: HX and 32 letters and digits")
    return TwilioWhatsApp(sid, token, sender, {"payment": payment, "wedding": wedding})
