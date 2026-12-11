# 圖譜用量開發驗證

## Stage 0 基線

基線來源為 `fb770e4ccd1d62a2ba9a40b7b168445b4ad6a899`，Windows AMD64、CPython 3.10.10、SQLite 3.39.4、本機 `o200k_base`。產品程式使用工作樹 `src`。證據輸出位於 `build/graph-token-economy/`。

| 檢查 | 基線結果 |
| --- | --- |
| Collection 與 CodeGraph 現有測試 | 50 通過。pytest 結束時有 pyreadline3 的 Windows console 清理訊息，程序回傳 0。 |
| PCB 14 題 | 3 次暖機後 5 次重播均通過。9 筆審核目標候選，8 筆 `verified`，表格污染維持 `structure_uncertain`。工具參數加回應中位數 11,027 tokens。 |
| 中英文小集 | 3 次暖機後 5 次重播均通過。3 題的引文通過，1 題確認無命中。工具參數加回應中位數 2,258 tokens。 |
| CodeGraph 固定 12 題 | 在工作樹外隔離 Git 快照，完成每題 3 次暖機、5 次量測。校正後 10/12 同時命中前三和來源，4 個精確符號均排首位。起始工作樹與固定快照各有兩題證據缺口。固定快照缺少跨來源規格題的前列證據，兩者均未命中 adapter 依賴題。 |
| SCIP 輸入 | 用固定的 `@sourcegraph/scip-typescript@0.5.2` 從 3 個本機 TypeScript 檔產生真實索引。包含定義、對外匯出與別名引用。實際匯入和 Git 來源核對由 Stage 4 驗證。 |
| 宿主 | 本機重播可計算序列化的工具參數與結果。Function Calling agent profile 的 22 個工具共 7,699 schema tokens。宿主模型的請求用量、可強制上限與 Streaming 取消需在支援的宿主路徑另做實測。 |

CodeGraph 題庫校正 `sync_code_graph` 定義位置、SQLite 查詢存取層與本機 tokenizer 位置。原公開匯出 `documa.codegraph.store.sync_code_graph` 保留為另外的評估線索，基線精確符號門檻使用真正的定義。 [固定題庫](../../../tests/fixtures/codegraph/queries.json) · [現有公開匯出](../../../src/documa/codegraph/store.py)

### 重現方式

先準備已快取的 `o200k_base` 並讓 Python 載入此工作區 `src`。以下命令從 repo 根目錄執行。PCB 需要對應的 40 篇文件衍生索引。中英文小集由腳本在暫存位置建置。

暖機量測期間，請保留索引範圍中的檔案版本。有並行編輯時，將 Git 快照解開到工作樹外的本機暫存目錄，並以 `--repository` 指向該目錄。工作樹內遭 Git 忽略的快照目錄可能漏掉來源。

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -B -m pytest -q tests/test_collection_index.py tests/test_code_graph.py
python -B -X utf8 benchmarks/token_economy/replay_collection.py --output build/graph-token-economy/stage-0-bilingual.json
python -B -X utf8 benchmarks/token_economy/replay_collection.py --fixture benchmarks/token_economy/collection_fixtures/pcb.json --store build/pcb-query-replay/paired-structured-store --output build/graph-token-economy/stage-0-pcb.json
python -B -X utf8 scripts/benchmark_code_graph.py --scratch-dir build --query-suite tests/fixtures/codegraph/queries.json --query-intent explore --query-warmups 3 --query-samples 5 --check-query-quality
```

SCIP 使用工作區下的獨立安裝，並把索引寫入 `build`。先以 `npm --prefix build/graph-token-economy/scip-tool install --save-exact --ignore-scripts --no-audit --no-fund @sourcegraph/scip-typescript@0.5.2` 安裝，再用該目錄的 `node_modules/.bin/scip-typescript` 執行 `index --cwd tests/fixtures/codegraph/scip-typescript --output <absolute-build-path> --no-progress-bar`。索引包含環境特定的專案根目錄，保存各次產物雜湊與來源清單。 [索引器](https://github.com/sourcegraph/scip-typescript) · [測試輸入](../../../tests/fixtures/codegraph/scip-typescript)

## Stage 1 多題共用預算

選用 compact 模式已接入 CLI、Python、MCP 與 function calling。沿用 legacy 搜尋，增加共用的 SQLite 讀取交易、依題序輪詢放入結果、原文去重與世代綁定續讀。首輪量測同時執行測試，首筆證據 p95 未達門檻。改用單一讀取交易後，在沒有並行 pytest 的條件下，暖機 3 次並交替兩路重跑 5 次。

| 檢查 | Legacy | Compact |
| --- | ---: | ---: |
| PCB 整批工具參數與結構化結果中位數 | 11,027 tokens | 8,290 tokens |
| PCB 首筆已核對證據 p95 | 401.56 ms | 108.11 ms |
| 中英文小集工具參數與結果中位數 | 2,274 tokens | 1,673 tokens |
| 中英文小集首筆已核對證據 p95 | 22.86 ms | 21.48 ms |

PCB 兩路均保存全部 9 筆目標候選、8 筆可核對引文和 1 筆 `structure_uncertain` 表格定位。中英文小集 3 筆引文全部通過。以上量測不含宿主模型呼叫。回歸 50 通過，包含集合查詢、增量更新、混合候選、原文片段查核和工具介面。Ruff 與 `git diff --check` 通過。

MCP 透過真實 stdio 的 agent profile 發現新參數與續讀欄位。單題 compact 取回 2 筆證據與 2 筆原文，完整 MCP JSON 回應的本機計數為 457 tokens，與工具預算回條相符。回條為 `build/graph-token-economy/stage-1-mcp.json`。

重播沿用 Stage 0 命令，兩組 Collection 各加 `--paired`。成對報告為 `build/graph-token-economy/stage-1-pcb-isolated.json` 與 `build/graph-token-economy/stage-1-bilingual-isolated.json`。 [精簡模式用法](../../documa/collection-retrievers.md)

## Stage 2 符號地圖與短證據

工作樹快照放在 repo 外的暫存位置。同一圖譜以每題 3 次暖機與 5 組交替順序量測 legacy 和 proof。proof 在 12 題中有 11 題同時命中前三及證據，精確符號 4/4。兩路中有 10 題同時支持預期證據。

| 檢查 | Legacy | Proof |
| --- | ---: | ---: |
| 12 題工具參數與完整回應用量中位數 | 1,864.5 tokens | 1,443.5 tokens |
| 10 個配對命中型案例的首筆證據 p95 | 1,655.50 ms | 1,541.85 ms |

用量下降 22.6%，完整輸出上限、命中與延遲守門通過。adapter 依賴題仍缺能支持預期檔案的證據。合成程式庫回歸另核對公開匯出、實作、實際呼叫位置、相對路徑範圍、游標失效與 Git 不同版本引用。

CodeGraph、索引遷移與工具介面合計 50 項回歸通過。MCP stdio 的 agent profile 成功發現並實呼叫新 proof view，傳回 1 筆可核對的函式原文，259 tokens 與預算回條一致。

重播沿用 Stage 0 的隔離 CodeGraph 指令並加上 `--query-view proof --compare-query-view legacy`。報告位於 `build/graph-token-economy/stage-2-codegraph-paired.json` 和 `stage-2-codegraph-acceptance.json`。 [地圖與取證用法](../../documa/code-graph.md)

## Stage 3 本機主題導航

用 4 份文件及 6 道題的可攜測例，對照相同候選與回應上限的詞彙和主題路徑。材料偏移量的比較、低溫條件及副本題可取回第二份文件的原文。重複原文只累計一份見證。同作者的來源仍可閱讀，並標示共享作者。單一來源、無命中與受限頁次保留各自的狀態。

關閉網路的重播通過，包含啟用、更新、移除和停用。建置所測集合的 FTS 與主題資料共約 222 ms，整份 SQLite 索引 84 KiB。這次量測使用小型測例。主題路徑用於跨文件比較，精確找原詞及無須找第二來源時可使用詞彙路徑。

報告位於 `build/graph-token-economy/stage-3-topic-replay.json`。重播用 `python -B -m pytest -q tests/test_collection_index.py -k topic` 驗證候選、引用、重複來源、更新、刪除和回退。 [主題路由用法](../../documa/collection-retrievers.md)

## Stage 4 版本化 SCIP 參照

以 `scip-typescript/0.5.2` 對三個有 Git commit 的 TypeScript 檔案實際產生二進位索引，匯入並取回定義、匯出和引用。含 emoji 同一行的 UTF-16 索引位置正確轉成 Unicode 字元位置。兩個 `describe` 保持不同符號。已變動的工作樹回退，指定原 commit 則可重讀精確證據及重驗回條。錯誤索引雜湊、錯誤來源雜湊和越界輸入均被拒絕，前次成功匯入維持可讀。

實測亦涵蓋重複匯入、證據預算、取消使用指定工作區衍生資料與重新同步。產生的 commit、來源清單、取證種類及 token 回條見 `build/graph-token-economy/stage-4-scip.json`。 [真實索引煙霧測試](../../../scripts/smoke_scip_index.py) · [匯入說明](../../documa/code-graph.md)

## Stage 5 按需全局綜合試點

6 項宿主契約測試通過，涵蓋明示選用、缺少可強制限制的宿主、原生串流分段、取消時停止追加內容、超限及缺少用量回條。另用真實本機文件集合呼叫試點介面，查到兩筆可核對原文，共 16 個原文 tokens，並依宿主能力回傳 `evidence_only`。程式與資料維持本機工作流程。

此執行環境沒有可供試點核對的模型限制與請求用量回條。AC-06 的真實模型用量和答案品質對照為未執行，試點維持選用且尚未放行。可重跑的本機回條為 `build/graph-token-economy/stage-5-local-fallback.json`，契約測試為 `python -B -m pytest -q tests/test_topic_synthesis.py`。 [宿主介面與上限](../../documa/collection-retrievers.md)

## Stage 6 整合回歸

- Windows CPython 3.10 搭配相容的 Rust PDF、Rust Office 和 LingXi 原生元件執行完整 `tests`，783 項全數通過。測試副本提供目前工作樹原始碼給主程序和子程序，並指向本 repo 的測試命名空間。回條為 `build/graph-token-economy/stage-6-windows.txt`。
- Linux 使用現有的隔離 WSL 驗證發行版，CPython 3.12.3 搭配離線 x86_64 wheelhouse。套件分層、Collection、原文查核、CodeGraph、遷移、工具介面與綜合試點共 100 項通過。回條為 `build/graph-token-economy/stage-6-linux.json`。
- MCP stdio 的 agent profile 有 21 個可呼叫工具，與 ToolSpec 的 MCP 集合一致。主題路由與 CodeGraph proof 實呼叫分別為 440 與 257 tokens，序列化回應與回條相符。回條為 `build/graph-token-economy/stage-6-mcp.json`。
- 同一 tokenizer 下，Function Calling 的 agent profile 維持 22 個工具，整套定義由 7,699 增至 8,152 tokens。工具參數和回應的節省需獨立報告。第一次載入全部工具定義時，增加的固定成本可能抵銷一次 CodeGraph 查詢的節省。實際宿主的載入與快取用量另列，尚未量測。回條為 `build/graph-token-economy/stage-6-schema.json`。
- 整合時將帶簽章續讀和檔案鎖移至 `storage`，`core` 保留序列化計算與預算判斷。分層測試 6 項通過。
- 最終原始碼的 Collection 隔離配對通過。PCB 用量中位數 11,027→8,292 tokens，首筆已核對證據 p95 522→181 ms。中英文小集用量 2,273→1,668 tokens，p95 30.0→22.6 ms。兩路支持的證據維持一致。配對用量與核對狀態見 `build/graph-token-economy/stage-6-pcb-acceptance.json` 與 `stage-6-bilingual-acceptance.json`。
- 最終 CodeGraph 隔離配對在 12 題中有 11 題同時命中前三和證據。工具用量中位數 2,044→1,517.5 tokens，下降 25.8%。兩路共同命中的 10 題，首筆證據 p95 為 1,791→1,741 ms。先前與完整測試並行的回放未達延遲門檻，這組在測試結束後重跑。回條為 `build/graph-token-economy/stage-6-codegraph-isolated-acceptance.json`。

## Stage 7 文件與插件交付

同步四宿主的 Collection 技能和現有三宿主的 CodeGraph 技能。新參數以宿主實際工具 schema 為啟用條件。重新封裝並查核 Codex、Claude Code 與 Hermes 的三份本機 ZIP。

實跑 CLI 主題取證、符號地圖、短取證與停用主題索引，前三種結果分別為 450、223、248 tokens。TypeScript 精確索引使用公開 CLI 匯入，通過原文重讀與回條檢查。文件與插件同步後再跑 CodeGraph 固定 12 題，11 題同時命中前三和證據。回條為 `build/graph-token-economy/stage-7-examples.json`、`stage-7-scip-cli.json` 與 `stage-7-codegraph-smoke.json`。

`package_plugins.py --check`、`validate_agent_plugins.py`、`verify_current_documentation.py`、白話用語檢查與 Ruff 均通過。文件、確定性封裝和依賴邊界合計 10 項回歸通過。
