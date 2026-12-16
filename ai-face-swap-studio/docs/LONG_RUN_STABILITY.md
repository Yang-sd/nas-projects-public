# Long-run stability protocol

P-160 uses `scripts/benchmark_long_run_stability.py` for a repeatable image stability run.
The default command executes 100 public-domain portrait operations with the landmark engine,
cycles PNG/JPEG/WebP and 1K/2K internal processing limits, and captures a checkpoint every ten
operations.

```bash
python scripts/benchmark_long_run_stability.py --force
```

Each checkpoint records process RSS, CPU, thread count, open files, file descriptors, available
system memory, free disk, engine-session cache counters, SQLite/PostgreSQL pool state and temporary
workspace size. Operation 37 injects cooperative cancellation and operation 73 injects a missing
input failure. Every generated output is removed after it is measured.

The report records cold model-loading RSS separately, then fails when an injection is not observed,
output files remain, steady-state RSS grows by more than 128 MiB, the latter-half RSS slope exceeds
16 MiB per checkpoint, file descriptors or threads continue to grow, a database connection remains
checked out, more than one detector session is loaded, the session cannot be released, or an
explicit macOS thermal warning is present.

Worker-level tests separately verify partial-output cleanup after cancellation, provider/OOM
isolation, session release and interrupted-task recovery across the retry limit. These deterministic
probes do not replace the required 30-minute short-video run, which remains an external time gate.
