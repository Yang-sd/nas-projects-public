# T-164 performance projections

`PerformanceSample` records cold/warm start timings and capability-specific
measurements. Text samples calculate measured tokens/s only when token count and
generation duration exist; music samples calculate real-time factor only from
audio and generation durations. Image/unknown measurements remain `null`, never
synthetic zeroes or estimates presented as observations.
