"""Static source & build-flag scanner for legacy Linux vendor drivers.

Identifies:
  1. Legacy 3.x/4.x/5.x kernel API calls and which <vendorwrap/*.h> header
     resolves them automatically vs. which require a compat.c bridge or patch.
  2. Compiler-invisible runtime platform traps:
     - Stack-allocated buffers passed to SDIO, USB or streaming DMA APIs
       (fatal under CONFIG_VMAP_STACK on arm64/x86_64);
     - mmc_signal_sdio_irq() stalls on MMC_CAP2_SDIO_IRQ_NOTHREAD hosts;
     - Commented-out vendor HCI enqueue-wake flags and -Werror build flags.
  3. Precompiled .o/.a binary blobs and their unresolved external ABI.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
import re
from typing import Dict, List, Optional, Set, Tuple

from .elf_inspect import BlobReport, inspect_binary_file, load_kernel_symvers


@dataclass
class ApiFinding:
    rule_id: str
    category: str
    mode: str  # "header" (automatic via vendorwrap) or "manual" (compat.c / patch)
    header: Optional[str]
    summary: str
    count: int = 0
    locations: List[str] = field(default_factory=list)


@dataclass
class RuntimeTrap:
    trap_id: str
    severity: str  # "high" | "medium"
    location: str
    detail: str
    fix: str


@dataclass
class ScanReport:
    vendor_dir: str
    c_files: int = 0
    h_files: int = 0
    build_files: int = 0
    recommended_headers: List[str] = field(default_factory=list)
    needs_android_incdir: bool = False
    needs_proc_impl: bool = False
    api_findings: List[ApiFinding] = field(default_factory=list)
    traps: List[RuntimeTrap] = field(default_factory=list)
    blobs: List[BlobReport] = field(default_factory=list)
    vendor_sources: List[str] = field(default_factory=list)
    vendor_objects: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


# (rule_id, category, mode, header, regex, summary)
API_RULES: List[Tuple[str, str, str, Optional[str], re.Pattern[str], str]] = [
    (
        "module_supported_device",
        "core",
        "header",
        "vendorwrap/legacy_api.h",
        re.compile(r"\bMODULE_SUPPORTED_DEVICE\s*\("),
        "MODULE_SUPPORTED_DEVICE() removed in Linux 5.12",
    ),
    (
        "time32",
        "core",
        "header",
        "vendorwrap/legacy_api.h",
        re.compile(r"\b(?:getnstimeofday|get_monotonic_boottime|timespec_sub|timespec_to_ns)\s*\(|\bstruct\s+timespec\b"),
        "32-bit timespec / getnstimeofday() removed in Linux 5.6 (mapped to timespec64)",
    ),
    (
        "del_timer",
        "timers",
        "header",
        "vendorwrap/legacy_api.h",
        re.compile(r"\bdel_timer(?:_sync)?\s*\("),
        "del_timer() / del_timer_sync() removed in Linux 6.15 (mapped to timer_delete*)",
    ),
    (
        "init_timer",
        "timers",
        "manual",
        None,
        re.compile(r"\b(?:init_timer|setup_timer)\s*\("),
        "Legacy init_timer()/setup_timer(.data) removed in 4.15; convert to timer_setup() in compat/patches",
    ),
    (
        "vfs_set_fs",
        "vfs",
        "header",
        "vendorwrap/legacy_api.h",
        re.compile(r"\b(?:set_fs|get_fs|KERNEL_DS|vfs_read|vfs_write)\b"),
        "get_fs()/set_fs() and exported vfs_read()/vfs_write() removed in 5.10+",
    ),
    (
        "ioremap_nocache",
        "mmio",
        "header",
        "vendorwrap/legacy_api.h",
        re.compile(r"\bioremap_nocache\s*\("),
        "ioremap_nocache() removed in Linux 5.6 (mapped to ioremap)",
    ),
    (
        "pde_data",
        "procfs",
        "header",
        "vendorwrap/legacy_api.h",
        re.compile(r"\bPDE_DATA\s*\("),
        "PDE_DATA() replaced by pde_data() in Linux 5.17",
    ),
    (
        "class_create_2arg",
        "driver-core",
        "header",
        "vendorwrap/legacy_api.h",
        re.compile(r"\bclass_create\s*\([^,;\n]+,[^;\n]+\)"),
        "2-argument class_create(owner, name) changed to class_create(name) in Linux 6.4",
    ),
    (
        "sched_setscheduler",
        "sched",
        "header",
        "vendorwrap/legacy_api.h",
        re.compile(r"\bsched_setscheduler\s*\("),
        "sched_setscheduler() unexported in Linux 5.9 (mapped to sched_setattr_nocheck)",
    ),
    (
        "access_ok_3arg",
        "uaccess",
        "header",
        "vendorwrap/legacy_api.h",
        re.compile(r"\baccess_ok\s*\(\s*VERIFY_(?:READ|WRITE)\s*,"),
        "3-argument access_ok(VERIFY_*, addr, size) changed to 2-arg in Linux 5.0",
    ),
    (
        "of_property_u32_5arg",
        "of",
        "header",
        "vendorwrap/legacy_api.h",
        re.compile(r"\bof_property_for_each_u32\s*\([^,;\n]+,[^,;\n]+,[^,;\n]+,[^,;\n]+,[^;\n]+\)"),
        "5-argument of_property_for_each_u32() simplified to 3-arg in Linux 6.x",
    ),
    (
        "platform_irq_resource",
        "driver-core",
        "header",
        "vendorwrap/legacy_api.h",
        re.compile(r"\bplatform_get_resource(?:_byname)?\s*\([^;\n]*\bIORESOURCE_IRQ\b"),
        "platform_get_resource*(IORESOURCE_IRQ) returns NULL on DT nodes since Linux 5.18 (of_device_alloc)",
    ),
    (
        "pm_runtime_kconfig",
        "pm",
        "header",
        "vendorwrap/legacy_api.h",
        re.compile(r"\bCONFIG_PM_RUNTIME\b"),
        "CONFIG_PM_RUNTIME merged into CONFIG_PM in Linux 3.19; silent no-op leaves genpd off",
    ),
    (
        "mm_shrinker",
        "mm",
        "header",
        "vendorwrap/mm_compat.h",
        re.compile(r"\b(?:un)?register_shrinker\s*\("),
        "Embedded register_shrinker() removed in Linux 6.7 (bridged via shrinker_alloc trampoline)",
    ),
    (
        "mm_vma_helpers",
        "mm",
        "header",
        "vendorwrap/mm_compat.h",
        re.compile(r"\b(?:zap_vma_ptes|vm_insert_pfn|shmem_file_setup)\s*\("),
        "Legacy VMA/shmem APIs (vm_insert_pfn 4.20+, zap_vma_ptes & shmem_file_setup vma_flags_t 7.x)",
    ),
    (
        "vma_flags_mutation",
        "mm",
        "manual",
        "vendorwrap/mm_compat.h",
        re.compile(r"->\s*vm_flags\s*(?:\|=|&=)"),
        "vma->vm_flags became read-only in Linux 6.3; convert mutations to vm_flags_set()/vm_flags_clear()",
    ),
    (
        "dma_buf_ns",
        "dma-buf",
        "manual",
        None,
        re.compile(r"\bdma_buf_(?:attach|map_attachment|export)\s*\("),
        "DMA-BUF symbols require MODULE_IMPORT_NS(\"DMA_BUF\") on Linux 5.16+/6.13+",
    ),
    (
        "proc_create_fops",
        "procfs",
        "header",
        "vendorwrap/proc_compat.h",
        re.compile(r"\bproc_create(?:_data)?\s*\("),
        "proc_create*() expects struct proc_ops since Linux 5.6 instead of file_operations",
    ),
    (
        "create_proc_entry",
        "procfs",
        "manual",
        None,
        re.compile(r"\bcreate_proc_entry\s*\("),
        "2.6/3.x create_proc_entry() removed in 3.10; replace with proc_create_data()",
    ),
    (
        "pci_dma_legacy",
        "dma",
        "header",
        "vendorwrap/dma_compat.h",
        re.compile(r"\bpci_(?:alloc_consistent|free_consistent|map_single|unmap_single|map_sg|unmap_sg)\s*\(|\bPCI_DMA_(?:TODEVICE|FROMDEVICE|BIDIRECTIONAL)\b"),
        "Legacy pci_* DMA wrappers removed in Linux 5.18 (mapped to dma_* APIs)",
    ),
    (
        "sdio_io",
        "sdio",
        "header",
        "vendorwrap/sdio_compat.h",
        re.compile(r"\bsdio_(?:memcpy_fromio|memcpy_toio|readsb|writesb)\s*\(|\bmmc_signal_sdio_irq\s*\("),
        "SDIO bus transfers / IRQ signalling (stack-DMA bounce + NOTHREAD host fix)",
    ),
    (
        "usb_sync_io",
        "usb",
        "header",
        "vendorwrap/usb_compat.h",
        re.compile(r"\busb_(?:control_msg|bulk_msg|interrupt_msg)\s*\("),
        "USB synchronous transfers (stack/vmalloc DMA bounce under CONFIG_VMAP_STACK)",
    ),
    (
        "netif_napi_4arg",
        "net",
        "header",
        "vendorwrap/net_compat.h",
        re.compile(r"\bnetif_napi_add\s*\([^,;\n]+,[^,;\n]+,[^,;\n]+,[^;\n]+\)"),
        "4-argument netif_napi_add(..., weight) replaced by netif_napi_add_weight() in 6.1",
    ),
    (
        "random_ether_addr",
        "net",
        "header",
        "vendorwrap/net_compat.h",
        re.compile(r"\brandom_ether_addr\s*\("),
        "random_ether_addr() replaced by eth_random_addr()",
    ),
    (
        "mac80211_enums",
        "wifi",
        "header",
        "vendorwrap/mac80211_compat.h",
        re.compile(r"\bIEEE80211_BAND_[25]GHZ\b|\benum\s+ieee80211_band\b|\bieee80211_tx_status\s*\(|\brate_control_send_low\s*\("),
        "Pre-4.7/6.x mac80211 band enums, ieee80211_tx_status() or rate_control_send_low()",
    ),
    (
        "mac80211_ops_table",
        "wifi",
        "manual",
        None,
        re.compile(r"\bstruct\s+ieee80211_ops\b"),
        "struct ieee80211_ops signatures changed (MLO link_id, chanctx, wake_tx_queue); bridge in compat.c",
    ),
    (
        "mac80211_sta_mlo",
        "wifi",
        "manual",
        "vendorwrap/mac80211_compat.h",
        re.compile(r"->\s*(?:ht_cap|vht_cap|supp_rates)\b"),
        "Pre-MLO ieee80211_sta link fields moved under sta->deflink.* in Linux 6.0+",
    ),
    (
        "android_wakelock",
        "android-bsp",
        "header",
        "vendorwrap/android_bsp.h",
        re.compile(r"#\s*include\s*<linux/(?:wakelock|earlysuspend)\.h>|\bwake_lock_init\s*\(|\bregister_early_suspend\s*\("),
        "Out-of-tree Android BSP wakelock / early_suspend API (mapped to wakeup_source)",
    ),
    (
        "legacy_crypto_cipher",
        "crypto",
        "manual",
        None,
        re.compile(r"\bcrypto_alloc_(?:blkcipher|hash|cipher)\s*\("),
        "Removed synchronous crypto_blkcipher/crypto_hash/crypto_cipher API; bridge via lib/crypto",
    ),
    (
        "mach_headers",
        "soc-bsp",
        "manual",
        None,
        re.compile(r"#\s*include\s*<(?:mach|plat)/[^>]+>"),
        "Legacy ARM <mach/...> or <plat/...> SoC header removed on multiplatform mainline kernels",
    ),
]


def strip_c_comments(text: str) -> str:
    """Replace C block and line comments with spaces while keeping newlines intact."""
    def _repl(match: re.Match[str]) -> str:
        s = match.group(0)
        if s.startswith("/") and len(s) > 1 and s[1] in ("/", "*"):
            return "".join("\n" if ch == "\n" else " " for ch in s)
        return s

    pattern = re.compile(
        r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|//[^\n]*|/\*.*?\*/',
        re.DOTALL,
    )
    return pattern.sub(_repl, text)


_LOCAL_ARRAY_RE = re.compile(
    r"^\s*(?!static\b|extern\b|typedef\b|return\b)"
    r"(?:const\s+|volatile\s+|unsigned\s+|signed\s+|struct\s+\w+\s+)*"
    r"(?:u8|u16|u32|u64|s8|s16|s32|s64|__u8|__u16|__u32|__le16|__le32|uint8_t|uint16_t|uint32_t|char|int|short|long)\s+"
    r"([A-Za-z_]\w*)\s*\[[^\]]+\]",
    re.MULTILINE,
)

_LOCAL_SCALAR_RE = re.compile(
    r"^\s*(?!static\b|extern\b|typedef\b|return\b)"
    r"(?:unsigned\s+|signed\s+)*"
    r"(?:u8|u16|u32|u64|__u8|__u16|__u32|__le16|__le32|uint8_t|uint16_t|uint32_t|char|int|short|long)\s+"
    r"([A-Za-z_]\w*)\s*(?:=[^;]+)?;",
    re.MULTILINE,
)

# (call_name, zero_based_buf_arg_index, fix_header)
_DMA_SINKS: List[Tuple[str, int, str]] = [
    ("sdio_memcpy_fromio", 1, "vendorwrap/sdio_compat.h"),
    ("sdio_memcpy_toio", 2, "vendorwrap/sdio_compat.h"),
    ("sdio_readsb", 1, "vendorwrap/sdio_compat.h"),
    ("sdio_writesb", 2, "vendorwrap/sdio_compat.h"),
    ("usb_control_msg", 6, "vendorwrap/usb_compat.h"),
    ("usb_bulk_msg", 2, "vendorwrap/usb_compat.h"),
    ("usb_interrupt_msg", 2, "vendorwrap/usb_compat.h"),
    ("dma_map_single", 1, "vendorwrap/dma_compat.h"),
]


def _iter_c_functions(clean_text: str) -> List[Tuple[int, str]]:
    """Yield (start_line_1based, body_text) for top-level brace blocks in C code."""
    out: List[Tuple[int, str]] = []
    depth = 0
    start_idx = 0
    start_line = 1
    line = 1
    prev_nonspace = ""

    for i, ch in enumerate(clean_text):
        if ch == "\n":
            line += 1
        elif ch == "{":
            if depth == 0:
                start_idx = i
                start_line = line
                is_func = prev_nonspace == ")"
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and locals().get("is_func", False):
                    out.append((start_line, clean_text[start_idx : i + 1]))
        if not ch.isspace() and depth == 0 and ch not in ("{", "}"):
            prev_nonspace = ch
    return out


def _split_args(arg_str: str) -> List[str]:
    args: List[str] = []
    cur: List[str] = []
    depth = 0
    for ch in arg_str:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            args.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if cur:
        args.append("".join(cur).strip())
    return args


def _find_stack_dma_traps(clean_text: str, rel_path: str) -> List[RuntimeTrap]:
    traps: List[RuntimeTrap] = []
    for fn_line, body in _iter_c_functions(clean_text):
        arrays = set(_LOCAL_ARRAY_RE.findall(body))
        scalars = set(_LOCAL_SCALAR_RE.findall(body))
        if not arrays and not scalars:
            continue

        for sink, arg_idx, fix_hdr in _DMA_SINKS:
            if sink not in body:
                continue
            for m in re.finditer(rf"\b{sink}\s*\(([^;{{}}]*)\)", body):
                args = _split_args(m.group(1))
                if len(args) <= arg_idx:
                    continue
                raw_arg = re.sub(r"^\s*\([^)]*\)\s*", "", args[arg_idx]).strip()
                hit_var: Optional[str] = None
                for arr in arrays:
                    if re.match(rf"^&?\s*{re.escape(arr)}(?:\s*\[|\s*\+|\b)", raw_arg):
                        hit_var = arr
                        break
                if not hit_var:
                    for sc in scalars:
                        if re.match(rf"^&\s*{re.escape(sc)}\b", raw_arg):
                            hit_var = f"&{sc}"
                            break
                if hit_var:
                    call_line = fn_line + body[: m.start()].count("\n")
                    traps.append(
                        RuntimeTrap(
                            trap_id="stack_dma",
                            severity="high",
                            location=f"{rel_path}:{call_line}",
                            detail=(
                                f"{sink}() receives stack buffer '{hit_var}'; crashes or "
                                f"fails under CONFIG_VMAP_STACK on arm64/x86_64"
                            ),
                            fix=f"Force-include <{fix_hdr}> to bounce stack buffers via kmalloc",
                        )
                    )
    return traps


_C_FUNC_DEF_RE = re.compile(
    r"^(?!static\b|typedef\b)[A-Za-z_][\w\s\*]*?\b([A-Za-z_]\w*)\s*\([^;{}]*\)\s*\{",
    re.MULTILINE,
)


def scan_vendor_tree(vendor_dir: Path, kdir: Optional[Path] = None) -> ScanReport:
    """Scan an untouched vendor driver directory and return a structured report."""
    vendor_dir = vendor_dir.resolve()
    rep = ScanReport(vendor_dir=str(vendor_dir))

    findings_map: Dict[str, ApiFinding] = {}
    headers_needed: Set[str] = {"vendorwrap/legacy_api.h"}
    defined_in_c: Set[str] = set()
    pending_blobs: List[Tuple[Path, str]] = []

    for path in sorted(vendor_dir.rglob("*")):
        if not path.is_file() or ".git" in path.parts:
            continue
        rel = path.relative_to(vendor_dir).as_posix()
        suf = path.suffix.lower()
        name = path.name

        if suf in (".o", ".a") or name.endswith(".o_shipped"):
            rep.vendor_objects.append(rel)
            pending_blobs.append((path, rel))
            continue

        if name in ("Makefile", "Kbuild") or suf in (".mak", ".mk"):
            rep.build_files += 1
            txt = path.read_text(encoding="utf-8", errors="replace")
            for lineno, ln in enumerate(txt.splitlines(), 1):
                if re.search(r"^\s*#.*WAKE_IO_ISR|^\s*#.*HCI_ENQUEUE", ln):
                    rep.traps.append(
                        RuntimeTrap(
                            trap_id="sdio_poll_wait",
                            severity="medium",
                            location=f"{rel}:{lineno}",
                            detail=f"Commented-out TX enqueue wake option ({ln.strip()[:70]})",
                            fix="Enable on polled SDIO hosts (e.g. meson-gx-mmc) to avoid 1-tick/packet stall",
                        )
                    )
                if re.search(r"(?<!-Wno)-Werror\b", ln) and not ln.lstrip().startswith("#"):
                    rep.traps.append(
                        RuntimeTrap(
                            trap_id="vendor_werror",
                            severity="medium",
                            location=f"{rel}:{lineno}",
                            detail="Vendor build enables -Werror, which fails on modern compiler warnings",
                            fix="Filter out -Werror and append -Wno-error in wrapper Kbuild",
                        )
                    )
            continue

        if suf not in (".c", ".h"):
            continue

        if suf == ".c":
            rep.c_files += 1
            rep.vendor_sources.append(rel)
        else:
            rep.h_files += 1

        raw = path.read_text(encoding="utf-8", errors="replace")
        clean = strip_c_comments(raw)

        if suf == ".c":
            for fm in _C_FUNC_DEF_RE.finditer(clean):
                defined_in_c.add(fm.group(1))
            rep.traps.extend(_find_stack_dma_traps(clean, rel))

        for m in re.finditer(r"\bmmc_signal_sdio_irq\s*\(", clean):
            lineno = 1 + clean[: m.start()].count("\n")
            rep.traps.append(
                RuntimeTrap(
                    trap_id="sdio_irq_nothread",
                    severity="high",
                    location=f"{rel}:{lineno}",
                    detail="mmc_signal_sdio_irq() disables SDIO IRQ permanently on MMC_CAP2_SDIO_IRQ_NOTHREAD hosts (dw_mmc)",
                    fix="Force-include <vendorwrap/sdio_compat.h> to dispatch sdio_signal_irq() on NOTHREAD hosts",
                )
            )

        for m in re.finditer(
            r"\b(\w+)\s*=\s*vmf_insert_pfn\s*\([^;]+;\s*if\s*\([^)]*(?:\b0\s*!=\s*\1|\b\1\s*!=\s*0)",
            clean,
        ):
            lineno = 1 + clean[: m.start()].count("\n")
            rep.traps.append(
                RuntimeTrap(
                    trap_id="vmf_insert_pfn_zero_check",
                    severity="high",
                    location=f"{rel}:{lineno}",
                    detail="vmf_insert_pfn() returns VM_FAULT_NOPAGE (0x100) on success, so `0 != ret` fails every mmap() with -EFAULT",
                    fix="Route through vw_vm_insert_pfn() from <vendorwrap/mm_compat.h> or check `ret != VM_FAULT_NOPAGE`",
                )
            )

        for rule_id, cat, mode, hdr, regex, summary in API_RULES:
            matches = list(regex.finditer(clean))
            if not matches:
                continue
            f = findings_map.get(rule_id)
            if not f:
                f = ApiFinding(
                    rule_id=rule_id,
                    category=cat,
                    mode=mode,
                    header=hdr,
                    summary=summary,
                )
                findings_map[rule_id] = f
            f.count += len(matches)
            for mm in matches[:5]:
                if len(f.locations) < 8:
                    lineno = 1 + clean[: mm.start()].count("\n")
                    f.locations.append(f"{rel}:{lineno}")
            if hdr and mode == "header":
                headers_needed.add(hdr)
            if rule_id == "android_wakelock":
                rep.needs_android_incdir = True
            if rule_id == "proc_create_fops":
                rep.needs_proc_impl = True

    for trap in rep.traps:
        if trap.trap_id in ("stack_dma", "sdio_irq_nothread"):
            for h in ("sdio_compat.h", "usb_compat.h", "dma_compat.h"):
                if h in trap.fix:
                    headers_needed.add(f"vendorwrap/{h}")

    symvers = load_kernel_symvers(kdir)
    for bpath, rel in pending_blobs:
        for brep in inspect_binary_file(bpath, rel):
            ext_undef = [s for s in brep.undefined_symbols if s not in defined_in_c]
            brep.undefined_symbols = ext_undef
            if symvers is not None:
                brep.missing_in_kernel = [s for s in ext_undef if s not in symvers]
            rep.blobs.append(brep)

    header_order = [
        "vendorwrap/legacy_api.h",
        "vendorwrap/dma_compat.h",
        "vendorwrap/mm_compat.h",
        "vendorwrap/sdio_compat.h",
        "vendorwrap/usb_compat.h",
        "vendorwrap/net_compat.h",
        "vendorwrap/mac80211_compat.h",
        "vendorwrap/proc_compat.h",
        "vendorwrap/android_bsp.h",
    ]
    rep.recommended_headers = [h for h in header_order if h in headers_needed]
    rep.api_findings = sorted(
        findings_map.values(),
        key=lambda x: (0 if x.mode == "manual" else 1, -x.count, x.rule_id),
    )
    return rep
