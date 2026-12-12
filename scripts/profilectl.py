#!/usr/bin/env python3
"""Analyze hardware and create, apply, or verify local hardware profiles."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional
import argparse
import datetime
import glob
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PROFILES = ROOT / "profiles"
ENV_PATH = ROOT / ".env"


def read_text(path: Path) -> str:
    try:
        return path.read_text().strip()
    except (OSError, UnicodeError):
        return ""


def meminfo(path=Path("/proc/meminfo")) -> dict[str, int]:
    """Read Linux memory values as bytes."""
    values = {}
    for line in read_text(path).splitlines():
        if ":" not in line:
            continue
        key, raw = line.split(":", 1)
        match = re.search(r"(\d+)", raw)
        if match:
            values[key] = int(match.group(1)) * 1024
    return values


def cgroup_limit(paths: Optional[list[Path]] = None) -> Optional[int]:
    """Read the smallest finite cgroup memory limit."""
    paths = paths or [
        Path("/sys/fs/cgroup/memory.max"),
        Path("/sys/fs/cgroup/memory/memory.limit_in_bytes"),
    ]
    limits = []
    for path in paths:
        value = read_text(path)
        if value and value != "max" and value.isdigit():
            number = int(value)
            if number < 2 ** 60:
                limits.append(number)
    return min(limits) if limits else None


def sysfs_bytes(pattern: str) -> list[dict[str, Any]]:
    rows = []
    for name in glob.glob(pattern):
        value = read_text(Path(name))
        if value.isdigit():
            rows.append({"path": name, "bytes": int(value)})
    return rows


def run(command: list[str], timeout=30) -> tuple[int, str]:
    try:
        result = subprocess.run(
            command, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout,
        )
        return result.returncode, result.stdout
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, str(error)


def parse_vulkan_heaps(text: str) -> list[int]:
    """Read heap sizes from common vulkaninfo formats."""
    values = []
    for line in text.splitlines():
        if "heap" not in line.lower() and "size" not in line.lower():
            continue
        match = re.search(r"size\s*=\s*(\d+)", line, re.I)
        if match:
            values.append(int(match.group(1)))
            continue
        match = re.search(r"([0-9.]+)\s*(GiB|MiB)", line, re.I)
        if match:
            multiplier = 1024 ** 3 if match.group(2).lower() == "gib" else 1024 ** 2
            values.append(int(float(match.group(1)) * multiplier))
    return values


def detect(command_runner: Callable = run) -> dict[str, Any]:
    """Collect host, Vulkan, AMD GTT, storage, and kernel evidence."""
    memory = meminfo()
    cgroup = cgroup_limit()
    _, vulkan = command_runner(["vulkaninfo", "--summary"])
    heaps = parse_vulkan_heaps(vulkan)
    if not heaps:
        _, vulkan = command_runner(["vulkaninfo"])
        heaps = parse_vulkan_heaps(vulkan)
    _, devices = command_runner([
        "docker", "compose", "run", "--rm", "--entrypoint", "llama-server",
        "gateway", "--list-devices",
    ], timeout=120)
    model_dir = environment_values(ENV_PATH).get("MODEL_DIR", str(ROOT / "models"))
    storage_path = Path(model_dir)
    while not storage_path.exists() and storage_path != storage_path.parent:
        storage_path = storage_path.parent
    usage = shutil.disk_usage(storage_path)
    gtt_total = sysfs_bytes("/sys/class/drm/card*/device/mem_info_gtt_total")
    gtt_used = sysfs_bytes("/sys/class/drm/card*/device/mem_info_gtt_used")
    evidence = {
        "measured_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "hostname": socket.gethostname(),
        "kernel": os.uname().release,
        "cmdline": read_text(Path("/proc/cmdline")),
        "physical_bytes": memory.get("MemTotal", 0),
        "available_bytes": memory.get("MemAvailable", 0),
        "cgroup_limit_bytes": cgroup,
        "vulkan_heap_bytes": heaps,
        "vulkan_max_heap_bytes": max(heaps) if heaps else None,
        "gtt_total": gtt_total,
        "gtt_used": gtt_used,
        "llama_devices": devices[-12000:],
        "model_storage_path": str(storage_path),
        "model_storage_free_bytes": usage.free,
    }
    evidence["fingerprint"] = fingerprint(evidence)
    return evidence


def fingerprint(evidence: dict[str, Any]) -> str:
    stable = {
        "hostname": evidence.get("hostname"),
        "kernel": evidence.get("kernel"),
        "cmdline": evidence.get("cmdline"),
        "physical_bytes": evidence.get("physical_bytes"),
        "cgroup_limit_bytes": evidence.get("cgroup_limit_bytes"),
        "vulkan_heap_bytes": evidence.get("vulkan_heap_bytes"),
        "gtt_total": evidence.get("gtt_total"),
        "llama_devices": evidence.get("llama_devices"),
    }
    return hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()


def gib(value: Optional[int]) -> float:
    return (value or 0) / 1024 ** 3


def kernel_mapping_gib(cmdline: str) -> Optional[float]:
    """Estimate AMD TTM mapping from pages_limit when measured Vulkan data is absent."""
    match = re.search(r"amdttm\.pages_limit=(\d+)", cmdline)
    if not match:
        return None
    return int(match.group(1)) * os.sysconf("SC_PAGE_SIZE") / 1024 ** 3


def infer_physical_gib(visible: float, ttm: Optional[float]) -> int:
    """Infer installed unified memory from the visible and TTM partitions."""
    combined = visible + (ttm or 0)
    standards = (8, 16, 24, 32, 48, 64, 96, 128, 192, 256)
    if ttm and combined > visible * 1.5:
        return min(standards, key=lambda value: abs(value - combined))
    return max(1, round(visible))


def recommend(
    evidence: dict[str, Any],
    physical_override: Optional[float] = None,
    gpu_override: Optional[float] = None,
) -> dict[str, Any]:
    """Create profile values from measured unified-memory evidence."""
    os_visible = max(1.0, gib(evidence.get("physical_bytes")))
    cgroup = evidence.get("cgroup_limit_bytes")
    visible = max(1.0, gib(cgroup or evidence.get("physical_bytes")))
    vulkan = gib(evidence.get("vulkan_max_heap_bytes")) or None
    ttm = kernel_mapping_gib(evidence.get("cmdline", ""))
    physical = int(physical_override or infer_physical_gib(os_visible, ttm))
    mapping = float(gpu_override or max(value for value in (vulkan, ttm) if value is not None)) if (gpu_override or vulkan or ttm) else None
    warnings = []
    if not mapping:
        mapping = min(physical, 8)
        warnings.append("Vulkan and AMD TTM capacity were not measured. A conservative fallback was used.")
    if ttm and vulkan and ttm > vulkan * 1.1:
        warnings.append("The AMD TTM ceiling is larger than the reported Vulkan heap. Verify with a model load test.")
    device_reserve_gib = 4 if mapping >= 32 else 2
    runtime_headroom_gib = 4 if mapping >= 32 else 2
    artifact_budget = max(1, int(mapping - device_reserve_gib - runtime_headroom_gib))
    host_reserve = max(4, min(20, int(visible * 0.25)))
    light_reserve = max(3, min(host_reserve, int(visible * 0.20)))
    device_reserve = device_reserve_gib * 1024
    context = 524288
    warnings.append("Context capacity is a workload requirement. A load test must verify the required floor.")
    return {
        "PHYSICAL_RAM_GIB": physical,
        "OS_VISIBLE_RAM_GIB": round(os_visible, 1),
        "CONTAINER_VISIBLE_RAM_GIB": round(visible, 1),
        "VULKAN_HEAP_GIB": round(vulkan, 1) if vulkan else 0,
        "AMD_TTM_MAPPING_GIB": round(ttm, 1) if ttm else 0,
        "GPU_MAPPABLE_GIB": round(mapping, 1),
        "MODEL_ARTIFACT_BUDGET_GIB": artifact_budget,
        "HEAVY_HOST_RESERVE_GB": host_reserve,
        "LIGHT_HOST_RESERVE_GB": light_reserve,
        "HEAVY_MAX_CURRENT_GTT_GB": 4 if mapping >= 24 else 1,
        "LIGHT_MAX_CURRENT_GTT_GB": 8 if mapping >= 24 else 1,
        "TTS_MAX_CURRENT_GTT_GB": 12 if mapping >= 24 else 1,
        "GPU_FIT_TARGET_MIB": device_reserve,
        "MIN_FIT_CONTEXT": context,
        "LLM_DEFAULT_CONTEXT_SIZE": 1048576,
        "LLM_DEFAULT_FIT_CONTEXT": context,
        "GLOBAL_CONCURRENCY_LIMIT": 4,
        "warnings": warnings,
    }


def environment_values(path: Path) -> dict[str, str]:
    values = {}
    if path.exists():
        for raw in path.read_text().splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key] = value.strip().strip('"').strip("'")
    return values


def write_profile(path: Path, values: dict[str, Any]) -> None:
    keys = [key for key in values if key != "warnings"]
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Generated by profilectl. Review measured values before use."]
    lines.extend(f"{key}={values[key]}" for key in keys)
    path.write_text("\n".join(lines) + "\n")


def update_env(path: Path, updates: dict[str, Any]) -> None:
    lines = path.read_text().splitlines() if path.exists() else []
    remaining = {key: str(value) for key, value in updates.items()}
    output = []
    for raw in lines:
        if "=" in raw and not raw.lstrip().startswith("#"):
            key = raw.split("=", 1)[0].strip()
            if key in remaining:
                output.append(f"{key}={remaining.pop(key)}")
                continue
        output.append(raw)
    output.extend(f"{key}={value}" for key, value in remaining.items())
    path.write_text("\n".join(output) + "\n")


def validate_profile_values(values: dict[str, str]) -> None:
    """Validate only hardware-profile data and relationships."""
    integer_keys = (
        "PHYSICAL_RAM_GIB", "HEAVY_HOST_RESERVE_GB", "LIGHT_HOST_RESERVE_GB",
        "HEAVY_MAX_CURRENT_GTT_GB", "LIGHT_MAX_CURRENT_GTT_GB",
        "TTS_MAX_CURRENT_GTT_GB", "GPU_FIT_TARGET_MIB", "MIN_FIT_CONTEXT",
        "GLOBAL_CONCURRENCY_LIMIT", "MODEL_ARTIFACT_BUDGET_GIB",
    )
    for key in integer_keys:
        if key in values and not str(values[key]).isdigit():
            raise ValueError(f"{key} must be an integer")
    gpu = float(values.get("GPU_MAPPABLE_GIB", 0))
    budget = float(values.get("MODEL_ARTIFACT_BUDGET_GIB", 0))
    if gpu <= 0:
        raise ValueError("GPU_MAPPABLE_GIB must be greater than zero")
    if budget <= 0 or budget >= gpu:
        raise ValueError("MODEL_ARTIFACT_BUDGET_GIB must be less than GPU_MAPPABLE_GIB")
    if "HEAVY_HOST_RESERVE_GB" in values:
        heavy = int(values["HEAVY_HOST_RESERVE_GB"])
        visible = float(values.get("CONTAINER_VISIBLE_RAM_GIB", values.get("PHYSICAL_RAM_GIB", 0)))
        if visible and (heavy <= 0 or heavy >= visible):
            raise ValueError("HEAVY_HOST_RESERVE_GB must be less than visible host memory")


def apply(profile: Path, env_path: Path = ENV_PATH, validate=True) -> Path:
    """Apply profile data without coupling to unrelated registry validation."""
    values = environment_values(profile)
    validate_profile_values(values)
    backup = env_path.with_name(env_path.name + ".backup." + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
    if env_path.exists():
        shutil.copy2(env_path, backup)
    updates = dict(values)
    try:
        relative = profile.relative_to(ROOT)
    except ValueError:
        relative = profile
    updates["HARDWARE_PROFILE"] = str(relative)
    update_env(env_path, updates)
    if validate:
        # Preflight validates the applied environment and hardware access.
        # Full repository validation can fail for unrelated model-registry state.
        result = subprocess.run(["./scripts/preflight"], cwd=ROOT)
        if result.returncode != 0:
            if backup.exists():
                shutil.copy2(backup, env_path)
            raise RuntimeError("Profile preflight failed. The previous .env file was restored.")
        # Check that profile values survived the environment update.
        applied = environment_values(env_path)
        validate_profile_values(applied)
    return backup


def profile_paths(name: str) -> tuple[Path, Path]:
    safe = re.sub(r"[^a-zA-Z0-9_.-]+", "-", name).strip("-")
    return PROFILES / f"{safe}.env", PROFILES / f"{safe}.report.json"


def build_parser() -> argparse.ArgumentParser:
    """Create the profile command parser."""
    parser = argparse.ArgumentParser(description="Analyze and maintain hardware profiles")
    sub = parser.add_subparsers(dest="command", required=True)
    analyze = sub.add_parser("analyze")
    analyze.add_argument("--name", default=f"local-{socket.gethostname()}")
    analyze.add_argument("--write", action="store_true")
    analyze.add_argument("--json", action="store_true")
    analyze.add_argument("--physical-ram-gib", type=float)
    analyze.add_argument("--gpu-mappable-gib", type=float)
    create = sub.add_parser("create")
    create.add_argument("--name", default=f"local-{socket.gethostname()}")
    create.add_argument("--apply", action="store_true")
    create.add_argument("--physical-ram-gib", type=float)
    create.add_argument("--gpu-mappable-gib", type=float)
    apply_cmd = sub.add_parser("apply")
    apply_cmd.add_argument("profile", type=Path)
    verify = sub.add_parser("verify")
    verify.add_argument("profile", type=Path)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)

    if args.command in ("analyze", "create"):
        evidence = detect()
        values = recommend(
            evidence,
            physical_override=args.physical_ram_gib,
            gpu_override=args.gpu_mappable_gib,
        )
        profile, report = profile_paths(args.name)
        output = {"evidence": evidence, "recommendation": values, "profile": str(profile)}
        if args.command == "create" or args.write:
            write_profile(profile, values)
            report.write_text(json.dumps(output, indent=2))
            print("CREATED", profile)
            print("REPORT", report)
        if args.command == "create" and args.apply:
            backup = apply(profile)
            print("APPLIED", profile)
            print("BACKUP", backup)
        if getattr(args, "json", False):
            print(json.dumps(output, indent=2))
        elif args.command == "analyze" and not getattr(args, "write", False):
            for key, value in values.items():
                if key != "warnings":
                    print(f"{key:<30} {value}")
            for warning in values["warnings"]:
                print("WARNING", warning)
    elif args.command == "apply":
        backup = apply(args.profile)
        print("APPLIED", args.profile)
        print("BACKUP", backup)
    elif args.command == "verify":
        report_path = args.profile.with_suffix(".report.json")
        if not report_path.exists():
            print("PROFILE_STATUS unknown: report file is missing")
            return 1
        report = json.loads(report_path.read_text())
        current = detect()
        expected = report.get("evidence", {}).get("fingerprint")
        status = "current" if expected == current.get("fingerprint") else "review-required"
        print("PROFILE_STATUS", status)
        return 0 if status == "current" else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
