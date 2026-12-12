# Recorded cache controls

These measurements were obtained on an AMD Radeon 8060S / Vulkan system with llama.cpp build `b1-26f27a0` and Open WebUI 0.14.0. They used a separate Qwen4 35B-A3B test model, not the protected uncensored working variant. They do not prove that every production failure has the same cause.

## Confirmed model-unloading failure

An identical 5,198-token prompt behaved as follows:

| Stage | Cached tokens | Evaluated tokens | Request time |
|---|---:|---:|---:|
| Before helper activation | 5,194 | 4 | 0.251 seconds |
| After the test model was unloaded | 0 | 5,198 | 43.212 seconds |
| After rewarming | 5,194 | 4 | 0.159 seconds |

The message hashes were identical. The test model disappeared from the gateway's resident-model list while the helper was resident. This demonstrates loss through model unloading, not a changed source prompt or a long idle interval. Increasing RAM prompt-cache capacity cannot preserve an unloaded process's in-memory state.

## Size controls

| Control | Result |
|---|---|
| Small direct and WebUI sequences | Thirty requests at 128, 4,096 and 16,384 synthetic words completed; stable follow-up reuse survived a short unrelated request. |
| Approximately 82K prompt tokens | After the unrelated request, 82,019 tokens were reused and only 4 evaluated in the follow-up control. |
| Approximately 164K prompt tokens | After the unrelated request, 163,952 tokens were reused and only 4 evaluated. |
| 327,732-token cold input | HTTP 200; cold evaluation took 476.371 seconds. Remaining retention checks were cancelled by the host-memory safety guard. |

The corrected 327K trial reached approximately 2.89 GiB host MemAvailable, below its 4 GiB soft guard. Its temperature peaked at 92 C; the preceding adaptive tests peaked at 93 C. The safety cancellation is not a demonstrated cache failure or a context-limit rejection. A prior worker's 327K step was deliberately cancelled before inference to hand off to the corrected tokenizer response limit.

The measured test-model slot was 1,048,576 tokens. Cache retention is demonstrated through approximately 164K; input acceptance is demonstrated through 327,732. Retention after interference at 327K and representative 460K-token restoration remain unverified. Cold prefill latency may exceed a client's timeout; measure the actual timeout before attributing a frontend failure.

## Other conditions still to measure

The matching llama.cpp source defaults to an 8,192 MiB RAM prompt cache, 32 checkpoints and 8,192-token checkpoint spacing. `server_prompt_cache::alloc` counts target state, draft state and retained checkpoints; it skips entries that exceed the memory budget. It can evict older entries or reduce the budget after allocation failure. Effective environment overrides were not independently excluded.

This is a concrete size-dependent mechanism, but no oversized-state warning was captured in these controls. A source-body hash also does not establish an unchanged final upstream WebUI token prefix. Trace actual rendered-prefix changes, checkpoint bytes, cache evictions, process identity and model residency in the next isolated test.

`--cache-reuse 0` disables the KV-shifting chunk-reuse option; it does not disable ordinary stable-prefix caching. Do not blindly raise cache/checkpoint limits or treat missing counters as a zero-cache result.

## Deployment status

The persistent-helper migration is a candidate, not an applied or runtime-validated fix. The documented group engine must support `persistent: true`, `swap: false` and `exclusive: false`, and the measured combined model/KV/cache memory must fit. See [persistent local helpers](PERSISTENT-LOCAL-HELPERS.md) for acceptance and rollback gates.

No credentials, full conversation prompts, model files or raw runtime captures are included with this record.
