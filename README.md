# Does your Panther Lake laptop reset under dual GPU inference?

**English** | [繁體中文](README.zh-TW.md)

**The reset path is validated on Linux only so far: see "Status" at the bottom.**

One laptop with a Core Ultra X7 358H (Arc B390 integrated graphics) hard-resets when two
programs run AI inference on the integrated GPU at the same time. No blue screen, no kernel
message: the machine just restarts. It has happened 39 times, on Windows and on Linux, with
three different GPU software stacks. Three times it happened with only one program on the GPU. Every time the firmware leaves the same machine-check
record behind (MC bank 4, status `0xBA00000008270402`).

I need to know whether this is one bad unit or the platform. If you have a laptop with a
**Core Ultra series 3 (Panther Lake)** processor, 20 minutes of your time answers that.

## Warning

On an affected machine this test ends in a **hard reset**, the same as holding the power
button. Once the machine stayed off afterwards and had to be switched on by hand. Save your work and close everything else first. Do not run it on a machine that is
doing something you care about.

## Run it

Windows or Linux, same script (it checks which one it is on). About 2 GB of disk for the models.

Get the files with `git clone https://github.com/WinePaster/arc-b390-reset-repro` (or download the
ZIP from the green "Code" button) and run the commands below in that folder.

With [uv](https://docs.astral.sh/uv/) it is one command, and nothing is installed into your system Python:

```
uv run repro.py
```

Without uv (Python 3.10 to 3.13):

```
pip install openvino-genai==2026.4.1.0 huggingface_hub
python repro.py
```

The OpenVINO version is pinned to the one the reset was reproduced with.

It downloads two public models (`OpenVINO/Qwen3-1.7B-int4-ov`, `OpenVINO/whisper-small-int8-ov`),
then runs both on the GPU for 20 minutes.

- **Machine survives:** it prints a result block at the end.
- **Machine resets:** after it boots, run the same command again. It notices the unfinished
  run and prints the result block. On Linux it also reads the firmware error record (it asks
  for your sudo password to do that) and adds the decoded lines to the block.

Either way, please paste the result block into
[an issue](https://github.com/WinePaster/arc-b390-reset-repro/issues/new). A "no reset" result
is as useful as a reset.

This is a block from the original machine (Whisper alone, 2026-12-01):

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

The block contains the machine model, BIOS version, CPU, microcode, GPU driver, OS and
OpenVINO versions. It does not contain a serial number, host name or user name.

## If it reset: the firmware record

The firmware record is what proves it is the same fault. The line to look for is
`bank 4 (Intel layout): status=0xba00000008270402`.

**Linux:** the second run does this for you, as long as it is the first boot after the reset
(the record is gone after the next reboot). To do it by hand:

```
python repro.py --firmware
```

**Windows**, any time after the reset, in an Administrator PowerShell:

```
powershell -ExecutionPolicy Bypass -File get-whea.ps1
python bert_decode.py whea-records\*fatal*.cper
```

Paste the decoder output. Do not attach the raw `.bin` / `.cper` files to a public issue
unless you are comfortable sharing a raw firmware dump from your machine.

A generic CPER parser will not help here: the record is a "Firmware Error Record Reference"
wrapping an Intel Crash Log, not a standard machine-check section.

## Options

```
python repro.py --minutes 10      shorter run
python repro.py --mode llm        control: one workload only
python repro.py --mode whisper    control: one workload only
python repro.py --report          print the last result again
python repro.py --firmware [FILE] decode the firmware record of this boot, or of a saved file
```

On the original machine `--mode llm` ran 20 minutes without a reset, but `--mode whisper`
went down both times it was tried (after 167 s and after 19 s). So the single-workload modes
are not safe controls.

## Status

- The original failure was seen with a private LLM export and private audio. This kit swaps
  in public models and one public audio clip. On the original machine, on Linux, at the
  default power limits (2026-12-01), **it went down in 5 runs out of 6**: both workloads
  after 59 s, 150 s and 177 s, Whisper alone after 167 s and 19 s. LLM alone ran the full
  20 minutes. All five left the same firmware record (`0xBA00000008270402`). On the original
  machine it has not been run on Windows yet.
- **Lowering the package power limit far enough stopped it, once.** Same machine, both
  workloads, 2026-12-02, limits set through the Linux powercap interface (the defaults are
  PL1 48 W, PL2 65 W):
  - PL1 = PL2 = 30 W: went down after 172 s, same firmware record. The limit held (package
    power averaged 30.0 W) and the load was unchanged (247 LLM and 1477 Whisper requests,
    against 247 and 1507 in the 177 s run without a limit).
  - PL1 = 20 W, PL2 = 25 W: **ran the full 20 minutes**, 1506 LLM and 8388 Whisper requests.
    That is 98% of the LLM rate and 82% of the Whisper rate, and more than five times the
    requests of any two-workload run that went down.

  What differed between the two, besides package power (30.0 W against 20.2 W average): the
  GPU reached its maximum frequency (2500 MHz) in 15% of the samples at 30 W and never at
  20 / 25 W (it peaked at 2300 MHz); GPU power averaged 13.6 W against 10.0 W; CPU core power
  10.6 W against 4.6 W. In the earlier runs without a limit the GPU sat at 2500 MHz the whole
  time. One run each, so this is a lead, not a conclusion: it points at the operating point
  (GPU frequency / voltage or package power), not at the amount of work.
- **A second machine did not reset.** A VAIO VJS4R2 with the same CPU (Windows 11, graphics
  driver 32.0.101.9175, microcode 0x11C) ran both workloads for the full 20 minutes twice.
  The faster of the two runs, in the Windows performance power mode, finished with 1458 LLM
  and 6225 Whisper requests: about 95% of the original machine's LLM rate and about 60% of
  its Whisper rate (5.3 Whisper requests per second against 8.7). Whisper alone, the fastest
  trigger on the original machine, has not been run on it yet.
  This does not settle "one bad unit or the platform". It is a different vendor and a
  different OS, and its Whisper rate is below the 7.1 per second at which the original
  machine itself survived with the power limit lowered. So the second machine may simply be
  running at a lower operating point; its GPU frequency and package power during the run
  were not recorded.
- Microcode does not fix it: the 177 s and 19 s runs and both power-limit runs were with
  Intel microcode 0x11D (released 2026-11-10) loaded by Linux; the others were with 0x11C.
- `uv run repro.py` was checked on the CPU device only. The rest of the Linux path was
  checked end to end on the GPU with the 19 s run: reset, run the script again, and the
  result block came out with the decoded firmware record attached.
- The Windows path of `repro.py` has run once (the second machine above): the full 20 minutes
  and the result block. That run printed the microcode as raw bytes (`1c 01 00 00`, which is
  0x11C); this is fixed, and the fix has not been run on Windows yet. Reset, then run again,
  has not been exercised on Windows.
- `get-whea.ps1` has never been run. The records are confirmed to live in the `Microsoft-Windows-Kernel-WHEA/Errors` log (not in System / WHEA-Logger), which the script reads, but the script itself is untested. On the original machine it should find 32 fatal records.
- The result is probabilistic. One clean 20-minute run does not prove a machine is unaffected.

## License

MIT, see `LICENSE`.
