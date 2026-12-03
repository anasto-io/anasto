#!/usr/bin/env python3
"""Generate a release-484 test inventory from its pinned upstream CI sources."""

import argparse
import ast
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile

COMMIT = "e2d50bb733e193607c44be84ad80ce2430ba1d01"
TAG = "484"
SCRIPT_SCHEDULE = ".github/bin/build-matrix-schedule-aware.py"
SCRIPT_PRODUCT = ".github/bin/build-pt-matrix.py"
CONFIG = ".github/schedule-config.yml"
WORKFLOW = ".github/workflows/ci.yml"
PRODUCT_DIR = "testing/trino-product-tests/src/test/java/io/trino/tests/product/suite"


def run(args, *, cwd=None, data=None, timeout=30):
    env = {"PATH": os.defpath, "LC_ALL": "C", "LANG": "C", "HOME": "/nonexistent"}
    return subprocess.run(args, cwd=cwd, input=data, text=True, capture_output=True,
                          check=True, timeout=timeout, env=env)


def run_binary(args, *, cwd=None, timeout=30):
    env = {"PATH": os.defpath, "LC_ALL": "C", "LANG": "C", "HOME": "/nonexistent"}
    return subprocess.run(args, cwd=cwd, capture_output=True, check=True,
                          timeout=timeout, env=env).stdout


def validate_manifest(manifest):
    entries = manifest.get("entries")
    if not isinstance(entries, list) or not entries:
        raise ValueError("manifest entries must be a non-empty list")
    ids = [entry.get("id") for entry in entries]
    if any(not isinstance(value, str) or not value for value in ids):
        raise ValueError("every entry must have a stable non-empty id")
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate inventory id")
    for entry in entries:
        if not entry.get("classification") or not entry.get("kind"):
            raise ValueError(f"unclassified entry: {entry['id']}")
        if entry.get("status") not in {"active", "disabled"}:
            raise ValueError(f"invalid status: {entry['id']}")


def archive_sources(repo, dest):
    files = [SCRIPT_SCHEDULE, SCRIPT_PRODUCT, CONFIG, WORKFLOW]
    script = run(["git", "show", f"{COMMIT}:{SCRIPT_PRODUCT}"], cwd=repo).stdout
    tree = ast.parse(script)
    mapping = next(node.value for node in tree.body
                   if isinstance(node, ast.Assign)
                   and any(isinstance(target, ast.Name) and target.id == "MODULE_TO_SUITES"
                           for target in node.targets))
    modules = [key.value for key in mapping.keys if isinstance(key, ast.Constant)]
    files.extend(f"{module}/pom.xml" for module in modules)
    files.append(PRODUCT_DIR)
    archived = run_binary(["git", "archive", "--format=tar", COMMIT, *files], cwd=repo)
    with tarfile.open(fileobj=io.BytesIO(archived), mode="r:") as tar:
        tar.extractall(dest, filter="data")


def matrix_items(matrix):
    if matrix == {}:
        return []
    if not isinstance(matrix, dict) or not isinstance(matrix.get("include"), list):
        raise ValueError("upstream generator returned malformed matrix")
    return matrix["include"]


def line_ref(path, line):
    return f"{path}#L{line}"


def generate(repo):
    check = run(["git", "rev-parse", f"{TAG}^{{commit}}"], cwd=repo).stdout.strip()
    if check != COMMIT:
        raise ValueError(f"tag {TAG} peels to {check}, expected {COMMIT}")
    with tempfile.TemporaryDirectory(prefix="anasto-484-ci-") as tmp:
        stage = Path(tmp)
        archive_sources(repo, stage)
        empty = stage / "empty-impacted.txt"
        empty.write_text("")
        schedule_matrices = []
        for schedule in ("0 0 * * *", "0 0 * * 1"):
            result = run([
                os.environ["PYTHON"], SCRIPT_SCHEDULE, "build-matrix",
                "--schedule-config", CONFIG, "--impacted", str(empty),
                "--event-name", "schedule", "--event-schedule", schedule,
            ], cwd=stage, timeout=60)
            schedule_matrices.append(matrix_items(json.loads(result.stdout)))
        maven = {}
        for matrix in schedule_matrices:
            for item in matrix:
                maven[json.dumps(item, sort_keys=True)] = item
        product = json.loads(run([os.environ["PYTHON"], SCRIPT_PRODUCT, "-v"],
                                 cwd=stage, timeout=60).stdout)["include"]

        import yaml
        workflow = yaml.safe_load((stage / WORKFLOW).read_text())
        jobs = workflow["jobs"]
        schedule_config = yaml.safe_load((stage / CONFIG).read_text())
        cloud_profiles = {item.get("profile") for item in schedule_config
                          if item.get("profile") and "cloud" in item["profile"]}
        config_text = (stage / CONFIG).read_text().splitlines()
        entries = []
        for item in sorted(maven.values(), key=lambda i: json.dumps(i, sort_keys=True)):
            modules = item.get("modules", [])
            if isinstance(modules, str):
                modules = modules.split(",")
            profile = item.get("profile", "")
            # Redshift's fte-tests profile is included in the upstream secret-gated
            # Redshift step even though its profile name does not contain "cloud".
            cloud = profile in cloud_profiles or (
                profile == "fte-tests" and "plugin/trino-redshift" in modules
            )
            fields = {"modules": modules, "profile": profile}
            config_refs = [
                line_ref(CONFIG, number)
                for number, line in enumerate(config_text, 1)
                if all(module in line for module in modules) and (not profile or profile in line)
            ]
            entries.append({
                "id": "maven-" + hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()[:12],
                "kind": "maven",
                "name": item.get("name") or f"test ({', '.join(modules + ([profile] if profile else []))})",
                **fields,
                "classification": "cloud-credential-gated" if cloud else "scheduled-maven",
                "status": "active",
                "upstream_matrix": {
                    key: value for key, value in item.items()
                    if key not in {"modules", "profile", "name"}
                },
                "sources": config_refs + ([WORKFLOW] if cloud or not config_refs else []),
                **({"credential_evidence": [
                    f"{WORKFLOW}#L597-L813 (test job's profile-specific secret guards and secret-backed env)"
                ]} if cloud else {}),
                "schedule_coverage": [
                    label for label, matrix in zip(("nightly", "weekly"), schedule_matrices)
                    if item in matrix
                ],
            })
        disabled = {"SuiteSnowflake"}
        for item in product:
            suite = item["suite"]
            entries.append({
                "id": "product-" + suite.removeprefix("Suite").lower(),
                "kind": "product-suite", "name": suite, "suite": suite,
                "classification": "product-suite", "status": "active",
                "sources": [SCRIPT_PRODUCT, WORKFLOW],
            })
        entries.append({
            "id": "product-snowflake-disabled", "kind": "product-suite",
            "name": "SuiteSnowflake", "suite": "SuiteSnowflake",
            "classification": "disabled-upstream", "status": "disabled",
            "sources": [SCRIPT_PRODUCT],
        })
        test_jobs = {"test", "pt", "test-jdbc-compatibility", "test-other-modules"}
        for name in sorted(jobs):
            if name in {"test", "pt"}:
                continue
            entries.append({
                "id": "job-" + name, "kind": "workflow-job", "name": name,
                "classification": "other-test-job" if name in test_jobs else "ci-support-job",
                "status": "active", "sources": [WORKFLOW],
            })
        manifest = {
            "schema_version": 1,
            "release": "484",
            "upstream_commit": COMMIT,
            "inputs": {
                "maven_generator": SCRIPT_SCHEDULE,
                "product_generator": SCRIPT_PRODUCT,
                "workflow": WORKFLOW,
                "schedule_config": CONFIG,
                "yaml_dependency": "PyYAML==6.0.3",
            },
            "entries": entries,
        }
    validate_manifest(manifest)
    return manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument("--output", type=Path, default=Path(__file__).with_name("inventory.json"))
    args = parser.parse_args()
    os.environ["PYTHON"] = str(Path(os.sys.executable))
    output = json.dumps(generate(args.repo), indent=2, sort_keys=True) + "\n"
    args.output.write_text(output)


if __name__ == "__main__":
    main()
