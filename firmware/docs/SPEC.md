# ESP32 Memory Exercise Homework Mode

## Summary
這份規格在現有 `firmware` 專案中新增一個 homework 專用編譯模式，用來完成作業的 Part 1 到 Part 3。

設計原則：

- 保留原本語音助理流程
- 新增獨立的 homework entrypoint
- 不啟動 Wi-Fi、I2S、SPIFFS、AudioKit、state machine
- 讓 Serial output 只聚焦記憶體資訊與配置結果

## Build Design
在 `platformio.ini` 新增 `env:esp-wrover-kit-homework`：

- 沿用 `esp-wrover-kit` 與 Arduino framework
- 使用 `HOMEWORK_MEMORY_EXERCISE=1`
- 只編譯 `src/main_homework.cpp` 與 `src/HomeworkMemoryExercise.cpp`
- 不帶入原本語音模式需要的外部依賴

這樣可以避免破壞原本的 firmware 邏輯，也能讓作業版獨立 build。

另新增 `env:esp-wrover-kit-homework-lab` 作為高分實驗模式：

- 沿用 `esp-wrover-kit` 與 Arduino framework
- 使用 `HOMEWORK_MEMORY_LAB=1`
- 只編譯 `src/main_homework.cpp` 與 `src/HomeworkMemoryExercise.cpp`
- 不啟動 Wi-Fi、I2S、SPIFFS、AudioKit、state machine
- 用來產生額外實驗數據與 raw log，不取代正式提交版
- 為了降低長 log 傳輸時的 serial corruption 風險，lab 模式改用較低的 serial baud rate（`57600`）

## Runtime Behavior
Homework mode 的流程固定如下：

1. 啟動 Serial
2. 印出 `=== Before Allocation ===`
3. 使用 `heap_caps_malloc()` 分配：
   - `16 KB` Internal SRAM
   - `8 KB` DMA memory
   - `64 KB` PSRAM
4. 印出 `=== After Allocation ===`
5. 印出差異值摘要
6. `free()` 所有已成功配置的記憶體
7. 印出 `=== After Free ===`

## Lab Mode Behavior
`homework-lab` 模式會在一次開機中依序執行可重現的延伸實驗：

1. `Baseline All Allocations`
2. `Internal Only`
3. `DMA Only`
4. `PSRAM Only`
5. `Repeated Allocation/Free x20`
6. `Failure Case: Oversized PSRAM Request`

目標是為報告提供：

- capability 對照資料
- repeated allocation/free 的穩定性觀察
- allocation failure handling 的證據

為了避免 UART 在長輸出下出現 log 汙染，`homework-lab` 採用摘要型輸出：

- 每個實驗只輸出標題、request、result、delta、recovery
- repeated experiment 只輸出 cycle summary 與 stability delta
- failure experiment 只輸出 request、result、delta、recovery
- 正式版 `homework` 仍保留完整欄位輸出，不受影響

## Memory Metrics
每次 snapshot 至少輸出：

- `Heap total size`
- `Heap free size`
- `Internal memory free`
- `PSRAM total size`
- `PSRAM free size`
- `MALLOC_CAP_INTERNAL free`
- `MALLOC_CAP_8BIT free`
- `MALLOC_CAP_DMA free`
- `MALLOC_CAP_SPIRAM free`
- `Largest free block (INTERNAL)`
- `Largest free block (DMA)`
- `Largest free block (SPIRAM)`

## Failure Handling
- 任一 `heap_caps_malloc()` 失敗時，程式仍繼續執行並輸出結果
- 若 `MALLOC_CAP_SPIRAM` 配置失敗，額外提示 PSRAM 可能不可用或未啟用
- `free()` 只處理非空指標

## Validation Plan
### Build
- `env:esp-wrover-kit` 必須維持可編譯
- `env:esp-wrover-kit-homework` 必須可編譯
- `env:esp-wrover-kit-homework-lab` 必須可編譯

### Serial Output
需要驗證以下區段存在：

- `=== Before Allocation ===`
- `=== After Allocation ===`
- `=== After Free ===`
- `=== Allocation Delta ===`
- `=== Recovery Delta vs Before ===`

### Acceptance Criteria
- Part 1：欄位完整
- Part 2：三種 capability 都有實際配置
- Part 3：有配置前後比較，且能觀察記憶體恢復情況

## High-Score Plan
為了讓作業更接近正式實驗報告，補強策略如下：

### 正式版
- `esp-wrover-kit-homework`
- 開機只跑一次
- 輸出乾淨，只保留作業要求內容

### 高分實驗版
- `esp-wrover-kit-homework-lab`
- 額外提供單一 capability 對照、重複配置穩定性、失敗案例
- 讓報告可以引用真實 log，而不是只貼單一結果

### 報告表格配置
建議至少整理以下四張表：

1. `Baseline Summary`
   - Before Allocation
   - After Allocation
   - After Free
   - Recovery Delta vs Before
2. `Capability Comparison`
   - Baseline / Internal Only / DMA Only / PSRAM Only
3. `Repeated Allocation Stability`
   - Before First Cycle / After Final Free / Stability Delta
4. `Failure Case`
   - Oversized request / FAILED / Program continued

### Raw Evidence
實際硬體輸出應保存於：

- `docs/HOMEWORK_SERIAL_LOG.md`
- `docs/HOMEWORK_SERIAL_LOG_LAB.md`

### 建議操作流程
若開發板需要透過 3-pin/strap 切換 upload 模式：

1. 以 upload 狀態燒錄
2. 恢復正常 boot 狀態
3. 再按一次 `RST/EN`
4. 開啟 Serial Monitor

否則容易出現 upload 成功但 monitor 沒輸出的狀況。

## Report Outline Draft
1. 作業目的與實驗環境
2. ESP32 記憶體類型說明
3. 使用 API 與實驗流程
4. Before / After / After Free 結果整理
5. 記憶體差異與 fragmentation 分析
6. 結論

## Git Note
本地完成後，仍依作業要求：

- push 到 fork repository
- 開 pull request
- 繳交 fork repository URL
