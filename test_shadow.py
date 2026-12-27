import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from photoarchive_shadow import shadow_compare


class PhotoArchiveShadowTests(unittest.TestCase):
    def _context(self, directory, inventory=None, reservations=None):
        path = Path(directory) / "context.json"
        path.write_text(json.dumps({"archive_id": "test-archive", "inventory": inventory or [], "reservations": reservations or []}), encoding="utf-8")
        return str(path)

    def test_missing_context_never_assumes_empty_archive_or_changes_file(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory); source = folder / "1995-04-003-UNK.jpg"; source.write_bytes(b"fixture")
            before = source.read_bytes()
            with patch("os.path.getctime", return_value=946684800):
                result = shadow_compare(str(folder))
            self.assertIsNone(result[0]["core_proposal"])
            self.assertIn("archive inventory context is required", result[0]["validation_results"][1])
            self.assertTrue(source.exists()); self.assertEqual(source.read_bytes(), before)

    def test_canonical_legacy_unknown_collisions_and_batch_reservations(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for name in ("1995-04-003-UNK.jpg", "1995-04-29-999.jpg", "unknown.jpg"):
                (folder / name).write_bytes(name.encode())
            context = self._context(directory, [
                {"year": 1995, "month": 4, "relative_path": "1995-04-002-UNK.jpg"},
                {"year": 1995, "month": 5, "relative_path": "1995-05-900-UNK.jpg"},
            ], [{"year": 1995, "month": 4, "sequence": 4, "relative_path": "1995-04-004-UNK.jpg"}])
            with patch("os.path.getctime", return_value=946684800):
                result = shadow_compare(str(folder), context)
            by_name = {item["original_filename"]: item for item in result}
            self.assertEqual(by_name["1995-04-003-UNK.jpg"]["core_proposal"], "1995-04-005-UNK.jpg")
            self.assertEqual(by_name["1995-04-29-999.jpg"]["core_proposal"], "1995-04-006-29.jpg")
            self.assertIsNone(by_name["unknown.jpg"]["core_proposal"])
            self.assertIn("unknown_date_retains_original_filename", by_name["unknown.jpg"]["validation_results"])

    def test_malformed_context_is_blocked_and_events_are_planned_only(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as events:
            folder = Path(directory); source = folder / "1995-04-003-UNK.jpg"; source.write_bytes(b"fixture")
            context = self._context(directory, [{"year": 1995, "month": 4, "relative_path": "CON.jpg"}])
            with patch("os.path.getctime", return_value=946684800):
                result = shadow_compare(str(folder), context, events)
            self.assertIn("core_proposal_blocked", result[0]["validation_results"])
            record = json.loads((Path(events) / "photorename_shadow_proposals.jsonl").read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(record["outcome"], "planned"); self.assertTrue(record["shadow_only"]); self.assertFalse(record["physical_rename_occurred"])
            self.assertEqual(source.read_bytes(), b"fixture")

    def test_core_absence_is_graceful(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory); (folder / "sample.jpg").write_bytes(b"fixture")
            with patch("photoarchive_shadow._core", return_value=(None, "PhotoArchiveCore unavailable: fixture")), patch("os.path.getctime", return_value=946684800):
                result = shadow_compare(str(folder), self._context(directory))
            self.assertIn("PhotoArchiveCore unavailable", result[0]["validation_results"][1])

    def test_event_location_must_be_external_to_selected_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory); (folder / "1995-04-003-UNK.jpg").write_bytes(b"fixture")
            with patch("os.path.getctime", return_value=946684800):
                with self.assertRaises(ValueError):
                    shadow_compare(str(folder), self._context(directory), str(folder / "events"))

    def test_repeated_shadow_execution_is_deterministic_and_non_mutating(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory); source = folder / "1995-04-003-UNK.jpg"; source.write_bytes(b"fixture")
            before = (source.name, source.read_bytes(), source.stat().st_mtime_ns)
            context = self._context(directory, [{"year": 1995, "month": 4, "relative_path": "1995-04-002-UNK.jpg"}])
            with patch("os.path.getctime", return_value=946684800):
                first = shadow_compare(str(folder), context)
                second = shadow_compare(str(folder), context)
            self.assertEqual(first, second)
            self.assertEqual((source.name, source.read_bytes(), source.stat().st_mtime_ns), before)


if __name__ == "__main__":
    unittest.main()
