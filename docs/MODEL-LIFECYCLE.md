# Model lifecycle reference

Use [Model operations](MODEL-OPERATIONS.md) for normal operations.
The model browser controls the normal lifecycle.

## Lifecycle

```text
Candidate → Resolved → Installed → Qualified → Active
```

See the [workflow chart](MODEL-OPERATIONS.md#workflow) for all forward,
rollback, removal, and recovery paths.

| State | Meaning |
|---|---|
| Candidate | The registry contains the model. The API does not expose it. |
| Resolved | The lock file contains the revision and complete artifact set. |
| Installed | The verified model files are in `MODEL_DIR`. |
| Qualified | The required local tests passed. |
| Active | The generated runtime configuration exposes the model. |
| Quarantined | The files are retained outside the active model directories. |

## State files

| File | Purpose |
|---|---|
| `registry/models.yaml` | Desired model state and runtime definition |
| `registry/models.lock.yaml` | Pinned revision and resolved artifacts |
| `state/models-installed.yaml` | Verified installed state |
| `tests/planned-models.yaml` | Candidate test definitions |
| `tests/models.yaml` | Active test definitions |

## Safety rules

- Add a discovered model as a candidate.
- Install all required shards before a test.
- Promote a model only after its tests pass.
- Remove API exposure before you move model files.
- Move files to quarantine before permanent deletion.

For command-line recovery, see [Advanced model recovery](MODEL-RECOVERY.md).
