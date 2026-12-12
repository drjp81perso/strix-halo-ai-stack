# Model browser

Use the model browser for normal model operations.
Do not memorize model IDs or lifecycle commands.

The current llama.cpp discovery view shows only verified GGUF repositories.
It rejects FP8 and SafeTensors repositories that do not contain a complete GGUF set.

```bash
./scripts/ai-stack model-browser
```

See [Model operations](MODEL-OPERATIONS.md) for the normal procedure.

## Controls

| Key | Action |
|---|---|
| Up or `k` | Select the previous row. |
| Down or `j` | Select the next row. |
| Left or `h` | Show the previous page. |
| Right or `l` | Show the next page. |
| Enter | Show model details. |
| `a` | Add a Hugging Face model. |
| `d` | Remove the selected registry model. |
| Space | Open eligible state transitions for the selected model. |
| `p` | Select the hardware profile. |
| `t` | Select the registry track. |
| `v` | Select the registry or Hugging Face view. |
| `x` | Open model actions and repair actions. |
| `/` | Search or filter the current view. |
| `q` | Exit the browser. |

## Display states

| State | Meaning | Eligible forward action |
|---|---|---|
| Candidate | The registry contains the model. | Resolve |
| Resolved | The lock file contains a complete artifact set. | Install |
| Installed | The local files passed installation checks. | Test |
| Qualified | The required test passed. | Promote |
| Active | The generated configuration exposes the model. | Use |
| Error | Lifecycle evidence is inconsistent. | Repair |

## Error recovery

Select **Repair registry and test coverage** in the action menu.

If the browser cannot start, use [Advanced model recovery](MODEL-RECOVERY.md).

## Authentication

Set `HF_TOKEN` in the process environment or `.env`.
The browser does not show or write the token.

## Asynchronous context-reuse test

Select an active working model and press Space.
Select **Diagnose context reuse**.
Use a separate, already running test service.
The diagnostic performs direct endpoint tests before Open WebUI API tests.
It does not change model configuration or restart the working model.
See [Autonomous context-reuse diagnostic](CACHE-DIAGNOSTIC.md).
