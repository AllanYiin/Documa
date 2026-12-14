# Equation Native 合成樣本

此處的 `synthetic.json` 含 14 個由本專案自行合成的方程式物件。測試將各自的 zlib 壓縮內容從 Base64 還原為 CFB，再放進 DOCX 和 PPTX，沒有從使用者的文件或第三方語料複製方程式。`stream_offset` 用於製作長度與版本反例。正式解析器依 CFB 目錄尋找 Equation Native 資料流。

[獨立核對工具](../../../scripts/math-oracle/src/main.rs) 使用 [docboss-mtef 0.3.0](https://crates.io/crates/docboss-mtef/0.3.0) 檢查手工編碼的第 3 版資料。第 5 版以 [mt-tex 1.4.0](https://crates.io/crates/mt-tex/1.4.0) 讀取已知 LaTeX，交給 [mt-mtef 1.4.0](https://crates.io/crates/mt-mtef/1.4.0) 產生與回讀資料，兩版均由該工具包裝成 CFB。這些 MIT 或 Apache-2.0 授權的套件只供測試資料產生器使用，正式執行只使用專案既有的 cfb。MTEF 5 記錄編號另參照[格式文字鏡像](https://github.com/loveTimish/latextomathtype/blob/main/docs/reference/mathtype/text/mtef-v5.txt#L824-L865)，查閱日 2026-12-14。

```sh
cargo run --manifest-path scripts/math-oracle/Cargo.toml --locked -- tmp/math-loop/oracle-verify
python -m pytest -q tests/test_math_ole.py
```

| 名稱 | 第 3 版獨立讀取結果 | 第 5 版輸入 | 預期數學內容 |
|---|---|---|---|
| char | x | x | 單字元 x |
| line | xy | xy | 兩個相鄰字元 |
| frac | x/y | `\frac{x}{y}` | 分子 x、分母 y |
| root | √x | `\sqrt{x}` | 平方根 |
| sub | x_i | `x_i` | 下標 i |
| sup | x^2 | `x^2` | 上標 2 |
| matrix | ■(a&b@c&d) | `\begin{matrix}a&b\\c&d\end{matrix}` | 2 × 2，首列 a b，次列 c d |

測試邊界為檔內、非執行式 Equation Native 的指定子集。未支援的模板、字型映射或其他封裝要保留物件定位與可得預覽，不能直接猜測結果。
