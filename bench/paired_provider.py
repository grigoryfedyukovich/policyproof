"""Common JSON-object transport for the paired experiment only.

Legacy envelopes include arbitrary diagnostic dictionaries. Use JSON mode and
the original local validators for both arms, rather than unequal provider-native
schema support. Unlike the general gateway adapter, never retry without a cap.
"""

import json
from dataclasses import replace

from app.llm.gemini_provider import GeminiStructuredProvider
from app.llm.ollama_provider import OllamaStructuredProvider
from app.llm.openai_provider import OpenAIAPIKeyStructuredProvider
from app.llm.provider import ProviderCallError

JSON_INSTRUCTION = "\nReturn one JSON object matching the supplied output_schema."


class _OneCallJSON:
    def _responses_generate(self, *, schema, system_prompt, payload, max_output_tokens, request_id):
        response = self.client.responses.create(
            model=self.model_name,
            reasoning={"effort": self.reasoning_effort},
            input=[
                {"role": "system", "content": system_prompt + JSON_INSTRUCTION},
                {
                    "role": "user",
                    "content": json.dumps(
                        {**payload, "output_schema": schema.model_json_schema()}, ensure_ascii=False
                    ),
                },
            ],
            text={"format": {"type": "json_object"}},
            max_output_tokens=max_output_tokens,
            extra_headers=self._headers(request_id),
        )
        parsed = self._parse_chat_content(content=response.output_text, schema=schema, coerce=None)
        return parsed, response

    def _chat_generate(
        self, *, schema, system_prompt, payload, max_output_tokens, request_id, coerce
    ):
        response = self.client.chat.completions.create(
            model=self.model_name,
            messages=[
                {"role": "system", "content": system_prompt + JSON_INSTRUCTION},
                {
                    "role": "user",
                    "content": json.dumps(
                        {**payload, "output_schema": schema.model_json_schema()}, ensure_ascii=False
                    ),
                },
            ],
            response_format={"type": "json_object"},
            extra_headers=self._headers(request_id),
            **self._token_limit_kwargs(max_output_tokens),
            **self._sampling_kwargs(),
        )
        parsed = self._parse_chat_content(
            content=response.choices[0].message.content, schema=schema, coerce=coerce
        )
        return parsed, response


class _OpenAI(_OneCallJSON, OpenAIAPIKeyStructuredProvider):
    pass


class _Ollama(_OneCallJSON, OllamaStructuredProvider):
    pass


class _GeminiJSON:
    def __init__(self, base):
        self.base = base
        self.provider_name = base.provider_name
        self.model_name = base.model_name

    def generate(self, *, schema, system_prompt, payload, max_output_tokens, coerce=None):
        # The general Gemini adapter applies native schemas only to a named
        # allowlist. A same-field subclass selects its JSON-object fallback
        # without mutating that allowlist or any production provider state.
        wire = type("PairedJSON_" + schema.__name__, (schema,), {})
        try:
            result = self.base.generate(
                schema=wire,
                system_prompt=system_prompt + JSON_INSTRUCTION,
                payload={**payload, "output_schema": schema.model_json_schema()},
                max_output_tokens=max_output_tokens,
                coerce=coerce,
            )
            return replace(
                result, parsed=schema.model_validate(result.parsed.model_dump(mode="json"))
            )
        except (ValueError, TypeError) as error:
            raise ProviderCallError(
                "invalid structured model response", reason="invalid_model_response"
            ) from error


def matched_transport(base):
    if isinstance(base, GeminiStructuredProvider):
        return _GeminiJSON(base)
    cls = _Ollama if isinstance(base, OllamaStructuredProvider) else _OpenAI
    kwargs = {
        k: getattr(base, k)
        for k in (
            "client",
            "model_name",
            "api_mode",
            "reasoning_effort",
            "max_attempts",
            "api_key_header",
        )
    }
    if cls is _Ollama:
        kwargs.update({k: getattr(base, k) for k in ("temperature", "top_p", "num_predict")})
    return cls(**kwargs)
