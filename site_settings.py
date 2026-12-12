"""What the founder can change from the admin page: the theme and GST details.

Themes change the accent only; the white page and the text stay, so every
theme keeps the same contrast. The logo is recoloured to match.
"""

import re
from pathlib import Path

from config import ROOT

# Each theme gives its own deep colours, in this order.
VARIABLES = ("accent", "accent-deep", "accent-soft", "accent-bright", "accent-strong",
             "accent-night", "accent-dusk", "accent-scrim", "accent-mist")
# The same white page for every theme; only the accent changes. Each is (accent,
# text on it, tint, bright, strong, night, dusk, scrim, light text on night).
THEMES = {
    # Maroon on blush white: the colours of the founder's design screens (Stitch).
    "maroon": ("Maroon", ("#64122f", "#ffffff", "#fbeaec", "#7d1a3d", "#4a0d22",
                          "#2c0c17", "#4a1424", "#2c0c17", "#fbeaec")),
    "rani": ("Rani pink", ("#d6246e", "#ffffff", "#fde8f1", "#e63b84", "#b3195a",
                           "#2b0b20", "#4a1238", "#2b0b20", "#fde8f1")),
    "kesar": ("Kesar", ("#c2410c", "#ffffff", "#ffedd5", "#ea580c", "#9a3412",
                        "#2a1206", "#4a2010", "#2a1206", "#ffedd5")),
    "peacock": ("Peacock", ("#0f766e", "#ffffff", "#d5f5f0", "#14918a", "#0b5c55",
                            "#062421", "#0d3b36", "#062421", "#d5f5f0")),
    "neelam": ("Neelam", ("#3043c9", "#ffffff", "#e3e7fd", "#4558e0", "#2333a3",
                          "#0d1240", "#1b2366", "#0d1240", "#e3e7fd")),
    "jamun": ("Jamun", ("#7e22ce", "#ffffff", "#f1e4fd", "#9333ea", "#6419a6",
                        "#1f0a35", "#33145a", "#1f0a35", "#f1e4fd")),
}
DEFAULT_THEME = "maroon"
# Dark pages lighten the accent by a rule (dark_colours). A deep accent comes out
# too dull to read that way, so it names its own dark colours here.
DARK_OWN = {
    "maroon": {"accent": "#ffb1c2", "accent-deep": "#600e2c", "accent-soft": "#3d2229",
               "accent-bright": "#ffc4d1", "accent-strong": "#ffd9e0"},
}

# The wine shades drawn in the logo files, and what replaces each in a theme.
LOGOS = ("logo.svg", "logo-light.svg", "logo-mark.svg", "logo-mark-light.svg")
LOGO_SHADES = {"#4a0b20": "accent-night", "#5c1029": "accent-strong", "#6e1631": "accent",
               "#7d1a38": "accent", "#8e1f45": "accent-bright", "#a4304f": "accent-bright"}

# How the founder's GST details must look.
GSTIN = re.compile(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]")
TEXT_FIELDS = {"legal_name": 120, "address": 300, "gstin": 15, "sac": 8}
NEEDED_FOR_GST = ("legal_name", "address", "gstin")
GST_MODES = ("extra", "included")  # added on top of the price, or already in it
TAX_TYPES = ("cgst_sgst", "igst")  # same state as the business, or another
MAX_GST_RATE = 40


def get(db):
    saved = db.settings.find_one({"_id": "site"}) or {}
    theme = saved.get("theme")
    return {"theme": theme if theme in THEMES else DEFAULT_THEME,
            "invoice": saved.get("invoice", {}),
            "alerts_email": saved.get("alerts_email", "")}


def _channels(colour):
    """"#6e1631" as "110 22 49", for use inside rgb()."""
    return " ".join(str(int(colour[i:i + 2], 16)) for i in (1, 3, 5))


def colours(theme):
    """Every variable style.css defines, as this theme has it."""
    chosen = dict(zip(VARIABLES, THEMES[theme][1]))
    for name in ("accent-mist-foot", "accent-mist-soft"):
        chosen[name] = chosen["accent-mist"]
    chosen["accent-mist-warm"] = "#ffffff"
    chosen["shade"] = chosen["shade-mid"] = _channels(chosen["accent-strong"])
    for name in ("shade-deep", "shade-hero", "shade-warm", "shade-ink"):
        chosen[name] = _channels(chosen["accent-night"])
    return chosen


DARK_PAGE = "#140b12"  # the page colour of dark mode in style.css


def _mix(colour, other, share):
    """colour moved share of the way towards other."""
    pairs = zip((int(colour[i:i + 2], 16) for i in (1, 3, 5)), (int(other[i:i + 2], 16) for i in (1, 3, 5)))
    return "#" + "".join(f"{round(a + (b - a) * share):02x}" for a, b in pairs)


def dark_colours(theme):
    """The accent lightened for dark pages, so text in it stays readable."""
    accent, night = THEMES[theme][1][0], THEMES[theme][1][5]
    return {"accent": _mix(accent, "#ffffff", 0.34), "accent-deep": night,
            "accent-soft": _mix(accent, DARK_PAGE, 0.78), "accent-bright": _mix(accent, "#ffffff", 0.46),
            "accent-strong": _mix(accent, "#ffffff", 0.58), **DARK_OWN.get(theme, {})}


def theme_css(theme):
    """Overrides for the colours set in style.css. Nothing for the usual theme."""
    if theme == DEFAULT_THEME:
        return "/* the usual colours */\n"
    lines = [f"  --{name}: {value};" for name, value in colours(theme).items()]
    dark = [f"  --{name}: {value};" for name, value in dark_colours(theme).items()]
    return (":root {\n" + "\n".join(lines) + "\n}\n"
            + ':root[data-mode="dark"] {\n' + "\n".join(dark) + "\n}\n")


def logo_svg(name, theme):
    source = Path(ROOT, "static", "art", name).read_text(encoding="utf-8")
    chosen = colours(theme)
    for shade, variable in LOGO_SHADES.items():
        source = re.sub(shade, chosen[variable], source, flags=re.IGNORECASE)
    return source
