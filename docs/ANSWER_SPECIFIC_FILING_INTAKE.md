# Intake for registered filing-window checks

Use this benchmark entry point when the case specifies a registry, entity number, and reporting period. The evaluator binds a unique original record to its filing date and a locator in the pinned source. The result includes the answer, the computed deadline, and the evidence for the comparison. The intended question is whether the recorded date falls within the specified standard window.

Run from the repository root with the Python environment used for the benchmark. For example, use the pinned Charity Commission annual-return history text ZIP.

```sh
python -m bench.answer_specific_filing_intake \
  --target charity-commission 1176942 2023 \
  --snapshot 'https://ccewuksprdoneregsadata1.blob.core.windows.net/data/txt/publicextract.charity_annual_return_history.zip' \
  "$EXTRACT_SHA256" "$EXTRACT_ZIP"
```

For Companies House, pass the exact company number with leading zeros intact. Provide the locally captured filing-history HTML, with its original official URL and the SHA-256 recorded at capture. Include subsequent history pages if the first page ends within the possible filing interval.

```sh
python -m bench.answer_specific_filing_intake \
  --target companies-house 00967870 2023-12-31 \
  --snapshot 'https://find-and-update.company-information.service.gov.uk/company/00967870/filing-history' \
  "$HISTORY_SHA256" "$HISTORY_HTML" \
  --snapshot 'https://find-and-update.company-information.service.gov.uk/company/00967870/filing-history?page=2' \
  "$PAGE_2_SHA256" "$PAGE_2_HTML"
```

Repeat `--target` to evaluate a batch. The period may be `YYYY` or the exact period end `YYYY-MM-DD`. A year-only request requires one applicable filing in that year. The Charity Commission adapter uses the annual-return receipt field and requires agreement with the recorded deadline. The Companies House adapter uses the recorded original accounts filing and applies the nine-month comparison with the displayed period end as the reference date. It checks pagination through the requested period and identifies overlap by the original document locator.

Missing dates or pages, divergent issuer identities, and competing applicable records produce abstentions with reason codes. An invalid extract archive or a digest mismatch is an input error. Snapshot pins bind local bytes to the evaluation. This entry point runs offline, and its output applies to the specified standard window.

## Adaptive Companies House acquisition

Use the separate acquisition command to fetch public history from the exact company number. It starts on the first page and follows the next published page until the requested period is covered or the history ends. The default limit is six requests.

```sh
python -m bench.answer_specific_company_history 00967870 2023 \
  --max-pages 6 --output-dir /tmp/filing-00967870-2023
```

The output directory must be new. It contains the request, the captured HTML, one receipt per captured page, and the final result. The receipts supply the URL, SHA-256, and file name for offline replay with `--snapshot`. For a repeated capture, select a new output directory.

The result distinguishes completed acquisition, a page limit, a fetch failure, and an unverified history. Completed acquisition can still yield an abstention when the original record is missing or ambiguous. A page limit or fetch failure preserves the captured pages and the next required URL. Each attempt uses the given budget, with a per-request timeout and a response-size limit.
