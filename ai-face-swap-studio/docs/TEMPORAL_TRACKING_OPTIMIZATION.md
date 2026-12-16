# Temporal tracking optimization

P-177 adds a task-local temporal controller for landmark-preview video and GIF processing. The
first frame and periodic keyframes use YuNet detection. Intermediate frames use five-point Lucas-
Kanade optical flow; low confidence, out-of-bounds points, or a detected shot change immediately
fall back to detector mode. A shot change resets `FaceTracker` state so IDs from the previous shot
cannot contaminate the next one.

The controller records detector versus optical-flow frames, shot changes, confidence and stage
timings in the task trace. `TEMPORAL_TRACKING_ENABLED=false` is the rollback switch. Audio, frame
rate and duration handling remain in the existing media mux path. This is an engineering tracking
optimization; real video identity-jump, edge-flicker and skin-tone review still require an
independently reviewed holdout and remain open.

The deterministic synthetic gate is recorded in
`storage/data/benchmarks/temporal-controller-m1-20260819.json`: 12 frames, four detector frames,
eight optical-flow frames, and a shot-reset event. These numbers are controller instrumentation,
not a substitute for the open real-video quality gates.
