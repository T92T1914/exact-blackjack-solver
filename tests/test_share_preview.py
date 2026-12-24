"""Sharing metadata must be available before JavaScript runs."""

import json
import struct
import unittest
from html.parser import HTMLParser
from pathlib import Path

from tools.build_site import FILES
from tools.render_share_preview import check

ROOT = Path(__file__).resolve().parents[1]


class Head(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta = {}
        self.canonical = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "meta" and "property" in values:
            self.meta.setdefault(values["property"], []).append(values.get("content"))
        if tag == "link" and values.get("rel") == "canonical":
            self.canonical.append(values["href"])


class Images(HTMLParser):
    def __init__(self):
        super().__init__()
        self.images = []

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            self.images.append(dict(attrs))


class SharingTests(unittest.TestCase):
    def test_checked_image_and_initial_metadata(self):
        config = json.loads((ROOT / "docs/sharing-card.json").read_text())
        receipt = check()
        self.assertFalse(receipt["experimental_work_rerun"])
        self.assertEqual(
            {x["face"] for x in receipt["painted_labels"]},
            {"Inter-Regular", "Inter-SemiBold", "Inter-Bold"},
        )
        for relative, canonical in config["page_urls"].items():
            head = Head()
            head.feed((ROOT / relative).read_text().split("</head>")[0])
            self.assertEqual(head.canonical, [canonical])
            self.assertEqual(head.meta["og:url"], [canonical])
            self.assertEqual(head.meta["og:image"], [config["image_url"]])
            self.assertEqual(head.meta["og:image:width"], ["1800"])
            self.assertEqual(head.meta["og:image:height"], ["900"])
            self.assertEqual(head.meta["og:image:type"], ["image/png"])
            self.assertEqual(head.meta["og:description"], [config["description"]])
            self.assertEqual(head.meta["og:title"], [f'{config["title"]} | {config["subtitle"]}'])
            self.assertEqual(head.meta["og:image:alt"], [config["alt"]])
            self.assertEqual(config["alt"], f'{config["title"]}. {config["subtitle"]}')

    def test_composition_images_declare_the_size_of_their_files(self):
        sources = {published: source for source, published in FILES.items()}
        page = Images()
        page.feed((ROOT / "site/index.html").read_text(encoding="utf-8"))
        declared = [image for image in page.images if image["src"].startswith("composition-")]
        self.assertEqual(len(declared), 4)
        for image in declared:
            header = (ROOT / sources[image["src"]]).read_bytes()[16:24]
            self.assertEqual(
                (int(image["width"]), int(image["height"])),
                struct.unpack(">II", header),
                image["src"],
            )


if __name__ == "__main__":
    unittest.main()
