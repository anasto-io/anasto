import importlib.util
from pathlib import Path
import unittest


MODULE_PATH = Path(__file__).with_name("generate.py")
SPEC = importlib.util.spec_from_file_location("release_inventory", MODULE_PATH)
inventory = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(inventory)


class InventoryValidationTest(unittest.TestCase):
    def test_rejects_duplicate_ids(self):
        manifest = {"entries": [
            {"id": "same", "kind": "job", "classification": "support", "status": "active"},
            {"id": "same", "kind": "job", "classification": "support", "status": "active"},
        ]}
        with self.assertRaisesRegex(ValueError, "duplicate"):
            inventory.validate_manifest(manifest)

    def test_rejects_unclassified_entries(self):
        manifest = {"entries": [
            {"id": "one", "kind": "job", "status": "active"},
        ]}
        with self.assertRaisesRegex(ValueError, "unclassified"):
            inventory.validate_manifest(manifest)

    def test_rejects_missing_inventory(self):
        with self.assertRaisesRegex(ValueError, "non-empty"):
            inventory.validate_manifest({"entries": []})

    def test_rejects_unknown_status(self):
        manifest = {"entries": [
            {"id": "one", "kind": "job", "classification": "support", "status": "maybe"},
        ]}
        with self.assertRaisesRegex(ValueError, "invalid status"):
            inventory.validate_manifest(manifest)


if __name__ == "__main__":
    unittest.main()
