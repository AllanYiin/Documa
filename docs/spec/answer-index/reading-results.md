# 第四版自然文章問答與盲測

**可答題正確率有提升，正確回答沒有加速 100 倍。** 新的英文閱讀器以較多錯答換取較少漏答。它是選用的 Python 介面，原有 FactIndex、CLI 與 MCP 預設行為維持不變。對錯答代價高的工作，應先核對引文，再採用答案。

## 先區分三組資料

| 資料 | 上一版可答題答對 | 新版可答題答對 | 新版正確拒答 |
| --- | ---: | ---: | ---: |
| 原 SQuAD dev 重播，非盲測 | 116/5,928（1.96%） | 877/5,928（14.79%） | 5,285/5,945（88.90%） |
| 未參與擬合的 SQuAD 68 篇文章 | 208/12,287（1.69%） | 1,774/12,287（14.44%） | 6,160/6,922（88.99%） |
| 不同來源的 NewsQA 新聞 | 37/4,205（0.88%） | 272/4,205（6.47%） | 本分割沒有不可答題 |

- [SQuAD 2.0](https://rajpurkar.github.io/SQuAD-explorer/) 的公開 train 檔按文章標題雜湊固定分組。263 篇用於排序，69 篇用於學習何時應拒答，42 篇用於校準，另外 68 篇保留至程式凍結後評分。這是同一資料來源的新文章與問題，涵蓋歷史、教育、動物、體育、地理、工程等主題。另以舊 dev 檔重播原來 1.96% 的基準。
- [MRQA 的 NewsQA dev](https://github.com/mrqa/MRQA-Shared-Task-2019) 是獨立來源的 638 個新聞段落，完全未用於擬合。以其原始標註的字元位置和答案比對。此分割無法量測拒答率。
- 在兩批新資料排除與前三組開發資料及舊 dev 相同的正規化問題與段落。SQuAD 排除 13 道重複問題與重疊段落的 10 題，NewsQA 排除 7 題。沒有用簡單或容易答對的題型篩選。沒有偵測近義改寫重複，也沒有使用官方隱藏測試集。
- [評測器](../../../benchmarks/answer_index/evaluate_reading.py) 先完成全部預測，才用標答計分。每題限定指定段落，輸出需符合正規化精確匹配、原文切片、來源文件和標答位置。無答案題只接受明確拒答。系統錯誤與漏答均不計成功。此評分包含引文條件，與部分給分的 F1 不同。

### 錯答與漏答

標準模式在保留文章中，答對 1,774 題，答錯 717 題，漏答 9,795 題，另有 1 題輸入錯誤。不可答題有 762 題被誤答，上一版為 28 題。已回答精確率從 67.75% 降至 **54.53%**。計入正確拒答後，整體正確率從 36.97% 升至 41.30%。漏答中的 8,865 題未通過支持度門檻，542 題缺必要條件，65 題未產生候選。下一步應改善選中片段所代表的關係與反證辨識。

新聞題共 272 題答對、323 題答錯、3,610 題漏答，已回答精確率 45.71%。此結果不支持宣稱能可靠回答一般新聞問題。

### 拒答取捨

主測固定採 standard。下表另列事先定義的兩個門檻，於主測後重播，未修改參數或文字規則。各門檻在校準集的目標是拒絕 80%、90%、99% 的無答案題。實際比率隨資料改變。

| 模式 | 保留文章可答題正確率 | 無答案正確拒答率 | 已回答精確率 |
| --- | ---: | ---: | ---: |
| coverage | 21.01% | 77.93% | 44.92% |
| standard | 14.44% | 88.99% | 54.53% |
| cautious | 3.45% | 98.80% | 72.60% |

[原始保留集結果](../../../benchmarks/answer_index/reading-blind-results.json) · [新聞結果](../../../benchmarks/answer_index/reading-news-results.json) · [原資料重播與門檻對照](../../../benchmarks/answer_index/reading-policies.json)

## 正確回答的速度

Windows x64、Python 3.10、原生 Rust 樹評分。在一個程序內逐題隨機交替三條路徑，從呼叫到完整 UTF-8 JSON。每題包含獨立版本核對與引文。兩條新版路徑的逐題序列化輸出必須完全相同，才進入評分。下表只計新版答對並通過原文查核的問題。

| 新版答對題目 | 現場回讀 p50 → 預建 p50 | p50 加速 | p95 加速 | 成對達 100 倍 |
| --- | ---: | ---: | ---: | ---: |
| 保留文章，1,774 題 | 2.932 → 1.929 ms | 1.52× | 1.38× | 0 |
| NewsQA，272 題 | 4.100 → 1.937 ms | 2.12× | 1.91× | 0 |

比較的是單一指定段落。現場回讀使用原有 SQLite 交易、還原 IR、建立同樣的句子與片段後評分，預建版直接使用已建好的句子索引。時間不含原始 PDF 解析、建置、模型服務、MCP、宿主或網路。兩批資料一共 2,046 道正確回答，全部未達 100 倍。

**和上一版直接比較，新版更慢。** 保留文章裡兩版都答對的 187 題，p50 從 0.1046 增至 2.013 ms。新聞裡兩版都答對的 31 題從 0.0916 增至 2.033 ms。這部分的代價是評估更多可能答案與針對每題做判斷。用 367 道校準問題做 cProfile 探查，約 52% 自身執行時間用在候選特徵，29% 用於評分。這項剖析僅用來定位開發方向。

## 問題理解與原文證據

- [淺層語法和候選片段](../../../src/documa/collections/_reading_features.py) 拆出疑問詞、焦點、可能的動詞、被動式、介系詞、數字、人名、條件及否定。用倒排表和相鄰詞序選出至多三句。保留連續詞組、日期、數量及專有名稱，限制單一候選至多 12 詞。每個段落最多處理每句 200 個詞、3,200 字元。這些是英文啟發式特徵，尚無完整的依存分析。
- [離線訓練](../../../benchmarks/answer_index/train_reader.py) 從開發材料統計 8,171 個常見詞形的文章頻率，190 個詞形有跨篇重複出現的關聯詞。關聯詞提供候選線索，不能獨自證明等義。判斷器看位置、計數、詞類、詞序、重疊與限制條件等數值。沒有在程式或參數中儲存問句到標答的查表。
- [閱讀器](../../../src/documa/collections/reading_index.py) 用 140 棵決策樹比較候選，再用另外 65 棵樹評估首選、次選分差與支持條件。對明示否定、數字及部分人物動作另外檢查。答案直接切自原文，回傳整句引文、答案字元區間，以及必要時的前句。分差不是校準後的正確機率。
- 複合問題依獨立疑問子句拆解，有一項缺證就回不知道。這一版的前句回看限於同一來源區塊，以代名詞提示和詞彙重疊提供上下文，沒有任意補出人名。跨區塊明示定義與數值仍由既有 FactIndex 處理。多來源候選不一致時保守拒答。
- 全程沒有 LLM、生成式問答、語意向量或網路推論。離線擬合使用 LightGBM 4.6.0 的傳統決策樹。套件執行時只讀 [JSON 參數](../../../src/documa/collections/reading_profile.json)，可用 [Rust](../../../native/reading/src/lib.rs) 或純 Python 評分。資料來源與授權見[說明](../../../src/documa/collections/reading_profile.NOTICE)。測試程序阻擋常用生成模型、網路、子程序與語意檢索入口，回條的觸發次數均為零。

## 使用與重現

```python
from documa.collections.collection_store import CollectionStore
from documa.collections.reading_index import ReadingIndex

with CollectionStore.open("papers.documa.sqlite3") as store:
    with ReadingIndex(store, policy="standard") as reader:
        result = reader.ask("When was the museum established?", ("document-id",))
```

傳入自己的集合檔與已授權文件 ID。使用 `native=False` 可強制純 Python。更新或刪除後需在收到 `stale_index` 時重建。目前為保留舊版相容性，建置時再次掃描來源、核對相同世代並替換原有英文句子檢索器。這會增加建置耗時和峰值記憶體。原有 FactIndex 可繼續使用，新的閱讀器不會覆蓋其預設行為。

[凍結清單](../../../benchmarks/answer_index/reading-freeze.json) 保存程式、參數和分組的 SHA-256。重現需使用相同位元組與換行。原始語料未加入版本控制。工作目錄用 `build/answer-index/v4`，其中需有 [train-v2.0.json](https://rajpurkar.github.io/SQuAD-explorer/dataset/train-v2.0.json) 和 [NewsQA.jsonl.gz](https://s3.us-east-2.amazonaws.com/mrqa/release/v2/dev/NewsQA.jsonl.gz)，上層 `blind` 目錄需有 [dev-v2.0.json](https://rajpurkar.github.io/SQuAD-explorer/dataset/dev-v2.0.json)。首次建立新分組時執行 `python -m benchmarks.answer_index.partition build/answer-index/v4`，已建立則略過。訓練只需在要重新擬合時執行 `python -m benchmarks.answer_index.train_reader build/answer-index/v4`，需要 NumPy 與 LightGBM。

在專案根目錄執行下列命令，輸出使用未存在的路徑。

```powershell
$env:PYTHONPATH = 'src'
$env:PYTHONIOENCODING = 'utf-8'
$folder = 'build/answer-index/v4'
$seal = 'benchmarks/answer_index/reading-freeze.json'
python -m benchmarks.answer_index.evaluate_reading blind $folder $seal --output "$folder/replication-articles.json"
python -m benchmarks.answer_index.evaluate_reading news $folder $seal --output "$folder/replication-news.json"
python -m benchmarks.answer_index.reading_policies $folder "$folder/replication-policies.json"
```

這些資料已完成評測。任何後續針對它們的調整需另找新盲測集，不能把同一組成績當成未見資料的估計。
