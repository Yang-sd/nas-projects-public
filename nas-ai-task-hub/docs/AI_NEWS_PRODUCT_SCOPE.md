# AI News MVP Product Scope

## Target users and jobs

The MVP serves an individual reader or analyst who needs to scan international
news, compare the supplied sources, and request an AI interpretation without
losing the original citation. The primary jobs are:

1. Find recent news by topic, source, country, language, and time.
2. Read the source-provided excerpt or explicitly licensed text.
3. Generate a bounded local interpretation with a direct source citation.
4. Select up to eight related records for deeper multi-source research.
5. Report a quality problem and retain the model, prompt, source, and result
   needed to reproduce it.

## MVP boundary

The MVP includes a source registry, policy-gated metadata collection, source
health, a persistent article store, a responsive public news view, local digest
generation, opt-in cloud research, structured citations, human review, cost and
latency reporting, backups, and a kill switch with deterministic gray routing.

It does not include unrestricted crawling, automatic legal conclusions,
unlicensed full-text republication, copied source media, personalized ranking,
paid subscriptions, native mobile apps, or unattended publication of model
claims as facts.

## Success measures

- At least 1,000 stored metadata records.
- At least 20 completed AI interpretations with an HTTPS source citation.
- At least two sources and two detected languages in the evaluated batch.
- At least 90% AI-path success for attempted gray records.
- At least four human reviews averaging 3.5/5 or higher.
- Seven distinct healthy observation days before gray acceptance.
- Zero public full-text responses for sources without explicit archive and
  display permission.

## Completion boundary

The product may proceed as a private gray service when the quantitative gates
pass. It must remain fail closed for a source until a dated human review of its
terms, robots policy, feed/API conditions, attribution, commercial-use limits,
and retention requirements is recorded. Technical reachability is not legal
permission.
