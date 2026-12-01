# Documa Collection 規模基準

在目前 checkout 的 Python 環境執行。指定輸出路徑後，程式會逐組寫入 JSON，也在終端顯示吞吐量、延遲與 SQLite 體積。

```powershell
$env:PYTHONPATH = "src"
python -B benchmarks/collection_scale/run_collection_scale.py --sizes 1000 10000 100000 --output build/reliability/collection-scale.json
```

生成器使用固定版本與種子。每組集合使用 256 個中英文合成 IR 模板，依種子配置成獨立的 registry 文件，並實際建立每個模板的文件搜尋 sidecar。報告列出語言比例、重複內文比例、UTF-8 大小範圍和實際共享 sidecar 體積。

- 冷啟量測從準備好的 IR 建立 SQLite 集合索引，另外記錄合成 IR、sidecar 和 registry 的準備時間。PDF parser 不包含在這個量測。
- 每組暖機後搜尋固定 30 項中英文查詢各 5 次，報告 p50、p95 與原始樣本。
- 每組依序新增、更新和刪除各 1% 的文件，記錄成功數量、每項耗時與 registry 發布時間。
- 增量處理後建立相同語料的乾淨索引，以固定種子抽取十個查詢，逐一比對完整結果和排序。
- 每個規模使用獨立程序，記錄平台、CPU、Python、SQLite、提交識別、工作樹狀態和記憶體峰值。資料與關聯的索引暫存在執行機器上，程序正常結束後由暫存目錄清理。

可用 `--workspace` 指定暫存資料的上層目錄。用 `--sizes 1000` 跑小型 smoke，完整量測包含 100,000 筆。後續比較要使用同一執行機器、生成器版本和參數。
