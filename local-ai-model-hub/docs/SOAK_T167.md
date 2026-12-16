# T-167 soak-test analysis

`SoakAnalyzer` evaluates model-switching observations, completion status,
duration coverage and memory growth. A short run is explicitly `incomplete` and
cannot be reported as an 8-hour pass; full-window runs fail on growth or failed
iterations. The module records observations but does not run a background 8-hour
process, so real long-duration evidence remains an operator gate.
