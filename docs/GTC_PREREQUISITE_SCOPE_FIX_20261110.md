# 必要前置步驟的 repair scope 修正（2026-11-10）

已修正通用 prerequisite 修復權限：finding 指出缺少已登記輸入時，scope 可允許對應 provider，以及受影響 consumer 的依賴／entity refs 修復。全程離線，沒有模型、來源 API 或 fresh 原題執行；不代表 Q3 已完整成功。

## 保存 trace 的重現結果

使用既存 Q3 `planner.report.json` 的第一份 Plan 與第二次失敗 patch，沒有改寫原模型輸出。

| 階段 | 同一份 saved patch 的結果 |
| --- | --- |
| 歷史 scope | 拒絕 `new_step:resolve_disease_pdac/resolve_disease` 與 `upsert_steps:retrieve_datasource_scores_cldn18_2_pdac` |
| 本輪修正前、目前 catalog／executor parity | 仍拒絕新增 `resolve_disease_pdac`；datasource consumer 已可識別 |
| 本輪修正後 | 原 patch 原樣通過 scope；文獻 consumer 仍缺少 native disease 上游 |
| 額外明示的離線 dependency patch | 將文獻 consumer 連到同一 resolver，scope 與結構規則均通過 |

最後一列是離線補丁驗證，不是模型自己修好或實際來源成功。CLDN18.2 身分未因此確認；模型不必要地選擇資料庫 join 的問題也未解決。

## 修改與界線

僅修改 `operation_rules.py`、`execution_capabilities.py`、`natural_language_planner.py` 三個 production 檔案。規則提供結構化 missing capability／entity refs，planner 從 `OPERATION_TABLE` 的必要輸入、輸出與 executable 狀態推導 `input_repairs`。沒有 CLDN18.2 特例或新模型階段。

權限綁定 consumer、缺少的 capability 與原 entity scope。consumer 保留原 operation、來源、filter、輸出與既有依賴；新 provider 必須服務該缺口，前置要求須由既有 ancestor 滿足。同 scope 已有 provider 時重用，拒絕重複、未連接、錯 entity、跨分支依賴與無關 operation。多實體缺口必須全部覆蓋，不能只補其中一個。舊 persisted scope 不自動取得新權限；不允許任意刪除必要 consumer、新增 entity 或放寬全域排序。

## 驗證與版本

- 新增 18 個離線回歸案例，含保存 trace、FakeAgent transport、target／disease 對稱案例、同 operation 不同 entity、既有 provider 重用與多實體反例。
- 完整測試：`python -m pytest tests -q --basetemp=tmp/pytest_prerequisite_scope_full_1`，**429 passed / 8.15s**。
- production source SHA256：`0ca715eaff75fad398b52b64e5a045fca246bd6bf6b6f9e5815b854078bee652`。
- 實際模型呼叫 0、來源呼叫 0、fresh 原題 0。

原 frozen live 結果與歷史評分保留，不重新評定。Q4 pocket 與 Q6 high-expression 語意不變；本輪未處理海報。

稽核資料位於 `outputs/gtc_prerequisite_scope_fix_20261110/`：`before.json` 保存修正前重現；`final.json` 為最終 replay；`verification.json` 保存版本與驗證摘要；`production_changes.diff` 與前後 snapshots 保存本輪修改。`after.json` 是中間原型紀錄，不作最終結果依據。
