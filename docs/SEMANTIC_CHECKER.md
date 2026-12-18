# 模型初查與來源複核（方案 A，已移出預設流程）

2026-11-06：依使用者要求，預設入口已移除額外模型初查的 import 與呼叫。
現在只執行「整理模型一次 → Python 檢查 → 待來源複核」。metadata scope
修正、實驗程式與歷史輸出保留；不新增開關，也不自動呼叫實驗查驗器。
下文保留方案 A 的實驗設計與失敗結果，並非目前預設行為。

## 原方案 A 實驗流程

```text
保存的原始證據與來源 metadata
  → 整理模型：claims / review_flags
  → Python：格式、引用、對象、筆數檢查
  → 另一次模型呼叫：逐項查驗敘述是否受來源支持
  → 模型初查報告
  → 展示案例逐項來源複核
```

目前整理與初查沿用同一個 NVIDIA NIM 模型，但使用不同任務與獨立訊息。
這不是模型權重上的獨立性，不能假設兩次呼叫的錯誤不相關。
初查不接收整理時的 reasoning，也不接收人工審查答案；保存的
`request_messages` 可供檢查這點。

原方案 A 曾在第一組整理後追加一次初查，現已撤回該預設呼叫。
目前 `run_nim_evidence.py` 仍讀取 v3 準備檔，只呼叫整理模型一次，
保存原始回應與 Python 查驗報告，不自動改寫或剪枝。

```powershell
.venv\Scripts\python.exe evidence_preparation.py `
  --evidence outputs/agent1_APP_full_evidence.json `
  --followup outputs/evidence_followup/APP_NCT04241068_20261106.json `
  --output outputs/evidence_preparation/APP_ready_for_model_v3_20261106.json

.venv\Scripts\python.exe run_nim_evidence.py
```

## metadata 的正確引用

`snapshot_id` 保留來源快照定位，新增 `reference_scope` 選擇引用文件：

```json
{
  "snapshot_id": "該 run/datasource 的原始證據快照 ID",
  "reference_scope": "collection_metadata",
  "json_pointer": "/collection_warnings/0"
}
```

`raw_record` 引用原生證據欄位；`collection_metadata` 引用該錨點在同一 run、
同一 datasource 的擷取 metadata。找不到或存在多個符合的 collection 時，
不能猜測選用哪一個。既有已保存回應省略 scope 時按原本的 raw_record 解讀。
collection warning 和 null raw warningMessage 仍是兩個不同的值，不會互相替代。

## 初查內容與檢查

初查模型收到本組完整紀錄、相關 context、collection metadata、Python
重算盤點，以及整理模型的最終 claims / review_flags。
每個 `/claims/N` 與 `/review_flags/N` 都必須恰好有一個判斷，包含
supported / unsupported / needs_review、具體原因與來源引用。

檢查涵蓋主句與限定條件：對象、數字、單位、分母、時間、群體、因果與
時間性敘述、來源標註與獨立驗證的區別、某區塊條件是否被套用到整體，
以及聲稱缺少的資訊是否已存在。沒有新增數值品質門檻。

Python 檢查項目覆蓋、重複/多餘路徑、group、引用範圍與欄位是否存在。
初查結果以 candidate_sha256 綁定被審回應，不能直接套用到另一次改寫。
這些機械檢查不保證初查的判斷正確。

## 輸出與完成狀態

- `.json`：原整理回應，完整保留。
- `.semantic.json`：歷史實驗初查的原始文字、reasoning、實際輸入及判斷；預設入口不再產生。
- `.verification.json`：目前預設為 Python 查驗與待來源複核狀態；歷史初查報告另標 model_initial。

即使初查模型全部判 supported，整體仍保持 needs_review，並設定
`source_comparison_pending=true`。模型失敗、截斷或格式不完整時，不把
未審項目升為通過。判 unsupported 的項目會在報告中指出原因，原文不被刪除。
程式成功結束不代表科學真實性或領域專家審查通過。

本輪以既有錯誤做開發回歸：LECANEMAB v1 與 NCT04241068 v2。
人工來源審查只在模型回傳後比較，未送入初查。這不是盲測泛化驗收；
即使找出已知錯誤，也不能估計所有新問題的可靠率。

## 2026-11-06 真實初查結果與複核

| 保存案例 | 初查秒數 | 項目數 | 已確認錯誤 | 初查找出 | 初查漏掉 |
| --- | ---: | ---: | ---: | ---: | ---: |
| LECANEMAB v1 | 448.235 | 10 | 6 | 2 | 4 |
| NCT04241068 v2 | 279.984 | 20 | 2 | 0 | 2 |

這些是本輪已知問題的開發回歸，不是通用準確率或領域專家盲測。
初查與整理使用相同權重；僅分開呼叫並未消除共同錯誤。

LECANEMAB 的初查找出 UNKNOWN 筆數及 score 分布錯誤，但漏掉
Three/four 的限定文字矛盾、非空文獻被當缺漏、已填值欄位列為缺漏，
以及 collection warning 的錯誤引用。部分理由自行使用正確數字或較窄
解釋，卻仍把含錯誤的原始項目判 supported。

NCT04241068 初查把 20 項全部判 supported，漏掉 TEAE 時間性被改成因果
關係，以及某事件門檻被套到整體。對後者，初查理由甚至明確承認有罕見
seriousEvents，卻沒有否決聲稱該資訊缺漏的原句。

結論：初查程式已接通，但這個版本不是可靠的語意裁判，不能取代來源
複核。模型把補查案例全部判支持時，報告仍保持 needs_review，沒有自動
通過。原始工程來源審查的 failed 報告另行保留，未被模型建議覆蓋。

彙總：`outputs/evidence_organization/semantic_checker_evaluation_20261106.json`。
每組保存 `.semantic.json`、`.semantic.verification.json` 與
`.semantic.source_comparison.json`，分別對應模型初查、模型初查報告及
回傳後的逐項來源複核比較。實際 input messages 一併保存，未含人工答案。

完整離線回歸為 212 passed in 4.26 seconds；它驗證資料與程式行為，
不表示語意判斷正確。目前未擴大測試到所有 24 組，也未自動重寫任何
模型敘述。後續需針對漏判原因調整查驗任務或評估不同查驗模型，重新驗收
後才考慮放寬人工複核。
