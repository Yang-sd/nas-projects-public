# T-170 capacity and scaling report

`CapacityReport` keeps observed profiles separate from planned profiles and
preserves known limitations per profile. A report with no observed evidence is
`insufficient_evidence`; it cannot produce a throughput or scaling claim. With
observations, the recommendation still requires headroom and SLO review before
expansion.
