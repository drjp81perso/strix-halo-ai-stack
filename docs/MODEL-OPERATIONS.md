# Model operations

Use the model browser for normal model operations.
You do not have to enter a model ID or edit a YAML file.

## Start the browser

```bash
./scripts/ai-stack model-browser
```

The browser opens the registry view.
It selects the active track.

## Workflow

```mermaid
flowchart LR
    DISCOVER[Hugging Face discovery] -->|Add| CANDIDATE[Candidate]
    CANDIDATE -->|Resolve| FORMAT{Artifact definition}

    FORMAT -->|GGUF repository| GGUF[Select quantization and all shards]
    FORMAT -->|Exact file list| EXPLICIT[Pin exact BIN, ONNX, SafeTensors, or GGUF files]

    GGUF --> RESOLVED[Resolved]
    EXPLICIT --> RESOLVED
    RESOLVED -->|Install and verify| INSTALLED[Installed]
    INSTALLED -->|Run required test| QUALIFIED[Qualified]
    QUALIFIED -->|Promote| ACTIVE[Active]
    ACTIVE -->|Use| CONSUME[OpenAI-compatible API]

    ACTIVE -->|Demote| QUALIFIED
    RESOLVED -->|Return| CANDIDATE

    CANDIDATE -->|Remove| REMOVED[Removed]
    RESOLVED -->|Remove| QUARANTINE[Quarantined]
    INSTALLED -->|Remove| QUARANTINE
    QUALIFIED -->|Remove| QUARANTINE
    ACTIVE -->|Remove exposure first| QUARANTINE
    QUARANTINE -->|Restore| CANDIDATE
    QUARANTINE -->|Permanently delete| DELETED[Deleted]

    ERROR[Error] -->|Repair| CANDIDATE
    FORMAT -. resolution error .-> ERROR
    RESOLVED -. install error .-> ERROR
    INSTALLED -. test error .-> ERROR
    QUALIFIED -. promotion error .-> ERROR
```

**Note:** The GGUF resolver processes only GGUF repositories.
The explicit-file path processes files such as Whisper `.bin` files.
Do not send an explicit `.bin` file to the GGUF resolver.

## Model states

| State | Meaning | Next action |
|---|---|---|
| Not added | The model is only in Hugging Face. | Add |
| Candidate | The registry contains the model. | Install |
| Installed | The local files are complete. | Test |
| Qualified | The required tests passed. | Promote |
| Active | The API exposes the model. | Use |
| Quarantined | The files are retained for rollback. | Restore or permanently delete |

## State action

Select a model in the registry view.
Press Space to open the state action.

The browser shows only eligible adjacent transitions.
For example, an installed model can show **Test** but cannot show **Promote**.

Promotion is idempotent.
Before validation, promotion repairs missing planned-test records for other candidates.
It also removes a stale planned-test record from the promoted model.
If promotion stops after a partial success, select **Finish promotion**.
The browser safely repeats registry, configuration, validation, restart,
and exposure-check stages.

## Add and use a model

1. Press `a`.

   The browser opens the Hugging Face view.

2. Search for a model.

   The browser shows compatible repositories.

3. Select the model and press `a`.

   The browser adds the model as a candidate.

4. Select the candidate and press Space.
5. Select **Resolve**.

   The resolver selects all required shards.
   It creates the runtime definition and executable smoke test.

6. Press Space and select **Install**.

7. Select the installed model and press Space.
8. Select **Test**.

   The browser loads the model and runs the required test.
   The browser records the qualification result.

9. Press Space and select **Promote** after the test passes.

   The browser generates the runtime configuration.
   It restarts the gateway.
   It checks that the API exposes the model.

10. Press Space and select **Use**.

   The browser shows the model ID and API status.

## Remove a model

**Caution:** Permanent deletion cannot be reversed.

1. Select the model in the registry view.
2. Press `d`.
3. Select one action:

   | Action | Result |
   |---|---|
   | Remove reference | Keep the local files. |
   | Move to quarantine | Remove the model and keep its files for rollback. |
   | Permanently delete | Remove the model and delete its files. |

4. Confirm the selected action.

The browser removes API exposure before it moves or deletes files.

Deletion also removes all lifecycle evidence:

- Registry entry
- Artifact lock
- Installed-state record
- Qualification record
- Promotion record
- Planned and executable test records
- Generated runtime exposure

If you add the same model ID again, it starts as a new candidate.

## Recover from an error

Select **Repair** in the browser.

If a model is qualified but cannot show **Promote**, Repair rebuilds the runtime
definition and executable test from the existing artifact lock.
It does not download the model again.

The browser checks these items:

- Registry and test coverage
- Resolved artifact manifest
- Installed files
- Runtime configuration
- API exposure

The browser shows two recovery actions for an invalid state:

| Action | Result |
|---|---|
| Repair | Rebuild safe derived state from available evidence. |
| Reset to candidate | Remove all derived state and start the lifecycle again. |

Reset keeps the downloaded model files by default.
The next Install action can reuse files only when they match the new artifact lock.
An `invalid-artifact` failure removes the stale lock and installed-state record.
The resolver also rejects partial component files such as `trunk40-*.gguf`.

A failed qualification always changes the UI state to **Error**.
It does not remain in **Installed → Test**.
Use **Repair** or **Reset to candidate**.

If a test fails before the model starts, the qualification record contains:

- The failure class
- A recent gateway log excerpt
- The tested model revision

Common failure classes are admission denial, memory fit, artifact path,
unsupported architecture, runtime start, and test contract.

The generated candidate test uses a functional chat smoke contract.
It does not prove tool-call support.

New models advertise `tools: false` by default.
Run the structured tool qualification before you enable tool use:

```bash
./scripts/ai-stack modelctl qualify-tools MODEL_ID
```

The tool test requires one complete `write_file` call with valid JSON.
If the test fails, the runtime keeps `tools: false`.
It accepts a non-empty response with `stop` or `length` completion.
Use an exact-text contract only when a model has an explicit exact-output requirement.

## Advanced recovery

Use command-line operations only when the browser cannot start.
See [Advanced model recovery](MODEL-RECOVERY.md).
