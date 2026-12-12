# Persistent local helpers: staged migration, not a live deployment

## Why this addresses the proven failure
The live reproduction showed that requesting the helper unloaded Qwen4. The identical Qwen4 prompt then re-evaluated all 5,198 tokens, instead of only 4. A different model ID is not isolation.

The documented llama-swap group mechanism supports:
```yaml
routing:
  router:
    use: group
    settings:
      groups:
        local-helpers-persistent:
          persistent: true
          swap: false
          exclusive: false
          members: [llm/qwen3_5_9b_kimi_k3_distilled_i1_]
```
- `persistent: true` prevents other groups from unloading this group's models.
- `swap: false` allows its helper members to stay resident together.
- `exclusive: false` prevents helper activity from unloading the larger-model groups.
- Helper `ttl: 0` disables idle expiry. Startup `hooks.on_startup.preload` loads the helper after startup/reload.
- Remove helpers from other routing groups; keep the heavyweight group's existing policy.

These semantics are documented in the upstream configuration reference. **The deployed binary must accept the candidate with `-validate` before it is applied.** Public current documentation is not proof of the installed gateway version. Matrix/custom routing is deliberately refused by the migration.

## Budgets
Start with one helper, not an unbounded collection.
- Helper context and minimum fit: 65,536 tokens; one slot.
- Helper RAM prompt cache: 512 MiB, eight checkpoints, 4,096-token minimum checkpoint spacing.
- Reserve at least 4,096 output tokens; include tools/templates in the actual input token budget. These settings do not automatically impose a WebUI output cap.
- Main model definitions and existing `admit-run` thresholds remain unchanged. No unlimited cache and no blanket admission bypass.
- Main actual slot was 1,048,576 tokens. Protect that measured capacity when testing co-residency; requested/advertised capacity alone is insufficient.

Current measured device counters (single Qwen4 resident) were about 41.5 GiB VRAM used of 96 GiB, and 1.64 GiB GTT used of 15.24 GiB. The aggregate gateway GPU-memory metric includes both classes. **Do not compare aggregate GPU usage to the GTT-only admission threshold.** Current large-model admission prefix was `admit-run 7 4`: at least 7 GiB host MemAvailable and at most 4 GiB current GTT use.

Co-residency remains unproven until helper model weights, KV memory, checkpoint state, both CPU caches and peak host memory are measured together. Pre-start admission alone is not a steady-state guarantee. If helper admission fails, keep the working model intact; do not simply raise limits. There will still be some GPU/CPU latency contention on shared hardware even when cache/residency isolation works.

## Generate the candidate from the REAL deployed config
The source checkout's model IDs differ from the live gateway. Do not replace the runtime config with the checkout's YAML or the example here.
```bash
python3 scripts/migrate-persistent-helpers.py \
  --base /ACTUAL_DEPLOYMENT/config/llama-swap.yaml \
  --output /PRIVATE_STAGING/config.persistent-helpers.yaml \
  --helper llm/qwen3_5_9b_kimi_k3_distilled_i1_
```
The tool refuses in-place overwrite, preserves nonhelper model definitions and credentials, and writes private candidate/manifest files. Its generated output may contain credentials already present in the input; keep it private. Review the diff. It changes no live file and runs no service command.

Identify the actual config/image through the runtime host's container mounts. Validate against the actual image, supplying its environment without logging secrets. A safe syntax-validation pattern, adjusted for the real paths/image, is:
```bash
docker run --rm --network none --entrypoint llama-swap \
  --env-file /ACTUAL_DEPLOYMENT/.env \
  -v /PRIVATE_STAGING/config.persistent-helpers.yaml:/candidate.yaml:ro \
  ACTUAL_GATEWAY_IMAGE -config /candidate.yaml -validate
```
This parser-only check must pass before any maintenance-window application. Verify `llama-server --help` supports the candidate flags too.

## Acceptance before returning helpers from cloud
1. Back up the actual deployed config and record its hash. Apply only in a planned window: config reload/restart may discard caches once.
2. Start with the helper's bounded context and record standalone memory peaks. Confirm TTL 0/preload and the persistent group are recognized.
3. Load a sacrificial large test model with the helper already resident; verify the large slot has not fitted down. Do not use an active private conversation for this validation.
4. Read-only preflight:
```bash
python3 scripts/verify-co-residency.py \
  --base http://AI_HOST:9292 \
  --main-model llm/qwen4_35b_a3b_gguf \
  --helper-model llm/qwen3_5_9b_kimi_k3_distilled_i1_ \
  --output co-residency-preflight.json
```
5. In a confirmed window, add `--allow-inference --confirm-maintenance`. The checker uses one small synthetic main prefix, three short helper calls, and identical main follow-ups. Both models must already be resident; it never calls model-control endpoints.
6. Require both models to remain resident throughout, >=95% main-prefix reuse after each helper call, unchanged measured main capacity, and a PID/start-time trace excluding silent restarts. Capture peak VRAM, GTT, host MemAvailable and swap/pressure concurrently.
7. Test representative larger prefixes with incremental warm-up and bounded cache-loss probes. A small pass is not a 460K-token restoration guarantee.
8. Only after these gates, point the actual helper selector back to the local helper. Check the actual helper selector, including tool-specific overrides, before changing provider settings.

## Rollback and fallback
Restore the exact backup in a maintenance window if validation fails, and keep helpers on cloud. A separate helper llama-swap instance is the fallback when the installed group engine lacks `persistent`. Separate processes prevent cross-gateway unloads, but still share hardware and need the same combined memory/admission tests.

## Verified here / blocked here
The migration and diagnostic tests are run with the project unit suite. Live co-residency has not been validated. The checker is read-only unless both inference and maintenance confirmations are supplied.

These tools do not apply persistent routing changes. Runtime parser validation, deployment and joint-residency acceptance require access to the actual runtime host, deployed configuration, image and Docker engine.

## Credentials

The verification client reads `CACHE_DIAG_TOKEN`, falling back to `AI_API_KEY`, from the process environment or project `.env`. Do not pass credentials in URLs or command arguments.
