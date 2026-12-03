import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch


MODULE_PATH = Path(__file__).with_name("generate.py")
SPEC = importlib.util.spec_from_file_location("release_inventory", MODULE_PATH)
inventory = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(inventory)
RUNNER_PATH = Path(__file__).with_name("hosted_runner.py")
RUNNER_SPEC = importlib.util.spec_from_file_location("hosted_runner", RUNNER_PATH)
runner = importlib.util.module_from_spec(RUNNER_SPEC)
RUNNER_SPEC.loader.exec_module(runner)
WORKFLOW_PATH = MODULE_PATH.parents[3] / ".github" / "workflows" / "hosted-484-maven.yml"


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

    def test_hosted_plan_contains_only_credential_free_nightly_maven_cells(self):
        manifest = runner.load_inventory()
        plan = runner.make_plan(inventory=manifest)
        self.assertEqual(len(plan["planned_ids"]), 43)
        self.assertTrue(all(
            cell["kind"] == "maven"
            and cell["classification"] == "scheduled-maven"
            and "nightly" in cell["schedule_coverage"]
            for cell in plan["cells"]
        ))
        self.assertIn(
            "maven-54c7c94a4bf2",
            [entry["id"] for entry in plan["excluded"]
             if entry["reason"] == "cloud credentials required"],
        )

    def test_pilot_selection_is_fixed_to_eligible_inventory_ids(self):
        plan = runner.make_plan("maven-4469f0652aed")
        self.assertEqual(plan["planned_ids"], ["maven-4469f0652aed"])
        with self.assertRaisesRegex(ValueError, "fixed inventory ID"):
            runner.make_plan("maven-a31e08ab0516")  # credential-gated
        with self.assertRaisesRegex(ValueError, "fixed inventory ID"):
            runner.make_plan("$(touch /tmp/inventory-injection)")

    def test_commands_match_upstream_without_gib_and_include_hdfs_isolation(self):
        cell = {
            "modules": ["lib/trino-hdfs", "lib/trino-filesystem"],
            "profile": "fte-tests",
        }
        commands = runner.maven_commands(cell, Path("/tmp/source"))
        self.assertEqual(len(commands), 3)
        self.assertIn("-am", commands[0])
        self.assertIn("-P", commands[1])
        self.assertIn("fte-tests", commands[1])
        self.assertNotIn("gib", " ".join(commands[0] + commands[1]).lower())
        self.assertEqual(commands[2][-1], "test-isolated-jvm-suites")

    def test_missing_evidence_is_not_a_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = Path(tmp) / "summary.md"
            with patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(summary)}):
                result = runner.verify_evidence(
                    "maven-4469f0652aed", Path(tmp) / "evidence",
                )
            self.assertEqual(result, 1)
            self.assertIn("Missing evidence: maven-4469f0652aed", summary.read_text())

    def test_successful_maven_process_without_surefire_report_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", {"JAVA_HOME": "/fake/java"}):
                with patch.object(runner.subprocess, "run", return_value=SimpleNamespace(returncode=0)):
                    result = runner.run_cell(
                        "maven-4469f0652aed", tmp, Path(tmp) / "evidence",
                    )
            status = json.loads(
                (Path(tmp) / "evidence/maven-4469f0652aed/status.json").read_text()
            )
            self.assertEqual(result, 1)
            self.assertEqual(status["status"], "fail")
            self.assertIn("Surefire reports", status["report_error"])

    def test_workflow_is_manual_main_only_and_secret_free(self):
        workflow = WORKFLOW_PATH.read_text()
        self.assertIn("workflow_dispatch:", workflow)
        self.assertNotIn("pull_request:", workflow)
        self.assertIn("github.ref == 'refs/heads/main'", workflow)
        self.assertIn("540b9167b32987eb1dec1b1411a24240ce2a1109", workflow)
        self.assertIn("contents: read", workflow)
        self.assertNotIn("secrets.", workflow)
        self.assertIn('java-version: "25.0.4+7"', workflow)


if __name__ == "__main__":
    unittest.main()
