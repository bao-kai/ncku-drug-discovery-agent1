# Q4保存單組驗證與各題輸入大小比較（2026-11-10）

**本聊天室使用者對指定保存payload／NIM目的地／現有憑證與可能費用直接回答「同意」後，正常審核通過；只執行一次Q4單組，未進入完整workflow或Q6整理。** 先前拒絕與當時phase1_status保留，以本followup記錄為最新結果。

## Q4：實際通過範圍與未覆蓋項

保存KRAS/PDAC歷史失敗群組 `cdc4824a-8957-5e95-8f70-abbd4737f1a4`，source_material_v3／references_v1。耗時 **49.739秒**，finish_reason=stop，model status=references_validated；source verification=needs_review。九個自動檢查（run/group/finish/transport/unique snapshots/inventory/input contract/source facts/schema）全通過，實際request messages hash與指定待送payload相同。

原native target ID ENSG00000133703與source record值／引用可由Python重建；selection_scope仍為excluded/candidate_background，qualified_count=0，原空合格集合沒有被復活。production source hashes維持c559df...，沒有live期間改碼。

**不能宣稱source_subject_ref實際使用已驗證：本次content_annotations=[]，沒有選該新欄位。** 因此只證明新版封包能完成此單組傳輸、JSON與引用流程，以及本次未重現疾病當target的錯誤；不證明遇到需要molecular annotation時一定會正確選ref。不得追加第二次或改prompt重試。

另有語意限制：模型claims=[]，把「取回集合內無合格標的」放入review_flags.missing_material。有效空集本身不是缺資料；目前契約在claims與flags均空時拒絕，可能使空結果被塞入review flag。這點仍需設計／語意審核，本階段不改production或跳過模型流程。沒有followup_request_id，也未補查。

本機input content **18,970 tokens**，原輸出預留16,384，並非實際消耗這個預留值。服務未回usage，input/output帳務tokens未知；不估費用。新增 **1次NIM inference、0來源／Planner／其他群組／followup**。這是保存資料的單組修正驗證，**不是fresh完整Q4成功**。

## Q6是否大很多？是，但要比同一口徑

用本機同一官方tokenizer，對Q1／Q2保存初輪來源**離線重建最新版相同封包格式**；Q4為這次單組，Q6為已量測12個來源準備封包。以下皆為單request實際messages content，不含framing／輸出預留，不把全題sum當單次context。

| 題目／資料 | request數 | 最小input | 中位input | 最大input |
| --- | ---: | ---: | ---: | ---: |
| Q1 保存來源／同新版格式 | 11 | 32,006 | 36,924.0 | 111,137 |
| Q2 保存來源／同新版格式 | 11 | 32,806 | 37,737.0 | 111,903 |
| Q4 本次保存單組 | 1 | 18,970 | 18,970.0 | 18,970 |
| Q6 準備封包、未呼叫模型 | 12 | 85,996 | 212,038.5 | 724,185 |

Q6最大724,185 input是Q1／Q2同格式最大request的約 **6.5倍**；是本次Q4單組的約 **38.2倍**。加16,384輸出預留後才是先前的 **740,569**，不是已送出或已付費的Q6用量。

主要原因是資料路徑與材料量：Q6最大expression群組有1,343筆原生記錄；Q1／Q2保存群組多為2～28筆，最大87筆。Q6試驗安全候選也包含大量巢狀registry內容，且每次input仍有全run availability/schema固定成本。因此不能只用題目長短、標的數或生醫推理難度解釋。

Q6並非每一組都是72萬：12個準備request介於約8.6萬～72.4萬，中位約21.2萬；其中FAK試驗候選本身已約55.2萬。它們不需要全部加進同一次context，但若真的全部整理，重複的全局metadata與總成本／耗時仍值得注意。此處不新增分批或改資料範圍。

## 比較限制

- Q1／Q2歷史真正保存的舊格式input最大約199,401／240,636；重新編碼的數字變小。為避免拿舊序列化與新序列化混比，上表使用同最新格式。歷史原值與兩種口徑均保存於comparison.json。
- Q1／Q2各11個初輪群組，不含補查後重整；保存的歷史model ID均為相同Nemotron Ultra系列。這不是受控效能或科學難度benchmark。
- Q6的PTPN11保存元件與新FAK／安全來源準備仍是不同run，未冒充完整fresh Q6；完整同run Planner／coverage上下文及安全性材料充分性仍未知。帳號hosted實際上限仍未確認，未用大請求試上限。
- 本輪比較完全離線，0新模型／來源請求。Q3／Q5沒有可比的完整整理流程，不拿Planner小輸入當organizer需求。

## 階段用量與狀態

前段16研究來源＋1metadata GET，再加本次1個NIM inference，合計18個明確API請求；另外官方web查核工具3次，底層HTTP數未知。沒有新的完整workflow、Q6模型、其他群組、Qwen、Q3/Q5或海報操作。此處收束，**不自動進入第二階段**。

資料：outputs/gtc_phase1_q4_q6_20261110/q4_saved_group/、q4_single_group_followup_status.json、direct_saved_payload_consent.json、input_comparison/comparison.json、phase1_followup_status.json。原先approval拒絕記錄未覆寫。
