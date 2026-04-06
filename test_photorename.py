import datetime
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PhotoRename import rename_files_in_folder


class TestPhotoRename(unittest.TestCase):
    def _write_file(self, file_path, content="test"):
        file_path.write_text(content, encoding="utf-8")

    def test_renames_files_to_timestamped_names(self):
        fixed_dt = datetime.datetime(2023, 1, 1, 12, 0, 0)
        fixed_ts = fixed_dt.timestamp()

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            self._write_file(tmp / "other.jpg")
            self._write_file(tmp / "hello.txt")

            with patch("os.path.getctime", return_value=fixed_ts):
                rename_files_in_folder(tmpdir)

            self.assertTrue((tmp / "20230101_120000.jpg").exists())
            self.assertTrue((tmp / "20230101_120000.txt").exists())
            self.assertFalse((tmp / "other.jpg").exists())
            self.assertFalse((tmp / "hello.txt").exists())

    def test_skips_already_timestamped_files(self):
        fixed_dt = datetime.datetime(2023, 1, 1, 12, 0, 0)
        fixed_ts = fixed_dt.timestamp()

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            self._write_file(tmp / "20230101_120000.jpg")
            self._write_file(tmp / "other.jpg")

            with patch("os.path.getctime", return_value=fixed_ts):
                rename_files_in_folder(tmpdir)

            self.assertTrue((tmp / "20230101_120000.jpg").exists())
            self.assertTrue((tmp / "20230101_120000_1.jpg").exists())
            self.assertFalse((tmp / "other.jpg").exists())

    def test_appends_suffix_on_name_collision(self):
        fixed_dt = datetime.datetime(2023, 1, 1, 12, 0, 0)
        fixed_ts = fixed_dt.timestamp()

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            self._write_file(tmp / "20230101_120000.jpg")
            self._write_file(tmp / "20230101_120000_1.jpg")
            self._write_file(tmp / "photo.jpg")

            with patch("os.path.getctime", return_value=fixed_ts):
                rename_files_in_folder(tmpdir)

            self.assertTrue((tmp / "20230101_120000_2.jpg").exists())
            self.assertFalse((tmp / "photo.jpg").exists())

    def test_dry_run_does_not_change_files(self):
        fixed_dt = datetime.datetime(2023, 1, 1, 12, 0, 0)
        fixed_ts = fixed_dt.timestamp()

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            self._write_file(tmp / "other.jpg")

            with patch("os.path.getctime", return_value=fixed_ts):
                rename_files_in_folder(tmpdir, dry_run=True)

            self.assertTrue((tmp / "other.jpg").exists())
            self.assertFalse((tmp / "20230101_120000.jpg").exists())


if __name__ == "__main__":
    unittest.main()
