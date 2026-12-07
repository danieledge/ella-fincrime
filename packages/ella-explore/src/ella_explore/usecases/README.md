# Use cases

A use case here is a YAML file with an opening question, a tool allow-list, budgets and, where it
needs them, extra rules for the system prompt. It runs on the exploration loop. It can only narrow
what the caller may do: the tools are intersected with the caller's entitlements, and no key turns a
control off. Unknown keys are refused.

This is not the format of ADR 0151, which has no loader yet. The files will move to it when it does.

| Key | Meaning |
|---|---|
| `id` | lower case name, same as the file |
| `title` | shown in the screen |
| `question` | what is asked when the user types nothing |
| `tools` | tools the run may use, from `ella_explore.config.ALL_TOOLS` |
| `require_findings` | ask once for `record_finding` before accepting an answer with none |
| `budgets` | fields of `ella_explore.config.Budgets` |
| `instructions` | added to the system prompt |
