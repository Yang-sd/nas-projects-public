# T-162 system resource metrics

`SystemMetrics` records CPU, memory, optional GPU memory, temperature, disk and
network counters with a UTC measurement label. GPU, temperature and network
fields remain `null` when the platform cannot observe them; the collector never
infers GPU availability from a model name. Numeric ranges and negative counters
are rejected before export.
