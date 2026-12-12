# Model runtime configuration

Use `.env` to set the runtime context policy for each local language model.

Do not edit the generated `config/llama-swap.yaml` file. The generator replaces its content.

When you add a flag to a folded YAML command, indent it under `cmd: >-`:

```yaml
cmd: >-
  llama-server
  --batch-size 4096
  --ubatch-size 1024
```

Do not put a runtime flag at column 1.
The configuration generator now validates source YAML before qualification changes model state.

## Long-context default

The default chat-model policy is:

```text
Context:                 1,048,576 tokens
Minimum fitted context:    524,288 tokens
Cache RAM:                   8,192 MiB
Context checkpoints:            64
Checkpoint minimum step:      4,096 tokens
Cache reuse chunk:              256 tokens
Batch size:                   4,096
Micro-batch size:             1,024
KV cache:                      Q8_0
```

Automatic fitting can reduce the context when a model or device-memory budget
cannot support the preferred value.

These defaults do not apply to embeddings, reranking, speech, or audio models.

## Configuration variables

| Model | Preferred context | Minimum fitted context | Other setting |
|---|---|---|---|
| `llm/fast` | `LLM_FAST_CONTEXT_SIZE` | Not applicable | None |
| `llm/reasoning` | `LLM_REASONING_CONTEXT_SIZE` | `LLM_REASONING_FIT_CONTEXT` | `LLM_REASONING_BUDGET` |
| `llm/coder` | `LLM_CODER_CONTEXT_SIZE` | `LLM_CODER_FIT_CONTEXT` | None |
| `llm/vision` | `LLM_VISION_CONTEXT_SIZE` | `LLM_VISION_FIT_CONTEXT` | None |

The preferred context sets `--ctx-size`. The minimum fitted context sets `--fit-ctx`.

The output-token limit is not a server profile setting. Set `max_tokens` in the client request or in the Open WebUI model preset.

## Show a model policy

```bash
./scripts/ai-stack model-config show llm/coder
```

Use JSON output for automation:

```bash
./scripts/ai-stack model-config show llm/reasoning --json
```

## Change a model policy

Set a 64K preferred context and a 32K fitting floor:

```bash
./scripts/ai-stack model-config set \
  llm/coder \
  --context 65536 \
  --fit-context 32768
```

Change the reasoning budget:

```bash
./scripts/ai-stack model-config set \
  llm/reasoning \
  --reasoning-budget 1536
```

The command edits `.env`. It rejects a fitting floor that is larger than the preferred context.

## Apply a model policy

```bash
./scripts/ai-stack model-config apply llm/coder
```

The command does these actions:

1. Generates `config/llama-swap.yaml` from the template and `.env`.
2. Validates the complete deployment configuration.
3. Waits for the configuration watcher.
4. Unloads only the selected model.
5. Leaves the gateway and other services running.

The next request loads the selected model with the new context policy.

A full container recreation is not required.

Recreate the gateway only when you change its image, Compose service, or container environment.

## Capacity warning

A larger context increases KV-cache memory use.
Q8 KV cache controls this growth better than F16 KV cache.
Test each model after a context or cache-policy change.

```bash
./scripts/ai-stack test llm/coder
./scripts/ai-stack protocol openwebui
```

Automatic fitting can reduce the preferred context to the configured fitting floor.

To guarantee the preferred context, set both values to the same number. The model can fail to load when that fixed allocation does not fit.

## Required context capacity

The preferred context is 1,048,576 tokens.
The default required context is 524,288 tokens.
Use `LLM_DEFAULT_FIT_CONTEXT` to set this lower limit.

Required context is a workload constraint, not a speed optimization.
Do not reduce it to make a short benchmark pass.
A model can override `target_context` and `required_context` in the registry.
The required value must not exceed the preferred value.

**Caution:** A model can fail to load if its memory budget cannot support the required context.
Automatic fitting does not extend the model's supported context length.
Check the startup `n_ctx_slot` value and test a representative long request.
Do not advertise capacity from a short smoke test alone.

The local autotuner is not part of the current main branch.
Its future acceptance gate must reject settings below the required context.
Performance improvements must not override this requirement.

## Existing deployments

Existing `.env` values override the new defaults.
Review these values before generation:

```dotenv
LLM_DEFAULT_CONTEXT_SIZE=1048576
LLM_DEFAULT_FIT_CONTEXT=524288
LLM_REASONING_FIT_CONTEXT=524288
LLM_CODER_FIT_CONTEXT=524288
LLM_VISION_FIT_CONTEXT=524288
```

Existing explicit runtime commands in the registry retain their numeric settings.
Update their `--fit-ctx` value when the workload needs the new minimum.
Do not edit the generated configuration directly.
