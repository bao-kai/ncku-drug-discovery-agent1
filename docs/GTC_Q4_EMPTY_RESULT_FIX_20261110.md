# Q4 有效空集合契約修正與完整計時待執行（2026-11-10）

**泛用修正與離線驗證完成，478 passed / 12.83s；新完整 fresh workflow 被自動審核在啟動前拒絕。** 本輪沒有模型／來源呼叫，尚無可填上海報的完整流程耗時。

## 根因與修正

舊 organizer 組裝要求 claims 與 review_flags 至少一個非空。即使來源成功、確定性filter已評估零筆符合，也會迫使模型把有效空集寫成 missing_material。修正沒有降低 >0.7 或更換原題，也不要求一定造 molecular annotation。

新增小型 assessed_filters 摘要，直接從原 execution 的依賴、來源 inventory 與原 predicate **重算**既有 filter，逐值比對保存結果，保存 evaluated/qualified/unknown/excluded counts、input keys、source call URLs、原result pointer與有界scope。來源失敗、必要值未知、假造零結果或不可重現時不給空回應權限；截斷則保留「只對取回集合」的限制，不當全資料庫不存在。

source_material_v4 允許 claims=[]、review_flags=[]，但僅在來源已驗證的 evaluated_empty 或 excluded background 情境由Python授權，模型不能自行聲稱空集來跳過驗證。非空結果、未判定資料或未評估仍按原契約保留聲明／缺漏。組裝與verification使用同一摘要，舊v2/v3保存輸出維持原契約。

若模型仍把已評估predicate欄位當缺資料，只有 typed coverage證實同一來源欄位在全部已回傳records都已存在，且正是已評估filter input時，才標為 not_required 而不重組/補抓；原flag仍保存。不存在／null／unknown、來源錯誤、其他未指明缺口不套用。沒有新增全域自動停試政策。

封包中的 Q1 是 questions map 內指向本次原題的內部key；外部測試叫Q4不構成錯接。錯誤使用Q4作內部question_id仍拒絕。

## 離線驗證

- 保存Q4原生資料全10群組回放，評估10筆、符合0、unknown0、排除10；完整audit與來源連結保留，空claims/flags合法，補查判定not_needed，0新來源/模型API。這是mock契約驗證，不是fresh成功。
- 9個新案例覆蓋已評估空集、必要值unknown、來源失敗、假造零結果、實際非空、舊空回應拒絕／question key、摘要竄改、已存在predicate欄位不因零結果而補查。
- 完整測試 **478 passed / 12.83s**。最終來源SHA：`b550c044202e051acc7653c108af0413e6230e92e2e81f881dc1e0db6bdb51c6`。執行申請前後hash一致。
- 最終答案renderer由已核實摘要產生使用者可讀條件、counts、預測／共結晶分欄及原始來源連結；不把background變合格，也不宣稱科學／療效驗證通過。

## 新完整 fresh 執行：未開始

使用者在統籌聊天室確認只完成Q4並要求整體執行時間，已透過read_thread核實及保存摘錄。凍結後按正常require_escalated申請一次新流程：Q4原題→Planner→既有來源→整理→補查判定/必要的一輪補查與重整→answer.md保存。

**審核拒絕原因**：一般Q4完成／計時授權未被視為對這次fresh研究輸入及NIM／外部來源目的地的精確資料外送批准。CreateProcess未啟動，沒有改道重試。新run的耗時是N/A，不是0秒，也不能沿用單組49.739秒。需要本測試聊天室直接批准這次新完整流程、原題／澄清與新來源資料送到 `https://integrate.api.nvidia.com/v1/chat/completions`（現有模型／憑證與既有來源API、可能費用）後才可重新走正常審核。

## 海報時間：可審閱的計時規格與資料列

計時腳本已備妥，計時從把事先人確認PDAC scope的原題傳入run_query開始，直到同一run最終answer/checkpoint保存後才停止perf_counter。包含Planner修正、工具/網路等待、整理、補查判定及必要補查/重整；不含修程式、離線測試或等待人工授權。保存UTC與台灣開始/結束時間、總秒數、分秒、完成狀態、版本/模型設定與calls/repairs/followup。若失敗，仍保存停止耗時並明標未完成。僅測一次，不為測量另跑。

| 題目 | 完成狀態 | 總耗時 | 證據 |
| --- | --- | --- | --- |
| Q4（預先確認PDAC，有界top10） | **未執行：審核阻擋** | **N/A** | outputs/gtc_q4_empty_result_fix_20261110/poster_row.json |

目前沒有本輪fresh的最終使用者答案。`verified_saved_replay/answer.md`只示範保存資料的離線有界空答案，**不可填成fresh成果**；本次原題/條件與模型設定均已凍結。

## 範圍與資料

只處理Q4。Q6、Q3/Q5、Qwen和海報檔案未動。歷史失敗/單組結果與來源全部保留。新增完整run數0，新增model/source calls均0。

稽核資料：`outputs/gtc_q4_empty_result_fix_20261110/` 的 frozen_configuration.json、production_changes.diff、verification.json、relayed_authorization.json、execution_attempt_status.json、poster_row.json、verified_saved_replay/與前後快照。待審閱的執行器：`tmp/run_q4_final_once.py`。
