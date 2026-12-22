"""The "your card list is old" reminder, and the update keeping the old list when a download is broken.

    python -m unittest tests.test_update_reminder
"""
import gzip
import json
import os
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scanner  # noqa: E402
import update_db  # noqa: E402


class ReminderTests(unittest.TestCase):
    def ask(self, days, dialog=None, **settings):
        app = SimpleNamespace(settings=settings, dialog=dialog, updating=False)
        app.open_dialog = lambda d: setattr(app, "dialog", d)
        with mock.patch("scanner.os.path.getmtime", return_value=time.time() - days * 86400):
            scanner.Scanner.offer_update(app)
        return app

    def test_asks_only_when_old_and_not_just_asked(self):
        self.assertIsNone(self.ask(29).dialog)
        self.assertIsNone(self.ask(81, update_asked=time.time() - 6 * 86400).dialog)
        self.assertEqual(self.ask(81, dialog="resume?").dialog, "resume?")
        self.assertEqual(self.ask(31).dialog.title, "Your card list is 1 month old")
        app = self.ask(81, update_asked=time.time() - 8 * 86400)
        self.assertEqual(app.dialog.title, "Your card list is 3 months old")
        app.dialog.finish(True)
        self.assertTrue(app.updating)

    def test_later_is_remembered(self):
        app = self.ask(81)
        with mock.patch("scanner.save_json") as save:
            app.dialog.finish(None)
        save.assert_called_once()
        self.assertFalse(app.updating)
        self.assertAlmostEqual(app.settings["update_asked"], time.time(), delta=60)


class UpdateTests(unittest.TestCase):
    def test_a_broken_download_keeps_the_old_list(self):
        with tempfile.TemporaryDirectory() as d:
            raw, db = os.path.join(d, "raw.jsonl.gz"), os.path.join(d, "cards.db")
            with gzip.open(raw, "wt", encoding="utf-8") as f:
                f.write(json.dumps(dict(id="1", name="Opt", set="xln")) + "\n")
            with open(db, "w") as f:
                f.write("old")
            with mock.patch.multiple(update_db, RAW_PATH=raw, DB_PATH=db):
                with self.assertRaises(ValueError):
                    update_db.build()
                with open(db) as f:
                    self.assertEqual(f.read(), "old")
                with mock.patch.object(update_db, "MIN_PRINTINGS", 1):
                    update_db.build()
            self.assertGreater(os.path.getsize(db), 1000)


if __name__ == "__main__":
    unittest.main()
