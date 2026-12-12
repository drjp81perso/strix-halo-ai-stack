#!/usr/bin/env python3
"""Calculate model lifecycle state and eligible adjacent transitions."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
import yaml

FLOW = ("candidate", "resolved", "installed", "qualified", "active")


@dataclass(frozen=True)
class Evidence:
    registered: bool
    resolvable: bool
    resolved: bool
    installed: bool
    qualified: bool
    enabled: bool
    exposed: bool
    has_runtime: bool
    has_test: bool
    promotion_stage: str = ""
    error: str = ""


@dataclass(frozen=True)
class Transition:
    name: str
    target: str
    destructive: bool = False


def load_yaml(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return default
    return yaml.safe_load(path.read_text()) or default


def calculate(evidence: Evidence) -> str:
    """Return the highest valid state or error for inconsistent evidence."""
    if evidence.error:
        return "error"
    if not evidence.registered:
        return "not-added"
    if not evidence.resolvable and not evidence.resolved:
        return "error"
    if evidence.exposed and not evidence.enabled:
        return "error"
    if evidence.enabled and not (evidence.installed and evidence.qualified and evidence.has_runtime):
        return "error"
    if evidence.exposed:
        return "active"
    if evidence.qualified:
        return "qualified" if evidence.installed and evidence.has_runtime and evidence.has_test else "error"
    if evidence.installed:
        return "installed" if evidence.resolved else "error"
    if evidence.resolved:
        return "resolved"
    return "candidate"


def transitions(state: str, evidence: Evidence) -> tuple[Transition, ...]:
    """Return only eligible adjacent lifecycle transitions."""
    if state == "candidate":
        return (Transition("Resolve", "resolved"),)
    if state == "resolved":
        return (
            Transition("Install", "installed"),
            Transition("Return to candidate", "candidate", destructive=True),
        )
    if state == "installed":
        return (Transition("Test", "qualified"),) if evidence.has_runtime and evidence.has_test else ()
    if state == "qualified":
        return (
            Transition("Promote", "active"),
            Transition("Test again", "qualified"),
        ) if evidence.has_runtime and evidence.has_test else ()
    if state == "active":
        values = []
        if evidence.promotion_stage != "exposed":
            values.append(Transition("Finish promotion", "active"))
        values.extend((
            Transition("Use", "active"),
            Transition("Tune", "active"),
            Transition("Diagnose context reuse", "active"),
            Transition("Demote", "qualified", destructive=True),
        ))
        return tuple(values)
    if state == "error":
        return (
            Transition("Repair", "candidate"),
            Transition("Reset to candidate", "candidate", destructive=True),
        )
    return ()


def next_action(state: str, evidence: Evidence) -> str:
    values = transitions(state, evidence)
    return values[0].name if values else "Details"


def evidence_for(root: Path, model: dict[str, Any]) -> Evidence:
    """Read lifecycle evidence for one registry model."""
    model_id = model["id"]
    locks = load_yaml(root / "registry/models.lock.yaml", {"models": {}}).get("models", {})
    installed = load_yaml(root / "state/models-installed.yaml", {"models": {}}).get("models", {})
    qualifications = load_yaml(root / "state/model-qualifications.yaml", {"models": {}}).get("models", {})
    promotions = load_yaml(root / "state/model-promotions.yaml", {"models": {}}).get("models", {})
    tests = load_yaml(root / "tests/models.yaml", {"tests": {}}).get("tests", {})
    config = load_yaml(root / "config/llama-swap.yaml", {"models": {}}).get("models", {})
    lock = locks.get(model_id)
    installation = installed.get(model_id)
    qualification = qualifications.get(model_id, {})
    qualification_error = ""
    if qualification and qualification.get("passed") is False:
        failure = qualification.get("failure") or "qualification-failed"
        qualification_error = str(failure)
    resolved = bool(lock and lock.get("files") and lock.get("primary_file"))
    verified = bool(installation and installation.get("status") == "verified")
    acquisition = model.get("acquisition", {})
    exact = list(model.get("files", []))
    resolvable = bool(
        (exact and all("*" not in str(item) and "?" not in str(item) for item in exact))
        or str(acquisition.get("format", "")).lower() == "gguf"
    )
    return Evidence(
        registered=True,
        resolvable=resolvable,
        resolved=resolved,
        installed=verified,
        qualified=bool(qualification.get("passed")),
        enabled=bool(model.get("enabled")),
        exposed=model_id in config,
        has_runtime=bool(model.get("runtime_definition")),
        has_test=model_id in tests,
        promotion_stage=str(promotions.get(model_id, {}).get("stage", "")),
        error=qualification_error,
    )
