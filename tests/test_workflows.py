"""Catch workflow syntax errors before GitHub does."""
from pathlib import Path

import yaml

WF = Path(__file__).resolve().parent.parent / ".github" / "workflows"


def test_workflows_are_valid_yaml_with_jobs():
    for f in WF.glob("*.yml"):
        doc = yaml.safe_load(f.read_text())
        assert doc.get("jobs"), f"{f.name} has no jobs"
        assert True in doc or "on" in doc, f"{f.name} has no triggers"  # YAML 1.1 parses `on` as True


def test_issue_requests_restricted_to_owner():
    doc = yaml.safe_load((WF / "radar.yml").read_text())
    assert "author_association == 'OWNER'" in doc["jobs"]["plan"]["if"]
