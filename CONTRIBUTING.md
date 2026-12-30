# Contributing to IncidentEvidence

Good contributions make a handoff decision easier to inspect: clearer reasons, improvements to input validation, and additional fictional test cases. Keep the public API deterministic and free of runtime dependencies or network access.

1. Open a focused issue or pull request with the input rule, expected result and reason. Use synthetic examples only. Do not upload workplace incident records or personal information.
2. Install a development copy with `python -m pip install -e .` inside a virtual environment.
3. Run `python -m unittest discover -s tests -v` and `incident-evidence examples/tabletop.json`. Check the optional strict gate; the included fixture should exit 1.
4. Add a regression test for behavior changes and update the input contract or status decision rules in the README. Schema or exit-code incompatibilities should not be introduced silently.

By contributing, you agree your contribution is licensed under the repository's MIT license.
