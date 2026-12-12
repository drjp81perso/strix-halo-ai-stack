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

The analyzer reports these values separately:

- OS-visible memory
- Container-visible memory
- Vulkan heap
- AMD TTM mapping ceiling

For an AMD unified-memory system, it uses the larger verified mapping value.
It subtracts a fixed device reserve and runtime headroom.
It does not apply a flat 15-percent reduction.

The analyzer uses this capacity order:

1. Measured Vulkan heap and AMD TTM mapping
2. Explicit administrator override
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
4. Validates profile values and relationships.
5. Runs hardware preflight.
6. Restores the backup if profile preflight fails.

Profile apply does not run full repository validation.
An unrelated registry error cannot block a valid hardware profile.

## Advanced commands

Use commands only when the browser cannot start.

```bash
./scripts/ai-stack profile analyze
./scripts/ai-stack profile create --name local-HOST --apply
./scripts/ai-stack profile apply profiles/PROFILE.env
./scripts/ai-stack profile verify profiles/PROFILE.env
```

You can set explicit values when the firmware or driver reports a lower heap:

```bash
./scripts/ai-stack profile create \
  --name local-HOST \
  --physical-ram-gib 128 \
  --gpu-mappable-gib 98 \
  --apply
```

A `review-required` result means that the hardware fingerprint changed.
Review the profile after a kernel, driver, Vulkan, or memory-policy change.

## Context requirement

Generated profiles retain a 1,048,576-token preferred chat context.
They retain a 524,288-token fitting floor.
Memory detection must not replace that requirement with a smaller test context.
If the model cannot fit, review capacity or select another model.
A short benchmark prompt is independent of the server context allocation.
