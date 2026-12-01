#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["openvino-genai==2026.4.1.0", "huggingface_hub"]  # the version the reset was reproduced with
# ///
"""Dual GPU-inference load test for Intel integrated graphics (OpenVINO GenAI).

Runs a small LLM and Whisper on the same GPU at the same time and records whether
the machine survives. Progress is written to disk every second, so if the machine
resets, the next run of this script can tell you how far it got.

    uv run repro.py                 # 20 minutes, LLM + Whisper on GPU (uv installs the two packages)
  or:
    pip install openvino-genai==2026.4.1.0 huggingface_hub
    python repro.py
    python repro.py --minutes 10
    python repro.py --mode llm      # control: only one workload
    python repro.py --report        # print the result of the last run again
    python repro.py --firmware      # read and decode the firmware error record of this boot (Linux)

WARNING: on an affected machine this test ends in a hard reset, exactly like
holding the power button. Save your work and close other programs first.
"""
import argparse, json, os, platform, subprocess, sys, threading, time, urllib.request, wave

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(HERE, "models")
LOG = os.path.join(HERE, "last-run.jsonl")
RESULTS = os.path.join(HERE, "results")
MODELS = {"llm": "OpenVINO/Qwen3-1.7B-int4-ov", "whisper": "OpenVINO/whisper-small-int8-ov"}
WAV_URL = "https://storage.openvinotoolkit.org/models_contrib/speech/2021.2/librispeech_s5/how_are_you_doing_today.wav"
WAV = os.path.join(MODEL_DIR, "sample.wav")
BERT = "/sys/firmware/acpi/tables/data/BERT"  # Linux: exists only on the first boot after a hardware error
WHISPER_DELAY = 20  # seconds between starting the LLM and starting Whisper

SYSTEM = ('You turn a customer request into JSON: {"kind":"order|ask|other",'
          '"lines":[{"item":"...","qty":1}]}. Output JSON only.')
SENTENCES = [
    "One bowl of pork ramen with an extra egg, please.",
    "Can I get two miso ramen and one plate of dumplings?",
    "What time do you close tonight?",
    "I'd like the spicy noodles, firm, no green onion.",
    "Do you have anything vegetarian?",
    "Three soy sauce ramen, one with extra pork.",
    "Is there a restroom here?",
    "Cancel the dumplings and add a beer instead.",
    "The weather is nice today.",
    "One large tonkotsu, extra noodles, and a soft-boiled egg.",
    "How long is the wait for a table of four?",
    "Same as last time, but make it two.",
]


# ---------------------------------------------------------------- workers

def worker_llm(device, until):
    import openvino_genai as og
    pipe = og.LLMPipeline(os.path.join(MODEL_DIR, "llm"), device)
    cfg = og.GenerationConfig(max_new_tokens=48, do_sample=False)
    print("ready", flush=True)
    n = 0
    while time.time() < until:
        s = SENTENCES[n % len(SENTENCES)]
        prompt = (f"<|im_start|>system\n{SYSTEM}<|im_end|>\n<|im_start|>user\n{s} /no_think<|im_end|>\n"
                  "<|im_start|>assistant\n<think>\n\n</think>\n\n")
        pipe.generate(prompt, cfg)
        n += 1
        print(n, flush=True)


def worker_whisper(device, until):
    import numpy as np, openvino_genai as og
    with wave.open(WAV, "rb") as w:
        assert w.getframerate() == 16000 and w.getsampwidth() == 2, "sample.wav must be 16 kHz 16-bit"
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        if w.getnchannels() > 1:
            pcm = pcm.reshape(-1, w.getnchannels())[:, 0]
    audio = (pcm.astype(np.float32) / 32768.0).tolist()
    pipe = og.WhisperPipeline(os.path.join(MODEL_DIR, "whisper"), device)
    print("ready", flush=True)
    n = 0
    while time.time() < until:
        pipe.generate(audio)
        n += 1
        print(n, flush=True)


# ---------------------------------------------------------------- system info

def boot_time():
    if sys.platform.startswith("linux"):
        return time.time() - float(open("/proc/uptime").read().split()[0])
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.GetTickCount64.restype = ctypes.c_uint64
        return time.time() - ctypes.windll.kernel32.GetTickCount64() / 1000.0
    return 0.0


def read(path):
    try:
        return open(path).read().strip()
    except OSError:
        return ""


def sysinfo(device):
    """Hardware and software versions. No serial number, no host name, no user name."""
    info = {"os": platform.platform(), "python": platform.python_version()}
    try:
        import openvino as ov, openvino_genai as og
        info["openvino"] = ov.__version__; info["openvino_genai"] = og.__version__
        core = ov.Core()
        info["devices"] = core.available_devices
        if device in core.available_devices or device.split(".")[0] in core.available_devices:
            info["device_name"] = core.get_property(device, "FULL_DEVICE_NAME")
    except Exception as e:
        info["openvino_error"] = repr(e)
    try:
        if sys.platform.startswith("linux"):
            d = "/sys/class/dmi/id/"
            info["machine"] = f"{read(d + 'sys_vendor')} {read(d + 'product_name')}"
            info["bios"] = f"{read(d + 'bios_version')} {read(d + 'bios_date')}"
            cpu = read("/proc/cpuinfo")
            for key, name in (("model name", "cpu"), ("microcode", "microcode")):
                for line in cpu.splitlines():
                    if line.startswith(key):
                        info[name] = line.split(":", 1)[1].strip(); break
            for card in sorted(os.listdir("/sys/class/drm")):
                link = f"/sys/class/drm/{card}/device/driver"
                if card.startswith("card") and "-" not in card and os.path.islink(link):
                    info.setdefault("gpu_driver", []).append(os.path.basename(os.readlink(link)))
        elif sys.platform == "win32":
            ps = ("$c=Get-CimInstance Win32_ComputerSystem;$b=Get-CimInstance Win32_BIOS;"
                  "$p=Get-CimInstance Win32_Processor|Select-Object -First 1;"
                  "$u=(Get-ItemProperty 'HKLM:\\HARDWARE\\DESCRIPTION\\System\\CentralProcessor\\0').'Update Revision';"
                  "@{machine=\"$($c.Manufacturer) $($c.Model)\";bios=\"$($b.SMBIOSBIOSVersion) $($b.ReleaseDate.ToString('yyyy-MM-dd'))\";"
                  "cpu=$p.Name;microcode=(($u|ForEach-Object{$_.ToString('x2')}) -join ' ');"
                  "gpu_driver=@(Get-CimInstance Win32_VideoController|ForEach-Object{\"$($_.Name) $($_.DriverVersion)\"})}|ConvertTo-Json -Compress")
            out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=60).stdout
            info.update(json.loads(out))
            info["microcode"] = win_microcode(info.get("microcode", ""))
    except Exception as e:
        info["sysinfo_error"] = repr(e)
    return info


def win_microcode(text):
    """Registry 'Update Revision' bytes ('1c 01 00 00', little-endian) -> '0x11c', as Linux prints it."""
    try:
        rev = int.from_bytes(bytes.fromhex(text.replace(" ", "")), "little")
    except (AttributeError, ValueError):
        return text
    if rev >> 32 and not rev & 0xFFFFFFFF:      # 8-byte form keeps the revision in the upper half
        rev >>= 32
    return hex(rev) if rev else text


# ---------------------------------------------------------------- run log

def log(rec):
    """Append one JSON line and force it to disk, so it survives a reset."""
    rec["t"] = round(time.time(), 3)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush(); os.fsync(f.fileno())


def load_log():
    if not os.path.exists(LOG):
        return []
    out = []
    for line in open(LOG, encoding="utf-8"):
        try:
            out.append(json.loads(line))
        except ValueError:
            pass  # a half-written last line after a reset
    return out


def firmware_record(path=None):
    """The error record the firmware left after a reset, decoded. Returns (text, raw bytes or None)."""
    try:
        from bert_decode import summarize
    except ImportError:
        return "firmware:  bert_decode.py is not next to repro.py, record not read", None
    manual = f"firmware:  not read. Run:  sudo cat {BERT} > BERT.bin  then  python repro.py --firmware BERT.bin"
    if path:
        raw = open(path, "rb").read()
    elif sys.platform == "win32":
        return ("firmware:  on Windows run get-whea.ps1 as Administrator, then  "
                "python bert_decode.py whea-records\\*fatal*.cper", None)
    elif not os.path.exists(BERT):
        return "firmware:  no error record on this boot (Linux keeps it only for the first boot after the reset)", None
    else:
        try:
            raw = open(BERT, "rb").read()
        except PermissionError:
            if not sys.stdin.isatty():
                return manual, None
            print(f"\nThe firmware error record needs root to read. Running:  sudo cat {BERT}", flush=True)
            try:
                raw = subprocess.run(["sudo", "cat", BERT], stdout=subprocess.PIPE).stdout
            except (OSError, KeyboardInterrupt):
                raw = b""
            if not raw:
                return manual, None
    try:
        return summarize(raw, "firmware:"), raw
    except Exception as e:
        return f"firmware:  record read but not decoded ({e!r})", raw


def report(recs, extra=""):
    start = next((r for r in recs if r.get("ev") == "start"), None)
    if not start:
        return "No run recorded yet."
    beats = [r for r in recs if r.get("ev") == "beat"]
    end = next((r for r in recs if r.get("ev") == "end"), None)
    last = beats[-1] if beats else start
    modes = [k for k in ("llm", "whisper") if k in start["workloads"]]
    # "load time" = seconds during which every requested workload had finished at least one request
    loaded = [b for b in beats if all(b.get(k, 0) > 0 for k in modes)]
    load_s = round(loaded[-1]["t"] - loaded[0]["t"]) if loaded else 0
    if end:
        result = {"completed": f"NO RESET in {start['minutes']} min ({load_s} s under load)",
                  "interrupted": f"INTERRUPTED by user after {load_s} s under load (not a result)",
                  }.get(end["status"], f"TEST FAILED TO RUN: {end.get('detail', end['status'])}")
    elif boot_time() > last["t"] - 5:
        result = f"MACHINE WENT DOWN DURING THE TEST after {load_s} s under load"
    else:
        result = f"TEST PROCESS STOPPED after {load_s} s under load, machine did not reboot (not a result)"
    i = start["info"]
    lines = ["=== igpu dual-load test result ===",
             f"result:    {result}",
             f"workloads: {'+'.join(modes)} on {start['device']}",
             f"requests:  " + ", ".join(f"{k}={last.get(k, 0)}" for k in modes),
             f"started:   {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(start['t']))}  last sign of life: "
             f"{time.strftime('%H:%M:%S', time.localtime(last['t']))}",
             f"machine:   {i.get('machine', '?')}",
             f"bios:      {i.get('bios', '?')}",
             f"cpu:       {i.get('cpu', '?')}  microcode {i.get('microcode', '?')}",
             f"gpu:       {i.get('device_name', '?')}  driver {i.get('gpu_driver', '?')}",
             f"os:        {i.get('os', '?')}",
             f"openvino:  {i.get('openvino', '?')} / genai {i.get('openvino_genai', '?')}",
             *([extra] if extra else []),
             "==================================="]
    return "\n".join(lines)


def archive(extra="", raw=None):
    """Move the finished log into results/ so the next run starts clean."""
    recs = load_log()
    if not recs:
        return
    os.makedirs(RESULTS, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(recs[0]["t"]))
    os.replace(LOG, os.path.join(RESULTS, f"{stamp}.jsonl"))
    with open(os.path.join(RESULTS, f"{stamp}.txt"), "w", encoding="utf-8") as f:
        f.write(report(recs, extra) + "\n")
    if raw:
        with open(os.path.join(RESULTS, f"{stamp}.BERT.bin"), "wb") as f:
            f.write(raw)


# ---------------------------------------------------------------- main

def setup(modes):
    try:
        import openvino_genai  # noqa: F401
        from huggingface_hub import snapshot_download
    except ImportError as e:
        sys.exit(f"Missing package ({e.name}). Run:  pip install openvino-genai==2026.4.1.0 huggingface_hub")
    os.makedirs(MODEL_DIR, exist_ok=True)
    for k in modes:
        d = os.path.join(MODEL_DIR, k)
        if not os.path.exists(os.path.join(d, ".complete")):
            print(f"Downloading {MODELS[k]} ...", flush=True)
            snapshot_download(MODELS[k], local_dir=d)
            open(os.path.join(d, ".complete"), "w").close()
    if "whisper" in modes and not os.path.exists(WAV):
        print("Downloading sample audio ...", flush=True)
        urllib.request.urlretrieve(WAV_URL, WAV + ".part"); os.replace(WAV + ".part", WAV)


def pump(proc, name, state):
    for line in proc.stdout:
        line = line.strip()
        if line == "ready":
            state[name + "_ready"] = True
        elif line.isdigit():
            state[name] = int(line)
        elif line:
            state.setdefault(name + "_out", []).append(line); del state[name + "_out"][:-8]


def run(a):
    modes = ["llm", "whisper"] if a.mode == "both" else [a.mode]
    prev = load_log()
    if prev and not any(r.get("ev") == "end" for r in prev):
        fw, raw = firmware_record() if "MACHINE WENT DOWN" in report(prev) else ("", None)
        text = report(prev, fw)
        archive(fw, raw)
        print("The previous run did not finish:\n\n" + text +
              "\n\nIf the machine restarted by itself, that is the failure this test looks for.\n"
              "Please share the block above. Run the script again to start a new test.")
        return 0
    archive()
    setup(modes)
    until = time.time() + a.minutes * 60
    print(f"\nStarting {'+'.join(modes)} on {a.device} for {a.minutes:g} minutes.\n"
          "If this machine is affected it will reset without warning. Ctrl+C stops the test.\n", flush=True)
    log({"ev": "start", "minutes": a.minutes, "device": a.device, "workloads": modes, "info": sysinfo(a.device)})
    state, procs = {}, {}

    def spawn(k):
        p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--worker", k, "--device", a.device,
                              "--until", str(until)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        procs[k] = p
        threading.Thread(target=pump, args=(p, k, state), daemon=True).start()

    status, detail, t0, last_print = "completed", "", time.time(), 0.0
    try:
        spawn(modes[0])
        while True:
            time.sleep(1)
            if len(modes) > 1 and modes[1] not in procs and time.time() - t0 >= WHISPER_DELAY:
                spawn(modes[1])
            log({"ev": "beat", **{k: state.get(k, 0) for k in modes}})
            if time.time() - last_print >= 10:
                last_print = time.time()
                print(f"  {int(time.time() - t0):5d} s  " + "  ".join(f"{k}: {state.get(k, 0)} requests" for k in modes), flush=True)
            failed = [k for k, p in procs.items() if p.poll() not in (None, 0)]
            if failed:
                status = "worker-failed"
                detail = f"{failed[0]} exited with code {procs[failed[0]].returncode}: " + " | ".join(state.get(failed[0] + "_out", []))
                break
            if len(procs) == len(modes) and all(p.poll() == 0 for p in procs.values()):
                break
    except KeyboardInterrupt:
        status = "interrupted"
    for p in procs.values():
        if p.poll() is None:
            p.terminate()
    log({"ev": "end", "status": status, "detail": detail})
    print("\n" + report(load_log()))
    return 0 if status == "completed" else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--minutes", type=float, default=20)
    ap.add_argument("--mode", choices=["both", "llm", "whisper"], default="both")
    ap.add_argument("--device", default="GPU", help="OpenVINO device (GPU, GPU.1, CPU ...)")
    ap.add_argument("--report", action="store_true", help="print the result of the last run and exit")
    ap.add_argument("--firmware", nargs="?", const="", metavar="FILE",
                    help="decode the firmware error record of this boot, or of a saved BERT.bin / .cper file")
    ap.add_argument("--worker", choices=["llm", "whisper"], help=argparse.SUPPRESS)
    ap.add_argument("--until", type=float, help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.worker:
        (worker_llm if a.worker == "llm" else worker_whisper)(a.device, a.until)
    elif a.firmware is not None:
        print(firmware_record(a.firmware or None)[0])
    elif a.report:
        recs = load_log()
        if not recs and os.path.isdir(RESULTS):
            txt = sorted(f for f in os.listdir(RESULTS) if f.endswith(".txt"))
            print(open(os.path.join(RESULTS, txt[-1]), encoding="utf-8").read() if txt else "No run recorded yet.")
        else:
            print(report(recs))
    else:
        sys.exit(run(a))
