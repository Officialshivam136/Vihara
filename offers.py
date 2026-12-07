"""What a vendor offers: packages a family chooses between, such as a photographer's
"Silver: one day, 300 photos, one album" and "Gold: two days, two albums, a film".

Any service can have them. A vendor with packages is listed from the price of the
cheapest, and a family booking them picks one; its price becomes the vendor's
price in the booking, with any extras on top. The booking keeps the package as it
was then, so a later change by the vendor does not change what was agreed.
"""

import secrets

from flask import abort

from forms import optional_text

MAX_PACKAGES = 6
MAX_PACKAGE_NAME = 40
MAX_INCLUDES = 12  # lines of what a package includes
MAX_INCLUDE = 100


def build_packages(value, existing):
    """The vendor's whole list of packages. A package keeps its id when edited."""
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(entry, dict) for entry in value):
        abort(400, "packages must be a list, each with a name, a price and what it includes")
    if len(value) > MAX_PACKAGES:
        abort(400, f"packages can list at most {MAX_PACKAGES}")
    unused = {package["id"] for package in existing}
    packages, names = [], set()
    for entry in value:
        name = optional_text(entry, "name", MAX_PACKAGE_NAME)
        if not name:
            abort(400, "every package needs a name")
        if name.casefold() in names:
            abort(400, f"packages lists {name} twice")
        names.add(name.casefold())
        price = entry.get("price")
        if type(price) is not int or not 0 < price <= 10**9:
            abort(400, f"price of {name} must be a whole number of rupees above 0")
        includes = entry.get("includes") or []
        if not isinstance(includes, list) or len(includes) > MAX_INCLUDES:
            abort(400, f"what {name} includes must be a list of at most {MAX_INCLUDES} lines")
        lines = []
        for line in includes:
            text = optional_text({"line": line}, "line", MAX_INCLUDE)
            if text:
                lines.append(text)
        if not lines:
            abort(400, f"say what {name} includes, one thing to a line")
        known = entry.get("id")
        if isinstance(known, str) and known in unused:
            unused.discard(known)
        else:
            known = secrets.token_hex(4)
        packages.append({"id": known, "name": name, "price": price, "includes": lines})
    return sorted(packages, key=lambda p: p["price"])


def chosen_package(entry, vendor, kept=None):
    """The package asked for with this vendor, as the vendor lists it now, or the
    one a booking already has. None for a vendor without packages."""
    offered = {p["id"]: p for p in vendor.get("packages", [])}
    if kept:
        offered.setdefault(kept["id"], kept)
    wanted = entry.get("package_id") if isinstance(entry, dict) else None
    if not offered:
        if wanted:
            abort(400, f"{vendor['name']} has no packages")
        return None
    if wanted is None:
        if kept:
            return kept
        abort(400, f"package_id is required: choose one of {vendor['name']}'s packages")
    if not isinstance(wanted, str) or wanted not in offered:
        abort(400, f"{vendor['name']} no longer offers the package you chose")
    package = offered[wanted]
    return {key: package[key] for key in ("id", "name", "price", "includes")}


def package_json(package):
    return {"name": package["name"], "includes": package["includes"]}
