#!/usr/bin/env python3
"""
Listings that were taken off the site by choice. tools/merge_new_resources.py skips them, so a registry refresh or an
imported suggestion can't bring one back.

tools/left_off.json holds one key per listing: a hash of its name and postcode. Two reasons for a hash: a plain list
would be a searchable list of names, some of them families', and a name alone isn't enough, because unrelated groups
share names. A listing counts as left off when its name matches and the postcode is anywhere in its address, so another
register's spelling of the street makes no difference.

    python3 tools/left_off.py "Name of the group" 75010          # prints the key, and whether it is on the list
    python3 tools/left_off.py "Name of the group" 75010 --add    # also puts it on the list

Adding a key doesn't remove a listing that is already in data/; tests/test_left_off.py fails until it is taken out.
To let a listing back in, delete its key from the file.
"""
import hashlib
import json
import os
import re
import sys
import unicodedata

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "left_off.json")
UK_POSTCODE = re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b")
DIGITS = re.compile(r"(?<!\d)\d{5}(?!\d)")   # French, Spanish and US codes; "75010-1234" gives 75010
_keys = None


def plain(text):
    """Letters and digits only, no accents, lower case."""
    return "".join(c for c in unicodedata.normalize("NFKD", (text or "").casefold()) if c.isalnum())


def key(name, postcode):
    return hashlib.sha256(f"{plain(name)}|{plain(postcode)}".encode()).hexdigest()[:16]


def load(path=PATH):
    with open(path, encoding="utf-8") as f:
        return set(json.load(f))


def is_left_off(row, keys=None):
    global _keys
    if keys is None:
        if _keys is None:
            _keys = load()
        keys = _keys
    address = (row.get("address") or "").upper()
    return any(key(row.get("name"), code) in keys for code in DIGITS.findall(address) + UK_POSTCODE.findall(address))


def main():
    args = [a for a in sys.argv[1:] if a != "--add"]
    if len(args) != 2:
        sys.exit(__doc__)
    k, keys = key(*args), load()
    if not is_left_off({"name": args[0], "address": args[1]}, {k}):
        sys.exit(f"{args[1]!r} is not a 5-digit or UK postcode, so this listing could never be matched")
    print(k, "(on the list)" if k in keys else "(not on the list)")
    if "--add" in sys.argv and k not in keys:
        with open(PATH, "w", encoding="utf-8") as f:
            json.dump(sorted(keys | {k}), f, indent=0)
            f.write("\n")
        print(f"added; {len(keys) + 1} listings are left off")


if __name__ == "__main__":
    main()
