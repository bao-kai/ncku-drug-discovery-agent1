# Q4 包含預測／實驗旗標修正與執行狀態（2026-11-10）

**最小修正完成，453 passed / 8.12s；fresh 執行仍被自動審核拒絕，模型／研究來源呼叫 0。**

原題與使用者澄清保留：列出與胰臟癌關聯分數 >0.7、且具有已知小分子結合口袋的標的；「納入來源明示的預測口袋，與實驗結構證據分開標示」。疾病沿用 Q4 自己的 PDAC 人確認。

## 修正與驗證

先前 `predicted_small_molecule_pocket IS TRUE` 只接受預測，會排除 experimental true / predicted false 或 unknown，與「納入預測」的包含式範圍不完整一致。

新增已登記原生欄位 `small_molecule_pocket_evidence`：native SM **High-Quality Pocket OR Med-Quality Pocket OR Structure with Ligand** 有一項 true 即 true；全部 false 才 false，其餘 unknown。仍與嚴格 `overall_association_score >0.7` 作 AND。來源原生預測 flags、experimental co-crystal flag、逐值 pointer 分別保留；資格 union 不把兩類證據混寫成實驗證實，不宣稱已核口袋幾何。Approved Drug、其他 modality 等不合格。

既有 predicted-only 欄位保留原語意，供確實只問預測的情境使用。只有三個 production 檔案改動：`target_evidence_inventory.py`、`operation_rules.py`、`execution_capabilities.py`，沒有新增框架、operation 或模型階段。執行契約泛用描述這兩個欄位，不硬寫 Q4／疾病／答案。

12 個新增回歸案例覆蓋 9 格 truth table、strict .7、跨 target/disease、錯 modality、Approved Drug、null 與必要 tractability upstream。全套 **453 passed / 8.12s**。

保存 native 回放的 experimental-only KRAS、POLE、POLD1 現有口袋資格，但 association 均未過 >0.7；舊首輪 top10 的最終結果仍為 0。這只驗證舊資料元件，不能冒充 fresh Q4 答案。保留 total／returned／truncated，不承諾全清單。

凍結 source SHA256：`916d21d2f179ec2b190c19857514467caab496f997c3639e78d73089f22fa868`。正常執行申請後再核 hash 一致，未改 Plan 或來源輸出。

## 直接授權與第二次正常審核結果

已透過 `read_thread` 讀取統籌聊天室 `01a02396-95c0-7491-91b3-1e3f4bce2420`，核實直接人類訊息 `01a1c4a5-6817-71d2-abc4-90907d64e4cb`：「可以同意第四題」。其前一問題明確包含使用既有憑證、原題／澄清／所需證據送至 NVIDIA NIM／既有來源、最多一次完整 workflow，以及可能額度／費用。原問答摘錄保存於 `direct_user_authorization.json`。

以相同 prepared command 重新走正常 require_escalated 審核，附上述證據與新版本測試；**再次在 CreateProcess 前被拒絕**。理由是其他聊天室內容經工具讀取後，仍屬 untrusted tool output／agent assertion，不是目前執行 transcript 的 trusted user 訊息。Q4 process 未啟動，沒有 planner／source／organizer／followup 呼叫，workflow 耗時 N/A，沒有新增完整原題成功。未繞過或間接執行。

仍需人類在本測試聊天室直接授權，之後走正常審核；不可把再次轉達同意當成審核已通過。此限制來自自動審核，不是新增研究條件或系統功能。

## Q6 診斷另案已完成

`docs/GTC_PACKET_DIAGNOSTIC_20261110.md` 保存精確拆解：1,343 raw records 約占 513,100 tokens，完整 messages 卻為 2,128,292。主要膨脹來自 catalog、逐筆 metadata、排名、scalar counts 與重複 schema／coverage。此證明目前封包超限，不能僅憑總數判定原始資料天然太大或必須分批。

只提出可逆引用去重、共享 metadata、引用 Python 排名等候選，沒有實作 Q6 封包／batching／剪枝，沒有 Q6 API。Q3／Q5 停試、未接 isoform 新來源、歷史結果保留，海報／Qwen 不動。

稽核資料位於 `outputs/gtc_q4_inclusive_20261110/`：`direct_user_authorization.json`、`inclusive_native_replay.json`、`production_changes.diff`、`frozen_configuration.json`、`verification_and_execution_status.json` 與前後 source snapshots。診斷產物另存 `outputs/gtc_packet_diagnostic_20261110/`，未覆寫前輪證據。
