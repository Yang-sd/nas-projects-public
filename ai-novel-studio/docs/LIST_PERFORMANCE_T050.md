# T-050 list performance evidence

Command:

```bash
python3 scripts/benchmark_list_performance.py --repeats 5 \
  --output /tmp/novel-list-benchmark.json
```

The fixture contains 300 chapters, exactly 2,000 immutable revisions and a separate 10,000-row
scene index fixture. Scene entities are not part of the current domain yet; the benchmark reports
that explicitly instead of implying that scene editing exists.

Observed on the development Mac (5 repetitions):

| Read path | p50 | p95 | max |
| --- | ---: | ---: | ---: |
| Project list summary (`include_chapters=False`) | 0.099 ms | 0.109 ms | 0.109 ms |
| Project with chapter summaries | 0.551 ms | 0.593 ms | 0.593 ms |
| 10,000-row scene index scan fixture | 0.430 ms | 0.466 ms | 0.466 ms |

Peak tracked allocation was 114,575 bytes. The regression suite now includes the fixture shape and
bounded p95 assertions; all 12 unittest cases pass. This closes the engineering validation for
T-050 while keeping the unimplemented scene model visible as a separate T-061/T-068 dependency.
