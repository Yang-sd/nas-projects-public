# T-055 Worker base classes

Date: 2026-08-22

`workers/base.py` defines the common request, result, validation and
cooperative-cancellation interface. Text, Image, Music and Omni classes set an
explicit capability and currently inherit a contract-only fixture that raises
`ProviderNotConfigured`; this is deliberate until a license-approved provider
adapter is installed.
