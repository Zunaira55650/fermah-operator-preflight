# Requirements

## Project goals

- Help Fermah Prover Operators assess machine readiness, software
  compatibility, configuration, telemetry, and security before running a
  Prover Node.
- Prefer local execution and avoid unnecessary transmission of machine data.
- Target Linux/Ubuntu for actual prover diagnostics.
- Support development on Windows without claiming that Windows can perform
  Linux-specific checks.

## Requirements not yet established

No hardware thresholds, supported distributions or versions, required
packages, configuration schemas, telemetry endpoints, network rules, or
Fermah service APIs are defined here. Current host inventory reports observed
facts only; compatibility checks require authoritative Fermah documentation.
The optional `nvidia-smi`, `nvcc`, Docker, NVIDIA Container Toolkit, and
Compose tools are used only to report locally available inventory. Their
absence does not establish that hardware or drivers are absent or imply a
Fermah failure.

## Local configuration audit

The `config-check [path]` command parses the default
`~/.fermah/config/prover-node-config.toml` or an explicitly supplied TOML file.
It checks known, optional structures and field types for `prover_node_machine`,
`keystore`, `contracts`, `hardware`, `zksync`/CP, and telemetry. It does not
require example fields, reject unknown fields, infer hardware thresholds, or
compare configuration claims with host inventory. Telemetry mode string,
array, and table representations are accepted; log inclusion is reported as
guidance, not as a compatibility failure.

The full official schema is not verified by this implementation. The
configuration documentation was not fetched during the implementation pass
because network requests were prohibited; the current checks are limited to
the field types and guidance explicitly supplied in the Phase 5 request.

## Acceptance principles for future checks

- Report only values observed from the host or verified against a documented
  requirement.
- Distinguish unsupported platforms, unavailable data, and failed checks from
  successful checks.
- Identify the source for each requirement and make results explainable.
- Test checks without requiring access to live operator infrastructure.
