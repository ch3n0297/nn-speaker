# Homework Serial Log

這份文件保存的是實際從 ESP32 Serial Monitor 擷取的輸出節錄，用來證明報告中的數值來自真實硬體執行結果，而不是手動填寫。

擷取條件：

- 板子：ESP32-WROVER-KIT
- Baud rate：`115200`
- 擷取方式：reset 板子後，以 PlatformIO Serial Monitor 讀取 UART 輸出
- 說明：以下保留的是一次完整的 memory exercise cycle，包含 `Before Allocation`、`After Allocation`、`After Free` 與差異摘要
- 這份紀錄是我在 `monitor` 掛上後，直接切 `RTS` 觸發 reset，再即時擷取到的正式版輸出

## Terminal-Style Screenshot

![Homework terminal screenshot](./HOMEWORK_TERMINAL_SCREENSHOT.png)

## Raw Output Excerpt

```text
ets Jul 29 2019 12:21:46

rst:0x1 (POWERON_RESET),boot:0x13 (SPI_FAST_FLASH_BOOT)
configsip: 0, SPIWP:0xee
clk_drv:0x00,q_drv:0x00,d_drv:0x00,cs0_drv:0x00,hd_drv:0x00,wp_drv:0x00
mode:DIO, clock div:2
load:0x3fff0030,len:1184
load:0x40078000,len:13232
load:0x40080400,len:3028
entry 0x400805e4

Starting homework build...

ESP32 Memory Exercise Homework Mode

=== Before Allocation ===
Heap total size: 371488 bytes
Heap free size: 346640 bytes
Internal memory free: 346640 bytes
PSRAM total size: 4192123 bytes
PSRAM free size: 4192123 bytes
MALLOC_CAP_INTERNAL free: 346640 bytes
MALLOC_CAP_8BIT free: 4471211 bytes
MALLOC_CAP_DMA free: 279088 bytes
MALLOC_CAP_SPIRAM free: 4192123 bytes
Largest free block (INTERNAL): 114676 bytes
Largest free block (DMA): 114676 bytes
Largest free block (SPIRAM): 4128756 bytes

=== Allocation Requests ===
Allocation request: Internal SRAM buffer, size=16384 bytes, capability=MALLOC_CAP_INTERNAL -> SUCCESS
Allocation request: DMA buffer, size=8192 bytes, capability=MALLOC_CAP_DMA -> SUCCESS
Allocation request: PSRAM buffer, size=65536 bytes, capability=MALLOC_CAP_SPIRAM -> SUCCESS

=== After Allocation ===
Heap total size: 371456 bytes
Heap free size: 322032 bytes
Internal memory free: 322032 bytes
PSRAM total size: 4192107 bytes
PSRAM free size: 4126571 bytes
MALLOC_CAP_INTERNAL free: 322032 bytes
MALLOC_CAP_8BIT free: 4397451 bytes
MALLOC_CAP_DMA free: 270880 bytes
MALLOC_CAP_SPIRAM free: 4126571 bytes
Largest free block (INTERNAL): 114676 bytes
Largest free block (DMA): 114676 bytes
Largest free block (SPIRAM): 4063220 bytes

=== Allocation Delta ===
Heap free delta: -24608 bytes
Internal free delta: -24608 bytes
DMA free delta: -8208 bytes
PSRAM free delta: -65552 bytes
Largest internal block delta: 0 bytes
Largest DMA block delta: 0 bytes
Largest SPIRAM block delta: -65536 bytes

=== After Free ===
Heap total size: 371488 bytes
Heap free size: 346640 bytes
Internal memory free: 346640 bytes
PSRAM total size: 4192123 bytes
PSRAM free size: 4192123 bytes
MALLOC_CAP_INTERNAL free: 346640 bytes
MALLOC_CAP_8BIT free: 4471211 bytes
MALLOC_CAP_DMA free: 279088 bytes
MALLOC_CAP_SPIRAM free: 4192123 bytes
Largest free block (INTERNAL): 114676 bytes
Largest free block (DMA): 114676 bytes
Largest free block (SPIRAM): 4128756 bytes

=== Recovery Delta vs Before ===
Heap free delta: 0 bytes
Internal free delta: 0 bytes
DMA free delta: 0 bytes
PSRAM free delta: 0 bytes
Largest internal block delta: 0 bytes
Largest DMA block delta: 0 bytes
Largest SPIRAM block delta: 0 bytes
```
