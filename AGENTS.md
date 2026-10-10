# Raspberry Pi implementation language

- Use C for new runtime code deployed to the Raspberry Pi. Put C source in the
  relevant component's `src/` directory.
- Do not introduce Python runtime dependencies or Python-based on-Pi tests for
  the streaming/publishing pipeline. Host-side deployment and orchestration
  belong under `mac-server/`, outside `argos-pi`.
- Preserve existing unrelated implementations unless the user requests their
  migration. Keep explicitly retained legacy transport code behind build flags.
