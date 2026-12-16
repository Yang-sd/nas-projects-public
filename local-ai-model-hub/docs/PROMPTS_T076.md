# T-076 prompt templates and presets

Date: 2026-08-22

`PromptTemplate` versions system/user prompts and declared variables;
`PromptRegistry` keeps versions immutable and maps an application to an
explicit preset. Rendering rejects missing or unknown variables, preventing
silent prompt drift between applications.
