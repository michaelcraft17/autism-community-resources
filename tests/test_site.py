"""Browser tests for index.html: service areas, sources and dates, empty results, keyboard and
screen-reader behaviour, and location privacy. They need Playwright for Python with Chromium.

  python3 -m unittest tests.test_site                       # everything
  python3 -m unittest tests.test_site.LocationPrivacy       # one group; groups can run at the same time

An automated check is not a user test. See USER-TESTING-PLAN.md for the plan with autistic participants.
"""
import glob
import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from site_harness import IRVINE, REPO, SiteTest, row  # noqa: E402

AXE = os.environ.get("AXE_PATH") or next(iter(glob.glob(os.path.expanduser("~/.npm/_npx/*/node_modules/axe-core/axe.min.js"))), "")


class ServiceArea(SiteTest):
    def wide(self):
        self.results("#near=Irvine, California&mi=2&q=")
        self.page.get_by_role("button", name="Page 2").click()
        self.page.wait_for_selector("#wide-heading")

    def card(self, name):
        return self.page.locator("[data-rid]", has=self.page.locator(".card-title-link", has_text=name)).first.inner_text()

    def test_no_blanket_nationwide_claim(self):
        self.wide()
        text = self.page.locator("main").inner_text()
        self.assertNotRegex(text, r"(?i)reach from anywhere|available nationwide")
        self.assertIn("National, multi-state and online services", text)

    def test_limited_provider_shows_its_real_area(self):
        self.wide()
        card = self.card("Prosper Health")
        self.assertIn("31 US states", card)
        self.assertNotIn("Nationwide", card)
        self.title_link("Prosper Health").click()
        facts = self.page.locator(".facts").inner_text()
        self.assertIn("California", facts)
        self.assertIn("Dec 22, 2026", facts)
        self.assertEqual(self.page.locator(".facts dd a").first.get_attribute("href"), "https://www.prosperhealth.io/")

    def test_unconfirmed_area_says_so(self):
        self.wide()
        self.assertIn("states not listed", self.card("Cortica Telehealth"))
        self.assertIn("Listed as US-wide", self.card("Autism Speaks"))
        self.title_link("Autism Speaks").first.click()
        self.assertIn("We have not confirmed the area it serves", self.page.locator(".facts").inner_text())

    def test_unmapped_listing_is_not_called_national(self):
        self.wide()
        section = self.page.locator("section", has=self.page.locator("#unmapped-heading")).inner_text()
        self.assertIn("Unmapped Family Center", section)
        self.assertIn("Inclusion Fiji", section)
        self.assertIn("PO Box 12", section)
        self.assertNotRegex(section, r"(?i)nationwide|virtual|online")

    def test_area_is_honest_when_listing_info_is_missing(self):
        self.ctx.route("**/data/listing_info.json", lambda r: r.fulfill(status=404))
        self.wide()
        self.assertIn("19 US states", self.card("Prosper Health"))
        self.assertIn("Check date not recorded", self.card("Prosper Health"))


class NoHelplines(SiteTest):
    def test_section_and_links_are_gone_but_the_emergency_note_stays(self):
        self.open("#helplines")   # an old link just opens the home page
        self.assertNotRegex(self.page.locator("body").inner_text(), r"(?i)helpline")
        self.assertIn("call 911, or 988", self.page.locator(".urgent-note").first.inner_text())
        self.page.goto("about:blank")
        self.results()
        self.assertNotRegex(self.page.locator("body").inner_text(), r"(?i)helpline")
        self.assertIn("call 911, or 988", self.page.locator(".urgent-note").first.inner_text())
        self.assertEqual(self.errors, [])


class SourcesAndDates(SiteTest):
    def test_landing_page_does_not_claim_listings_were_verified(self):
        self.open()
        copy = self.page.locator("body").inner_text() + " ".join(self.page.eval_on_selector_all("meta[content]", "els => els.map(e => e.content)"))
        copy += self.page.locator("script[type='application/ld+json']").first.text_content()
        copy = copy.replace("Always verify information directly with service providers.", "")
        self.assertNotRegex(copy, r"(?i)verif|trusted|reviewed")
        self.assertIn("We have not checked every listing one by one", copy)

    def facts(self, name, frag="#near=Irvine, California&mi=25"):
        self.results(frag + "&q=" + name)
        self.title_link(name).click()
        self.page.wait_for_selector(".facts dt:has-text('Last checked')")
        return self.page.locator(".facts")

    def test_record_link_and_copied_date(self):
        f = self.facts("Near Clinic 01")
        self.assertEqual(f.get_by_role("link", name="NPI 1000000001").get_attribute("href"), "https://npiregistry.cms.hhs.gov/provider-view/1000000001")
        self.assertIn("We copied listings from this source between Jul 29, 2026 and Sep 23, 2026. We have no record of a check since then.", f.inner_text())

    def test_register_date_is_the_refresh_date(self):
        with open(os.path.join(REPO, "data", "listing_info.json"), encoding="utf-8") as fh:
            day = json.load(fh)["refreshed"]["ccew"]
        self.files["us/CA.json"].append(row("Charity Test", 33.69, -117.82, source="England & Wales Charity Commission register (Disability classification)", external_id="ccew:1097042:0"))
        f = self.facts("Charity Test")
        months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
        self.assertIn(f"{months[int(day[5:7]) - 1]} {int(day[8:])}, {day[:4]}", f.inner_text())
        self.assertIn("We did not contact the provider", f.inner_text())
        self.assertTrue(f.get_by_role("link", name="Charity 1097042").get_attribute("href").endswith("/charity-details/?regid=1097042&subid=0"))

    def test_month_only_date_is_shown_as_a_month(self):
        self.files["us/CA.json"].append(row("Month Test", 33.69, -117.82, source="Empowered Kids Ontario member directory, verified 2026-09"))
        self.assertIn("Sep 2026", self.facts("Month Test").inner_text())

    def test_unknown_date_and_source_are_marked(self):
        self.files["us/CA.json"].append(row("Unknown Test", 33.69, -117.82, source=""))
        t = self.facts("Unknown Test").inner_text()
        self.assertEqual(t.count("Not recorded"), 2)
        self.assertIn("We have no record of when this listing was last checked", t)
        self.assertIn("Not stated", t)

    def test_source_without_a_confirmed_page_has_no_link(self):
        self.files["us/CA.json"].append(row("Plain Test", 33.69, -117.82, source="Poland RSPO (Rejestr Szkol i Placowek Oswiatowych) - official education institution register"))
        f = self.facts("Plain Test")
        self.assertIn("Poland RSPO", f.inner_text())
        self.assertEqual(f.locator("a").count(), 0)

    def test_call_button_needs_a_number(self):
        for i, phone in enumerate(("Contact via website", "0 0", "- -", "988", "(800) 328-8476")):
            self.files["us/CA.json"].append(row(f"Phone Test {i}", 33.69, -117.82, phone=phone))
        self.results("#near=Irvine, California&q=Phone Test")
        self.assertEqual(sorted(a.get_attribute("aria-label") for a in self.page.locator("main a[href^='tel:']").all()), ["Call Phone Test 3", "Call Phone Test 4"])

    def test_all_source_links_are_https_and_open_in_a_new_tab(self):
        self.results("#near=Irvine, California&mi=25")
        links = self.page.eval_on_selector_all("main a[target=_blank]", "els => els.map(a => [a.href, a.rel, a.textContent + (a.getAttribute('aria-label') || '')])")
        self.assertGreater(len(links), 5)
        for href, rel, name in links:
            self.assertTrue(href.startswith("https://"), href)
            self.assertIn("noopener", rel)
            self.assertIn("new tab", name)


class EmptyResults(SiteTest):
    def buttons(self):
        return [b.inner_text() for b in self.page.locator(".no-results button").all()]

    def test_widen_goes_straight_to_the_nearest_match(self):
        self.results("#near=Irvine, California&q=swimming")
        self.assertEqual(self.h1(), "0 resources for “swimming” within 10 mi of Irvine, California")
        self.page.get_by_role("button", name="Search within 25 miles").click()
        self.page.wait_for_selector("text=Far Swim School")
        self.assertIn("1 resource for “swimming” within 25 mi", self.h1())
        self.assertIn("1 resource for “swimming” within 25 mi", self.focus())   # focus is not lost with the button

    def test_one_tap_widens_through_regions_not_loaded_yet(self):
        self.results("#near=Irvine, California&q=robotics")
        self.assertNotIn("us/NV.json", self.data_requests)
        self.page.get_by_role("button", name="Search a wider area").click()
        self.page.wait_for_selector("text=Desert Robotics")
        self.assertIn("within 100 mi", self.h1())

    def test_clear_filters_and_clear_word(self):
        self.results("#near=Irvine, California&q=music&type=medical")
        self.assertIn("Clear filters (1 result)", self.buttons())
        self.page.get_by_role("button", name="Clear filters (1 result)").click()
        self.page.wait_for_selector("text=Music Circle")
        self.assertEqual(self.hash(), "near=Irvine, California&q=music")
        self.results("#near=Irvine, California&q=zzzz&type=social")
        self.page.get_by_role("button", name="Clear “zzzz” (1 result)").click()
        self.page.wait_for_selector("text=Music Circle")
        self.assertIn("type=recreation", self.hash())

    def test_every_button_offered_gives_results(self):
        for frag in ("&q=music&type=medical", "&q=zzzz&type=social", "&q=zzzz&type=medical", "&q=swimming&type=education", "&type=medical"):
            self.results("#near=Irvine, California" + frag)
            for i, label in enumerate(self.buttons()):
                if label.startswith("Search"):
                    continue
                self.results("#near=Irvine, California" + frag)
                self.page.locator(".no-results button").nth(i).click()
                self.page.wait_for_selector(".no-results", state="detached")
                self.assertNotRegex(self.h1(), r"^0 ", f"{frag}: {label}")

    def test_gives_up_calmly_when_nothing_matches_anywhere_near(self):
        self.results("#near=Irvine, California&q=zzzz&type=medical")
        self.page.get_by_role("button", name="Search a wider area").click()
        self.page.wait_for_function("document.querySelector('h1') && document.querySelector('h1').textContent.includes('100 mi')")
        self.page.wait_for_selector("text=Search any distance (large download)")
        self.assertIn("Clear search word and filters (15 results)", self.buttons())

    def test_active_search_is_visible_and_removable(self):
        self.results("#near=Irvine, California&q=music&type=social&mi=25")
        self.assertEqual(self.h1(), "1 recreation resource for “music” within 25 mi of Irvine, California")
        chips = self.page.get_by_role("group", name="Active filters")
        self.assertEqual([c.inner_text() for c in chips.locator(".afchip").all()], ["“music”", "Recreation", "Within 25 mi"])
        chips.get_by_role("button", name="Remove filter: search word music").click()
        self.assertEqual(self.hash(), "near=Irvine, California&type=recreation&mi=25")
        chips.get_by_role("button", name="Clear all filters").click()
        self.assertEqual(self.hash(), "near=Irvine, California&mi=25")   # clearing never narrows the distance


class EightCategories(SiteTest):
    NAMES = ["Health", "Therapy", "School", "Recreation", "Family support", "Home & living", "Jobs", "Rights"]

    def test_home_page_button_is_a_real_filter(self):
        self.open()
        group = self.page.get_by_role("group", name="Browse by category")
        self.assertEqual([b.inner_text().strip() for b in group.get_by_role("button").all()], self.NAMES)
        group.get_by_role("button", name="Therapy").click()
        self.assertEqual(self.page.locator(".cat-hint").inner_text(), "Therapy & early intervention")
        self.page.get_by_label("City or ZIP code").fill("Irvine, California")
        self.page.keyboard.press("Escape")
        self.page.get_by_role("button", name="Search", exact=True).click()
        self.page.wait_for_selector("[data-results-heading]")
        self.assertEqual(self.hash(), "near=Irvine, California&type=therapy")
        self.assertRegex(self.h1(), r"^12 therapy")

    def test_second_category_also_finds_a_listing(self):
        for cat in ("recreation", "family"):
            self.results("#near=Irvine, California&type=" + cat)
            self.assertRegex(self.h1(), "^1 ")
            self.page.wait_for_selector("text=Music Circle")

    def test_filter_row_has_the_eight(self):
        self.results("#near=Irvine, California")
        self.assertEqual([t.strip() for t in self.page.locator(".fbar-cats .catchip").all_inner_texts()], ["All"] + self.NAMES)

    def test_full_names_stay_as_descriptions_and_in_search(self):
        self.results("#near=Irvine, California&type=recreation")
        button = self.page.locator(".fbar-cats .catchip", has_text="Recreation")
        self.assertEqual(button.get_attribute("title"), "Recreation & friendship")
        self.assertIn("Recreation & friendship", self.page.locator("main").inner_text())
        for words in ("friendship", "peer support", "family support"):   # in no listing's own text, only in the category names
            self.results("#near=Irvine, California&q=" + words)
            self.assertRegex(self.h1(), "^1 ")
            self.page.wait_for_selector("text=Music Circle")
        self.title_link("Music Circle").click()
        self.assertIn("Family & peer support", self.page.locator(".detail-panel").inner_text())


class KeyboardAndScreenReader(SiteTest):
    def test_skip_link(self):
        self.results()
        self.page.keyboard.press("Tab")
        self.assertEqual(self.focus(), "Skip to main content")
        before = self.hash()
        self.page.keyboard.press("Enter")
        self.assertEqual(self.page.evaluate("document.activeElement.id"), "main")
        self.assertEqual(self.hash(), before)

    def test_header_locate_button_works(self):
        self.ctx.grant_permissions(["geolocation"])
        self.results()
        self.page.get_by_role("button", name="Use my current location").click()
        self.page.wait_for_timeout(600)
        self.assertEqual(self.errors, [])
        self.assertIn("resources within 10 mi", self.h1())

    def test_accessibility_menu_keeps_focus_on_the_changed_setting(self):
        self.results()
        self.page.get_by_role("button", name="Accessibility settings").click()
        tile = self.page.get_by_role("button", name=re.compile("^Bigger Text"))
        tile.focus()
        self.page.keyboard.press("Enter")
        self.page.wait_for_timeout(150)
        self.assertIn("Bigger Text", self.focus())
        self.page.keyboard.press("Escape")
        self.assertEqual(self.focus(), "Accessibility settings")

    def test_place_suggestions_are_announced_as_a_list(self):
        self.open()
        box = self.page.get_by_role("combobox", name="City or ZIP code")
        box.click()
        box.type("irv")
        self.page.wait_for_selector("#place-list [role=option]:nth-child(3)")
        self.assertEqual(box.get_attribute("aria-expanded"), "true")
        box.press("ArrowDown")
        box.press("ArrowDown")
        active = self.page.locator("#" + box.get_attribute("aria-activedescendant"))
        self.assertIn("Irvine", active.inner_text())
        self.assertEqual(active.get_attribute("aria-selected"), "true")
        box.press("Enter")
        self.page.wait_for_selector("[data-results-heading]")
        self.assertIn("Irvine, California", self.h1())

    def test_keyword_suggestions(self):
        self.open()
        box = self.page.get_by_role("combobox", name="What are you looking for?")
        box.focus()
        box.press("ArrowDown")
        self.assertEqual(self.page.locator("#" + box.get_attribute("aria-activedescendant")).get_attribute("role"), "option")

    def test_distance_choices_with_arrow_keys(self):
        self.results()
        chip = self.page.locator("[data-filter-chip] > button").first
        chip.focus()
        self.page.keyboard.press("Enter")
        self.page.locator(".fpop input:checked").focus()
        self.page.keyboard.press("ArrowUp")
        self.page.wait_for_timeout(200)
        self.assertEqual(self.page.locator(".fpop").count(), 1)   # still open after a choice by keyboard
        self.assertIn("mi=25", self.hash())
        self.page.keyboard.press("Escape")
        self.assertEqual(self.page.locator(".fpop").count(), 0)
        self.assertIn("Driving", self.focus())

    def test_distance_choice_by_mouse_closes_the_popup(self):
        self.results()
        self.page.locator("[data-filter-chip] > button").first.click()
        self.page.get_by_text("Region (50 mi.)").click()
        self.assertEqual(self.page.locator(".fpop").count(), 0)
        self.assertIn("mi=50", self.hash())

    def test_saved_panel_returns_focus(self):
        self.results()
        self.page.get_by_role("button", name=re.compile("^Saved resources")).click()
        self.page.keyboard.press("Escape")
        self.page.wait_for_timeout(100)
        self.assertIn("Saved resources", self.focus())

    def test_paging_moves_focus_to_the_heading(self):
        self.results()
        nav = self.page.get_by_role("navigation", name="Pages of results")
        self.assertEqual(nav.locator("[aria-current=page]").inner_text(), "1")
        nav.get_by_role("button", name="Next page").click()
        self.assertIn("resources within 10 mi", self.focus())

    def test_suggest_form_errors_are_tied_to_their_fields(self):
        self.open()
        self.page.get_by_role("button", name="More actions").click()
        self.page.get_by_role("button", name="Suggest a resource").click()
        self.page.get_by_role("button", name=re.compile("Continue on GitHub")).click()
        name = self.page.locator("#sg-name")
        self.assertEqual(self.page.evaluate("document.activeElement.id"), "sg-name")
        self.assertEqual(self.page.locator("#" + name.get_attribute("aria-describedby")).inner_text(), "Name is required.")
        self.page.keyboard.press("Escape")
        self.page.wait_for_timeout(100)
        self.assertEqual(self.focus(), "More actions")

    def test_text_fields_show_where_focus_is(self):
        self.results()
        for sel in (".hdr-search-field input >> nth=0", ".hdr-search-field input >> nth=1"):
            self.page.locator(sel).focus()
            shadow = self.page.locator(sel).evaluate("e => getComputedStyle(e.closest('.hdr-search-field')).boxShadow")
            self.assertNotEqual(shadow, "none")

    def test_titles(self):
        self.open()
        home = self.page.title()
        self.results()
        self.assertIn("Search results", self.page.title())
        self.title_link("Near Clinic 01").click()
        self.page.wait_for_function("document.title.startsWith('Near Clinic 01')")
        self.page.keyboard.press("Escape")
        self.page.get_by_role("button", name=re.compile("ACCESSIBILITY")).click()
        self.page.wait_for_function("t => document.title === t", arg=home)

    def test_loading_picture_does_not_loop(self):
        with open(os.path.join(REPO, "index.html"), encoding="utf-8") as f:
            rules = re.findall(r"animation:city\w+[^;]*;", f.read())
        self.assertEqual(len(rules), 6)
        self.assertFalse([r for r in rules if "infinite" in r])


class LocationPrivacy(SiteTest):
    def assertNoExactPlace(self, text):
        self.assertNotRegex(text, r"33\.\d{2}|117\.\d{2}|(?i:main st)")

    def search(self, text):
        self.open()
        box = self.page.get_by_label("City or ZIP code")
        box.fill(text)
        box.press("Escape")
        box.press("Enter")
        self.page.wait_for_selector("[data-results-heading]")

    def test_city_search_keeps_coordinates_out_of_the_link(self):
        self.search("Irvine, CA")
        self.assertEqual(self.hash(), "near=Irvine, CA")

    def test_street_address_becomes_its_town(self):
        self.search("123 Main St, Irvine, CA")
        self.assertIn("123 Main St", self.h1())   # still shown to the person who typed it
        self.assertEqual(self.hash(), "near=Irvine, California")
        self.assertEqual(self.page.evaluate("localStorage.getItem('last_loc')"), "Irvine, California")

    def test_zip_stays(self):
        self.search("92618")
        self.assertEqual(self.hash(), "near=92618")

    def test_device_location_only_on_request_and_rounded(self):
        self.ctx.grant_permissions(["geolocation"])
        self.page.add_init_script("""const g = navigator.geolocation, real = g.getCurrentPosition.bind(g); window.geo = [];
          Object.defineProperty(navigator, 'geolocation', { value: { getCurrentPosition: (ok, no, o) => { window.geo.push(o); real(ok, no, o); } } });""")
        self.open()
        self.page.wait_for_timeout(500)
        self.assertEqual(self.page.evaluate("window.geo.length"), 0)   # allowed before, still not read on arrival
        self.assertEqual(self.geo_queries(), [])
        self.page.get_by_role("button", name="Use my current location").click()
        self.page.wait_for_function("location.hash.includes('near=')")
        self.assertEqual(self.hash(), "near=Irvine, California")
        self.assertFalse(self.page.evaluate("window.geo[0].enableHighAccuracy"))
        [sent] = [u for u in self.geo_queries() if "/reverse" in u]
        self.assertIn("lat=33.68&lon=-117.83", sent)
        self.assertEqual(self.page.evaluate("history.state.search.lat"), round(IRVINE[0], 3))

    def test_no_place_name_gives_a_rough_point_only(self):
        self.ctx.route("**/reverse?*", lambda r: r.abort())
        self.ctx.grant_permissions(["geolocation"])
        self.open()
        self.page.get_by_role("button", name="Use my current location").click()
        self.page.wait_for_function("location.hash.includes('lat=')")
        self.assertEqual(self.hash(), "lat=33.7&lng=-117.8")

    def test_reload_and_back_are_exact_without_asking_again(self):
        self.search("123 Main St, Irvine, CA")
        self.page.get_by_role("button", name="School", exact=True).click()
        self.page.get_by_role("button", name="All", exact=True).click()
        first = self.page.locator("[data-rid]").first.inner_text()
        asked = len(self.geo_queries())
        self.page.reload()
        self.page.wait_for_selector("[data-results-heading]")
        self.assertIn("123 Main St", self.h1())
        self.assertEqual(self.page.locator("[data-rid]").first.inner_text(), first)
        self.title_link("Near Clinic 01").click()
        self.page.wait_for_selector(".detail-panel")
        self.page.go_back()
        self.page.wait_for_selector(".detail-panel", state="detached")
        self.page.go_back()
        self.page.wait_for_selector(".hero2-search")
        self.page.go_forward()
        self.page.wait_for_selector("[data-results-heading]")
        self.assertIn("123 Main St", self.h1())
        self.assertEqual(len(self.geo_queries()), asked)

    def test_old_links_with_coordinates_still_open_and_are_rewritten(self):
        self.results("#near=Irvine%2C+CA&lat=33.6846&lng=-117.8265&q=music&type=social&mi=25")
        self.assertIn("1 recreation resource for “music” within 25 mi of Irvine, CA", self.h1())
        self.assertEqual(self.hash(), "near=Irvine, CA&q=music&type=recreation&mi=25")
        self.assertEqual(self.geo_queries(), [])
        self.page.goto("about:blank")
        self.results("#near=123 Main St, Irvine&lat=33.6846&lng=-117.8265")
        self.assertEqual(self.hash(), "lat=33.7&lng=-117.8")

    def test_place_only_link_opens_with_filters_and_listing(self):
        self.results("#near=Irvine, California&q=clinic&mi=25&r=n1000000003")
        self.page.wait_for_selector(".detail-panel :text('Near Clinic 03')")
        self.assertIn("“clinic” within 25 mi", self.h1())
        self.assertEqual(self.hash(), "near=Irvine, California&q=clinic&mi=25&r=n1000000003")
        self.page.get_by_role("button", name="Close details").click()
        self.assertEqual(self.hash(), "near=Irvine, California&q=clinic&mi=25")

    def test_link_to_an_unknown_place_explains(self):
        self.open("#near=Nowhereville", wait="[role=alert]")
        self.assertIn("Couldn’t find “Nowhereville”", self.page.locator("[role=alert]").inner_text())

    def test_links_to_a_listing_never_carry_the_visitors_place(self):
        self.search("123 Main St, Irvine, CA")
        self.title_link("Near Clinic 05").click()
        report = self.page.get_by_role("link", name=re.compile("Report a problem")).get_attribute("href")
        self.assertIn("lat%3D33.69%26lng%3D-117.83%26r%3Dn1000000005", report)
        self.assertNotRegex(report, r"(?i)near%3D|main")

    def test_link_to_an_unmapped_listing_opens_it_without_a_place(self):
        self.results("#near=Irvine, California&q=fiji")
        self.title_link("Inclusion Fiji").wait_for()
        href = self.title_link("Inclusion Fiji").get_attribute("href")
        self.assertRegex(href, r"#in=world%2Fall&r=h\w+$")
        self.page.goto("about:blank")
        self.data_requests.clear()
        self.page.goto(href)
        self.page.wait_for_selector(".detail-panel :text('Inclusion Fiji')")
        self.assertEqual(self.data_requests, ["manifest.json", "world/all.json"])
        self.page.get_by_role("button", name="Close details").click()
        self.assertEqual(self.hash(), "")

    def test_delete_all_data_removes_the_place(self):
        self.search("Irvine, CA")
        self.page.get_by_role("button", name="Accessibility settings").click()
        self.page.get_by_role("button", name=re.compile("Delete all my data")).click()
        self.page.get_by_role("button", name="Confirm delete").click()
        self.assertIsNone(self.page.evaluate("localStorage.getItem('last_loc')"))

    def test_an_address_stored_by_an_older_version_is_dropped(self):
        self.page.add_init_script("localStorage.getItem('seen') || (localStorage.setItem('last_loc', '123 Main St, Irvine'), localStorage.setItem('seen', '1'))")
        self.open()
        self.assertEqual(self.page.get_by_label("City or ZIP code").input_value(), "")
        self.assertIsNone(self.page.evaluate("localStorage.getItem('last_loc')"))

    def test_explanation_and_analytics_settings(self):
        self.search("Irvine, CA")
        sets = self.page.evaluate("dataLayer.map(a => Array.from(a)).filter(a => a[0] === 'set')")
        self.assertEqual(sets[0][1]["page_title"], "Accessibility Mapper")
        self.assertNotIn("#", sets[0][1]["page_location"])
        self.assertTrue(self.page.evaluate("window['ga-disable-G-H4SP4JSEDW']"))
        self.open()
        self.page.get_by_text("How your location is used").first.click()
        self.assertTrue(self.page.get_by_text("Your browser asks you first").is_visible())


# A stand-in for the parts of the Google Maps API the page uses. The real map only loads on the live domain
# (its key is restricted), so this checks our own code around the map, not Google's map.
FAKE_MAP = """(() => {
  class Any { constructor(o) { this.o = o; this.on = {}; }
    addListener(n, f) { this.on[n] = f; return { remove() {} }; } }
  const calls = window.mapCalls = { maps: 0, markers: [], popup: '' };
  const methods = { getZoom: () => 11, getProjection: () => null, getBounds: () => null, getMap: () => null, getDiv: () => document.createElement('div'), isEmpty: () => false };
  const make = init => class extends Any { constructor(o, ...r) { super(o); init && init(this, o);
    return new Proxy(this, { get: (t, k) => k in t || typeof k === 'symbol' ? t[k] : methods[k] || (() => {}), set: (t, k, v) => { t[k] = v; return true; } }); } };
  window.google = { maps: { Map: make(() => calls.maps++), InfoWindow: make(m => { m.setContent = h => { calls.popup = h.outerHTML || h; }; }), OverlayView: make(), LatLngBounds: make(), Size: make(), Point: make(), LatLng: make(),
    Marker: make((m, o) => calls.markers.push({ title: o.title, click: () => m.on.click && m.on.click({}) })), Circle: make(), SymbolPath: { CIRCLE: 0 }, Animation: {}, ControlPosition: {},
    event: { addListenerOnce: () => ({}), addListener: () => ({}), clearInstanceListeners() {}, removeListener() {}, trigger() {} } } };
})()"""


class MapCode(SiteTest):
    def setUp(self):
        super().setUp()
        self.page.add_init_script(FAKE_MAP)
        # Without the pin-grouping library the page draws plain pins, which is all the stand-in can support.
        self.ctx.route("**/@googlemaps/markerclusterer*/**", lambda r: r.abort())

    def titles(self):
        return self.page.evaluate("mapCalls.markers.map(m => m.title || '')")

    def test_pins_and_their_popup(self):
        self.results("#near=Irvine, California&q=music")
        self.page.wait_for_function("mapCalls.markers.some(m => (m.title || '').includes('Music Circle'))")
        self.page.evaluate("mapCalls.markers.find(m => m.title.includes('Music Circle')).click()")
        popup = self.page.evaluate("mapCalls.popup")
        self.assertIn("View details", popup)
        self.assertRegex(popup, r"#lat=33\.\d{1,2}&(amp;)?lng=-117\.\d{1,2}&(amp;)?r=")
        self.assertNotIn("near=", popup)
        self.assertEqual(self.errors, [])

    def test_map_comes_back_after_widening(self):
        self.results("#near=Irvine, California&q=robotics")
        self.page.get_by_role("button", name="Search a wider area").click()
        self.page.wait_for_function("mapCalls.markers.some(m => (m.title || '').includes('Desert Robotics'))")
        self.assertEqual(self.errors, [])


class Phone(SiteTest):
    viewport = {"width": 390, "height": 780}
    context_args = {"has_touch": True, "is_mobile": True}

    def test_search_fields_are_big_enough_to_tap(self):
        self.results()
        for box in self.page.eval_on_selector_all(".hdr-search input, .hdr-search button", "els => els.map(e => { const r = e.getBoundingClientRect(); return [r.width, r.height]; })"):
            self.assertGreaterEqual(min(box), 30)

    def test_empty_map_view_offers_the_same_buttons(self):
        self.results("#near=Irvine, California&q=swimming")
        self.page.get_by_role("button", name="Search within 25 miles").tap()
        self.page.wait_for_selector("[aria-label^='Selected result'] :text('Far Swim School')")
        self.assertIn("mi=25", self.hash())

    def test_list_view_and_filter_sheet(self):
        self.results("#near=Irvine, California&q=clinic&view=list")
        self.assertGreater(self.page.locator("#msheet-list [data-rid]").count(), 5)
        self.page.get_by_role("button", name=re.compile("^Filters")).tap()
        sheet = self.page.get_by_role("dialog", name="Filters")
        sheet.get_by_text("Region (50 mi.)").tap()
        sheet.get_by_role("button", name=re.compile("^Show")).tap()
        self.assertIn("within 50 mi", self.h1())

    def sheet_lift(self):
        """How many pixels above its resting place the collapsed sheet is drawn."""
        return self.page.evaluate("""() => { const b = document.querySelector("button[aria-label='Show list']").parentElement;
          return Math.round(b.parentElement.parentElement.getBoundingClientRect().bottom - b.getBoundingClientRect().bottom); }""")

    def test_pull_up_tip_shows_once_and_stays_still_with_reduced_motion(self):
        self.results()
        self.page.wait_for_selector(".msheet-hint")
        self.assertLessEqual(abs(self.sheet_lift()), 1)
        self.assertEqual(self.page.evaluate("localStorage.getItem('pull_hint_seen')"), "1")
        self.page.get_by_role("button", name="Next result").tap()
        self.page.wait_for_selector(".msheet-hint", state="detached")
        self.page.reload()
        self.page.wait_for_selector("button[aria-label='Show list']")
        self.page.wait_for_timeout(2500)
        self.assertEqual(self.page.locator(".msheet-hint").count(), 0)
        self.assertEqual(self.errors, [])

    def test_no_pull_up_tip_after_using_the_bar(self):
        self.results()
        self.page.get_by_role("button", name="Show list").tap()
        self.page.get_by_role("button", name="Show map").tap()
        self.page.wait_for_timeout(2500)
        self.assertEqual(self.page.locator(".msheet-hint").count(), 0)

    def test_nothing_is_wider_than_the_screen(self):
        for frag in ("", "#near=Irvine, California", "#near=Irvine, California&q=zzzz&type=medical"):
            self.results(frag) if frag else self.open()
            self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), 390, frag)


class PhoneWithMotion(SiteTest):
    viewport = {"width": 390, "height": 780}
    context_args = {"has_touch": True, "is_mobile": True, "reduced_motion": "no-preference"}
    sheet_lift = Phone.sheet_lift

    def test_pull_up_tip_lifts_the_bar_and_puts_it_back(self):
        self.results()
        self.page.wait_for_selector(".msheet-hint")
        self.page.wait_for_timeout(1000)
        self.assertLessEqual(abs(self.sheet_lift() - 64), 1)
        self.page.wait_for_timeout(2300)
        self.assertLessEqual(abs(self.sheet_lift()), 1)
        self.assertEqual(self.page.locator(".msheet-hint").count(), 1)   # the words wait for the next touch
        self.assertEqual(self.errors, [])

    def test_tapping_the_bar_mid_lift_opens_the_list(self):
        self.results()
        self.page.wait_for_selector(".msheet-hint")
        self.page.get_by_role("button", name="Show list").tap(force=True)
        self.page.wait_for_selector("#msheet-list")
        self.assertEqual(self.page.locator(".msheet-hint").count(), 0)


@unittest.skipUnless(AXE, "axe-core isn't on this computer (set AXE_PATH to axe.min.js)")
class AxeScan(SiteTest):
    # The suggestion lists are drawn at the end of <body> on purpose (nothing can clip them there) and are
    # tied to their text field by aria-controls, so axe's "outside a landmark" advice is skipped for them.
    def scan(self, where):
        self.page.wait_for_timeout(300)
        self.page.add_script_tag(path=AXE)
        res = self.page.evaluate("""() => axe.run(document, { runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'] })
          .then(r => r.violations.filter(v => v.id !== 'region' || v.nodes.some(n => !n.target.join().includes('-list'))).map(v => v.id + ' (' + v.impact + ') ' + v.nodes.slice(0, 3).map(n => n.target.join(' ') + ' :: ' + n.html.slice(0, 140)).join(' || ')))""")
        self.assertEqual(res, [], where + "\n" + "\n".join(res))

    def test_landing(self):
        self.open()
        self.page.get_by_text("How your location is used").first.click()
        self.scan("landing")

    def test_landing_suggestions(self):
        self.open()
        box = self.page.get_by_role("combobox", name="City or ZIP code")
        box.type("irv")
        self.page.wait_for_selector("#place-list [role=option]:nth-child(3)")
        self.scan("suggestions")

    def test_results(self):
        self.results("#near=Irvine, California&q=clinic&mi=25")
        self.page.get_by_role("button", name="Page 2").click()
        self.page.wait_for_selector("#msheet-list, main section, main [data-rid]")
        self.scan("results")

    def test_placeless_sections(self):
        self.results("#near=Irvine, California&mi=2")
        self.page.get_by_role("button", name="Page 2").click()
        self.page.wait_for_selector("#unmapped-heading")
        self.scan("placeless")

    def test_empty(self):
        self.results("#near=Irvine, California&q=zzzz&type=medical")
        self.scan("empty")

    def test_details(self):
        self.results("#near=Irvine, California&r=n1000000003")
        self.page.wait_for_selector(".facts")
        self.scan("details")

    def test_accessibility_menu(self):
        self.results()
        self.page.get_by_role("button", name="Accessibility settings").click()
        self.scan("menu")

    def test_dark_results(self):
        self.page.add_init_script("localStorage.setItem('a11y_prefs', JSON.stringify({theme:'dark'}))")
        self.results("#near=Irvine, California&q=zzzz")
        self.scan("dark")


@unittest.skipUnless(AXE, "axe-core isn't on this computer (set AXE_PATH to axe.min.js)")
class AxeScanPhone(AxeScan):
    viewport = {"width": 390, "height": 780}
    context_args = {"has_touch": True, "is_mobile": True}

    test_placeless_sections = test_landing_suggestions = None

    def test_results(self):
        self.results("#near=Irvine, California&view=list")
        self.scan("phone list")


if __name__ == "__main__":
    unittest.main()
