# Model operations

Use the model browser for normal model operations.
You do not have to enter a model ID or edit a YAML file.

## Start the browser

```bash
./scripts/ai-stack model-browser
```

The browser opens the registry view.
It selects the active track.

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

## Recover from an error

Select **Repair** in the browser.

The browser checks these items:

- Registry and test coverage
- Resolved artifact manifest
- Installed files
- Runtime configuration
- API exposure

The browser shows one repair action for each error.

## Advanced recovery

Use command-line operations only when the browser cannot start.
See [Advanced model recovery](MODEL-RECOVERY.md).
