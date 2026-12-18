# 現有 schema 的名稱交接修正（2026-11-09）

後續另獲授權的新方法「同次 Planner 英文搜尋候選 → 來源身份／範圍驗證」已實作並
做最小解析測試；仍遇原中文範圍無法確認而停止，沒有執行完整 Q2。新結果見
`docs/GTC_CROSSLANGUAGE_CANDIDATES_20261109.md`。以下保留先前修正／停止的歷史，
不是要求再次執行同一迴圈；partial delivery 仍未採用。

**目前狀態：停止此修正／實測迴圈。** 使用者指示「檢討並修正，但如果一直遇到
相似的問題沒有解決就停下」，統籌據此要求收尾。中文跨語言身份缺口持續未解；
有效 PDAC 分支已取證，但全題未完成，organizer 未執行。名稱保存、操作引用與
原生身份驗證的既有泛用修正及全部歷史產物保留。

不追加 prompt／rules／API 批次，不做 partial delivery、不改題、不強刪中文分支。
海報、Qwen 與六題新批次持續停止。以下的部分整理方案僅留作歷史討論，**不是
下一個自動執行步驟，也不能改善完整成功率**。恢復前須先決定具體、可驗證的
新方法及能力範圍，不能只換 prompt 再賭一次。本次收尾沒有新程式變更、測試或
模型／來源呼叫。

短附錄已交付：`docs/GTC_DECISION_APPENDIX_20261109.md`，保留四態評估與原 0/6。
本文件記錄之後另獲授權的最小修正與最多一次 Q2 fresh；不改原題／凍結判準。

## 保存失敗確認的根因

舊 initial system prompt 要求 bilingual／parenthetical aliases 在同一 entity，沒有
區分連續明示同義、非連續共現及不同研究範圍。保存的兩次 Q2 initial 都因此形成
不在原題連續出現的 `胰臟癌 (PDAC)`。此證據支持提示有過度合併／衝突風險，
不是證明模型所有失敗都只由該句造成。

更確定的修復權限問題：保存 repair scope 是 `allow_new_entities=false`、`step_ids=[]`。
修正只能換掉原 entity 的單一 mention，不能拆出第二個 literal entity，也不能重綁
resolve／discover 的 entity_refs。離線以保存 base Plan 與明標手寫 split fixture
回放：舊權限拒絕 `new_entity` 與兩個 step 更新，新權限接受；沒有模型／來源呼叫。
資料在 `outputs/gtc_entity_handoff_fix_20261109/offline_handoff_audit.json`。

## 最小變更

只改 `natural_language_planner.py`：

1. initial／patch 使用同一泛用 entity policy。連續且明示等價的名稱可留一個 entity；
   不因非連續共現、廣義／亞型、括號背景或不同研究角色就合併。每個操作按原題
   scope 引用 actual entity，不由 entity_ref 名稱或描述覆蓋其 mention。
2. 僅在既有 grounding finding 指出的 entity 修正中允許新增 literal entities；原本
   引用該 flagged entity 的步驟，只額外開放 entity_refs／description 更新。沒有
   因此開放 source、operation、ranking、aggregation、depends_on 或無關步驟改寫。
3. repair context 列出 Python 計算的既有 literal occurrences 與受影響操作綁定，
   不要求模型填 offsets，不新增 QueryManifest 欄位。不正確的 entity 仍可刪除，
   沒有「所有 entity 一律不能刪」規則。

新增 entity 仍經既有原題 grounding 與後續 source identity 驗證；無疾病字典、無
PDAC/KRAS/CLDN production few-shot、無新 Manifest／獨立 LLM 裁判。保存提及、
允許重綁不等於語意覆蓋證明；既有 grounding 也不是完整 source-span／語意審查器。
需要外部依原題審核操作是否選對 scope，不能由模型自己宣告已完整回答。

## 離線驗證與 fresh 上限

8 個新回歸通過：不同位置 scope、廣義疾病／亞型、重複名稱（Python 定位）、多疾病
另一分支不可越權、source／dependency 不得順便改、錯抽 entity 仍可刪、共享泛用
政策不含題目生醫 few-shot。mock 測試只證明權限／傳遞，**不是模型能力證據**。
完整既有與新回歸：**375 passed / 10.63 s**。

只啟動原 Q2 一個 fresh `run_query` 批次，最多四次既有 Planner 嘗試、SDK 零 retry、
既有一輪補查；原題不改，不提供 rubric 或手寫 Plan。版本、模型參數、原始輸入／
輸出、失敗、來源／快取與耗時另存 `outputs/gtc_entity_handoff_fix_20261109/fresh_q2/`。
批次期間不改生產碼；完成後再更新結果。沒有六題整批、Qwen 或海報工作。

## 唯一 fresh Q2 的實際結果

**未完整通過：`blocked_at_execution`，不是 organizer 品質失敗。**
總時間 102.653 秒，Planner 51.994 秒（1 次首次生成即通用檢查通過），執行 50.657 秒。
1 次 NIM（串流 51.984 秒）、36 次來源 wrapper（34 Open Targets、2 ChEMBL；呼叫
區間合計 47.153 秒），0 次 organizer／補查。source hashes 前後一致，原題／rubric
使用與 SDK 零 retry 設定不變；沒有第二次批次。

| 環節 | 舊保存結果 | 新 fresh 結果 | 判定／限制 |
| --- | --- | --- | --- |
| 提及保存 | 不合法合併後，repair 擇一留下 PDAC 或中文 | 首次 Plan 分別保留中文與 PDAC，皆 unresolved | 本次模型有觀察到通過；不是一般提及完整性的保證 |
| 操作參照 | 後次 discover 描述 PDAC、實際 ref 指中文 mention | `discover_pdac_targets` 只引用 disease_pdac，依賴 `resolve_pdac` | 本次原題明示 association scope 的綁定通過，沒有合併疾病範圍 |
| 原生身份 | 原六題 PDAC 別名未支援；後次只有中文零候選 | PDAC exact alias → MONDO_0005184；原生 `/synonyms/0/terms/8` 與 call ID 留存 | 來源身份驗證實際通過，不靠模型猜 ID |
| 取證分支 | 因上游身份失敗，未取主要材料 | PDAC discovery、target_drugs、tractability、inventory、ranking 全成功 | 10 個原生標的的材料已取得；不同疾病原題範圍不因此自動等價 |
| 中文範圍 | 未解析 | 獨立 `resolve_pancreatic_cancer` 仍零候選 | 原範圍保持未解析，沒有用 PDAC 身份覆蓋 |
| 整理與最終交付 | 未執行 | 仍未執行 | 現有 run_query 對任一步驟不成功即停止整理；不能當整理模型失敗或完整成功 |

Executor 正確按 depends_on 執行：中文支線失敗沒有阻擋獨立 PDAC 分支，7 steps 中
6 success、1 error；36 個 HTTP adapter wrapper 都取得可保存回應，失敗是中文身份
無法確認，不是原始回應被當成空成功。全題 execution 最後為 incomplete。

新 Plan 仍安排中文解析，且 schema 沒有把它標成「可忽略」。不能私自宣布該失敗
不重要或把總狀態改成 completed。另一方面，`agent1_workflow.run_query` 目前在任何
execution incomplete 時立即 return，未把已有的有效 PDAC 材料送整理；這個
**整體停止交付邊界**與「名稱未送達」是不同問題。本輪不修改該行為、不另起保存
材料的 API 整理批次來補成成功。

待統籌決定的下一步可限定為：是否讓既有 organizer 在有有效獨立材料時產生明示
incomplete 的**部分整理交付**，保留所有失敗步驟與未解析 scope，絕不提升為整題
完成；`organize_execution` 本身已有處理 incomplete execution 的路徑，但 run_query
尚未走到它。這會改變失敗時的交付行為／模型用量，故不自行併入本次純名稱修正。
另一個需要審核的是該中文 lookup 在此題是否必要；不能加特定疾病規則強刪它。

本次無 internal repair，所以新的 repair 拆分權限是離線 transport 證據；真實模型
只觀察到一次 initial Plan 正確保留／引用。沒有相同 prompt 的重複採樣，不宣稱
已證穩定性或因果加速。Open Targets 返回資料包含 136 個 distinct native drug IDs（跨其所報適應症），
**不是 136 個對該疾病有效／已批准藥物**，也不是已整理交付清單。

新 Q2 四態：流程「有明確不符合（整體未完成）」；材料「待審無法判定／部分原始
材料已取、正式整理未執行」；缺口正確性「未執行」。它是新的單題獨立版本紀錄，
不回寫原六題四態表或原 0/6，也不能將未執行 organizer 算成整理失敗。

證據：`fresh_q2/q2_initial/plan.json`、`planner.report.json`、`execution.json`、
`summary.json`，上層 configuration／source_snapshot／batch_results／metrics。
獨立根因回放為 `offline_handoff_audit.json`；修正差異與驗證另存於同輪目錄。
