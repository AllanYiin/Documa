# 回歸驗證與私人語料操作

## 目標與前置條件

供 0.2.1 維護者驗證 parser、Python facade 與 CLI。需先建置／安裝 wheel，並安裝 pytest、jsonschema、xlwt、xlrd、python-docx、openpyxl、python-pptx、psutil。
在 Documa monorepo 中，以下命令的工作目錄為 `native/office`。

## Step 1：公開程式碼驗證

```powershell
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo +1.88.0 check --workspace --locked
cargo build -p office-cli --locked
maturin build --release --locked --out dist
python -m pytest -q -o pythonpath= tests
cargo check --manifest-path fuzz/Cargo.toml --bins
python scripts/benchmark_scaling.py --out reports/scaling-local.json
```

公開測試使用專案產生的合成 fixtures。沒有設定私人語料時，真實文件參數化測試應明確 skip；不能把 skip 視為真實文件驗證通過。
大型測試以 10000 列、16384 欄範圍、20000 populated cells 驗證稀疏抽取，報告記錄時間與 peak RSS，並不宣稱常數記憶體串流。
`reports/` 是本地執行輸出並已列入 ignore。

執行 pytest 前，把本次 wheel 安裝在隔離環境或解開到獨立目錄，並將該目錄置於 `PYTHONPATH` 開頭。`-o pythonpath=` 防止 Documa 根目錄的 pytest 設定優先載入開發目錄的舊 binding。可用 `python -c "import rust_office._core as c; print(c.__file__)"` 核對來源。若 CLI 放在自訂 target 目錄，設定 `OFFICE_CLI` 指向本次建置的執行檔。

Documa 整合測試從 monorepo 根目錄執行。先將新 Office wheel 放在 `PYTHONPATH` 開頭，再附加根目錄的 `src` 與 `native/office`，並安裝根目錄所列的執行依賴。

```text
python -m pytest -q -o pythonpath= tests/test_native_binding.py tests/test_rust_office_adapter.py tests/test_pipeline_stage3.py tests/test_pipeline_stage5.py tests/test_citation_tools.py
```

請保留所用 Python 版本及原生執行檔雜湊。Windows 需覆蓋鎖定目的檔後的保留與重試。Unix 額外覆蓋符號連結。各平台皆需測試硬連結、一般替換與失敗後保留原輸出。若測試環境禁止建立連結，請移到允許該操作的測試目錄及執行環境重跑。

## Step 2：選用本機私人語料

公開 repo 不包含真實 Office 文件、其抽取結果、golden 或授權收據。`fixtures/real-world/manifest.json` 僅為空白範例。
工具使用 `DOCUMA_OFFICE_CORPUS_DIR` 指定的目錄；未指定時預設 `.local-corpus/`，已從 Git 與 source distribution 排除。

```powershell
$env:DOCUMA_OFFICE_CORPUS_DIR = "D:/private-office-regression"
python scripts/corpus.py add PATH_TO_AUTHORIZED_FILE.docx --license LICENSE_OR_PERMISSION_ID --source SOURCE_REFERENCE --permission-file PATH_TO_PERMISSION.txt --reviewed
```

`add` 會將文件、雜湊、來源、授權及 proposed golden 寫入私人目錄。維護者需對照來源核對內容後，才將該 manifest entry 的 `golden_reviewed` 設為 `true`。
這個動作只建立本地測試資料，不代表允許將文件或抽取內容公開上傳。

```powershell
python scripts/corpus.py check --require-real-world
python scripts/verify_real_world.py --require-real-world --out reports/real-world-parity.json
```

核對使用獨立 python-docx／openpyxl／xlrd／python-pptx 讀取器。沒有語料時，一般驗證回報 `SKIPPED`；指定 `--require-real-world` 則以非零退出。
本機報告與私人目錄不應加入公開提交。

## CI 與發布條件

Documa 根目錄的 `.github/workflows/office-parser.yml` 執行三平台與 Python 3.9／3.13 的 Office 檢查，保存一般程式碼測試與合成 benchmark artifacts。Linux 的 Office 矩陣使用 Ubuntu 24.04，該映像提供 Python 3.9 的 runner 安裝套件。
Python 3.13 的各平台工作也會用剛建置的 wheel 驗證 Documa adapter、表格、切分及引用，保存 `documa-integration.xml`。
CI 不下載私人文件；預設空白 corpus 不冒稱通過真實文件品質 gate。
手動設定 `require_release_ready=true` 會要求真實語料 gate，未提供資料時應保持阻擋。
Linux sanitizer fuzz 需由其實際執行結果判定，不能使用 Windows compile check 代替。

## 故障排除（Troubleshooting）與回復

- 重建 native binding 後再執行測試，避免誤用舊版 extension。
- Windows sandbox 的暫存 atomic replace 若遭拒，使用工作區內、Git repo 外的測試暫存目錄；並行寫入仍受阻時應明示驗證限制。
- Golden mismatch 先查來源語意，不要直接重寫 baseline。
- 回滾 parser 與索引時依 [migration guide](migration-0.2.md) 操作。
- 已收錄的受影響 Office 文件需從原始文件重新解析並重建索引，才會更新圖片位置、數值及儲存格引用。若回退，請用回退版本的 wheel、CLI 及 Documa adapter 一併重建這些資料。

維護者更新工具參數時應同步更新本頁、CI 與測試；API 欄位見 [reference](api-reference.md)。

## Office Math

從 Documa 根目錄用配對的 0.2.1 wheel 執行 `python -m pytest -q -o pythonpath= tests/test_office_math_search.py tests/test_rust_office_adapter.py`。執行前確認 `rust_office.__file__` 指向預期建置，避免載入其他專案的原生模組。從 `native/office` 執行 `python scripts/seed_math_fuzz.py`，再用 Linux nightly 執行 math_omml、math_excel、math_mtef 三個目標各至少 60 秒。

[獨立版 macOS 工作](https://github.com/AllanYiin/Documa/actions/runs/49378099537) 使用 0.2.0 和公開測試資料。Python 3.9 與 3.13 各 291 項通過。0.2.1 內嵌版另以本機 Windows 整合測試驗證。這次沒有合併或發行套件。詳見[收錄與回滾](../../../docs/office-math.md)。
