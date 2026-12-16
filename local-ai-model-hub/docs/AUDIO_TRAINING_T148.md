# T-148 ACE-Step LoRA audio plan

`AudioTrainingPlanner` validates ACE-Step dataset/base IDs, duration, sample
rate, channels, segment length, label and device. `segment_plan()` produces
bounded segment metadata with start/end seconds and a human-reviewable label;
the final short segment is retained when at least one second long. Training
rights are an explicit gate, and the plan remains `blocked` until approved.

No audio bytes are decoded, transformed or played by this node. Labels and
rights still require human review before any real LoRA job.
