# Registry management workflow

The model registry is now managed through CLI tools that eliminate manual editing of multiple files.

## Overview

**Single source of truth**: `registry/models.yaml`

**Automatic generation**: `config/llama-swap.yaml` is generated from the registry

**Lifecycle tracking**: Tests are tracked in `tests/models.yaml` (active) and `tests/planned-models.yaml` (candidates)

## Quick commands

```bash
# List all models
./scripts/ai-stack registry list

# List by track
./scripts/ai-stack registry list --track active
./scripts/ai-stack registry list --track experimental

# Show model details
./scripts/ai-stack registry show llm/fast

# Validate registry integrity
./scripts/ai-stack registry sync
```

## Adding a new model

### 1. Add to registry

```bash
./scripts/ai-stack registry add llm/new-model \
  --track experimental \
  --role "chat-and-reasoning" \
  --engine "llama.cpp-vulkan" \
  --source "unsloth/NewModel-7B-GGUF" \
  --files "NewModel-7B-Q5_K_M.gguf" \
  --local-dir "models/llm/newmodel" \
  --license "Apache-2.0" \
  --weight 18
```

This creates:
- Registry entry in `registry/models.yaml`
- Planned test entry in `tests/planned-models.yaml`

### 2. Create test definition

Edit `tests/planned-models.yaml`:

```yaml
planned_tests:
  llm/new-model:
    status: pending
    created: 2026-12-06
    notes: "Candidate for fast-chat role"
    test_specs:
      - id: smoke
        required: true
      - id: quality
        required: true
      - id: performance
        required: true
```

### 3. Download and test

```bash
# Download the model
./scripts/ai-stack model-sync experimental

# Run tests (after implementing them)
./scripts/ai-stack test llm/new-model
```

## Promoting a model

When tests pass:

### 1. Mark test as implemented

Edit `tests/models.yaml`:

```yaml
tests:
  llm/new-model:
    status: active
    promoted: 2026-12-06
    specs:
      - id: smoke
        status: passed
      - id: quality
        status: passed
```

### 2. Promote via CLI

```bash
./scripts/ai-stack registry promote llm/new-model
```

This:
- Sets `enabled: true` in registry
- Moves test from planned to executable
- Updates track to `balanced`

### 3. Generate config

```bash
./scripts/ai-stack generate-config --apply
```

### 4. Restart gateway

```bash
./scripts/stop
./scripts/start
```

### 5. Verify

```bash
./scripts/ai-stack models
./scripts/ai-stack protocol smoke
```

## Demoting a model

```bash
./scripts/ai-stack registry demote llm/old-model
./scripts/ai-stack generate-config --apply
./scripts/stop && ./scripts/start
```

## Removing a model

```bash
# Remove from registry
./scripts/ai-stack registry remove llm/old-model

# Quarantine orphan files
./scripts/ai-stack model-prune all --apply
```

## Generating config

### Dry-run (preview)

```bash
./scripts/ai-stack generate-config
```

### Apply changes

```bash
./scripts/ai-stack generate-config --apply
```

### Check if up-to-date

```bash
./scripts/ai-stack generate-config --check
```

## Synchronized workflow

For a complete sync including model downloads:

```bash
# Dry-run validation
./scripts/sync-all.py

# Full sync with all steps
./scripts/sync-all.py --apply --sync-models --quarantine --recreate
```

## Registry fields

### Required fields

- `id`: Unique model identifier (e.g., `llm/fast`)
- `enabled`: `true` for active models, `false` for candidates
- `track`: `active`, `balanced`, `experimental`, or `staged`
- `lifecycle`: `executable` (active) or `candidate`
- `test_status`: `implemented` (active) or `planned` (candidate)

### Common fields

- `role`: Human-readable role description
- `engine`: Inference engine (e.g., `llama.cpp-vulkan`)
- `source`: Hugging Face repository
- `files`: List of exact file names
- `include`: File patterns (e.g., `Q4_K_M/*.gguf`)
- `local_dir`: Local directory path
- `license`: License identifier
- `approximate_weight_gib`: Size in GiB
- `ttl_seconds`: Unload timeout

### Optional fields

- `input_modalities`: `["text"]`, `["text", "image"]`, etc.
- `aliases`: API aliases
- `custom_name`: Override default display name
- `promotion_gate`: Required validation step

## Best practices

1. **Never edit `config/llama-swap.yaml` manually** - Always regenerate from registry

2. **Test before promoting** - Run full test protocol before enabling

3. **Keep rollback window** - Do not purge quarantine for 14 days

4. **Use tracks wisely**:
   - `active`: Production models (only 8 in reference config)
   - `balanced`: Candidates being evaluated
   - `experimental`: Research/backlog models
   - `staged`: Models awaiting specific infrastructure

5. **Validate before changes**:
   ```bash
   ./scripts/ai-stack registry sync
   ./scripts/ai-stack generate-config --check
   ```

## Migration from old workflow

If you have manually edited `templates/llama-swap.yaml`:

1. Backup your changes
2. Run the new generator:
   ```bash
   ./scripts/generate-llama-swap-from-registry.py --apply
   ```
3. Review the output
4. Update `MODEL_CONFIGS` in the generator script for any custom configurations

## Troubleshooting

### "Model not found in registry"

Run `./scripts/ai-stack registry sync` to check for missing test entries.

### "Config is out of date"

Run `./scripts/ai-stack generate-config --apply`

### "Missing model files"

Run `./scripts/ai-stack model-status` to see what's missing, then:
```bash
./scripts/ai-stack model-sync active
```

### Registry validation errors

```bash
./scripts/ai-stack registry sync
```

Fix reported issues in:
- `registry/models.yaml` (model entries)
- `tests/models.yaml` (active tests)
- `tests/planned-models.yaml` (candidate tests)
