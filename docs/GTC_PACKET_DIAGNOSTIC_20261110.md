# Q6 封包膨脹與 Q4 predicate 離線診斷（2026-11-10）

**確認有封包膨脹，不能只把 212 萬 tokens 歸因於 1,343 筆原生資料天然太大。** 原生 record 內容占 513,100 tokens（24.1%）；目前實際 messages 共 2,128,292，約為原生內容的 4.15 倍。前輪只憑總數說明容量阻擋不夠完整：可以確認「目前封包超限」，尚不能推論「必須抽樣或新增分批架構」。

本輪 production **零修改**、模型／來源／其他外部呼叫 **0**；只用已下載 tokenizer、已保存 response 與實際生成 messages。Q4 auto-review 拒絕維持停止，Q3／Q5 不新跑。

## 計數核對

使用本機官方 NVIDIA tokenizer.json，SHA256 `623c34567aebb18582765289fbe23d901c62704d6518d71866e0e58db892b5b7`，與前輪下載來源紀錄一致；padding／truncation 均為 null，`add_special_tokens=False`。對每份實際 system／user content 各 encode 一次再加總，四個群組與前輪數字逐一完全相同。這不是用字元除以常數估算，也沒有把診斷子區塊的 token 再加進原計數。

表內 additive tokens 依 tokenizer 的 token 起始 offset 歸屬實際 JSON 區塊；跨區邊界 token 指派給起點所在區塊，所以每列可加總到 **2,128,292**。bytes 也從原字串區間分割，完整加總。另存的 standalone 子區塊計數因 token 邊界可略不同，不拿來假裝完全可加總。未計 chat template／角色框架及輸出 budget，仍是完整 request 的下限。

## 最大群組：實際區塊

| 實際區塊 | tokens | UTF-8 bytes |
| --- | ---: | ---: |
| Evidence catalog／units（最大 1） | 598,221 | 1,393,033 |
| 原生 raw records（最大 2） | 513,100 | 1,106,664 |
| 逐筆 record metadata／結構（最大 3） | 317,971 | 655,070 |
| Python 排序資料（最大 4） | 185,912 | 489,776 |
| Scalar value counts（最大 5） | 178,579 | 272,933 |
| 輸出 schema | 140,448 | 183,278 |
| 頂層 execution_coverage（同 run 全群組） | 72,630 | 125,352 |
| query_context 的相同 coverage 副本 | 72,630 | 125,352 |
| Group snapshot IDs | 45,655 | 53,720 |
| 系統提示（不含 schema） | 1,154 | 6,017 |
| Field inventory | 662 | 1,415 |
| Source collections | 214 | 702 |
| 其他欄位／JSON framing | 1,116 | 3,779 |
| **實際 content 總計** | **2,128,292** | **4,417,091** |

外層 `messages` JSON 序列化為 4,878,867 bytes；表內 content bytes 不含外層 role／content key 與 escaping，兩者不是矛盾。完整逐頂層值、query_context 子欄、schema enums 與所有群組數字保存在 `q6_message_breakdown.json`；原最大群組 messages 也原樣保存。

## 哪些內容重複

- **Catalog**：6,705 個 unit，只有 27 種 `(scope, pointer, state)` 組合；headers 本身的 standalone 計數約 253,687 tokens，record membership 約 132,025，scalar values 約 120,607。25,520 次 record-index memberships 指向 1,343 筆 record。Catalog 已對 dict 大模組不複製完整 value，但多數數值／字串仍同時存在 raw_record、catalog.value、scalar counts；median 又存在排名。不能把 catalog 當成另一份獨立證據。
- **逐筆 metadata**：同一 source_run_id 和 source_url 各出現 1,343 次；單計超出首份的 value，就分別約 46,970 與 21,472 tokens。相同 retrieved_at 依 3 個 page 重複 470／458／415 次。execution_origin.run_id 也重複同一 run UUID；snapshot／call／pointer 同時用於 records、group、coverage、rankings。來源追溯必要，但不等於每次都要完整展開共享字串。
- **Schema**：相同 6,705 個 evidence ID enum，在 ContentAnnotation、DirectLink、ScopedMaterialGap 內各序列化一次；每份約 45,828 tokens，三份合計約 137,484，幾乎占滿 140,448-token schema。這是 wire schema 重複，並非新原生資料。
- **Coverage**：`query_context.execution_coverage` 與頂層 `execution_coverage` 完全相同，確實送了兩份。純離線刪除其中一個相同副本的反事實序列化為 **2,055,656 tokens**，只減 72,636；證明它是可去重項，但單修這一項仍不夠。此反事實沒有改 production 或實際執行封包。
- **排序**：Python 已完成排序，但封包再次送 median、tissue 名稱／ID、source_ref、pointer、position、每個 cell-type/QC scope。這些大多能回指既有 records；若只需保留既定順序與依據，可供模型引用 record 索引／既有 ID，無須再展開相同 value 和名稱。此處仍只是候選做法。

## Coverage：全 run 與當前群組

目前只有 3 個 baseline page coverage entry，合計 1,460 筆，不是每個 organizer group 一筆。每個 page 混有多個 source／datatype，故最大群組與三個 entry 都有交集；「entry 是否與本群相交」的過濾完全不會減量，而「entry 全部 records 都屬本群」則會全部刪掉。兩種簡單過濾都不足以代表正確的 group view。

| 當前群組筆數 | 全 run 筆數 | 本群 row-link view tokens | 其他群 row-link view tokens |
| ---: | ---: | ---: | ---: |
| 51 | 1,460 | 2,548 | 66,044 |
| 1,343 | 1,460 | 62,956 | 5,636 |
| 51 | 1,460 | 2,535 | 66,057 |
| 15 | 1,460 | 865 | 67,729 |

上述 view 只是量測 snapshot/pointer arrays 的分解，不是可直接替換的 production contract。全 run coverage list 單份 72,631 standalone tokens；保留全局 collection availability headers／原 counts／field options，而用引用提供 record maps，可能減少重複。只留下當前群組而抹掉其他已收集材料，會重新造成 false-uncollected，不能當作無損解法。

## 最小候選做法（本輪不實作）

1. **直接引用去重**：同一 coverage 只序列化一份；相同 evidence-ID enum 改為共用 `$defs`／`$ref`，保持同一可選集合與 Python 驗證；避免改變模型可引用的來源範圍。
2. **共享 provenance metadata**：以 record-index → 原 snapshot ID／call ID／pointer 的可逆映射及每 run／call 共用 metadata 表，保留完整原始 artifact；每筆只附不同部分。不能把來源 ID 重新綁到不同 run 或 entity。
3. **Catalog 保留引用，減少可重建副本**：native value 只保留一份；unit 以 pointer／field-state／record memberships 回指它。Scalar counts／field inventory 可在 Python 由同一 records 重建；若不逐份送模型，應有重建等價檢查，仍保留 null／false／0／absent 的區分與可見性。不是刪 native 欄位。
4. **供模型使用已算好的排序**：以已排序的 record-index 序列、scope ref、native median pointer 供引用；模型負責整理／限制說明，不必重算排序。若需數值解讀，仍能解參照原值，不能只給無依據的「高表現」標籤。
5. **全局 availability + 局部 record links**：全局 headers 保留已收集／empty／error／truncated 狀態；詳細 row map 與 fields 以同 run 可逆引用提供。這項須核對 coverage-gap/cache reuse contract，不能直接刪其他群組。

這些候選降低的是 wire redundancy，保存原始證據與每次展開所有副本是不同決策。尚未實作或證明合併後能 fit；原生 raw array 單獨仍約 **514,444 tokens**，超過文件原生 262,144、低於延伸 1,048,576。hosted 實際上限仍未確認，因此不能宣稱做上述去重就一定能跑。截斷／抽樣／只保留 top-k 是有損改變，新增 batching／多階段模型是架構或呼叫行為變更，均另列、不可默認。

## Q4 truth table 與語意一致性

目前條件是 `association_score > 0.7 AND predicted IS TRUE`；experimental 僅顯示，不參與資格。以下固定 association 已過嚴格 >0.7；unknown 代表 null／缺失：

| Predicted | Experimental co-crystal flag | 目前口袋條件／選入 | 包含式候選 `predicted OR experimental`／選入 |
| --- | --- | --- | --- |
| true | true | true／選入 | true／選入 |
| true | false | true／選入 | true／選入 |
| true | unknown | true／選入 | true／選入 |
| false | true | false／不選 | true／選入 |
| false | false | false／不選 | false／不選 |
| false | unknown | false／不選 | unknown／不選 |
| unknown | true | unknown／不選 | true／選入 |
| unknown | false | unknown／不選 | unknown／不選 |
| unknown | unknown | unknown／不選 | unknown／不選 |

**目前會漏掉 experimental=true 且 predicted=false／unknown 的兩種組合。** 使用者說「納入來源明示的預測口袋，與實驗結構證據分開標示」，通常是擴增可接受的證據種類並保留標記區別；predicted-only 反而把原有實驗候選排除，與此包含式解讀不完整一致。這是一項實作範圍落差，不能因另欄顯示 experimental 就當作已納入選取。

最小候選是保留 association >0.7 AND，口袋資格允許來源明示預測或來源實驗結構旗標，輸出仍分開標示兩種 evidence。`Structure with Ligand` 只表示來源 co-crystal flag，不等於已核定座標／口袋幾何，也不能讓 Approved Drug 等旗標自動合格。是否採此來源旗標為實驗分支，仍由統籌依已授權範圍判斷；本輪未改 predicate、未跑來源。

保存 native 例子 KRAS、POLE、POLD1 都是 experimental true／predicted false；它們的 association 分別約 0.5292／0.4869／0.4859，均未過 >0.7。因此這批保存 top10 在兩種 predicate 下仍都是空集合，但不能因此認定一般 predicate 正確。新鮮資料的實際影響未知。

## 稽核資料

`outputs/gtc_packet_diagnostic_20261110/`：`q6_message_breakdown.json`、`largest_group_actual_messages.json`、`coverage_local_vs_global.json`、`q4_truth_table.json`、`verification.json`。保留前輪結果，不覆寫歷史判準或分數。production hashes 與凍結版本完全相同；本輪無網路、下載、模型或原題執行。
