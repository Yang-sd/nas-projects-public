# AI News Phase H: user news experience

## Browse and filter

The `世界线` front page now requests the server-side feed with query, category,
region, country, language, source kind, time range, and AI-state filters. Each
story displays source, country, detected language, publication time, AI state,
and a source-kind badge. Source-health alerts replace the normal badge when a
configured source is paused or repeatedly failing.

## Article detail

The detail dialog displays the policy-filtered excerpt or licensed full text,
license and attribution links, source URL, translation state, and other member
articles from the same event cluster. The AI section is a native `details`
disclosure and is collapsed by default for pending, queued, completed, and
failed states. Queue polling updates it in place; deferred work has a retry
action.

## Resilience and accessibility

Loading skeletons, filtered-empty results, offline/service errors, source
alerts, and article deletion/downline responses have distinct states. Controls
have labels and pressed states, images use story titles as alternate text,
status regions are announced, the native dialog supports Escape, and closing
the dialog restores focus to the triggering story.

Browser QA covered 1280x720 and 390x844. The narrow layout had no document
horizontal overflow or control overlap; its filters form a stable two-column
grid, while wide tables scroll only inside their own containers.

P-072 remains a real-person gate. The template under
`docs/evidence/ai-news/usability-test.template.md` is only the protocol, not a
test result.
