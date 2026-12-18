# 證據查驗基本版

## 查驗範圍

`evidence_verification.py` 產生可追溯報告，檢查已收集的資料與模型措辭。
它不判定生物醫學主張在真實世界是否成立，也不增加模型呼叫或證據評分。

Python 負責：

- 模型結果的來源 run、group、結束狀態與 JSON 格式。
- 來源快照是否存在、ID 是否一致、URL/時間等來源中繼資料是否保留。
- 原紀錄明確列出的 disease/target ID 是否符合分組；缺少 ID 不視為已驗證。
- 實際保存筆數是否符合來源的 fetched count，保留截斷與欄位降階警告。
- 每個 claim/review flag 的引用範圍、JSON Pointer 與原始值。
- 原始逐欄空值盤點與頂層 scalar 值的分布；統計由 Python 計算。

現行 `source_material_v1` 的人工來源比對針對 Python 組裝後的項目，
檢查是否選對研究、指標與時間，引用和各組值是否可回查，
以及缺漏是否指向尚未取得的原始資料。Agent 2 的科學結論不屬於這份驗收。

以下歷史自由敘述格式的語意查驗逐項提供審查決定，使用 `/claims/0` 或 `/review_flags/0`
定位。審查要涵蓋 statement、qualifications、description 與
missing_information，不能只讀主句。

| 決定 | 意義 |
| --- | --- |
| `supported` | 所供來源支持該措辭及限定條件，不等於臨床或科學真實性已證明。 |
| `unsupported` | 有具體錯誤、引用與措辭不符，或敘述超出來源支持範圍。 |
| `needs_review` | 尚未審查、來源不足或需領域判斷；不能自動轉為通過。 |

這是查驗工作狀態，不是新增科學證據分類表。
目前 `codex_source_review` 是對所供來源的工程審查，不冒稱領域專家。
審查決定與理由另存 `.reviews.json`；原始模型回應不被修改。

## 輸出

`run_nim_evidence.py` 每次保存模型結果後，自動產生同名
`.verification.json`，初始語意狀態保持待審。
自動來源/結構檢查失敗時，入口也回傳非零退出碼；完成呼叫的零退出碼
不代表待審語意已通過。

```python
from evidence_verification import SourceSupportReview, verify_evidence_result

report = verify_evidence_result(
    preparation,
    model_result,
    reviews={
        "/claims/0": SourceSupportReview(
            decision="needs_review",
            reason="來源只有文獻 ID，尚未取得文獻內容，無法確認文章結論。",
        ),
    },
    reviewer="審查者名稱",
)
```

報告逐項保留模型措辭、引用位置、Python 擷取的原始值、來源 URL/時間、
支持判斷及理由。非法來源引用不能被一個手填 supported 決定覆蓋。
來源欄位降階警告會保留為 needs_review，即使每條已審措辭都可成立。
此時完工的是「可揭露限制的查驗流程」，不是「所有證據均充分」。

## 首次真實模型結果與修正依據

LECANEMAB 首次真實呼叫約 160.6 秒，產生 5 claims、5 review flags。
格式與引用存在性均通過，但來源對照發現：

- UNKNOWN 階段為 8 筆，模型寫 9。
- score=1 為 6 筆，模型寫 4；score=0.01 為 8，模型寫 9。
- APPROVAL 的限定敘述寫 Three records，卻列四個快照。
- 缺少文獻的提醒引用了 literature 非空的紀錄。
- populated 的 direction 欄位被放進 missing_information。
- 來源 warning 位於 collection metadata，模型卻引用不含該 warning 的 raw record。

保留 `APP_nim_group_1_v1.json`、`.reviews.json` 與 `.verification.json`。
本次來源支持審查結果為 failed，不能以 references_validated 當作研究品質通過。

修正僅針對通用責任分配：Python 供應統計與 collection warnings，模型不
自行計數；措辭限定為來源觀察；文獻 ID 不代替閱讀文章；缺漏需說明阻擋
哪項解讀，且不能將已填值欄位列為缺漏。沒有加入藥物專屬規則。
新版準備檔另存 `APP_ready_for_model_v2_20261106.json`，保留原版供追查。

## 本輪真實測試與來源審查

| 案例 | 模型耗時（秒） | claims / flags | 支持 | 不支持 | 待審 |
| --- | ---: | ---: | ---: | ---: | ---: |
| LECANEMAB v1 | 160.579 | 5 / 5 | 1 | 6 | 3 |
| LECANEMAB v2 | 378.094 | 3 / 8 | 7 | 1 | 3 |
| NCT04241068 補查 v2 | 331.672 | 15 / 5 | 14 | 2 | 4 |

三次回應的 JSON 與引用存在性都通過。上表為具名工程審查對單次回應項目
的來源支持決定；不同次數的項目並不相同，也不是獨立盲測或領域專家標註，
不能用來估計通用科學準確率。三份完整查驗報告狀態均為 failed。

v2 已修正原先階段/分數筆數，文獻 48 個去重 ID 亦經 Python 核對一致。
但模型仍重述統計、用 null warningMessage 引用 collection warning，
且部分分數意義與額外補查要求需要審查。已在 `.reviews.json` 保留
contract_observations，沒有靜默刪除或改寫模型原文。

補查案例能區分已取得 TERMINATED 與仍缺少具體停止原因，但另有兩項
不受來源支持的內容：

- TEAE 被翻成「治療相關」，原來源定義明確說事件不一定與治療有因果關係。
- frequencyThreshold=5 被套用到整個不良事件模組，進而誤稱罕見嚴重事件
  缺漏。原 seriousEvents 已列 299 個條目，包含 1/1696 等低於 5% 的項目。

第二種錯誤是把子區塊的條件推廣至整體；不是 NCT 或藥物專屬規則。
這些語意問題目前是本次逐條來源審查發現，不能宣稱 Python 已能自動識別。

## 尚未完成與下一個技術缺口

- 語意支持判斷仍由明確審查決定提供，尚非全自動或領域專家認證。
- 引用格式目前只定位 raw_record；collection metadata 中的 warning
  無法用相同格式直接引用。已由 Python 保存警告，但模型仍可能錯引 raw 欄位。
- 提示詞未能穩定約束統計責任；Python 數值正確不保證模型重述正確。
- 來源時間窗、分母、群體與術語仍需核對；解析成功不代表這些條件都正確。

因此本輪完成「真實呼叫、來源對照與揭露問題的報告」，不是宣告證據充分
或模型整理可靠。後續改善應先處理引用所能表達的來源範圍與語意審查方式，
避免以更多個別疾病/藥物規則遮掩這些通用缺口。

本輪完整離線回歸：198 passed in 8.42 seconds。測試涵蓋來源錯配、
快照/欄位引用、計數一致性、篡改的統計、未審狀態保留，以及來源自動檢查
失敗時的 CLI 退出碼。這些通過項目不等於 198 次科學語意驗證。

方案 A 後續已接上模型初查與 metadata scope 引用；最新實作、212 項
測試及真實漏判結果見 `docs/SEMANTIC_CHECKER.md`。模型初查尚不可靠，
本文件保存的工程來源審查結論不會被它覆蓋。
