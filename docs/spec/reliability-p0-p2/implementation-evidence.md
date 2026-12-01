# Documa P0／P1／P2 實作與驗收對照

## 概覽與放行狀態

可靠性改版在 2026-12-01 完成本機實作與驗收。工作樹驗收基準為 `9d6e411a7094`。候選原始碼封包 SHA-256 為 `4686d09c58244ebe8dd4b637c4123829d26f6c10c70437d6bc7da08b52959a72`。正式放行待同一乾淨候選提交的遠端必要檢查及 main 分支規則實證。提交、推送、分支規則套用與發布屬接下來的獨立授權。 [技術規格](technical-spec.md) · [白話規格](nontechnical-spec.md) · [分階段開發計畫](codex-development-plan.md)

## 逐項證據

| 項目 | 已驗收的變更 | 程式、驗收與本機紀錄 |
| --- | --- | --- |
| P0-00 | 在本次重現與回歸範圍內，沒有已確認的 P0 事件。涵蓋來源連線限制、未來 schema 拒絕、SQLite 失敗保留及復原情境。 | [遠端來源](../../../tests/test_remote_sources.py) · [遷移回復](../../../tests/test_code_graph_migrations.py) |
| P1-01 | 修復 PyMuPDF 版面／結構回歸並重跑 Python 3.10–3.12。CI 彙總必要工作。 | [PyMuPDF 回歸](../../../tests/test_pymupdf_adapter.py) · [CI](../../../.github/workflows/ci.yml) · `stage-8/linux-3.10`、`stage-8/linux-3.11`、`stage-8/coverage-junit.xml` |
| P1-02 | 變更行 89.09%，遷移後核心分支 90.83%，達到 85%／90% 門檻。 | [覆蓋率政策](../../../.github/scripts/coverage_gate.py) · [閘門負例](../../../tests/test_ci_coverage_gate.py) · `stage-8/coverage-policy.json` |
| P1-03 | 工具描述、角色、Python handler 及各 transport 由 ToolSpec 衍生。最終 schema 與 16 個既有行為重播通過。 | [宣告](../../../src/documa/interfaces/tool_catalog.py) · [工具契約](../../../tests/test_stage6_tool_interfaces.py) · `stage-8/final-public.json`、`stage-8/final-edge.json` |
| P1-04 | Windows x64 CPython 3.10、Linux x86_64／ARM64 CPython 3.10–3.12。七組候選實裝、doctor、pip check 和 MCP smoke 通過，另從同一 sdist 獨立重建安裝。 | [候選驗證](../../../scripts/verify_release_candidate.py) · [安裝矩陣](../../documa/install-0.9.0.md) · `stage-8/verified-local-candidate.json` |
| P1-05 | 六種 metadata 條件共用正規化及比對規則。Collection v5 和索引世代游標已驗證。12 組交錯量測 p95 均在門檻內，最大增加 4.04 ms。 | [過濾測試](../../../tests/test_search_metadata_filters.py) · `stage-4/final-linux-performance.json` |
| P1-06 | 文件與 Code Graph 回條同時記錄來源、內容、定位和索引摘要。舊資料、授權範圍、固定 Git commit、遠端未重驗及完整回應預算均有測試。 | [共同回條](../../../src/documa/core/evidence.py) · [回條測試](../../../tests/test_evidence_receipts.py) |
| P1-07 | AST 依賴測試會拒絕新增反向匯入與跨域循環。共用邏輯移至責任所在層，保留舊匯入。已登錄庫內文件仍經正式 parser registry 接入 Code Graph。 | [架構邊界測試](../../../tests/test_architecture_boundaries.py) · [現況架構](../../documa/architecture-current.md) |
| P2-01 | 45 個內建選擇與 19 個解析結果維持基線。獨立擴充 wheel 安裝後，按 distribution 和 entry point 明確允許才載入。 | [擴充方式](../../documa/source-adapters.md) · [註冊測試](../../../tests/test_adapter_registry.py) · `stage-5/final-linux-adapters.json` |
| P2-02 | 本機 HTTP 304 和 Drive 同版本情境實測為 0 payload bytes、0 parse。涵蓋權限切換、no-store、逾時、截斷、TTL、配額與並行清除。 | [遠端來源測試](../../../tests/test_remote_source_cache.py) · [啟用與停用](../../documa/remote-pdf.md) |
| P2-03 | 經宿主允許的 retriever 提供候選，Documa 查驗原 IR、世代和文件範圍後合併。120 個預設 lexical 排序與分頁結果維持基線。 | [混合檢索測試](../../../tests/test_collection_hybrid.py) · [宿主設定](../../documa/collection-retrievers.md) · `stage-7/final-linux-lexical.json` |
| P2-04 | 實際 v1 fixture 遷移至 v2，保留證據 ID 與已發布世代。注入中斷可再試，已驗 SHA-256 備份復原、舊讀者與未來版本拒絕時原檔不變。 | [實際 v1 fixture](../../../tests/fixtures/codegraph/schema-v1.sql) · [遷移與復原測試](../../../tests/test_code_graph_migrations.py) |
| P2-05 | 批次重驗支援 1–50 個 claim、總計最多 200 筆。保留輸入順序，核對混合狀態、修改、移位、固定 Git、刪除和重複引用。 | [批次工具測試](../../../tests/test_verify_evidence.py) · `stage-6/final-Windows-verify-stdio.json` |
| P2-06 | 1k／10k／100k 文件的 p95 為 1.407／4.776／35.451 ms。每層 1% 新增、更新、刪除，10 個抽樣查詢與乾淨重建一致。 | [生成與重跑方法](../../../benchmarks/collection_scale/README.md) · `stage-7/final-linux-scale.json` |
| P2-07 | 現況架構、歷史入口與安裝導覽互相連結。文件檢查比對實際 Python／CLI／MCP 契約與 wheel 矩陣。 | [現況架構](../../documa/architecture-current.md) · [文件檢查](../../../scripts/verify_current_documentation.py) |
| P2-08 | 三版本各自驗證最低及最高相依和 pip check。八份 CycloneDX 1.7 SBOM 核對 Python 相依與原生元件。 | [依賴矩陣](../../../.github/workflows/ci.yml) · `stage-8/deps-cp*-floor`、`stage-8/deps-cp*-highest`、`stage-8/candidate-sboms` |
| P2-09 | 29 個穩定指標三次校準一致；錯頁與讀序逆轉會被阻擋。自動 provider 觀察結果為 12 通過、5 失敗、1 略過。 | [固定政策](../../../fixtures/quality/gate-policy.json) · [品質閘門](../../../.github/scripts/quality_gate.py) · `stage-8/final-stable-quality.json`、`stage-8/automatic-quality-observation.json` |

## 執行環境與重跑

Linux CPython 3.10、3.11、3.12 各有 865 項測試通過、14 項略過、71 個 subtests 通過。Windows 完成候選實裝與穩定品質閘門。ARM64 以 QEMU 和固定 wheelhouse 在無網路容器實裝。規模數字來自固定模板的集合索引與搜尋量測。遠端功能用本機 HTTP 與 Drive 測試服務驗證。 [格式、介面與限制](../../documa/architecture-current.md)

在已安裝文件及 tokenizer 依賴的 repo 環境執行以下命令。第一項執行測試套件，第二項量測固定品質，第三項檢查公開契約與文件一致性。

```bash
python -m pytest
python .github/scripts/quality_gate.py --output stable-quality.json
python scripts/verify_current_documentation.py
```

表中的 `stage-*` 路徑位於本機 `build/reliability/`。包含完整使用條件、摘要、依賴版本和原始量測。發行流程另從乾淨提交建置，並要求該提交的 CI、同一品質政策與分支規則證據。 [發行工作流程](../../../.github/workflows/linux-wheels.yml) · [安裝、校驗與回滾](../../documa/install-0.9.0.md)
