# Continuous integration

The GitHub workflow validates source, lifecycle contracts, generated files,
and the container image without a local LLM endpoint.

## Workflow jobs

| Job | Checks |
|---|---|
| Source and documentation | Python, shell, YAML, JSON, links, and writing rules |
| Unit and lifecycle tests | All endpoint-free unit tests and model contracts |
| Generated configuration | Deterministic generation and repository validation |
| Compose and container build | Compose rendering, image build, and runtime flags |
| Model lifecycle simulation | State transitions, registry actions, resolver rules, and response contracts |
| Hardware inference boundary | Lists tests that require the AMD self-hosted runner |

## Endpoint-free model tests

CI checks these model properties without model files:

- Registry IDs are unique.
- Enabled models equal generated config models.
- Active models have executable tests.
- Candidate models have planned tests.
- Active models do not keep stale planned tests.
- Runtime commands contain required flags.
- Runtime commands do not contain forbidden flags.
- Runtime model paths do not contain wildcards.
- Advertised context matches `--ctx-size`.
- Tool support requires Jinja templates.
- Resolved manifests contain the primary file.
- Resolved shard sets are complete.
- Routing groups contain only configured models.
- One model does not appear in multiple groups.

CI also simulates:

- Candidate, resolved, installed, qualified, active, and error states
- Repair and reset transitions
- Install, remove, quarantine, demote, and idempotent promotion
- GGUF resolution and explicit non-GGUF resolution
- Chat smoke-test responses
- Structured tool-call responses
- Model-catalog formatting and exposure checks
- Profile and authentication behavior

## Hardware-required tests

GitHub-hosted runners cannot validate these items:

- Vulkan device discovery
- GGUF model loading
- Prompt ingestion
- Token generation
- Context-cache reuse
- Multimodal inference
- Speech inference
- GPU memory return
- Thermal behavior
- Local throughput

Run these tests on the AMD host:

```bash
./scripts/ai-stack protocol full
```

A future self-hosted runner can execute this protocol after model files and
hardware access are available.

## Security

The workflow uses placeholder API values.
It does not require `HF_TOKEN`, model files, or production credentials.
Do not add real credentials to workflow files.

## CI environment

CI installs dependencies from `requirements-ci.txt`.
Pip caching uses that file as its cache key.

`scripts/ci-environment.py` creates a private `.env` for each job.
It generates a random test API key and leaves `HF_TOKEN` empty.
It does not display credentials or read a production `.env`.
The static acceptance protocol uses the same setup.

## Cache diagnostic simulation

CI starts local mock HTTP servers, not an LLM endpoint.
The tests verify direct and Open WebUI request ordering, cache measurements,
isolation guards, detached execution, cancellation, and safe reports.
They do not prove real model-cache performance.
See [Autonomous context-reuse diagnostic](CACHE-DIAGNOSTIC.md).
