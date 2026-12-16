# AI News Phase I: structured analysis and citations

`news_analysis` is a first-class asynchronous Hub task with a strict output
schema. Its six claim sections cover core facts, background, timeline, impact,
viewpoint differences, and uncertainty. Every claim is typed as a reported
fact, source view, model inference, or unverified information.

The client converts source text into stable paragraph/sentence evidence IDs.
Result validation checks each citation's article ID, source, URL, segment ID,
and exact quotation against the frozen input. A fabricated or mismatched quote
fails the entire result closed.

Each analysis stores its version, Hub job ID, pseudonymous user hash, engine,
model, parameters, prompt version, full prompt, prompt hash, input hash, result,
error, and ordered progress events. An unchanged successful input is served
from cache unless a forced new version is requested.

Events with too few independent sources or too little text are rejected before
model invocation with a structured degraded result. Per-user daily limits and
a total daily threshold are enforced. Crossing the soft total threshold routes
to the configured low-cost engine; crossing the hard threshold refuses work.
Hub timeout and retry settings are captured with the analysis parameters.

The human evaluation artifact is deliberately empty. It defines hallucination,
citation error, omission, bias, and readability labels, but P-081 remains open
until real reviewers label frozen production analysis versions.
