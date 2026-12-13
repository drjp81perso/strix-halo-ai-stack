# Environment handling

The deployment `.env` file is the source for machine-local settings.

## Hugging Face authentication

Set `HF_TOKEN` in the process environment or `.env`.
If you set it in a shell, export it:

```bash
export HF_TOKEN='YOUR_TOKEN'
```

The browser and installer use one token loader.
A non-empty process value has priority over `.env`.
An empty process value does not hide a valid `.env` value.
The tools report only the token source and authentication status.
They do not show the token.

At startup, `preflight` reports:

```text
HF_AUTH                       authenticated
HF_TOKEN_SOURCE               process:HF_TOKEN
HF_TOKEN_EXPORTED             yes
HF_CLIENT_RECEIVED            yes
```

A token in `.env` can show `HF_TOKEN_EXPORTED no` and `HF_CLIENT_RECEIVED yes`.
This result means the acquisition client received the token from `.env`.
The gateway service does not receive the token because it does not download models.

Do not run this command in an interactive administration shell:

```bash
set -a
source .env
set +a
```

`set +a` disables automatic export for later assignments. It does not remove variables that `.env` already exported. Exported variables remain in the shell and override Docker Compose `.env` interpolation.

## Run Compose safely

Use the project wrapper:

```bash
./scripts/ai-stack compose config --environment
./scripts/ai-stack compose up -d --force-recreate gateway
./scripts/ai-stack compose logs --since 5m gateway
```

The wrapper removes every variable named in `.env` from its inherited process environment. Docker Compose then reads the deployment `.env` file without stale shell overrides.

The wrapper does not change the parent shell.

## Remove exported project variables

If you previously sourced `.env`, print and evaluate the cleanup commands:

```bash
eval "$(./scripts/ai-stack env-clean)"
```

Confirm that a variable is absent:

```bash
printenv GLOBAL_CONCURRENCY_LIMIT \
  || echo "Shell override is absent"
```

The cleanup command removes all variable names defined in the deployment `.env` file. It does not print secret values.

## Run one command with `.env`

Prefer a project script. Project scripts load `.env` in their child process and cannot modify the interactive parent shell.

For an ad hoc command, use a subshell:

```bash
(
  set -a
  source .env
  set +a
  curl -fsS \
    -H "Authorization: Bearer $AI_API_KEY" \
    "http://127.0.0.1:${AI_PORT:-9292}/v1/models"
)
```

The variables disappear when the subshell exits.

## Verify Compose interpolation

```bash
GLOBAL_CONCURRENCY_LIMIT=4 \
  ./scripts/ai-stack compose \
  config \
  --environment |
grep '^GLOBAL_CONCURRENCY_LIMIT='
```

If `.env` contains `GLOBAL_CONCURRENCY_LIMIT=16`, the result must be:

```text
GLOBAL_CONCURRENCY_LIMIT=16
```

This test proves that the wrapper ignores the deliberately stale shell value.

## Context-reuse diagnostic settings

`.env.example` documents the isolated test endpoint and Open WebUI API settings.
Copy only missing keys into your local `.env`.
Do not replace existing endpoint values or credentials.

The diagnostic loader reads process values before file values.
Explicit job selections override both sources.
The browser uses the same model, route, prompt-size, and timeout defaults.
See [Autonomous context-reuse diagnostic](CACHE-DIAGNOSTIC.md).

The diagnostic does not modify `.env` or synchronize templates automatically.
The user-owned `scripts/sync_env_template.ps1` remains unchanged.

## Append missing keys with PowerShell

`sync_env_template.ps1` requires PowerShell 7. It reads `.env.example` and `.env`
in the repository root by default and appends only missing one-line assignments.
Existing values, including empty ones, are never replaced. Comments and duplicate
template keys are ignored; key comparison is case-sensitive. Values are copied as
literal text and are never executed or printed. The existing file's encoding and
line endings are preserved. A key is the text before the first `=`, trimmed, with
an optional leading `export`; it must be a letter or underscore followed by letters,
digits, or underscores.

Preview before changing a file:

```powershell
pwsh -NoProfile -File scripts/sync_env_template.ps1 -WhatIf
pwsh -NoProfile -File scripts/sync_env_template.ps1
```

For another environment file, use explicit literal paths:

```powershell
pwsh -NoProfile -File scripts/sync_env_template.ps1 `
  -TemplatePath .env.example -EnvironmentPath .env.local -WhatIf
```

Both files must already exist, and the template and destination must differ.
The output reports paths, missing key names and the number added, not values.
Keep a private backup before applying new defaults to a production environment;
this command does not restart services or validate whether defaults suit the host.
