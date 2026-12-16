# T-156 prompt and external-context guard

`guard_prompt()` keeps the system policy separate from user and external text.
Untrusted text is scanned for instruction-override phrases and role markers;
findings become warnings and never replace the system policy. External context
must be non-empty and is scanned independently. Tool execution requires both
explicit user intent and an application policy allow decision; instructions in
retrieved text cannot grant tools or override safety rules.

This is a deterministic preflight guard, not a claim of complete prompt-
injection detection or model-level alignment.
