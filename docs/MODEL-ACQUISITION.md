# Unified model acquisition

The registry is the source of desired model state.
The lock file records the resolved Hugging Face revision and GGUF files.
The installed-state file records verified local artifacts.

## State files

| File | Purpose |
|---|---|
| `registry/models.yaml` | Desired models, roles, lifecycle, and runtime definitions |
| `registry/models.lock.yaml` | Resolved revisions, quantizations, shards, and projectors |
| `state/models-installed.yaml` | Verified local installation state |

## Normal workflow

### 1. Resolve a registered GGUF model

```bash
./scripts/ai-stack modelctl resolve llm/example \
  --profile profiles/unified-128gb.env
```

The resolver:

- Reads the Hugging Face repository from the registry.
- Uses `HF_TOKEN` from the process or `.env`.
- Groups complete GGUF quantization families.
- Rejects incomplete shard sets.
- Selects one quantization that fits the profile.
- Selects at most one projector.
- Pins the repository revision.
- Writes `registry/models.lock.yaml`.

The user does not select individual shards.

### 2. Install and verify

```bash
./scripts/ai-stack modelctl install llm/example \
  --profile profiles/unified-128gb.env
```

The installer:

1. Resolves the model when no lock entry exists.
2. Calls `hf download` with the pinned revision and complete file list.
3. Downloads into `MODEL_DIR/.staging/`.
4. Verifies file presence and reported sizes.
5. Moves files into the final directory.
6. Writes `state/models-installed.yaml`.

### 3. Generate runtime configuration

```bash
./scripts/ai-stack generate-config
./scripts/validate
```

Only enabled models with a `runtime_definition` appear in the generated config.
The registry is authoritative for these model definitions.

### 4. Restart and verify

```bash
./scripts/stop
./scripts/start
./scripts/ai-stack models
```

A downloaded candidate is not exposed until it is enabled and has a runtime definition.

## Inventory

```bash
./scripts/ai-stack modelctl status
./scripts/ai-stack modelctl status llm/example
```

## Remove a model

Remove the registry, lock, and installed-state entries:

```bash
./scripts/ai-stack modelctl remove llm/example
```

Remove and quarantine its installed files:

```bash
./scripts/ai-stack modelctl remove llm/example --quarantine
```

## Orphan cleanup

Review files that are not referenced by the lock file:

```bash
./scripts/ai-stack modelctl prune
```

Move them to quarantine:

```bash
./scripts/ai-stack modelctl prune --apply
```

Permanently delete quarantine after the rollback period:

```bash
./scripts/ai-stack modelctl purge --older-than-days 14 --apply
```

Use zero days only when immediate permanent deletion is intentional.

## Keyboard input

The browser consumes complete CSI and SS3 arrow sequences.
It supports these common sequences:

| Key | CSI | SS3 |
|---|---|---|
| Up | `ESC [ A` | `ESC O A` |
| Down | `ESC [ B` | `ESC O B` |
| Right | `ESC [ C` | `ESC O C` |
| Left | `ESC [ D` | `ESC O D` |

A standalone Escape key cancels the current menu.
The parser restores terminal settings after each key read.
