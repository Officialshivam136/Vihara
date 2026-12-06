"""Where Vihara operates: Delhi, the National Capital Region and Bijnor."""

# Offered first: where most families and vendors are.
MAIN_CITIES = ("Delhi", "Gurugram", "Noida", "Greater Noida", "Ghaziabad", "Faridabad")
# The rest of the region.
OTHER_CITIES = (
    "Alwar", "Baghpat", "Bahadurgarh", "Bharatpur", "Bhiwadi", "Bhiwani", "Bulandshahr",
    "Charkhi Dadri", "Hapur", "Jhajjar", "Jind", "Karnal", "Mahendragarh", "Manesar",
    "Meerut", "Muzaffarnagar", "Narnaul", "Nuh", "Palwal", "Panipat", "Rewari", "Rohtak",
    "Shamli", "Sohna", "Sonipat",
)
# Served too, though outside the NCR, so listed under their own heading.
BEYOND_CITIES = ("Bijnor",)
CITIES = MAIN_CITIES + OTHER_CITIES + BEYOND_CITIES

# Other names people type for the same place.
_ALIASES = {"new delhi": "Delhi", "gurgaon": "Gurugram", "sonepat": "Sonipat",
            "mewat": "Nuh", "bijnaur": "Bijnor"}
_BY_NAME = {**{city.casefold(): city for city in CITIES}, **_ALIASES}


def city_named(name, added=()):
    """The city as we spell it, or None if we do not serve it.

    `added` are the cities the founder put on the list from the admin page.
    """
    if not isinstance(name, str):
        return None
    wanted = " ".join(name.split()).casefold()
    return _BY_NAME.get(wanted) or next((c for c in added if c.casefold() == wanted), None)
