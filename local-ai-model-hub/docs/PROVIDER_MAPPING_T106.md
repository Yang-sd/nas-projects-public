# T-106 provider parameter mapping

Date: 2026-08-22

`map_parameters` maps client parameter aliases to provider names and drops
unsupported keys with an auditable reason. It never silently forwards a
parameter a provider cannot honor.
