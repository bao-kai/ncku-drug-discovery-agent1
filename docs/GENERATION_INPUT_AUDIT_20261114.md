# 首次生成輸入診斷與離線對照

已分別整理 Planner 和 Organizer 的生成指令。這次只改生成文字，未改 operation、schema、資料封包、驗收器、修補權限或模型參數。固定輸入已組裝成三組。實際首次生成成功率仍待對照實測。

## 歷史請求與現況

| 保存案例 | 原次實際輸入與失敗 | 現況及歸因 |
|---|---|---|
| Q4 首次 Planner | `outputs/gtc_remaining_q3_q6_20261109/q4_initial/planner_call_1.input.json` 保存 system、Manifest JSON schema、原題、operation catalog 及 runtime bindings。回覆把嚴格門檻與口袋交集寫在 criteria，只有 discovery、tractability、rank。 | 當時沒有對應的 runtime filter 綁定。現行有 strict gt、兩個口袋旗標和限定範圍，已補驗收。舊結果兼有能力缺口和把文字當可執行承接，不能歸為模型在現行清楚契約下仍漏掉。 |
| Q6 首次 Planner | 同目錄 `q6_initial/planner_call_1.input.json`。實際首次提出未支援的 expression，沒有漏寫該意圖。後續有刪除 proposal 和空 patch 的失敗。 | 現行 expression 已接通。另存已確認的同來源、測量方法及單位內相對排序版本。安全性搜尋仍提供候選。未測模型是否能在現行契約下完整保留兩項需求。 |
| Q4 較早 Organizer 空集 | `outputs/gtc_phase1_q4_q6_20261110/q4_saved_group/actual_request.json` 保存真正送出的 system、schema、native packet。回覆把已取回範圍零符合寫成缺口。 | 當時本機組裝拒絕全空 claims/flags。現行經來源重算才有 `allow_empty_response`，舊輸出仍是歷史紀錄。不能單由該回覆認定模型本來可以合法輸出空集合。 |
| Q4 新實跑 CDKN2A | `outputs/gtc_q4_empty_result_fix_20261110/fresh_q4/model_call_5.request.json` 為失敗群。舊 schema 共用 evidence enum，E6 metadata 可被放入 annotation，但驗證器只接受 native。原回覆選了 E6 並被拒。 | schema 已在早前修正。當時的文字已有 native passages/fields 提示，但與 enum 合用時衝突。此次將 raw_record／metadata 的選擇界線放在引用指令旁。尚無修正後實際模型結果。 |
| Q4 新實跑 bounded empty | 同 run `model_call_3.request.json` 為另組；已明示 `allow_empty_response`，回覆引用原生欄位且通過引用。POLD1 另組即使已有零符合契約，仍提完整集合缺口並引起快取重整。 | 限定資料範圍與合法空回覆當時已明示。截斷本身與具體缺欄位混寫是生成錯誤之一，但舊提示同時說本組 missing 和全輪 availability，不能確定清晰度對失敗的貢獻。原次完整流程仍 **1087.856 秒、未完成**。 |

實際檔案重建到 messages 的 system、user 與內嵌 schema。保存的請求沒有額外 tool definitions，operation/source 契約在文字中。原端點服務的 chat framing 未保存，token 計量不能重建。Q3 與 Q2 保留樣本用現行入口重組，不把重組材料當原次實際傳輸。歷史原檔、模型回覆及修補紀錄保留。

## 修改與依據

| 修改 | 依據 |
|---|---|
| Planner 把要求直接連到 refs、操作、上游及可執行 controls。背景另走其資料分支，後續結果沿用已篩集合 | 保存 Q4 用 criteria 聲稱交集，實際 rank 沒有篩選依賴。第三階段的錯病種反例證明只看 predicate 有誤。沿用現有資料流及驗收。 |
| Planner 以 operation 的來源映射為準，聚合只使用文件化方法。註冊方法已決定 join、assign 和 unknown，不要求模型另發明 aggregation 鍵 | 舊 system 的一般 aggregation 指令與 runtime 的固定 `source_evidence_inventory_v1` 契約衝突。來源例示曾列出 ChEMBL assays/bioactivity，但執行模式只接現有狹義路徑。 |
| Ranking 允許 operation 文件化的 native output。門檻指令只說沿用用戶指定的值，不再用固定 0.7 當預設形狀範例 | Q6 原生表現量的 rank 和 retrieval 在同一操作。通用 system 只說上游，與實際執行不同。數值和算子仍依既有來源與使用者指定。 |
| Planner 把未綁定需要保留成 proposal，完成條件記第一頁與候選限制 | Q6 的修補曾試圖刪除未支援需求。top 10、20 和候選既是 runtime 契約。 |
| Organizer 改以 scope 內的具體原生缺口為條件，統一說明 current group、run-wide availability、coverage locator 和 follow-up | 舊 `PROMPT` 說找本輸入缺失，packet 又告知本組看不到不代表未取。使用既有 coverage、cache 與單輪補查，保留 null/false/zero/absent 和 source error。 |
| Organizer 將原生 annotation 引用與 metadata 分開。合併空集指令並保留 `allow_empty_response` 前提 | 保存 E6 失敗及早期零筆假缺口。schema 和 validator 已能區分，這次只改善生成端提示。 |

Planner 的主要重複是 system 的通用能力說明與 user 的 runtime 綁定、catalog 中每個操作和來源表重複操作 ID。保留後者兩份的各自功能。Organizer 的主要重複是通用 missing 說明與 scope 補充，以及 input 資料中可重現的 filter 結論。保留資料、coverage、schema 和 evidence 校對資訊，只整理重複說明。

## 三組固定輸入

目錄 `outputs/generation_input_audit_20261114/` 下的 `baseline/`、`improved/`、`improved_with_example/` 各 9 份。前兩組由各自快照中的實際入口輔以本機 recorder 生成，未呼叫模型。Planner 5 份、Organizer 4 份。每案例有 prompt diff。Organizer 三組的 user packet 逐字一致，schema 一致。Planner schema 也一致。第三組各加一個獨立示例，Planner 是不同實體的嚴格門檻資料流，Organizer 是有界空集合的縮略示例。生產 few-shot 預設仍為 off。沒有用保留案例寫示例。

| 案例 | 原請求 | 現行基準 | 整理後 | 整理後＋例 |
|---|---:|---:|---:|---:|
| Planner Q4 原題 | 5,814 | 7,066 | 7,094 | 7,715 |
| Planner Q4 含確認 | — | 7,628 | 7,656 | 8,277 |
| Planner Q6 原題 | 5,824 | 7,076 | 7,104 | 7,725 |
| Planner Q6 含確認 | — | 7,264 | 7,292 | 7,913 |
| Planner Q3 文獻保留 | — | 7,074 | 7,102 | 7,723 |
| Organizer metadata | 21,218 | 21,264 | 20,991 | 21,130 |
| Organizer 較早空集合 | 18,970 | 21,111 | 20,838 | 20,977 |
| Organizer 同次 bounded empty | 21,295 | 21,341 | 21,068 | 21,207 |
| Organizer Q2 藥物材料保留 | — | 35,191 | 34,918 | 35,057 |

內容 token 以既有本機 tokenizer 計。完整 UTF-8 bytes、system prose/schema 和 user 分段見 `sizes.json`。各段獨立編碼的分段值只是診斷用途。未含 framing 或輸出，也不是服務 usage。Planner 此次淨增 28 個本機 token，Organizer 淨減 273；目標是降低歧義。

## 實測設計（目前暫停）

開發集合為 Q4/Q6 Planner（各原文與確認版本）及 3 份 Q4 Organizer。保留集合為 Q3 Planner 與 Q2 Organizer。所有同題變體在同組，這些保存題的研究結果已為團隊知悉，保留組只能做窄範圍轉移檢查。Q3 無本次確認，檢查是否保留異構型文獻主題及未解 scope；Q2 organizer 使用第一組同 run 保存藥物資料，檢查候選與實際證據、藥物與疾病範圍。保留集合在核定指標及提示後才送。

每組每包規劃一次首輸出。開發組 21 次，保留組 6 次，兩組合計上限 27 次（Planner 15、Organizer 12）。待實測重啟時，入口須明示 `--send development` 或 `--send retained`，各保存至獨立目錄。`--send` 單獨使用會被拒絕。先評開發結果，再決定是否執行保留組，無自動跨組或重複呼叫。固定比較條件沿用 `nvidia/nemotron-3-ultra-550b-a55b`、temperature 1、top_p 0.95、max_tokens 16384、thinking true、stream true。來源呼叫設計為零。

Planner 首輸出逐項核對原意／確認、明示實體、操作及其來源是否可用、篩選／排序／依賴、是否誠實保留能力缺口。Organizer 核對引用是否為來源可重建、annotation scope、本組與全輪可用性、合法零結果是否被冒稱缺料，以及具體缺口是否保留。以工程標註與人工原生欄位核對為主，Python 是部分結構證據。保留不可判及未收資料，實際生醫充分性另審。

先存並獨立評首輸出，格式失敗也保留。修補結果另列。每次記到回應保存的 wall time、finish reason、本機輸入估值，以及串流實際回傳的 usage。服務未回傳時保存 `null`，未新增 stream 參數。一次性結果僅供探索，不能建立穩定改善結論。

九案評分依據已凍結於 `scoring/first_output_rubric.md`，附 SHA-256 與案例清單。僅供評分端，未放入任何請求。Q4 未澄清版不預設 inclusive，Q6 依有無相對排序確認分別判定。同題變體仍按家族計。Q4 三份 Organizer 都屬有界空集家族。空集合示例可能讓非空案漏選，需用既有 Q2 非空對照核查 KRAS–PDAC 關聯、候選藥物與各自疾病範圍，不能把格式合法的空輸出當成功。

完整離線回歸 **506 passed / 10.09 s**。驗證了 9 組輸入可在正常入口組裝、前後 schema 不變、Organizer packet 三組完全相同、Planner 示例通過既有契約，以及歷史請求的 group 同一性。前版 `4f9ae9284eaebc05dc363e936e71492f65df55c6834464fc58311173de1ff862`，修訂版 `cc6b175eb4715b2e4a860bad9c120be5d07309f14d06fd2480bf6396074cb14c`。本輪模型、來源 API 呼叫均為零。

驗收收尾版本 `1f4d77d2e9a538466e8bf0422c4e8f8e188189b3780d35f4ceaf793ea0a5da5c`。NIM 串流用量測試 **13 passed**，涵蓋帶 choice、獨立 usage chunk、未回報三種情況。核對 27 份 request 雜湊、分組及評分檔隔離均吻合。重新檢視目前文字對照，既有改動已涵蓋已知的聚合、排名、引用和空集衝突，收尾保留原提示及請求內容。這些檢查證明契約和記錄路徑吻合。模型是否更完整、是否漏選非空資料、服務是否實際回傳用量，仍待日後實測。Reviewer 暫停，few-shot 生產預設仍關閉。
