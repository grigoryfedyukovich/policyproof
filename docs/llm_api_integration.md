# Live LLM API integration

Live structured-output calls are optional and disabled by default. Enable them only in a trusted server environment:

```bash
export POLICYPROOF_LLM_PROVIDER=openai
export OPENAI_API_KEY='secret-manager-injected-key'
export OPENAI_MODEL='gpt-5.6'
```

Install the optional client dependency with `python -m pip install -e '.[llm]'` and inspect configuration with `policyproof llm-status`.

The API key is read from the process environment and is not accepted in request bodies. Live outputs remain proposals: claim translations pass typed deterministic intake before solver verification, and policy-unit proposals are diagnosed before any persistence or publication action.

The live routes are:

- `GET /api/llm/status`
- `POST /api/translations/live`
- `POST /api/verifications/ensemble-live`
- `POST /api/policy-units/formalize-live`

Provider failures are returned as sanitized service errors. No live provider is used when `POLICYPROOF_LLM_PROVIDER` is unset.
