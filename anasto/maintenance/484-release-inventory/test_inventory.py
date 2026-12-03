import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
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


def add_test_sources(workspace, modules):
    for module in modules:
        test_root = Path(workspace) / module / "src/test/java"
        test_root.mkdir(parents=True, exist_ok=True)
        (test_root / "OfflineFixture.java").write_text("// fixture only; never compiled\n")


class InventoryValidationTest(unittest.TestCase):
    def test_maven_environment_preserves_utf8_locale_without_inheriting_secrets(self):
        parent = {
            "LANG": "en_US.UTF-8",
            "LC_ALL": "C.UTF-8",
            "LC_CTYPE": "C.UTF-8",
            "LC_TIME": "fr_FR.UTF-8",
            "TZ": "UTC",
            "AWS_SECRET_ACCESS_KEY": "must-not-inherit",
        }
        env, selected_locale = runner.maven_environment(
            "/jdk", Path("/workspace"), ["core/trino-main"], parent,
        )
        self.assertEqual(selected_locale, "C.UTF-8")
        self.assertEqual(env["LC_ALL"], "C.UTF-8")
        self.assertEqual(env["LC_CTYPE"], "C.UTF-8")
        self.assertEqual(env["LC_TIME"], "fr_FR.UTF-8")
        self.assertEqual(env["TZ"], "UTC")
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", env)

        path = "parquet‑partition"
        result = subprocess.run(
            [sys.executable, "-c", "import os,sys; print(os.fsencode(sys.argv[1]).hex())", path],
            env=env, check=True, capture_output=True, text=True,
        )
        self.assertEqual(result.stdout.strip(), path.encode("utf-8").hex())

    def test_maven_environment_uses_utf8_fallback_and_reports_only_locale(self):
        env, selected_locale = runner.maven_environment(
            "/jdk", Path("/workspace"), [], {"PATH": "/untrusted", "TOKEN": "hidden"},
        )
        self.assertEqual(env["LANG"], "C.UTF-8")
        self.assertEqual(selected_locale, "C.UTF-8")
        self.assertEqual(env["PATH"], f"/jdk/bin:{runner.os.defpath}")
        self.assertNotIn("TOKEN", env)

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
        self.assertTrue(any(
            cell_id == "maven-0d32b92b32e6"
            for cell_id in plan["cleanup_cells"]
        ))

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
        self.assertIn("-am", commands[0]["argv"])
        self.assertIn("-P", commands[1]["argv"])
        self.assertIn("fte-tests", commands[1]["argv"])
        self.assertNotIn("gib", " ".join(commands[0]["argv"] + commands[1]["argv"]).lower())
        self.assertEqual(commands[2]["argv"][-1], "test-isolated-jvm-suites")
        self.assertEqual(commands[2]["modules"], ["lib/trino-hdfs"])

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
            add_test_sources(tmp, ["core/trino-main"])
            stale_dir = Path(tmp) / "core/trino-main/target/surefire-reports"
            stale_dir.mkdir(parents=True)
            fixture = Path(__file__).with_name("fixtures") / "surefire-pass-skip.xml"
            (stale_dir / "TEST-stale.xml").write_bytes(fixture.read_bytes())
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
            self.assertEqual(status["locale"], "C.UTF-8")
            self.assertTrue(status["phases"]["normal"]["report_errors"])

    def test_phase_reports_preserve_skips_and_verify_hdfs_separately(self):
        fixture = Path(__file__).with_name("fixtures") / "surefire-pass-skip.xml"
        inventory = runner.load_inventory()
        cell_id = "maven-39bfd47e0102"
        cell = next(cell for cell in runner.eligible_cells(inventory) if cell["id"] == cell_id)

        def successful_command(argv, cwd, **kwargs):
            command_index = successful_command.calls
            successful_command.calls += 1
            if command_index == 1:
                modules = cell["modules"]
            elif command_index == 2:
                modules = ["lib/trino-hdfs"]
            else:
                modules = []
            for module in modules:
                report_dir = Path(cwd) / module / "target" / "surefire-reports"
                report_dir.mkdir(parents=True, exist_ok=True)
                (report_dir / "TEST-offline-fixture.xml").write_bytes(fixture.read_bytes())
            return SimpleNamespace(returncode=0)

        successful_command.calls = 0
        with tempfile.TemporaryDirectory() as tmp:
            add_test_sources(tmp, cell["modules"])
            with patch.dict("os.environ", {"JAVA_HOME": "/fake/java"}):
                with patch.object(runner.subprocess, "run", side_effect=successful_command):
                    result = runner.run_cell(cell_id, tmp, Path(tmp) / "evidence", inventory)
            self.assertEqual(result, 0)
            artifact = Path(tmp) / "evidence" / cell_id
            status = json.loads((artifact / "status.json").read_text())
            self.assertEqual(set(status["phases"]), {"install", "normal", "hdfs-isolated"})
            self.assertEqual(status["phases"]["normal"]["totals"]["skipped"], len(cell["modules"]))
            self.assertEqual(status["phases"]["hdfs-isolated"]["totals"]["skipped"], 1)
            with patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(Path(tmp) / "summary.md")}):
                self.assertEqual(runner.verify_evidence(
                    cell_id, Path(tmp) / "evidence", inventory,
                ), 0)
                # A single matching artifact is extracted directly into the
                # download path; multiple artifacts retain artifact-name dirs.
                for layout in ("single", "multiple"):
                    downloaded = Path(tmp) / f"downloaded-{layout}"
                    destination = downloaded if layout == "single" else downloaded / f"484-maven-{cell_id}"
                    if layout == "multiple":
                        downloaded.mkdir()
                    shutil.copytree(artifact, destination)
                    if layout == "multiple":
                        (downloaded / "484-maven-another-cell").mkdir()
                    self.assertEqual(runner.verify_evidence(
                        cell_id, downloaded, inventory,
                    ), 0)

    def test_xml_failures_and_errors_fail_even_when_maven_exits_zero(self):
        fixture = Path(__file__).with_name("fixtures") / "surefire-failure-error.xml"
        totals = runner.parse_report(fixture)
        self.assertEqual(totals, {"tests": 2, "skipped": 0, "failures": 1, "errors": 1})
        cell_id = "maven-4469f0652aed"

        def successful_but_failing_xml(argv, cwd, **kwargs):
            if "test" in argv:
                report_dir = Path(cwd) / "core/trino-main/target/surefire-reports"
                report_dir.mkdir(parents=True, exist_ok=True)
                (report_dir / "TEST-offline-fixture.xml").write_bytes(fixture.read_bytes())
            return SimpleNamespace(returncode=0)

        with tempfile.TemporaryDirectory() as tmp:
            add_test_sources(tmp, ["core/trino-main"])
            with patch.dict("os.environ", {"JAVA_HOME": "/fake/java"}):
                with patch.object(runner.subprocess, "run", side_effect=successful_but_failing_xml):
                    result = runner.run_cell(cell_id, tmp, Path(tmp) / "evidence")
            status = json.loads(
                (Path(tmp) / "evidence" / cell_id / "status.json").read_text()
            )
            self.assertEqual(result, 1)
            self.assertEqual(status["phases"]["normal"]["totals"]["failures"], 1)
            self.assertEqual(status["phases"]["normal"]["totals"]["errors"], 1)

    def test_xml_declared_totals_must_match_testcase_records(self):
        fixture = Path(__file__).with_name("fixtures") / "surefire-inconsistent.xml"
        with self.assertRaisesRegex(ValueError, "disagrees with testcase records"):
            runner.parse_report(fixture)

    def test_workflow_is_manual_main_only_and_secret_free(self):
        workflow = WORKFLOW_PATH.read_text()
        self.assertIn("workflow_dispatch:", workflow)
        self.assertNotIn("pull_request:", workflow)
        self.assertIn("github.ref == 'refs/heads/main'", workflow)
        self.assertIn("89d8bc7b64f2baf381b17817e1352afe86acf6d1", workflow)
        self.assertIn("contents: read", workflow)
        self.assertNotIn("secrets.", workflow)
        self.assertIn("25.0.4+7", workflow)


if __name__ == "__main__":
    unittest.main()
