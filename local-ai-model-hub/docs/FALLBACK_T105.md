# T-105 explicit model fallback

Date: 2026-08-22

`choose_with_fallback` tries an ordered primary/backup list through the same
router rules, records attempted IDs and rejection reasons, and returns the
actual selected Model. It never silently substitutes a model without exposing
the decision.
