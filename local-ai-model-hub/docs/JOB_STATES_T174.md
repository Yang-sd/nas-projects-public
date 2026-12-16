# T-174 job-state matrix

`JobStateMatrix` covers empty, queued, loading, running, saving, completed,
failed, cancelled, dead-letter and degraded states. It permits explicit retry,
cancel and degradation recovery paths while rejecting terminal re-entry and
unknown transitions. This matrix complements the runtime Job state machine;
tests do not execute provider work.
