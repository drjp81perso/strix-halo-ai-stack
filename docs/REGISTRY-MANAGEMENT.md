# Registry management reference

Use the model browser for normal registry changes.
The browser keeps the selected model ID during each operation.

See [Model operations](MODEL-OPERATIONS.md).

## Authority

`registry/models.yaml` is the source of desired model state.
Do not edit generated runtime configuration.

## Related state

| File | Purpose |
|---|---|
| `registry/models.lock.yaml` | Resolved repository revision and files |
| `state/models-installed.yaml` | Verified local installation |
| `tests/planned-models.yaml` | Candidate test definition |
| `tests/models.yaml` | Active test definition |

## Recovery commands

Use recovery commands only when the browser cannot complete an operation.
See [Advanced model recovery](MODEL-RECOVERY.md).
