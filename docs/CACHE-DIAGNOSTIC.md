# Autonomous context-reuse diagnostic

Use this diagnostic to investigate repeated prompt evaluation.
It runs in the background and does not apply configuration changes.

## Prerequisites

- Use an already running, dedicated test llama-server endpoint.
- Expose only the exact test model ID at that endpoint.
- Keep the test model outside the working model's exclusive routing group.
- Confirm enough memory for both models and their KV caches.
- Keep the test endpoint idle before the diagnostic starts.
- Use a separate Open WebUI test deployment, or verify isolated test routing.

**Caution:** A different model ID alone does not provide isolation.
The shared gateway can unload your working model when another exclusive model starts.
The diagnostic refuses the working endpoint and a shared test-model catalog.

A separate model can behave differently from the working model.
Its results identify controlled failure modes, not the exact cause of every production failure.

## Browser procedure

1. Select your active working model.
2. Press Space.
3. Select **Diagnose context reuse**.
4. Select **Start isolated test**.
5. Select the separate test model.
6. Enter its dedicated endpoint URL.
7. Enter the Open WebUI test URL.
8. Confirm service and Open WebUI isolation.

The browser returns immediately after it starts the worker.
You can continue using the working model.
The diagnostic sends no inference or model-control requests to that model.

The isolated test service must expose `/health`, `/v1/models`, and `/props`.
`/slots` supplies additional observations when available.
The diagnostic does not start or install the test service.

## Authentication

Use process environment variables or `.env` for the diagnostic credentials:

```dotenv
CACHE_DIAG_TOKEN=YOUR_ISOLATED_SERVER_TOKEN
OPENWEBUI_TOKEN=YOUR_OPENWEBUI_API_TOKEN
```

Do not put tokens in endpoint URLs or command arguments.
The job file and reports do not contain tokens.
Full prompts and response text are not stored.

Optional browser defaults:

```dotenv
CACHE_DIAG_BASE=http://TEST_HOST:9293
CACHE_DIAG_WEBUI_BASE=http://WEBUI_TEST_HOST:3000
```

These are independent services, not the working gateway.
The port numbers are examples.

## Shared configuration defaults

The browser and CLI use the same loader.
The priority is:

```text
Explicit job selection → non-empty process environment → .env → safe default
```

The loader does not write `.env`.
An empty inherited value does not hide a non-empty file value.
An explicit empty `--webui-base` skips the Open WebUI stage.

| Variable | Purpose | Default |
|---|---|---|
| `CACHE_DIAG_TEST_MODEL` | Exact isolated test model ID | Empty; selection required |
| `CACHE_DIAG_WORKING_MODEL` | Model ID to protect | Empty; browser uses selected model |
| `CACHE_DIAG_BASE` | Dedicated test-server URL | Empty; selection required |
| `CACHE_DIAG_WORKING_BASE` | Working gateway URL to exclude | Derived from `AI_BIND` and `AI_PORT` |
| `CACHE_DIAG_TOKEN` | Isolated test-server credential | Empty |
| `CACHE_DIAG_WEBUI_BASE` | Open WebUI instance URL | Empty; stage skipped |
| `OPENWEBUI_TOKEN` | Open WebUI API credential | Empty |
| `CACHE_DIAG_WEBUI_CHAT_PATH` | Open WebUI completion route | `/api/chat/completions` |
| `CACHE_DIAG_PROMPT_WORDS` | Synthetic prompt size | 4096 words |
| `CACHE_DIAG_REQUEST_TIMEOUT_SECONDS` | Per-request timeout | 180 seconds |
| `CACHE_DIAG_MAX_SECONDS` | Job runtime limit | 2400 seconds |

The browser preselects the configured test model.
It retains the selected working model instead of a conflicting file default.
It still asks for isolation confirmation on every new job.
Credentials cannot be supplied as job options.

After you configure `.env`, the CLI needs only safety confirmations:

```bash
./scripts/ai-stack cache-diagnostic start \
  --confirm-isolated-service \
  --confirm-isolated-webui-routing
```

Do not use these switches until service and Open WebUI routing isolation are verified.

## Test sequence

The diagnostic first calls the isolated endpoint directly.
It then repeats the sequence through Open WebUI.

Each sequence sends five synthetic requests:

1. A unique stable prompt prefix.
2. The same conversation with one short follow-up.
3. A short unrelated request to the test model.
4. The original follow-up again.
5. A control request with an early-prefix change.

The default prompt contains approximately 4,096 words.
The permitted range is 128–16,384 words.
The diagnostic does not automatically send a 460K-token prompt.
A cold request uses a unique prefix but does not clear the server cache.

## Open WebUI scope

The default route is `/api/chat/completions`.
For a version that uses the compatibility route, select `/api/v1/chat/completions` through the CLI.
An unsupported route is reported as inconclusive.

The API stage tests prompt processing, filters, and response forwarding.
It disables requested title, tag, and follow-up generation in the baseline.
The short unrelated request is an explicit diagnostic request, not a browser background task.

The stage does not prove that Open WebUI scheduled a real title or tag task.
That requires a request trace from the installed Open WebUI version.
Model routing and companion-task isolation must be verified before the operator confirms this stage.
The diagnostic never changes Open WebUI settings.

## Evidence

Each request records:

- Stage and diagnostic request ID
- Timestamp and HTTP status
- Finish reason and final-text presence
- Cached and newly evaluated tokens
- Cache-reuse ratio
- Elapsed time
- System-prompt, tool-schema, and message hashes
- Test-server properties and slot observations

The diagnostic uses `timings.cache_n` and `timings.prompt_n` when available.
It can also use `usage.prompt_tokens_details.cached_tokens`.
Missing counters mean **insufficient evidence**, not zero reuse.

Model-path and build observations cannot prove that a process never restarted.
A process-identity trace is required to exclude that cause conclusively.

## Findings

| Finding | Meaning |
|---|---|
| Reuse retained | The stable-prefix and interference tests retained useful cache. |
| Cache displacement observed | The unrelated request reduced reuse relative to the uninterrupted control. |
| Low stable-prefix reuse | Even the uninterrupted follow-up re-evaluated most of the prefix. |
| Open WebUI path difference | Direct reuse passed but the Open WebUI path did not. |
| Inconclusive | Counters, API support, or isolation evidence were insufficient. |

Reports give recommendations only.
They do not apply runtime, routing, or frontend changes.

## Progress and cancellation

Open **Diagnose context reuse** again to review or cancel the last job.
Results are saved after each request:

```text
benchmark-results/cache-diagnostic/RUN_ID/job.json
benchmark-results/cache-diagnostic/RUN_ID/report.json
benchmark-results/cache-diagnostic/RUN_ID/worker.log
```

The default request timeout is 180 seconds.
The default job limit is 2,400 seconds.
Cancellation prevents the next request.
The current bounded request can finish first.
The diagnostic does not unload a model to cancel inference.

## Advanced commands

Start both stages:

```bash
./scripts/ai-stack cache-diagnostic start \
  --test-model TEST_MODEL_ID \
  --direct-base http://TEST_HOST:9293 \
  --working-model WORKING_MODEL_ID \
  --working-base http://AI_HOST:9292 \
  --confirm-isolated-service \
  --webui-base http://WEBUI_TEST_HOST:3000 \
  --confirm-isolated-webui-routing
```

Review progress:

```bash
./scripts/ai-stack cache-diagnostic status benchmark-results/cache-diagnostic/RUN_ID
```

Review findings:

```bash
./scripts/ai-stack cache-diagnostic report benchmark-results/cache-diagnostic/RUN_ID
```

The report command shows concise findings.
Add `--full` only when you need all request and slot evidence.

Cancel:

```bash
./scripts/ai-stack cache-diagnostic cancel benchmark-results/cache-diagnostic/RUN_ID
```

The confirmation switches are safety attestations, not automatic routing configuration.
Do not set them until isolation is verified.

## Verified safety and attribution changes (candidate patch)

- Shared-gateway mode requires the exact test model to be already resident and refuses any other resident model. A model ID is not proof of isolation.
- Direct requests are rendered with `/apply-template` and counted with `/tokenize`; prompt tokens plus the 128-token generation reserve must fit the smallest observed slot. These endpoints do not evaluate prompts or change KV cache.
- Long-context inference is refused when exact tokenization or actual slot capacity is unavailable. Long Open WebUI requests remain blocked without upstream capture of its final transformed prompt.
- `history --ttl-seconds N` accepts a verified TTL. Without this option, TTL is observed only for the currently resident working model; otherwise it remains unknown. Current TTL is not proof of historical TTL.
- Historical losses include all supported candidate causes. Model changes are labelled correlation, not proven exclusive-group eviction. A short request and an idle-expiry candidate can coexist.
- Partial reuse is inconclusive, not automatically healthy. Cache counters alone do not prove a process never restarted.

This candidate is tested in an isolated workspace so existing user changes and the live deployment remain untouched. The context advertised by model discovery must be audited against `/slots`: requested or registry capacity can differ from fitted per-slot capacity. Do not fix this discrepancy by merely increasing parallel slots or advertising a larger window.
