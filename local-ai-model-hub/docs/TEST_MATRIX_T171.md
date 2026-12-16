# T-171 release test matrix

`TestMatrix` tracks unit, component, API, contract, Worker, E2E and security
cases. Required cases must have an explicit outcome; failed or blocked cases
keep the release gate blocked. A coverage ratio is reported, but a local test
result is not presented as NAS or production evidence unless its outcome names
that environment.
