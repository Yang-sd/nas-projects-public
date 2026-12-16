# T-065 license confirmation record

Date: 2026-08-22

`src/local_ai_model_hub/license_review.py` validates a review record containing
reviewer/time, intended purpose, code and weight licenses, commercial-use
boundary, evidence attachments and decision. An `allowed` decision fails closed
unless all fields are concrete and at least one evidence attachment is present.

`data/license-review-record-example.json` is intentionally blocked and contains
no reviewer or evidence; it is a template, not an approval.
