# T-096 long-task progress and cleanup

Date: 2026-08-22

`ProgressTracker` reports monotonic percent, completed units and ETA from the
observed completion rate. `cleanup_temp_files` removes only a job-specific
subdirectory under an approved temp root and rejects unsafe paths.
