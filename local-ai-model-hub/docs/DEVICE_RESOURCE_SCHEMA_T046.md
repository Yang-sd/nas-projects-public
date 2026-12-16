# T-046 device, resource and residency schema

Date: 2026-08-22

`data/device-resource-schema-v1.json` defines Device capabilities, observational
ResourceSnapshot metrics, hashed WorkerLease state and immutable-version keyed
ModelResidency. Lease expiry/missing heartbeat makes a lease reclaimable; device
draining/offline/quarantined states stop new claims. Snapshots do not grant
capacity without configured headroom.

The schema matches the implemented lease/claim behavior while leaving worker
registration, hardware telemetry and residency eviction to later nodes.
