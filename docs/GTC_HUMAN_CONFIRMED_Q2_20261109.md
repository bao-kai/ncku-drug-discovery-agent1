# 人工確認研究範圍後的獨立 Q2 流程測試（2026-11-09）

後續依使用者新授權，Q3～Q6 已用同一程式版本、各自新 run 實測，沒有沿用本題
人工確認。四題結果及跨版本六題表見 `docs/GTC_REMAINING_FOUR_20261109.md`。
以下仍保留本次 Q2 的獨立條件／結果，不重計為單一受控六題批次。

本輪原題完整保留：

> 有哪些現有藥物可能對胰臟癌有效?依據是它們的標的與 PDAC 的關聯。

統籌先明確詢問「Q2整題都指PDAC（胰臟導管腺癌），包括前面的胰臟癌，沿用來源已確認
MONDO_0005184（A），或較廣胰臟癌範圍（B）？」使用者回答 **A**。
本輪因此採 `approval_basis=explicit_user_scope_confirmation`，將本題的「胰臟癌」與
「PDAC」都綁定至 pancreatic ductal adenocarcinoma / MONDO_0005184。

這是人工確認本次研究範圍，不是來源中文同義證明。模型仍產生 Plan，來源仍重新
查驗原生 ID／名稱。這不是 blind 六題的重新計分，也不是自動跨語言方法已通過。
既有 frozen 科學判準與歷史結果保留。沒有部分成功分支交付、海報、Qwen 或其他五題。

## 最小泛用傳遞與權限邊界

檢查原機制後，Planner 只有清除未驗證 ID 的流程，沒有可用的人工 scope context
介面。因此新增 `human_entity_context.py`，並接至 `run_query`、Planner、Executor 與
organization preparation。沒有手寫 Plan、刪除中文步驟或在生產 prompt 加入題目例子。

- caller 提供原題、確認問題／回答、approval_basis、已確認 entity 的 literal mentions、
  ID 及應核對的來源名稱。這些人工記錄不由模型產生，不放入全域字典／cache。
- `run_query` 建立全新 UUID，將 context 綁定原題／該 run；保存獨立
  `human_confirmed_context.json`。模型同時收到原題與確認上下文，原題不改英文。
- Python 檢查 context 的原文提及、相互矛盾的確認，以及 Plan 的衝突 ID／名稱／類型。
  model raw output 單獨保留；清除未驗證模型身份後，僅對 exact confirmed mention
  綁定 human-confirmed ID，resolution_status 仍為 unresolved，直到 Executor 查來源。
- 相同人確認範圍若被模型拆成不同 literal entities，分別套用同一確認，不刪除分支。
  其他未確認提及依既有解析路徑，不靠相鄰 disease、entity_ref 名稱或英文候選套 ID。
- Executor 仍發出來源請求，比對 native ID 與預期 native name。不符就 error，不能
  以使用者提供 ID 免除驗證。結果的 human_scope 與 source_identity 證據分開保存。
- organizer 也收到同一 run 的人工 context 與成功來源身份紀錄。原題／run 不符即拒絕。
  `run_query` 對任何必要取證步驟失敗提早返回的行為不變。

生產差異限五檔：human_entity_context.py、natural_language_planner.py、
agent1_workflow.py、plan_execution.py、execution_organization.py。另有測試與一次性
runner／唯讀稽核腳本。實測期間不改生產碼。

## 離線檢查

**395 passed / 7.71 秒**，新增 10 個案例。驗證了確認限定原題／run、同 scope 拆分
不刪步驟、矛盾確認或模型錯 ID 拒絕、native ID／名稱不符阻擋、多疾病不串綁、
未確認疾病保留原查詢，以及同題不帶 context 時仍 unresolved（包括重用 Executor）。
另驗證原題與確認紀錄傳入整理流程。這些是離線實作測試，不是模型語意能力、
自動跨語言解析或研究品質驗收證據。

## 執行結果

**指定的有界工程流程已完成，最終狀態 references_validated。** 本次未觀察到 scope
綁定、原生身份、run 隔離、原始材料完整性或來源欄位／引用重建的重大錯誤。
此判定限於本次人工確認後的單次執行及上述檢查，不是完整語意／研究品質驗收。
11 個群組的研究 verification 仍全部是 **needs_review**。

| 階段 | 實際狀態 | 呼叫與時間 |
| --- | --- | --- |
| Planner | 首次通過，無 internal repair | 1 NIM；171.934 秒 |
| 取證 | 6/6 steps success，execution completed | 34 source wrappers：32 Open Targets、2 ChEMBL；86.418 秒 |
| 初次整理 | 11/11 groups references_validated | 11 NIM |
| 一輪補查 | one_round_finished；同 run 快取重用 | 5 already_collected requests、3 unmapped；0 新來源呼叫 |
| 受影響群組重整 | 3 組完成，仍通過引用驗證 | 3 NIM；POLE 83.234 秒、CDH11 50.969 秒、TUBA1C 71.406 秒 |
| 整理＋補查合計 | references_validated；11 組研究品質 needs_review | 14 NIM；1094.176 秒（模型串流合計 1090.593 秒） |
| 唯一 workflow 總計 | 原題、人工確認、模型 Plan、來源與整理均保存 | **15 NIM、34 source wrappers、1352.990 秒（22 分 33 秒）** |

SDK max_retries=0，既有 Planner 上限四次、補查上限一輪；沒有第二個 workflow。
來源 wrapper 計數不等於 adapter 內部 HTTP retry 次數，production wrapper 未記錄
token usage，故不推估 token／費用。程式 hashes 前後一致，且收尾檔案與凍結版本一致。

本次 run_id：`b45942ff-559f-4058-9e76-8ce0bf9db0ad`。模型產生一個 literal mention
「胰臟癌」的 disease entity 與六步 Plan，Python 依本次人工 context 綁定 ID，沒有
手寫或刪步驟。來源首次新查詢實際返回
`MONDO_0005184 / pancreatic ductal adenocarcinoma`，獨立於人工確認紀錄。
後續同題 context 重用新增 POLE 29、CDH11 9、TUBA1C 29 個 context snapshot
成員（彼此可重疊），來源 records 仍為原來 183 筆，沒有新網路取證。

全部 34 個來源回應保存 raw_response；183 筆 prepared records 的 source-integrity
檢查通過。最終 11 組沒有 automated_checks 或 source_checks failure；這些檢查驗證
引用與選定來源值，不判定科學充分性／gap 敘述一定正確。

## 材料與品質判讀邊界

本次來源實際返回前 10／7656 個標的，143 筆 Open Targets 藥物列、136 個不同
native drug IDs，10 個 target drug packets 中 7 個非空。它們跨多種來源適應症，
不是 136 個 PDAC 有效或已批准藥物。exact MONDO_0005184 indication 出現於 12 筆
藥物列；適應症存在與藥物最高 clinical stage 仍不能證明 PDAC 專屬療效／試驗階段。
原始 diseases 陣列中的 null 也保留，不能當作已知沒有適應症。ChEMBL 仍是成分／
target mapping 背景，不能升格為已確認的單蛋白 binding。詳見 native_inventory_audit.json。

保存輸入隔離檢查：183 筆 prepared records 全屬本次 run，原題未改，context run ID
一致；輸入無其他五題全文，與已檢查的先前 Q1 fresh／coverage-only run 無 snapshot
交集。這是本次保存輸入及 provenance 的證據，不代表模型語意能力驗收。

引用與原生欄位重建可以驗證數值／位置；review_flags 的必要性、跨群組範圍與研究
充分性仍須人工審查。例如初次 POLE 群組的旗標提到「僅 GEMCITABINE」有 PDAC
適應症；該群組原生列還分列 GEMCITABINE HYDROCHLORIDE。若意指活性成分家族，
需明說合併層級；不能逕將該句讀為全題或 native drug ID 層級的窮盡結論。
「截斷 ChEMBL 不影響本標的」也不是由引用位置驗證就能成立的完整性判斷。
保留原始旗標，不事後改寫模型輸出或新增 API 來補成品質成功。

初次 8 個 review flags，重整後最終 3 個都在 TUBA1C 群組：association collection
10/7656 截斷、ChEMBL mechanism collection 20/126 截斷，以及其他九個標的的藥物／
tractability 位於其他 packet 的局部範圍限制。前兩項為 typed coverage 待審，第三項
unmapped。第二項寫到未取得的「針對 TUBA1C 等」機制紀錄，但未返回的紀錄無法由
總筆數證明 target 分配；不能把這種歸屬推論提升成已證實的來源事實。

POLE 的 3 個與 CDH11 的 2 個初次旗標在重整後未再輸出，**不等於五個科學缺口
已解決**：沒有新來源資料，initial_groups／initial_coverage_decisions／原 unmapped
requests 都保留。原 3 個 unmapped 分別涉及 POLE 的 PDAC 專屬臨床階段敘述、CDH11
空藥物結果，以及 CDKN2A／SMAD4／CDH11 三個空藥物結果。空結果與臨床階段不確定性
仍存在；旗標消失不能代替來源證據，也不能計為已補齊或研究品質成功。

本次完成的是使用者人工選定研究範圍後的完整有界工作流。自動跨語言 scope 接受
依據的原限制沒有因此解決；不重計 blind 六題、不宣稱一般穩定性或所有 gap 都正確。
本輪到此收尾，不追加 API、規則、其他題或 partial delivery。

產物：`outputs/gtc_human_confirmed_q2_20261109/`。configuration.json 保存人工確認、
模型參數與版本 hashes；q2_initial/ 保存原始模型輸入／輸出、Plan、人工 context、
execution 原生回應、organization 與補查；另有 production_changes.diff、
verification.json、test_human_entity_context.snapshot.txt、metrics.json、
native_inventory_audit.json、isolation_audit.json、review_closeout.json。
