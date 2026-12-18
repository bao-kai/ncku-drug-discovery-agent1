# 文字檢索共同範圍

試驗、一般文獻、負面文獻及安全候選使用現有 Plan。每一步的 entity_refs 構成共同約束。獨立可回答的子問題各用一步，疾病與標的可以留在同一步。Planner 仍可表達共現問題，Python 不因多實體而拒絕。

ClinicalTrials.gov 保留 condition、intervention、term 搜尋欄位，各欄位內用 AND。Europe PMC 保留原有 AND。試驗安全候選按實體搜尋，沒有安全關鍵字；Europe PMC 安全及負面操作才加對應主題。一般文獻的 description 與 completion criteria 不產生查詢條件。終止操作沿用原有 TERMINATED 狀態。每頁最多 20 的文字檢索上限保留。原生解析與表現量的逐標的批次保留，表現量無首 20 筆上限。

依 [ClinicalTrials.gov 查詢文件](https://clinicaltrials.gov/find-studies/constructing-complex-search-queries) 與 [官方 API](https://clinicaltrials.gov/data-api/api) 的查詢介面，沿用原有欄位並把欄位內的 OR 改為 AND。實際服務若拒絕查詢，沿既有錯誤路徑保存失敗，無 OR 後備。回應仍只是候選。成功結果附共同範圍和來源主題標記，並帶入證據整理上下文。舊產物缺少標記時保持原樣。

完整離線回歸 514 項通過。新測試在 HTTP 邊界攔截參數，驗證獨立步驟、疾病與標的、兩標的共同查詢，另驗證一般文獻描述與負面操作的實際關鍵字。既有單實體、試驗終止及原生批次測試繼續通過。無模型呼叫或資料來源實查。原 Q6 首輸出及其未承接分開檢索的判定保留，改版後仍未實測 Planner。

測試、差異及前後 SHA-256 快照位於 `outputs/text_search_scope_20261115/`。
