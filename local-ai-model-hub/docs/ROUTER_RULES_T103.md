# T-103 capability router rules

Date: 2026-08-22

`router_rules.candidate_allowed` is the declarative filter shared by automatic
and explicit model selection. It records reasons for availability, license,
capability, privacy, device and explicit-ID rejection; scoring remains in
`HubService.select_model`.
