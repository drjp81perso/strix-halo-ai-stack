# Release Notes

All notable changes to this project are documented below. This changelog follows [Semantic Versioning](https://semver.org/) conventions.

## Unreleased: image router 0.1.0

`66b86bc` adds a disabled image Pipe, command Filter and offline tests. No service changes.

## [0.0.1] - 2026-11-19

**Commit:** `9a32d49`

### Initial Release

Initial creation of the Strix Halo local AI stack project.

**Features:**
- Complete project scaffolding and directory structure
- Docker and Docker Compose configuration for containerized deployment
- Base model registry with support for three tiers: stable, frontier, and lab models
- Initial environment configuration templates
- Core CLI scripts for stack management (admit-run, ai-stack, check-models, download-models, generate-config)
- Architecture and operations documentation
- Validation and testing documentation

**Files Added:**
- Project root: `.env.example`, `.gitignore`, `README.md`, `LICENSE`, `Dockerfile`, `compose.yaml`
- Configuration: `config/audiocpp.json`, `config/llama-swap.yaml`
- Registry: `registry/models.yaml`, `registry/models-v2.2026-11-stable.yaml`, `registry/models-v3.2026-11-frontier.yaml`, `registry/models-v4.2026-11-lab.yaml`
- Scripts: Core CLI framework and utilities
- Documentation: Architecture, operations, testing, and validation guides

---

## [0.0.2] - 2026-11-19

**Commit:** `71980d6`

### Content Synchronization

Updated and synchronized all configuration files and documentation across the project.

**Changes:**
- Updated environment examples and Docker configuration
- Refined model registry definitions across all tiers
- Enhanced documentation with operational insights
- Synchronized configuration files with current stack state

---

## [0.0.3] - 2026-11-19

**Commit:** `e185a96`

### Coding Robustness and Hardware Profiles

Added comprehensive testing protocols, hardware profiles, and operational documentation.

**Features:**
- Hardware profile configurations for discrete GPUs (8GB, 12GB, 16GB, 24GB, 48GB) and unified memory systems (32GB, 64GB, 128GB)
- New scripts: `apply-profile` command for hardware-aware configuration
- Automated test protocol documentation for validation workflows

**Documentation Added:**
- `AUTOMATED-TEST-PROTOCOL.md` - Test execution and validation procedures
- `CUSTOMIZING.md` - Customization guidelines
- `EXPOSED-MODEL-TEST.md` - Model exposure testing procedures
- `HARDWARE-PROFILES.md` - Hardware configuration profiles
- `MODEL-ROSTER.md` - Available model specifications
- `OPEN-WEBUI.md` - Open WebUI integration guide
- `REFERENCE-STRIX-HALO.md` - Reference documentation

**Files Modified:**
- Enhanced scripts for robustness and error handling
- Updated environment configuration examples
- Improved testing procedures

---

## [0.0.4] - 2026-11-21

**Commit:** `e075b8e`

### Community Standards and GitHub Configuration

Added community contribution standards, issue templates, and GitHub Actions workflows.

**Features:**
- GitHub Actions static validation workflow for automated testing
- Issue templates for bug reports, documentation, and model candidate submissions
- Pull request templates
- Community contribution guidelines and code of conduct
- Security policy documentation
- Dependabot configuration for automatic dependency updates

**Documentation Added:**
- `CODE_OF_CONDUCT.md` - Community code of conduct
- `CONTRIBUTING.md` - Contribution guidelines
- `SECURITY.md` - Security policy
- `HARDWARE-MODEL-SELECTION-2026-11-21.md` - Model selection guidance
- `MODEL-LIFECYCLE.md` - Model lifecycle management
- `MODEL-SELECTION-TOOLS.md` - Tools for model selection
- `OPEN-WEBUI-PRESETS.md` - WebUI preset configurations
- `WRITING-STANDARD.md` - Documentation writing standards

**GitHub Infrastructure:**
- `.github/workflows/static-validation.yml` - CI/CD workflow
- `.github/dependabot.yml` - Automated dependency updates
- Issue and PR templates for consistent community interactions

---

## [0.0.5] - 2026-11-21

**Commit:** `cce0d9f`

### GitHub Actions Upgrade: actions/checkout v7

Updated GitHub Actions to use latest versions for improved security and compatibility.

**Changes:**
- Bumped `actions/checkout` from v4 to v7 in CI/CD workflows
- Improved GitHub Actions security and performance

---

## [0.0.6] - 2026-11-21

**Commit:** `bea2a44`

### GitHub Actions Upgrade: actions/setup-python v7

Updated Python setup action to latest stable version.

**Changes:**
- Bumped `actions/setup-python` from v5 to v7 in CI/CD workflows
- Enhanced Python environment setup reliability

---

## [0.0.7] - 2026-11-21

**Commit:** `367b3b8`

### Merge: Dependabot PR #1

Merged automated actions/checkout dependency update.

**Changes:**
- Integration of GitHub Actions v7 upgrades from dependabot PR #1

---

## [0.0.8] - 2026-11-21

**Commit:** `7d62832`

### GitHub Actions Upgrade: actions/setup-python v7 (Retry)

Additional update of setup-python action configuration.

**Changes:**
- Refined `actions/setup-python` configuration to v7
- Ensured consistent CI/CD environment across workflows

---

## [0.0.9] - 2026-11-21

**Commit:** `0a37d32`

### Merge: Dependabot PR #2

Merged automated actions/setup-python dependency update.

**Changes:**
- Integration of GitHub Actions setup-python v7 upgrades from dependabot PR #2

---

## [0.0.10] - 2026-11-21

**Commit:** `f1b193b`

### Merge: CI/CD Conflict Resolution

Resolved merge conflicts between dependabot branch and main GitHub Actions workflows.

**Changes:**
- Reconciled `.github/workflows/static-validation.yml` between branches
- Ensured consistent CI/CD configuration

---

## [0.0.11] - 2026-11-21

**Commit:** `3f674cd`

### Bash Script Fixes

Fixed shell script syntax and compatibility issues across CLI tools and tests.

**Changes:**
- Fixed bash syntax errors in all scripts directory tools
- Updated `admit-run`, `ai-stack`, `apply-profile`, `check-docs.py`, `check-models`, `check-runtime-flags`, `download-models`, `generate-config`, `model-manager.py`, `preflight`, `registry-report`, `start`, `status`, `stop`, `test-api`, `test-coverage`, `test-environment`, `test-protocol`, `unload`, and `validate`
- Fixed test suite scripts (`tests/exposed.py`, `tests/openwebui_burst.py`, `tests/run.py`)
- Improved shell script robustness and error handling

---

## [0.0.12] - 2026-11-21

**Commit:** `c8f456e`

### Additional Bash Script Corrections

Further refinement of shell script compatibility and CI/CD integration.

**Changes:**
- Additional corrections to bash script syntax across tools and tests
- Updated `.github/workflows/static-validation.yml` for improved linting
- Enhanced script compatibility and validation procedures
- Refined test execution procedures

---

## [0.0.13] - 2026-11-21

**Commit:** `e81b9b9`

### Restore Script Executable Permissions

Restored executable file permissions on all CLI scripts for proper execution.

**Changes:**
- Fixed executable permissions on all bash scripts in `scripts/` directory
- Restored executable permissions on test scripts
- Ensured scripts are runnable via `./scripts/command` syntax
- All 20+ CLI tools and utilities now have correct permissions

---

## [0.0.14] - 2026-11-21

**Commit:** `1d3f0f9`

### EditorConfig and Git Attributes

Added editor configuration standards and git attributes for consistent formatting.

**Features:**
- `.editorconfig` - Editor configuration for consistent code style across different editors
- `.gitattributes` - Git attributes for proper line ending handling and file classification
- Ensures consistent formatting across team and development environments

---

## [0.0.15] - 2026-11-21

**Commit:** `49c6aed`

### One-Command LLM Upgrade Feature

Introduced simplified LLM model upgrade workflow with new CLI command.

**Features:**
- New script: `scripts/upgrade-target-llms.py` - Automated LLM upgrade orchestration
- Unified upgrade command accessible via `./scripts/ai-stack upgrade`
- Simplified process for upgrading language models in the stack

**Documentation Added:**
- `docs/ONE-COMMAND-LLM-UPGRADE.md` - Complete upgrade workflow and usage guide

**Files Modified:**
- Updated `README.md` with upgrade command documentation

---

## [0.0.16] - 2026-11-21

**Commit:** `001a496`

### Transactional LLM Upgrades with Rollback Support

Enhanced LLM upgrade functionality with git-independent transactional semantics and rollback capabilities.

**Features:**
- Transactional upgrade mechanism for safe, recoverable model updates
- Git-independent deployment workflow for production environments
- Local file snapshots for automatic rollback on upgrade failure
- Explicit semantic diagnostics for failed model responses
- Enhanced test coverage for upgrade procedures

**Documentation Added:**
- `docs/SOURCE-AND-DEPLOYMENT.md` - Source-to-deployment architecture and rsync separation
- `docs/UPGRADE-RESULTS.md` - Upgrade result analysis and performance metrics

**Files Modified:**
- Enhanced `scripts/upgrade-target-llms.py` with transaction management
- Updated upgrade documentation with new capabilities
- Improved test suite for upgrade validation

**Key Changes:**
- Separation of source (registry) and runtime (deployment) model paths
- Local snapshots enable safe rollback without git history modifications
- Qualified deployment workflow for production environments

---

## [0.0.17] - 2026-11-21

**Commit:** `fe6f38c`

### Test Fixes and Stability Improvements

Fixed test execution issues and improved model testing stability.

**Changes:**
- Fixed model manager testing procedures in `scripts/model-manager.py`
- Corrected upgrade test flows in `scripts/upgrade-target-llms.py`
- Updated test model specifications in `tests/models.yaml`
- Enhanced test runner with improved error handling in `tests/run.py`
- Updated upgrade documentation for clarity

---

## [0.0.18] - 2026-11-21

**Commit:** `4917fe9`

### Copilot Recommended Improvements

Applied code quality and configuration improvements recommended by Copilot AI analysis.

**Features:**
- Added `LICENSE` file for explicit software licensing
- New script: `scripts/update-manifest` - Automated manifest validation and updates
- Improved environment configuration examples

**Changes:**
- Enhanced `scripts/test-environment` with better diagnostics
- Improved `scripts/upgrade-target-llms.py` with robustness enhancements
- Updated test runner with improved reliability
- Refined `.env.example` with better documentation
- Updated `README.md` with improved clarity

---

## [0.0.19] - 2026-11-27

**Commit:** `92352d4`

### Configuration Synchronization Foundation

Introduced the foundation for unified configuration management with initial sync-all command infrastructure.

**Features:**
- New script: `scripts/sync-all.py` (498 lines) - Main orchestration for configuration synchronization
- Added `sync-all` command routing in `scripts/ai-stack`
- Initial implementation of four-path configuration reconciliation

**Documentation Added:**
- `docs/SYNC-ALL.md` - Comprehensive sync-all usage and workflow documentation

**Key Capabilities (Foundation):**
- Registry (registry/models.yaml) validation
- Template (templates/llama-swap.yaml) reconciliation
- Environment (.env) variable validation
- Physical file (MODEL_DIR/) detection

---

## [0.0.20] - 2026-11-27

**Commit:** `894f4c4`

### Complete Configuration Synchronization System

Fully implemented unified configuration reconciliation system with comprehensive validation and synchronization.

**Features:**
- Complete `sync-all` command for reconciling all four configuration paths
- Dry-run mode by default (safe inspection without changes)
- Registry structure and test coverage validation
- Template-registry alignment verification for enabled models
- Environment variable reference validation
- Missing model artifacts and orphan file detection
- Automatic `config/llama-swap.yaml` generation and validation
- Optional actions: `--apply`, `--sync-models`, `--quarantine`, `--recreate`
- Timestamped results saved to `benchmark-results/sync-all-*/results.json`

**Documentation Enhancements:**
- Updated all architecture and configuration documentation
- Added `docs/ENVIRONMENT.md` - Complete environment variable reference
- Added `docs/MODEL-RUNTIME-CONFIG.md` - Runtime model configuration guide
- Enhanced existing documentation with sync-all integration guidance

**Use Cases Enabled:**
- Daily health checks before making changes
- Pre-deployment validation to catch configuration drift early
- Adding/promoting new models with full validation
- Recovering from configuration drift scenarios
- Complete synchronized deployment with model downloads and gateway restart

**Files Modified:**
- Updated `.env.example` with comprehensive environment variable documentation
- Enhanced `compose.yaml` with improved service configuration
- Updated `config/llama-swap.yaml` with current schema
- Comprehensive documentation updates across 15+ docs files
- Updated registry with refined model definitions

---

## [0.0.21] - 2026-11-27

**Commit:** `b5ef7ab`

### Baseline Checkpoint

Agent host baseline checkpoint capturing complete project state.

**Changes:**
- Full project snapshot captured at agent host session `575b8aa7-25cf-4cb5-aac8-2e40341e54ac`
- Represents complete validated state of all project components
- All prior features and fixes consolidated in this checkpoint

---

## [0.0.22] - 2026-12-07

### Unified Model Acquisition Lifecycle

Made `registry/models.yaml` authoritative for model intent and runtime definitions.
Added a unified lifecycle for model discovery, resolution, installation, inventory,
configuration, quarantine, and removal.

**Model acquisition:**

- Added `model_resolver.py` for profile-aware Hugging Face GGUF resolution.
- Added GGUF repository filtering and quantization-family grouping.
- Added complete shard-set detection and rejection of incomplete sets.
- Added profile-based quantization selection with projector size accounting.
- Added revision pinning and resolved artifact records in `registry/models.lock.yaml`.
- Added explicit artifact resolution for `.bin`, ONNX, SafeTensors, and exact GGUF files.
- Fixed Whisper installation. Exact `.bin` entries no longer use the GGUF resolver.
- Added `modelctl.py` as the unified model lifecycle controller.
- Added verified staging installs and `state/models-installed.yaml` state tracking.
- Added registry-aware inventory, orphan detection, quarantine, removal, and purge.

**Registry and runtime configuration:**

- Made enabled model runtime definitions part of the authoritative registry.
- Added deterministic registry-based runtime rendering with `render-config.py`.
- Replaced the competing model configuration generation paths.
- Changed `sync-all` to download requested models before file validation.
- Corrected dry-run summaries that incorrectly reported an applied operation.
- Added planned-test repair for candidate entries created by older browser versions.

**Terminal model browser:**

- Added a registry-first terminal model browser with active track selected by default.
- Added Hugging Face authentication through `HF_TOKEN`.
- Added hardware-profile and registry-track selection.
- Added current-registry and Hugging Face views.
- Added model install, inventory, prune, quarantine, and purge actions.
- Added direct lifecycle execution through `modelctl.py`.
- Added high-contrast menu colors and paged navigation.
- Added complete CSI and SS3 arrow-key decoding.
- Prevented leftover escape-sequence bytes from triggering unrelated commands.

**Lifecycle UI and state recovery:**

- Added a state-driven registry UI with adjacent lifecycle transitions.
- Added the flow: Candidate, Resolved, Installed, Qualified, and Active.
- Replaced the ambiguous Sync action with a selected-model state action.
- Restored repository intake from the registry view.
- Added automatic runtime definitions and functional smoke tests for GGUF candidates.
- Added qualification, promotion, demotion, and API-exposure transactions.
- Made promotion resumable and idempotent after partial success.
- Added test-manifest reconciliation before promotion validation.
- Added complete lifecycle-state deletion for clean model re-addition.
- Added Repair for incomplete qualified model state.
- Added Reset to candidate for all invalid states.
- Reset keeps downloaded files so installation can reuse them.

**Runtime, hardware, and authentication fixes:**

- Restricted llama.cpp discovery to repositories with verified GGUF artifact sets.
- Rejected unsupported FP8 and SafeTensors intake in the GGUF workflow.
- Used the `96 GiB` Vulkan mapping budget for the unified-memory profile.
- Kept host-memory reserve values as pre-start safety thresholds only.
- Added functional `chat-smoke` tests for newly discovered models.
- Added runtime-failure and response-contract failure classification.
- Added recent model-log excerpts to failed qualification records.
- Unified `HF_TOKEN` loading for the browser, resolver, and `hf download`.
- Added a safe startup authentication diagnostic that does not show the token.
- Replaced the fragile model-list formatter.
- Added exact promoted-model exposure verification.

**Operations and documentation:**

- Added one UI-led normal model-operation procedure.
- Added a separate advanced recovery procedure.
- Added a Mermaid chart for lifecycle, rollback, removal, and recovery paths.
- Removed obsolete normal procedures that used `model-manager.py` and `model-sync`.
- Added ASD-STE100-aligned state, recovery, and authentication guidance.

**Tests and documentation:**

- Added resolver tests for sharded and unsharded GGUF models.
- Added tests for ambiguous variants, projectors, profile budgets, and GGUF discovery.
- Added regression tests for explicit Whisper `.bin` resolution.
- Added lifecycle tests for installed state, orphan detection, and quarantine.
- Added terminal-input tests for arrow keys, Enter, and standalone Escape.
- Added the unified model acquisition and model browser guides.
- Updated quick-start, registry management, and synchronization documentation.

**Included commits:**

- `d93ec2c` - Add the profile-aware GGUF resolver.
- `ae75ad4` - Add the unified model lifecycle controller.
- `39f47df` - Add resolver edge-case tests.
- `a5648e6` - Make the registry authoritative for runtime configuration.
- `1303a9a` - Route browser lifecycle actions through `modelctl.py`.
- `d334b5f` - Document the unified acquisition workflow.
- `b319d6f` - Resolve explicit non-GGUF artifacts correctly.
- `3d9599a` - Keep discovered models in candidate state.
- `7cf779d` - Add the state-driven lifecycle UI.
- `08ad660` - Restore the repository-add flow.
- `7c76725` - Complete candidate qualification and promotion.
- `53c169c` - Add the lifecycle workflow chart.
- `381c15e` - Diagnose candidate runtime failures.
- `e88f8fb` - Use the Vulkan mapping budget for unified memory.
- `adaa7a3` - Propagate Hugging Face authentication consistently.
- `e450c68` - Report safe Hugging Face authentication status at startup.
- `bfc9e46` - Use a functional candidate smoke-test contract.
- `8a7eb45` - Restrict llama discovery to verified GGUF repositories.
- `9998b22` - Verify promoted-model exposure safely.
- `66d8767` - Make promotion resumable and idempotent.
- `3e7cb88` - Remove all lifecycle state during model deletion.
- `9b41c68` - Reconcile test coverage during promotion.
- `53a546b` - Repair incomplete qualified model state.
- `641761d` - Reset invalid models to candidate state.

---

## [0.0.23] - 2026-12-12

### Long-context Runtime and Lifecycle Hardening

Added a unified long-context policy for Vulkan chat models.
Improved model lifecycle recovery, profile analysis, authentication, and tool tests.

**Long-context runtime:**

- Set the preferred chat context to `1,048,576` tokens.
- Set the minimum fitted context to `131,072` tokens.
- Added an `8,192 MiB` context-cache limit.
- Added 64 context checkpoints with a 4,096-token minimum step.
- Added a 256-token cache-reuse chunk.
- Set prompt batch size to 4,096 and micro-batch size to 1,024.
- Kept Q8 KV cache to control memory use at long context.
- Kept retrieval, speech, and audio models on task-specific contexts.
- Added runtime checks for all new llama.cpp flags.

**Configuration safety:**

- Added concise YAML source diagnostics with file, line, and column information.
- Validated source YAML before qualification changes model state.
- Applied profile substitution to registry runtime definitions.
- Added tests for malformed folded commands and generated long-context policy.

**Profiles and hardware:**

- Added hardware profile analysis and a browser profile wizard.
- Added Vulkan heap, AMD TTM, cgroup, storage, and device detection.
- Added profile persistence, `.env` backup, apply, rollback, and fingerprint checks.
- Accepted decimal GiB profile values.
- Used measured unified-memory mapping and fixed runtime reserves.
- Decoupled profile apply from unrelated registry validation.

**Lifecycle and tools:**

- Added safe startup diagnostics for Hugging Face authentication.
- Added structured tool-call qualification before advertising tool support.
- Defaulted new discovered models to `tools: false`.
- Added invalid-state repair and Reset to candidate recovery.
- Prevented reuse of invalid partial GGUF artifacts.
- Added idempotent promotion and exact API exposure checks.

**Included commits:**

- `879ada0` - Show failed qualifications as error state.
- `485b83a` - Resolve with the applied hardware profile.
- `138c26c` - Prevent reuse of invalid partial GGUF artifacts.
- `1c9fe12` - Add hardware profile analyzer and wizard.
- `a8f985f` - Size unified-memory profiles from AMD TTM capacity.
- `6dcfafa` - Decouple profile apply from registry validation.
- `74ed755` - Complete profile creation after apply.
- `3b418a8` - Recover applied profile state in the browser.
- `b3ee051` - Accept decimal profile capacities.
- `449808a` - Qualify tool calls before advertising support.
- `ad330b2` - Validate runtime YAML before qualification.
- `69e06d3` - Add long-context cache policy defaults.

---

## [Unreleased] - CI Setup Corrections

- Add an explicit dependency file for pip caching.
- Create an isolated CI environment with a random test API key.
- Remove the public placeholder from static acceptance jobs.
- Add regression tests for dependency caching and CI credential setup.

## [Unreleased] - Required Context Capacity

- Keep the preferred chat context at 1,048,576 tokens.
- Raise the default fitting floor to 524,288 tokens.
- Preserve required context in generated hardware profiles.
- Separate per-model preferred and required context values.
- Reject runtime configurations with a fitting floor above the preferred context.
- Keep retrieval and speech context settings unchanged.
- Document load-test requirements and the future autotuner acceptance gate.

## [Unreleased] - Autonomous Cache Diagnostic

- Add a detached, read-only diagnostic for an isolated test model.
- Run direct endpoint tests before Open WebUI API tests.
- Compare stable prefixes, unrelated requests, and changed-prefix controls.
- Record cache counters and request metadata without full prompts or credentials.
- Reject working endpoints, shared catalogs, and unconfirmed test routing.
- Add bounded execution, progress reports, and cancellation.
- Add browser actions to start, review, and cancel the diagnostic.
- Report missing API evidence as inconclusive.
- Add local mock-server integration tests and a CI simulation stage.

## [Unreleased] - Diagnostic Environment Defaults

- Document all diagnostic endpoint, model, credential, and timeout variables in `.env.example`.
- Use one settings loader for CLI and browser diagnostics.
- Preserve explicit job, process, file, and safe-default precedence.
- Preselect the configured test model and retain the selected working model.
- Keep credentials out of job arguments and reports.
- Keep isolation confirmations mandatory and independent of environment defaults.
- Preserve the local `.env` and user-owned synchronization script.
- Add tests for defaults, secret preservation, input limits, and browser integration.


## [Unreleased] - Cache Residency Safeguards

**Planned minor version:** `0.1.0`

**Implementation commits:** `a3a97db`, `f35bd3e`

- Bound direct diagnostic input by measured rendered tokens and slot capacity.
- Refuse shared-gateway tests that would evict another resident model.
- Preserve unknown TTL and report incomplete or partial cache evidence honestly.
- Add larger bounded tokenizer responses and native slot/cache-event counters.
- Stage persistent local-helper routing with private candidate output and rollback gates.
- Require explicit maintenance approval before co-residency inference checks.
- Record the reproduced model-unloading failure, successful 164K-token retention, and the incomplete 327K-token retention trial without publishing credentials or raw captures.

These changes do not apply production routing or certify persistent co-residency.


## [Unreleased] - Append-only Environment Synchronization

- Add a PowerShell 7 helper that appends missing template keys without overwriting existing values.
- Resolve default paths from the script location and use literal file paths.
- Preserve existing encoding and line endings, and support `-WhatIf` previews.
- Never execute or print environment values.
- Add temporary-file behavior tests and native PowerShell syntax validation.

## Summary by Feature Category

### Infrastructure & Deployment
- Docker and Docker Compose configuration
- Hardware profile system for GPU/memory variants
- Transactional upgrade mechanism with rollback support
- Configuration synchronization system (sync-all)

### CLI Tools & Scripts
- 20+ command-line utilities
- Hardware profile application
- Model management and upgrading
- Configuration validation and synchronization
- Testing and validation frameworks

### Documentation
- Architecture and design documentation
- Operations and deployment guides
- API and model registry references
- Hardware selection and configuration guides
- Testing and validation procedures
- Community contribution standards

### Community & Quality
- Code of conduct and contribution guidelines
- Security policy
- Issue and PR templates
- Automated CI/CD validation
- Dependabot integration for dependency management

### Testing & Validation
- Automated test protocols
- Model exposure testing
- Performance benchmarking
- Configuration validation
- Upgrade verification procedures

---

**Latest Release:** v0.0.23 (2026-12-12)
