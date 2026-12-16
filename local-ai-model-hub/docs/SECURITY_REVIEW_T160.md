# T-160 security review gate

`SecurityReview` records threat-model controls, dependency findings, secret
rotation versions and an external review status. High/critical findings without
a fixed version, any secret still requiring rotation or a non-approved external
review keep the gate `blocked`; only all three conditions produce `ready`.

The module is an evidence ledger and gate, not a dependency scanner, secret
manager or external assessor. No vulnerability result, rotation or signature is
claimed without real evidence.
