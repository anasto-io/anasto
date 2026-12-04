#!/usr/bin/env python3
"""Plan, run, and verify credential-free Trino 484 product suites.

The suite list comes from the checked-in release inventory. The suite
execution command and the product-test distribution layout are the exact
Trino 484 upstream CI recipe. Cloud-credential-gated suites are excluded
explicitly and are never reported as passes.
"""

import argparse
import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

INVENTORY = Path(__file__).with_name("inventory.json")
SOURCE_SHA = "637e85abd6f6debda7bccab787e42c81c903d556"
UPSTREAM_COMMIT = "e2d50bb733e193607c44be84ad80ce2430ba1d01"
SUITE_TIMEOUT_MINUTES = 130

# Active suites whose environments call requireEnv for cloud credentials.
# SuiteGcs and SuiteDeltaLakeOss are deliberately absent: at 484 they use
# local Floci emulators with checked-in fake credentials.
CLOUD_GATED_SUITES = {
    "SuiteAzure": "AzureEnvironment requires ABFS_CONTAINER/ABFS_ACCOUNT/ABFS_ACCESS_KEY",
    "SuiteDeltaLakeDatabricks143": "DeltaLakeDatabricks143Environment requires DATABRICKS_143_JDBC_URL",
    "SuiteDeltaLakeDatabricks154": "DeltaLakeDatabricks154Environment requires DATABRICKS_154_JDBC_URL",
    "SuiteDeltaLakeDatabricks164": "DeltaLakeDatabricks164Environment requires DATABRICKS_164_JDBC_URL",
    "SuiteDeltaLakeDatabricks173": "DeltaLakeDatabricks173Environment requires DATABRICKS_173_JDBC_URL",
    "SuiteDeltaLakeDatabricks18": "DeltaLakeDatabricks18Environment requires DATABRICKS_18_JDBC_URL",
}
DISABLED_SUITES = {
    "SuiteSnowflake": "disabled upstream (key-pair authentication not supported)",
}

EXPECTED_ACTIVE_SUITES = 49
EXPECTED_ELIGIBLE_SUITES = 43
SUITE_PATTERN = re.compile(r"Suite[A-Za-z0-9]+")
TOTAL_PATTERN = re.compile(
    r"^TOTAL\s+\|\s+Found:\s*(\d+)\s+\|\s+Passed:\s*(\d+)\s+\|\s+Failed:\s*(\d+)"
    r"\s+\|\s+Skipped:\s*(\d+)\s+\|\s+CFail:\s*(\d+)\s*$",
    re.MULTILINE,
)


def load_inventory(path=INVENTORY):
    with path.open(encoding="utf-8") as stream:
        inventory = json.load(stream)
    if inventory.get("release") != "484" or inventory.get("upstream_commit") != UPSTREAM_COMMIT:
        raise ValueError("unexpected release inventory identity")
    entries = inventory.get("entries")
    if not isinstance(entries, list):
        raise ValueError("inventory entries missing")
    ids = [entry.get("id") for entry in entries]
    if any(not isinstance(value, str) or not value for value in ids):
        raise ValueError("inventory IDs are missing")
    if len(ids) != len(set(ids)):
        raise ValueError("inventory IDs are duplicated")
    return inventory


def product_entries(inventory):
    entries = [entry for entry in inventory["entries"] if entry.get("kind") == "product-suite"]
    names = [entry.get("name") for entry in entries]
    if any(not isinstance(name, str) or not SUITE_PATTERN.fullmatch(name) for name in names):
        raise ValueError("inventory contains a malformed product suite name")
    if len(names) != len(set(names)):
        raise ValueError("inventory contains duplicate product suites")
    return entries


def eligible_suites(inventory):
    entries = product_entries(inventory)
    active = [entry for entry in entries if entry.get("status") == "active"]
    eligible = [
        entry for entry in active
        if entry["name"] not in CLOUD_GATED_SUITES and entry["name"] not in DISABLED_SUITES
    ]
    if len(active) != EXPECTED_ACTIVE_SUITES:
        raise ValueError(
            f"inventory has {len(active)} active product suites, expected {EXPECTED_ACTIVE_SUITES}"
        )
    if len(eligible) != EXPECTED_ELIGIBLE_SUITES:
        raise ValueError(
            f"inventory has {len(eligible)} credential-free product suites, "
            f"expected {EXPECTED_ELIGIBLE_SUITES}"
        )
    return eligible


def make_plan(selection="all", inventory=None):
    inventory = inventory or load_inventory()
    eligible = eligible_suites(inventory)
    by_suite = {entry["name"]: entry for entry in eligible}
    if selection == "all":
        selected = list(eligible)
    else:
        requested = [name.strip() for name in selection.split(",") if name.strip()]
        if not requested:
            raise ValueError("selection is empty")
        if len(requested) != len(set(requested)):
            raise ValueError("selection contains duplicate suites")
        unknown = [name for name in requested if name not in by_suite]
        if unknown:
            raise ValueError(
                "selection contains suites that are not credential-free fixed inventory suites: "
                + ", ".join(unknown)
            )
        selected = [by_suite[name] for name in requested]

    exclusions = []
    selected_names = {entry["name"] for entry in selected}
    for entry in product_entries(inventory):
        name = entry["name"]
        if name in selected_names:
            continue
        if name in CLOUD_GATED_SUITES:
            exclusions.append({"suite": name, "reason": "cloud credentials required"})
        elif name in DISABLED_SUITES:
            exclusions.append({"suite": name, "reason": "disabled upstream"})
        elif entry.get("status") != "active":
            exclusions.append({"suite": name, "reason": "not active in the product matrix"})
        else:
            exclusions.append({"suite": name, "reason": "not selected by run input"})

    return {
        "source_sha": SOURCE_SHA,
        "planned_suites": [entry["name"] for entry in selected],
        "suites": selected,
        "excluded": exclusions,
    }


def java_environment(java_home):
    env = {
        "PATH": f"{java_home}/bin:/usr/local/bin:/usr/bin:/bin",
        "JAVA_HOME": java_home,
        "HOME": str(Path.home()),
        "CI": "true",
        "TESTCONTAINERS_PULL_PAUSE_TIMEOUT": "600",
    }
    for name, value in os.environ.items():
        if name in {"DOCKER_HOST", "TZ", "XDG_RUNTIME_DIR"} or name.startswith("TESTCONTAINERS_"):
            env[name] = value
        elif (name == "LANG" or name.startswith("LC_")) and re.fullmatch(r"[A-Za-z0-9_.@-]*", value):
            env[name] = value
    if not any(name in env and env[name] for name in ("LANG", "LC_ALL", "LC_CTYPE")):
        env["LANG"] = "C.UTF-8"
    return env


def docker_value(image, format_string, env):
    result = subprocess.run(
        ["docker", "image", "inspect", "--format", format_string, image],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"docker image inspect failed for {image}: {result.stderr.strip()}")
    return result.stdout.strip()


def verify_candidate(workspace):
    workspace = Path(workspace).resolve()
    head = subprocess.run(
        ["git", "-C", str(workspace), "rev-parse", "HEAD"],
        text=True,
        capture_output=True,
        check=True,
    ).stdout.strip()
    if head != SOURCE_SHA:
        raise ValueError(f"workspace HEAD is {head}, expected {SOURCE_SHA}")
    pom = (workspace / "pom.xml").read_text(encoding="utf-8")
    match = re.search(r"<artifactId>trino-root</artifactId>\s*<version>([^<]+)</version>", pom)
    if match is None or match.group(1) != "484":
        raise ValueError("workspace is not the 484 Trino source tree")
    return workspace


def verify_product_test_artifacts(workspace):
    """Check every candidate artifact needed by the product suite runner."""
    target = Path(workspace) / "testing/trino-product-tests/target"
    distribution = target / "product-test-distribution"
    classpath_file = distribution / "classpath.txt"
    if not classpath_file.is_file():
        raise ValueError(f"product-test distribution classpath is missing: {classpath_file}")
    test_jars = sorted((distribution / "lib").glob("trino-product-tests-*-tests.jar"))
    if len(test_jars) != 1:
        raise ValueError(f"expected one product-test test jar, found {len(test_jars)}")
    cli_jar = Path(workspace) / "client/trino-cli/target/trino-cli-484-executable.jar"
    if not cli_jar.is_file():
        raise ValueError(f"candidate CLI executable is missing: {cli_jar}")
    for jar_name in ("iceberg-spark-runtime.jar", "iceberg-aws-bundle.jar"):
        jar = target / jar_name
        if not jar.is_file():
            raise ValueError(f"candidate product-test artifact is missing: {jar}")
    if not classpath_file.read_text(encoding="utf-8").strip():
        raise ValueError("product-test distribution classpath is empty")
    return distribution


def suite_command(workspace, suite):
    distribution = verify_product_test_artifacts(workspace)
    classpath_file = distribution / "classpath.txt"
    test_jars = sorted((distribution / "lib").glob("trino-product-tests-*-tests.jar"))
    raw_classpath = classpath_file.read_text(encoding="utf-8").strip()
    entries = [entry for entry in raw_classpath.split(":") if entry]
    classpath = ":".join(
        str(distribution / entry) if not Path(entry).is_absolute() else entry
        for entry in entries
    )
    image = os.environ.get("TRINO_PRODUCT_TESTS_IMAGE", "trino:for-product-tests")
    return [
        "java",
        "-Xmx512M",
        "-XX:+ExitOnOutOfMemoryError",
        f"-Dtrino.product-tests.image={image}",
        "-cp",
        f"{test_jars[0]}:{classpath}",
        f"io.trino.tests.product.suite.{suite}",
    ], image


def parse_total(text):
    matches = TOTAL_PATTERN.findall(text)
    if not matches:
        return None
    found, passed, failed, skipped, container_failed = map(int, matches[-1])
    return {
        "found": found,
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "container_failed": container_failed,
    }


def validate_total(total):
    if total is None:
        raise ValueError("suite did not emit its TOTAL test summary")
    found = total["found"]
    passed = total["passed"]
    failed = total["failed"]
    skipped = total["skipped"]
    container_failed = total["container_failed"]
    if found <= 0:
        raise ValueError("suite reported no tests found")
    if found != passed + failed + skipped:
        raise ValueError(
            f"suite totals do not reconcile: found={found} passed={passed} "
            f"failed={failed} skipped={skipped}"
        )
    if failed:
        raise ValueError(f"suite reported {failed} failed test(s)")
    if container_failed:
        raise ValueError(f"suite reported {container_failed} container failure(s)")
    if passed == 0:
        raise ValueError("suite reported no passed tests")
    if found == skipped:
        raise ValueError("suite skipped every test")


def copy_reports(workspace, evidence):
    reports = workspace / "testing/trino-product-tests/target/reports"
    if reports.is_dir():
        shutil.copytree(reports, evidence / "reports", dirs_exist_ok=True)


def run_suite(suite, workspace, evidence_root, inventory=None):
    inventory = inventory or load_inventory()
    eligible = {entry["name"] for entry in eligible_suites(inventory)}
    if suite not in eligible:
        raise ValueError(f"suite is not a credential-free fixed inventory suite: {suite}")
    if not SUITE_PATTERN.fullmatch(suite):
        raise ValueError(f"invalid suite name: {suite}")
    workspace = verify_candidate(workspace)
    evidence = Path(evidence_root).resolve() / suite
    evidence.mkdir(parents=True, exist_ok=True)
    log_path = evidence / "logs" / f"{suite}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    result_path = evidence / "result.json"
    started = datetime.datetime.now(datetime.timezone.utc)
    result = {
        "suite": suite,
        "source_sha": SOURCE_SHA,
        "status": "fail",
        "exit_code": None,
        "started_at": started.isoformat(),
    }
    try:
        java_home = os.environ.get("JAVA_HOME")
        if not java_home:
            raise RuntimeError("JAVA_HOME is missing; install the pinned Temurin first")
        env = java_environment(java_home)
        argv, image = suite_command(workspace, suite)
        env["TRINO_PRODUCT_TESTS_IMAGE"] = image
        result["image"] = image
        result["image_id"] = docker_value(image, "{{.Id}}", env)
        architecture = docker_value(image, "{{.Architecture}}", env)
        result["architecture"] = architecture
        if architecture != "amd64":
            raise ValueError(f"product-test image architecture is {architecture}, expected amd64")
        result["argv"] = argv
        try:
            with log_path.open("wb") as log:
                completed = subprocess.run(
                    argv,
                    cwd=workspace,
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    check=False,
                    timeout=SUITE_TIMEOUT_MINUTES * 60,
                )
            result["exit_code"] = completed.returncode
        except subprocess.TimeoutExpired:
            result["exit_code"] = "timeout"
            result["error"] = f"suite exceeded {SUITE_TIMEOUT_MINUTES} minutes"
        result["duration_seconds"] = round(
            (datetime.datetime.now(datetime.timezone.utc) - started).total_seconds(), 3
        )
        text = log_path.read_text(encoding="utf-8", errors="replace")
        total = parse_total(text)
        result["total"] = total
        if result["exit_code"] != 0:
            raise ValueError(f"suite command exited with {result['exit_code']}")
        validate_total(total)
        copy_reports(workspace, evidence)
        result["status"] = "pass"
    except Exception as error:
        result["status"] = "fail"
        result["error"] = f"{type(error).__name__}: {error}"
        result["duration_seconds"] = round(
            (datetime.datetime.now(datetime.timezone.utc) - started).total_seconds(), 3
        )
        try:
            copy_reports(workspace, evidence)
        except Exception:
            pass
    finally:
        result["finished_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        log_relative = Path("logs") / f"{suite}.log"
        result["log"] = str(log_relative) if log_path.is_file() else None
        result_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"{suite}: {result['status']}")
    return 0 if result["status"] == "pass" else 1


def read_result(root, suite):
    candidates = (
        root / f"484-product-{suite}" / "result.json",
        root / suite / "result.json",
        root / "result.json",
    )
    existing = [candidate for candidate in candidates if candidate.is_file()]
    if len(existing) != 1:
        raise ValueError(f"expected exactly one result.json, found {len(existing)}")
    result_file = existing[0]
    try:
        result = json.loads(result_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeError) as error:
        raise ValueError(f"result.json is unreadable: {error}") from error
    if not isinstance(result, dict):
        raise ValueError("result.json is not an object")
    return result_file, result


def verify_suite(root, suite):
    result_file, result = read_result(root, suite)
    artifact_dir = result_file.parent
    if result.get("suite") != suite:
        raise ValueError("result suite does not match")
    if result.get("source_sha") != SOURCE_SHA:
        raise ValueError("result source SHA does not match")
    if result.get("status") != "pass":
        raise ValueError(f"result status is {result.get('status')}")
    if result.get("exit_code") != 0:
        raise ValueError(f"result exit code is {result.get('exit_code')}")
    if result.get("architecture") != "amd64":
        raise ValueError(f"result architecture is {result.get('architecture')}")
    total = result.get("total")
    if not isinstance(total, dict):
        raise ValueError("result total is missing")
    validate_total({key: total.get(key) for key in
                    ("found", "passed", "failed", "skipped", "container_failed")})
    log_relative = result.get("log")
    if log_relative != f"logs/{suite}.log":
        raise ValueError("result log path is not the fixed suite log")
    log_path = artifact_dir / log_relative
    if not log_path.is_file():
        raise ValueError("suite log is missing from evidence")
    parsed = parse_total(log_path.read_text(encoding="utf-8", errors="replace"))
    if parsed != total:
        raise ValueError("result totals disagree with the uploaded suite log")
    return total


def verify_evidence(selection, evidence_root, inventory=None, expected_json="",
                    job_result="success", build_result="success"):
    inventory = inventory or load_inventory()
    plan = make_plan(selection, inventory)
    expected = plan["planned_suites"]
    if expected_json:
        supplied = json.loads(expected_json)
        if not isinstance(supplied, list) or supplied != expected:
            raise ValueError("workflow expected suite list disagrees with the fixed inventory plan")
    root = Path(evidence_root)
    missing, failed, passed, suite_failed = [], [], [], []
    skipped_by_suite = {}
    for suite in expected:
        try:
            total = verify_suite(root, suite)
        except (OSError, ValueError, TypeError) as error:
            has_result = any(path.exists() for path in (
                root / f"484-product-{suite}" / "result.json",
                root / suite / "result.json",
                root / "result.json",
            ))
            if not has_result:
                missing.append(suite)
            else:
                suite_failed.append(suite)
                failed.append(f"{suite}: {error}")
            continue
        passed.append(suite)
        skipped_by_suite[suite] = total["skipped"]
    if build_result != "success":
        failed.append(f"build-job-{build_result}")
    if job_result != "success":
        failed.append(f"suite-matrix-job-{job_result}")

    cloud_ids = [item["suite"] for item in plan["excluded"]
                 if item["reason"] == "cloud credentials required"]
    disabled_ids = [item["suite"] for item in plan["excluded"]
                    if item["reason"] == "disabled upstream"]
    unselected_ids = [item["suite"] for item in plan["excluded"]
                      if item["reason"] == "not selected by run input"]
    other_ids = [item["suite"] for item in plan["excluded"]
                 if item["reason"] not in
                 {"cloud credentials required", "disabled upstream", "not selected by run input"}]
    summary = {
        "source_sha": SOURCE_SHA,
        "selection": selection,
        "expected": expected,
        "executed": passed + suite_failed,
        "passed": passed,
        "suite_failed": suite_failed,
        "failed": failed,
        "missing": missing,
        "skipped_testcases": sum(skipped_by_suite.values()),
        "cloud_gated_excluded": cloud_ids,
        "disabled_upstream": disabled_ids,
        "unselected": unselected_ids,
        "other_excluded": other_ids,
        "build_result": build_result,
        "suite_matrix_result": job_result,
    }
    summary_path = root / "summary.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    lines = [
        "## Hosted 484 credential-free product matrix",
        f"- Source commit: `{SOURCE_SHA}`",
        f"- Inventory-planned credential-free suites: {len(expected)}",
        f"- Suites with passing evidence: {len(passed)}",
        f"- Suites executed but failed: {len(suite_failed)}",
        f"- Missing suite evidence: {len(missing)}",
        f"- Reported skipped testcases (not counted as passes): {summary['skipped_testcases']}",
        f"- Build job: {build_result}",
        f"- Suite matrix job: {job_result}",
        f"- Cloud-credential-gated suites excluded/not-run: {', '.join(cloud_ids) or 'none'}.",
        f"- Upstream-disabled suites not-run: {', '.join(disabled_ids) or 'none'}.",
        f"- Suites excluded by selection input: {', '.join(unselected_ids) or 'none'}.",
    ]
    if other_ids:
        lines.append(f"- Other inventory exclusions: {', '.join(other_ids)}.")
    if missing:
        lines.append(f"- Missing: {', '.join(missing)}")
    if failed:
        lines.append(f"- Failed: {'; '.join(failed)}")
    summary_markdown = "\n".join(lines) + "\n"
    (root / "summary.md").write_text(summary_markdown, encoding="utf-8")
    step_summary = Path(os.environ.get("GITHUB_STEP_SUMMARY", root / "step-summary.md"))
    step_summary.write_text(summary_markdown, encoding="utf-8")
    print(summary_markdown)
    if missing or failed:
        return 1
    return 0


def main():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)

    plan_parser = subparsers.add_parser("plan")
    plan_parser.add_argument("--selection", default="all")

    run_parser = subparsers.add_parser("run-suite")
    run_parser.add_argument("--suite", required=True)
    run_parser.add_argument("--workspace", required=True)
    run_parser.add_argument("--evidence-root", required=True)

    verify_parser = subparsers.add_parser("verify")
    verify_parser.add_argument("--selection", default="all")
    verify_parser.add_argument("--evidence-root", required=True)
    verify_parser.add_argument("--expected", default="")
    verify_parser.add_argument("--job-result", default="success")
    verify_parser.add_argument("--build-result", default="success")
    args = parser.parse_args()

    if args.command == "plan":
        plan = make_plan(args.selection)
        matrix = {
            "include": [
                {
                    "suite": entry["name"],
                    "id": entry["id"],
                    "timeout_minutes": SUITE_TIMEOUT_MINUTES,
                }
                for entry in plan["suites"]
            ]
        }
        print("matrix=" + json.dumps(matrix, separators=(",", ":")))
        print("expected=" + json.dumps(plan["planned_suites"], separators=(",", ":")))
        print("excluded=" + json.dumps(plan["excluded"], separators=(",", ":")))
        print(
            f"Planned {len(plan['planned_suites'])} credential-free product suite(s); "
            f"excluded {len(plan['excluded'])} inventory suite(s).",
            file=sys.stderr,
        )
        return 0
    if args.command == "run-suite":
        return run_suite(args.suite, args.workspace, args.evidence_root)
    return verify_evidence(
        args.selection,
        args.evidence_root,
        expected_json=args.expected,
        job_result=args.job_result,
        build_result=args.build_result,
    )


if __name__ == "__main__":
    sys.exit(main())
