# 你的 Panther Lake 筆電在內顯同時跑兩個 AI 推論時會重置嗎？

[English](README.md) | **繁體中文**

**重置之後的流程目前只在 Linux 上驗證過，見最後的「現況」。**

有一台 Core Ultra X7 358H（內顯 Arc B390）的筆電，只要兩個程式同時在內顯上跑 AI 推論，
就會硬重置。沒有藍畫面，沒有核心訊息，機器直接重開。到目前為止發生了 38 次，Windows 和
Linux 都有，用過三套不同的 GPU 軟體堆疊。其中三次 GPU 上只有一個程式。每次韌體留下的
machine check 紀錄都一樣（MC bank 4，status `0xBA00000008270402`）。

我需要知道這是單一機器的問題，還是整個平台的問題。如果你有
**Core Ultra 系列 3（Panther Lake）** 處理器的筆電，花 20 分鐘就能回答這個問題。

## 警告

在有問題的機器上，這個測試會以**硬重置**收場，和長按電源鍵一樣。有一次重置後機器沒有
自己開機，要手動按電源鍵。請先存檔並關掉其他程式。不要在正在做重要工作的機器上跑。

## 怎麼跑

Windows 和 Linux 用同一支腳本（它會自己判斷）。模型大約佔 2 GB 磁碟空間。

用 `git clone https://github.com/WinePaster/arc-b390-reset-repro` 取得檔案（或從綠色的
「Code」按鈕下載 ZIP），然後在那個資料夾裡執行下面的指令。

有 [uv](https://docs.astral.sh/uv/) 的話只要一行，而且不會在系統的 Python 裡安裝任何東西：

```
uv run repro.py
```

沒有 uv（Python 3.10 到 3.13）：

```
pip install openvino-genai==2026.4.1.0 huggingface_hub
python repro.py
```

OpenVINO 的版本固定在重現出重置的那一版。

它會下載兩個公開模型（`OpenVINO/Qwen3-1.7B-int4-ov`、`OpenVINO/whisper-small-int8-ov`），
然後兩個一起在 GPU 上跑 20 分鐘。

- **機器撐過去：** 結束時印出一段結果。
- **機器重置：** 開機後再跑一次同樣的指令。它會發現上一次沒跑完，並印出結果。在 Linux 上
  它還會讀取韌體的錯誤紀錄（這一步會要你輸入 sudo 密碼），把解碼後的內容加進結果。

不管是哪一種，都請把那段結果貼到
[issue](https://github.com/WinePaster/arc-b390-reset-repro/issues/new)，中文或英文都可以。
「沒有重置」和「重置了」一樣有用。

下面是原始機器最近一次的結果（只跑 Whisper，2026-12-01）：

```
=== igpu dual-load test result ===
result:    MACHINE WENT DOWN DURING THE TEST after 19 s under load
workloads: whisper on GPU
requests:  whisper=322
started:   2026-12-01 04:19:39  last sign of life: 04:20:00
machine:   HP HP ZHAN99 Air 14 G2i AI+
bios:      Y70 Ver. 01.02.08 08/04/2026
cpu:       Intel(R) Core(TM) Ultra X7 358H  microcode 0x11d
gpu:       Intel(R) Graphics [0xb086] (iGPU)  driver ['xe']
os:        Linux-7.2.15-4-omarchy-x86_64-with-glibc2.44
openvino:  2026.4.1-22982-e213a147257-releases/2026/4 / genai 2026.4.1.0-3408-ab01d1771e4
firmware:  records[03:7752,08:5772,3e:360,3d:2080,01:2320,17:40,11:4096]
    1,160.2 s since power-on (0.01 days)
    MCA status 0xba00000008270402  MSCOD=0x0827 MCACOD=0x0402  [VAL UC EN MISCV PCC]  logged 155.5 us before the record
    crash reason 0x10004 [error+ierr]
    bank 4 (Intel layout): status=0xba00000008270402 addr=0x0 misc=0x0
    reset cause: global_req=[pmc_fw+pchpwr_flr] global_cause=[pmc_fw] fw_cause=[scratch16] host_reset=[cf9]
===================================
```

結果裡有機器型號、BIOS 版本、CPU、微碼、GPU 驅動程式、作業系統和 OpenVINO 的版本，
沒有序號、主機名稱或使用者名稱。

## 如果重置了：韌體紀錄

韌體紀錄可以證明是同一個故障。要找的是這一行：
`bank 4 (Intel layout): status=0xba00000008270402`。

**Linux：** 第二次執行會自動處理，前提是那是重置後的第一次開機（再重開一次，紀錄就
沒了）。手動做法：

```
python repro.py --firmware
```

**Windows：** 重置後任何時候都可以，在系統管理員的 PowerShell 裡：

```
powershell -ExecutionPolicy Bypass -File get-whea.ps1
python bert_decode.py whea-records\*fatal*.cper
```

請貼上解碼器的輸出。不要把原始的 `.bin` / `.cper` 檔附到公開的 issue，除非你不介意公開
自己機器的原始韌體傾印。

一般的 CPER 解析器在這裡幫不上忙：這筆紀錄是「Firmware Error Record Reference」，裡面
包的是 Intel Crash Log，不是標準的 machine check 區段。

## 選項

```
python repro.py --minutes 10      跑短一點
python repro.py --mode llm        對照組：只跑一個工作負載
python repro.py --mode whisper    對照組：只跑一個工作負載
python repro.py --report          再印一次上次的結果
python repro.py --firmware [FILE] 解碼這次開機的韌體紀錄，或解碼存下來的檔案
```

在原始機器上，`--mode llm` 跑滿 20 分鐘沒有重置，但 `--mode whisper` 試了兩次都重置
（167 秒後和 19 秒後）。所以只跑一個工作負載不算安全的對照組。

## 現況

- 最初的故障是用非公開的 LLM 匯出檔和非公開的音訊看到的。這個工具包換成公開模型和一段
  公開音訊。在原始機器的 Linux 上（2026-12-01），**6 次裡有 5 次重置**：兩個工作負載
  一起跑的在 59 秒、150 秒和 177 秒後，只跑 Whisper 的在 167 秒和 19 秒後。只跑 LLM 的
  跑滿 20 分鐘。這 5 次留下的韌體紀錄都相同（`0xBA00000008270402`）。原始機器還沒在
  Windows 上跑過這個工具包。
- **第二台機器沒有重置。** 一台同樣 CPU 的 VAIO VJS4R2（Windows 11，顯示驅動程式
  32.0.101.9175，微碼 0x11C）在 2026-12-01 兩個工作負載一起跑滿 20 分鐘。這只是一次，
  而且負載不等量：它每秒處理約 3.3 個 Whisper 請求，原始機器約 8.7 個。所以還不能回答
  「單一機器還是整個平台」。
- 微碼沒有修好它：177 秒和 19 秒那兩次用的是 Linux 載入的 Intel 微碼 0x11D
  （2026-11-10 釋出），其他幾次是 0x11C。
- `uv run repro.py` 只用 CPU 裝置檢查過。Linux 的其餘流程用 19 秒那次在 GPU 上從頭到尾
  檢查過：重置、再跑一次腳本、結果連同解碼後的韌體紀錄一起印出來。
- `repro.py` 的 Windows 部分跑過一次（上面那台第二台機器）：跑滿 20 分鐘並印出結果。那次
  微碼印成了原始位元組（`1c 01 00 00`，也就是 0x11C）；這已經修正，修正後還沒在 Windows 上
  跑過。「重置後再跑一次」的流程還沒在 Windows 上走過。
- `get-whea.ps1` 從沒執行過。已確認紀錄在 `Microsoft-Windows-Kernel-WHEA/Errors` 記錄檔裡
  （不在 System / WHEA-Logger），腳本讀的就是這裡，但腳本本身沒測過。在原始機器上它應該
  會找到 32 筆 fatal 紀錄。
- 結果有機率性。跑一次 20 分鐘沒事，不能證明機器沒問題。

## 授權

MIT，見 `LICENSE`。
