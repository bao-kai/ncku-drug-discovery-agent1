# 第三階段：原題需求與執行範圍檢查

本階段使用現有 QueryManifestV2、operation table、規則和修補流程。每項判定保存原題片段或確認回覆、狀態、可定位的 step、問題與修正方向。Planner 診斷、workflow summary 和 executor 預檢均可追溯。覆蓋判定只讀可執行欄位、明示 refs 和依賴，模型自填的目標、步驟描述和 completion criteria 不計入。

| 保存證據 | 修改前重現 | 修改後離線結果 |
|---|---|---|
| `outputs/gtc_remaining_q3_q6_20261109/q4_initial/plan.json` | 只有 discovery、tractability 和 rank，條件留在文字，舊規則通過。 | 無 strict gt 及澄清所要求的 inclusive pocket 篩選，預檢阻擋且 0 calls。已有資料來源和能力可在既有 repair scope 加 `filter_targets`，再將 rank 接到選擇結果。 |
| `outputs/gtc_q4_empty_result_fix_20261110/fresh_q4/workflow/plan.json` | 保存實跑 Plan 有 strict gt、inclusive pocket 和 rank。 | 保存 Plan 承接兩條件，串接兩個 filter 的等價版本也通過。繞過 filter 的 rank 判違反。原次實跑仍是 1087.856 秒、未完成，後續 Organizer 離線修正維持原紀錄。 |
| `outputs/gtc_remaining_q3_q6_20261109/q6_initial/planner.report.json` | 首次候選提出當時未接的 expression。既有防刪除拒絕修補；從保存候選離線移除 proposal 及相依邊後，舊規則會接受該缺需求 Plan 當首次輸入。 | 首次遺漏也判違反。現行可用原生表現量 operation，需承接明示標的。使用者確認的同來源、方法、單位內相對排序對到降冪 `expression_median`，不同方法依 native scope 分開。模擬 full rewrite 刪除排序被拒絕。 |

## 判定邊界

- **已承接**只指該明示子要求有對應執行結構。支援明確列舉／篩選句中直接寫出的關聯分數 strict gt，接受已註冊分數別名及相同數值表示。Q4 澄清使用原生 inclusive pocket predicate，預測與有配體結構仍由現有輸出分欄保存。可比對同一 filter 中的 AND，或同一依賴鏈的 AND。
- **確定違反**包括明示門檻未落在 filter、數值錯、rank 繞開篩選、明示的組織表現取證未承接、確認範圍只保留無關 resolver 卻改查另一病種，以及可直接辨識的比較對象或明示標籤的 isoform 未進入查詢。字面文獻仍可用原 topic，無需強制 gene ID。
- **目前不支援**包括單一明確要求的非 strict gt 關聯分數門檻、原生 isoform 解析，以及已識別的完整清單要求與現有第一頁／候選來源的落差。明確非支援的運算子不縮成 gt 而通過。其他來源範圍和 isoform 缺口留在結果，允許既有可用的候選材料查詢。
- **無法確定**包括一般 OR、否定、複合數量與未支援的自然語言、候選是否有已確認證據及任何未辨識的原題語意。這些情境保留待確認，不把任意未知問題都阻擋。比較對象的檢查只證明可辨識的兩者被帶入取證，未判定比較維度、分母或證據充分性。

這是有限字面辨識。分數只處理可定位的關聯分數和明列數值，其他欄位或多組條件可能需要人工核對。澄清只對保存格式中可確定的口袋與相對排序語句做可執行判定，任意澄清文字沒有通用編譯。裸符號和點號不足以建立變異／異構型身份。明示 scope 比對無法代替來源驗證，也無法從名稱推論兩個病種的生醫上下位關係。完整 Q6、生醫風險解讀、Q3/Q5 異構型證據與比較分母仍待驗收。絕對高表現門檻不在本階段範圍。

## 驗證與版本

### 統籌反例修正

初版通過 494 項測試後，統籌另重現三個未涵蓋的錯誤：否定句被當成必要取證、背景病種的 filter 被當成主要病種的門檻，以及背景 rank 阻擋正確的主要分支。這些反例已納入回歸。

- 表現、比較及異構型先核對句段是否符合有限的肯定請求形式。否定、引用、條件及無法分辨語氣的提及記為「無法確定」。這是保守的字面辨識。修飾語作用域跨句時，可能連同其他確實需要的內容一起留待審核。
- 關聯分數和口袋條件先綁同一請求句段內可辨識的唯一疾病，再核對 filter 的 association provider 依賴。背景病種不能滿足主要病種門檻，兩病種各自的 filter 也不能合成 AND。無法分離病種或混合排名範圍時，保留「無法確定」。
- 只檢查消耗該病種資料且未明示偏向其他病種的 rank。獨立背景 rank 可與主要分支並存。真實保存的 Q4、Q6 與合法串接 filter 的回歸均保留。

修正後完整離線回歸 **506 passed / 10.51 s**。結果見 `tests.review_fixes.xml`，逐檔快照見 `review_fixes/manifest.json`，版本為 `4f9ae9284eaebc05dc363e936e71492f65df55c6834464fc58311173de1ff862`。此次仍為離線驗證。

### 初版紀錄

完整離線回歸 **494 passed / 11.64 s**，包含 11 個新案例：保存 Plan、非 0.7 數值及邊界算子、否定與 OR、替換疾病、漏比較對象、完整清單與異構型缺口、文獻原詞，以及修補遺失澄清。保存真實 Plan 搭配離線測試，不計為新模型成功。來源 API 與模型呼叫均為零。

生產檔案為 `plan_requirements.py`、`operation_rules.py`、`natural_language_planner.py`、`plan_execution.py`、`agent1_workflow.py`。測試為 `tests/test_plan_requirements.py`。前後 source SHA-256、快照及 `tests.xml` 保存於 `outputs/gtc_requirement_audit_20261114/`。

- Before `7d8ac9bfe907ed7749d4709e0d2610fe7f77bb38077512b9f655c6a534fec60f`
- After `cdca07176d05f73669dbf3566b9df28f4ca15d26e447a93f24027555f4d51b07`
