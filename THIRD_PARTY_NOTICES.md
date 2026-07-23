# Third-party notices

## ScheduleProof LLM terminal module

The PolicyProof live structured-output transport was adapted from the supplied `scheduleproof_llm_terminal` module, including its environment-based API-key configuration, OpenAI Responses/Chat Completions modes, compatible-gateway settings, bounded retry approach, request metadata capture, and bounded semantic-cache design.

The supplied module states that the copied ScheduleProof source is available under the MIT License:

```text
MIT License

Copyright (c) 2026 ScheduleProof contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

PolicyProof does not copy ScheduleProof's scheduling domain model, rule catalog, demo dataset, or offline grammar. It adapts the provider mechanics to PolicyProof's own closed typed schemas and solver-backed trust boundary.
