# Exercise 2 Report: ESP32 記憶體觀察與配置

## 1. 作業目的

本作業的目標是觀察 ESP32 在不同 capability 下的記憶體配置行為，並使用 `heap_caps_malloc()` 驗證：

1. Internal SRAM、DMA memory、PSRAM 都可以分別配置
2. 配置前後的可用記憶體數值會發生可觀察的變化
3. `free()` 後系統記憶體可以恢復到接近配置前的狀態

---

## 2. 實驗環境

- 開發板：ESP32-WROVER-KIT
- Framework：Arduino on ESP32
- PlatformIO environment：
  - `env:esp-wrover-kit-homework`
  - `env:esp-wrover-kit-homework-lab`
- 序列埠設定：`115200 baud`
- 主要 API：
  - `ESP.getHeapSize()`
  - `ESP.getFreeHeap()`
  - `ESP.getPsramSize()`
  - `ESP.getFreePsram()`
  - `heap_caps_get_free_size(...)`
  - `heap_caps_get_largest_free_block(...)`
  - `heap_caps_malloc(size, capability)`

---

## 3. 專案配置設計

為了避免破壞原本語音助理功能，本次作業沒有直接修改原始 `esp-wrover-kit` 執行流程，而是新增獨立的 homework 編譯模式：

- `platformio.ini` 中新增 `env:esp-wrover-kit-homework`
- `platformio.ini` 中新增 `env:esp-wrover-kit-homework-lab`
- 使用 `HOMEWORK_MEMORY_EXERCISE=1`
- 使用 `HOMEWORK_MEMORY_LAB=1`
- 只編譯：
  - `src/main_homework.cpp`
  - `src/HomeworkMemoryExercise.cpp`
- 不啟動 Wi-Fi、I2S、SPIFFS、AudioKit、state machine

這種做法的優點是：

1. 作業模式與原始專案解耦
2. build 較快、輸出較乾淨
3. 更容易對齊作業評分標準
4. 可以用 `lab` 模式補充高分實驗而不污染正式提交輸出

---

## 4. 記憶體類型說明

### Internal SRAM

ESP32 內部 SRAM 速度快、延遲低，通常用於一般程式執行、stack、控制資料與效能敏感的配置。

### DMA Memory

DMA memory 是能被 DMA 控制器直接存取的記憶體區域，通常也位於 internal memory 中，因此配置 DMA buffer 後，內部可用記憶體通常也會同步下降。

### PSRAM

PSRAM 是外部 pseudo-static RAM，容量大但速度通常比 internal SRAM 慢，適合較大但不那麼即時的資料緩衝區。

### Capability Flags

- `MALLOC_CAP_INTERNAL`：要求配置在內部記憶體
- `MALLOC_CAP_DMA`：要求配置在可供 DMA 使用的記憶體
- `MALLOC_CAP_SPIRAM`：要求配置在外部 PSRAM
- `MALLOC_CAP_8BIT`：可用一般 8-bit 位址方式存取的記憶體

---

## 5. 實作流程

程式流程如下：

1. 啟動 Serial
2. 印出 `=== Before Allocation ===`
3. 配置三種記憶體
   - 16 KB Internal SRAM
   - 8 KB DMA memory
   - 64 KB PSRAM
4. 印出 `=== After Allocation ===`
5. 印出 `=== Allocation Delta ===`
6. `free()` 所有成功配置的記憶體
7. 印出 `=== After Free ===`
8. 印出 `=== Recovery Delta vs Before ===`

---

## 6. 實測結果

以下是實際 Serial Monitor 測得的正式版代表性結果。

原始輸出節錄可參考 [`HOMEWORK_SERIAL_LOG.md`](./HOMEWORK_SERIAL_LOG.md)。

### 6.0 Serial Monitor Screenshot

下圖為實際從 ESP32 擷取的 terminal-style Serial Monitor 輸出畫面：

![Homework terminal screenshot](./HOMEWORK_TERMINAL_SCREENSHOT.png)

### 6.1 Before Allocation

| 項目 | 數值 |
| --- | ---: |
| Heap total size | 371488 bytes |
| Heap free size | 346640 bytes |
| Internal memory free | 346640 bytes |
| PSRAM total size | 4192123 bytes |
| PSRAM free size | 4192123 bytes |
| MALLOC_CAP_INTERNAL free | 346640 bytes |
| MALLOC_CAP_8BIT free | 4471211 bytes |
| MALLOC_CAP_DMA free | 279088 bytes |
| MALLOC_CAP_SPIRAM free | 4192123 bytes |
| Largest free block (INTERNAL) | 114676 bytes |
| Largest free block (DMA) | 114676 bytes |
| Largest free block (SPIRAM) | 4128756 bytes |

### 6.2 Allocation Requests

| 類型 | 要求大小 | Capability | 結果 |
| --- | ---: | --- | --- |
| Internal SRAM buffer | 16384 bytes | `MALLOC_CAP_INTERNAL` | SUCCESS |
| DMA buffer | 8192 bytes | `MALLOC_CAP_DMA` | SUCCESS |
| PSRAM buffer | 65536 bytes | `MALLOC_CAP_SPIRAM` | SUCCESS |

### 6.3 After Allocation

| 項目 | 數值 |
| --- | ---: |
| Heap total size | 371456 bytes |
| Heap free size | 322032 bytes |
| Internal memory free | 322032 bytes |
| PSRAM total size | 4192107 bytes |
| PSRAM free size | 4126571 bytes |
| MALLOC_CAP_INTERNAL free | 322032 bytes |
| MALLOC_CAP_8BIT free | 4397451 bytes |
| MALLOC_CAP_DMA free | 270880 bytes |
| MALLOC_CAP_SPIRAM free | 4126571 bytes |
| Largest free block (INTERNAL) | 114676 bytes |
| Largest free block (DMA) | 114676 bytes |
| Largest free block (SPIRAM) | 4063220 bytes |

### 6.4 Allocation Delta

| 項目 | 變化量 |
| --- | ---: |
| Heap free delta | -24608 bytes |
| Internal free delta | -24608 bytes |
| DMA free delta | -8208 bytes |
| PSRAM free delta | -65552 bytes |
| Largest internal block delta | 0 bytes |
| Largest DMA block delta | 0 bytes |
| Largest SPIRAM block delta | -65536 bytes |

### 6.5 After Free / Recovery

`After Free` 的數值與 `Before Allocation` 幾乎完全一致，而 `Recovery Delta vs Before` 全部為 `0 bytes`：

- Heap free delta: `0 bytes`
- Internal free delta: `0 bytes`
- DMA free delta: `0 bytes`
- PSRAM free delta: `0 bytes`
- Largest internal block delta: `0 bytes`
- Largest DMA block delta: `0 bytes`
- Largest SPIRAM block delta: `0 bytes`

### 6.6 Baseline Summary Table

| Metric | Before Allocation | After Allocation | After Free | Recovery Delta vs Before |
| --- | ---: | ---: | ---: | ---: |
| Heap free size | 346640 | 322032 | 346640 | 0 |
| Internal memory free | 346640 | 322032 | 346640 | 0 |
| PSRAM free size | 4192123 | 4126571 | 4192123 | 0 |
| MALLOC_CAP_DMA free | 279088 | 270880 | 279088 | 0 |
| Largest free block (INTERNAL) | 114676 | 114676 | 114676 | 0 |
| Largest free block (SPIRAM) | 4128756 | 4063220 | 4128756 | 0 |

---

## 7. 結果分析

### 7.1 Internal 與 DMA 的關係

Internal free 與 Heap free 都下降了 `24608 bytes`。這個數值大致對應：

- 16 KB internal buffer
- 8 KB DMA buffer
- 少量 allocator metadata

這表示 DMA buffer 雖然是獨立 capability，但實際上仍消耗 internal memory 資源，符合 ESP32 記憶體架構特性。

### 7.2 PSRAM 變化

PSRAM free 從 `4192123` 下降到 `4126571`，差值為 `65552 bytes`，與配置的 `64 KB` 非常接近，只多出極少量管理開銷。這說明 `MALLOC_CAP_SPIRAM` 的配置確實發生在 PSRAM，而不是落在內部 SRAM。

### 7.3 Fragmentation 觀察

本次測試中：

- `Largest free block (INTERNAL)` 沒有改變
- `Largest free block (DMA)` 沒有改變
- `Largest free block (SPIRAM)` 則下降了 `65536 bytes`

這代表本次配置沒有造成明顯的 internal memory fragmentation；配置器成功在合適區塊中完成分配，而在 PSRAM 中則能觀察到和實際配置大小相近的最大區塊變化。

### 7.4 Recovery 行為

所有 `Recovery Delta vs Before` 都是 `0 bytes`，表示：

1. `free()` 有正確釋放三個 buffer
2. 本次測試沒有留下殘留配置
3. 記憶體在一次配置 / 釋放循環後可以完整恢復

### 7.5 延伸實驗設計

為了讓這份作業不只是單次 demo，而是更接近正式實驗，本專案另提供 `env:esp-wrover-kit-homework-lab`。這個模式會在一次 boot 中依序執行：

- Baseline All Allocations
- Internal Only
- DMA Only
- PSRAM Only
- Repeated Allocation/Free x20
- Failure Case: Oversized PSRAM Request

其用途是補強以下三個分析面向：

1. `Capability Comparison`
   - 比較不同 capability 對 `Internal / DMA / PSRAM` 的影響
2. `Repeated Stability`
   - 觀察 repeated allocation/free 後記憶體是否仍能恢復
3. `Failure Handling`
   - 驗證 allocation 失敗時程式仍可輸出完整結果

由於 lab 模式會執行多組實驗，輸出量比正式版大很多，因此我將 lab 輸出改成摘要模式，只保留每組實驗的 request、result、delta 與 recovery，避免 UART 長輸出造成 log 汙染。正式版 `homework` 的完整欄位輸出則完全保留。

此外，lab 模式的 serial baud rate 另降為 `57600`，以降低這塊板子在長時間輸出下出現傳輸污染的風險。

lab 模式的原始輸出建議記錄於 [`HOMEWORK_SERIAL_LOG_LAB.md`](./HOMEWORK_SERIAL_LOG_LAB.md)。

### 7.6 Capability Comparison Table Template

| Experiment | Requested Allocation | Heap Free Delta | Internal Free Delta | DMA Free Delta | PSRAM Free Delta | Key Observation |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Baseline All Allocations | 16 KB Internal + 8 KB DMA + 64 KB PSRAM | To be captured from `homework-lab` | To be captured from `homework-lab` | To be captured from `homework-lab` | To be captured from `homework-lab` | Combined workload |
| Internal Only | 16 KB Internal | To be captured from `homework-lab` | To be captured from `homework-lab` | To be captured from `homework-lab` | To be captured from `homework-lab` | Internal allocation should mostly affect internal heap |
| DMA Only | 8 KB DMA | To be captured from `homework-lab` | To be captured from `homework-lab` | To be captured from `homework-lab` | To be captured from `homework-lab` | DMA allocation should still consume internal memory |
| PSRAM Only | 64 KB PSRAM | To be captured from `homework-lab` | To be captured from `homework-lab` | To be captured from `homework-lab` | To be captured from `homework-lab` | PSRAM allocation should mainly affect external memory |

### 7.7 Repeated Stability Table Template

| Cycle Count | Heap Free Before First Cycle | Heap Free After Final Free | Internal Free Before First Cycle | Internal Free After Final Free | PSRAM Free Before First Cycle | PSRAM Free After Final Free | Largest INTERNAL Block Change | Largest SPIRAM Block Change | Conclusion |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 20 | To be captured from `homework-lab` | To be captured from `homework-lab` | To be captured from `homework-lab` | To be captured from `homework-lab` | To be captured from `homework-lab` | To be captured from `homework-lab` | To be captured from `homework-lab` | To be captured from `homework-lab` | Optional extension |

### 7.8 Failure Case Table Template

| Experiment | Capability | Requested Size | Result | Program Continued | Observation |
| --- | --- | ---: | --- | --- | --- |
| Oversized PSRAM Request | `MALLOC_CAP_SPIRAM` | 5 MB | To be captured from `homework-lab` | To be captured from `homework-lab` | Optional extension |

---

## 8. 程式結構與可讀性

本作業程式的結構刻意拆成兩層：

- `main_homework.cpp`：只負責 homework mode 的進入點
- `HomeworkMemoryExercise.cpp`：集中處理 snapshot、allocation、delta summary、free 流程，並支援正式版與 lab 版實驗

這樣做的好處是：

1. 每個 function 的責任明確
2. 與原始語音助理主程式解耦
3. 便於檢查 Part 1、Part 2、Part 3 是否完整

---

## 9. 驗證與操作注意事項

### Build 驗證

- `env:esp-wrover-kit` 可正常編譯
- `env:esp-wrover-kit-homework` 可正常編譯
- `env:esp-wrover-kit-homework-lab` 可正常編譯

### 實際監看流程

若開發板需要透過 3-pin/strap 切換 upload 模式，建議流程如下：

1. 以 upload 模式燒錄
2. 燒錄完成後恢復正常 boot 狀態
3. 再按一次 `RST/EN`(重新上電)
4. 開啟 Serial Monitor

否則容易出現「upload 成功，但 monitor 沒有輸出」的情況。這不是程式錯誤，而是板子尚未以正常 boot 條件重新進入 app。

---

## 10. 結論

本作業成功完成三個要求：

1. 正確顯示 ESP32 各類記憶體資訊
2. 成功使用 `heap_caps_malloc()` 分配 Internal SRAM、DMA memory、PSRAM
3. 觀察並量化配置前後差異，且驗證 `free()` 後記憶體可恢復

從結果來看，本次測試不只符合題目需求，也能反映 ESP32 capability-based allocator 的實際行為，對後續進行音訊緩衝、DMA 傳輸與大容量資料處理都有參考價值。

---

## 11. 繳交建議

為了讓作業更完整，建議提交時包含：

1. 本 repo 的程式碼
2. 一張 Serial Monitor 截圖
   - 至少包含 `Before / After / After Free / Recovery Delta`
3. 一張延伸實驗截圖
   - 建議選擇 `Capability Comparison` 或 `Failure Case`
4. `docs/HOMEWORK_SERIAL_LOG.md`
5. `docs/HOMEWORK_SERIAL_LOG_LAB.md`（若有執行 lab 模式）
6. pull request 連結
7. fork repository URL
