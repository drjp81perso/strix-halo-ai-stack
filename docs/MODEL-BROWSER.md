# Model Browser: Terminal UI for Hugging Face and Registry Management

A terminal-based interface for browsing Hugging Face models, filtering by hardware profile, and managing your registry entries.

## Quick Start

After installing Docker Compose and starting the stack:

```bash
# 1. Start the stack (if not already running)
./scripts/start

# 2. Launch the model browser
./scripts/ai-stack model-browser
```

The browser will:
- Load your hardware profiles from `profiles/`
- Search Hugging Face for available models
- Filter by models that fit your hardware
- Show you a navigable list with one-key actions

## Requirements

- Python 3.10+
- `rich` library (for colored TUI): `pip install rich`
- `HF_TOKEN` environment variable (optional, for higher rate limits)

## Keyboard Controls

| Key | Action |
|-----|--------|
| `j` / `k` or `↑` / `↓` | Navigate model list (auto-scrolls pages) |
| `l` / `h` or `→` / `←` | Next/Previous page |
| `Enter` | View model details |
| `a` | Add selected model to registry |
| `d` | Delete selected model from registry |
| `s` | Sync/download all models in track |
| `p` | Change hardware profile |
| `t` | Change target registry track |
| `v` | Switch between Hugging Face and current registry entries |
| `x` | Open download, reconcile, and prune actions |
| `/` | Search Hugging Face or filter current registry entries |
| `r` | Refresh model list |
| `g` | Generate config and apply |
| `q` | Quit |

## Features

### 1. Browse Hugging Face

The browser searches the Hugging Face API and displays:
- Model ID
- Total repository storage from the repository metadata endpoint
- Detected weight formats or quantizations, such as `Q4_K_M`, `SAFE`, or `ONNX`
- License from the model card
- Whether the exact Hugging Face source is already in your registry

The list API does not include these file details. The browser gets repository metadata before it applies the profile size filter. Initial loading can take several seconds.

### 2. Hardware Profile Filtering

Select from your `profiles/` directory profiles:
- `Discrete 12Gb` - 24GB GPU systems
- `Reference Strix Halo` - 128GB unified memory (96GB mappable)
- Custom profiles

Only models that fit your selected profile's constraints are shown.

### 3. Manage current registry entries

The browser starts in the **registry** view with the **active** track selected.

The registry view:

- Reads `registry/models.yaml` directly.
- Does not require another Hugging Face search.

Use `t` to select `active`, `balanced`, `experimental`, or `staged`.
The track menu highlights the track that is currently displayed.
Use `/` to filter by registry ID, source, or role.

Press `d` to remove an entry.

A disabled entry uses a normal `y/N` confirmation.
An active entry requires you to type `REMOVE ACTIVE`.
This action removes the registry entry and its test references.
It does not delete model files.
Use the action menu to review and apply pruning separately.

### 4. Add to Registry

Press `a` on a model to add it:
1. Enter a role description (e.g., "fast-chat", "coding-agent")
2. Choose track: `balanced`, `experimental`, or `staged`
3. Model is added to `registry/models.yaml`

### 5. Remove from Registry

Press `d` on a model already in your registry:
- Confirms before removal
- Requires `REMOVE ACTIVE` for an enabled model
- Removes matching entries from active and planned test manifests
- Leaves model files on disk until pruning is reviewed and applied

### 6. Run stack actions

Press `x` to open the documented action menu:

- Repair missing candidate test stubs, including entries created by older browser versions
- Dry-run reconcile: `./scripts/ai-stack sync-all`
- Select exact artifacts for a registry entry created by an older browser
- Install the selected model: download, generate config, validate, and restart
- Download the selected model through `model-manager.py --id MODEL_ID sync`
- Download all models in the selected track through `model-manager.py sync`
- Prune dry-run through `model-manager.py --track all prune`
- Quarantine files through `model-manager.py --track all prune --apply`
- Permanently delete all quarantined files through `model-manager.py purge`
- Full apply, download, quarantine, and gateway recreation

Quarantine requires typing `QUARANTINE`.
Permanent deletion requires typing `DELETE FILES`.
The full action requires typing `APPLY`.

Pruning uses `all` so candidate files that remain in the registry are retained.

New models added through the browser also get a minimum entry in `tests/planned-models.yaml`. For entries created by an older browser version, use **Repair missing planned tests** or run:

```bash
./scripts/ai-stack registry sync --repair
```

The `s` key downloads only the selected registry entry.
The browser calls `scripts/model-manager.py` directly and streams its output.

A browser-added model now contains exact Hugging Face artifact names.
An older entry with wildcard or guessed files prompts for an exact artifact before download.

A downloaded candidate remains hidden from the API until it is promoted.
An active model must also have generated runtime configuration and a gateway restart.
Use **Install selected model** to run these steps together.

### 7. Generate Config

Press `g` to:
- Run `./scripts/ai-stack generate-config --apply`
- Regenerate `config/llama-swap.yaml` from registry
- Ready for gateway restart

## Workflow Example

### Adding a New LLM

1. **Start stack**: `./scripts/start` (if not running)

2. **Launch browser**: `./scripts/ai-stack model-browser`

3. **Select profile**: Press `p`, choose your hardware profile

4. **Browse models**: Use `j/k` to navigate, `l/h` to change pages

5. **Search**: Press `/`, type model name (e.g., "qwen", "llama")

6. **View details**: Navigate to model, press `Enter`

7. **Add to registry**: Press `a`, enter role (e.g., "fast-chat"), confirm

8. **Download**: Press `s` to sync all models in track

9. **Generate config**: Press `g` to update `config/llama-swap.yaml`

10. **Test**: Exit browser, run `./scripts/ai-stack test llm/qwen_7b`

### Removing a Model

1. **Launch browser**

2. **Find model**: Search or browse to find the model

3. **Delete**: Press `d`, confirm removal

4. **Generate config**: Press `g` to update

5. **Clean up**: Run `./scripts/ai-stack model-prune all --apply` to quarantine files

## Hardware Profiles

Profiles are loaded from `profiles/*.env` files. Each profile specifies:

```env
PHYSICAL_RAM_GIB=128
GPU_MAPPABLE_GIB=96
# Max model size is calculated as GPU_MAPPABLE_GIB * 0.85
```

The browser filters models where `estimated_size <= max_model_size`.

## Registry Integration

When you add a model via the browser, it always starts as a disabled candidate:

```yaml
- id: llm/qwen_7b
  enabled: false
  track: experimental
  lifecycle: candidate
  test_status: planned
  role: fast-chat
  engine: llama.cpp-vulkan
  source: unsloth/Qwen3-7B-GGUF
  license: Apache-2.0
  approximate_weight_gib: 18.5
  files:
  - "*Q5_K_M*.gguf"
```

The browser:

- Generates a model ID from the HF model name.
- Sets `enabled: false` and `lifecycle: candidate`.
- Sets `test_status: planned`.
- Adds the planned test in the same transaction.
- Does not promote a discovery because the active track is displayed.

Promotion is a separate operation after download and qualification.

## Search and Filtering

### By Category

The browser defaults to showing all models, but you can filter by:
- LLMs (text-generation)
- Embeddings (feature-extraction)
- TTS (text-to-speech)
- STT (automatic-speech-recognition)
- Image (text-to-image)
- Video (text-to-video)
- Music (no standard tag)

### By Search Query

Press `/` and type:
- Model name: `qwen`, `llama`, `gemma`
- Author: `unsloth`, `microsoft`
- Task: `embedding`, `tts`

## Limitations

1. **Repository size**: The Size column is total Hugging Face repository storage. It is not the size of one selected artifact.
2. **Weight formats**: The Quant column can show a quantization or a format such as `SAFE`, `ONNX`, or `NATIVE`. A repository can contain several formats.
3. **Category mapping**: The browser uses the Hugging Face `pipeline_tag`; some models can be miscategorized.
4. **Pagination**: Shows 20 models per page; use `l/h` or `→/←` to navigate
5. **Requires HF_TOKEN for high volume**: Anonymous access is rate-limited

## Troubleshooting

### "No models found"
- Check your `HF_TOKEN` is set
- Try a broader search query
- Check network connectivity

### "Rich library not available"
```bash
pip install rich
```

### "Profile not loaded"
- Check `profiles/*.env` files exist
- Ensure they have valid `PHYSICAL_RAM_GIB` and `GPU_MAPPABLE_GIB`

### Model added but not downloading
- Check the `files` pattern in registry matches actual HF files
- Run `./scripts/ai-stack model-sync <track>` manually

## Advanced Usage

### Custom Categories

Edit `scripts/model-browser.py` to add custom category filters:

```python
if category == ModelCategory.CUSTOM:
    pipeline_tags = ["your-custom-tag"]
```

### Adjust Size Filtering

Change the safety margin in `load_profiles()`:

```python
max_model = int(gpu_mappable * 0.85)  # Currently 85%
```

### Add More Profile Fields

Extend `HardwareProfile` dataclass and update the UI to display them.

## Integration with Other Tools

### After Adding Models

```bash
# Validate registry
./scripts/ai-stack registry sync

# Download all models in track
./scripts/ai-stack model-sync balanced

# Run tests
./scripts/ai-stack test llm/new-model

# Promote when ready
./scripts/ai-stack registry promote llm/new-model
```

### Before Removing Models

```bash
# Check if model is active
./scripts/ai-stack registry list --track active

# Demote if needed
./scripts/ai-stack registry demote llm/old-model

# Then remove via browser or CLI
./scripts/ai-stack registry remove llm/old-model
```

## Future Enhancements

- [ ] Category selection in UI
- [ ] Compare model performance metrics
- [ ] Batch add multiple models
- [ ] View model card in browser
- [ ] Download specific quantization variants
- [ ] Export registry to different formats
- [ ] Sync with multiple Hugging Face organizations

## See Also

- [Registry Management](REGISTRY-MANAGEMENT.md) - CLI-based registry operations
- [Model Lifecycle](MODEL-LIFECYCLE.md) - Full model workflow
- [Hardware Profiles](HARDWARE-PROFILES.md) - Profile configuration
