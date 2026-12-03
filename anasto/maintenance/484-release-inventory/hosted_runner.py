#!/usr/bin/env python3
"""Plan and execute one credential-free Maven cell from the release inventory."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

INVENTORY = Path(__file__).with_name("inventory.json")
SOURCE_SHA = "89d8bc7b64f2baf381b17817e1352afe86acf6d1"
FAST_INSTALL = [
    "-B", "-V", "-T", "1C", "-DskipTests", "-Dmaven.source.skip=true",
    "-Dair.check.skip-all",
]
TEST_ARGS = [
    "-B", "-Dmaven.source.skip=true", "-Dair.check.skip-all", "--fail-at-end",
]
CLEANUP_MODULES = {
    "plugin/trino-singlestore",
    "plugin/trino-exasol",
    "plugin/trino-oracle",
    "plugin/trino-iceberg",
    "plugin/trino-lakehouse",
}
COUNTERS = ("tests", "skipped", "failures", "errors")


def load_inventory(path=INVENTORY):
    with path.open() as stream:
        inventory = json.load(stream)
    if inventory.get("release") != "484" or inventory.get("upstream_commit") != \
            "e2d50bb733e193607c44be84ad80ce2430ba1d01":
        raise ValueError("unexpected release inventory")
    entries = inventory.get("entries")
    if not isinstance(entries, list):
        raise ValueError("inventory entries missing")
    ids = [entry.get("id") for entry in entries]
    if any(not isinstance(value, str) for value in ids) or len(ids) != len(set(ids)):
        raise ValueError("inventory IDs are missing or duplicated")
    return inventory


def eligible_cells(inventory):
    cells = [
        entry for entry in inventory["entries"]
        if entry.get("kind") == "maven"
        and entry.get("status") == "active"
        and entry.get("classification") == "scheduled-maven"
        and "nightly" in entry.get("schedule_coverage", [])
    ]
    if not cells:
        raise ValueError("no active credential-free nightly Maven cells")
    return cells


def make_plan(pilot_cell="all", inventory=None):
    inventory = inventory or load_inventory()
    eligible = eligible_cells(inventory)
    by_id = {cell["id"]: cell for cell in eligible}
    if pilot_cell != "all" and pilot_cell not in by_id:
        raise ValueError(f"pilot cell is not a credential-free fixed inventory ID: {pilot_cell}")
    selected = list(by_id.values()) if pilot_cell == "all" else [by_id[pilot_cell]]
    all_ids = {cell["id"] for cell in eligible}
    exclusions = []
    for entry in inventory["entries"]:
        if entry.get("kind") == "maven" and entry["id"] not in all_ids:
            why = "cloud credentials required" if entry.get("classification") == \
                "cloud-credential-gated" else "not active in the nightly Maven matrix"
            exclusions.append({"id": entry["id"], "reason": why})
        elif entry.get("kind") != "maven":
            exclusions.append({
                "id": entry["id"],
                "reason": f"out of scope: {entry.get('kind')} / {entry.get('classification')}",
            })
    pilot_exclusions = []
    if pilot_cell != "all":
        pilot_exclusions = [
            {"id": cell["id"], "reason": "not selected by pilot input"}
            for cell in eligible if cell["id"] != pilot_cell
        ]
    return {
        "source_sha": SOURCE_SHA,
        "planned_ids": [cell["id"] for cell in selected],
        "cells": selected,
        "cleanup_cells": sorted(
            cell["id"] for cell in selected
            if CLEANUP_MODULES.intersection(cell["modules"])
        ),
        "excluded": exclusions + pilot_exclusions,
    }


def maven_commands(cell, workspace):
    modules = cell.get("modules")
    profile = cell.get("profile", "")
    if not isinstance(modules, list) or not modules or any(
        not isinstance(module, str) or not module or module.startswith("/")
        or ".." in Path(module).parts
        or re.fullmatch(r"[A-Za-z0-9._/-]+", module) is None
        for module in modules
    ):
        raise ValueError("unsafe or missing Maven module list")
    if not isinstance(profile, str) or any(c not in
            "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_,." for c in profile):
        raise ValueError("unsafe Maven profile")
    module_list = ",".join(modules)
    install = ["./mvnw", "clean", "install", *FAST_INSTALL, "-am", "-pl", module_list]
    test = ["./mvnw", "test", *TEST_ARGS, "-pl", module_list]
    if profile:
        test += ["-P", profile]
    commands = [
        {"phase": "install", "argv": install, "modules": []},
        {"phase": "normal", "argv": test, "modules": modules},
    ]
    if any("trino-hdfs" in module for module in modules):
        commands.append({
            "phase": "hdfs-isolated",
            "argv": [
                "./mvnw", "test", *TEST_ARGS, "-pl", ":trino-hdfs",
                "-P", "test-isolated-jvm-suites",
            ],
            "modules": ["lib/trino-hdfs"],
        })
    return commands


def verify_test_sources(workspace, modules):
    counts = {}
    for module in modules:
        module_path = Path(module)
        if module_path.is_absolute() or ".." in module_path.parts:
            raise ValueError("unsafe test source path")
        test_root = workspace / module_path / "src" / "test"
        count = sum(
            1 for path in test_root.rglob("*")
            if path.is_file() and path.suffix in {".java", ".kt", ".scala"}
        )
        if count == 0:
            raise ValueError(f"{module}: no checked-in test source; cannot require reports")
        counts[module] = count
    return counts


def zero_totals():
    return {key: 0 for key in COUNTERS}


def add_totals(left, right):
    return {key: left[key] + right[key] for key in COUNTERS}


def parse_report(path):
    root = ET.parse(path).getroot()
    suites = list(root) if root.tag == "testsuites" else [root]
    totals = zero_totals()
    for suite in suites:
        if suite.tag != "testsuite":
            continue
        cases = suite.findall("testcase")
        observed = {
            "tests": len(cases),
            "skipped": sum(case.find("skipped") is not None for case in cases),
            "failures": sum(case.find("failure") is not None for case in cases),
            "errors": sum(case.find("error") is not None for case in cases),
        }
        for key, value in observed.items():
            declared = suite.attrib.get(key)
            if declared is not None and int(declared) != value:
                raise ValueError(f"{path}: XML {key} total disagrees with testcase records")
        passed = observed["tests"] - observed["skipped"] - observed["failures"] - observed["errors"]
        if passed < 0:
            raise ValueError(f"{path}: inconsistent testcase outcome totals")
        totals = add_totals(totals, observed)
    if root.tag == "testsuites":
        for key, value in totals.items():
            declared = root.attrib.get(key)
            if declared is not None and int(declared) != value:
                raise ValueError(f"{path}: aggregate XML {key} total disagrees with suites")
    return totals


def collect_phase_reports(workspace, evidence, phase_name, modules):
    phase_dir = evidence / "phases" / phase_name
    module_data = {}
    phase_totals = zero_totals()
    errors = []
    for module in modules:
        module_path = Path(module)
        if module_path.is_absolute() or ".." in module_path.parts:
            raise ValueError("unsafe report path")
        source_dir = workspace / module_path / "target" / "surefire-reports"
        report_paths = []
        module_totals = zero_totals()
        for source in sorted(source_dir.glob("TEST-*.xml")):
            relative = Path("reports") / module_path / source.name
            destination = phase_dir / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            report_paths.append(str(Path("phases") / phase_name / relative))
            module_totals = add_totals(module_totals, parse_report(destination))
        if not report_paths:
            errors.append(f"{module}: no fresh Surefire XML reports")
        elif module_totals["tests"] == 0 or module_totals["tests"] == module_totals["skipped"]:
            errors.append(f"{module}: no executed testcases in reports")
        if module_totals["failures"] or module_totals["errors"]:
            errors.append(f"{module}: failures={module_totals['failures']} errors={module_totals['errors']}")
        module_data[module] = {"reports": report_paths, **module_totals}
        phase_totals = add_totals(phase_totals, module_totals)
    return module_data, phase_totals, errors


def verify_phase(artifact_dir, phase_name, phase, expected_modules):
    if (
        not isinstance(phase, dict)
        or phase.get("status") != "pass"
        or phase.get("exit_code") != 0
        or phase.get("reports_cleared") is not True
        or not isinstance(phase.get("modules"), dict)
        or set(phase.get("modules", {})) != set(expected_modules)
    ):
        raise ValueError(f"{phase_name}: missing phase success or required module coverage")
    total = zero_totals()
    listed_reports = []
    for module in expected_modules:
        record = phase["modules"][module]
        reports = record.get("reports")
        if not isinstance(reports, list) or not reports:
            raise ValueError(f"{phase_name}/{module}: no phase reports")
        module_total = zero_totals()
        for report in reports:
            relative = Path(report)
            prefix = Path("phases") / phase_name / "reports" / module
            if relative.is_absolute() or ".." in relative.parts or relative.parent != prefix:
                raise ValueError(f"{phase_name}/{module}: unsafe or misattributed report path")
            report_path = artifact_dir / relative
            if not report_path.is_file():
                raise ValueError(f"{phase_name}/{module}: uploaded report missing")
            module_total = add_totals(module_total, parse_report(report_path))
            listed_reports.append(str(relative))
        if module_total != {key: record.get(key) for key in COUNTERS}:
            raise ValueError(f"{phase_name}/{module}: parsed report totals disagree with status")
        if (
            module_total["tests"] <= module_total["skipped"]
            or module_total["failures"] > 0
            or module_total["errors"] > 0
        ):
            raise ValueError(f"{phase_name}/{module}: required tests absent or failures/errors present")
        total = add_totals(total, module_total)
    if phase.get("totals") != total:
        raise ValueError(f"{phase_name}: parsed phase totals disagree with status")
    report_root = artifact_dir / "phases" / phase_name / "reports"
    actual_reports = sorted(str(path.relative_to(artifact_dir))
                            for path in report_root.rglob("TEST-*.xml"))
    if sorted(listed_reports) != actual_reports:
        raise ValueError(f"{phase_name}: uploaded report set differs from phase ledger")
    return total


def clear_reports(workspace, modules):
    for module in modules:
        module_path = Path(module)
        if module_path.is_absolute() or ".." in module_path.parts:
            raise ValueError("unsafe report path")
        report_dir = workspace / module_path / "target" / "surefire-reports"
        if report_dir.exists():
            shutil.rmtree(report_dir)


def maven_environment(java_home, workspace, modules, parent=None):
    """Build the credential-free Maven environment, retaining only locale settings."""
    parent = os.environ if parent is None else parent
    env = {
        "PATH": f"{java_home}/bin:{os.defpath}",
        "JAVA_HOME": java_home,
        "HOME": str(Path.home()),
        "CI": "true",
        "CONTINUOUS_INTEGRATION": "true",
        "MAVEN_OPTS": "-Xmx512M -XX:+ExitOnOutOfMemoryError",
        "MAVEN_ARGS": f"--global-settings {workspace}/.mvn/settings-ci.xml",
        "MVNW_REPOURL": "https://maven-central.storage-download.googleapis.com/maven2",
        "TESTCONTAINERS_PULL_PAUSE_TIMEOUT": "600",
        "SEGMENT_DOWNLOAD_TIMEOUT_MINS": "5",
    }
    for name, value in parent.items():
        if (name == "LANG" or name.startswith("LC_")) and re.fullmatch(
            r"[A-Za-z0-9_.@-]*", value,
        ):
            env[name] = value
    if "TZ" in parent:
        env["TZ"] = parent["TZ"]
    if not any(name in env and env[name] for name in ("LANG", "LC_ALL", "LC_CTYPE")):
        env["LANG"] = "C.UTF-8"
    if "trino-web-ui" in " ".join(modules):
        bun_path = workspace / ".bun" / "bin"
        env["PATH"] = f"{bun_path}:{env['PATH']}"
    selected_locale = next(
        (env[name] for name in ("LC_ALL", "LC_CTYPE", "LANG") if env.get(name)),
        "C.UTF-8",
    )
    return env, selected_locale


def run_cell(cell_id, workspace, evidence_root, inventory=None):
    inventory = inventory or load_inventory()
    cell = next((cell for cell in eligible_cells(inventory) if cell["id"] == cell_id), None)
    if cell is None:
        raise ValueError(f"cell is not an eligible fixed inventory ID: {cell_id}")
    workspace = Path(workspace).resolve()
    evidence = Path(evidence_root) / cell_id
    evidence.mkdir(parents=True, exist_ok=True)
    status_path = evidence / "status.json"
    status = {"id": cell_id, "source_sha": SOURCE_SHA, "status": "not-run", "phases": {}}
    timeout = cell.get("upstream_matrix", {}).get("timeout-minutes", 30)
    if not isinstance(timeout, int) or timeout < 1:
        raise ValueError(f"invalid upstream timeout for {cell_id}")
    java_home = os.environ.get("JAVA_HOME")
    if not java_home:
        raise RuntimeError("JAVA_HOME is missing; set up the pinned Temurin before running a cell")
    env, selected_locale = maven_environment(java_home, workspace, cell["modules"])
    status["locale"] = selected_locale
    success = True
    try:
        commands = maven_commands(cell, workspace)
        status["test_sources"] = verify_test_sources(workspace, cell["modules"])
        for number, command in enumerate(commands, 1):
            phase_name = command["phase"]
            argv = command["argv"]
            phase_result = {
                "argv": argv,
                "exit_code": None,
                "log": f"{phase_name}.log",
            }
            status["phases"][phase_name] = phase_result
            if phase_name != "install":
                clear_reports(workspace, command["modules"])
            command_env = dict(env)
            command_env["MAVEN_OPTS"] = (
                "-Xmx3G -XX:+ExitOnOutOfMemoryError" if number == 1
                else "-Xmx512M -XX:+ExitOnOutOfMemoryError"
            )
            try:
                with (evidence / phase_result["log"]).open("wb") as log:
                    result = subprocess.run(
                        argv, cwd=workspace, env=command_env, stdout=log,
                        stderr=subprocess.STDOUT, check=False, timeout=timeout * 60,
                    )
                phase_result["exit_code"] = result.returncode
                if result.returncode:
                    success = False
            except subprocess.TimeoutExpired:
                phase_result["exit_code"] = "timeout"
                success = False
            if phase_name != "install":
                phase_result["reports_cleared"] = True
                module_data, totals, report_errors = collect_phase_reports(
                    workspace, evidence, phase_name, command["modules"],
                )
                phase_result["modules"] = module_data
                phase_result["totals"] = totals
                phase_result["report_errors"] = report_errors
                if report_errors:
                    success = False
            phase_result["status"] = (
                "pass" if phase_result["exit_code"] == 0
                and not phase_result.get("report_errors") else "fail"
            )
            if phase_result["status"] != "pass":
                success = False
                break
    except Exception as error:
        status["error"] = f"{type(error).__name__}: {error}"
        success = False
    status["status"] = "pass" if success else "fail"
    status_path.write_text(json.dumps(status, indent=2, sort_keys=True) + "\n")
    print(f"cell {cell_id}: {status['status']}")
    return 0 if success else 1


def verify_evidence(pilot_cell, evidence_root, inventory=None, job_result="success"):
    inventory = inventory or load_inventory()
    plan = make_plan(pilot_cell, inventory)
    cells_by_id = {cell["id"]: cell for cell in eligible_cells(inventory)}
    expected = plan["planned_ids"]
    root = Path(evidence_root)
    missing, failed, passed = [], [], []
    skips_by_cell = {}
    for cell_id in expected:
        # download-artifact extracts one matching artifact directly into path.
        # With multiple matches, it keeps each artifact in its artifact-name
        # subdirectory (unless merge-multiple is enabled).
        candidates = (
            root / f"484-maven-{cell_id}" / "status.json",
            root / cell_id / "status.json",
            root / "status.json",
        )
        existing = [candidate for candidate in candidates if candidate.is_file()]
        if len(existing) != 1:
            missing.append(cell_id)
            continue
        result_file = existing[0]
        try:
            result = json.loads(result_file.read_text())
        except (json.JSONDecodeError, OSError, UnicodeError):
            failed.append(cell_id)
            continue
        if not isinstance(result, dict):
            failed.append(cell_id)
            continue
        artifact_dir = result_file.parent
        cell = cells_by_id[cell_id]
        expected_commands = maven_commands(cell, Path("."))
        phases = result.get("phases", {})
        is_valid = isinstance(phases, dict) and (
            result.get("id") == cell_id
            and result.get("source_sha") == SOURCE_SHA
            and result.get("status") == "pass"
            and set(phases) == {command["phase"] for command in expected_commands}
            and isinstance(result.get("test_sources"), dict)
            and set(result.get("test_sources", {})) == set(cell["modules"])
            and all(isinstance(count, int) and count > 0
                    for count in result.get("test_sources", {}).values())
        )
        skipped = 0
        if is_valid:
            try:
                for command in expected_commands:
                    phase_name = command["phase"]
                    phase = phases[phase_name]
                    if not isinstance(phase, dict) or phase.get("argv") != command["argv"]:
                        raise ValueError(f"{phase_name}: recorded command differs from fixed upstream mapping")
                    if phase_name == "install":
                        if phase.get("status") != "pass" or phase.get("exit_code") != 0:
                            raise ValueError("install phase did not succeed")
                    else:
                        totals = verify_phase(
                            artifact_dir, phase_name, phase, command["modules"],
                        )
                        skipped += totals["skipped"]
            except (AttributeError, ET.ParseError, OSError, TypeError, ValueError):
                is_valid = False
        if not is_valid:
            failed.append(cell_id)
        else:
            passed.append(cell_id)
            skips_by_cell[cell_id] = skipped
    if job_result != "success":
        failed.append(f"matrix-job-{job_result}")
    summary = Path(os.environ.get("GITHUB_STEP_SUMMARY", "summary.md"))
    cloud_ids = [item["id"] for item in plan["excluded"]
                 if item["reason"] == "cloud credentials required"]
    unscheduled_ids = [item["id"] for item in plan["excluded"]
                       if item["reason"] == "not active in the nightly Maven matrix"]
    pilot_ids = [item["id"] for item in plan["excluded"]
                 if item["reason"] == "not selected by pilot input"]
    out_of_scope = [item["id"] for item in plan["excluded"]
                    if item["reason"].startswith("out of scope:")]
    lines = [
        "## Hosted 484 Maven candidate inventory",
        f"- Source commit: `{SOURCE_SHA}`",
        f"- Planned credential-free nightly Maven cells: {len(expected)}",
        f"- Passing evidence: {len(passed)}",
        f"- Reported skipped testcases (not counted as passes): {sum(skips_by_cell.values())}",
        f"- Missing evidence: {', '.join(missing) if missing else 'none'}",
        f"- Failed evidence: {', '.join(failed) if failed else 'none'}",
        f"- Cloud-credential-gated Maven cells excluded/not-run: {', '.join(cloud_ids) or 'none'} (not passes).",
        f"- Maven cells outside nightly schedule: {', '.join(unscheduled_ids) or 'none'} (not-run, not passes).",
        f"- Other Maven cells excluded by pilot: {', '.join(pilot_ids) or 'none'} (not-run, not passes).",
        f"- Product/other CI entries excluded from this Maven batch: "
        f"{', '.join(out_of_scope) or 'none'} (not passes).",
        "- This is a Maven candidate slice, not the complete hosted release gate.",
    ]
    summary.write_text("\n".join(lines) + "\n")
    if missing or failed:
        print(f"missing evidence: {missing}; failed evidence: {failed}", file=sys.stderr)
        return 1
    return 0


def main():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    plan_parser = subparsers.add_parser("plan")
    plan_parser.add_argument("--pilot-cell", default="all")
    run_parser = subparsers.add_parser("run-cell")
    run_parser.add_argument("--cell-id", required=True)
    run_parser.add_argument("--workspace", required=True)
    run_parser.add_argument("--evidence-root", default="cell-evidence")
    verify_parser = subparsers.add_parser("verify")
    verify_parser.add_argument("--pilot-cell", default="all")
    verify_parser.add_argument("--evidence-root", default="cell-evidence")
    verify_parser.add_argument("--job-result", default="success")
    args = parser.parse_args()
    if args.command == "plan":
        plan = make_plan(args.pilot_cell)
        print("matrix=" + json.dumps({
            "include": [
                {
                    "cell_id": cell["id"],
                    "timeout_minutes": cell.get("upstream_matrix", {}).get("timeout-minutes", 30),
                    "cleanup_node": bool(CLEANUP_MODULES.intersection(cell["modules"])),
                }
                for cell in plan["cells"]
            ]
        }, separators=(",", ":")))
        print(f"Planned {len(plan['cells'])} credential-free Maven cell(s); "
              f"excluded {len(plan['excluded'])} candidate(s).", file=sys.stderr)
        return 0
    if args.command == "run-cell":
        return run_cell(args.cell_id, args.workspace, args.evidence_root)
    return verify_evidence(args.pilot_cell, args.evidence_root, job_result=args.job_result)


if __name__ == "__main__":
    sys.exit(main())
