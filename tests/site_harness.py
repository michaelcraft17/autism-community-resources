"""Shared set-up for the site tests: serves the repo on a free localhost port and opens it in Chromium with
every outside service stubbed, so the tests need no API key, send nothing to anyone and don't depend on
today's data. The only real downloads are the React/Babel/markerclusterer files the page itself uses (unpkg).

SITE_ROOT=/path/to/another/copy runs the same tests on another version of the site.
"""
import functools
import http.server
import json
import os
import re
import threading
import unittest
from urllib.parse import parse_qs, unquote, urlparse

from playwright.sync_api import sync_playwright

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.environ.get("SITE_ROOT", REPO)
IRVINE = (33.684567, -117.826512)   # what the fake device reports and the fake geocoder answers


def cell(lat, lng):
    return (int(lat // 1) + 90) * 360 + (int(lng // 1) + 180) % 360


def row(name, lat=None, lng=None, **kw):
    r = {"name": name, "type": "therapy", "address": f"1 {name} St, Irvine, CA 92618", "phone": "(949) 555-0100",
         "website": "https://example.org/", "services": ["ABA / Behavioral Therapy"], "description": "Test listing.",
         "source": "npi-registry"}
    if lat is not None:
        r["coordinates"] = {"lat": lat, "lng": lng}
    r.update(kw)
    return r


def fixture():
    ca = [row(f"Near Clinic {i:02d}", IRVINE[0] + i * 0.001, IRVINE[1], npi_number=f"10000000{i:02d}") for i in range(1, 13)]
    ca += [
        row("Music Circle", 33.70, -117.83, type="social", cats=["recreation", "family"], services=["Music"], source="sibshops"),
        row("Far Swim School", 33.95, -117.83, type="education", services=["Swimming"], source="best-buddies"),   # ~18 mi
        row("Unmapped Family Center", placeless=True, address="PO Box 12, Irvine, CA 92618", type="advocacy",
            source="IRS Exempt Organizations Business Master File (NTEE)", description="Nonprofit. EIN 123456789"),
    ]
    nv = [row("Desert Robotics", 34.9, -117.2, type="education", services=["Robotics"], source="unknown-source-x")]   # ~92 mi
    with open(os.path.join(REPO, "data", "us", "national.json"), encoding="utf-8") as f:
        real = json.load(f)
    names = ("Prosper Health", "Cortica Telehealth", "Autism Speaks", "Hopebridge Telehealth", "National Autism Center - Pathways")
    national = [r for r in real if r.get("placeless") and r["name"].startswith(names)]
    world = [row("Inclusion Fiji", placeless=True, address="Fiji", type="advocacy",
                 source="Inclusion International full member listing (global intellectual-disability federation) - official umbrella-body member directory")]
    return {"us/CA.json": ca, "us/NV.json": nv, "us/national.json": national, "world/all.json": world}


def manifest(files):
    out = []
    for name, rows in files.items():
        cells = sorted({cell(r["coordinates"]["lat"], r["coordinates"]["lng"]) for r in rows if r.get("coordinates")})
        out.append({"file": name, "region": name.split("/")[0], "code": name.split("/")[1][:-5], "count": len(rows), "cells": cells})
    return {"total": 250293, "files": out}


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


PLACE = {"lat": str(IRVINE[0]), "lon": str(IRVINE[1]), "addresstype": "city", "display_name": "Irvine, Orange County, California, United States",
         "address": {"city": "Irvine", "county": "Orange County", "state": "California", "country": "United States"}}
HOUSE = dict(PLACE, addresstype="building", address=dict(PLACE["address"], road="Main Street", house_number="123"))


class SiteTest(unittest.TestCase):
    viewport = {"width": 1280, "height": 900}
    context_args = {}
    cdn = {}

    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=ROOT))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://localhost:{cls.server.server_port}/"
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.outside, self.errors, self.data_requests = [], [], []
        self.files = fixture()
        args = dict(viewport=self.viewport, geolocation={"latitude": IRVINE[0], "longitude": IRVINE[1]}, reduced_motion="reduce")
        args.update(self.context_args)
        self.ctx = self.browser.new_context(**args)
        self.ctx.route("**/*", self.handle)
        self.page = self.ctx.new_page()
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.set_default_timeout(8000)

    def tearDown(self):
        self.ctx.close()

    # Every request goes through here. Anything not answered below is refused, and logged in self.outside.
    def handle(self, route):
        url = route.request.url
        u = urlparse(url)
        if url.startswith(self.base):
            m = re.match(r"/data/(manifest\.json|(?:us|europe|world)/.+\.json)$", u.path)
            if not m:
                return route.continue_()
            self.data_requests.append(m.group(1))
            body = manifest(self.files) if m.group(1) == "manifest.json" else self.files.get(m.group(1))
            return route.fulfill(json=body) if body is not None else route.fulfill(status=404)
        if u.hostname == "unpkg.com":
            if url not in SiteTest.cdn:
                r = route.fetch()
                SiteTest.cdn[url] = r.body()
            return route.fulfill(body=SiteTest.cdn[url], content_type="text/javascript", headers={"access-control-allow-origin": "*"})
        self.outside.append(url)
        cors = {"access-control-allow-origin": "*"}
        if u.hostname == "nominatim.openstreetmap.org":
            q = parse_qs(u.query).get("q", [""])[0]
            if u.path == "/reverse":
                return route.fulfill(json=PLACE, headers=cors)
            if "nowhere" in q.lower():
                return route.fulfill(json=[], headers=cors)
            return route.fulfill(json=[HOUSE if q[:1].isdigit() and not q.isdigit() else PLACE], headers=cors)
        if u.hostname == "photon.komoot.io":
            q = parse_qs(u.query).get("q", [""])[0].lower()
            feats = [] if "nowhere" in q or q[:1].isdigit() else [
                {"geometry": {"coordinates": [IRVINE[1], IRVINE[0]]}, "properties": {"osm_type": "R", "osm_id": 1, "type": "city", "name": "Irvine", "state": "California", "country": "United States", "countrycode": "US"}},
                {"geometry": {"coordinates": [-117.8, 33.7]}, "properties": {"osm_type": "N", "osm_id": 2, "type": "house", "name": "Irvine Library", "city": "Irvine", "state": "California", "country": "United States", "countrycode": "US"}}]
            return route.fulfill(json={"features": feats}, headers=cors)
        return route.abort()

    # ── helpers ──
    def open(self, frag="", wait="h1"):
        self.page.goto(self.base + frag)
        self.page.wait_for_selector(wait, state="attached")
        return self.page

    def results(self, frag="#near=Irvine, California"):
        self.open(frag)
        self.page.wait_for_function("document.querySelector('h1') && / within | near /.test(document.querySelector('h1').textContent)")
        return self.page

    def title_link(self, name):
        return self.page.locator(".card-title-link", has_text=name)

    def h1(self):
        return self.page.locator("h1").first.inner_text()

    def hash(self):
        return unquote(urlparse(self.page.url).fragment.replace("+", " "))

    def focus(self):
        return self.page.evaluate("() => { const e = document.activeElement; return (e.getAttribute('aria-label') || e.textContent || e.tagName).trim().slice(0, 80) }")

    def geo_queries(self):
        return [u for u in self.outside if "nominatim" in u or "photon" in u]
