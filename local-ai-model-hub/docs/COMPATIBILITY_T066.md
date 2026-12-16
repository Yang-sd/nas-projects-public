# T-066 install compatibility checks

Date: 2026-08-22

`check_compatibility` evaluates a manifest's architecture, backend, minimum
memory and runtime requirements against a measured Device snapshot. It also
requires an active manifest; blocked/standby versions cannot be installed even
when the hardware matches. The function returns explicit reasons and performs
no installation or weight download.
