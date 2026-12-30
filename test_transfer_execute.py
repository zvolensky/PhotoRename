import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from photoarchive_transfer_execute import MARKER, execute_transfer_plan, recover_interrupted
from photoarchive_transfer_plan import plan_transfer


class TransferExecutionTests(unittest.TestCase):
    def _roots(self):
        temp=tempfile.TemporaryDirectory(); root=Path(temp.name); (root/MARKER).write_text("synthetic",encoding="utf-8"); source=root/"source"; archive=root/"archive"; source.mkdir(); archive.mkdir(); (archive/"2025").mkdir(); return temp,root,source,archive

    def _plan(self,source,archive,transaction_id=None): return plan_transfer(str(source),str(archive),"synthetic-archive",transaction_id)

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
            locked=execute_transfer_plan(plan,str(archive),str(root));self.assertEqual(locked[0]["execution_outcome"],"deferred")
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

    def test_transaction_specific_recovery_containment_and_failed_log_are_fail_closed(self):
        temp,root,source,archive=self._roots()
        try:
            year=archive/"2025"; first=year/".photoarchive-transfer-alpha-a.tmp"; second=year/".photoarchive-transfer-beta-b.tmp"
            first.write_bytes(b"partial");second.write_bytes(b"partial")
            self.assertEqual(recover_interrupted(str(archive),str(root),"alpha"),[str(first)])
            self.assertFalse(first.exists());self.assertTrue(second.exists())
            item=source/"20250102.jpg";item.write_bytes(b"safe")
            plan=self._plan(source,archive)
            outside=root.parent/"outside.jpg";plan[0]["destination_path"]=str(outside)
            with self.assertRaises(ValueError):execute_transfer_plan(plan,str(archive),str(root))
            self.assertTrue(item.exists())
            plan=self._plan(source,archive);blocked=root/"blocked";blocked.write_text("not a directory")
            events=execute_transfer_plan(plan,str(archive),str(root),str(blocked/"ops.jsonl"))
            self.assertEqual(events[0]["execution_outcome"],"deferred");self.assertTrue(item.exists())
        finally:temp.cleanup()

    def test_pilot_records_started_and_completion_with_one_transaction(self):
        temp,root,source,archive=self._roots()
        try:
            item=source/"20250102.jpg";item.write_bytes(b"pilot")
            log=root/"external"/"operations.jsonl"
            transaction_id="00000000-0000-0000-0000-000000000123"
            plan=self._plan(source,archive,transaction_id)
            events=execute_transfer_plan(plan,str(archive),str(root),str(log),retain_sources=True,transaction_id=transaction_id)
            self.assertTrue(item.exists());self.assertEqual([event["outcome"] for event in events],["started","succeeded"])
            self.assertEqual({event["transaction_id"] for event in events},{transaction_id})
            self.assertEqual({event["correlation_id"] for event in events},{plan[0]["correlation_id"]})
            self.assertEqual({event["proposal_event_id"] for event in events},{plan[0]["operation_event"]["event_id"]})
            self.assertEqual([event["outcome"] for event in map(__import__("json").loads,log.read_text().splitlines())],["started","succeeded"])
            self.assertEqual(events[-1]["execution_outcome"],"pilot_succeeded")
        finally:temp.cleanup()

    def test_copy_failure_retains_source(self):
        temp,root,source,archive=self._roots()
        try:
            item=source/"20250102.jpg";item.write_bytes(b"copy")
            with patch("photoarchive_transfer_execute.shutil.copyfileobj",side_effect=OSError("fixture copy failure")):
                events=execute_transfer_plan(self._plan(source,archive),str(archive),str(root))
            self.assertEqual(events[-1]["outcome"],"failed");self.assertTrue(item.exists())
        finally:temp.cleanup()

    def test_explicit_pilot_duplicate_cleanup_requires_verified_destination_and_backup(self):
        temp,root,source,archive=self._roots()
        try:
            payload=b"already published"; item=source/"20250102.jpg"; item.write_bytes(payload); target=archive/"2025"/"2025-01-001-02.jpg"; target.write_bytes(payload); backup=root/"backup"; backup.mkdir()
            plan=self._plan(source,archive); self.assertEqual(plan[0]["duplicate_content"]["kind"],"sha256_exact")
            events=execute_transfer_plan(plan,str(archive),str(root),retain_sources=False,backup_root=str(backup),allow_duplicate_source_cleanup=True)
            self.assertFalse(item.exists()); self.assertEqual(events[-1]["outcome"],"succeeded"); self.assertEqual(events[-1]["evidence"]["duplicate_cleanup"]["destination_path"],str(target)); self.assertTrue(Path(events[-1]["evidence"]["verified_backup"]["path"]).is_file()); self.assertIn("verified backup recorded before source cleanup",[event["evidence"]["reason"] for event in events])
            item.write_bytes(payload); plan=self._plan(source,archive); blocked=execute_transfer_plan(plan,str(archive),str(root),retain_sources=False,allow_duplicate_source_cleanup=True); self.assertEqual(blocked[-1]["execution_outcome"],"deferred"); self.assertTrue(item.exists())
            plan=self._plan(source,archive); plan[0]["duplicate_content"]["kind"]="sha256_exact_pre_tag_history"; historical=execute_transfer_plan(plan,str(archive),str(root),retain_sources=False,backup_root=str(backup),allow_duplicate_source_cleanup=True); self.assertEqual(historical[-1]["execution_outcome"],"deferred"); self.assertTrue(item.exists())
        finally:temp.cleanup()

    def test_authorized_production_duplicate_cleanup_requires_current_bytes_and_backup(self):
        temp,root,source,archive=self._roots()
        try:
            payload=b"production duplicate"; item=source/"20250103.jpg"; item.write_bytes(payload); target=archive/"2025"/"2025-01-001-03.jpg"; target.write_bytes(payload); backup=root/"backup"; backup.mkdir()
            plan=self._plan(source,archive)
            events=execute_transfer_plan(plan,str(archive),str(root),retain_sources=False,backup_root=str(backup),source_roots=[source],destination_roots=[archive],execution_mode="production",allow_duplicate_source_cleanup=True)
            self.assertFalse(item.exists()); self.assertEqual(events[-1]["outcome"],"succeeded"); self.assertIsNotNone(events[-1]["evidence"]["duplicate_cleanup"])
        finally:temp.cleanup()

    def test_duplicate_cleanup_retains_source_on_destination_change_or_event_log_failure(self):
        temp,root,source,archive=self._roots()
        try:
            payload=b"duplicate"; item=source/"20250104.jpg"; item.write_bytes(payload); target=archive/"2025"/"2025-01-001-04.jpg"; target.write_bytes(payload); backup=root/"backup"; backup.mkdir(); plan=self._plan(source,archive); target.write_bytes(b"changed")
            failed=execute_transfer_plan(plan,str(archive),str(root),retain_sources=False,backup_root=str(backup),allow_duplicate_source_cleanup=True); self.assertEqual(failed[-1]["outcome"],"failed"); self.assertTrue(item.exists())
            target.write_bytes(payload); plan=self._plan(source,archive)
            with patch("photoarchive_transfer_execute._append",side_effect=OSError("fixture log failure")):
                with self.assertRaises(OSError): execute_transfer_plan(plan,str(archive),str(root),retain_sources=False,backup_root=str(backup),allow_duplicate_source_cleanup=True)
            self.assertTrue(item.exists())
        finally:temp.cleanup()

    def test_historical_pixel_verified_cleanup_end_to_end_with_metadata_only_difference(self):
        from PIL import Image, PngImagePlugin
        from photoarchive_core.hashes import sha256_file
        temp,root,source,archive=self._roots()
        try:
            source_file=source/"20250105.png"; backup_root=root/"backups"; backup_root.mkdir(); backup_old=backup_root/"old-backup.png"; destination=archive/"2025"/"2025-01-001-05.png"; pixels=[(1,2,3),(4,5,6)]
            image=Image.new("RGB",(2,1)); image.putdata(pixels); image.save(source_file); image.save(backup_old); info=PngImagePlugin.PngInfo(); info.add_text("tag","face"); tagged=Image.new("RGB",(2,1)); tagged.putdata(pixels); tagged.save(destination,pnginfo=info)
            digest,size=sha256_file(source_file); history={"source_hash_sha256":digest,"source_size_bytes":size,"backup_path":str(backup_old),"destination_path":str(destination),"post_tag_hash_sha256":None,"prior_operation_type":"copy","prior_outcome":"succeeded","prior_event_id":"prior","prior_transaction_id":"prior-tx","prior_correlation_id":"prior-correlation"}
            record={"source_path":str(source_file),"source_relative_path":source_file.name,"source_filename":source_file.name,"destination_path":str(destination),"transfer_hash_sha256":digest,"transfer_size_bytes":size,"media_kind":"image","proposed_filename":None,"duplicate_content":{"kind":"sha256_exact_pre_tag_history_pixel_verified","historical_pixel_verified":True,"historical_history":history,"matches":[str(destination)]},"validation_results":[],"collision_warnings":[]}
            events=execute_transfer_plan([record],str(archive),str(root),retain_sources=False,backup_root=str(backup_root),source_roots=[source],destination_roots=[archive],execution_mode="production",allow_duplicate_source_cleanup=True,allow_historical_duplicate_cleanup=True)
            self.assertFalse(source_file.exists()); self.assertEqual(events[-1]["outcome"],"succeeded"); self.assertEqual(events[-1]["evidence"]["duplicate_cleanup"]["kind"],"historical_pixel_verified")
        finally:temp.cleanup()


if __name__=="__main__":unittest.main()
