# T-163 distributed trace context

`TraceCollector` creates bounded trace/span IDs for Job, Worker, model, app and
Artifact stages. Nested spans share a trace ID and carry parent span IDs;
attributes are recursively redacted before storage. Context-manager failures
close spans with `error`, while normal completion is `ok`.

This is an in-process context primitive; exporting to OpenTelemetry or a trace
backend remains a deployment task.
