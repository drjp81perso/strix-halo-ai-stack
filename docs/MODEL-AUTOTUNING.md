# Local model autotuning

Use local autotuning after a model passes validation and is promoted.
Autotuning is not a CI operation.
It requires the local model files, Vulkan hardware, and the running API.

## Browser procedure

1. Select an active model.
2. Press Space.
3. Select **Tune**.
4. Confirm the long-running operation.
5. Select whether the browser can apply the best passing result.

The tuner restarts the model for each candidate.
Do not start tuning during an active user conversation.

## Search stages

The tuner uses a staged search.
It does not test every possible combination.

### Batch candidates

```text
2048 / 512
4096 / 512
4096 / 1024
4096 / 2048
8192 / 1024
8192 / 2048
```

The first number is `--batch-size`.
The second number is `--ubatch-size`.

### Cache candidates

```text
Cache RAM:                8192, 12288, 16384 MiB
Context checkpoints:      64
Checkpoint minimum step:  4096 tokens
Cache reuse chunk:        256 tokens
```

The tuner keeps Q8 KV cache, Vulkan fitting, one slot, and the configured context policy.

## Workloads

Each candidate runs:

1. Model start and health check.
2. Functional model test.
3. Cold stable-prefix prompt.
4. Same prefix with a short suffix.
5. Changed-prefix control prompt.
6. Unload and restoration.

The tuner records:

- Prompt throughput
- Generation throughput
- Prefix reuse ratio
- Evaluated tokens on the second turn
- Memory reserve
- Functional result
- Failure signals

## Rejection signals

The tuner rejects a candidate for:

- Vulkan out-of-memory error
- Allocation failure
- Device loss
- Health-check failure
- Runtime exit
- Functional-test failure

The tuner does not try to repair an invalid model artifact.

## Scoring

The score uses:

- 40 percent prompt throughput
- 20 percent generation throughput
- 30 percent prefix reuse
- 10 percent memory reserve

A candidate must pass all functional checks before it receives a score.

## Results

Results are stored at:

```text
state/tuning/MODEL_ID/HARDWARE_FINGERPRINT.json
```

The result includes all attempts and the selected parameters.

## Safe apply

Apply changes only from a passing result.
The apply transaction:

1. Backs up the model runtime definition in memory.
2. Writes the selected parameters to `registry/models.yaml`.
3. Generates the runtime configuration.
4. Validates the repository.
5. Restarts the stack.
6. Runs the functional test.
7. Restores the previous runtime definition if a step fails.

## Advanced commands

Run tuning without automatic apply:

```bash
./scripts/ai-stack tune run MODEL_ID
```

Run tuning and apply the best passing result:

```bash
./scripts/ai-stack tune run MODEL_ID --apply
```

Review a saved report:

```bash
./scripts/ai-stack tune show state/tuning/REPORT.json
```

Apply an existing passing report:

```bash
./scripts/ai-stack tune apply state/tuning/REPORT.json
```
