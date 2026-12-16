# T-158 training consent

`ConsentRegistry` keeps training consent separate from inference access. Records
are purpose- and dataset-version-scoped, default inactive, and require an
explicit grant timestamp. Revocation immediately makes a dataset ineligible;
consent records are immutable by ID and cannot be repurposed for another dataset
or capability.

This is a policy primitive, not evidence that any real user has signed consent.
