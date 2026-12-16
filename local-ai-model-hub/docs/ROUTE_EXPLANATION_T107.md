# T-107 route explanation

Date: 2026-08-22

`RouteExplanation` serializes selected model, mode, candidate order, rejection
reasons and scoring/fallback reasons. Clients can show why a model was selected
or why every candidate was rejected without exposing provider secrets.
