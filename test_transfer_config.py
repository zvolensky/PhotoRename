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
            config={"archive_uuid":"synthetic-archive","source_root":str(source),"archive_root":str(archive),"synthetic_test_root":str(root),"plan_location":str(root/"external"/"plan.json"),"operations_log":str(root/"external"/"operations.jsonl"),"authorization":{"mode":"pilot_only","allow_source_deletion":False,"transaction_id":"00000000-0000-0000-0000-000000000456"}}
            config_path=root/"pilot.json";config_path.write_text(json.dumps(config))
            plan,events=run_pilot_config(config_path)
            self.assertTrue(source_file.exists());self.assertEqual(plan[0]["proposed_filename"],"2026-01-001-02.jpg")
            self.assertTrue((archive/"2026"/"2026-01-001-02.jpg").is_file())
            self.assertTrue(Path(config["plan_location"]).is_file())
            logged=[json.loads(line) for line in Path(config["operations_log"]).read_text().splitlines()]
            self.assertEqual({event["transaction_id"] for event in logged},{"00000000-0000-0000-0000-000000000456"})
            self.assertEqual(events[-1]["execution_outcome"],"pilot_succeeded")

    def test_rejects_unmarked_or_non_pilot_or_internal_log_locations(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/"source";archive=root/"archive";source.mkdir();archive.mkdir()
            base={"archive_uuid":"id","source_root":str(source),"archive_root":str(archive),"synthetic_test_root":str(root),"plan_location":str(root/"plan.json"),"operations_log":str(root/"ops.jsonl"),"authorization":{"mode":"pilot_only","allow_source_deletion":False,"transaction_id":"00000000-0000-0000-0000-000000000789"}}
            path=root/"config.json";path.write_text(json.dumps(base))
            with self.assertRaises(ValueError):load_config(path)
            (root/MARKER).write_text("synthetic")
            base["authorization"]["mode"]="production";path.write_text(json.dumps(base))
            with self.assertRaises(ValueError):load_config(path)
            base["authorization"]={"mode":"pilot_only","allow_source_deletion":False,"transaction_id":"00000000-0000-0000-0000-000000000789"};base["operations_log"]=str(source/"ops.jsonl");path.write_text(json.dumps(base))
            with self.assertRaises(ValueError):load_config(path)


if __name__=="__main__":
    unittest.main()
