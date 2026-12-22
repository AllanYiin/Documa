# 第六版　用原文起訖位置找答案

[IntervalIndex](../../../src/documa/collections/interval_index.py) 為選用實驗。既有 FactIndex、ReadingIndex、CascadeIndex 和預設工具維持原樣。這版處理英文自然文章，保留原本可直接查到的結構化事實。建置與問答使用本機詞彙規則和數值決策樹，沒有 LLM、語意向量、外部推論或依題號查答案。

## 四項改動

1. **動態片段長度。** 分別為每個詞估計可能的起點與終點，再配對先後順序正確的邊界，另保留整句、子句及名稱範圍作候選。起點和終點可跨同一句的不同子句。原本的 12 詞限制已取消，單句仍在 384 詞處分段，候選不跨來源區塊。
2. **事件與實體。** 建置時記錄詞彙在哪些句子出現，以及同一子句中名稱與可能動詞的共現。依據名稱在動詞前後的位置、否定、介系詞、時間及數量等判斷候選。對前後句共享實體或有代名詞的狀況，允許下一句進入候選。這是淺層語法近似，無法保證正確還原指代與因果。
3. **依競爭程度調整搜尋。** 句子分數接近、問題條件較多時擴大查找，上限 48 句。每句兩側最多各取 42 個高分端點。配對後依分差調整區間數量，保留各入選句的代表、長子句等結構。全域一般候選的上限為 320，結構保留項另計。多留候選的代價是增加記憶體與排序工作。
4. **Rust 計算。** [原生核心](../../../native/intervals/src/lib.rs) 建立倒排與事件關係。[區間配對與排序](../../../native/intervals/src/interval.rs) 和[樹評分](../../../native/intervals/src/forest.rs) 在 Rust 執行。Python 管理文件版本、原文及 Unicode 字元範圍。原生計算可釋放 GIL。此功能需要新版選配擴充，沒有它的環境仍可使用原有閱讀器。

### 哪些候選才算命中

診斷只看兩版自然文章路徑實際送入最終排序的片段，涵蓋所有可答題，含無法解析問題、沒有候選及最後拒答的案例。片段必須和標註的字元區間相交且正規化全文相同。這能防止同一個詞在別處出現也被算成找到標答。另列第一、前五、前二十四與全部候選，避免只靠列舉更多片段取得好看的數字。

問答主路徑保留精確事實先行。最終答案另須通過來源、引文回讀及標答位置核對。分數門檻只決定是否輸出，不推定低分候選就代表文章確實沒寫。多文件有互斥高分答案時回不知道。診斷 `candidates` 只回傳區塊和起訖位置，沒有回答保證。多條件、複合問題和長篇主觀回答仍需單獨評估。

## 資料與重現

[擬合程式](../../../benchmarks/answer_index/train_intervals.py) 使用先前已分組的 SQuAD 2.0 開發材料。210 篇學起訖，另外 53 篇和 gate 的前 30 篇學區間排名，gate 剩餘 39 篇學拒答，42 篇校準。沿用既有詞頻與詞彙關聯統計，故排序資料與詞頻來源部分重合。LightGBM 僅在離線擬合執行。查詢讀取[參數](../../../src/documa/collections/interval_profile.json)及[來源說明](../../../src/documa/collections/reading_profile.NOTICE)。問句、原文及標答未寫入參數做查表。

原始測試資料使用 [SubjQA 公開資料庫](https://github.com/megagonlabs/SubjQA) 中六個領域的 test.csv，及 [MRQA TriviaQA Web](https://github.com/mrqa/MRQA-Shared-Task-2019) dev。僅使用測試集的檔名、欄位定義及檔案雜湊做事前設定。SubjQA 的標記格式以其 train 檔確認。訓練和校準都未使用這兩套語料。先[凍結](../../../benchmarks/answer_index/interval-freeze.json)程式、評分器、參數和原始檔雜湊，再使用測試文章與題目。排除與先前 SQuAD、NewsQA、QuAC、Natural Questions 的段落或問句完全重複者及舊 PCB 問句。沒有以語意相似度排重。SubjQA 尾端的不可答標記在建索引前清除，標準答案依作者提供的原文字元起訖取出。TriviaQA 中同一題可有多個可接受引文位置。

[盲測程式](../../../benchmarks/answer_index/evaluate_intervals.py) 每次最多載入 400 道題的來源，查詢時只給指定文件 ID 與當前問題。逐題隨機交換版本順序、每題獨立核對版本、計時包含 JSON 編碼。候選診斷另外執行。兩路所有結果固定後才讀標答計分。正確回答速度只比較兩版都答對的交集。測試未含宿主、MCP、原始 PDF 解析或網路延遲。

### 本機使用

```python
from documa.collections.collection_store import CollectionStore
from documa.collections.interval_index import IntervalIndex

with CollectionStore.open("papers.documa.sqlite3") as store:
    with IntervalIndex(store) as index:
        print(index.ask("When was the museum established?", ("document-id",)))
        print(index.candidates("When was the museum established?", "document-id"))
```

傳入實際的集合與文件 ID。索引留在程序記憶體中，版本變更後需重建。Windows 本機單檔的快速核對方式及限制見[第三版](live-results.md)。本版為保持舊路徑相容性，初始化時在既有索引之外再做一次原文掃描。更新或搬移檔案前請結束相關 context。

重現時需具備[第四版](reading-results.md)和[第五版](cascade-results.md)的既有語料以便核對重複資料。下載 [SubjQA 原始封存](https://codeload.github.com/megagonlabs/SubjQA/zip/refs/heads/master) 存為 `build/answer-index/v6/reviews.zip`，[TriviaQA](https://s3.us-east-2.amazonaws.com/mrqa/release/v2/dev/TriviaQA-web.jsonl.gz) 存為同目錄的 `trivia.gz`。需與凍結檔完全相同，來源分支若更新請使用對應原始封存。本機 Windows CPython 3.10 可從工作區執行以下步驟。使用新的輸出檔名，毋須重新擬合。

```powershell
$env:PYTHONPATH = 'src'
$env:PYTHONIOENCODING = 'utf-8'
$folder = 'build/answer-index/v6'
$seal = 'benchmarks/answer_index/interval-freeze.json'
cargo build --locked --release --manifest-path native/intervals/Cargo.toml --target-dir "$folder/target"
Copy-Item -LiteralPath "$folder/target/release/_intervals.dll" -Destination src/documa/collections/_intervals.pyd
python -m benchmarks.answer_index.evaluate_intervals reviews $folder $seal --output "$folder/replay-reviews.json"
python -m benchmarks.answer_index.evaluate_intervals trivia $folder $seal --output "$folder/replay-trivia.json"
```
