# Stopped v6 run: accounting and correction

Verified 2026-12-13 07:38 UTC. The user stopped the process with Ctrl+C. Its manifest is failed / KeyboardInterrupt. Nothing was published to root output.csv.

| Quantity | Value |
| --- | ---: |
| Selected cases | 500 |
| Distinct cases with provider attempts | 106 |
| Saved final case traces | 103 |
| Saved traces marked complete | 92 |
| Saved traces marked failed | 11 |
| Manifest completed count | 91 |
| Response attempts | 1,183 |
| Responses with token usage recorded | 1,180 |
| Recorded usage cost | $4.440926205 |
| Held reservation for 3 interrupted requests | $0.083490500 |
| Conservative debit from the $40 authorization | $4.524416705 |
| Remaining allowance, rounded down to cents | $35.47 |

The manifest count lagged one saved completion when interruption arrived. No files were patched to conceal this. The three provider outcomes are unknown after interrupted shutdown; their reservations are retained, not set to zero. Future validation and replacement-run ceilings must fit within the remaining allowance. Earlier smoke/pilot runs preceded the full-run authorization and are reported separately.

The 11 saved failures map to four repeated issues: automatic copy attribution across context sources (47,55,68,89,107,131), a bare-market scope summary (52), labels on a unique quote (50,88), and mixed visual/copy references rejected by the local literal-text audit (70,77). These were integration/format issues, not discovered allocation arithmetic errors. The copy-format rule is stricter than the published field guide; the planner now emits separate literal-copy and visual recommendations so its output is unambiguous and independently checkable. The evaluator was not weakened.

V7 changes are generic: neutral contextual source references, explicit scope IDs, no timestamp claim for still images, canonical single-quote terms, and pre-final literal-reference repair guidance. Tests include the actual failure patterns. All 149 core tests and four launcher tests passed before the final six-case launcher expansion.

The user's 7-day project analytics screenshot reports 10,628,370 tokens, 1,865 requests, a 68.6% prompt-cache hit rate, $6.80 December spend and a $9.23 credit balance. This is a project-wide snapshot, not the final scored-run usage report or a measure of prediction quality. The user intends to add $30 credit; completion of that top-up has not been confirmed. The usage authorization stays $40.
