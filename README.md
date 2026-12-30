# On-Demand Local AI Stack

Run local AI models behind one authenticated, OpenAI-compatible endpoint.
The stack loads models on demand and unloads inactive models.

The project also manages the complete local model lifecycle:

```text
Discover → Resolve → Install → Validate → Promote → Tune → Use
```

The model browser is the normal operation interface.
It removes the need to memorize model IDs or lifecycle commands.

> **Note:** This project uses simplified technical English that follows ASD-STE100 principles. The project does not claim formal ASD-STE100 certification. See the [technical writing standard](docs/WRITING-STANDARD.md).

## Feature highlights

### One local AI endpoint

- OpenAI-compatible `/v1` endpoint
- API-key authentication
- Open WebUI support
- Chat, vision, embedding, reranking, speech-to-text, and text-to-speech routes
- Canonical model IDs without duplicate aliases in model discovery

### On-demand model execution

- Start a model when the first request arrives
- Stop an inactive model after its TTL
- Use exclusive groups for large models
- Keep lightweight retrieval and speech models separate
- Check host memory and current AMD GTT use before model start
- Fit llama.cpp models to Vulkan device memory automatically

### Registry-led model lifecycle

- Use `registry/models.yaml` as the desired-state source
- Browse verified Hugging Face GGUF repositories
- Resolve complete quantization and shard sets
- Pin repository revisions and artifact manifests
- Install through a staging directory
- Verify installed files before activation
- Keep candidate models hidden until qualification passes
- Promote, demote, repair, reset, quarantine, and delete models from the UI

### Hardware profile analysis

- Detect physical and container-visible memory
- Detect Vulkan heaps and AMD TTM mapping
- Detect llama.cpp devices and model-storage capacity
- Generate a custom hardware profile
- Back up and update `.env`
- Restore `.env` if profile preflight fails
- Detect profile drift after kernel, driver, or memory-policy changes

### Functional qualification and promotion

- Generate functional smoke tests for discovered models
- Test load, API response, unload, and lifecycle behavior
- Store qualification evidence
- Require successful qualification before promotion
- Make promotion resumable and idempotent
- Verify exact model exposure in `/v1/models`
- Qualify structured tool calls before advertising tool support

### Local model autotuning

- Tune only validated and promoted models
- Search batch and micro-batch values
- Search context-cache RAM and reuse settings
- Measure prompt throughput and generation throughput
- Measure prefix-cache reuse
- Reject unstable or functionally incorrect candidates
- Save a report for each model and hardware fingerprint
- Apply only the best passing policy
- Restore the last known-good runtime definition after failure

### Long-context cache policy

Default chat-model policy:

```text
Preferred context:       1,048,576 tokens
Minimum fitted context:    524,288 tokens
Cache RAM:                   8,192 MiB
Context checkpoints:            64
Checkpoint step:              4,096 tokens
Cache reuse chunk:              256 tokens
Batch size:                   4,096
Micro-batch size:             1,024
KV cache:                      Q8_0
```

Automatic fitting can reduce the context when the model or Vulkan memory budget cannot support the preferred value.

### Safety and recovery

- Dry-run file inventory
- Quarantine before permanent deletion
- Complete lifecycle-state deletion
- Repair incomplete derived state
- Reset invalid models to candidate state
- Preserve installed files when a safe retry is possible
- Reject incomplete GGUF shard sets and partial component files
- Validate source YAML before lifecycle state changes

### Testing and continuous integration

- Endpoint-free model lifecycle simulation
- Registry and generated-config contract tests
- Deterministic configuration checks
- Structured chat and tool-call response tests
- Docker Compose rendering and gateway image build
- Runtime-flag checks inside the image
- Separate hardware-required test boundary
- Full local acceptance protocol for Vulkan hardware

## Reference hardware

The reference configuration uses:

- AMD Ryzen AI Max+ 395
- Radeon 8060S integrated GPU
- 128 GiB unified memory
- Approximately 96 GiB available to Vulkan
- Ubuntu
- Docker Compose

You can adapt the stack to discrete-GPU, unified-memory, or CPU-only systems.

## Active reference roles

| Model ID | Function | Engine |
|---|---|---|
| `llm/fast` | Fast chat and background tasks | llama.cpp Vulkan |
| `llm/reasoning` | Strong reasoning | llama.cpp Vulkan |
| `llm/coder` | Coding | llama.cpp Vulkan |
| `llm/vision` | Vision and OCR | llama.cpp Vulkan |
| `retrieval/embedding` | Embeddings | llama.cpp Vulkan |
| `retrieval/reranker` | Reranking | llama.cpp Vulkan |
| `speech/whisper-large-v3-turbo` | Speech-to-text | whisper.cpp Vulkan |
| `speech/kokoro` | Text-to-speech | audio.cpp CPU |

Only active models appear in `/v1/models`.
Candidate models remain hidden until qualification passes.

## Quick start

### 1. Install prerequisites

```bash
sudo apt update
sudo apt install -y docker.io docker-compose-v2 python3-pip python3-yaml vulkan-tools jq
sudo usermod -aG docker,video,render "$USER"
```

Log out. Then, log in again.

### 2. Create the environment file

```bash
cp .env.example .env
chmod 600 .env
```

Get the GPU group IDs:

```bash
getent group video
getent group render
```

Set `VIDEO_GID` and `RENDER_GID` in `.env`.

Generate an API key:

```bash
printf 'sk-%s\n' "$(openssl rand -base64 48 | tr -d '\n')"
```

Set the result as `AI_API_KEY` in `.env`.
Use at least 24 characters.

Set an absolute model directory:

```dotenv
MODEL_DIR=/srv/ai-models
```

Create the directory:

```bash
sudo mkdir -p /srv/ai-models
sudo chown "$USER:$USER" /srv/ai-models
```

### 3. Analyze the hardware

```bash
./scripts/ai-stack profile analyze
```

Create and apply a custom profile:

```bash
./scripts/ai-stack profile create \
  --name local-HOST \
  --apply
```

The profile tool creates an `.env` backup before it changes the environment.

### 4. Run preflight

```bash
./scripts/preflight
```

Expected key results:

```text
GPU_DEVICE                     OK
ENV_FILE                       OK
HF_CLIENT_RECEIVED             yes
```

### 5. Start the stack

```bash
./scripts/start
```

Check health:

```bash
curl -fsS http://127.0.0.1:9292/health
```

Expected result:

```text
OK
```

### 6. Open the model browser

```bash
./scripts/ai-stack model-browser
```

Use the browser to:

1. Discover a model.
2. Add it as a candidate.
3. Resolve and install it.
4. Validate it.
5. Promote it.
6. Tune it after promotion.
7. Use, demote, repair, reset, or remove it.

See [model operations](docs/MODEL-OPERATIONS.md).

### 7. Connect Open WebUI

Use this connection:

```text
Base URL: http://AI_HOST:9292/v1
API key:  AI_API_KEY from .env
Provider: Default
```

See [Open WebUI integration](docs/OPEN-WEBUI.md).

## Daily operations

```bash
./scripts/ai-stack status
./scripts/ai-stack models
./scripts/ai-stack logs
./scripts/ai-stack unload
./scripts/ai-stack model-browser
```

Run the full hardware acceptance protocol:

```bash
./scripts/ai-stack protocol full
```

Run local autotuning for one active model:

```bash
./scripts/ai-stack tune run MODEL_ID
```

Use `--apply` only when you want to apply the best passing result automatically.

## Documentation map

### Start and operate

| Document | Purpose |
|---|---|
| [Model operations](docs/MODEL-OPERATIONS.md) | Use the browser-led lifecycle. |
| [Profile wizard](docs/PROFILE-WIZARD.md) | Analyze hardware and create a profile. |
| [Open WebUI](docs/OPEN-WEBUI.md) | Connect Open WebUI and configure routes. |
| [Operations](docs/OPERATIONS.md) | Diagnose and recover runtime operations. |

### Models and performance

| Document | Purpose |
|---|---|
| [Context-reuse diagnostic](docs/CACHE-DIAGNOSTIC.md) | Run isolated asynchronous cache tests. |
| [Model autotuning](docs/MODEL-AUTOTUNING.md) | Tune promoted models on local hardware. |
| [Model runtime configuration](docs/MODEL-RUNTIME-CONFIG.md) | Review context, cache, and fitting policy. |
| [Model selection tools](docs/MODEL-SELECTION-TOOLS.md) | Create a candidate list. |
| [Model roster](docs/MODEL-ROSTER.md) | Review reference model roles. |
| [Unified model acquisition](docs/MODEL-ACQUISITION.md) | Review resolver and installed-state design. |
| [Hardware profiles](docs/HARDWARE-PROFILES.md) | Review profile examples and memory terms. |

### Test and develop

| Document | Purpose |
|---|---|
| [Automated test protocol](docs/AUTOMATED-TEST-PROTOCOL.md) | Run local functional tests. |
| [Continuous integration](docs/CONTINUOUS-INTEGRATION.md) | Review endpoint-free CI coverage. |
| [Architecture](docs/ARCHITECTURE.md) | Review the control and execution planes. |
| [Customization guide](docs/CUSTOMIZING.md) | Adapt the stack to another system. |
| [Source and deployment](docs/SOURCE-AND-DEPLOYMENT.md) | Synchronize source and runtime directories. |
| [Advanced recovery](docs/MODEL-RECOVERY.md) | Use commands when the browser cannot complete an operation. |

## Model-file safety

Use the model browser to review, quarantine, or permanently delete model files.

**Warning:** Permanent deletion cannot be reversed.

Move files to quarantine before permanent deletion.
See [advanced model recovery](docs/MODEL-RECOVERY.md) when the browser cannot start.

## Security

- Keep `.env` out of Git.
- Rotate a key if it appears in a log, issue, or chat.
- Bind the API to a trusted interface.
- Use a firewall or reverse proxy for external access.
- Keep model directories read-only in the inference container.
- Do not mount the Docker socket in the public gateway.
- Review model licenses before download or promotion.
- Do not add real credentials to CI workflow files.

## Project status

Text, vision, retrieval, and basic speech functions are active.
Image, video, music, and voice-cloning models remain candidates until their runtimes and tests are complete.

## Contributing

- Read [Contributing](CONTRIBUTING.md) before you open a pull request.
- Use the GitHub issue templates for bugs, candidates, and documentation changes.
- Read the [security policy](SECURITY.md) before you report a vulnerability.
- Follow the [code of conduct](CODE_OF_CONDUCT.md).

## Context-cache diagnostics and persistent helpers

Use [cache diagnostics](docs/CACHE-DIAGNOSTIC.md) to measure prefix reuse without changing production settings.
The [recorded controls](docs/CACHE-DIAGNOSTIC-RESULTS.md) distinguish model-unloading failures from incomplete size tests.
For local helpers that must remain resident alongside a large model, see the staged [persistent-helper migration](docs/PERSISTENT-LOCAL-HELPERS.md).
The migration generates a candidate only; validate the actual runtime and combined memory budget before deployment.

## Optional image integration

See [AIStation Image Router](docs/IMAGE-ROUTER.md) for the isolated Open WebUI pilot.
