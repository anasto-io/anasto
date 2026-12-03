#!/usr/bin/env python3
"""Plan and execute one credential-free Maven cell from the release inventory."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

INVENTORY = Path(__file__).with_name("inventory.json")
SOURCE_SHA = "540b9167b32987eb1dec1b1411a24240ce2a1109"
FAST_INSTALL = [
    "-B", "-V", "-T", "1C", "-DskipTests", "-Dmaven.source.skip=true",
    "-Dair.check.skip-all",
]
TEST_ARGS = [
    "-B", "-Dmaven.source.skip=true", "-Dair.check.skip-all", "--fail-at-end",
]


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
        "excluded": exclusions + pilot_exclusions,
    }


def maven_commands(cell, workspace):
    modules = cell.get("modules")
    profile = cell.get("profile", "")
    if not isinstance(modules, list) or not modules or any(
        not isinstance(module, str) or not module or module.startswith("/")
        or ".." in Path(module).parts for module in modules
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
    commands = [install, test]
    if any("trino-hdfs" in module for module in modules):
        commands.append([
            "./mvnw", "test", *TEST_ARGS, "-pl", ":trino-hdfs",
            "-P", "test-isolated-jvm-suites",
        ])
    return commands


def run_cell(cell_id, workspace, evidence_root, inventory=None):
    inventory = inventory or load_inventory()
    cell = next((cell for cell in eligible_cells(inventory) if cell["id"] == cell_id), None)
    if cell is None:
        raise ValueError(f"cell is not an eligible fixed inventory ID: {cell_id}")
    workspace = Path(workspace).resolve()
    evidence = Path(evidence_root) / cell_id
    evidence.mkdir(parents=True, exist_ok=True)
    status_path = evidence / "status.json"
    status = {"id": cell_id, "source_sha": SOURCE_SHA, "status": "not-run", "commands": []}
    timeout = cell.get("upstream_matrix", {}).get("timeout-minutes", 30)
    if not isinstance(timeout, int) or timeout < 1:
        raise ValueError(f"invalid upstream timeout for {cell_id}")
    java_home = os.environ.get("JAVA_HOME")
    if not java_home:
        raise RuntimeError("JAVA_HOME is missing; set up the pinned Temurin before running a cell")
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
    if "trino-web-ui" in " ".join(cell["modules"]):
        bun_path = workspace / ".bun" / "bin"
        env["PATH"] = f"{bun_path}:{env['PATH']}"
    success = True
    try:
        for number, command in enumerate(maven_commands(cell, workspace), 1):
            log_path = evidence / f"maven-{number}.log"
            entry = {"argv": command, "log": log_path.name, "exit_code": None}
            status["commands"].append(entry)
            command_env = dict(env)
            command_env["MAVEN_OPTS"] = (
                "-Xmx3G -XX:+ExitOnOutOfMemoryError" if number == 1
                else "-Xmx512M -XX:+ExitOnOutOfMemoryError"
            )
            try:
                with log_path.open("wb") as log:
                    result = subprocess.run(
                        command, cwd=workspace, env=command_env, stdout=log,
                        stderr=subprocess.STDOUT, check=False, timeout=timeout * 60,
                    )
                entry["exit_code"] = result.returncode
                if result.returncode:
                    success = False
                    break
            except subprocess.TimeoutExpired:
                entry["exit_code"] = "timeout"
                success = False
                break
        reports = []
        for module in cell["modules"]:
            module_path = Path(module)
            if module_path.is_absolute() or ".." in module_path.parts:
                raise ValueError("unsafe report path")
            report_dir = workspace / module_path / "target" / "surefire-reports"
            for source in sorted(report_dir.glob("TEST-*.xml")):
                destination = evidence / "reports" / module_path / source.name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
                reports.append(destination)
        executed = 0
        if reports:
            for report in reports:
                root = ET.parse(report).getroot()
                executed += int(root.attrib.get("tests", "0")) - int(root.attrib.get("skipped", "0"))
        status["reports"] = [str(path.relative_to(evidence)) for path in reports]
        status["executed_testcases"] = executed
        if not reports or executed <= 0:
            status["report_error"] = "required non-empty Surefire reports were not produced"
            success = False
    except Exception as error:
        status["error"] = f"{type(error).__name__}: {error}"
        success = False
    status["status"] = "pass" if success else "fail"
    status_path.write_text(json.dumps(status, indent=2, sort_keys=True) + "\n")
    print(f"cell {cell_id}: {status['status']}")
    return 0 if success else 1


def verify_evidence(pilot_cell, evidence_root, inventory=None, job_result="success"):
    plan = make_plan(pilot_cell, inventory)
    expected = plan["planned_ids"]
    root = Path(evidence_root)
    missing, failed, passed = [], [], []
    for cell_id in expected:
        result_file = root / f"484-maven-{cell_id}" / "status.json"
        if not result_file.is_file():
            result_file = root / cell_id / "status.json"
        if not result_file.is_file():
            missing.append(cell_id)
            continue
        try:
            result = json.loads(result_file.read_text())
        except (json.JSONDecodeError, OSError):
            failed.append(cell_id)
            continue
        artifact_dir = result_file.parent
        reports = result.get("reports")
        report_count = 0
        reports_present = isinstance(reports, list) and bool(reports)
        if reports_present:
            try:
                for report in reports:
                    relative = Path(report)
                    if relative.is_absolute() or ".." in relative.parts:
                        reports_present = False
                        break
                    report_path = artifact_dir / relative
                    if not report_path.is_file():
                        reports_present = False
                        break
                    root_node = ET.parse(report_path).getroot()
                    report_count += int(root_node.attrib.get("tests", "0")) - int(
                        root_node.attrib.get("skipped", "0")
                    )
            except (ET.ParseError, OSError, TypeError, ValueError):
                reports_present = False
        if (
            result.get("id") != cell_id
            or result.get("source_sha") != SOURCE_SHA
            or result.get("status") != "pass"
            or not isinstance(result.get("executed_testcases"), int)
            or result["executed_testcases"] <= 0
            or not reports_present
            or report_count <= 0
        ):
            failed.append(cell_id)
        else:
            passed.append(cell_id)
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
