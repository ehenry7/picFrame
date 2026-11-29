from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

from flask import Flask
from jinja2 import Environment
from werkzeug.test import Client
from werkzeug.wrappers import Response


ROOT = Path(__file__).resolve().parents[1]


class AppBrandingTests(unittest.TestCase):
    def test_templates_and_logo_use_pictureframe(self):
        environment = Environment(extensions=["jinja2.ext.i18n"])
        for path in (ROOT / "templates").glob("*.jinja"):
            source = path.read_text(encoding="utf-8")
            environment.parse(source)
            self.assertNotIn("Pimmich", source)
            self.assertNotIn("pimmich_logo.png", source)
            if "<title>" in source:
                self.assertIn("PictureFrame", source)
        logo = ROOT / "static" / "pictureframe_logo.svg"
        tree = ET.parse(logo)
        self.assertIn("PictureFrame", "".join(tree.getroot().itertext()))
        app = Flask(__name__, static_folder=str(ROOT / "static"))
        response = Client(app, Response).get("/static/pictureframe_logo.svg")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "image/svg+xml")
        response.close()

    def test_no_translation_catalogs_remain(self):
        self.assertEqual(list((ROOT / "translations").rglob("*.po")), [])
        self.assertEqual(list((ROOT / "translations").rglob("*.mo")), [])
        self.assertEqual(list((ROOT / "translations").rglob("*.pot")), [])

    def test_runtime_uses_new_identifiers_and_preserves_photo_metadata(self):
        app_source = (ROOT / "app.py").read_text(encoding="utf-8")
        slideshow = (ROOT / "local_slideshow.py").read_text(encoding="utf-8")
        self.assertIn("PictureFrame_backup_", app_source)
        self.assertIn("PictureFrame (Serveur Web & Supervisor)", app_source)
        self.assertIn('message_font.render("PictureFrame"', slideshow)
        self.assertNotIn("pimmich_logo.png", slideshow)
        for source in (app_source, slideshow):
            self.assertIn("pictureframe_slideshow_status.json", source)
        self.assertIn("LEGACY_BBOX_PREFIX", (ROOT / "utils" / "image_filters.py").read_text(encoding="utf-8"))
        self.assertIn("pictureframe_bbox:", (ROOT / "utils" / "prepare_all_photos.py").read_text(encoding="utf-8"))
