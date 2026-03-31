# Homework Lab Serial Log

這份文件用來保存 `env:esp-wrover-kit-homework-lab` 的真實 Serial Monitor 輸出節錄，作為高分版延伸實驗的硬體證據。

說明：

- `homework-lab` 已改為摘要型輸出
- 每組實驗只保留 request、result、delta、recovery
- 這樣做是為了避免一次輸出過多文字時，UART/USB-serial 路徑產生重複或污染

建議擷取條件：

- 板子：ESP32-WROVER-KIT
- Baud rate：`115200`
- Firmware environment：`esp-wrover-kit-homework-lab`
- 擷取流程：
  1. upload `homework-lab` 韌體
  2. 恢復正常 boot 狀態
  3. 按一次 `RST/EN`
  4. 開啟 Serial Monitor 擷取輸出

## 建議保留的實驗區段

請至少保留以下六段標題與對應摘要：

1. `Baseline All Allocations`
2. `Internal Only`
3. `DMA Only`
4. `PSRAM Only`
5. `Repeated Allocation/Free x20`
6. `Failure Case: Oversized PSRAM Request`

## Raw Output Excerpt

```text
Pending capture from env:esp-wrover-kit-homework-lab
```
