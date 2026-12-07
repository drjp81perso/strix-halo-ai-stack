# Configuration reconciliation reference

Use the model browser for normal model operations.
Use `sync-all` only for deployment reconciliation or recovery.

## Dry run

```bash
./scripts/ai-stack sync-all
```

The command checks:

- Registry structure
- Test coverage
- Environment values
- Installed files
- Generated runtime configuration

The dry run does not download, move, or delete a model file.

## Apply reconciliation

**Caution:** Review the dry-run result before you apply changes.

```bash
./scripts/ai-stack sync-all --apply
```

## Optional actions

| Option | Action |
|---|---|
| `--sync-models` | Download the selected track before file validation. |
| `--track TRACK` | Select the track for download. |
| `--quarantine` | Move unreferenced files to quarantine. |
| `--recreate` | Recreate the gateway after successful validation. |

Example:

```bash
./scripts/ai-stack sync-all \
  --apply \
  --sync-models \
  --track active \
  --quarantine \
  --recreate
```

## Status terms

| Status | Meaning |
|---|---|
| `DRY-RUN` | The command did not request changes. |
| `NOT APPLIED` | Validation stopped the requested apply operation. |
| `APPLIED` | The command completed the requested apply operation. |

For model-specific recovery, see [Advanced model recovery](MODEL-RECOVERY.md).
