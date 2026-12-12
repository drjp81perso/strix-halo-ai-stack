#!/usr/bin/env python3
"""
Model Browser: Terminal UI for browsing Hugging Face and managing registry entries.

Usage:
    ./scripts/ai-stack model-browser

Features:
    - Browse/search Hugging Face models by category
    - Filter by hardware profile (VRAM/RAM constraints)
    - Add models directly to registry with one key
    - Remove models from registry
    - Sync/download selected models
    - Generate config and restart gateway

Keyboard shortcuts:
    j/k or ↑/↓  : Navigate list
    Enter       : View details / Select
    a           : Add to registry
    d           : Delete from registry (if in registry)
    s           : Sync/download selected
    g           : Generate config
    r           : Refresh list
    /           : Search/filter
    p           : Change hardware profile
    t           : Change track (active/balanced/experimental)
    q           : Quit
    Esc         : Back / Cancel
"""
from pathlib import Path
import concurrent.futures
import os, sys, yaml, json, re
import socket
from typing import Optional, List, Dict, Any
from dataclasses import dataclass, field
from enum import Enum
import importlib.util


def _load_local(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    assert spec.loader
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


terminal_input = _load_local("terminal_input", "terminal_input.py")
model_state = _load_local("model_state", "model_state.py")
hf_auth = _load_local("hf_auth_browser", "hf_auth.py")
resolver = _load_local("model_resolver_browser", "model_resolver.py")

# Try to import rich, fall back to basic if not available
HAS_RICH = False
Console = None
Table = None
Panel = None
Text = None
Prompt = None
Confirm = None
box = None

try:
    import termios
    import tty
    HAS_TERMIOS = True
except ImportError:
    HAS_TERMIOS = False

try:
    from rich.console import Console as _Console
    from rich.table import Table as _Table
    from rich.panel import Panel as _Panel
    from rich.text import Text as _Text
    from rich import box as _box
    HAS_RICH = True
    Console = _Console
    Table = _Table
    Panel = _Panel
    Text = _Text
    box = _box
except ImportError:
    pass

ROOT = Path(__file__).resolve().parents[1]
REGISTRY_FILE = ROOT / "registry" / "models.yaml"
PROFILES_DIR = ROOT / "profiles"

# Hugging Face API settings
HF_TOKEN, HF_TOKEN_SOURCE = hf_auth.token(os.environ, ROOT / ".env")
HF_API_BASE = "https://huggingface.co/api"

class ModelCategory(Enum):
    LLM = "llm"
    EMBEDDING = "embedding"
    TTS = "tts"
    STT = "stt"
    IMAGE = "image"
    VIDEO = "video"
    MUSIC = "music"
    ALL = "all"

@dataclass
class HardwareProfile:
    name: str
    physical_ram_gib: float
    gpu_mappable_gib: float
    max_model_size_gib: float
    file: Path

@dataclass
class HFModel:
    model_id: str
    author: str
    pipeline_tag: str
    tags: List[str]
    downloads: int
    likes: int
    created_at: str
    last_modified: str
    license: str
    size_gib: Optional[float] = None
    quantization: Optional[str] = None
    in_registry: bool = False
    registry_entry: Optional[Dict] = None
    artifacts: List[Dict[str, Any]] = field(default_factory=list)
    lifecycle_state: str = "not-added"
    next_action: str = "Add"

@dataclass
class ModelBrowserState:
    """Current state of the browser."""
    category: ModelCategory = ModelCategory.ALL
    profile: Optional[HardwareProfile] = None
    models: List[HFModel] = field(default_factory=list)
    selected_index: int = 0
    search_query: str = ""
    track: str = "active"
    view: str = "registry"
    show_details: bool = False
    details_model: Optional[HFModel] = None
    status_message: str = ""
    page: int = 0
    per_page: int = 20


def load_env_file(path: Path) -> Dict[str, str]:
    """Load environment variables from a profile file."""
    env = {}
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k] = v.strip().strip('"').strip("'")
    return env


def select_active_profile(profiles: List[HardwareProfile], env_file: Path) -> Optional[HardwareProfile]:
    """Match deployment memory values to one hardware profile."""
    if not profiles:
        return None
    deployment = load_env_file(env_file)
    explicit = deployment.get("HARDWARE_PROFILE")
    if explicit:
        expected = Path(explicit).stem
        for profile in profiles:
            if profile.file.stem == expected:
                return profile
    gpu = deployment.get("GPU_MAPPABLE_GIB")
    physical = deployment.get("PHYSICAL_RAM_GIB")
    if gpu:
        gpu_value = float(gpu)
        matches = [p for p in profiles if abs(p.gpu_mappable_gib - gpu_value) < 0.11]
        if physical:
            physical_value = float(physical)
            exact = [p for p in matches if abs(p.physical_ram_gib - physical_value) < 0.11]
            if exact:
                return exact[0]
        if matches:
            return matches[0]
    # Match the reference runtime policy when older .env files lack capacity keys.
    reference = load_env_file(PROFILES_DIR / "unified-128gb.env")
    policy_keys = (
        "HEAVY_HOST_RESERVE_GB", "HEAVY_MAX_CURRENT_GTT_GB",
        "GPU_FIT_TARGET_MIB", "MIN_FIT_CONTEXT",
    )
    if all(deployment.get(key) == reference.get(key) for key in policy_keys):
        return next((p for p in profiles if p.file.stem == "unified-128gb"), profiles[0])
    return profiles[0]


def load_profiles() -> List[HardwareProfile]:
    """Load hardware profiles from profiles/ directory."""
    profiles = []
    if not PROFILES_DIR.exists():
        return profiles
    
    for f in sorted(PROFILES_DIR.glob("*.env")):
        env = load_env_file(f)
        try:
            # Current profiles contain runtime policy only. Infer capacity from
            # the stable file name when explicit capacity fields are absent.
            capacity_match = re.search(r"(discrete|unified)-(\d+)gb", f.stem)
            inferred_kind = capacity_match.group(1) if capacity_match else "unified"
            inferred_gib = int(capacity_match.group(2)) if capacity_match else 128
            gpu_mappable = float(env.get("GPU_MAPPABLE_GIB", inferred_gib))
            physical_default = inferred_gib if inferred_kind == "unified" else max(32, inferred_gib * 2)
            physical_ram = float(env.get("PHYSICAL_RAM_GIB", physical_default))
            explicit_budget = env.get("MODEL_ARTIFACT_BUDGET_GIB")
            max_model = float(explicit_budget) if explicit_budget else max(1.0, gpu_mappable * 0.85)

            # Extract name from filename
            name = f.stem.replace("-", " ").title()
            
            profiles.append(HardwareProfile(
                name=name,
                physical_ram_gib=physical_ram,
                gpu_mappable_gib=gpu_mappable,
                max_model_size_gib=max_model,
                file=f
            ))
        except (ValueError, KeyError):
            continue
    
    return profiles


def load_registry() -> Dict:
    """Load the model registry."""
    if not REGISTRY_FILE.exists():
        return {"models": [], "schema": 2}
    return yaml.safe_load(REGISTRY_FILE.read_text())


def save_registry(registry: Dict):
    """Save the model registry."""
    REGISTRY_FILE.write_text(yaml.dump(registry, default_flow_style=False, sort_keys=False))


def ensure_active_test(model_id: str, role: str):
    """Create the minimum executable smoke test required for active status."""
    path = ROOT / "tests" / "models.yaml"
    data = yaml.safe_load(path.read_text()) if path.exists() else {"schema": 1, "tests": {}}
    data = data or {"schema": 1, "tests": {}}
    tests = data.setdefault("tests", {})
    if model_id not in tests:
        tests[model_id] = {
            "kind": "exact-chat",
            "max_tokens": 32,
            "prompt": "Reply with exactly: local API ready",
            "expected": "local API ready",
            "generated_for_role": role,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.dump(data, default_flow_style=False, sort_keys=False))


def ensure_planned_test(model_id: str, role: str, source: str):
    """Create the minimum planned-test record required by registry policy."""
    path = ROOT / "tests" / "planned-models.yaml"
    data = yaml.safe_load(path.read_text()) if path.exists() else {"schema": 1, "planned_tests": {}}
    data = data or {"schema": 1, "planned_tests": {}}
    planned = data.setdefault("planned_tests", {})
    if model_id not in planned:
        planned[model_id] = {
            "kind": "candidate-validation",
            "source": source,
            "role": role,
            "assertions": [
                "load-success",
                "functional-smoke",
                "memory-fit",
                "unload-to-baseline",
            ],
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.dump(data, default_flow_style=False, sort_keys=False))


def repair_planned_tests() -> List[str]:
    """Repair coverage and demote invalid active discoveries to candidates."""
    repaired = []
    registry = load_registry()
    active_path = ROOT / "tests" / "models.yaml"
    active_data = yaml.safe_load(active_path.read_text()) if active_path.exists() else {}
    active_tests = (active_data or {}).get("tests", {})

    registry_changed = False
    for model in registry.get("models", []):
        model_id = model["id"]
        if model.get("enabled") and model_id not in active_tests:
            model["enabled"] = False
            model["track"] = "experimental"
            model["lifecycle"] = "candidate"
            model["test_status"] = "planned"
            registry_changed = True
            repaired.append(f"{model_id} (demoted to candidate)")

        if not model.get("enabled"):
            path = ROOT / "tests" / "planned-models.yaml"
            data = yaml.safe_load(path.read_text()) if path.exists() else {}
            planned = (data or {}).get("planned_tests", {})
            if model_id not in planned:
                ensure_planned_test(
                    model_id, model.get("role", "candidate"), model.get("source", "unknown")
                )
                if not any(item.startswith(model_id) for item in repaired):
                    repaired.append(model_id)

    if registry_changed:
        save_registry(registry)
    return repaired


def get_registry_model_ids() -> set:
    """Get set of model IDs currently in registry."""
    registry = load_registry()
    return {m["id"] for m in registry.get("models", [])}


def registry_models(track: str) -> List[HFModel]:
    """Convert registry entries to browser rows without requiring an HF search."""
    rows = []
    lock_models = resolver.load_lock(ROOT / "registry/models.lock.yaml").get("models", {})
    for entry in load_registry().get("models", []):
        entry_track = entry.get("track", entry.get("registry_track", "unknown"))
        if track != "all" and entry_track != track:
            continue
        source = entry.get("source") or entry.get("id")
        files = entry.get("files", []) + entry.get("include", [])
        lock = lock_models.get(entry["id"], {})
        quant = lock.get("quantization") or next(
            (extract_quantization(str(name)) for name in files if extract_quantization(str(name))), None
        )
        size = (
            float(lock["total_bytes"]) / 1024 ** 3
            if lock.get("total_bytes") is not None else
            entry.get("approximate_weight_gib", entry.get("approximate_disk_gib"))
        )
        try:
            size = float(size) if size is not None else None
        except (TypeError, ValueError):
            size = None
        evidence = model_state.evidence_for(ROOT, entry)
        state = model_state.calculate(evidence)
        rows.append(HFModel(
            model_id=source,
            author=source.split("/", 1)[0] if "/" in source else "registry",
            pipeline_tag=entry.get("role", "registry"),
            tags=[entry_track, entry.get("lifecycle", "unknown")],
            downloads=0,
            likes=0,
            created_at="",
            last_modified="",
            license=entry.get("license", "unknown"),
            size_gib=size,
            quantization=quant or "N/A",
            in_registry=True,
            registry_entry=entry,
            lifecycle_state=state,
            next_action=model_state.next_action(state, evidence),
        ))
    return rows


def estimate_model_size(model_info: Dict) -> Optional[float]:
    """Return the repository storage size in GiB when HF provides it."""
    used_storage = model_info.get("usedStorage")
    if isinstance(used_storage, (int, float)) and used_storage > 0:
        return used_storage / (1024 ** 3)

    total_bytes = sum(
        f.get("size", 0) or 0 for f in model_info.get("siblings", [])
        if isinstance(f, dict)
    )
    return total_bytes / (1024 ** 3) if total_bytes else None


def extract_quantization(filename: str) -> Optional[str]:
    """Extract a weight format or quantization from a file name."""
    upper = filename.upper()
    patterns = [
        "Q8_0", "Q6_K", "Q5_K_M", "Q5_K_S", "Q4_K_M", "Q4_K_S",
        "Q3_K_M", "Q3_K_S", "Q2_K", "IQ4_XS", "IQ3_M", "IQ2_M",
        "FP32", "FP16", "BF16", "INT8", "INT4",
    ]
    for pattern in patterns:
        if pattern in upper:
            return pattern
    if upper.endswith(".GGUF"):
        return "GGUF"
    if upper.endswith(".SAFETENSORS"):
        return "SAFE"
    if upper.endswith(".ONNX"):
        return "ONNX"
    if upper.endswith((".BIN", ".PT", ".PTH")):
        return "NATIVE"
    return None


def fetch_model_metadata(model_id: str) -> Dict[str, Any]:
    """Get repository size, license, and weight format from HF."""
    import urllib.parse
    import urllib.request

    url = f"{HF_API_BASE}/models/{urllib.parse.quote(model_id, safe='/')}?blobs=true"
    request = urllib.request.Request(url)
    if HF_TOKEN:
        request.add_header("Authorization", f"Bearer {HF_TOKEN}")
    with urllib.request.urlopen(request, timeout=20) as response:
        data = json.loads(response.read().decode())

    formats = []
    artifacts = []
    supported_suffixes = (".gguf", ".bin", ".onnx", ".safetensors")
    for sibling in data.get("siblings", []):
        filename = sibling.get("rfilename", "")
        value = extract_quantization(filename)
        if value and value not in formats:
            formats.append(value)
        if filename.lower().endswith(supported_suffixes):
            artifacts.append({"name": filename, "size": sibling.get("size", 0) or 0})

    license_name = (
        data.get("cardData", {}).get("license")
        or data.get("license")
        or "unknown"
    )
    return {
        "size_gib": estimate_model_size(data),
        "quantization": ",".join(formats[:2]) if formats else "N/A",
        "license": license_name,
        "artifacts": artifacts,
    }


def search_huggingface(category: ModelCategory, query: str = "", limit: int = 50) -> List[HFModel]:
    """Search Hugging Face for models."""
    if not HF_TOKEN:
        print("Warning: HF_TOKEN not set. Using anonymous access (rate limited).", file=sys.stderr)
    
    # Build pipeline tag filter
    pipeline_tags = []
    if category == ModelCategory.LLM:
        pipeline_tags = ["text-generation"]
    elif category == ModelCategory.EMBEDDING:
        pipeline_tags = ["feature-extraction", "sentence-similarity"]
    elif category == ModelCategory.TTS:
        pipeline_tags = ["text-to-speech", "text-to-audio"]
    elif category == ModelCategory.STT:
        pipeline_tags = ["automatic-speech-recognition"]
    elif category == ModelCategory.IMAGE:
        pipeline_tags = ["text-to-image"]
    elif category == ModelCategory.VIDEO:
        pipeline_tags = ["text-to-video"]
    elif category == ModelCategory.MUSIC:
        pipeline_tags = []  # No standard tag for music
    
    import urllib.request
    import urllib.parse
    
    # Build URL
    url = f"{HF_API_BASE}/models"
    params = {
        "limit": limit,
        "full": "true",
        "sort": "downloads",
        "direction": "-1",
    }
    
    if pipeline_tags:
        params["pipeline_tag"] = pipeline_tags[0]
    
    if query:
        params["search"] = query
    
    query_str = urllib.parse.urlencode(params)
    full_url = f"{url}?{query_str}"
    
    models = []
    try:
        req = urllib.request.Request(full_url)
        if HF_TOKEN:
            req.add_header("Authorization", f"Bearer {HF_TOKEN}")
        
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode())
            
            for item in data:
                model_id = item.get("id", "")
                if not model_id:
                    continue
                
                # Estimate size
                size = estimate_model_size(item)
                
                # Extract quantization from first relevant file
                quant = None
                for sibling in item.get("siblings", []):
                    rfilename = sibling.get("rfilename", "")
                    if "gguf" in rfilename.lower() or "bin" in rfilename.lower():
                        quant = extract_quantization(rfilename)
                        break
                
                # Determine category from pipeline tag
                pipeline_tag = item.get("pipeline_tag", "")
                if pipeline_tag == "text-generation":
                    cat = ModelCategory.LLM
                elif pipeline_tag in ["feature-extraction", "sentence-similarity"]:
                    cat = ModelCategory.EMBEDDING
                elif pipeline_tag in ["text-to-speech", "text-to-audio"]:
                    cat = ModelCategory.TTS
                elif pipeline_tag == "automatic-speech-recognition":
                    cat = ModelCategory.STT
                elif pipeline_tag == "text-to-image":
                    cat = ModelCategory.IMAGE
                elif pipeline_tag == "text-to-video":
                    cat = ModelCategory.VIDEO
                else:
                    cat = ModelCategory.ALL
                
                models.append(HFModel(
                    model_id=model_id,
                    author=item.get("author", "unknown"),
                    pipeline_tag=pipeline_tag,
                    tags=item.get("tags", []),
                    downloads=item.get("downloads", 0),
                    likes=item.get("likes", 0),
                    created_at=item.get("createdAt", ""),
                    last_modified=item.get("lastModified", ""),
                    license=item.get("license", "unknown"),
                    size_gib=size,
                    quantization=quant,
                ))
    
    except Exception as e:
        print(f"Error fetching from Hugging Face: {e}", file=sys.stderr)
    
    return models


def verified_gguf_models(models: List[HFModel], profile: Optional[HardwareProfile]) -> List[HFModel]:
    """Keep only repositories with a complete GGUF family that fits the profile."""
    budget = resolver.profile_budget(profile.file) if profile else None
    compatible = []
    for model in models:
        try:
            resolution = resolver.resolve(model.model_id, budget_bytes=budget)
        except Exception:
            continue
        model.quantization = resolution.quantization
        model.size_gib = resolution.total_bytes / 1024 ** 3
        model.tags = list(dict.fromkeys([*model.tags, "gguf", "verified-gguf"]))
        compatible.append(model)
    return compatible


def filter_by_profile(models: List[HFModel], profile: Optional[HardwareProfile]) -> List[HFModel]:
    """Filter models by hardware profile constraints."""
    if not profile:
        return models
    
    filtered = []
    for m in models:
        if m.size_gib and m.size_gib <= profile.max_model_size_gib:
            filtered.append(m)
        elif not m.size_gib:
            # Include if size unknown (user can decide)
            filtered.append(m)
    
    return filtered


def add_to_registry(
    model: HFModel,
    track: str,
    role: str = None,
    artifact_names: Optional[List[str]] = None,
) -> bool:
    """Add a repository as a candidate. Resolve artifacts in the next state."""
    registry = load_registry()
    
    # Generate model ID
    parts = model.model_id.split("/")
    is_gguf = "verified-gguf" in [tag.lower() for tag in model.tags]
    category = "llm" if is_gguf or model.pipeline_tag in ("text-generation", "image-text-to-text") else model.pipeline_tag or "misc"
    name = parts[1].lower().replace("-", "_").replace(".", "_")[:32]
    model_id = f"{category}/{name}"
    
    # Check if exists
    for m in registry.get("models", []):
        if m["id"] == model_id:
            print(f"Model {model_id} already exists in registry", file=sys.stderr)
            return False
    
    # Discoveries always enter as candidates. Promotion is a separate action.
    candidate_track = "experimental" if track == "active" else track
    entry = {
        "id": model_id,
        "enabled": False,
        "track": candidate_track,
        "lifecycle": "candidate",
        "test_status": "planned",
        "role": role or f"{category}-model",
        "engine": "llama.cpp-vulkan" if is_gguf or category == "llm" else "unknown",
        "source": model.model_id,
        "license": model.license or "unknown",
        "approximate_weight_gib": round(model.size_gib, 1) if model.size_gib else None,
    }
    
    if artifact_names:
        entry["files"] = artifact_names
    elif is_gguf:
        entry["acquisition"] = {
            "provider": "huggingface",
            "repository": model.model_id,
            "format": "gguf",
            "selector": {"policy": "profile-default"},
        }
    else:
        return False

    registry["models"].append(entry)
    save_registry(registry)
    ensure_planned_test(model_id, entry["role"], model.model_id)

    return True


def remove_test_entry(path: Path, section: str, model_id: str):
    """Remove one model test entry while preserving the rest of the file."""
    if not path.exists():
        return
    data = yaml.safe_load(path.read_text()) or {}
    entries = data.get(section, {})
    if model_id in entries:
        del entries[model_id]
        path.write_text(yaml.dump(data, default_flow_style=False, sort_keys=False))


def remove_from_registry(model_id: str, allow_active: bool = False) -> bool:
    """Remove a registry entry and its test references. Do not delete weights."""
    registry = load_registry()

    for index, model in enumerate(registry.get("models", [])):
        if model["id"] != model_id:
            continue
        if model.get("enabled") and not allow_active:
            return False

        registry["models"].pop(index)
        save_registry(registry)
        remove_test_entry(ROOT / "tests" / "models.yaml", "tests", model_id)
        remove_test_entry(ROOT / "tests" / "planned-models.yaml", "planned_tests", model_id)
        return True

    return False


class ModelBrowser:
    """Terminal UI for model browsing."""
    
    def __init__(self):
        if HAS_RICH:
            self.console = Console()
        else:
            self.console = None
            print("Warning: Rich library not available. Using basic terminal output.")
            print("Install with: pip install rich\n")
        
        self.state = ModelBrowserState()
        self.profiles = load_profiles()
        self.state.profile = select_active_profile(self.profiles, ROOT / ".env")
        self.running = True
    
    def refresh_models(self):
        """Refresh the current HF or registry view."""
        if self.state.view == "registry":
            self.state.models = registry_models(self.state.track)
            self.state.status_message = f"Registry: {len(self.state.models)} models in {self.state.track}"
            return

        if self.console:
            self.console.print("[dim]Searching Hugging Face...[/dim]")
        models = search_huggingface(self.state.category, self.state.search_query)
        # The normal browser intake supports llama.cpp GGUF repositories.
        # Verify the complete artifact family before the model is selectable.
        self.state.models = verified_gguf_models(models, self.state.profile)

        registry = load_registry()
        sources = {m.get("source") for m in registry.get("models", [])}
        for model in self.state.models:
            model.in_registry = model.model_id in sources

        self.state.status_message = (
            f"HF: {len(self.state.models)} compatible models; size is total repo storage"
        )

    def enrich_models(self, models: List[HFModel]):
        """Get metadata that is absent from the HF list endpoint."""
        pending = [m for m in models if m.size_gib is None or not m.quantization]
        if not pending:
            return

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            futures = {executor.submit(fetch_model_metadata, m.model_id): m for m in pending}
            for future in concurrent.futures.as_completed(futures):
                model = futures[future]
                try:
                    metadata = future.result()
                except Exception:
                    model.quantization = model.quantization or "N/A"
                    continue
                model.size_gib = metadata["size_gib"]
                model.quantization = metadata["quantization"]
                model.license = metadata["license"]
                model.artifacts = metadata["artifacts"]

    def enrich_current_page(self):
        """Enrich the page after navigation if any metadata is still absent."""
        start = self.state.page * self.state.per_page
        self.enrich_models(self.state.models[start:start + self.state.per_page])

    def prompt_line(self, prompt: str, default: str = "") -> str:
        """Temporarily use normal terminal input for a text value."""
        value = input(f"\n{prompt}" + (f" [{default}]" if default else "") + ": ").strip()
        return value or default

    def choose_index(self, title: str, values: List[str], current: int = 0) -> Optional[int]:
        """Select a value with j/k and Enter. Return None on Escape or q."""
        selected = current
        while True:
            if self.console:
                self.console.clear()
                self.console.print(f"[bold]{title}[/bold]\n")
                for index, value in enumerate(values):
                    marker = "▶" if index == selected else " "
                    style = "bold reverse" if index == selected else ""
                    self.console.print(f"{marker} {value}", style=style)
                self.console.print("\n[dim]j/k: move  Enter: select  Esc/q: cancel[/dim]")
            key = self.read_key()
            if key in ("j", "DOWN"):
                selected = min(len(values) - 1, selected + 1)
            elif key in ("k", "UP"):
                selected = max(0, selected - 1)
            elif key == "ENTER":
                return selected
            elif key in ("ESC", "q"):
                return None

    def read_key(self) -> str:
        """Read one logical key and consume complete terminal sequences."""
        return terminal_input.read_key()

    def draw_header(self):
        """Draw the header bar."""
        if not HAS_RICH:
            return None
        
        profile_name = self.state.profile.name if self.state.profile else "No profile"
        track = self.state.track
        status = self.state.status_message
        
        header = Text()
        header.append(" 🤗 Model Browser ", style="bold black on blue")
        header.append(f" | Profile: {profile_name} ", style="black on green")
        header.append(f" | Track: {track} ", style="black on yellow")
        header.append(f" | View: {self.state.view} ", style="black on cyan")
        header.append(f" | {status} ", style="black on white")
        return header
    
    def draw_help(self):
        """Draw the help bar."""
        if not HAS_RICH:
            return None
        
        help_text = Text()
        help_text.append(" j/k:Nav ", style="black on cyan")
        help_text.append(" l/h:Page ", style="black on cyan")
        help_text.append(" Enter:Details ", style="black on cyan")
        help_text.append(" a:Add ", style="black on green")
        help_text.append(" d:Delete ", style="black on red")
        help_text.append(" Space:State ", style="black on blue")
        help_text.append(" p:Profile ", style="black on magenta")
        help_text.append(" t:Track ", style="black on yellow")
        help_text.append(" v:View ", style="black on cyan")
        help_text.append(" x:Actions ", style="black on white")
        help_text.append(" /:Search ", style="black on white")
        help_text.append(" q:Quit ", style="black on red")
        return help_text
    
    def draw_model_list(self):
        """Draw the model list table."""
        if not HAS_RICH:
            return None
        
        table = Table(box=box.SIMPLE, show_header=True, header_style="bold white")
        
        table.add_column("#", style="bright_black", width=4)
        table.add_column("Model", style="cyan", width=40)
        table.add_column("State", style="white", width=10)
        table.add_column("Quant", style="yellow", width=9)
        table.add_column("Size", style="green", width=8)
        table.add_column("Next", style="magenta", width=12)
        
        start = self.state.page * self.state.per_page
        end = start + self.state.per_page
        page_models = self.state.models[start:end]
        
        # Debug: ensure we have models
        if not page_models and self.state.models:
            # Reset to first page if current page is empty
            self.state.page = 0
            start = 0
            end = self.state.per_page
            page_models = self.state.models[start:end]
        
        for i, model in enumerate(page_models):
            idx = start + i
            marker = "▶" if idx == self.state.selected_index else " "
            
            model_name = (
                model.registry_entry.get("id", model.model_id)
                if model.registry_entry else model.model_id
            )[:38]
            size = f"{model.size_gib:.1f}G" if model.size_gib is not None else "N/A"
            quant = model.quantization or "N/A"
            state = model.lifecycle_state if self.state.view == "registry" else "not-added"
            action = model.next_action if self.state.view == "registry" else "Add"

            row_style = "bold reverse" if idx == self.state.selected_index else None
            table.add_row(
                f"{marker} {idx}",
                model_name,
                state,
                quant,
                size,
                action,
                style=row_style
            )
        
        return table
    
    def draw_details(self, model: HFModel):
        """Draw model details panel."""
        if not HAS_RICH:
            return None
        
        content = Text()
        content.append(f"Model: ", style="bold black")
        content.append(f"{model.model_id}\n\n", style="cyan")
        
        content.append(f"Author: {model.author}\n")
        content.append(f"Downloads: {model.downloads:,}\n")
        content.append(f"Likes: {model.likes:,}\n")
        content.append(f"License: {model.license}\n\n")
        
        if model.size_gib:
            content.append(f"Size: {model.size_gib:.2f} GiB\n")
        if model.quantization:
            content.append(f"Quantization: {model.quantization}\n")
        
        content.append(f"Pipeline: {model.pipeline_tag}\n\n")
        
        content.append("Tags: ", style="bold")
        content.append(", ".join(model.tags[:5]), style="dim")
        
        return Panel(content, title="Model Details", border_style="blue")
    
    def show_details(self, model: HFModel):
        """Show model details in a modal."""
        if HAS_RICH and self.console:
            self.console.clear()
            self.console.print(self.draw_details(model))
            self.console.print("\n[dim]Press any key to continue[/dim]")
            self.read_key()
        else:
            print("\n" + "=" * 60)
            print(f"Model: {model.model_id}")
            print(f"Author: {model.author}")
            print(f"Size: {model.size_gib:.2f} GiB" if model.size_gib else "Size: Unknown")
            print(f"License: {model.license}")
            print(f"Downloads: {model.downloads:,}")
            print("=" * 60)
            input("Press Enter to continue...")
    
    def select_artifacts(self, model: HFModel) -> List[str]:
        """Select one exact weight artifact and related projector files."""
        if not model.artifacts:
            try:
                metadata = fetch_model_metadata(model.model_id)
                model.artifacts = metadata["artifacts"]
            except Exception as error:
                self.state.status_message = f"Cannot read HF artifacts: {error}"
                return []
        candidates = [a for a in model.artifacts if a["name"].lower().endswith((".gguf", ".bin", ".onnx"))]
        if not candidates:
            self.state.status_message = "No directly managed GGUF, BIN, or ONNX artifact found"
            return []
        values = [
            f"{a['name']} ({a['size'] / (1024 ** 3):.1f} GiB)"
            for a in candidates
        ]
        choice = self.choose_index("Select exact artifact", values)
        if choice is None:
            return []
        selected = candidates[choice]["name"]
        artifacts = [selected]
        # Add projector files automatically when they are present.
        artifacts.extend(
            a["name"] for a in model.artifacts
            if "mmproj" in a["name"].lower() and a["name"] != selected
        )
        return artifacts

    def add_selected(self):
        """Open discovery or add the selected repository as a candidate."""
        if self.state.view == "registry":
            self.state.view = "huggingface"
            self.state.track = "experimental"
            self.state.page = 0
            self.state.selected_index = 0
            self.state.search_query = ""
            self.refresh_models()
            self.state.status_message = "Select a Hugging Face repository and press a"
            return
        if not self.state.models:
            self.state.status_message = "No models selected"
            return

        model = self.state.models[self.state.selected_index]
        role = self.prompt_line("Enter model role", f"{self.state.category.value}-model")
        confirm = self.prompt_line(
            f"Add {model.model_id} to registry ({self.state.track})? y/N", "N"
        )
        if confirm.lower() == "y":
            if add_to_registry(model, self.state.track, role):
                self.state.view = "registry"
                self.state.track = "experimental"
                self.state.page = 0
                self.state.selected_index = 0
                self.refresh_models()
                self.state.status_message = f"Added candidate: {model.model_id}"
            else:
                self.state.status_message = "Failed to add model"
    
    def delete_selected(self):
        """Delete selected model from registry."""
        if not self.state.models:
            return

        model = self.state.models[self.state.selected_index]
        registry = load_registry()
        model_id = model.registry_entry.get("id") if model.registry_entry else None
        if not model_id:
            for entry in registry.get("models", []):
                if entry.get("source") == model.model_id:
                    model_id = entry["id"]
                    break
        
        if not model_id:
            self.state.status_message = "Model not in registry"
            return
        
        entry = model.registry_entry or next(
            (item for item in registry.get("models", []) if item.get("id") == model_id), {}
        )
        is_active = bool(entry.get("enabled"))
        if is_active:
            confirmation = self.prompt_line(
                f"{model_id} is ACTIVE. Type REMOVE ACTIVE to remove registry and test entries", ""
            )
            confirmed = confirmation == "REMOVE ACTIVE"
        else:
            confirmation = self.prompt_line(f"Remove {model_id} from registry? y/N", "N")
            confirmed = confirmation.lower() == "y"

        if not confirmed:
            self.state.status_message = f"Removal cancelled: {model_id}"
            return

        command = [sys.executable, "scripts/modelctl.py", "remove", model_id]
        if self.run_external(command, f"remove {model_id}"):
            self.state.status_message = (
                f"Removed all lifecycle state for {model_id}; model files remain"
            )
            self.state.selected_index = max(0, self.state.selected_index - 1)
            self.refresh_models()
    
    def run_external(self, command: List[str], label: str) -> bool:
        """Show and run an external command with live output."""
        import subprocess
        if self.console:
            self.console.clear()
            self.console.print("[bold]Running:[/bold] " + " ".join(command) + "\n")
        result = subprocess.run(command, cwd=ROOT)
        self.state.status_message = (
            f"Completed: {label}" if result.returncode == 0
            else f"Failed ({result.returncode}): {label}"
        )
        if self.console:
            self.console.print("\n[dim]Press any key to return[/dim]")
            self.read_key()
        return result.returncode == 0

    def selected_registry_id(self) -> Optional[str]:
        """Get the registry ID for the selected row."""
        if not self.state.models:
            return None
        model = self.state.models[self.state.selected_index]
        if model.registry_entry:
            return model.registry_entry.get("id")
        for entry in load_registry().get("models", []):
            if entry.get("source") == model.model_id:
                return entry.get("id")
        return None

    def set_selected_artifacts(self) -> bool:
        """Replace guessed artifact patterns with exact HF file names."""
        if not self.state.models:
            return False
        row = self.state.models[self.state.selected_index]
        model_id = self.selected_registry_id()
        if not model_id:
            self.state.status_message = "Select a registered model"
            return False
        artifacts = self.select_artifacts(row)
        if not artifacts:
            return False
        registry = load_registry()
        for entry in registry.get("models", []):
            if entry.get("id") == model_id:
                entry.pop("include", None)
                entry.pop("artifacts", None)
                entry["files"] = artifacts
                save_registry(registry)
                row.registry_entry = entry
                self.state.status_message = f"Set {len(artifacts)} exact artifact(s) for {model_id}"
                return True
        return False

    def selected_has_exact_artifacts(self) -> bool:
        """Return true when selected registry files contain no glob patterns."""
        if not self.state.models:
            return False
        entry = self.state.models[self.state.selected_index].registry_entry or {}
        names = entry.get("files", []) + entry.get("include", [])
        return bool(names) and all("*" not in str(name) and "?" not in str(name) for name in names)

    def sync_selected(self):
        """Download only the selected registered model through model-manager.py."""
        model_id = self.selected_registry_id()
        if not model_id:
            self.state.status_message = "Add this model to the registry before download"
            return
        if not self.selected_has_exact_artifacts() and not self.set_selected_artifacts():
            self.state.status_message = f"Download cancelled: exact artifacts are required for {model_id}"
            return
        command = [sys.executable, "scripts/modelctl.py", "install", model_id]
        self.run_external(command, f"install {model_id}")

    def install_selected(self):
        """Download a model and expose it when its registry entry is active."""
        model_id = self.selected_registry_id()
        if not model_id or not self.state.models:
            self.state.status_message = "Select a registered model"
            return
        row = self.state.models[self.state.selected_index]
        entry = row.registry_entry or {}
        if not self.selected_has_exact_artifacts() and not self.set_selected_artifacts():
            return
        if entry.get("enabled"):
            ensure_active_test(model_id, entry.get("role", "model"))
        else:
            ensure_planned_test(model_id, entry.get("role", "candidate"), entry.get("source", "unknown"))

        if not self.run_external([
            sys.executable, "scripts/model-manager.py", "--track", "all", "--id", model_id, "sync"
        ], f"download {model_id}"):
            return

        if not entry.get("enabled"):
            self.state.status_message = (
                f"Downloaded candidate {model_id}; promote it to active before API exposure"
            )
            return

        if not self.run_external([
            sys.executable, "scripts/generate-llama-swap-from-registry.py", "--apply"
        ], f"generate runtime config for {model_id}"):
            return
        if not self.run_external(["./scripts/validate"], f"validate {model_id}"):
            return

        restart = self.prompt_line("Restart the gateway now? y/N", "N")
        if restart.lower() == "y":
            self.run_external(["./scripts/stop"], "stop stack")
            self.run_external(["./scripts/start"], "start stack")
        else:
            self.state.status_message = (
                f"Installed {model_id}; restart the gateway to expose it"
            )
    
    def persist_profile(self, profile: HardwareProfile) -> None:
        """Persist the selected hardware profile and capacity values."""
        path = ROOT / ".env"
        values = load_env_file(path)
        try:
            profile_value = str(profile.file.relative_to(ROOT))
        except ValueError:
            profile_value = str(profile.file)
        values["HARDWARE_PROFILE"] = profile_value
        values["PHYSICAL_RAM_GIB"] = str(profile.physical_ram_gib)
        values["GPU_MAPPABLE_GIB"] = str(profile.gpu_mappable_gib)
        lines = []
        seen = set()
        if path.exists():
            for raw in path.read_text().splitlines():
                if "=" in raw and not raw.lstrip().startswith("#"):
                    key = raw.split("=", 1)[0].strip()
                    if key in values:
                        lines.append(f"{key}={values[key]}")
                        seen.add(key)
                        continue
                lines.append(raw)
        for key in ("HARDWARE_PROFILE", "PHYSICAL_RAM_GIB", "GPU_MAPPABLE_GIB"):
            if key not in seen:
                lines.append(f"{key}={values[key]}")
        path.write_text("\n".join(lines) + "\n")

    def reload_applied_profile(self, expected_name: Optional[str] = None) -> bool:
        """Reload profile state from .env after a wizard transaction."""
        values = load_env_file(ROOT / ".env")
        selected = values.get("HARDWARE_PROFILE", "")
        if expected_name and Path(selected).stem != expected_name:
            return False
        self.profiles = load_profiles()
        profile = select_active_profile(self.profiles, ROOT / ".env")
        if not profile:
            return False
        self.state.profile = profile
        return True

    def change_profile(self):
        """Change and persist the hardware profile."""
        if not self.profiles:
            self.state.status_message = "No profiles found"
            return
        
        values = [
            "Analyze hardware",
            "Create and apply custom profile",
            *[f"{p.name} ({p.max_model_size_gib} GiB model budget)" for p in self.profiles],
        ]
        current_profile = self.profiles.index(self.state.profile) if self.state.profile in self.profiles else 0
        choice = self.choose_index("Hardware profile", values, current_profile + 2)
        if choice is None:
            return
        if choice == 0:
            self.run_external([sys.executable, "scripts/profilectl.py", "analyze"], "analyze hardware")
            return
        if choice == 1:
            name = self.prompt_line("Custom profile name", f"local-{socket.gethostname()}")
            physical = self.prompt_line("Physical memory override in GiB (blank = auto)", "")
            mapping = self.prompt_line("Vulkan mapping override in GiB (blank = auto)", "")
            command = [
                sys.executable, "scripts/profilectl.py", "create", "--name", name, "--apply"
            ]
            if physical:
                command.extend(["--physical-ram-gib", physical])
            if mapping:
                command.extend(["--gpu-mappable-gib", mapping])
            completed = self.run_external(command, f"create and apply profile {name}")
            # Trust the applied .env state, even if an older profilectl exits late.
            if self.reload_applied_profile(name):
                self.state.status_message = f"Applied profile: {name}"
                self.refresh_models()
            elif completed:
                self.state.status_message = "Profile command completed, but .env did not select the profile"
            return
        self.state.profile = self.profiles[choice - 2]
        self.persist_profile(self.state.profile)
        self.state.page = 0
        self.state.selected_index = 0
        self.refresh_models()
    
    def change_track(self):
        """Change target track for new models."""
        tracks = ["active", "balanced", "experimental", "staged"]
        current = tracks.index(self.state.track) if self.state.track in tracks else 0
        choice = self.choose_index("Select registry track", tracks, current)
        if choice is not None:
            self.state.track = tracks[choice]
            self.state.status_message = f"Track: {self.state.track}"
    
    def search(self):
        """Search Hugging Face, or filter registry rows locally."""
        query = self.prompt_line("Search/filter", self.state.search_query)
        self.state.search_query = query
        self.state.page = 0
        self.state.selected_index = 0
        if self.state.view == "registry":
            models = registry_models(self.state.track)
            term = query.casefold()
            self.state.models = [
                m for m in models
                if term in m.model_id.casefold()
                or term in m.registry_entry.get("id", "").casefold()
                or term in m.registry_entry.get("role", "").casefold()
            ] if term else models
            self.state.status_message = f"Registry filter: {len(self.state.models)} matches"
        else:
            self.refresh_models()

    def change_view(self):
        """Switch between Hugging Face search and current registry entries."""
        views = ["huggingface", "registry"]
        current = views.index(self.state.view)
        choice = self.choose_index("Select model view", views, current)
        if choice is not None:
            self.state.view = views[choice]
            self.state.page = 0
            self.state.selected_index = 0
            self.state.search_query = ""
            self.refresh_models()

    def diagnose_context_reuse(self, working_id):
        """Start or inspect a read-only diagnostic on a separate test service."""
        diagnostic = _load_local("cache_diagnostic_browser", "cache-diagnostic.py")
        choice = self.choose_index("Context reuse diagnostic", ["Start isolated test", "Show last result", "Cancel last test"])
        if choice is None:
            return
        pointer = ROOT / "benchmark-results/cache-diagnostic-last"
        if choice in (1, 2):
            if not pointer.exists():
                self.state.status_message = "No diagnostic has been started"
                return
            job = Path(pointer.read_text().strip())
            command = "report" if choice == 1 else "cancel"
            self.run_external([sys.executable, "scripts/cache-diagnostic.py", command, str(job)], "cache diagnostic")
            return
        try:
            defaults = diagnostic.settings({"working_model": working_id}, require_endpoints=False)
        except ValueError as error:
            self.state.status_message = str(error)
            return
        candidates = [item["id"] for item in load_registry().get("models", []) if item.get("id") != working_id]
        configured_model = defaults["test_model"]
        if configured_model and configured_model != working_id and configured_model not in candidates:
            candidates.insert(0, configured_model)
        if not candidates:
            self.state.status_message = "Add a separate test model before running diagnostics"
            return
        current = candidates.index(configured_model) if configured_model in candidates else 0
        selected = self.choose_index("Select isolated test model", candidates, current)
        if selected is None:
            return
        direct_base = self.prompt_line("Dedicated test-server URL (not the working gateway)", defaults["direct_base"])
        run_webui = self.prompt_line("Run Open WebUI API stage? y/N", "y" if defaults["webui_base"] else "N")
        webui_base = self.prompt_line("Open WebUI URL for the test model", defaults["webui_base"] or "") if run_webui.lower() == "y" else ""
        isolation_modes = ["Model isolation on the shared gateway", "Dedicated test endpoint"]
        mode = self.choose_index("Diagnostic isolation", isolation_modes, 0 if defaults["isolation"] == "model" else 1)
        if mode is None:
            return
        isolation_mode = "model" if mode == 0 else "endpoint"
        confirm = self.prompt_line("Confirm test-model residency and memory headroom. Type ISOLATED", "")
        if confirm != "ISOLATED":
            self.state.status_message = "Diagnostic cancelled: isolation was not confirmed"
            return
        webui_confirmed = False
        if webui_base:
            confirm = self.prompt_line("Confirm all Open WebUI test and companion requests avoid the working model. Type ISOLATED", "")
            if confirm != "ISOLATED":
                self.state.status_message = "Diagnostic cancelled: Open WebUI isolation was not confirmed"
                return
            webui_confirmed = True
        try:
            config = diagnostic.settings({
                **defaults,
                "test_model": candidates[selected], "direct_base": direct_base,
                "working_model": working_id, "isolation": isolation_mode,
                "confirmed_isolation": True, "webui_base": webui_base,
                "confirmed_webui_isolation": webui_confirmed,
            })
            job = diagnostic.start(config)
            pointer.parent.mkdir(parents=True, exist_ok=True)
            pointer.write_text(str(job))
            self.state.status_message = "Diagnostic started: " + job.name + "; use the state menu to review it"
        except ValueError as error:
            self.state.status_message = str(error)

    def state_action(self):
        """Offer only eligible adjacent transitions for the selected model."""
        if self.state.view != "registry" or not self.state.models:
            self.state.status_message = "State actions are available in the registry view"
            return
        row = self.state.models[self.state.selected_index]
        entry = row.registry_entry or {}
        evidence = model_state.evidence_for(ROOT, entry)
        state = model_state.calculate(evidence)
        eligible = model_state.transitions(state, evidence)
        if not eligible:
            self.state.status_message = f"No eligible transition from {state}; open details"
            return
        choice = self.choose_index(
            f"{entry.get('id')} — {state}",
            [f"{item.name} → {item.target}" for item in eligible],
        )
        if choice is None:
            return
        transition = eligible[choice]
        model_id = entry["id"]
        if transition.name == "Resolve":
            profile = str(self.state.profile.file) if self.state.profile else "profiles/unified-128gb.env"
            budget = self.state.profile.max_model_size_gib if self.state.profile else 81
            confirmation = self.prompt_line(
                f"Resolve with {Path(profile).stem} and {budget} GiB artifact budget? y/N", "N"
            )
            if confirmation.lower() != "y":
                self.state.status_message = "Resolution cancelled; select the correct profile with p"
                return
            self.run_external([
                sys.executable, "scripts/modelctl.py", "resolve", model_id, "--profile", profile
            ], f"resolve {model_id}")
        elif transition.name == "Install":
            profile = str(self.state.profile.file) if self.state.profile else "profiles/unified-128gb.env"
            self.run_external([
                sys.executable, "scripts/modelctl.py", "install", model_id, "--profile", profile
            ], f"install {model_id}")
        elif transition.name in ("Test", "Test again"):
            self.run_external([
                sys.executable, "scripts/modelctl.py", "qualify", model_id
            ], f"qualify {model_id}")
        elif transition.name in ("Promote", "Finish promotion"):
            self.run_external([
                sys.executable, "scripts/modelctl.py", "promote", model_id
            ], f"promote {model_id}")
        elif transition.name == "Use":
            self.show_details(row)
        elif transition.name == "Tune":
            confirmation = self.prompt_line(
                f"Run local performance tuning for {model_id}? This restarts the model many times. y/N", "N"
            )
            if confirmation.lower() == "y":
                apply_result = self.prompt_line("Apply the best passing result automatically? y/N", "N")
                command = [sys.executable, "scripts/model-tuner.py", "run", model_id]
                if apply_result.lower() == "y":
                    command.append("--apply")
                self.run_external(command, f"tune {model_id}")
        elif transition.name == "Diagnose context reuse":
            self.diagnose_context_reuse(model_id)
        elif transition.name == "Demote":
            self.run_external([
                sys.executable, "scripts/modelctl.py", "demote", model_id
            ], f"demote {model_id}")
        elif transition.name == "Repair":
            self.run_external([
                sys.executable, "scripts/modelctl.py", "repair", model_id
            ], f"repair {model_id}")
        elif transition.name == "Reset to candidate":
            confirmation = self.prompt_line(
                f"Reset all derived state for {model_id}? Type RESET", ""
            )
            if confirmation == "RESET":
                self.run_external([
                    sys.executable, "scripts/modelctl.py", "reset", model_id
                ], f"reset {model_id}")
        elif transition.name == "Return to candidate":
            lock = resolver.load_lock(ROOT / "registry/models.lock.yaml")
            lock.setdefault("models", {}).pop(model_id, None)
            (ROOT / "registry/models.lock.yaml").write_text(yaml.safe_dump(lock, sort_keys=False))
        self.refresh_models()

    def run_action(self):
        """Run advanced repair and file-management workflows."""
        actions = [
            "Repair registry and test coverage",
            "Dry-run reconcile",
            "Set exact artifacts for selected model",
            "Install selected model",
            "Download selected model",
            f"Download all models in track: {self.state.track}",
            "Prune dry-run (keep all registry models)",
            "Quarantine unreferenced files (keep all registry models)",
            "Delete all quarantined files now",
            "Apply full sync + download + quarantine + recreate",
        ]
        choice = self.choose_index("Run stack action", actions)
        if choice is None:
            return
        if choice == 0:
            repaired = repair_planned_tests()
            self.state.status_message = (
                f"Repaired {len(repaired)} registry/test entries"
                if repaired else "Registry and test coverage are consistent"
            )
            return
        if choice == 2:
            self.set_selected_artifacts()
            return
        if choice == 3:
            self.install_selected()
            return

        model_id = self.selected_registry_id()
        commands = [
            None,
            [sys.executable, "scripts/sync-all.py"],
            None,
            None,
            ([sys.executable, "scripts/modelctl.py", "install", model_id] if model_id else None),
            None,
            [sys.executable, "scripts/modelctl.py", "prune"],
            [sys.executable, "scripts/modelctl.py", "prune", "--apply"],
            [sys.executable, "scripts/modelctl.py", "purge", "--older-than-days", "0", "--apply"],
            [sys.executable, "scripts/sync-all.py", "--apply", "--sync-models", "--quarantine", "--recreate", "--track", self.state.track],
        ]
        if choice == 4 and not model_id:
            self.state.status_message = "Select a registered model before download"
            return
        if choice == 5:
            matching = [m["id"] for m in load_registry().get("models", []) if m.get("track") == self.state.track]
            if not matching:
                self.state.status_message = f"No models in track: {self.state.track}"
                return
            for item in matching:
                if not self.run_external([sys.executable, "scripts/modelctl.py", "install", item], f"install {item}"):
                    return
            return

        if choice in (7, 8, 9):
            if choice == 7:
                warning = "This quarantines unreferenced files. Type QUARANTINE"
                expected = "QUARANTINE"
            elif choice == 8:
                warning = "This permanently deletes every quarantine. Type DELETE FILES"
                expected = "DELETE FILES"
            else:
                warning = "This downloads, quarantines orphans, and recreates the gateway. Type APPLY"
                expected = "APPLY"
            confirmation = self.prompt_line(warning, "")
            if confirmation != expected:
                self.state.status_message = f"Cancelled: {actions[choice]}"
                return

        self.run_external(commands[choice], actions[choice])

    def run(self):
        """Main browser loop."""
        if HAS_RICH and self.console:
            self.console.print("\n[bold blue]🤗 Model Browser[/bold blue]")
            self.console.print("[dim]Loading models from Hugging Face...[/dim]\n")
        else:
            print("\n🤗 Model Browser")
            print("Loading models from Hugging Face...\n")
        
        self.refresh_models()
        
        while self.running:
            # Clear and redraw
            if HAS_RICH and self.console:
                self.console.clear()
            else:
                print("\n" + "=" * 70)
            
            # Draw UI
            if HAS_RICH and self.console:
                header = self.draw_header()
                if header:
                    self.console.print(header)
                print()
                table = self.draw_model_list()
                if table:
                    self.console.print(table)
                print()
                help_bar = self.draw_help()
                if help_bar:
                    self.console.print(help_bar)
            else:
                # Basic text output
                profile_name = self.state.profile.name if self.state.profile else "No profile"
                print(f"🤗 Model Browser | Profile: {profile_name} | Track: {self.state.track} | {self.state.status_message}")
                print("-" * 70)
                print(f"#  {'Model':<36} {'State':<10} {'Quant':<9} {'Size':<8} {'Next':<12}")
                print("-" * 70)
                
                start = self.state.page * self.state.per_page
                end = start + self.state.per_page
                page_models = self.state.models[start:end]
                
                for i, model in enumerate(page_models):
                    idx = start + i
                    marker = ">>>" if idx == self.state.selected_index else "   "
                    model_name = (
                        model.registry_entry.get("id", model.model_id)
                        if model.registry_entry else model.model_id
                    )[:38]
                    size = f"{model.size_gib:.1f}G" if model.size_gib is not None else "N/A"
                    quant = model.quantization or "N/A"
                    state = model.lifecycle_state if self.state.view == "registry" else "not-added"
                    action = model.next_action if self.state.view == "registry" else "Add"
                    print(f"{marker} {idx}  {model_name:<36} {state:<10} {quant:<9} {size:<8} {action:<12}")
                
                print("-" * 70)
                print("j/k:Nav  l/h:Page  Enter:Details  Space:State  a:Add  d:Delete  p:Profile  t:Track  v:View  /:Search  q:Quit")
            
            # Get one navigation key without requiring Enter.
            try:
                key = self.read_key()
            except (EOFError, KeyboardInterrupt):
                break
            
            # Handle input
            if key.lower() in ['q', 'quit']:
                self.running = False
            elif key in ['j', 'DOWN']:
                if self.state.selected_index < len(self.state.models) - 1:
                    self.state.selected_index += 1
                    # Auto-scroll to keep selection visible
                    if self.state.selected_index >= (self.state.page + 1) * self.state.per_page:
                        self.state.page += 1
            elif key in ['k', 'UP']:
                if self.state.selected_index > 0:
                    self.state.selected_index -= 1
                    # Auto-scroll to keep selection visible
                    if self.state.selected_index < self.state.page * self.state.per_page:
                        self.state.page -= 1
            elif key in ['l', 'RIGHT']:
                # Next page
                if self.state.page < (len(self.state.models) - 1) // self.state.per_page:
                    self.state.page += 1
                    self.state.selected_index = self.state.page * self.state.per_page
                    self.enrich_current_page()
            elif key in ['h', 'LEFT']:
                # Previous page
                if self.state.page > 0:
                    self.state.page -= 1
                    self.state.selected_index = self.state.page * self.state.per_page
                    self.enrich_current_page()
            elif key == 'ENTER':
                if self.state.models:
                    model = self.state.models[self.state.selected_index]
                    self.show_details(model)
            elif key.lower() == 'a':
                self.add_selected()
            elif key.lower() == 'd':
                self.delete_selected()
            elif key == ' ':
                self.state_action()
            elif key.lower() == 'p':
                self.change_profile()
            elif key.lower() == 't':
                self.change_track()
                if self.state.view == "registry":
                    self.state.page = 0
                    self.state.selected_index = 0
                    self.refresh_models()
            elif key.lower() == 'v':
                self.change_view()
            elif key.lower() == 'x':
                self.run_action()
            elif key.lower() == '/':
                self.search()
            elif key.lower() == 'r':
                self.refresh_models()
            elif key.lower() == 'g':
                # Generate config
                import subprocess
                result = subprocess.run(["./scripts/ai-stack", "generate-config", "--apply"], cwd=ROOT)
                self.state.status_message = "Config generated" if result.returncode == 0 else "Config failed"
            
            # Keep selection in bounds
            if self.state.models:
                self.state.selected_index = min(max(0, self.state.selected_index), len(self.state.models) - 1)
                # Ensure current page has data
                if self.state.page * self.state.per_page >= len(self.state.models) and self.state.models:
                    self.state.page = 0


def main():
    """Entry point."""
    if not HF_TOKEN:
        print("Warning: Hugging Face access is anonymous and can be rate-limited.", file=sys.stderr)
        print("Set and export HF_TOKEN, or set it in .env.\n", file=sys.stderr)
    
    browser = ModelBrowser()
    browser.run()
    
    print("\nGoodbye!")


if __name__ == "__main__":
    main()
