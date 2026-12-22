# 第五版實驗　候選初篩與子句查核

**保留第四版，不切換預設。** 第五版在兩套新資料的共同答對題上縮短了查詢時間，未達 100 倍。第五版在 Natural Questions 少答對 78 題，QuAC 多答對 9 題，但兩組已答精確率都下降。舊題庫的改善未能一致重現。

## 改動與適用範圍

[選用的 CascadeIndex](../../../src/documa/collections/cascade_index.py) 繼承 ReadingIndex 的文件範圍、版本核對與引用契約。建置時保存候選邊界、詞形頻率、介系詞、名稱和數字等 17 項資料。查詢時增加 15 項與問題有關的位置及重疊特徵。36 棵小型決策樹先選至多 24 個候選，再使用第四版的完整排序器。對應到同一段落的問句與各候選會獨立計分，未保存問句答案。

[離線擬合](../../../benchmarks/answer_index/train_cascade.py) 只沿用第四版 fit、gate、calibrate 分組。以原排序器的分組輸出建立新的支持度門檻，使用初篩後的第一、第二名分差。標準模式在校準資料上按 87% 無答案拒答分位數選取初始值，還要通過子句查核。對於低支持度的候選，標準模式可另查完整詞彙對應且答案唯一的原文。新檢查比對答案所在子句中的否定、假設、時間、命名實體和動作，可能因同義改寫而漏答。保守模式不啟用額外的詞彙查找。

初篩和查核透過 CPU 執行，無 LLM、語意向量及外部推論。兩次正式回放與補充測試均啟用離線檢查。訓練依賴 LightGBM，問答只使用套件 JSON、已有的 Rust 評分器或純 Python。預存片段資訊會增加記憶體及建置時間。QuAC 兩版建置耗時為 2.73 與 3.96 秒，Natural Questions 為 9.61 與 11.88 秒，未計算原文打包。

## 新資料盲測

[凍結清單](../../../benchmarks/answer_index/cascade-freeze.json) 含原有第四版、初篩器、參數、評分器與來源的雜湊。[回放器](../../../benchmarks/answer_index/evaluate_cascade.py) 先排除與此前各組 SQuAD、NewsQA 正規化後重複的段落及問題，再逐題隨機交換兩版順序。兩版所有預測都完成後才讀取標答評分。正確需同時滿足正規化完全一致、原文位置及引文核查。

| 題庫 | 可答題 | 第四版答對 | 第五版答對 | 第四版 → 第五版已答精確率 |
| --- | ---: | ---: | ---: | ---: |
| QuAC | 5,824 | 96（1.65%） | 105（1.80%） | 28.49% → 24.88% |
| Natural Questions Short | 12,831 | 584（4.55%） | 506（3.94%） | 47.91% → 44.90% |

- [QuAC](https://quac.ai/) 驗證集共 1,000 篇資料，排除 55 道重複問句後剩 7,299 題。移除段落尾端不可答標記，只以指定原文和當前問題作答，不提供前輪對話。多人標註平票時按不可答計。1,475 道不可答題中，正確拒答由 1,442 降至 1,435，無根據作答由 33 增至 40。只看對話首題，可答題為 32/916 → 36/916，正確拒答 65/66 → 63/66。這是獨立問答測試，與官方對話評分不可互換。[完整結果](../../../benchmarks/answer_index/cascade-quac.json)
- [MRQA Natural Questions Short](https://github.com/mrqa/MRQA-Shared-Task-2019) 開發集排除 5 道重複問題。此分割全為可答題。第五版將 77 道先前漏答轉為正確，但也把 155 道原本正確的答案改為拒答。未在此資料估計無答案拒答率。[完整結果](../../../benchmarks/answer_index/cascade-nq.json)

### 獨立即時查詢

Windows 本機原生評分，每題包含版本核對、完整答案、引文和 UTF-8 JSON 輸出。採兩版都答對的交集，拒答、錯答與單方面答對的題目不納入此倍率。

| 題庫 | 共同答對 | p50 第四版 → 第五版 | p50 加速 | p95 加速 | 達 100 倍 |
| --- | ---: | ---: | ---: | ---: | ---: |
| QuAC | 81 | 1.202 → 0.656 ms | 1.83× | 2.48× | 0 |
| Natural Questions | 429 | 1.009 → 0.629 ms | 1.60× | 2.27× | 0 |

全部 QuAC 題目含拒答的 p50 從 0.343 增至 0.390 ms。這個數據也說明只看成功樣本無法代表整體延遲。本次測量沒有包含宿主、網路或模型服務。

## 漏答發生在哪裡

[測後分析](../../../benchmarks/answer_index/cascade_recall.py) 在不改動索引或排序器的前提下，逐步檢查標答是否仍存在。以正規化文字相同且起點相距至多五個字元判定候選可用。每題只計入第一個缺失階段。這是一般閱讀路徑的候選覆蓋率，未包含其他精確事實及詞彙補查路徑。

| 第一個缺失階段 | QuAC | Natural Questions |
| --- | ---: | ---: |
| 無法辨識疑問形式 | 2,100 | 1,045 |
| 句子切分或片段邊界未涵蓋標答 | 2,005 | 4,243 |
| 標答句未進入前三句 | 817 | 1,506 |
| 端點條件排除 | 15 | 66 |
| 初篩排除 | 301 | 1,043 |
| 初篩後仍含標答 | 586 | 4,928 |

[分析回條](../../../benchmarks/answer_index/cascade-recall.json)。優先處理方向為以子句及名詞片語擴展現有 12 詞上限、改進較長答案的邊界，並在候選分數相近時保留多個區間。需另選未見資料驗證，不可將本次測後分析當成新盲測。

## 補充重播

[舊 SQuAD dev 與保守模式](../../../benchmarks/answer_index/cascade-audit.json) 只是重播。標準模式從 877/5,928 提升到 942/5,928（15.89%），正確拒答從 5,285/5,945 提升到 5,337/5,945（89.77%）。同時可答題中的錯答從 220 增至 345。QuAC 保守模式正確拒答 1,473/1,475，但只答對 23/5,824 道可答題。[校準資料的測試結果](../../../benchmarks/answer_index/cascade-calibration.json) 不屬於盲測。

## 使用與重現

```python
from documa.collections.collection_store import CollectionStore
from documa.collections.cascade_index import CascadeIndex

with CollectionStore.open("papers.documa.sqlite3") as store:
    with CascadeIndex(store, policy="standard") as index:
        result = index.ask("When was the museum established?", ("document-id",))
```

需要第四版資料分組及先前重複檢查的語料，見[第四版說明](reading-results.md)。將 [QuAC v0.2](https://s3.amazonaws.com/my89public/quac/val_v0.2.json) 和 [MRQA NQ Short](https://s3.us-east-2.amazonaws.com/mrqa/release/v2/dev/NaturalQuestionsShort.jsonl.gz) 放入 `build/answer-index/v5`。原始語料不納入版本控制。這些命令不需重訓，輸出路徑必須尚未存在。

```powershell
$env:PYTHONPATH = 'src'
$env:PYTHONIOENCODING = 'utf-8'
$folder = 'build/answer-index/v5'
$seal = 'benchmarks/answer_index/cascade-freeze.json'
python -m benchmarks.answer_index.evaluate_cascade quac $folder $seal --output "$folder/recheck-quac.json"
python -m benchmarks.answer_index.evaluate_cascade nq $folder $seal --output "$folder/recheck-nq.json"
python -m benchmarks.answer_index.cascade_audit $folder "$folder/recheck-audit.json"
python -m benchmarks.answer_index.cascade_recall $folder "$folder/recheck-recall.json"
```
