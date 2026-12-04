import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


RUNNER_PATH = Path(__file__).with_name("hosted_product.py")
WORKFLOW_PATH = RUNNER_PATH.parents[3] / ".github/workflows/hosted-484-product.yml"
SPEC = importlib.util.spec_from_file_location("hosted_product", RUNNER_PATH)
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class HostedProductEvidenceTest(unittest.TestCase):
    def test_workflow_uploads_candidate_generated_jars_from_maven_output_directory(self):
        workflow = WORKFLOW_PATH.read_text(encoding="utf-8")
        artifact_step = workflow.split("name: Upload candidate product-test distribution", 1)[1]
        artifact_step = artifact_step.split("\n      - name:", 1)[0]
        self.assertIn(
            "testing/trino-product-tests/target/iceberg-spark-runtime.jar",
            artifact_step,
        )
        self.assertIn(
            "testing/trino-product-tests/target/iceberg-aws-bundle.jar",
            artifact_step,
        )
        self.assertNotIn("target/downloaded-jars", artifact_step)

    def build_workspace(self, root):
        target = Path(root) / "testing/trino-product-tests/target"
        distribution = target / "product-test-distribution"
        (distribution / "lib").mkdir(parents=True)
        (distribution / "classpath.txt").write_text("lib/dependency.jar\n", encoding="utf-8")
        (distribution / "lib/trino-product-tests-484-tests.jar").touch()
        cli = Path(root) / "client/trino-cli/target/trino-cli-484-executable.jar"
        cli.parent.mkdir(parents=True)
        cli.touch()
        return target

    def test_product_test_artifact_verification_requires_generated_iceberg_jars(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = self.build_workspace(tmp)
            with self.assertRaisesRegex(ValueError, "iceberg-spark-runtime.jar"):
                runner.verify_product_test_artifacts(tmp)

            (target / "iceberg-spark-runtime.jar").touch()
            with self.assertRaisesRegex(ValueError, "iceberg-aws-bundle.jar"):
                runner.verify_product_test_artifacts(tmp)

            (target / "iceberg-aws-bundle.jar").touch()
            self.assertEqual(
                runner.verify_product_test_artifacts(tmp),
                target / "product-test-distribution",
            )

    def test_suite_command_rejects_distribution_missing_candidate_iceberg_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.build_workspace(tmp)
            with self.assertRaisesRegex(ValueError, "iceberg-spark-runtime.jar"):
                runner.suite_command(tmp, "SuiteIceberg")

    def test_verifier_reports_failure_evidence_without_crashing(self):
        with tempfile.TemporaryDirectory() as tmp:
            evidence = Path(tmp) / "evidence" / "484-product-SuiteIceberg"
            (evidence / "logs").mkdir(parents=True)
            (evidence / "logs/SuiteIceberg.log").write_text(
                "Exception: candidate Iceberg runtime jar missing\n",
                encoding="utf-8",
            )
            (evidence / "result.json").write_text(json.dumps({
                "suite": "SuiteIceberg",
                "source_sha": runner.SOURCE_SHA,
                "status": "fail",
                "exit_code": 1,
                "architecture": "amd64",
                "log": "logs/SuiteIceberg.log",
                "total": None,
            }), encoding="utf-8")
            summary_path = Path(tmp) / "step-summary.md"
            with patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(summary_path)}):
                result = runner.verify_evidence(
                    "SuiteIceberg",
                    Path(tmp) / "evidence",
                    expected_json='["SuiteIceberg"]',
                )

            self.assertEqual(result, 1)
            summary = json.loads(
                (Path(tmp) / "evidence/summary.json").read_text(encoding="utf-8")
            )
            self.assertEqual(summary["executed"], ["SuiteIceberg"])
            self.assertEqual(summary["suite_failed"], ["SuiteIceberg"])
            self.assertEqual(summary["missing"], [])
            self.assertIn("result status is fail", summary["failed"][0])
            self.assertIn("Suites executed but failed: 1", summary_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
