# AI Novel Studio Quality Rubric

Implementation review: 2026-10-31.

This rubric separates the in-product model review from independent quality
evaluation. Neither a model score nor the existence of a check means a chapter
has passed human or release acceptance. The in-product AI review can score a
chapter candidate on a 1-5 scale for five operational dimensions:

1. continuity (25%);
2. character (20%);
3. pacing (15%);
4. rules (20%);
5. language (20%).

The server recomputes the 0-100 total when all five ratings are present, rather
than trusting the model's overall estimate. Any high-severity issue blocks the
optimization workflow's automatic pass. `ai/optimize` defaults to one targeted
revision and accepts `maxRounds` from 0 to 2; every generated revision remains
a candidate until the author explicitly accepts it.

The separate deterministic `quality-check` endpoint is not this five-part
rubric. It currently checks dead-character name mentions, overdue planned
foreshadowing, exclusive Story Bible timeline overlaps and adjacent repeated
sentences. It does not validate general character, location, item, ability,
knowledge or relationship consistency.

A future blind evaluation should additionally score each candidate on a 1-5 scale for:

1. narrative progression;
2. character voice and state continuity;
3. world-rule and timeline consistency;
4. prose clarity and style adherence;
5. scene-level instruction following;
6. repetition and filler avoidance;
7. author control and edit distance.

The blind test set and three independent reviewers are not yet available. Once
run, the test set must use the same prompt, context and output limits for each
provider. A release decision must not rely on model self-judgement alone.
Results should record the exact provider/model ID, prompt version, latency and
token usage. Until then, blind-comparison win rate and long-context recall are
unmeasured.
