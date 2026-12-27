import json
import tempfile
import unittest
from pathlib import Path

from photoarchive_transfer_config import load_config, run_pilot_config
from photoarchive_transfer_execute import MARKER


class TransferPilotConfigTests(unittest.TestCase):
    def test_marked_pilot_config_persists_plan_and_operations_without_source_removal(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/MARKER).write_text("synthetic")
            source=root/"source";archive=root/"archive";source.mkdir();archive.mkdir()
            source_file=source/"20260102.jpg";source_file.write_bytes(b"pilot fixture")
            config={"archive_uuid":"synthetic-archive","source_root":str(source),"archive_root":str(archive),"synthetic_test_root":str(root),"plan_location":str(root/"external"/"plan.json"),"operations_log":str(root/"external"/"operations.jsonl"),"authorization":{"mode":"pilot_only","allow_source_deletion":False}}
            config_path=root/"pilot.json";config_path.write_text(json.dumps(config))
            transaction_id,plan_path,plan,events=run_pilot_config(config_path)
            self.assertTrue(source_file.exists());self.assertEqual(plan[0]["proposed_filename"],"2026-01-001-02.jpg")
            self.assertTrue((archive/"2026"/"2026-01-001-02.jpg").is_file())
            self.assertTrue(Path(plan_path).is_file())
            logged=[json.loads(line) for line in Path(config["operations_log"]).read_text().splitlines()]
            self.assertEqual({event["transaction_id"] for event in logged},{transaction_id})
            self.assertEqual({record["transaction_id"] for record in plan},{transaction_id})
            self.assertEqual({event["correlation_id"] for event in logged},{plan[0]["correlation_id"]})
            self.assertEqual(events[-1]["execution_outcome"],"pilot_succeeded")
            second_transaction,second_plan_path,_,_=run_pilot_config(config_path)
            self.assertNotEqual(second_transaction,transaction_id)
            self.assertNotEqual(second_plan_path,plan_path)

    def test_rejects_unmarked_or_non_pilot_or_internal_log_locations(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/"source";archive=root/"archive";source.mkdir();archive.mkdir()
            base={"archive_uuid":"id","source_root":str(source),"archive_root":str(archive),"synthetic_test_root":str(root),"plan_location":str(root/"plan.json"),"operations_log":str(root/"ops.jsonl"),"authorization":{"mode":"pilot_only","allow_source_deletion":False}}
            path=root/"config.json";path.write_text(json.dumps(base))
            with self.assertRaises(ValueError):load_config(path)
            (root/MARKER).write_text("synthetic")
            base["authorization"]["mode"]="production";path.write_text(json.dumps(base))
            with self.assertRaises(ValueError):load_config(path)
            base["authorization"]={"mode":"pilot_only","allow_source_deletion":False};base["operations_log"]=str(source/"ops.jsonl");path.write_text(json.dumps(base))
            with self.assertRaises(ValueError):load_config(path)


if __name__=="__main__":
    unittest.main()
