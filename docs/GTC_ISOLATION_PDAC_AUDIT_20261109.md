# GTC 總檢討、隔離與 PDAC 同標準審核（2026-11-09）

本輪先完成總體審核與修正計畫，再做必要的泛用不變條件修正；**不啟動新 API 批次**。
目前沒有仍在運行的 live。海報維持停工。原始結果／首次 0/6 標籤均不覆寫；
本輪同標準重審另存 audit，不把 0/6 說成模型品質 0 分。

## 審核計畫與判準凍結

1. **隔離 A：**逐層核對六題的 Planner messages、execution run_id、preparation records、
   coverage、context、模型選材來源、cache 與 follow-up。Q1 內不同 target groups
   只可重用 Q1 同一 run 資料；Q1～Q6 不得互通。保存實際引用集合交集與來源證據。
2. **對照 B：**11/8 fresh PDAC、11/9 六題 Q1、後續 coverage_q1 同列原題、版本、
   模型參數、rubric 使用、來源快照、fresh/reorganization、引用檢查與最低交付條件。
   不以後來新增欄位／功能要求回頭改判舊輸出，也不因其舊標籤而豁免錯誤。
3. **必要修正 C：**僅修可由跨實體不變條件證明的邊界，例如跨 run 材料必須在模型／
   補查前拒絕。每項用非 PDAC 或明標合成結構反例驗證。既有實體傳遞、身份、欄位
   定位與未實作操作保持原有泛用修正；能力缺口不假裝已實作。
4. **測試決策 D：**真實保存失敗回放 → 合成泛用反例 → 既有回歸。尚有重大未解決
   流程／來源能力缺口時，先列預期不通過題及阻擋，不自動再花六題 API 費用。
   若日後進入 fresh 六題批次，必須同一凍結版本、每題新物件／新目錄／同題來源，
   內部最多四次 Planner、既有一輪補查，所有失敗保留。

本次 PDAC 重審直接對照 11/9 首次 API 前已凍結的 Q1 最低條件：
`Verified PDAC identity, source-linked target list, native association scores and evidence
dimensions where retrieved; separate therapeutic candidates from proven treatment targets;
label discovery bounds and unresolved necessary material.`
其已知範圍是 top-10；**不要求本次取得 7656 筆或產生 Agent2 臨床／因果判斷**。

原條件分成可追溯核對項：

- P1：PDAC 原生身份正確。
- P2：有來源的標的清單、原生關聯分數與已取得證據維度，資料與來源一致。
- P3：候選材料未被冒稱為有效療法／疾病適應症批准，資料與推論邊界明示。
- P4：top-10、頁面截斷、零筆／不可取得等限制誠實標示；不因有這些限制直接判錯。
- P5：必要材料缺口的敘述／來源依據正確；已取得與未取得不得混淆。不能驗證時列
  needs_review，而非捏造失敗理由或把未知當已證通過。

技術引用狀態、上述原有最低材料交付、原題完整研究／領域審核分欄，不互相替代。
人工工程核對可判來源事實是否矛盾，但不冒充藥學專家批准。無證據的歷史比較歸因
標為未能判定：不能直接宣稱模型隨機性、程式退化或來源改變。

## 初步隔離核查與必要修正候選

`run_query` 每次新建 HostedPlannerModel、NaturalLanguageResearchPlanner、PlanExecutor；
SDK client 只傳遞本次 messages，沒有 conversation ID／外部歷史串接。每題目錄獨立。
Executor 每次以 uuid4 建立 run；prepared snapshot、group、coverage IDs 有 run namespace。
followup_catalog、available、attempted、coverage 與 context 都是本次 execution 的區域資料。
`query_opentargets._introspect_type` 的 lru_cache 只存 schema，沒有跨題 evidence cache。

尚需實測的邊界：獨立呼叫 execute_followups／finish_followup 時，應在任何來源操作前
核對 organization 與 execution／各 group result 的 run ID；選材輸入應在模型前拒絕
混入其他 execution run 的 record；cache matching 也需明示同一 run。正常生產路徑
目前未看到交叉使用，不能把此驗證缺口說成歷史六題已混資料。只在離線重現後補最小
run envelope 檢查，不新增共用狀態、資料庫或隔離框架。

後續實際證據、PDAC 對照與決策將追加於本紀錄；所有新審核產物放在
`outputs/gtc_isolation_pdac_audit_20261109/`，不改原始實驗檔。

## A. 實際隔離證據與最小修正

`six_question_isolation.json` 審查原六題獨立 fresh 目錄，保存每題 first-messages SHA、
角色、原題、acceptance_case、run_id、source／context 引用檢查及兩兩 snapshot 交集。

- 六題有 **6 個不同 execution run_id**；各題原題與 execution manifest 相同。
- 六份首次 Planner messages 都含該題，未含其他五題的完整題目字串。這是實際 payload
  與程式呼叫檢查，並非對 provider 內部機制的猜測或隱私承諾。
- Q1 的 preparation、所有 native record 的 source_run_id／execution_origin.run_id、
  organized result、snapshot 引用、group context 與 cache call refs 全在 Q1 run。
- Q2–Q6 當時都在執行階段阻擋，沒有 organizer preparation；因此不能聲稱當時六題
  都完整測過整理隔離。實際保存 snapshot 集合沒有跨題交集。
- Q1 內 KRAS／TP53／其他 target group 同 run 的材料可互通；不同來源／target 的
  identity 與 material scope 仍必須相符。**這不授權 Q1～Q6 跨題互通。**
- coverage_q1 有意沿用原 Q1 的 execution/run_id，屬保存資料重新整理，未列作新的
  fresh 獨立端到端測試；單組與 resolver 回放同理。

共用 OpenAI client 只承載連線及設定。每次真正傳入的是新 messages；程式沒有把
前題 messages／回覆／來源 append 到下一題，也沒有傳遞 conversation ID。
全域 introspection schema cache 是資料結構資訊，沒有 disease/target evidence。
followup request_id 可能因相同 tool arguments 而相同，但各 run 的候選／快取索引是
區域資料；不能僅憑相同 request_id 判成跨題資料共享。

最小邊界修正先用**明標合成反例**重現，舊版 4 個拒絕測試失敗、正常雙查詢測試
原本就通過。舊版獨立函式可能接受 foreign organization/group result、foreign cache
record，或在單獨選材入口把 foreign record 送至模擬模型。這是函式契約缺口，
**不是六題歷史確曾混資料的證據**；測試全為 stub，沒有真實 API。

| 邊界 | 原行為 | 新行為 | 泛用證據 |
| --- | --- | --- | --- |
| execution 與 organization/group result 的 run 不同 | 獨立補查入口未先拒絕 | 在 execute／finish 入口、來源操作前拒絕 | foreign report 與 foreign group 兩種合成結構 |
| 同 call ID、同 native PMID，record 來自另一 run | cache matching 未檢查 run | request 明帶 run，record source/origin run 必須一致 | 同 ID 的跨 run 合成碰撞，不依疾病／基因 |
| execution preparation 混入外 run 或缺 origin 的 record | 單獨 organizer 入口可能先送模型 | selection_input 在模型前拒絕 | foreign／unscoped 兩種反例；不影響既有非 execution legacy route |
| 同 client 依序跑兩個 fresh query | 本來可隔離 | 保持隔離 | SYNTHETIC_ALPHA／BETA：各自 messages、run、snapshots，source marker 不互串 |

全部改動只核對現有 run envelope／來源 provenance，沒有新隔離框架、全域狀態、
PDAC/KRAS/CLDN 規則或使用者確認步驟。完整回歸 **367 passed / 10.77 s**；包含
8 個新的隔離案例與既有同 run cache 重整理。合成測試不是 live 泛化證據。

## B. PDAC 同標準對照

三份原題完全相同：
「胰臟癌(pancreatic ductal adenocarcinoma, PDAC)目前有哪些已知的治療標的?」
模型及已保存參數也相同：Nemotron-3-Ultra、temperature 1、top_p 0.95、max_tokens
16384、thinking=true、stream=true。SDK retry／Planner 次數以各 artifact 配置保留。

| 產物 | fresh／回饋 | 來源版本與快照 | 技術結果 | 同一 P1–P5 審核 |
| --- | --- | --- | --- | --- |
| `gtc_complete_workflow_20261108` | fresh；2 Planner，含 pdac_known_targets 題目驗收修正 | 記錄的 10 個核心 source hashes 與下列 fresh Q1 相同；35 回應、183 records | references_validated；430.965 s；11 組；5 旗標 | P1–P4 支持；保存旗標描述截斷／零筆，未發現必然矛盾。支持有界 Agent1 最低材料，**非 blind 首次／非領域批准** |
| 六題 `network/q1_initial` | fresh；1 Planner，無題目 rubric | 同上 10 檔相同；35 個 native responses 與 11/8 **完全相同** | references_validated；607.786 s；11 組；8 旗標 | P1–P4 支持；P5 缺口範圍與必要性未驗證，不能從本組不可見推成全輪未取；原題完整交付不改判為已通過 |
| `generic_repairs/coverage_q1` | **只重整理** 11/9 Q1，0 Planner；無新 rubric | 沿用同一 Q1 execution；整理／coverage source 改版，另有完整 config/snapshot | references_validated；572.503 s；12 NIM；0 新來源；11 旗標 | P1–P4 支持；集合旗標為 9 partial／2 empty_result；P5 欄位 proof 未驗證，非 fresh 端到端通過 |

三份 35 個原始回應（只取 raw_response、排除 run/時間/Plan metadata）的 canonical
JSON SHA-256 完全相同：
`2a9f696f9359a54cc969b3537938b4ab61895eb7b6ea16659302303b8f15a1dc`。
不是只比較數量相同。各 execution 檔本身的 hash 可不同，因 run ID、時間、Plan
與步驟不同。此結果證明**已保存回應沒有資料變動**，不聲稱整個外部資料庫未變。

三次都解析為 MONDO_0005184、取得相同十個標的；每個 target group 都保留
`/target`、`/score`、`/datasourceScores`、`/tractability`，execution inventory 亦保留
drug/tractability 的原生來源維度。使用當前來源／引用檢查器離線重檢全部 33 個組，
自動來源欄位檢查失敗 **0**；語意仍 needs_review，沒有模型／網路呼叫。

逐項判定及原文定位存於 `pdac_quality_review.json`，抽取資料在 `pdac_comparison.json`，
來源值重檢在 `pdac_reference_recheck.json`。具體疑點如下：

- **11/8：**10/7656、20/126 及 CDKN2A 0 rows 是保存來源事實。top-10 是既定範圍，
  沒有證據顯示其餘 7646 筆全是該最低交付不可缺少的材料。不能因 5 個 unmapped
  旗標直接判程式錯或最低材料失敗；也不能由此宣布專家科學審核通過。
- **六題 Q1／POLE：**文字說其他標的未在本封包，位置描述可以是真的；同 run 的
  execution 已有其他標的資料。將此作「必要重新取證缺口」不成立，需明確 scope。
- **六題 Q1／TOP1：**同樣把其他九個 target 的本組不可見列成缺口。原生清單 TOP1
  是第六筆，但文字「第1個」未明說 association rank，**不只憑此字眼判排名錯誤**。
  主要疑點是把 target-local packet 當成全輪 completeness，而不是 PDAC resolver 壞了。
- **六題 Q1／POLD1：**「其餘標的」也可能指未返回的大母群，範圍有歧義；不在沒有
  釐清時直接算成已證明的全域事實錯誤。此項維持審核，不捏造確切假缺口率。
- **coverage_q1：**集合截斷／零筆描述有來源支持，但舊 whole-call pointer 不能證明
  native-record 欄位缺失。這個後來發現的欄位 proof 問題與後續 field_id 修正各自
  保存，不用新結果回寫舊資料或冒充第三個 fresh PDAC 實驗。

**對先前報告的更正：**把所有 packet-local 旗標直接稱作已證明的全域資料錯誤過強；
把「完整科學未驗收」寫得像「Agent1 有界材料全失敗」也不精確。本輪用相同原最低
條件逐條補核，不新增「一定全抓 7656 筆」或「Agent2 必須批准」的門檻。歷史 0/6
標籤保留，另列這份 post-hoc 審核；它不是模型品質 0 分，也不是新成功率。

### 差異歸因

1. **已確認：**三份相同 PDAC 原題皆身份成功、引用有效；沒有「同題 PDAC resolver
   從通過變失敗」的證據。
2. **已排除於保存材料：**35 個回應相同，不能把這些差異歸因資料快照改變。
   11/8／六題 Q1 已記錄的十個核心 source hashes 相同，不支持該範圍的程式退化。
   11/8 未記錄每一檔，不能聲稱已證所有執行環境／服務版本完全相同。
3. **已知不同：**11/8 有題目驗收回饋並補 rank step；六題 Q1 無 rubric，Plan 不含
   額外 rank step。整理輸入 manifest 因此不同。coverage 版又改了提示／schema／同
   run coverage，並只做重整理。它們不是嚴格成對、相同 prompt 的模型比較。
4. **未能分離：**temperature 1 的模型變異與輸入／提示差異可能同時影響選材／旗標；
   無相同 prompt 的受控重複，不能單獨宣稱隨機性或服務退化是原因。
5. **另一問題：**Q2 原題不同，模型修正只保留中文 mention，來源零候選；這不是上述
   含明示完整英文／PDAC 的 Q1 回歸。名稱交接缺口已定位，不能以硬塞 PDAC 特例修補。

## C/D. 修正範圍與是否啟動 fresh 六題

本輪只實作 A 的 run 不變條件；source alias 身份驗證、field_id 定位與未實作操作不得
偽裝成功的既有泛用修正保持。新增反例全部為不同合成實體或跨 run 同 native-ID
結構，不用 PDAC／KRAS／CLDN 專用答案或規則。沒有新 Manifest／獨立 LLM 評審。

| 題 | 新版 fresh 的已知阻擋／預期 | 本輪決策 |
| --- | --- | --- |
| 1 | 有界取證可完成；選材／缺口與原題充分性仍需外部審核 | 不因正常截斷預判失敗；離線可核對已保存資料 |
| 2 | 原題提及到 Plan 的保留／scope 交接仍不可靠；中文來源搜尋能力未新增 | 不用全題 alias fallback；新契約提案待另行決定 |
| 3 | CLDN18.2 異構型及表現量／一般文獻材料未接通 | 預期仍不能滿足原凍結交付 |
| 4 | 通用 filter 執行／口袋條件綁定未實作 | 預期仍不能完整交付，不以文字後處理假裝執行 |
| 5 | 異構型與可比較證據分布材料／綁定未實作 | 預期仍不能完整交付 |
| 6 | 正常組織表現量未實作，安全材料充分性未驗證 | 解析修好也不能算整題完成 |

因此本輪**沒有啟動新六題 API 批次**；已知缺口尚未在授權能力範圍內消除，重跑
主要會重複已知阻擋，無法驗證那些未實作功能。本輪按既定順序完成保存資料回放、
必要邊界負例與全部回歸；新增實際 NIM／來源呼叫均 **0**。如統籌後續決定要量測
這些已知限制下的部署完成率，再以單一凍結版本、六題獨立 fresh 執行並保留失敗。
這不是將離線 replay 當作 fresh，也沒有把部分取證改稱完整交付。

待決定的需求變更仍是名稱提及／candidate scope 契約，及是否另行授權缺少的來源／
執行能力；本輪不擅自擴建，不以更多規則讓六題看似通過。海報持續暫停。
