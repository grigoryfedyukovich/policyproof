# Working preferences

- PolicyProof project code, tooling, and tests are Python-only.
- When asked to test, continue through the available follow-up tests without pausing for confirmation after each result. Stop when the results call for further implementation or a concrete blocker prevents progress.
- End each message with a **Next step** line that explicitly says **test** or **implementation**.
- Run PolicyProof tests through isolated Luna subagents, including offline checks, live qualifications, and full reruns. Use the Luna version selected for the run. Do not substitute direct model API calls or Sol subagents.
