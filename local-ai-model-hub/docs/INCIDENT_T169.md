# T-169 incident and on-call records

`IncidentBook` models alert silences with explicit start/end/reason, incident
severity, timeline entries, closure root cause and corrective actions. Open
incidents can be updated; closure requires a non-empty root cause and at least
one corrective action. This is a review template and routing primitive, not a
configured pager or staffed on-call rotation.
