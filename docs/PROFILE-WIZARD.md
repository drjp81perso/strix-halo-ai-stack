# Hardware profile wizard

Use the profile wizard to measure hardware and create a local profile.
The wizard keeps host memory and Vulkan-mappable memory separate.

## Browser procedure

1. Start the model browser.
2. Press `p`.
3. Select **Analyze hardware**.
4. Review the measured and recommended values.
5. Press `p` again.
6. Select **Create and apply custom profile**.
7. Enter a profile name.
8. Confirm the profile apply operation.

The wizard creates:

```text
profiles/PROFILE_NAME.env
profiles/PROFILE_NAME.report.json
```

It also updates `.env` and creates a backup.

## Measurements

The analyzer checks:

- Physical memory from `/proc/meminfo`
- Container memory from cgroup files
- Vulkan memory heaps from `vulkaninfo`
- llama.cpp devices from `--list-devices`
- AMD GTT values from sysfs
- Kernel and command-line settings
- Free storage for `MODEL_DIR`

The analyzer uses this capacity order:

1. Measured Vulkan heap
2. AMD TTM kernel mapping
3. Conservative fallback

## Generated values

The profile includes:

- `PHYSICAL_RAM_GIB`
- `CONTAINER_VISIBLE_RAM_GIB`
- `GPU_MAPPABLE_GIB`
- `MODEL_ARTIFACT_BUDGET_GIB`
- Host-memory safety reserves
- Current GTT thresholds
- Vulkan fitting reserve
- Minimum fitting context
- Gateway concurrency

## Apply safety

The apply transaction:

1. Creates an `.env` backup.
2. Updates `.env`.
3. Runs preflight.
4. Runs validation.
5. Restores the backup if validation fails.

## Advanced commands

Use commands only when the browser cannot start.

```bash
./scripts/ai-stack profile analyze
./scripts/ai-stack profile create --name local-HOST --apply
./scripts/ai-stack profile apply profiles/PROFILE.env
./scripts/ai-stack profile verify profiles/PROFILE.env
```

A `review-required` result means that the hardware fingerprint changed.
Review the profile after a kernel, driver, Vulkan, or memory-policy change.
