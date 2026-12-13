# Token usage and cost analysis

This run covered 500 requests.

| Provider | Model | Model attempts | Calls with token counts | Input tokens | Cached reads | Cache writes | Output tokens | Reasoning tokens included in output | Estimated cost |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| OpenAI Responses | `gpt-6-luna` | 3,642 | 3,637 | 21,343,272 | 16,665,336 | 4,526,200 | 2,139,388 | 981,244 | $1.817296 |
| OpenAI Responses | `gpt-6.2-sol` | 1,285 | 1,285 | 8,848,010 | 4,029,479 | 4,724,924 | 531,196 | 145,538 | $17.714432 |

- Responses reported 32,861,866 tokens in total.
- Observed use averaged 65,723.73 tokens per request.
- Recorded usage cost an estimated $19.531728 in total.
- Estimated cost averaged $0.039063 per request.
- Model attempts with uncertain or unpriced billing totaled 5. Reservations held for those attempts totaled $0.089107.
- Recorded model attempt outcomes were completed 4,922, transport error 5.
- Cost estimates use recorded usage and standard or configured rates. [OpenAI pricing](https://developers.openai.com/api/docs/pricing).
