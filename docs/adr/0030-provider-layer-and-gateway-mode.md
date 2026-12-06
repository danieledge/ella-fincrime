# 0030. Provider layer: two adapters, one gateway endpoint, a guard in front

Status: accepted, 2026-12-06

## Context

The owner decided on 2026-12-06 that the MVP is cloud-only and goes through an LLM gateway.
Local models stay a supported provider. Until now `ella-llm` held a fake and a stub.

## Decision

- Two adapters behind `ChatModelPort`: `OpenAICompatibleChatModel` (chat completions, which
  gateways, vLLM and Ollama speak) and `AnthropicChatModel` (Messages API). Both support tool
  calls, JSON-schema output, streaming, per-call timeouts, retry with backoff on 429 and 5xx
  (honouring Retry-After), and cancellation through a `CancelToken`.
- Gateway mode is configuration, not code: a base URL, extra headers, and an alias map
  (`ella-reasoner` to whatever the gateway routes on). `ella_llm.gateway` loads it from TOML.
  Pointing the same config at a provider or a local server changes `base_url` and `protocol`.
- Structured output: the adapter asks for a schema in the form the provider supports (the
  Anthropic adapter forces a `respond` tool). `generate_structured` validates with jsonschema,
  and on failure makes exactly one repair call that quotes the validator message. A second
  failure raises. Usage and cost are summed over both attempts.
- Credentials come only from the SDK's secret references (`env://NAME`, `file:///path`). A
  literal key in the configuration is refused at load time. Errors are raised `from None` and
  pass through a redactor so a key cannot reach a log or an exception. A test sends a key through
  every failure path and searches logs, exceptions, prompts and run records for it.
- Budget: a sqlite ledger with reserve, settle and release. A per-run and a per-day cap are
  checked before the call against the worst case (prompt estimate plus max_tokens). No budget,
  no pricing, or an unreadable ledger stops the call. It fails closed.
- `GuardedChatModel` wraps an adapter: route, outbound scan, budget, call, drift check, output
  scan, settle, record. A cloud tier with no scanner or no budget is refused at the first call.
- Capability probe (tool calling, JSON mode, JSON schema, max context) with a cached JSON file
  and a TTL. Max context comes from the provider's metadata endpoint when it has one, else from
  the declared value in configuration, and is reported as `provider`, `declared` or `unknown`.

## Consequences

- Cost is known only when pricing is configured; otherwise the call is metered in tokens and
  `cost_usd` is None, and a budget in dollars refuses to run.
- The two adapters share `http.Transport`, so retry behaviour is the same and tested once.
- Streaming is scanned on the request side and on the assembled output. Text already sent to a
  user while streaming is not recalled; the ask and triage graphs do not stream to the browser.
