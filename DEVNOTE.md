# DEVNOTE

## SNAPSHOT — 當前狀態

最後更新：2026-12-01T10:41+08:00
交接狀態：verified

### 目標與授權範圍

依 Codex /prompts:devloop 依序完成 Documa P0／P1／P2 Stage 0–9 的本機實作和驗收。基底 9d6e411；推送、分支規則套用及發布各自需要授權。

### 目前進度

Stage 0–9 的本機實作、規格與驗收已完成。40 個 Python／function-calling 工具採 ToolSpec，MCP 按既有 transport 差異與 profile 發布。已交付引用回條與批次重驗、metadata 篩選、adapter 登錄、授權分區快取、Code Graph v2 及混合檢索。Collection 實跑 1k／10k／100k，p95 1.407／4.776／35.451 ms，增量抽樣與全量結果一致。

Linux 3.10／3.11／3.12 各 865 PASS、14 SKIP、71 subtests。最低與最高相依組各三個，變更行 89.09%、核心分支 90.83%。29 個穩定品質指標連續三次一致；自動 provider 觀察組 12 PASS、5 FAIL、1 SKIP。七組候選實裝、獨立 sdist 離線編譯與實裝、八份 SBOM 均通過。

Stage 9 現況架構、逐項證據與安裝指引已交付。README 與 reference audit 各 100/100；13 個文件及閘門測試通過，並在重建後的已安裝 runtime 核對版本、doctor、解析、搜尋、讀取與引用。正式放行須有乾淨候選 SHA 的遠端必要檢查與分支規則證據，目前未放行。

可靠性改版已提交並推送至 origin/main（2c7ddab）。本機 0.9.0 封裝候選保留在 E:\Documa-stage8-26d11837b2744a4cb50d199d17847143\candidate.Xtb6tl。

GitHub CI 46559974425 已在 2c7ddab 通過。Documa main 已追蹤兩套 Rust parser 發行來源，候選 sdist 已核對收錄。兩個本機獨立 parser 目錄尚無 Git metadata。現有本機 v0.9.0 指向 12e4614，GitHub 尚無同名 tag。

### 下一步

先確認 0.9.0 的正式發行 SHA 及本機舊 tag 用途，再依選定 SHA 驗證遠端候選、補齊 OpenClaw 0.9.0 與平台 bundle。獨立 Rust 專案的備份或發布另依授權處理。

### DECISIONS

- 維持 Documa 文件理解套件定位、既有公開 Python／CLI／MCP／function calling 和文件原文。DocumentIR 維持 parser-neutral，SkillIR、ContextIR 及圖譜各保留授權範圍。來源與可重建衍生索引分離，共用契約按實際需要抽出。
- 本次規格沿用現有七組預建 wheel。Python 語言版本支援和原生 wheel 平台要分開驗證。公開規則和實際發行另循授權。
- 公開搜尋回應保留短 ID、來源導航與預算；MCP stdio 是單份 compact JSON，direct tool 呼叫既有 envelope 相容。Collection 讀取鍵為 document_id + block_id。任何新 receipt 計入完整回應預算。
- PDF 保留 Rust-first auto、明確 pymupdf 回退和既有 OCR、renderer 界線。原生座標保留 layout_unrotated_top_left；Office 結構位置不冒充 PDF 頁碼，auto 回退沿既有能力 allowlist。Office 暴露 auto/rust/python。
- LingXi 摘要是可重建的逐句來源投影，保留 raw／normalized 和 Unicode code-point offset。Rust LingXi schema v2 byte spans 由 adapter 驗證。keyword_provider=ngram 是相容回退。Provider 或 tokenizer 變更需重建衍生索引。
- Dynamic Skill Loader 維持顯式 roots、獨立 SkillIR 與衍生索引、真實 tokenizer 預算。來源指令原文保留，必要 supporting resources 用讀取動作取得。原生掃描重疊只許逐 root opt-in。安裝升級使用 python -m documa.install 的既有守門流程。
- CI 對 CPython 3.12 強制 85% 變更行／90% 核心分支。release gate 只接受同 SHA 的乾淨 required coverage 與遠端 required-check 證據。本機 working-tree receipts 可檢核相同 sdist，獨立留存。
- Stage 2 保留各 transport 原有的曝光差異、CLI 旗標與序列化。MCP 各 profile 依 ToolSpec 註冊並保留順序；CLI-only 指令留在 CLI。寫入工具從既有 import 轉接共用原子 UTF-8 writer。
- 本機讀取的回條雜湊完整原始引用；續讀位置維持既有游標。獨立 IR 按輸出目錄的上層範圍重驗，已登錄 ID 只在登錄與 IR 摘要相符時重驗其已授權來源。遠端讀取不發出網路請求。
- Stage 4 讀取實體 PDF 頁碼，Office／Markdown 結構位置不算頁碼。只採 IR 已記錄的來源語言、信心和 OCR 來源；原始 enum low、medium、high 規範為 0、0.5、1，未知不比對。Strict schema 的選用子欄位可用 null 表示省略。
- DOCUMA_SOURCE_ADAPTERS 須由宿主啟用精確 distribution 和 entry point。遠端快取只在有持久輸出、啟用模式和可信範圍時運作；Drive 帳號授權與已實測的版本綁重驗，HTTP 條件只送已核對的同一最終 URL。
- Code Graph v2 在既有 SQLite 交易同步凍結來源與參照雜湊，v1 可唯讀或在同步時遷移。復原只接受同 workspace 版本及雜湊吻合的備份。批次文件重驗要比對不同解析產物時可指定 current_ir_path；歷史快照未能核對回 unknown。
- Stage 7 選用 retriever 只取得 query 和已授權的 scope，候選的文字及引用由 Documa 原 IR 提供。規模基準以 256 個固定中英文 IR 模板配置成實際 registry 和 SQLite 文件數，量測 collection 索引與搜尋；模板 sidecar 共享，PDF 原始解析不計入 collection ingest。
- 穩定品質採固定 PyMuPDF／ngram 政策、鎖定來源和標註 SHA-256，並各驗證 PDF en／zh-Hant、雙語 Markdown、DOCX zh-Hant 的引用與搜尋。完整 auto provider 仍觀察。候選輪檔使用同一 sdist 的 Python 內容與雜湊相同的已驗證原生件；另從 sdist 獨立離線編譯及安裝。
- README 和歷史架構入口連到現況資料。安裝 bundle 用 pip check 與 CLI version 驗證 runtime；需要 doctor 核對專案時，指定同版 repo checkout。

### LANDMINES

- 歷史 Actions 和現在工作樹測試依賴不同。最新品質 benchmark 仍 exit 1。本機 wheel 建於提交之前，依原始碼封包摘要辨識。
- Rust PDF 完整跨樣本品質仍不能由真人小樣本或 readiness 成績替代。保留既有 PyMuPDF 替代路徑。Code Graph pytest 暫存避免 build/ 等被排除目錄。
- 安裝測試使用隔離環境，避免系統 Python 與 build/lib 原生模組遮蔽。Windows venv 轉接程序 PID 與執行端可能不同；pytest registry locking 曾偶發 PermissionError；關掉 plugin autoload 時顯式載入 snapshot fixtures。
- 共用 Python 的強制 pip 重裝可能改變其他依賴。先用來源環境或隔離安裝檔，保留已知模型與原生模組雜湊。支援平台的歷史輪檔不涵蓋此次 HEAD。
- ARM64 在本機模擬執行，使用任務專用 Docker volume documa-devloop-arm64-native-cache。3.10／3.11／3.12 均已安裝、核對原生模組且通過 smoke。
- Stage 1 本機七組候選屬於共同 sdist 的工作樹快照；後續正式發布須從放行的同 SHA 重新驗證。
- Linux 覆蓋 Documa、Office、PDF 三個 pytest 測試目錄。Office 使用原本的 native/office Python 搜尋路徑；把 Linux snapshot 放在 pytest 路徑最前方，以免讀入 Windows 原生模組。
- 目前遠端驗收使用本機 HTTP 和 Drive 假服務；未對實際第三方帳號作存取或發布。舊 Windows 原始碼環境沒有原生 binding 的略過項目，最終原生 overlay 使用與 Stage 1 候選雜湊相同的三個模組驗證。
- E 槽專用候選目錄是本機工作檔，Windows／x86 實裝沿用隔離環境的既有相依；ARM64 以既有固定 wheelhouse 斷網實裝。完整本機 matrix 不代表 GitHub 已取得乾淨 SHA 或已套用分支保護。
- 現有 wheel 以 CPython 次版本分開。PDF binding 尚未設定 abi3，Office／LingXi 的 Cargo 特性不足以令整個 wheel 跨次版本。若要精簡，需另外驗證三個原生模組與安裝矩陣。

### 證據索引

- docs/spec/reliability-p0-p2/technical-spec.md
- docs/spec/reliability-p0-p2/nontechnical-spec.md
- docs/spec/reliability-p0-p2/codex-development-plan.md
- docs/spec/codegraph-development-plan.md
- https://github.com/AllanYiin/Documa/actions/runs/45469397653
- docs/PDF_PRIORITY_INTEGRATION_20261012.md
- docs/RUST_OFFICE_0_2_SYNC_20261012.md
- docs/NATIVE_UPSTREAM_SYNC_20261012.md
- native/pdf/docs/specs/stage-12/human-acceptance-2026-10-12.md
- docs/documa/install-0.9.0.md
- build/reliability/stage-0/README.md
- build/reliability/stage-1/README.md
- build/reliability/stage-1/linux-py3.12-r3/coverage-policy.json
- build/reliability/stage-1/local-installed-wheel/smoke.json
- build/reliability/stage-1/minimum-runtime/wheel-smoke.json
- build/reliability/stage-1/linux-py3.12-r6/coverage-policy.json
- build/reliability/stage-1/local-installed-candidate-matrix.json
- build/reliability/stage-1/local-receipt-matrix-incomplete.log
- build/reliability/stage-1/offline-cp312/smoke.json
- build/reliability/stage-1/manylinux-aarch64/cp312-smoke.json
- build/reliability/stage-1/manylinux-aarch64/cp312-install-truncated-index.log
- build/reliability/stage-1/local-receipt-matrix-report.json
- build/reliability/stage-1/candidate-sbom-validation.json
- build/reliability/stage-2/README.md
- build/reliability/stage-2/citation-family-junit.xml
- build/reliability/stage-2/final-windows-public.log
- build/reliability/stage-2/final-windows-junit.xml
- build/reliability/stage-2/final-linux-replay-status.tsv
- build/reliability/stage-2/final-linux-documa-junit.xml
- build/reliability/stage-2/final-linux-office-junit.xml
- build/reliability/stage-2/final-linux-native-pdf-junit.xml
- build/reliability/stage-2/final-linux-token.json
- build/reliability/stage-3/README.md
- build/reliability/stage-3/final-linux-status.tsv
- build/reliability/stage-3/final-linux-junit.xml
- build/reliability/stage-3/final-Windows-junit.xml
- build/reliability/stage-3/final-Windows-receipt-stdio.json
- tests/test_evidence_receipts.py
- build/reliability/stage-4/final-linux-status.tsv
- build/reliability/stage-4/final-linux-junit.xml
- build/reliability/stage-4/final-Windows-junit.xml
- build/reliability/stage-4/final-linux-performance.json
- build/reliability/stage-4/final-Windows-filters-stdio.json
- tests/test_search_metadata_filters.py
- build/reliability/stage-5/final-linux-status.tsv
- build/reliability/stage-5/final-linux-junit.xml
- build/reliability/stage-5/final-Windows-native-junit.xml
- build/reliability/stage-5/final-Windows-native-adapters.json
- build/reliability/stage-5/windows-native-reused-binaries.json
- docs/documa/source-adapters.md
- docs/documa/remote-pdf.md
- tests/fixtures/codegraph/schema-v1.sql
- tests/test_code_graph_migrations.py
- tests/test_verify_evidence.py
- build/reliability/stage-6/final-linux-status.tsv
- build/reliability/stage-6/final-linux-junit.xml
- build/reliability/stage-6/final-Windows-junit.xml
- build/reliability/stage-6/final-Windows-verify-stdio.json
- benchmarks/collection_scale/run_collection_scale.py
- tests/test_collection_hybrid.py
- build/reliability/stage-7/final-linux-scale.json
- build/reliability/stage-7/final-linux-lexical.json
- build/reliability/stage-7/final-linux-junit.xml
- build/reliability/stage-7/final-linux-schema-replay.exit
- build/reliability/stage-7/final-Windows-junit.xml
- .github/scripts/quality_gate.py
- fixtures/quality/gate-policy.json
- build/reliability/stage-8/final-stable-quality.json
- build/reliability/stage-8/automatic-quality-observation.json
- build/reliability/stage-8/coverage-policy.json
- build/reliability/stage-8/verified-local-candidate.json
- build/reliability/stage-8/candidate-sboms/
- build/reliability/stage-8/required-gate-probes.json
- build/reliability/stage-8/qa-summary.md
- docs/documa/architecture-current.md
- docs/spec/reliability-p0-p2/implementation-evidence.md
- scripts/verify_current_documentation.py
- tests/test_current_documentation.py
- build/reliability/stage-9/final-docs-junit.xml
- build/reliability/stage-9/cite.json
- build/reliability/stage-8/candidate-Windows-directory.txt
- git commit 2c7ddab0d7f0cf195167410dceb2fbeff161d7d5
- https://github.com/AllanYiin/Documa/actions/runs/46559974425
- setup.py、native/README.md、MANIFEST.in、scripts/package_release.py

### VALIDATION

- Stage 1 本機矩陣 — PASS：local-receipt-matrix-report.json、local-installed-candidate-matrix.json；7 個 wheel、1 個 sdist、8 份 CycloneDX SBOM。
- Stage 1 CI 與覆蓋率本機驗證 — PASS：linux-py3.12-r7/coverage-policy.json；761 PASS，變更行 100%、核心分支 93.15%。stage 1 CI 同 SHA 遠端仍待驗。
- Stage 2 公開契約與行為 — PASS：Windows 與 Linux schema replay 及各平台的 16 個 direct／CLI／MCP stdio 案例。僅排除 Stage 0 誤收的兩個私有函式。
- Stage 2 定向與完整回歸 — PASS：Windows 168 PASS。Linux 654+97+17 PASS、7+5+2 SKIP、70 個 subtests PASS；搜尋 token 基準的 budget_correctness 為 1.0。Ruff 和 git diff --check 通過。
- Stage 3 引用回條與相容性 — PASS：Linux 784 PASS、14 SKIP、70 subtests；Windows 187 項定向回歸，最後錯誤預算增量另通過 18 項定向測試。兩平台公開契約增量、既有 16 行為及實際 MCP stdio 回條均通過。
- Stage 4 查詢條件、分頁與效能 — PASS：Windows 104 PASS；Linux 814 PASS、14 SKIP、70 subtests。完整公開投影、16 案例與 MCP 正反例通過。192 區塊固定 fixture 12 組交錯 p95 通過，本機最大增加 4.04 ms。
- Stage 5 適配器與遠端重用 — PASS：兩平台公開契約與 16 行為案例一致，45 選擇／19 解析與獨立擴充；Windows 原生 114 PASS。Linux 837 PASS、14 SKIP、70 subtests。HTTP 304／Drive 同版本以本機服務證明 0 payload bytes／0 parse。
- Stage 6 SQLite 遷移與批次重驗 — PASS：真實 schema-v1.sql fixture、SQLite integrity、備份 SHA、Windows 89 PASS、Linux 852 PASS／14 SKIP／71 subtests。實際 stdio 與公開契約增量、既有 16 行為通過。
- Stage 7 混合檢索、相容性與集合規模 — PASS：120 個 lexical 排序／分頁案例、Windows 86 PASS、Linux 858 PASS／14 SKIP／71 subtests。三規模各 150 次搜尋；1k／10k／100k 的 p95 為 1.407／4.776／35.451 ms。公開契約增量重播已通過。
- Stage 8 整合、品質及候選矩陣 — PASS：三個 Python 版本各 865 PASS、89.09% changed lines、90.83% core branches、29 個 stable 指標三次一致、6 個相依環境、7 個已安裝 wheel、1 個獨立重建 sdist、8 個 SBOM。
- Stage 9 文件、安裝與可追溯交付 — PASS：目前介面、wheel 和相對連結一致性；錯工具／wheel／壞連結負例；13 個文件與閘門測試；已安裝 CLI 範例與 doctor；README 和 reference audit 100/100。
- 正式遠端放行 — NOT_RUN：CI 46559974425 在 2c7ddab 通過。正式候選與分支規則證據仍待核對；GitHub 無 0.9 遠端 tag。
- 封裝檔案位置與推送紀錄 — PASS：實際列出 E 槽七組 wheel、sdist 與獨立重建 wheel。HEAD 和 origin/main 的本機追蹤 ref 均為 2c7ddab；推送當時另經 ls-remote 確認。
- Rust PDF／Office 發行原始碼 — PASS：GitHub Git Trees API 確認 main 2c7ddab 直接追蹤 native/pdf 與 native/office。候選 sdist 的 101 個 PDF Rust／Cargo 檔及 28 個 Office Rust／Cargo 檔經換行正規化後與該 SHA 一致。

# 📜 HISTORY

---

## [2026-08-31] 本機 Codex 安裝 0.8.0

- 使用既有 `documa-local` local marketplace，不新增／改寫市集。CLI 確認 `codex-documa@documa-local` 為 installed, enabled, 0.8.0，安裝位置 `C:\Users\allan\.codex\plugins\cache\documa-local\codex-documa\0.8.0`。
- 先確認 base dependencies 全符合，再以 `PIP_NO_DEPS=1`、`PIP_NO_INDEX=1` 呼叫既有 `documa.install --upgrade` 安裝已核對 SHA-256 的 wheel；原本 distribution 0.7.0/runtime 0.6.4 不一致已收斂為兩者 0.8.0。未偵測到需中斷的既有 MCP，未更動獨立 Lingxi 或其他 Python dependencies。
- 快取 byte-equivalent release ZIP、4 skills、doctor(no-benchmark) 8/8、實際快取設定的 MCP stdio 19 tools／idle 4.5 秒／process→summary/source refs 全部 PASS。安裝 smoke 證據：`build/release-0.8.0/codex-installed-smoke.json`。既有封裝產物不變，未發布 registry。

---

## [2026-08-31] Documa 0.8.0 自帶 rust-Lingxi 0.4.5

- Vendored 本機乾淨 commit `e3d2aa59c441709f5383d1c498187d74da82e6c0` 的 core/PyO3 binding；只改 workspace 範圍與 compiled version export。三個必要模型共 160,863,469 bytes，雜湊符合上游 ASSETS.md 核准清單；optional affect、corpus、training、CLI/WASM/FFI 不打包。
- setuptools-rust 增加私有 extension，wheel/sdist 自帶模型與授權；build-time fail-closed model hash gate。既有外部 0.2.1/0.3.0 source-checkout compatibility 保留，正式 wheel 優先使用精確 0.4.5，絕不覆寫獨立 Lingxi。
- 摘要 v2 對 exact selected spans 做 byte→code-point 轉換、source-text 驗證、巢狀去重與長文跨候選回映；保留 Documa API/IR，分數映射及 unranked score_available=false 明載於 README。
- 驗證：隔離 wheel 443 passed／5 skipped／29 subtests；Rust core 57/57；doctor 9/9；MCP 19 agent tools、閒置 4.5 秒後 process→summarize 與 source refs PASS；source/schema/plugin/hash gates PASS。`scripts/verify_release_artifacts.py` 與 `scripts/smoke_installed_release.py` 可重跑。
- 交付在 `dist/`：Windows CPython 3.10 x64 wheel、sdist、四宿主 plugins 與合併 bundle；舊 artifacts、既有 dirty changes 及全域安裝保留。Linux/macOS wheel、新版四宿主 live loading、registry publish 均未執行，不能宣稱跨平台 production release PASS。

---

## [2026-08-30] Hermes Agent Portable Plugin v1

- 新增 `plugins/hermes-documa`，依 Agent Plugins 1.0.0 固定位置提供 root `plugin.json`、明確 `type: stdio` 的 `mcp.json`、文件證據／code graph／maintenance／managed skill loader 四個 skills 與 `hermes-documa.zip`；插件與 MCP server 都使用短名稱 `documa`，降低 Hermes portable namespace 造成 MCP tool name 過長的風險。
- Hermes skills 採最小 Agent Skills frontmatter，不使用目前 v0.20.0 portable loader 尚未接受的巢狀 `metadata.hermes`；實際以本機 Hermes Agent v0.20.0 `load_agent_plugin` 讀取，得到 4 skills、1 個 `documa` MCP server、0 diagnostics。
- `validate_agent_plugins.py` 新增 portable closed-manifest／MCP schema／stdio／reserved env／skill description gates；deterministic packaging 納入 Hermes ZIP。同步 Claude Code、Codex、OpenClaw metadata、四份 install pins與 `documa.__version__` 至 0.7.0。
- 驗證：source-truth `PYTHONPATH=src python -m pytest tests -q` 為 425 passed／4 skipped；agent plugin validator、plugin ZIP `--check`、OpenClaw `node --check`、`git diff --check` 全部 PASS；未設定 `PYTHONPATH` 的全套只會因全域舊 0.6.4 runtime shadow workspace 而出現 1 個 version mismatch。

---

## [2026-08-29] Windows MCP 2.x stdio watchdog 相容修正

- 根因是 MCP SDK 2.1.1 claim stdio 時先複製真正 transport pipe，再把 fd 0 導向 NUL；舊 watchdog 每 2 秒重抓 `sys.stdin.fileno()` 並把任何 `PeekNamedPipe` 失敗視為 host 消失，因此遇到 `ERROR_INVALID_FUNCTION` 也會 `os._exit(0)`。Codex 工具呼叫立即失敗，Claude Code log 則顯示握手成功約 1.2 秒後 clean close。
- Windows watchdog 現在安裝時 `os.dup(stdin_fd)`，持續探測該原始 pipe 複本；probe 先確認 `FILE_TYPE_PIPE`，只把 `ERROR_BROKEN_PIPE(109)`／`ERROR_PIPE_NOT_CONNECTED(233)` 判定為斷線。新增 fd 0 diversion 回歸測試，所有 watchdog 子行程都以 repository `src/` 為 import truth。
- 驗證：focused 33/33、Ruff full、doctor 9/9、`git diff --check` PASS；source MCP 等待 4.5 秒後處理先前失敗的 127 頁永續報告（2,518 chunks）成功且連線仍存活；guarded installer 重建／安裝全域 0.7.0 wheel 後，無 `PYTHONPATH` 的 installed-runtime idle＋PDF smoke 亦 PASS。完整 `tests/` 為 425 passed／3 failed，三項皆是既有 0.7.0 升版同步缺口（runtime `__version__`、plugin manifests、packaging `<2` 斷言），不是 watchdog 回歸。

---

## [2026-08-28] GitHub Actions plugin ZIP 跨平台確定性修正

- GitHub Actions run 22–35 的共同阻斷點為 `scripts/package_plugins.py --check`：Windows `core.autocrlf=true` 產生的 tracked ZIP 含 CRLF，Ubuntu checkout 的相同 source 為 LF，byte-level freshness gate 因而把兩份 ZIP 都判為過期。
- `package_plugins.py` 現在對已知 UTF-8 text suffix 在寫入 ZIP 前統一 CRLF／CR 為 LF；PNG 等 binary payload 不變。ZIP entries 改用 `ZIP_STORED`，並依 POSIX relative path 排序、固定 `create_system=3`，排除不同 runner 的 zlib、Path ordering 與 creator metadata byte drift。新增 CRLF／LF checkout 產生 byte-identical ZIP、順序／metadata 固定且 binary 原樣保留的回歸測試，並重建 Claude Code／Codex ZIP。
- 驗證：schema check、agent plugin validation、plugin ZIP `--check`、`tests/` 423 passed／4 skipped、doctor 9/9、Ruff changed files PASS。

---

## [2026-08-22] Rust LingXi 零 LLM 抽取式摘要一級化

- 新增 `documa.summarization` 公開 API 與 LingXi 0.3.0+ capability contract；純文字與 DocumentIR subtree 都可摘要，輸出保留原文 offset、逐句排名診斷與證據 refs，無任何生成／改寫。
- `documa_summarize` 已接 Python tool registry、CLI、MCP、OpenAI schema 與 agent profile；回應固定明載 extractive／uses_llm／llm_tokens_used，只有本機 token counter 才附 context reduction 數據。
- 超過 `max_window_chars` 的文字先分窗抽取，再對原句候選做第二階段 TextRank；最終 offset 重新映回原始輸入。LingXi 0.2.1 關鍵詞仍可用，0.3.0 可同時提供關鍵詞與摘要。
- 真實 native smoke 以目前 Rust source、`--locked`、隔離 target 重建 0.3.0 wheel：Python API 與 CLI 均 PASS，逐句 source span 完全一致，fixture context 226→80 tokens；舊的同版 pre-summary wheel 因缺 method 被 capability gate 正確拒絕。驗證：`tests/` 422 passed／4 skipped、Ruff full PASS、doctor 8 passed／1 optional warning、fixture readiness 18/18、plugin validator／deterministic zip／`git diff --check` PASS。

## [2026-08-22] 全域 LingXi 0.3.0 啟用

- 以目前 `D:\PycharmProjects\rust_Lingxi` source 與 locked dependency graph 重建 `lingxi-0.3.0-cp39-abi3-win_amd64.whl`（SHA-256 `4b05aa81cb9cb2da4390f5332a3df1f4dc482b0e062efdff04fe1f5b4034065f`），先以 workspace target 隔離安裝與 smoke，再使用 `--force-reinstall --no-deps` 將全域 `D:\Python310` 由 0.2.1 替換為 0.3.0，未觸動其他 dependency。
- 真實 binding 驗證：distribution 0.3.0、`Segmenter.extract_summary` available、關鍵詞可用；Documa Python 與 CLI 皆回報 `lingxi/0.3.0`、`uses_llm=false`、`llm_tokens_used=0`，摘要句與 source offsets 完全一致。
- 驗證：`tests/test_summarization.py tests/test_keyword_provider.py` 12 passed；doctor 9 passed／0 warnings；fixture readiness 18/18。pytest 只有 workspace `.pytest_cache` ACL warning；pip 仍回報既存 `~ocuma` invalid-distribution warning，兩者都非 LingXi 安裝失敗。

---

## [2026-08-20] 移除固定 3,000-token skill bundle 預設

- `load_skill_bundle`／Python tool／MCP／CLI 的 `max_tokens` 預設改為 `None`；automatic mode 使用既有 8,000-token 安全上限，回應 budget 明載 `mode`、`requested_max_tokens` 與實際 `max_tokens`。呼叫者顯式傳入 256–8,000 的舊契約不變。
- Tool schema 改為 nullable integer、bootstrap skill 改為預設省略參數、README 與 skill-loader eval 同步；低信心 retry action 在 automatic mode 不再偷偷注入固定預算。
- 真實 `web-access-advanced`／`problem-decomposer`／`web-search-strategy` 省略預算後皆為 `status=ok`，實際 spent 3,115／4,089／4,424 tokens，且各回傳 3 個 supporting-resource reads。
- 驗證：automatic-budget focused regression、skill-loader focused、完整 pytest、Ruff、doctor、plugin deterministic package gate（最終數字見當次驗證結果）；Codex plugin zip 已同步重建。

---

## [2026-08-19] Supporting-resource action 與顯示語義修正

- `references_resource` edge 新增 `read_policy=required|on_demand`；required 判斷改為只看 resource 前方的局部 directive，避免「先讀使用者內容，再依 reference」把後者誤標為必讀，compiler 版本升至 `documa-skill-v1.2`。
- required supporting resources 不再直接吃掉主 bundle token budget，改由 `documa_read_skill_resource` action 表達；一般 resources 依 task block score／已選來源排序，每 skill 最多建議 3 個，explicit required 不受此上限裁掉。
- `SkillBundle.resource_summary` 與每個 `selected_skills[].resource_summary` 明確拆出 available、materialized、partial、full、recommended；完整 materialize 的資源不再重複建議，不可讀 script／asset 不會產生 read action。
- 驗證：skill-loader focused 13/13、完整 pytest 405 passed／4 skipped、Ruff full PASS、doctor 7/7、`git diff --check` PASS；真實三 skill 在 8,000-token 預算下由建議 0 改為各 3，並正確回報 available/materialized 狀態。

---

## [2026-08-19] Documa-owned shared context runtime

- 新增可丟棄 ContextIR 1.0 projection，DocumentIR、SkillIR 與 explicit code files 共用 block/hash/relation contract；Python 以 AST 產生 symbol／contains／calls，其他明確檔案保守退回 whole-file block。
- 新增 `context-build`／`context-search`／`context-read` 及對應 Python、MCP、function schemas。EXTRACTED graph 只作 bounded navigation；來源 digest stale 時 lexical-only，證據讀取重驗正文 hash，soft edges 與 token hard cap 都採 opt-in/fail-closed。
- HarnessFold 新增 Documa CLI backend 與 MCP 啟動設定，document／code／skill 閱讀權責回到 Documa；舊 HarnessFold SQLite backend 暫留 migration fallback。
- 驗證：ContextIR 11 tests、既有 interfaces/schema/watchdog 28 tests、Ruff PASS；HarnessFold 94/94 tests，真實跨 repo build→search→read smoke PASS。

---

## [2026-08-17] Dynamic Skill Loader v1

- 新增 `documa.skills`，涵蓋 safe parser、Skill IR、generation registry、全域 skill/block index、TF/DF/new-word/SimHash metadata、local feature-hash HNSW、兩層 ranking、dependency graph closure、token-bounded renderer 與 resource pagination。
- 採混合策略：所有 configured roots 在 sync 時預編譯 metadata；runtime 只 materialize 最多 3 個入選 skills 的必要原文 blocks。可選 enrichment provider 依 provider/version/source digest 快取，不能建立權威 instructions/edges。
- 新增 Python、CLI 與 MCP contracts；Codex plugin 加入 `documa-skill-loader` bootstrap，Claude Code/OpenClaw 行為不變。驗證：Ruff PASS、`tests/` 392 passed/4 skipped、1,000-skill warm-load p95 ≤250ms gate PASS、plugin/skill validator 與 deterministic zip check PASS。

---

## [2026-08-18] `.agents/skills` 全面預編譯

- 新增 `SkillRoot.allow_native_scan_overlap`、CLI `--allow-native-scan-overlap` 與 MCP schema 欄位；預設拒絕 native roots 的安全邊界不變，只有使用者明確授權的 root 可重疊。
- 設定 `agents-local` → `C:\Users\allan\.agents\skills`（priority 100、trusted/enabled），43/43 skills 編譯成功、0 quarantined；index v3 含 25,332 blocks、50,858 edges、983 resources、6,816 terms 與 43 個 HNSW skill nodes。
- Compiler generation 納入 compiler version；reference resources 的 scope/guardrail 不再自動成為全域 mandatory，只有 `SKILL.md` 本體與 explicit required-resource closure 強制保留。`spec-organizer` minimum bundle 由 9,622 降至 6,446 tokens，7,000-token materialization PASS。

---

## [2026-07-24] 大型文件 `documa_process` 300 秒逾時修正

- 同一份 423 頁、38.7 MB PDF 在 v0.4 前可完成，但 v0.4 將 `documa.search.idx` 納入 `documa_process(out=...)` 同步路徑後出現 MCP host 300 秒 deadline。
- 產物時間分界：PDF parse/previews 約 116s，IR + pipeline 約再 93s，sidecar 約再 168s；MCP timeout 是 client deadline，server 最終仍完成有效產物。
- 根因：sidecar 對每個 document block 呼叫 `document_block_text()`；該函式每次重建全文件 `source block id → text` map，section sketch/subtree cost 又重複讀同一批 block，形成大型文件 O(N²) 熱點。
- 修正：sidecar 一次建立 source-text map 與 document-block text cache；descendant queue 改 `deque.popleft()`。不改 IR、tool schema、sidecar schema 或輸出內容。
- 真實 IR 實測：sidecar 168s → 3.687s；舊新 SQLite 的 metadata/blocks/term_stats/block_terms/routes 雙向 EXCEPT 全為 0。針對性 28 passed；全套 `pytest -p no:cacheprovider` 348 passed。

---

## [2026-07-24] v0.6.1 batteries-included packaging（待發布）

- v0.6.0 未發布；納入大型文件 sidecar 效能修正後直接推進為 v0.6.1。
- runtime、三個 plugin metadata、四份 install pin 與兩個 tracked zip 已同步；本機 editable metadata 亦刷新為 0.6.1。
- 預設 dependencies 納入 PDF/DOCX/PPTX/HTML/MSG/IPYNB adapters、MCP 1.x 與 tiktoken；`all` extra 只新增 RapidOCR。
- 版本推進至 0.6.1；Claude Code、Codex、OpenClaw manifest/package 同步，plugin README pin `documa==0.6.1`。
- validator 與 packaging contract test 會阻擋 runtime/plugin version drift；plugin zip 已重建；全套 `pytest` 348 passed。
- 尚未 commit、tag、push 或發布。

---

## [2026-07-23] Token economy 研究 + 全面改造 + v0.5.0 release

### 本次做了什麼（增量）
從「documa 還有哪些省 token 空間」的研究出發（兩個 Explore agent 審計 MCP 回應面與搜尋/索引層 + basel3 實測），把結論全部實作並發佈 v0.5.0：

- 實測基準揭露：`block_tree max_depth=2` 9,756t，其中 id 欄位 2,427t（每個 id 帶 32 字元 doc GUID）、citation 四胞胎欄位約 5,100t，合佔 77%；`_tool_result` 把整份 payload 以 text+structuredContent 送兩次；plugin 預設 admin profile（26 工具 4,743t）。
- 改造後 basel3：tree 2,813t（-71%）、list_blocks 1,092t（-69%）、search 5 hits 1,181t（-12%），wire 再砍半。
- collection 搜尋補上與單文件一致的 content-hash 去重與 doc-region 降權；heading path 三處 builder（tools/sidecar/sqlite）統一去除文件根節點 title（原本每條 path 開頭都是完整檔案路徑）。
- sidecar 的 section sketch（ingest 時已算好但從未給 LLM 看過）首次接上：`documa_block_tree include_sketches=true`。
- 三份 plugin skill 改寫對齊新預設；`pytest` 342 全過；三個 commit 推上 main；版本推進 0.5.0、zip 重建。

### 本次重大技術決策
- **短 id 用「envelope 宣告前綴 + 條件式發布」而非改 IR 的 id 格式**
  - 內容：回應層 strip `db_{document.id}_` 前綴，`_canonical_block_id` 讓輸入端接受長短兩型；IR 不動。
  - 理由：IR id 是 semver 契約與 citation 穩定 key，動不得；回應層轉換零遷移成本。合成 id（無前綴）的 IR 連 `block_id_prefix` 都不宣告，避免對小文件反而變胖（benchmark 抓到過 +8t/回應的淨損）。
  - 影響：`recommended_next` actions、neighbors、xref、citation 家族全部同步短 id；`_prune_next_actions` 的比對集合需同時收長短型。
- **診斷欄位三級制**：nav＝路由必需欄位；evidence＝+citation/selection；debug＝`retrieval`/`snippet_policy`/`query`/`terms`/`timing` 類 baggage。原本 evidence 帶著整包診斷（含 `route_index_path` 檔案系統路徑）。
- **auto response budget 的「未觸發即隱形」**：預設 2,000t 上限只在真的裁掉東西時才輸出 `budget` 塊，否則 pop 掉——保護傘常開但不收保護費。
- **MCP 單份傳輸用自訂裝飾器**（`_documa_tool`：`functools.wraps` + 覆寫 `__signature__`/`__annotations__` 為 `-> str`），23 個 wrapper 一處收斂，不逐一改 return。
- **`doc_regions` 放 `documa.core` 而非 interfaces**：sqlite_index（collections）需要它，而 interfaces 已 import collections——放 interfaces 會循環匯入。`search_ranking` re-export 保持舊 import 路徑可用。

### 本次失敗經驗與填坑
- **FastMCP 非結構化輸出反而 pretty-print**
  - 現象：以為 `structured_output=False` 就省一半，實際 dict 回傳走 `_convert_to_content` → `pydantic_core.to_json(result, indent=2)`，比 compact 更肥。
  - 最終解法：wrapper 自己 `json.dumps(..., separators=(",",":"))` 回傳 str；str 會被原樣放進 TextContent。
  - 根因：mcp SDK 1.28.1 的 unstructured 相容路徑沿用舊版 FastMCP 行為，序列化格式不受呼叫端控制。
- **TOC 降權整組失效**
  - 現象：抽共用 `infer_doc_region` 後 `test_search_blocks_demotes_toc_hits_below_body_evidence` 紅掉，TOC 排回第一。
  - 根因：原碼比對 `block.type == DocumentBlockType.TOC`（enum），我改成字串比對時寫 `"toc"`，但 enum value 是 `"table_of_content"`。
  - 教訓：enum→字串重構時先查 value，別憑 key 名猜。
- **auto budget 被測試的 char counter 誤觸**
  - 現象：`test_single_document_quoted_phrase_search` 紅掉，snippets 消失。
  - 根因：測試類 `setUp` 掛 `_CharCounter`（1 char = 1 token），debug payload 「token 數」瞬間超過 2,000，auto budget 把結果列裁到剩 1 列（恰好是無 snippet 的 keywords-hit 列）。舊測試其實是對空 list 做 `all()` 的空洞斷言，一直假綠。
  - 最終解法：新增 `max_response_tokens=0` 作為明確關閉語意（順手成為公開 API），測試傳 0；同時把空洞斷言補上 `assertTrue(snippets)`。
- **benchmark 指標微升的解讀陷阱**
  - 現象：改造後 `tokens_to_supported_answer` 反升 4%。
  - 根因：benchmark 把 skill+schema 固定成本算進每 query，agent profile 補 4 個工具 +572t；而合成 gold 的 id 本來就短、文件只有 3 塊，吃不到任何瘦身紅利。指標對「回應層邊際成本」完全不敏感。
  - 教訓：改回應層之前先確認 benchmark 的 gold 能反映目標變因，否則會被固定成本噪音誤導。

### 備註
`token-economy.json`（benchmark 產物）留在 repo 根目錄未追蹤。本次未動 pipeline/IR，snapshot 測試無需 regen。

---

## [2026-07-29] Rust PDF shadow adapter + draining transfer

- 新增 lazy optional `RustPdfAdapter`、registry explicit provider、穩定錯誤、Layout IR schema/座標驗證，以及 text/role/table/image/navigation/provenance mapping；預設 provider 不變。
- Rust `inferred_order` 成為 adapter block order，`reading_order_locked` 阻止下游再用幾何規則覆寫；四種 Rust order 仍保留 metadata。
- 正式 7 PDFs / 1,113 pages shadow：Rust complete adapter 20.095623 pages/s，PyMuPDF 6.608120 pages/s，Rust 3.041050x；character F1 0.960813，故 NO-GO。
- 新 wheel 提供 `extract_layout_stream()`；Documa 逐頁 consume。draining transfer 加 decorative aggregate policy 後，580/423 頁壓力檔 RSS 分別降 61.54%/18.48%，文字 SHA/block/span 不變；全域最大仍為 PyMuPDF 1.449143x，native page-production 尚待開發。
- Rust adapter/reading-order focused 17 passed；全套在顯式 snapshot plugins 下 353 passed；Ruff 通過。PyMuPDF OCR/page preview renderer 未移除。
---

## [2026-07-29] Rust Stage 6C2-C/D final integration gate

- Exact wheel SHA-256 `8bfde5151edae46e828aaa27d125073b1e4d94915241da5b7fc874586a6036e1`
  passed Rust adapter/reading-order focused 17/17 and full Documa 353/353.
- `documa doctor --project-root .` passed 8/8 with fixture benchmark readiness
  18/18. Full `ruff check --no-cache .` passed after ten behavior-neutral lint
  cleanups; no provider mapping or default selection changed.
- PyMuPDF remains default and remains the OCR/page-preview renderer. Rust native
  event delivery is not yet lazy, so default-provider cutover remains forbidden.

---

## [2026-07-29] Rust Stage 6C2-E native lazy producer

- `RustPdfAdapter` 已從 `draining_json_v1` complete-page queue 切至
  `native_events_v2`。Rust 逐頁解析並釋放 Layout page；Python metadata 在
  `DocumentFinalize` 後原地更新。
- repeated furniture 的 role/main-flow 不要求保留 raw pages；adapter 以
  `draining_stable_id_patches_v1` 逐頁套回既有 `BlockIR` / `PageIR`。
- lazy 期間才發生的 parser error 統一包裝為 `RUST_PDF_PARSE_FAILED`；舊 wheel
  無 stream/finalization API 時仍可 fallback。
- exact wheel focused 17/17、full 353/353、Ruff pass。輸出 text SHA、block/span
  counts 與 Stage 6C2-B 相同。
- 效能仍是 NO-GO：完整 shadow Rust 20.071995 pages/s、比 PyMuPDF Documa 快
  3.682255x，但 RSS 946,515,968 bytes（1.553468x）。逐頁 finalization drain 將
  AI Index probe 降至 900,263,936 bytes，仍未達 1.2x；PyMuPDF 保持 default 與 renderer。
---

## [2026-07-29] Rust Stage 6D compact metadata + memory gate

- 預設映射改為 `compact_trace_v1`：共享 schema 保留 source ordinal、MCID、text origin、rule ID，page object 與 coordinate space 改由 page/document 繼承；verbose 舊形狀可明確 opt-in。
- citation 仍使用真實 block id、page/BBox 與 stable source refs；7/7 文件 text SHA、block/span/semantic counts 與 Stage 6C2-E 相同。
- 正式 1 warm-up + 3 measured shadow：Rust 34.704637 pages/s、PyMuPDF 5.976338，快 5.807007x；Rust RSS 646,643,712 bytes、PyMuPDF 612,139,008，ratio 1.056367x，memory gate PASS。
- AI Index lifecycle profile：parse peak 356,667,392、canonical serialization peak 564,396,032；canonical IR -37.53%，encoded metadata -67.38%。
- focused 18/18、full 354/354、Ruff、doctor 8/8 全過。字元 F1 0.960813、tagged order 0.940546、private table/image gold 未過／缺席，PyMuPDF 繼續是 default 與 renderer。

---

## [2026-07-30] 零模型呼叫的 HNSW section routing

- 新增純標準庫 `documa.search.hnsw`：deterministic 192 維 local feature hash、cosine distance、stable geometric levels、bounded-degree multi-layer graph、`ef_construction=32`／`ef_search=32`。
- sidecar schema 升 v2，新增 `route_ann_nodes`／`route_ann_edges` 與 ANN metadata；atomic rebuild 同時涵蓋 update/delete/state，IR 仍是 citation truth。
- 查詢先跑原有 lexical route；coverage < 1 才走 HNSW，exact/ANN seeds 融合後只縮小 leaf scope，最終排名仍是 BM25-lite + coverage/proximity/intent + dedupe/MMR/token budget。
- 明確排除 NodeRAG 的 query embedding API、LLM entity decomposition、全圖 PPR；debug profile 新增 `route_sources`，一般 nav/evidence 回應不增肥。
- 驗證：focused HNSW/sidecar 9/9、完整 pytest 356/356、Ruff pass、doctor 8/8、fixture readiness 18/18；96-section 測試驗證 HNSW 有執行且未解包全部 vectors。

---

## [2026-07-30] Rust PDF／LingXi 預設替換前能力損失與回滾紀錄

### 已知能力損失

- Rust PDF 只替換 parser extraction；page preview、OCR、掃描件與需要 renderer 的路徑仍依賴 PyMuPDF。
- Rust parser 不支援 encryption、damaged-xref repair、完整 stream/image codec 與渲染；遇到 unsupported/recoverable error 必須能明確切回 PyMuPDF，不能靜默產生殘缺 IR。
- Rust raw text character/bigram F1 已達 0.998954/0.996075，但 human reading-order 雙人 gold、table TEDS-S 與 image gold 尚未完成；這些 gate 在完成前保持 BLOCKED。
- LingXi `extract_keywords()` 只提供 TextRank 詞與權重；直接替換會失去 n-gram 邊界熵新詞、完整 term frequency、child support 與既有 bottom-up metadata 契約。
- LingXi 冷載入實測約 42 ms、常駐 RSS 約增加 21 MB；目前模型 wheel/資產不可公開再散布，base install 不可硬依賴。
- 37-block probe 的 LingXi 與 n-gram mean Jaccard@12 僅 0.2164，代表排序語意會大幅改變；5-query synthetic retrieval 無回歸不足以證明真實正確率。
- 2026-07-30 Rust 預設啟用後，發現 page-block id 可能與 document-block 的短 alias 碰撞；`source_window()` 會錯把 page block 解成 document block，造成中心 id 契約回歸（focused integration 79 passed / 1 failed）。必須先讓 exact page id 優先於衍生 alias，再解除此項。
- 2026-07-30 驗證 sidecar rebuild 時發現：靜態 feature version 雖已升版，但同一 IR 在 `lingxi`／`ngram` 間切換時，舊 `source_digest()` 不含 provider 與 keyword metadata，可能誤用舊 sidecar。必須把實際 provider 與索引輸入納入 digest／tokenizer metadata。
- 2026-07-30 安裝 exact Rust wheel 並啟用新預設後，full suite 為 350 passed / 10 failed：3 個 legacy snapshot、OCR image metadata、三欄閱讀順序、table quality、merged-cell table，以及 3 個 collection/search 行為。這批是替換後的實際契約差異；legacy snapshot 應鎖回舊 provider，OCR 必須路由 renderer，Rust table/order 未過時須可觀測回退，其餘 search 差異須先定位後才能解除。

### 實作要求與回滾

- 公開工具、CLI、MCP 都要接受 `pdf_provider`，預設切至 Rust；`pymupdf` 必須保持可明確選擇。
- Rust 缺 binding 或遇到不支援能力時，回退必須被回應的 parser/warnings/provenance 看見；不得偽裝成 Rust 成功。
- `keyword_provider` 要有 `lingxi`／`ngram`，預設 LingXi；缺模型時允許可觀測回退，並保留 n-gram 新詞能力直到 LingXi 等價方案通過 gold。
- sidecar tokenizer/feature version 必須包含 provider；舊 sidecar 視為 disposable 並重建。
- 最終驗收至少包含 focused/full tests、doctor、fixture readiness、前後 keyword latency/RSS、retrieval Evidence Recall/Citation Precision，以及 Rust PDF 現有 quality/memory gate；任何 human/table/image BLOCKED 仍須明載，不得被局部測試覆蓋。

---

## [2026-07-30] Rust PDF／LingXi 預設替換完成與驗證

- `parse/process/view/ingest` 的 Python tool、CLI、MCP 與 schema 已公開 `pdf_provider`；PDF 預設 `auto` 先用 Rust，recoverable error 可觀測回退 PyMuPDF，嚴格 `rust`／回滾 `pymupdf` 保留。exact wheel `5ac374d0…d61` 已安裝至 Documa 現用 `D:\Python310`。
- `keyword_provider` 預設 `lingxi`；LingXi 只排序文字 leaf，祖先維持 n-gram child-support 聚合，邊界熵 `new_word_terms`／`term_freq` 契約不刪。缺模型時回退原因寫入 block/stage metadata。
- OCR `auto` 明確路由 PyMuPDF renderer，metadata 記錄 `OCR_REQUIRES_PYMUPDF_RENDERER`；Rust parser 不偽裝具備 renderer。
- 修正兩個替換後才暴露的契約問題：exact page-block id 現在優先於 document-block 短 alias；sidecar digest/tokenizer metadata 納入 requested/actual keyword provider 與實際索引詞，provider 切換會重建。
- 12 fixtures / 21 pages / 124 document blocks：n-gram stage 暖機 median 11.0256 ms；LingXi+補償 median 13.9652 ms（1.2666x），cold sample 55.2654 ms。keyword mean Jaccard@12 0.771917，38/124 blocks 改變。
- 5-query synthetic retrieval：兩者 Evidence Recall@300/600/1200 都是 1.0、Citation Precision 0.55、Citation Recall 1.0、paraphrase top-k Jaccard 0.8；只能證明此小集合無回歸，不能取代真人 gold。
- Rust formal shadow 沿用 exact wheel 結果：34.704637 pages/s vs PyMuPDF 5.976338（5.807007x），RSS ratio 1.056367x；raw character/bigram F1 0.998954/0.996075。此次 quality mode 則 Rust 9/18 failed；PyMuPDF legacy baseline 2/18 failed（footnote/image relation），所以 Rust reading-order/table/image gate 仍 BLOCKED。
- 驗證：full pytest 360 passed；`ruff check --no-cache .` passed；doctor 8/8；fixture readiness 18/18；`git diff --check` passed。default smoke 為 `rust_pdf`，OCR smoke 為 `pymupdf` fallback。
---

## [2026-08-01] 0.2.0 binding 契約與 LingXi 階層去重驗證

- 作用中 Python 的 `lingxi` distribution 由 0.1.0 換成 `D:\PycharmProjects\rust_Lingxi\target\wheels\lingxi-0.2.0-cp39-abi3-win_amd64.whl`；`rust_pdf.version_info()` 為 `('0.2.0', 'stage-11')`。
- `_load_lingxi_segmenter()` 與 `_load_rust_pdf()` 新增 exact 0.2.0 contract；版本缺失／不符會進入既有可觀測 fallback，不會把錯版 native binding 當成成功。
- 曾嘗試把 LingXi leaf scores 向所有祖先發布；full suite 出現 5 個階層重複命中回歸（collection incremental、document cache、budget、group hint），因此收斂為 leaf-only LingXi，祖先維持 n-gram/support 聚合。這是搜尋去重契約，不是效能取巧。
- 驗證：focused 12/12、full pytest 362/362、Ruff pass、`git diff --check` pass、doctor 8/8、fixture readiness 18/18；真實 smoke 可抽出中文 TextRank keywords。
---

## [2026-08-01] v0.6.2 Python／plugins packaging

- runtime `pyproject.toml`／`documa.__version__`、Claude Code／Codex／OpenClaw manifests、OpenClaw package 與四份 plugin install pin 全部同步至 `0.6.2`。
- Python artifact：`dist/documa-0.6.2-py3-none-any.whl`（SHA-256 `9dc7981eeeaf00e06b9af7ad2c3b3902cf28d7a1edff270aa4ad72a8f3186324`）與 `dist/documa-0.6.2.tar.gz`（`3699e4d7a9e74837d99d7149821c4bc5e453e0330fb56663425378ab1be24e1a`）。
- Plugin artifact：`plugins/claude-code-documa.zip`（SHA-256 `8f3f14fac3046d704fcdfb2e2ec75c74f35e76c468b6bf6680cbaec07e8b4415`）與 `plugins/codex-documa.zip`（`b910585ce6292c750ba9008dd2361f5c9a76997eaed455a9ae1a52a8e1860eed`）；OpenClaw 依現有慣例同步 package/plugin directory，不另造 zip。
- 驗證：Twine 2/2 passed、plugin deterministic check passed、agent plugin validator passed、wheel/sdist native modules 與 zip manifest content check passed、full pytest 368/368、Ruff pass、doctor 8/8、fixture readiness 18/18、`git diff --check` pass。
- 尚未 commit、tag、push、發布 PyPI 或發布 plugin registry。

---

## [2026-08-01] Windows MCP guarded install

- 新增 `documa.interfaces.mcp_lifecycle`：每個 MCP server 以 file lock 登錄 PID，並監看安裝 shutdown token；登錄與 watcher 啟動受同一 install lock 保護，避免安裝／server 重啟 race。
- 新增 `python -m documa.install`：持有 install lock，先通知登錄中的 server 退出，2 秒未退出則依仍被鎖定的 registration PID 強制終止；Windows 額外用 exact image name 偵測／終止尚未支援登錄的 `documa-mcp.exe`。仍有行程時不啟動 pip。
- Codex／Claude plugin MCP command 改為 `python -m documa.interfaces.mcp_server`；相容 console script 保留，但 plugin 長駐行程不再鎖住 pip 管理的 exe。
- 驗證：guarded install／stdio／packaging focused 12/12，full pytest 368/368，Ruff pass，plugin validator pass，plugin deterministic package check pass，Twine wheel/sdist 2/2 pass；wheel 內含 `documa/install.py` 與 `mcp_lifecycle.py`。
- 最終 artifacts：wheel SHA-256 `9dc7981eeeaf00e06b9af7ad2c3b3902cf28d7a1edff270aa4ad72a8f3186324`；sdist `3699e4d7a9e74837d99d7149821c4bc5e453e0330fb56663425378ab1be24e1a`；Claude plugin `8f3f14fac3046d704fcdfb2e2ec75c74f35e76c468b6bf6680cbaec07e8b4415`；Codex plugin `b910585ce6292c750ba9008dd2361f5c9a76997eaed455a9ae1a52a8e1860eed`。

---

## [2026-08-02] 搜尋 precision gate 與 core-first evidence read

- Harness／grep 對照顯示區塊檢索約省 77% 文件工具 token，但首輪廣查詢會被通用詞、footnote／reference 雜訊拉偏，且 `needs_next` 造成鄰接內容過早讀取。
- 單文件搜尋現在分開計算 `query` literals 與 OR 型 `any_of` 同義詞：3+ query literals 的首筆只命中 1 個時不發 `recommended_next`，改回低精度提示；2+ literals 的低覆蓋非正文首筆同樣先收斂。既有 query/any_of schema 與 ranking 介面不變。
- leaf 的 recommended action 一律先 `documa_read_block`；`needs_next` 只保留為讀後補鄰接信號。新增 footnote region 降權與中／英／簡體 references heading 辨識，footnote 在 evidence profile 標 `is_reference=true`。
- Codex／Claude Code／OpenClaw skills 同步為：直接呼叫已註冊工具、query 使用 2–4 個高鑑別 lexical literals、any_of 不重複、起始 `limit=6`／每 block 1 snippet、多主題分流、正文與多詞命中 precision gate、通常只讀 1–3 個候選。Codex eval 新增 multi-theme precision case。
- 驗證：focused 49/49；full pytest 371/371；Ruff full pass；doctor 8/8、fixture readiness 18/18；agent plugin validator pass；deterministic plugin zip check pass；OpenClaw `node --check` pass；`git diff --check` pass。
- 重建後 plugin zip：Claude `86f50dd1a4da28f9bda7f5db34ba5dea30791953de518318a14d537ce4e00425`；Codex `cbbc5408ac1bf104c11fcc9739a8afb0a31434446e9013f0fe2b26280b8aaeac`。2026-08-01 的 wheel/sdist hashes 對應本次 runtime 變更前內容；正式發布 v0.6.2 前必須重建 Python artifacts 並更新 hashes。

---

## [2026-08-02] LingXi 0.2.1 exact binding 升級

- Documa 的 `REQUIRED_LINGXI_VERSION`、README 安裝路徑與 v0.6.2 changelog 由 0.2.0 更新為 0.2.1；作用中 `D:\Python310` 已透過 guarded installer 由 0.2.0 換成 `lingxi-0.2.1-cp39-abi3-win_amd64.whl`，SHA-256 `3ee066708c826861553869adae0b0504edf92506c89ad4d3af9f3d65f6e41fa0`。
- LingXi 版本寫入實際／requested provider metadata，並納入 `source_digest()` 與 tokenizer signature；sidecar `FEATURE_VERSION` 升為 provider-version-aware v4。只有 LingXi 路徑新增版本欄位，明確 n-gram 路徑維持既有 IR 形狀，避免向前相容 snapshot 回歸。
- 真實 binding smoke：distribution 0.2.1，可載入 bundled assets、執行 TextRank 與 CKIP tag tokenize（`金管會/Nc`、`前/Nes`、`主委/Na`）。
- 驗證：keyword／snapshot focused 10/10；LingXi＋搜尋 focused 50/50；full pytest 372/372；Ruff full pass；`git diff --check` pass；doctor 8/8；fixture readiness 18/18。
- 現有 v0.6.2 wheel/sdist 早於本次 runtime 變更，正式發布前仍須重建。pip 另警告殘留 `D:\Python310\Lib\site-packages\~ocuma-0.6.2.dist-info` 無效 distribution；本次未刪除該非 LingXi 目標。

---


---

## [2026-08-02] Rust Office parser v1 vertical slice 與 Documa provider

- 新建 `rust_office_parser` workspace：office-core/ooxml/word/sheet/slide/py/cli；公開 `office-layout-v1` event stream，ABI3 py39 wheel `rust-office-parser 0.1.0`。
- 真實 deterministic fixtures 覆蓋 DOCX、BIFF8 XLS、XLSX、PPTX；四者皆經 Documa strict Rust provider 完成 process/search/read/cite。DOCX/XLS/XLSX citations 為 structural worksheet/document label；PPTX shape bbox 為 points visual citation，notes 無 bbox 時維持 logical。
- Provider 已接到 registry、Python tools、CLI、MCP 與 JSON schema。`auto` Rust-first，但只有 `RUST_OFFICE_NOT_INSTALLED`、binding contract mismatch 或 capability unavailable 能讓 DOCX/PPTX fallback；legacy DOC/PPT 與 macro-enabled formats 有穩定錯誤。
- search sidecar `source_digest` 納入 parser、adapter contract、Office binding version 與 requested/actual provider，切換時會失效重建。
- 驗證：Rust fmt/Clippy -D warnings/workspace tests PASS；ABI3 wheel build + Python tests 6/6；Documa Office focused 8/8、Office+PDF focused 14/14、interfaces/citation/registry regression 51/51；Ruff changed files PASS。四 fuzz targets可編譯。
- release gate 仍未完成：fixture manifest 明載 4/24 partial，尚無跨平台 CI 實際 run、24 件 corpus、parity F1 與正式 latency/RSS 報告。

## [2026-08-02] v0.6.3 重建與 package gate

- runtime `pyproject.toml`／`documa.__version__`、Claude Code／Codex／OpenClaw manifests 與四份 plugin install pin 同步推進到 `0.6.3`；CHANGELOG 日期更新為 2026-08-02。
- Python artifacts：`dist/documa-0.6.3-py3-none-any.whl`（SHA-256 `bb1309725f6138d7aadd34b95965a91e91c240a7292e2ed67229c8436a594f80`）與 `dist/documa-0.6.3.tar.gz`（`deacd82fa98ed095ce321106572d0e5317966d2bed80e8f7af74125ad82cd8b3`）。isolated build 因安裝 build backend 逾時，確認本機 `setuptools 80.9.0` 滿足 `>=77.0.3` 後以 `python -m build --no-isolation` 成功重建。
- Plugin artifacts：Claude `plugins/claude-code-documa.zip`（SHA-256 `6411ee61779771a8cb581c359a12bea8c6259dd3bd133fdd0d4d219513f571f8`）；Codex `plugins/codex-documa.zip`（`b9e0041573c0e897360b109a897db3d88b745b964dee16cc5beb93d52c4f8fdd`）。兩者 deterministic `--check` 通過；OpenClaw 依既有慣例同步 source directory，不另造 zip。
- 修正 Codex skill readiness／migration governance 中已失效的 `skill-creator-advanced` gate 路徑，改用 `skillops-studio` 現行 `revise`／`package` stages；stage gate PASS、package release gate PASS（11 eval cases，security PASS；live benchmark SKIPPED，未宣稱 live benchmark）。
- 驗證：focused packaging/lifecycle 12/12；full pytest 372/372；Ruff full pass；`git diff --check` pass；Twine wheel/sdist 2/2 PASS；agent plugin validator PASS；doctor 8/8；fixture readiness 18/18；作用中 wheel smoke 為 Documa module/distribution 0.6.3、LingXi 0.2.1。
- 全域 `D:\Python310` 的 `pip check` 為 FAIL：環境原有多個跨專案缺件／版本衝突，且本次 `--force-reinstall` 重新解析依賴後升級了 Pillow、pydantic、mcp、tiktoken 等套件；Documa gates 仍 PASS，但此環境不可宣稱 dependency-clean。另有既存 `~ocuma-0.6.2.dist-info` 警告未刪除。
- `dist/` 受 `.gitignore` 管理，只保存本機 release artifacts；Git commit 納入 runtime、測試、governance、plugin source 與兩個 tracked plugin zip，不納入 `.documa/` store 或歷史上刻意未追蹤的 `token-economy.json`。

---

## [2026-08-03] Rust Office parser v1 release evidence

- deterministic synthetic corpus 由 4 件補齊為 24 件（DOCX/XLS/XLSX/PPTX 各 6）；manifest 記錄 SHA-256、coverage、provenance、license、expected needle/error，連續重建 hash 穩定。
- 修正契約錯誤碼為 `ENCRYPTED_OFFICE_NOT_SUPPORTED`／`ZIP_PATH_TRAVERSAL`；DOCX `w:gridSpan` 水平合併儲存格依共同能力展開，並受 `max_cells` 限制。
- Windows parity/performance report PASS：6 件 DOCX/PPTX 共同能力 fixture character F1 全為 1.0；DOCX/PPTX median time ratio 分別 0.1026/0.0943，peak RSS ratio 0.5839/0.5874。
- 驗證：Rust fmt/Clippy -D warnings/workspace tests PASS；ABI3 wheel build PASS；binding corpus 52/52；Documa full pytest 381/381；Ruff PASS；四 fuzz targets 各實跑 5 秒無 crash；doctor 8/8；fixture readiness 18/18；agent plugin validator PASS；Codex documa-evidence package gate PASS（live benchmark SKIPPED，未宣稱）。
- 尚餘外部 gate：本機只驗證 Windows；GitHub Windows/Linux/macOS CI 尚未有實際 run，因此跨平台正式 release 狀態維持 pending。

---

## [2026-08-03] Rust PDF／Office 內部子模組整合

- 將兩個 parser source vendored 至 `native/pdf` 與 `native/office`；保留獨立 Cargo workspace，Documa 根目錄透過 `setuptools-rust` 同時建置兩個 Python extension。
- 新增共用 native binding 抽象，統一模組載入、`version_info()` identity、required calls、capabilities 與 JSON error envelope 驗證；PDF／Office adapter 不再各自重複處理 binding 契約。
- PDF workspace 僅將 `pdf-core` 與 Python binding 列為 build members；CLI／WASM source 只保留給既有 contract audit，未納入 Documa wheel 編譯。
- 驗證：Rust fmt、workspace check/test、Clippy `-D warnings` 均 PASS；Python full suite 447/447；Windows CPython 3.10 platform wheel 內含兩個 native extension，PDF 與 DOCX/XLS/XLSX/PPTX 真實 smoke PASS。
- 尚餘外部 gate：Linux/macOS platform wheel 與其他 Python ABI 需 CI 實跑；既有 0.6.3 pure-Python release artifacts／hashes 已被新的 platform wheel 模型取代，發布前必須重建。

---

## [2026-08-04] v0.6.4 native distribution artifacts

- runtime `pyproject.toml`／`documa.__version__`、Claude Code／Codex／OpenClaw manifests 與四份 plugin install pin 同步推進至 `0.6.4`；CHANGELOG 新增 0.6.4 節點。
- Python artifacts：`dist/documa-0.6.4-cp310-cp310-win_amd64.whl`（SHA-256 `2474ea6a4131ccb8281c56e62f198d23c0df0220bd54aefe6bfa499be3266a51`）；`dist/documa-0.6.4.tar.gz`（`fd194df5775e1b20c1b96990d9635481c6dd9c3332ba79da7fdbf2c91ffad6ad`）。
- Plugin artifacts：Claude `plugins/claude-code-documa.zip`（SHA-256 `e1eb8305124459c085bd233df2db34cee0fdfe6ba96f3b2ab474656b1119e31a`）；Codex `plugins/codex-documa.zip`（`730a67c824bd84b429db48153adb5d2b42583137ca0c0f0d8d7ed2374f66d82d`）；OpenClaw 依既有慣例同步 source directory。
- 驗證：wheel/sdist build PASS，且 wheel 從 sdist 再編譯 PASS；wheel 內含兩個 CPython 3.10 Windows `.pyd`；隔離 wheel full pytest 447/447；Twine 2/2、Ruff、doctor 8/8、fixture readiness 18/18、agent plugin validator、deterministic zip check、Codex skill package gate 全 PASS。package gate 的 live benchmark 維持 SKIPPED，未宣稱 live benchmark。
- 尚餘外部 gate：Linux/macOS 與其他 Python ABI wheel 未實跑；0.6.4 尚未 tag、發布或安裝到全域 Python。

---

## [2026-08-21] Repository Intelligence Graph v1

- 新增 `documa.codegraph`：versioned SQLite derived index、stable IDs、Python AST/symbol resolver、typed structural/import/call edges、EXACT／RESOLVED／POSSIBLE／UNRESOLVED receipt、Tarjan SCC 與 coupling metrics；source files 維持唯一權威，DB 不保存完整原文。
- sync 使用 file hash 做 add/update/delete/no-op 與 generation 原子切換；失敗檔案標 unavailable 並撤除舊 hard edges。保留 active／previous generation 供 diff 與 evidence-bound impact。
- 新增 Python API、`code-graph-sync/query/read` CLI、admin/advanced MCP 工具，以及 agent profile 單一 `documa_code_context`；query/read 提供 proof path、source span/hash、uncertainty、候選 tests 與 byte/token-bounded evidence。
- 新增 `CodeLanguageAdapter` 與 decoded SCIP import adapter；Python analyzer 為 authoritative，Tree-sitter／protobuf 僅列入 `documa[code]` optional extra。選配 summary enrichment 存獨立 derived table，不得改 graph facts。
- Codex／Claude plugin 新增 `documa-codegraph` skill 並重建 deterministic zip；既有 ContextIR 1.0 與 `context_from_code()` 未更動。
- 驗證：`tests/` 416 passed／4 skipped；Python resolver gold 的 hard-edge precision／recall 均為 100%；Ruff full PASS；plugin validator、兩份 skill validator、deterministic zip check 與 `git diff --check` PASS。合成 1,000,001 行 corpus：cold 11.04s、no-op 0.172s、單檔增量 0.353s、bounded query 18ms、peak RSS 56.5MB，皆通過既定 gate。全套曾遇一次既有 registry Windows concurrent replace 暫態失敗，該案例單獨重跑與其後全套皆 PASS。
- Source-tree 根目錄直接收集 `native/` 測試仍需已編譯的 `rust_pdf._native`／`rust_office._core`；本次完整產品測試限定 `tests/`，未把缺少 native build 視為 graph 回歸。wheel/sdist smoke 亦未宣稱通過：非隔離建置缺 `setuptools-rust`，隔離建置停在 build dependency 準備且無輸出，有限等待後中止。


---

## [2026-10-08] 遠端 PDF／Drive 接入與本機驗證

- 沿用本地 adapter 與原文／IR 契約，先串流物化 HTTP(S) PDF、Drive 分享連結或 connector download_url；保留 canonical 來源、byte count、SHA-256，查詢簽章不寫入 IR，暫存 PDF 保留至 OCR／匯出完成後清除。Drive usercontent／uc 的確認與簽章參數原樣送出，OAuth headers 限同 origin；私人 OAuth token 只由本機環境讀取，未實測使用者 token。公開網路 DNS 檢查後固定 socket 位址，每次 redirect 重驗、HTTPS 不降級。
- API 增加可選 source_url，CLI 對應 --source-url；MCP process 補齊既有 ocr。原有本地呼叫保持相容；遠端空文字 PDF 回傳 OCR 所需狀態與警告。實際 connector 回傳 file_uri 物件（download_url／sediment file_id），前者可下載，後者必須由 host 物化。
- 指定 Drive PDF 的 connector 下載、2 頁 OCR、11 chunks、搜尋同意書、精讀與 PDF p.2 引用均 PASS。保留來源／OCR confidence 與原圖；OCR 有中文字辨識誤差，沒有宣稱逐字轉錄正確。MCP stdio 需要 sandbox 之外的 Windows named pipe，經工具自動審核准許後完成；僅輸出 canonical URL，沒有保存下載簽章。
- 本機 candidate 基底是 Downloads/Documa-0.9.0 已驗證 Windows wheel（SHA-256 4a01fcc16b2af0526d639578b048328b34e790945c52bb29b3678a14b4df4af2），沿用 native，不宣稱重編 Rust。全部 Python source 與工作區一致；candidate build 1remote20261008 的 SHA-256 daa7406fb27dcb416e1912a68e0791c8ac1432d9d44878adf2727e37ef00eb19。
- 隔離 installed-wheel 全套 612 passed；早期 harness 出現 Windows venv shim PID、第三方 tests package 與 child 載入舊全域 runtime 的問題，修正測試入口與明確 PYTHONPATH 後全套通過。58+ OCR 狀態測試／MCP schema、Ruff、IR schema、plugin validator／ZIP freshness、diff check PASS。
- guarded_install／disconnect_mcp_servers 下離線 --no-deps --force-reinstall 更新 D:/Python310：Documa 0.8.0→0.9.0，其餘 distributions 不變，6 個舊 MCP 全部正常退出。Installed-runtime native SHA／19 tools／idle 4.5 秒／實檔 Drive→OCR→search/read/cite PASS。pip check 原有 61 項環境問題保持不變，不擴大任務修理其他依賴。
- 可重跑證據：build/remote-install/candidate.json、install-receipt.json、drive-mcp-isolated-mcp-receipt.json、drive-mcp-installed-mcp-receipt.json；安裝包在 build/remote-install/dist，0.8.0 owned-file backup 在 rollback/documa-0.8.0-installed-backup.zip（133 個非 pyc 唯一檔案）。未發布、推送或重新安裝 plugin metadata；現有 host 需重新連線／新 chat 載入新 schema。


## [2026-10-12] PDF 修正回補源頭與 native 依賴稽核

- 修正 native/pdf 字型 Differences 間接參照，保留既有循環／深度上限與非法內容檢查；增加 native encoding_differences.rs 及 tests/test_rust_pdf_encoding_differences.py。
- 檢查 PDF/Office/LingXi native、Python wrappers 及 SkillNow 固定 sdist。四組既有 Documa-only PDF 修正已回補獨立源頭；其餘 OCR/Cargo 與 LingXi __version__ 差異明確記錄，未以舊下游覆蓋較新的上游功能。
- 獨立 Rust source workspace 236 PASS／1 existing ignored、fmt／Clippy PASS；Documa 相關 81 PASS；實檔 19 頁純 Rust／無 warnings／0 replacement chars。隔離 native 與收據存 SkillNow platformdirs diagnostics/upstream-sync-20261012。
- 保留本輪開始時既有遠端來源等未提交 Python 修改。未更新全域 runtime、MCP、plugins 或發行包，未 commit/push。稽核說明 docs/NATIVE_UPSTREAM_SYNC_20261012.md。


## [2026-10-12] Rust PDF P0–P2 整合與主題提交

- [x] 2026-10-12：獨立 Rust PDF 的 P0–P2 工程增量已整合至 native/pdf，安裝包裝 src/rust_pdf 同步；依時間／主題分組提交，保留既有 0.9.0 與遠端 main 的 CI 修正。整合驗證 Rust 264 PASS／1 existing ignored、Documa 613 PASS、doctor 9/9、fmt／Clippy／Ruff／schema／plugin gates PASS。Windows 並行 replace 暫態失敗後全套重跑通過。提交目標 origin/main；未變更 provider 預設、未更新全域 runtime／發行 tag／registry，真人品質驗收仍延後。細節與提交序列見 docs/PDF_PRIORITY_INTEGRATION_20261012.md。

- 核心含 bounded filters、CID vertical metrics、OCR eligibility 與選頁；OCR runtime 含 lazy budgets／ONNX validation；SDK 含 Python Document/GIL release、CLI NDJSON 與 WASM streams。root Rust PDF workflow 從 native/pdf 執行，完整授權文字與公開驗證收據已納入。
- Python 驗證使用當前來源隔離副本與同源已驗證 native；本地 tests namespace、PYTHONPATH 與 Windows concurrent replace 的檢查過程見 integration report。私人資料、模型、暫存與編譯產物留在本機，無強制推送或歷史重寫。


## [2026-10-12] Office 0.2.0 code-only 同步

- 依最新指示排除私人文件與抽取內容，從更新後 main 重建未推送的 Office 提交；舊的含語料候選提交不作為這批提交的祖先。
- 保留 synthetic fixtures 及 opt-in local corpus 工具；私人資料、收據、golden 和 reports 由 ignore／sdist prune 排除。
- Office 與 adapter 116 passed，缺少私人 corpus 的一項參數化測試刻意 skip。
- 後續 push 結果以遠端 main 的 Git 紀錄為準，這不是 package release 或 CI 全綠的宣告。


## [2026-10-12] 單人真人試評入口與繁體中文操作介面

- [ ] 2026-10-12：真人品質已進入單人試評準備完成狀態；使用者暫任 Reviewer A，正式雙人驗收保留待完成。main 64c1480 對應 native 已重解析 7 份／1,113 頁，凍結 29 頁盲評包與 3 頁試評，candidate finalizations 已套用。私人資料留在獨立工作區 target/human-quality-20261012-main64c1480。介面／操作提示改繁中並保留草稿識別；UI syntax、packet/gold/pilot self-tests、Ruff／diff PASS。尚無真人完成結果；正式品質與 Stage 7.4 gate 仍 BLOCKED。
- UI 改動限 native/pdf/tools/stage12_order_review_ui.html 與 packet builder 的繁中顯示／自檢文案；parser、匯出 schema、packet key 與草稿 storage identity 不變。已先匯出使用者當前草稿備份，未代填 human labels，未 commit/push 本輪介面修改。


## [2026-10-12] 真人驗收核准與 PDF 座標修正

- [x] 2026-10-12：真人試評已完成並獲使用者明確核准，Stage 7.4 與後續開發允許繼續，不再等待第二位評閱者或計時紀錄。實測 3 頁／71 個框／27 個人工區塊；第二位／裁決／計時未執行且未冒充。文字 Tlm 位移修正、未分類框定位與單人草稿驗證修正均完成；Rust 266 PASS／1 ignored，Python 17 PASS／2 ONNX skipped，fmt／Clippy／UI self-tests／Ruff PASS。現行政策見 native/pdf/docs/specs/stage-12/human-acceptance-2026-10-12.md。
- 使用者已要求將剩餘變更依主題／時間提交並推送 main。已同步遠端 Office 0.2 的 9 筆提交，保留其 DEVNOTE／封裝／adapter 更新。私人標註、PDF、頁面圖片與建置產物不進 Git。


## [2026-12-01T00:27+08:00] Code Graph 交接核對與 P0–P2 規格

<!-- devnote-review:65574be2f4340f1d33c27ea9 -->

核對 Code Graph checkpoint、a404694 和本機四筆文件增量。新增三份 P0–P2 修改規格與架構圖。Windows 定向回歸 41 項通過，另重現既有 branch_id 問題。公開 CI failure 已核對；Linux 根因及發行驗收保留在 Stage 0／1。先前 SNAPSHOT 留在 runtime 自動備份。


## [2026-12-01T02:53+08:00] devloop Stage 0 重現及 Stage 1 驗證

<!-- devnote-review:5c293f5d5ebf05640b73ad77 -->

完成歷史 CI 根因與三版本本機基準；修正 PyMuPDF 線框表格及階層搜尋 branch_id，加入依賴下限、CI coverage 與七平台候選驗證。已實測本機 3.12 wheel 正常與最低依賴。核心分支 84.26%，官方 manylinux 與同 SHA 放行仍待完成。


## [2026-12-01T03:19+08:00] Stage 1 來源矩陣、覆蓋率與四組實裝通過

<!-- devnote-review:d1a53ade142d9b564fe3b752 -->

Linux 最終三版本各 758 PASS；核心分支 93.15%，CI 啟用強制驗證。已核對來源相同的 Windows x64 與 Linux x86_64 四組隔離安裝、最低依賴及 SBOM。ARM64 與遠端保護 gate 尚待結案。


## [2026-12-01T03:45+08:00] ARM64 第一組與斷網實裝通過

<!-- devnote-review:8290f48270d2db7afe956458 -->

保留候選 ARM64 cp312 wheel 並以固定版本 wheelhouse 斷網實裝，完成第五組候選及 SBOM；Linux x86_64 cp312 亦以相同雜湊實測斷網。準備並校驗本機 Rust、Cargo、Python 建置依賴，續建 ARM64 cp311／cp310。遠端放行未核准。


## [2026-12-01T04:31+08:00] 七組本機候選通過與 Stage 2 引用工具群

<!-- devnote-review:1668217418a4992d24ec8901 -->

七個 wheel、共同 sdist、八份 SBOM 均通過本機驗收，遠端仍待放行。Stage 2 已遷移首批五個引用工具，新增架構回歸檢查並移除 Skills 對兩個介面層功能的依賴。


## [2026-12-01T04:49+08:00] Stage 2 全部工具契約與依賴邊界驗證

<!-- devnote-review:13fd670d23ca547589f65a25 -->

將 39 個工具的 handler、schema、profiles 與既有各入口投影集中為 ToolSpec。文件處理和原子寫入分別移到 pipeline 和 storage，以解除集合和品質基準的反向依賴，保留公開舊路徑。Windows 和 Linux 的完整公開契約及行為重播一致；Windows 168 項與 Linux 768 項測試通過。Stage 3 接續處理引用回條。


## [2026-12-01T05:09+08:00] Stage 3 文件與 Code Graph 引用回條驗收

<!-- devnote-review:7b48ed0913938e56fc817096 -->

完成選用 evidence receipt、共用 canonical manifest、來源查核狀態、Git commit 證據與完整輸出預算。Windows／Linux 契約與既有行為回放、MCP stdio、Linux 784 項回歸通過。下一階段接上文件與集合的 metadata predicate。


## [2026-12-01T05:27+08:00] Stage 4 文件與集合共用 metadata 過濾

<!-- devnote-review:54b3a5a612cff1124992c606 -->

完成兩入口的共同 predicate、Collection v5、條件與世代綁定 cursor，以及 recall／p95 交錯驗收。Windows 104 項、Linux 814 項通過。下一階段先驗收 lazy adapter registry，再做遠端重用。


## [2026-12-01T05:49+08:00] Stage 5 lazy adapter 與遠端條件式重用

<!-- devnote-review:9c60ebca9eac6ec49647264e -->

完成惰性解析器宣告、獨立擴充允許清單、HTTP／Drive 重驗、metadata／payload、授權隔離、清除與配額。保留原公開契約。Windows 原生 114 項、Linux 837 項通過；同一遠端未變時實測不重下載或解析。


## [2026-12-01T06:06+08:00] Stage 6 Code Graph 遷移、復原與批次驗證

<!-- devnote-review:21964d1cb81d986a3f3365b3 -->

拆分圖譜 SQLite 儲存並完成真實 v1→v2 遷移，鎖定世代與雜湊，保留舊讀者及可驗證備份。批次重驗納入來源、定位及索引變更。Windows 89、Linux 852 項測試和 MCP stdio 通過。


## [2026-12-01T06:20+08:00] Stage 7 選用檢索器與三組集合規模基準

<!-- devnote-review:c929f5596dbe4a9eebacc0dc -->

完成選用 retriever、受授權範圍核對、RRF、原文引用與完整輸出預算。120 個 lexical 結果一致，實跑 1k／10k／100k 規模及 1% 增量與全量抽樣比對，Windows 86 項及 Linux 858 項測試通過。


## [2026-12-01T07:17+08:00] Stage 8 穩定品質、覆蓋率與候選實裝驗收

<!-- devnote-review:693ffb75f2fbce128032a187 -->

29 項穩定品質三次校準並接入 CI；舊 filelock 相容性修復。三版本全量回歸、6 組相依、7 組已安裝 wheel、獨立 sdist 重建與 8 組 SBOM 均通過。自動 provider 觀察組 12 通過／5 失敗／1 略過。進入現況與交付文件。


## [2026-12-01T07:26+08:00] Stage 9 現況文件與整體本機交付

<!-- devnote-review:afb4730121ef9601d428a479 -->

交付現況架構、介面／平台清單、逐項驗收與安裝指引。文件 gate、反例、13 個測試及實裝範例通過。Stage 0–9 本機完成。正式放行保留遠端同 SHA 與分支規則兩項未驗證狀態。


## [2026-12-01T10:23+08:00] 核對候選封裝位置與推送紀錄

<!-- devnote-review:b69bdd972d1cf86d387f3648 -->

確認 E 槽候選目錄仍有 Windows wheel、六組 Linux wheel、sdist 與獨立重建 wheel。可靠性改版已推送至 origin/main。


## [2026-12-01T10:41+08:00] 0.9.0 發行候選與 Rust 來源核對

<!-- devnote-review:42d06cef01c798fc41997be1 -->

核對 GitHub main 2c7ddab、同 SHA CI 與候選 sdist 內含的 Rust 原始碼。確認本機 tag v0.9.0 指向較早的 12e4614，遠端尚無 0.9 tag。現有 runtime 候選測試已通過，正式放行與獨立 parser 儲存庫仍待決策。
