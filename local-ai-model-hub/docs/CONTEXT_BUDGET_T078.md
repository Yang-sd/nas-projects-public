# T-078 token and context budget

Date: 2026-08-22

`budget.py` provides a conservative provider-neutral token estimate and
`fit_context`, which reserves output budget, applies explicit head/tail
truncation and returns a reason. Invalid limits or strategies are rejected.
Real provider tokenizers can replace the estimator without changing the budget
contract.
