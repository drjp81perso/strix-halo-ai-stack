#!/usr/bin/env python3
"""
Registry management CLI for model lifecycle operations.

Usage:
    ./scripts/registry.py list [--track TRACK]          # List models
    ./scripts/registry.py show MODEL_ID                  # Show model details
    ./scripts/registry.py add MODEL_ID [OPTIONS]         # Add a new model
    ./scripts/registry.py promote MODEL_ID               # Promote to active
    ./scripts/registry.py demote MODEL_ID                # Demote from active
    ./scripts/registry.py remove MODEL_ID                # Remove from registry
    ./scripts/registry.py sync                           # Validate registry integrity
"""
from pathlib import Path
import argparse, datetime, json, sys, yaml

ROOT = Path(__file__).resolve().parents[1]
REGISTRY_FILE = ROOT / "registry" / "models.yaml"
PLANNED_TESTS_FILE = ROOT / "tests" / "planned-models.yaml"
EXECUTABLE_TESTS_FILE = ROOT / "tests" / "models.yaml"


def load_registry():
    """Load the model registry."""
    if not REGISTRY_FILE.exists():
        raise FileNotFoundError(f"Registry not found: {REGISTRY_FILE}")
    return yaml.safe_load(REGISTRY_FILE.read_text())


def save_registry(registry):
    """Save the registry back to file."""
    REGISTRY_FILE.write_text(yaml.dump(registry, default_flow_style=False, sort_keys=False))


def load_planned_tests():
    """Load planned tests file."""
    if not PLANNED_TESTS_FILE.exists():
        return {"planned_tests": {}}
    return yaml.safe_load(PLANNED_TESTS_FILE.read_text())


def save_planned_tests(data):
    """Save planned tests file."""
    PLANNED_TESTS_FILE.write_text(yaml.dump(data, default_flow_style=False, sort_keys=False))


def load_executable_tests():
    """Load executable tests file."""
    if not EXECUTABLE_TESTS_FILE.exists():
        return {"tests": {}}
    return yaml.safe_load(EXECUTABLE_TESTS_FILE.read_text())


def save_executable_tests(data):
    """Save executable tests file."""
    EXECUTABLE_TESTS_FILE.write_text(yaml.dump(data, default_flow_style=False, sort_keys=False))


def find_model(registry, model_id):
    """Find a model by ID in the registry."""
    for i, m in enumerate(registry.get("models", [])):
        if m["id"] == model_id:
            return i, m
    return None, None


def cmd_list(args):
    """List models in the registry."""
    registry = load_registry()
    models = registry.get("models", [])
    
    track_filter = args.track if args.track else None
    
    print(f"{'ID':<35} {'TRACK':<12} {'ENABLED':<8} {'TEST':<12} {'ROLE':<30}")
    print("-" * 100)
    
    for m in models:
        if track_filter and m.get("track", m.get("registry_track")) != track_filter:
            continue
        
        model_id = m["id"]
        track = m.get("track", m.get("registry_track", "unknown"))
        enabled = "✓" if m.get("enabled") else "✗"
        test_status = m.get("test_status", "unknown")
        role = m.get("role", "-")
        
        print(f"{model_id:<35} {track:<12} {enabled:<8} {test_status:<12} {role:<30}")


def cmd_show(args):
    """Show details for a specific model."""
    registry = load_registry()
    _, model = find_model(registry, args.model_id)
    
    if not model:
        print(f"Model not found: {args.model_id}", file=sys.stderr)
        sys.exit(1)
    
    print(yaml.dump(model, default_flow_style=False, sort_keys=False))


def cmd_add(args):
    """Add a new model to the registry."""
    registry = load_registry()
    
    model_id = args.model_id
    
    # Check if model already exists
    idx, existing = find_model(registry, model_id)
    if existing:
        print(f"Model already exists: {model_id}", file=sys.stderr)
        sys.exit(1)
    
    # Build new model entry
    new_model = {
        "id": model_id,
        "enabled": False,
        "track": args.track or "experimental",
        "lifecycle": "candidate",
        "test_status": "planned",
    }
    
    # Add optional fields
    if args.role:
        new_model["role"] = args.role
    if args.engine:
        new_model["engine"] = args.engine
    if args.source:
        new_model["source"] = args.source
    if args.files:
        new_model["files"] = args.files.split(",")
    if args.include:
        new_model["include"] = args.include.split(",")
    if args.local_dir:
        new_model["local_dir"] = args.local_dir
    if args.license:
        new_model["license"] = args.license
    if args.weight:
        new_model["approximate_weight_gib"] = float(args.weight)
    
    # Add to registry
    registry["models"].append(new_model)
    save_registry(registry)
    
    # Add to planned tests
    planned = load_planned_tests()
    planned["planned_tests"][model_id] = {
        "status": "pending",
        "created": datetime.datetime.now().isoformat(),
        "notes": args.notes or "New model added",
    }
    save_planned_tests(planned)
    
    print(f"✓ Added model: {model_id}")
    print(f"  Track: {new_model['track']}")
    print(f"  Test status: planned")
    print(f"  Add to tests/planned-models.yaml and create test script")


def cmd_promote(args):
    """Promote a model to active status."""
    registry = load_registry()
    idx, model = find_model(registry, args.model_id)
    
    if not model:
        print(f"Model not found: {args.model_id}", file=sys.stderr)
        sys.exit(1)
    
    if model.get("enabled"):
        print(f"Model is already active: {args.model_id}", file=sys.stderr)
        sys.exit(1)
    
    # Check test status
    if model.get("test_status") != "implemented":
        print(f"Warning: Model test_status is '{model.get('test_status')}', not 'implemented'", file=sys.stderr)
        if not args.force:
            print("Use --force to promote anyway", file=sys.stderr)
            sys.exit(1)
    
    # Promote the model
    model["enabled"] = True
    model["track"] = args.track or "balanced"
    
    # Move from planned to executable tests
    planned = load_planned_tests()
    executable = load_executable_tests()
    
    if args.model_id in planned.get("planned_tests", {}):
        test_info = planned["planned_tests"].pop(args.model_id)
        executable["tests"][args.model_id] = {
            "status": "active",
            "promoted": datetime.datetime.now().isoformat(),
            "notes": test_info.get("notes", ""),
        }
        save_planned_tests(planned)
        save_executable_tests(executable)
    
    save_registry(registry)
    
    print(f"✓ Promoted model: {args.model_id}")
    print(f"  Track: {model['track']}")
    print(f"  Enabled: true")
    print(f"  Run: ./scripts/generate-llama-swap-from-registry.py --apply")


def cmd_demote(args):
    """Demote a model from active status."""
    registry = load_registry()
    idx, model = find_model(registry, args.model_id)
    
    if not model:
        print(f"Model not found: {args.model_id}", file=sys.stderr)
        sys.exit(1)
    
    if not model.get("enabled"):
        print(f"Model is not active: {args.model_id}", file=sys.stderr)
        sys.exit(1)
    
    # Demote the model
    model["enabled"] = False
    model["track"] = args.track or "balanced"
    
    # Move from executable to planned tests
    planned = load_planned_tests()
    executable = load_executable_tests()
    
    if args.model_id in executable.get("tests", {}):
        test_info = executable["tests"].pop(args.model_id)
        planned["planned_tests"][args.model_id] = {
            "status": "pending",
            "demoted": datetime.datetime.now().isoformat(),
            "notes": test_info.get("notes", "") + " (demoted)",
        }
        save_planned_tests(planned)
        save_executable_tests(executable)
    
    save_registry(registry)
    
    print(f"✓ Demoted model: {args.model_id}")
    print(f"  Track: {model['track']}")
    print(f"  Enabled: false")
    print(f"  Run: ./scripts/generate-llama-swap-from-registry.py --apply")


def cmd_remove(args):
    """Remove a model from the registry."""
    registry = load_registry()
    idx, model = find_model(registry, args.model_id)
    
    if not model:
        print(f"Model not found: {args.model_id}", file=sys.stderr)
        sys.exit(1)
    
    if model.get("enabled"):
        print(f"Cannot remove active model. Demote first: ./scripts/registry.py demote {args.model_id}", file=sys.stderr)
        sys.exit(1)
    
    # Remove from registry
    registry["models"].pop(idx)
    save_registry(registry)
    
    # Remove from tests
    planned = load_planned_tests()
    executable = load_executable_tests()
    
    planned["planned_tests"].pop(args.model_id, None)
    executable["tests"].pop(args.model_id, None)
    
    save_planned_tests(planned)
    save_executable_tests(executable)
    
    print(f"✓ Removed model: {args.model_id}")
    print(f"  Note: Model files are not deleted. Run: ./scripts/ai-stack model-prune all")


def cmd_sync(args):
    """Validate registry integrity and optionally repair planned-test stubs."""
    registry = load_registry()
    planned = load_planned_tests()
    executable = load_executable_tests()

    if args.repair:
        repaired = []
        for model in registry.get("models", []):
            if model.get("enabled") or model["id"] in planned.get("planned_tests", {}):
                continue
            planned.setdefault("planned_tests", {})[model["id"]] = {
                "kind": "candidate-validation",
                "source": model.get("source", "unknown"),
                "role": model.get("role", "candidate"),
                "assertions": [
                    "load-success",
                    "functional-smoke",
                    "memory-fit",
                    "unload-to-baseline",
                ],
            }
            repaired.append(model["id"])
        if repaired:
            save_planned_tests(planned)
            print(f"Repaired {len(repaired)} planned-test entries:")
            for model_id in repaired:
                print(f"  + {model_id}")
    
    errors = []
    warnings = []
    
    # Check for duplicate IDs
    ids = [m["id"] for m in registry.get("models", [])]
    if len(ids) != len(set(ids)):
        errors.append("Duplicate model IDs found")
    
    # Check test coverage
    active_ids = [m["id"] for m in registry.get("models", []) if m.get("enabled")]
    candidate_ids = [m["id"] for m in registry.get("models", []) if not m.get("enabled")]
    
    for mid in active_ids:
        if mid not in executable.get("tests", {}):
            errors.append(f"Active model missing executable test: {mid}")
        model = next(m for m in registry["models"] if m["id"] == mid)
        if model.get("test_status") != "implemented":
            errors.append(f"Active model test_status not 'implemented': {mid}")
    
    for mid in candidate_ids:
        if mid not in planned.get("planned_tests", {}):
            warnings.append(f"Candidate missing planned test: {mid}")
        model = next(m for m in registry["models"] if m["id"] == mid)
        if model.get("test_status") != "planned":
            warnings.append(f"Candidate test_status not 'planned': {mid}")
    
    # Report
    print(f"Registry: {len(ids)} models ({len(active_ids)} active, {len(candidate_ids)} candidates)")
    print(f"Executable tests: {len(executable.get('tests', {}))}")
    print(f"Planned tests: {len(planned.get('planned_tests', {}))}")
    
    if errors:
        print("\nErrors:")
        for e in errors:
            print(f"  ✗ {e}")
    
    if warnings:
        print("\nWarnings:")
        for w in warnings:
            print(f"  ⚠ {w}")
    
    if not errors and not warnings:
        print("\n✓ Registry is valid")
    
    sys.exit(1 if errors else 0)


def main():
    parser = argparse.ArgumentParser(description="Registry management CLI")
    subparsers = parser.add_subparsers(dest="cmd", required=True)
    
    # List command
    list_parser = subparsers.add_parser("list", help="List models")
    list_parser.add_argument("--track", choices=["active", "balanced", "experimental", "staged", "all"])
    
    # Show command
    show_parser = subparsers.add_parser("show", help="Show model details")
    show_parser.add_argument("model_id", help="Model ID")
    
    # Add command
    add_parser = subparsers.add_parser("add", help="Add a new model")
    add_parser.add_argument("model_id", help="Model ID")
    add_parser.add_argument("--track", choices=["balanced", "experimental", "staged"])
    add_parser.add_argument("--role", help="Model role")
    add_parser.add_argument("--engine", help="Inference engine")
    add_parser.add_argument("--source", help="Model source (Hugging Face repo)")
    add_parser.add_argument("--files", help="Model files (comma-separated)")
    add_parser.add_argument("--include", help="File patterns to include (comma-separated)")
    add_parser.add_argument("--local-dir", help="Local directory")
    add_parser.add_argument("--license", help="License")
    add_parser.add_argument("--weight", help="Approximate weight in GiB")
    add_parser.add_argument("--notes", help="Notes for planned tests")
    
    # Promote command
    promote_parser = subparsers.add_parser("promote", help="Promote model to active")
    promote_parser.add_argument("model_id", help="Model ID")
    promote_parser.add_argument("--track", choices=["balanced", "experimental", "staged"])
    promote_parser.add_argument("--force", action="store_true", help="Force promotion")
    
    # Demote command
    demote_parser = subparsers.add_parser("demote", help="Demote model from active")
    demote_parser.add_argument("model_id", help="Model ID")
    demote_parser.add_argument("--track", choices=["balanced", "experimental", "staged"])
    
    # Remove command
    remove_parser = subparsers.add_parser("remove", help="Remove model from registry")
    remove_parser.add_argument("model_id", help="Model ID")
    
    # Sync command
    sync_parser = subparsers.add_parser("sync", help="Validate registry integrity")
    sync_parser.add_argument("--repair", action="store_true", help="Create missing candidate planned-test stubs")
    
    args = parser.parse_args()
    
    if args.cmd == "list":
        cmd_list(args)
    elif args.cmd == "show":
        cmd_show(args)
    elif args.cmd == "add":
        cmd_add(args)
    elif args.cmd == "promote":
        cmd_promote(args)
    elif args.cmd == "demote":
        cmd_demote(args)
    elif args.cmd == "remove":
        cmd_remove(args)
    elif args.cmd == "sync":
        cmd_sync(args)


if __name__ == "__main__":
    main()
