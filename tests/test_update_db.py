"""The update keeps the old list when a download is broken.

    python -m unittest tests.test_update_db
"""
import gzip
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import update_db  # noqa: E402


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
