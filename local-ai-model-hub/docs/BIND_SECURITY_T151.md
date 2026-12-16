# T-151 bind security

The hub listens on loopback (`127.0.0.1` or `::1`) by default. A non-loopback
host is rejected unless `HUB_TRUSTED_LAN_CIDRS` explicitly names a private LAN
network containing that address; public addresses and `0.0.0.0` are never
accepted by this policy. The CIDR list is configuration only and is not exposed
in API responses.
