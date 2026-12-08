#!/usr/bin/env python3
"""Unit tests for the additive geo schema tool."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import geo_schema as g


class ClassifyTests(unittest.TestCase):
    def setUp(self):
        self.tags = {
            "Kansas": {"state"}, "Jordan": {"country"},
            "Ontario": {"state"}, "Georgia": {"country"},
            "Scotland": {"country"},
        }

    def test_us_state_suffix(self):
        d = g.classify("Abilene, Kansas", {"location"}, "", self.tags)
        self.assertEqual(d["kind"], "city")
        self.assertEqual(d["name"], "Abilene")
        self.assertEqual(d["admin1"], "Kansas")
        self.assertEqual(d["country"], "United States")
        self.assertEqual(d["new_tag"], "city")

    def test_country_suffix(self):
        d = g.classify("Amman, Jordan", {"location"}, "", self.tags)
        self.assertEqual(d["kind"], "city")
        self.assertEqual(d["admin1"], "")
        self.assertEqual(d["country"], "Jordan")

    def test_state_suffix_without_country(self):
        d = g.classify("Windsor, Ontario", {"location"}, "", self.tags)
        self.assertEqual(d["kind"], "city")
        self.assertEqual(d["admin1"], "Ontario")
        self.assertEqual(d["country"], "")

    def test_unknown_suffix_stays_unclassified(self):
        d = g.classify("X, Atlantis", {"location"}, "", self.tags)
        self.assertEqual(d["kind"], "unclassified")
        self.assertIsNone(d["new_tag"])

    def test_city_suffix_neighbourhood_flagged(self):
        d = g.classify("Manhattan, New York City", {"location"}, "", self.tags)
        self.assertEqual(d["kind"], "region")
        self.assertEqual(d["country"], "United States")

    def test_body_keyword_building(self):
        d = g.classify("740 Park Avenue", {"location"},
                       "a residential building on Fifth Avenue", self.tags)
        self.assertEqual(d["kind"], "building")
        self.assertEqual(d["new_tag"], "building")

    def test_body_no_keyword(self):
        d = g.classify("Cahokia", {"location"}, "some vague prose", self.tags)
        self.assertEqual(d["kind"], "unclassified")

    def test_country_and_historical(self):
        self.assertEqual(g.classify("France", {"country"}, "", self.tags)["kind"], "country")
        for name in ("Abbasid Caliphate", "Achaemenid Empire", "Ancient Rome",
                     "Aetolian League", "Aden Colony", "Ottoman Sultanate"):
            d = g.classify(name, {"country"}, "", self.tags)
            self.assertEqual(d["kind"], "historical-polity", name)
            self.assertEqual(d["new_tag"], "historical-polity")

    def test_modern_kingdom_not_flagged(self):
        d = g.classify("United Kingdom", {"country"}, "", self.tags)
        self.assertEqual(d["kind"], "country")

    def test_other_geo_tags(self):
        self.assertEqual(g.classify("Kansas", {"state"}, "", self.tags)["kind"], "admin1")
        self.assertEqual(g.classify("Sahara", {"land"}, "", self.tags)["kind"], "landform")
        self.assertEqual(g.classify("Nile", {"water"}, "", self.tags)["kind"], "waterbody")


class EditTests(unittest.TestCase):
    def test_additive_reversible_stub(self):
        raw = b"#location "
        d = {"name": "Abilene", "kind": "city", "admin1": "Kansas",
             "country": "United States", "new_tag": "city", "_tags": {"location"},
             "_line": "#location "}
        ins = g.insertion_for(d, True)
        new = g.apply_edit(raw, ins)
        self.assertTrue(new.startswith(b"#location #city \n\n```geo\n"))
        self.assertEqual(new.replace(ins.encode(), b"", 1), raw)

    def test_additive_reversible_with_body(self):
        raw = "#location \n\nExisting prose stays byte for byte.\n".encode()
        d = {"name": "X", "kind": "landform", "admin1": "", "country": "",
             "new_tag": None, "_tags": {"location"}, "_line": "#location "}
        ins = g.insertion_for(d, True)
        new = g.apply_edit(raw, ins)
        self.assertEqual(new.replace(ins.encode(), b"", 1), raw)
        self.assertIn(b"Existing prose stays byte for byte.", new)

    def test_geo_block_parse(self):
        block = g.block_for({"name": "Abilene", "kind": "city",
                             "admin1": "Kansas", "country": "United States"})
        m = g.BLOCK_RE.search("text\n" + block + "\nmore")
        self.assertIsNotNone(m)
        self.assertIn("name: Abilene", m.group(1))
        self.assertIn("lat: ", m.group(1))

    def test_idempotent_detection(self):
        raw = "#location #city \n\n```geo\nname: Abilene\n```\n".encode()
        self.assertIsNotNone(g.BLOCK_RE.search(raw.decode()))

    def test_no_duplicate_tag_when_present(self):
        d = {"name": "X", "kind": "city", "new_tag": "city",
             "_tags": {"location", "city"}, "_line": "#location #city "}
        ins = g.insertion_for(d, True)
        self.assertNotIn("#city ", ins.split("\n")[0])


class RefineTests(unittest.TestCase):
    def test_dc_override(self):
        d = g.classify("Washington, D.C.", {"location"}, "", {})
        self.assertEqual(d["name"], "Washington, D.C.")
        self.assertEqual(d["kind"], "city")
        self.assertEqual(d["admin1"], "District of Columbia")
        self.assertEqual(d["country"], "United States")
        self.assertEqual(d["new_tag"], "city")

    def test_contested_unset(self):
        for t in ("Jerusalem", "Hebron", "Golan Heights"):
            d = g.classify(t, {"location"}, "", {})
            self.assertEqual(d["country"], "", t)

    def test_out_of_scope(self):
        for t in ("Moon", "Mars"):
            d = g.classify(t, {"location"}, "", {})
            self.assertEqual(d["kind"], "unclassified")
            self.assertEqual(d["reason"], "out-of-scope")

    def test_vatican_city(self):
        d = g.classify("Vatican City", {"country", "location"}, "", {})
        self.assertEqual(d["kind"], "country")

    def test_south_dakota(self):
        d = g.classify("South Dakota", {"location"}, "", {})
        self.assertEqual(d["kind"], "admin1")
        self.assertEqual(d["country"], "United States")

    def test_suffix_facts(self):
        d = g.classify("Lyon, Rhône", {"location"}, "", {})
        self.assertEqual((d["kind"], d["country"]), ("city", "France"))
        d = g.classify("Abu Dhabi, United Arab Emirates", {"location"}, "", {})
        self.assertEqual(d["country"], "United Arab Emirates")
        d = g.classify("Camden, London", {"location"}, "", {})
        self.assertEqual((d["kind"], d["country"]), ("region", "United Kingdom"))

    def test_refine_edit_preserves_lat_lon_and_prose(self):
        raw = ("#location \n\n```geo\nname: Washington\nkind: unclassified\n"
               "admin1: D.C.\ncountry: \nlat: 38.9\nlon: -77.0\n```\n\n"
               "Owner prose stays put.\n").encode()
        d = g.OVERRIDES["Washington, D.C."].copy()
        d.update({"_tags": {"location"}, "new_tag": "city"})
        new = g.refine_edit(raw, d, True)
        t = new.decode()
        self.assertIn("name: Washington, D.C.", t)
        self.assertIn("country: United States", t)
        self.assertIn("lat: 38.9", t)
        self.assertIn("Owner prose stays put.", t)
        self.assertIn("#location #city ", t)


if __name__ == "__main__":
    unittest.main()
