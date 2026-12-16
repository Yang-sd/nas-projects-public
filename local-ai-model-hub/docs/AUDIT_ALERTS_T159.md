# T-159 audit and alerts

`AuditAlertLog` stores minimal actor/application/action/resource/decision/trace
fields and recursively redacts details before persistence. It observes bounded
windows for download failures and API-key failures, emits high/medium severity
alerts at configurable thresholds, and applies a mute window to avoid alert
storms. High-risk policy blocks can alert immediately.

The module does not send email, webhook or pager notifications; deployment
integration and retention remain operator responsibilities.
