---
name: documa-codegraph
description: Use when the user asks Codex to locate code symbols, inspect imports or dependencies, trace callers/callees, find cycles, or assess repository change impact with source evidence. Do not use for runtime profiling, UI graph rendering, or security taint analysis.
license: MIT
metadata: {"language":"en","category":"code","integration":"mcp","short-description":"Evidence-bound repository code, dependency, call, and impact graph"}
---

# Documa Code Graph Workflow

Use Documa's repository graph as navigation and the source file as evidence.

## Workflow

1. Confirm that `documa_code_context` is visible and that the repository has a synchronized workspace id. If the graph is missing, synchronize the explicit repository root through the admin tool or `documa code-graph-sync <root>`; do not scan unrelated directories.
2. Use `explore` for a question without a known symbol, `tour` for a source-located walkthrough, or `git_diff` with `base_ref` and `head_ref` for change review. Use `lookup`, `dependencies`, `callers`, `callees`, `trace`, `impact`, `cycles`, `overview`, and `diff` for their existing graph operations.
3. Prefer an exact node id or qualified symbol in `symbols`. Use `targets` for trace endpoints. Keep `max_hops=2` unless the requested chain genuinely requires more.
4. Call `documa_code_context`. When its schema offers `view`, use `map` to locate symbols and `proof` to read verifiable source. Follow the continuation for omitted results. The legacy view contains up to three verified evidence blocks.
5. Treat `EXACT` and `RESOLVED` edges as hard navigation. Leave `include_possible=false` by default; when enabled, label `POSSIBLE` paths as candidates rather than facts.
6. Report the direct answer, the evidence locators/spans and hashes actually read, then the uncertainty receipt. Dynamic dispatch, reflection, star imports, monkey patches, and unresolved calls are explicit limits, not proof of no dependency.

## Hard Rules

- Graph paths are not final evidence. Base claims on returned evidence blocks.
- Use the host's existing model for answers, explanations, PR summaries, and documents. Preserve native Streaming when the host supports it. Documa provides structured evidence and needs no additional model key.
- When freshness is stale, synchronize the same workspace scope before citing current files. Cite historical changes with their commit, locator, span, and source hash.
- Never hide stale generation or source hash failures by reading an older graph.
- Do not claim Python runtime completeness; state whether a path is exact, resolved, possible, or unresolved.
- Model-generated summaries, when present, are derived metadata and cannot create authoritative graph edges.
- Repository indexing is local derived state; it does not authorize publishing, deployment, or external source upload.
