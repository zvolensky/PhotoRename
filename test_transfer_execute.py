import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from photoarchive_transfer_execute import MARKER, execute_transfer_plan, recover_interrupted
from photoarchive_transfer_plan import plan_transfer


class TransferExecutionTests(unittest.TestCase):
    def _roots(self):
        temp=tempfile.TemporaryDirectory(); root=Path(temp.name); (root/MARKER).write_text("synthetic",encoding="utf-8"); source=root/"source"; archive=root/"archive"; source.mkdir(); archive.mkdir(); (archive/"2025").mkdir(); return temp,root,source,archive

    def _plan(self,source,archive): return plan_transfer(str(source),str(archive),"synthetic-archive")

    def test_successful_verified_execution_and_new_year_folder(self):
        temp,root,source,archive=self._roots()
        try:
            data=b"camera"; item=source/"20260102.jpg";item.write_bytes(data)
            events=execute_transfer_plan(self._plan(source,archive),str(archive),str(root))
            target=archive/"2026"/"2026-01-001-02.jpg"
            self.assertFalse(item.exists());self.assertEqual(target.read_bytes(),data);self.assertEqual(events[-1]["outcome"],"succeeded")
            self.assertEqual(events[-1]["evidence"]["postprocessing_hash_sha256"],None)
        finally:temp.cleanup()

    def test_source_change_collision_copy_failure_and_lock_retain_source(self):
        temp,root,source,archive=self._roots()
        try:
            item=source/"20250102.jpg";item.write_bytes(b"before");plan=self._plan(source,archive);item.write_bytes(b"after")
            changed=execute_transfer_plan(plan,str(archive),str(root));self.assertEqual(changed[-1]["outcome"],"failed");self.assertTrue(item.exists())
            item.write_bytes(b"before");plan=self._plan(source,archive);Path(plan[0]["destination_path"]).write_bytes(b"collision")
            collision=execute_transfer_plan(plan,str(archive),str(root));self.assertEqual(collision[-1]["outcome"],"failed");self.assertTrue(item.exists())
            (archive/".photoarchive_transfer.lock").write_text("locked")
            locked=execute_transfer_plan(plan,str(archive),str(root));self.assertEqual(locked[0]["outcome"],"deferred")
        finally:temp.cleanup()

    def test_interruption_recovery_and_duplicate_deferred(self):
        temp,root,source,archive=self._roots()
        try:
            temp_file=archive/"2025"/".photoarchive-transfer-interrupted.tmp";temp_file.write_bytes(b"partial")
            self.assertEqual(recover_interrupted(str(archive),str(root)),[str(temp_file)]);self.assertFalse(temp_file.exists())
            (source/"a.jpg").write_bytes(b"same");(source/"b.jpg").write_bytes(b"same")
            events=execute_transfer_plan(self._plan(source,archive),str(archive),str(root))
            self.assertIn("deferred",[event["execution_outcome"] for event in events])
        finally:temp.cleanup()

    def test_copy_failure_retains_source(self):
        temp,root,source,archive=self._roots()
        try:
            item=source/"20250102.jpg";item.write_bytes(b"copy")
            with patch("photoarchive_transfer_execute.shutil.copyfileobj",side_effect=OSError("fixture copy failure")):
                events=execute_transfer_plan(self._plan(source,archive),str(archive),str(root))
            self.assertEqual(events[-1]["outcome"],"failed");self.assertTrue(item.exists())
        finally:temp.cleanup()


if __name__=="__main__":unittest.main()
