# T-177 backup and restore checklist

`RecoveryChecklist` requires verified backup and restore evidence for database,
config, model, LoRA, NAS and secret categories. Non-secret items require a
digest; secret items carry only an external vault reference, never plaintext.
Missing, unverified or digest-mismatched categories keep recovery blocked.
