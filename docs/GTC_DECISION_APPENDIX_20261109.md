# 六題狀態與名稱交接決策附錄（2026-11-09）

本附錄形成階段只有保存資料／Plan 的離線閱讀，沒有生產碼／模型／來源變動。
之後另獲授權的名稱修正與一次獨立 Q2 fresh 見 [後續紀錄](D:/NCKU_Drug_Discovery/docs/GTC_ENTITY_HANDOFF_FIX_20261109.md)，不回寫本表。
舊 0/6 紀錄保留；當前正確總結為：**已確認完整通過 0 題，不能等同 6 題均已證實品質失敗。**

## 六題四態評估

下表對照原指定六題、同一版本的 `gtc_six_diagnostic_20261109_network` fresh 批次，
不是將後續不同版本／單組回放拼成新的六題結果。判準沿用原 frozen_criteria.json。
「通過」僅指該欄有證據支持；「有明確不符合」指已觀察到該欄條件未達；
「待審無法判定」不是已證失敗；「未執行」不得計成該階段品質失敗。

| 題 | 流程 | 材料交付 | 缺口正確性 | 保存證據 |
| --- | --- | --- | --- | --- |
| 1 PDAC 標的 | **通過**：技術流程至引用檢查／限定補查評估結束 | **通過**：凍結 top-10 範圍的原生標的、分數與證據維度；原題科學充分性另審 | **待審無法判定**：P5 的範圍／必要性尚未確立，不強稱 factual falsehood | [summary](D:/NCKU_Drug_Discovery/outputs/gtc_six_diagnostic_20261109_network/q1_initial/summary.json)、[execution](D:/NCKU_Drug_Discovery/outputs/gtc_six_diagnostic_20261109_network/q1_initial/execution.json)、[逐條 P1–P5](D:/NCKU_Drug_Discovery/outputs/gtc_isolation_pdac_audit_20261109/pdac_quality_review.json) |
| 2 藥物／PDAC 關聯 | **有明確不符合**：身份解析阻擋，流程未完成 | **未執行**：主要標的→藥物材料取證／整理未跑；身份候選不等於藥物交付 | **未執行**：沒有 organizer 結果 | [summary](D:/NCKU_Drug_Discovery/outputs/gtc_six_diagnostic_20261109_network/q2_initial/summary.json)、[execution](D:/NCKU_Drug_Discovery/outputs/gtc_six_diagnostic_20261109_network/q2_initial/execution.json) |
| 3 CLDN18.2 證據類型 | **有明確不符合**：疾病與 target 解析阻擋 | **未執行**：題目要求的關聯／證據類型材料與整理未跑 | **未執行** | [summary](D:/NCKU_Drug_Discovery/outputs/gtc_six_diagnostic_20261109_network/q3_initial/summary.json)、[execution](D:/NCKU_Drug_Discovery/outputs/gtc_six_diagnostic_20261109_network/q3_initial/execution.json) |
| 4 分數／口袋篩選 | **有明確不符合**：首次批次修正刪除必要篩選，之後解析亦阻擋 | **未執行**：候選／tractability 主取材及整理未跑；不能從文字承諾推定已篩選 | **未執行** | [Planner 各輪／patch](D:/NCKU_Drug_Discovery/outputs/gtc_six_diagnostic_20261109_network/q4_initial/planner.report.json)、[execution](D:/NCKU_Drug_Discovery/outputs/gtc_six_diagnostic_20261109_network/q4_initial/execution.json) |
| 5 KRAS／CLDN18.2 比較 | **有明確不符合**：修正格式後，疾病／異構型解析仍阻擋 | **未執行**：只有部分身份紀錄，未取得可比較的配對材料與整理 | **未執行** | [summary](D:/NCKU_Drug_Discovery/outputs/gtc_six_diagnostic_20261109_network/q5_initial/summary.json)、[execution](D:/NCKU_Drug_Discovery/outputs/gtc_six_diagnostic_20261109_network/q5_initial/execution.json) |
| 6 安全／正常組織 | **有明確不符合**：首次批次刪除組織要求且 SHP2 解析阻擋 | **未執行**：安全／正常組織主取材與整理未跑 | **未執行** | [Planner 各輪／patch](D:/NCKU_Drug_Discovery/outputs/gtc_six_diagnostic_20261109_network/q6_initial/planner.report.json)、[execution](D:/NCKU_Drug_Discovery/outputs/gtc_six_diagnostic_20261109_network/q6_initial/execution.json) |

流程未完成不自動代表 resolver 保守拒絕是錯誤、程式有 bug 或模型科學答案錯誤。
Q2–Q6 的 organizer 未執行，不能稱「五題整理失敗」。Q1 誠實保留截斷／零筆，
也不單獨構成不符合；其 P5 留作待審，原生材料通過不取代整題品質審核。
後續 run guard、別名／field_id 回放及單組實測各有自己的證據，**沒有改寫本批次**。

## 名稱交接：縮小提案，不先要求新 schema

原題明示兩種用途：「對**胰臟癌**有效」的研究範圍，以及「標的與 **PDAC 的關聯**」
的取證範圍；保留兩者不必先證明它們是完全同義詞。

實際 Plan 證據：[原六題 Q2 initial／repair](D:/NCKU_Drug_Discovery/outputs/gtc_six_diagnostic_20261109_network/q2_initial/planner.report.json)
及 [後續 Q2 initial／repair](D:/NCKU_Drug_Discovery/outputs/gtc_generic_repairs_20261109/alias_q2/q2_initial/planner.report.json)。
兩次 initial 都只有拼接的 `胰臟癌 (PDAC)`，不是原題連續字串；repair 分別只保留
PDAC／中文。後一次 [最終 Plan](D:/NCKU_Drug_Discovery/outputs/gtc_generic_repairs_20261109/alias_q2/q2_initial/plan.json)
的 discover_targets 描述仍是 PDAC，但 entity_refs 指到 mention=中文的同一 entity。
**operation 文字與所引用的 entity 範圍並不一致；entity_ref 的名字本身沒有身份權威。**

| 層次 | 最小交接方式（提案，未實作） | 能證明／不能證明 |
| --- | --- | --- |
| 保存提及 | 沿用 entities：中文與英文各為獨立、unresolved 的 literal mention；不拼接、不因修正而擇一丟棄 | 容器能保存名稱，不保證模型已找全或分對角色 |
| 字面定位 | Python 用所選 literal text 對原題找出全部確切出現位置，保存內部 trace；**不要求模型生成 Unicode offsets** | 唯一出現時可直接定位；不匹配就不能冒充原文。重複且影響操作範圍時才選 Python 產生的 occurrence ID 或維持歧義；不必對每個重複詞新增確認 |
| 操作引用 | 沿用 entity_refs／depends_on：association discovery 引用原題明示 association scope 的 entity；drug 分支依賴這個 discovery，而不是隨文字標籤猜 ID | 能檢查參照與依賴存在；**仍需外部審核模型是否選對原題範圍** |
| 來源身份 | 只對實際操作使用的 mention 做現有 native identity／exact alias 驗證；未參與該操作的原題範圍仍保留 unresolved | PDAC ID 驗證成功只確認 PDAC，不自動確認中文範圍與其等價 |
| 未確認關係 | 不必合併中文／PDAC 才能取得原題明示的 PDAC association 材料；中文適用範圍／外推則明列待審 | 需要中文 entity ID 的操作仍不能用 PDAC 偷代；不能宣稱藥物對整個中文疾病範圍有效 |

在 Q2 示意中，可保留 `e_question_scope: 胰臟癌` 與 `e_association_scope: PDAC`；
必要的 PDAC resolve → discover → target-drug 取證只依賴 e_association_scope。
不為此額外加入無必要的中文解析依賴；若某操作確實需要 e_question_scope 的身份，
就仍標未滿足。原題研究範圍與限制保留，不能把此方案當成整題已回答。

因此修訂先前建議：**目前不必先新增 model-authored source_span／candidate alias 契約**。
先利用既有獨立 entities 與操作參照；Python 的位置 trace 不必成為新的模型輸出欄位。
只有未來確實需要表達額外候選關係、且既有結構不足時，再具體評估契約擴充。
canonical_name 仍不是未驗證搜尋詞；也不建立全題英文縮寫共用池或名稱字典。

## 多疾病合成反例與限制

例：「比較疾病甲的候選藥物（依據與 AAA 的關聯），以及疾病乙的候選藥物（依據與 BBB 的關聯）。」
這是**合成結構例，不是 live 證據**。四個 literal mention 分開保留：甲、AAA、乙、BBB。
甲分支的 association operation 只引用 AAA entity，藥物操作只依賴該分支；乙分支同理
只引用 BBB。各位置由 Python 定位，不把 AAA／BBB 加成每個疾病的 aliases，亦不推定
AAA=甲或 BBB=乙。

若模型錯把甲分支指向 BBB，BBB 即使有合法來源 ID，仍是**操作範圍錯綁**；現有
結構完整性／身份驗證不能證明語意綁定正確。本方案只使名稱與操作關係可保存、
可檢查，不保證模型挑對範圍或完整覆蓋原題；需依既有凍結條件外部審核。
本附錄沒有實作新規則、Manifest 或獨立 LLM 裁判，也沒有新 Qwen／六題 API 測試。
