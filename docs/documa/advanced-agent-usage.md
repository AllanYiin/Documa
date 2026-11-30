# 進階 agent 使用方式

適用於 Documa 0.9.0；文件入門見 [README](../../README.md)。

## Dynamic Skill Loader

Skill loader 使用混合策略：sync 時編譯所有已授權 roots 的 `name`、`description`、triggers、blocks、resources 與權威 dependency edges；task 到來時先選最多三個 skills，再在其中選 blocks、補齊 ancestors／explicit dependencies，最後依真實 tokenizer budget 組成虛擬 `SKILL.md`。它不執行 scripts、不注入 binary assets，也不摘要或改寫來源指令。

```powershell
documa skills root-add managed D:\agent-skills --priority 10
documa skills sync
documa skills load "替這個專案做安全的發布檢查" --max-tokens 3000
documa skills status
```

Managed root 應放在 Codex 原生 skill 掃描路徑之外；原生路徑只保留 plugin 內的精簡 `documa-skill-loader` bootstrap。

若是明確要接管既有 native skill library，可使用 `--allow-native-scan-overlap` 顯式授權；預設仍拒絕重疊，避免無意間由兩個 loader 重複注入同一 skill。

Python API 可直接使用：

```python
from documa.skills import load_skill_bundle, sync_skill_roots

sync_skill_roots(store_dir=".documa")
bundle = load_skill_bundle("檢查發布流程")
```

Runtime 完全不呼叫 LLM。若團隊要提高同義詞或觸發條件召回，可在 `sync_skill_roots(..., enrichment_provider=provider)` 接入少量、可快取的離線 enrichment；其輸出只會成為 derived routing metadata，不能建立 instruction 或 dependency truth。

### Shared ContextIR 與 HarnessFold

Documa 可把 DocumentIR、compiled SkillIR 或明確指定的程式碼檔投影成可丟棄的 ContextIR 1.0。ContextIR 的 block 正文與 SHA-256 是取證依據；typed relations 只用於有界導航。來源 digest 不符時 graph 會停用並退回 lexical-only，`INFERRED`／`AMBIGUOUS` 邊預設不展開。

```powershell
documa context-build document out/report/documa.ir.json --out .documa/report.context.json
documa context-build code src/app.py --additional-source src/service.py --out .documa/code.context.json
documa context-build skill my-skill --store-dir .documa --out .documa/skill.context.json
documa context-search .documa/code.context.json "誰呼叫 validate" --intent explore
documa context-read .documa/code.context.json --block-id <block-id> --total-max-bytes 20000
```

這組進階工具也可經 MCP 使用：`documa_build_context`、`documa_context_search`、`documa_context_read_blocks`。它們不加入預設 `agent` profile，以免每次請求支付額外 tool-schema tokens；HarnessFold 透過固定啟動設定引用此契約，負責 folding／lifecycle，而不再複製 Documa 的文件、程式碼與 skill 閱讀權責。

### Repository Intelligence Graph

Documa 的持久化 CodeGraphIndex 會在本機 SQLite sidecar 中記錄 Python workspace、file、module、class、function、method、imports、calls、inheritance、cycles 與 coupling metrics；完整原始碼不寫入 index。每條關係保留 resolver、`EXACT`／`RESOLVED`／`POSSIBLE` resolution、來源位置與檔案 hash，動態呼叫、star import、reflection 等未解析區域則列入 uncertainty receipt。

```powershell
documa code-graph-sync . --store-dir .documa
documa code-graph-query <workspace-id> --intent impact --symbol documa.context.ContextService.search
documa code-graph-read <workspace-id> --block-id <node-id> --expected-generation <generation>
```

```python
from documa.codegraph import query_code_graph, read_code_evidence, sync_code_graph

sync = sync_code_graph(".", store_dir=".documa")
impact = query_code_graph(
    sync["workspace_id"],
    intent="impact",
    symbols=["documa.context.ContextService.search"],
    store_dir=".documa",
)
evidence = read_code_evidence(
    sync["workspace_id"],
    [impact["nodes"][0]["nodeId"]],
    expected_generation=sync["generation"],
    store_dir=".documa",
)
```

MCP 的 `documa_sync_code_graph` 屬 admin profile；`documa_query_code_graph`／`documa_read_code_evidence` 屬 advanced。預設 agent profile 只增加單一 `documa_code_context`，在一次呼叫內回傳 bounded proof path、uncertainty receipt 與最多三個經 hash 驗證的 evidence blocks。ContextIR 1.0 與既有 `context_from_code()` 行為不變。

Release gates 可用 `scripts/evaluate_skill_loader.py` 驗證 explicit-name Top-1、held-out Recall@3、median context reduction 與選配的 agent pass-rate delta；已有 1,000-skill store 時，`scripts/benchmark_skill_loader.py` 會檢查 warm-load p95 是否低於 250 ms。
