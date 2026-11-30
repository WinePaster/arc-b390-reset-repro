#!/usr/bin/env python3
"""Summarize an Intel Crash Log boot error record. Reads a Linux BERT dump or a Windows .cper file.

    sudo cat /sys/firmware/acpi/tables/data/BERT > BERT.bin     (Linux, after the reset, before the next reboot)
    python bert_decode.py BERT.bin [more files...]

Prints the sub-record layout, the time since power-on, and the machine-check status found in the record.
Field offsets were worked out by comparing 32 records from one machine (Core Ultra X7 358H).
They are not from Intel documentation and may be wrong on other CPUs: check the layout line first.
"""
import glob, struct, sys, os

MAIN = 0x43086385


def sections(b):
    if b[:4] == b"CPER":  # Windows: full CPER record, 128-byte header + 72 bytes per section descriptor
        n = struct.unpack_from("<H", b, 10)[0]
        return [b[o:o + l] for o, l in (struct.unpack_from("<II", b, 128 + 72 * i) for i in range(n))]
    # Linux: ACPI BERT region, 20-byte status block + 72-byte header per section (the kernel zeroes block_status after reading)
    dl = struct.unpack_from("<I", b, 12)[0]; p = 20; out = []
    while p < 20 + dl:
        l = struct.unpack_from("<I", b, p + 24)[0]; out.append(b[p + 72:p + 72 + l]); p += 72 + l
    return out


def records(sec):
    d = sec[32:]; p = 0  # first 32 bytes: Firmware Error Record Reference header
    while p + 8 <= len(d):
        ver, sz = struct.unpack_from("<II", d, p)
        if ver in (0, 0xFFFFFFFF) or sz == 0 or p + sz * 4 > len(d): break
        yield ver, d[p:p + sz * 4]; p += sz * 4


def status_bits(s):
    names = [(63, "VAL"), (62, "OVER"), (61, "UC"), (60, "EN"), (59, "MISCV"), (58, "ADDRV"), (57, "PCC")]
    return " ".join(n for bit, n in names if s >> bit & 1)


# Bit names below are Intel's, from github.com/intel/crashlog (lib/collateral/PTL: MCA and PMC_RST layouts).
REASON = {0: "cold_warm_reset", 1: "global_reset", 2: "error", 3: "manually_initiated", 4: "core", 5: "pmc",
          16: "ierr", 17: "umc", 18: "pcode", 19: "umcnf"}
GBLRST = dict(enumerate("secure_policy_err pbo pmc_unc_err socs_thrm me_pbo socn_thrm megbl lt_reset pmc_wdt me_wdt pmc_fw "
                        "pchpwr_flr syspwr_flr ish mia_uxs_err mia_ux_err cpu_thrm_wdt me_unc_err adr_gpio ocwdt_noicc ocwdt_icc "
                        "cse_hec_unc_err pmc_sram_unc_err pmc_irom_parity pmc_rf_fusa_err compute_thrm gfx_thrm base_thrm "
                        "gpsb_link_int_err bit29 ese_gblrst_req".split()))
FWRST = dict(enumerate("host_reset_timeout sx_entry_timeout host_rst_prom hsmb_msg pmc_3strike scratch5 pmc_dma_error bit7 "
                       "espi_type7 espi_type8 pmc_iosf_sb_err scratch11 lpm_fw_err bscan_mode slp_lvl_rsp_err scratch15 scratch16 "
                       "scratch17 scratch18 scratch19 scratch20 scratch21 scratch22 scratch23".split()))
HOSTRST = dict(enumerate("bit0 cf9 sysrst ltrst bit4 bit5 tco_wdt bit7 mi_hr hi_prpc mi_hrpd ve_wdt hsmb_hr hsmb_hrpc lt_slperr "
                         "gbl_to_host espi_rwopc espi_rwpc".split()))


def bits(v, table):
    return "+".join(table.get(i, f"bit{i}") for i in range(32) if v >> i & 1) or "none"


def summarize(data, name):
    """One block of text for one record (the bytes of a BERT dump or a .cper file)."""
    recs = [r for s in sections(data) for r in records(s)]
    shape = ",".join(f"{v >> 24 & 0x3f:02x}:{len(d)}" for v, d in recs)
    line = f"{name}  records[{shape}]"
    for v, d in recs:
        if v == MAIN and len(d) >= 3224:
            up = struct.unpack_from("<Q", d, 8)[0] / 1e8
            st, st_t = struct.unpack_from("<QQ", d, 3208)
            line += (f"\n    {up:,.1f} s since power-on ({up / 86400:.2f} days)"
                     f"\n    MCA status {st:#018x}  MSCOD={st >> 16 & 0xffff:#06x} MCACOD={st & 0xffff:#06x}  [{status_bits(st)}]"
                     f"  logged {(struct.unpack_from('<Q', d, 8)[0] - st_t) * 10 / 1000:.1f} us before the record")
        if v >> 24 & 0x3f == 0x3e and len(d) == 360:  # MCA record, Intel layout MCA/132: bank4 ctl/ctl2/status/addr/misc at 316
            reason = struct.unpack_from("<I", d, 20)[0]
            ctl, ctl2, st4, addr, misc = struct.unpack_from("<5Q", d, 316)
            line += (f"\n    crash reason {reason:#x} [{bits(reason, REASON)}]"
                     f"\n    bank 4 (Intel layout): status={st4:#018x} addr={addr:#x} misc={misc:#x}")
        if v >> 24 & 0x3f == 0x17 and len(d) >= 28:  # PMC_RST record, Intel layout PMC_RST/1
            req, cause, fw, host = struct.unpack_from("<4I", d, 8)
            line += (f"\n    reset cause: global_req=[{bits(req, GBLRST)}] global_cause=[{bits(cause, GBLRST)}]"
                     f" fw_cause=[{bits(fw, FWRST)}] host_reset=[{bits(host, HOSTRST)}]")
    return line


if __name__ == "__main__":
    for path in (p for a in sys.argv[1:] for p in (sorted(glob.glob(a)) or [a])):  # Windows shells do not expand *
        print(summarize(open(path, "rb").read(), os.path.basename(path)))
