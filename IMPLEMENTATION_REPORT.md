# 作業實作報告

## 一、作業內容

這次作業的主題是 **Wake Word Detection 系統擴展**。  
作業的重點包含：

1. 更換原本的喚醒詞
2. 重新訓練 wake word 模型
3. 把模型替換進 firmware
4. 完成 LED 狀態控制
5. 重新編譯並產生 `firmware.bin`

我這次是以 `nn-speaker` 專案為基礎進行修改。

---

## 二、這次我完成的項目

### 1. 更換 Wake Word

原本專案使用的喚醒詞是 `marvin`，這次我改成：

* `wow`

因此整個模型不再是沿用原本的權重，而是重新訓練一個以 `wow` 為目標的模型。

---

### 2. 修改 LED 狀態行為

依照作業要求，我把 LED 的狀態改成：

* 等待 wake word：`OFF`
* 偵測到 wake word：`ON`
* 錄音 / 傳送語音：`ON`
* 辨識結束，不論成功或失敗：`OFF`

這部分我特別確保兩件事：

* 在 wake word 被確認的當下就立刻亮燈
* 流程結束時一定會關燈，不會發生 LED 卡住的情況

相關修改位置：

* `firmware/src/state_machine/DetectWakeWordState.cpp`
* `firmware/src/state_machine/RecogniseCommandState.cpp`

---

### 3. 重新訓練模型

我有重新訓練新的 wake word model，而不是直接拿原本的 `marvin` 模型來交作業。

這次選擇的關鍵字是 `wow`，最後也成功輸出：

* `converted_model.tflite`
* `model.cc`

並且已經替換進 firmware 專案。

---

### 4. 重新編譯 firmware

最後我有使用 PlatformIO 重新編譯，並成功產生：

* `firmware.bin`

---

## 三、訓練流程說明

### 1. 為什麼沒有直接沿用原本 notebook 做法

原本專案的 notebook 會先把大量 spectrogram 全部算出來，再一起放進記憶體訓練。  
但在這台機器上，這樣做會有兩個問題：

* 記憶體使用量太高
* swap 很快被吃滿，整個桌面會變得很卡

所以我後來沒有繼續用「全部資料先展開成 `.npz`」的方式，而是改成比較低記憶體的做法。

---

### 2. 低記憶體版本的訓練流程

我另外實作了一個新的訓練腳本：

* `model/build_wake_word_assets_streaming.py`

這個版本的作法是：

* 先建立 manifest
* 訓練時再逐批動態產生 spectrogram
* 不把全部資料一次塞到 RAM

這樣做的好處是：

* 比較不容易把系統記憶體撐爆
* 比較適合這台機器
* 可以比較穩定地跑完整套 full-data 訓練

另外，原本的：

* `model/build_wake_word_assets.py`

現在也會自動轉到這個 streaming 版本。

---

### 3. GPU 設定

一開始這台電腦雖然有 NVIDIA 顯示卡，但 TensorFlow 其實抓不到 GPU。  
後來檢查後發現問題不是顯示卡壞掉，而是：

* 專案 venv 裡缺少 TensorFlow 需要的 CUDA / cuDNN runtime
* library path 沒有正確帶進去

所以我後來有做這些調整：

* 補齊 TensorFlow 所需的 CUDA / cuDNN 套件
* 在腳本中處理 library path
* 啟用 GPU memory growth

最後有成功確認：

* TensorFlow 可以看到 `RTX 3060`
* 訓練過程有實際使用 GPU

---

## 四、這次使用的訓練設定

這次 full-data 訓練主要使用的參數如下：

* keyword：`wow`
* positive repeat：`70`
* background random sections：`1000`
* batch size：`64`
* epochs：`15`
* finetune epochs：`2`
* learning rate：`0.001`
* dropout：`0.25`
* conv filters：`8`
* dense units：`64`
* decision threshold：`0.95`

另外，我在訓練過程中有加入：

* `EarlyStopping`
* `ReduceLROnPlateau`
* `training_log.csv`
* `training_history.json`

這樣我就可以一邊訓練，一邊觀察 validation 表現，必要時決定是否要提早停下來，或重新調超參數再訓練。

---

## 五、訓練結果

### 1. Validation 表現

這次最佳 validation 大約出現在第 6 個 epoch。

以 firmware 實際會用的 threshold `0.95` 來看，最佳 validation 結果是：

* `val_firmware_accuracy = 0.9185`
* `val_firmware_precision = 0.9980`
* `val_firmware_recall = 0.8630`

這代表：

* 幾乎不會亂觸發
* 同時對真正的 `wow` 也有不錯的召回率

---

### 2. Test 結果

最終 test 結果如下：

* `test_loss = 0.1728`
* `test_accuracy = 0.9571`

如果改看 firmware 真的會使用的 `threshold = 0.95`：

* `accuracy = 0.9224`
* `precision = 0.9984`
* `recall = 0.8689`
* `tp = 10462`
* `tn = 8488`
* `fp = 17`
* `fn = 1578`

我覺得這個結果是可以接受的，因為 wake word 系統通常比較怕 false positive，所以高 precision 是很重要的。  
這次 precision 非常高，表示亂觸發的情況很少。

---

## 六、為什麼最後沒有再開第二輪重訓

這次訓練過程中，我有一直觀察 validation 的變化。

從紀錄來看：

* 前幾個 epoch 進步很明顯
* 到第 6 個 epoch 左右達到最佳結果
* 後面雖然 training accuracy 繼續上升，但 validation 開始只剩小幅波動

也就是說，後面再繼續硬跑不一定會更好，反而比較像是在過擬合邊緣附近震盪。  
所以最後我保留第一輪中的最佳 checkpoint，沒有為了多跑而硬重訓第二輪。

---

## 七、模型匯出與 firmware 替換

訓練完成之後，我有把最佳模型匯出成：

* `model/run_wow_full_gpu/converted_model.tflite`

再轉成 firmware 用的 C array，並放到：

* `firmware/lib/neural_network/src/model.cc`

這次新的模型大小比原本明顯大，因此在 firmware 端還要再做一件事情：

* 把模型權重陣列改成 `extern const`

這樣模型會放到 flash，而不是塞進 DRAM。  
如果沒有這樣做，ESP32 在 link 階段就會直接因為 DRAM overflow 而編譯失敗。

---

## 八、Firmware 編譯結果

最後我有重新使用 PlatformIO 編譯 firmware，結果成功。

產物：

* `firmware.bin`

最後 PlatformIO 顯示的資源使用量大致是：

* RAM：`14.2%`
* Flash：`96.7%`

雖然 flash 已經接近上限，但仍然可以成功產生 firmware。

---

## 九、這次遇到的問題

### 1. 記憶體不足

一開始如果直接用大量資料先做完整 spectrogram 展開，會造成：

* RAM 壓力很大
* swap 被吃滿
* 系統觸發 OOM
* 桌面變得很卡，甚至像當機一樣

所以後來才改成 streaming 版本的訓練流程。

---

### 2. GPU 抓不到

這個問題一開始看起來像是顯示卡沒被偵測到，但實際上不是硬體壞掉，而是 TensorFlow 所在環境缺少對應的 library。

後來補齊 CUDA / cuDNN 並處理 library path 之後，才讓 TensorFlow 成功看見 GPU。

---

### 3. ESP32 記憶體不足

新模型比原本大，直接放進 firmware 後，一開始在 link 時出現：

* DRAM overflow

後來將模型權重改成 `extern const`，讓它留在 flash 中，才順利解決這個問題。

---

## 十、這次修改的重要檔案

這次主要新增或修改的檔案如下：

* `firmware/src/config.h`
* `firmware/src/Application.cpp`
* `firmware/src/IndicatorLight.cpp`
* `firmware/src/main.cpp`
* `firmware/src/state_machine/DetectWakeWordState.h`
* `firmware/src/state_machine/DetectWakeWordState.cpp`
* `firmware/src/state_machine/RecogniseCommandState.cpp`
* `firmware/lib/neural_network/src/model.h`
* `firmware/lib/neural_network/src/model.cc`
* `model/build_wake_word_assets.py`
* `model/build_wake_word_assets_streaming.py`
* `model/wake_word_config.py`
* `model/README.md`
* `firmware.bin`

訓練輸出目錄：

* `model/run_wow_full_gpu/`

---

## 十一、結論

這次作業我完成了以下內容：

* 將喚醒詞從 `marvin` 改成 `wow`
* 重新訓練新的 wake word model
* 完成 LED 狀態控制邏輯
* 讓 TensorFlow 可以使用本機 GPU 訓練
* 匯出新的模型並替換進 firmware
* 成功編譯出新的 `firmware.bin`

這次我覺得最麻煩的部分不是單純改 firmware，而是：

* 訓練流程的記憶體管理
* GPU 環境設定
* 新模型放進 ESP32 後的記憶體配置問題

不過最後這些問題都有解掉，所以目前整個作業需要的程式、模型與 firmware 產物都已經完成。

---

## 十二、後續建議

雖然軟體端已經完成，但正式 demo 前還是建議再上板確認：

* `wow` 是否能穩定觸發
* LED 是否在喚醒當下就亮起
* LED 是否在成功或失敗後正常關閉
* 若實際環境觸發率不夠，可以再微調 `WAKE_WORD_THRESHOLD`

如果硬體測試正常，這份作業就可以直接拿去繳交與展示。
