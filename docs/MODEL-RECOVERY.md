# Advanced model recovery

Use these commands only when the model browser cannot complete an operation.
Use the browser for normal model operations.

## Check model state

```bash
./scripts/ai-stack modelctl status
```

## Resolve and install one model

```bash
./scripts/ai-stack modelctl resolve MODEL_ID \
  --profile profiles/HARDWARE_PROFILE.env

./scripts/ai-stack modelctl install MODEL_ID \
  --profile profiles/HARDWARE_PROFILE.env
```

## Validate the project

```bash
./scripts/validate
```

## Generate the runtime configuration

```bash
./scripts/ai-stack generate-config
```

## Review unreferenced files

```bash
./scripts/ai-stack modelctl prune
```

Expected result:

- The command lists each unreferenced file.
- The command does not move or delete a file.

## Move unreferenced files to quarantine

```bash
./scripts/ai-stack modelctl prune --apply
```

## Permanently delete quarantine

**Warning:** This operation permanently deletes model files.

```bash
./scripts/ai-stack modelctl purge \
  --older-than-days 14 \
  --apply
```

## Repair candidate test coverage

```bash
./scripts/ai-stack registry sync --repair
```

This command creates missing planned-test records.
It does not qualify or promote a model.
