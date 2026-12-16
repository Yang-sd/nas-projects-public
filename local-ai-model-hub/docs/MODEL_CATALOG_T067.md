# T-067 model catalog labels and defaults

Date: 2026-08-22

`ModelCatalog` adds aliases and per-capability defaults over the existing Model
lifecycle. An alias resolves to one immutable model ID; a default can only be
set when the model is enabled, license-reviewed, rolled out and advertises the
capability. Invalid aliases, mismatched capabilities and unreviewed defaults
fail closed.
