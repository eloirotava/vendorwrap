"""Pure-Python ELF32/ELF64 & ar-archive symbol/ABI inspector for vendor .o blobs.

Many embedded Linux vendor drivers (e.g., raw NAND FTL modules or proprietary
router Wi-Fi cores) ship partly as precompiled relocatable objects (.o / .a).
Inspecting them in pure Python works on any host without cross-binutils.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import struct
from typing import Dict, Iterable, List, Optional, Set, Tuple

ELF_MAGIC = b"\x7fELF"
AR_MAGIC = b"!<arch>\n"

EM_NAMES = {
    3: "x86 (EM_386)",
    8: "MIPS (EM_MIPS)",
    40: "ARM (EM_ARM)",
    62: "x86-64 (EM_X86_64)",
    183: "AArch64 (EM_AARCH64)",
    243: "RISC-V (EM_RISCV)",
}

SHN_UNDEF = 0
SHT_SYMTAB = 2
SHT_DYNSYM = 11

STB_LOCAL = 0
STB_GLOBAL = 1
STB_WEAK = 2


@dataclass
class BlobReport:
    path: str
    arch: str
    bits: int
    endian: str
    flags: int
    undefined_symbols: List[str] = field(default_factory=list)
    defined_symbols: List[str] = field(default_factory=list)
    missing_in_kernel: List[str] = field(default_factory=list)


def _read_cstr(buf: bytes, offset: int) -> str:
    if offset < 0 or offset >= len(buf):
        return ""
    end = buf.find(b"\x00", offset)
    if end < 0:
        end = len(buf)
    return buf[offset:end].decode("utf-8", errors="replace")


def parse_elf_bytes(data: bytes, label: str = "<memory>") -> Optional[BlobReport]:
    """Parse an ELF32 or ELF64 relocatable/object buffer and extract symbols."""
    if len(data) < 52 or data[:4] != ELF_MAGIC:
        return None

    ei_class = data[4]
    ei_data = data[5]
    if ei_class not in (1, 2) or ei_data not in (1, 2):
        return None

    bits = 32 if ei_class == 1 else 64
    endian_ch = "<" if ei_data == 1 else ">"
    endian_name = "little" if ei_data == 1 else "big"

    if bits == 32:
        hdr_fmt = endian_ch + "HHIIIIIHHHHHH"
        hdr_size = struct.calcsize(hdr_fmt)
        if len(data) < 16 + hdr_size:
            return None
        (
            _e_type,
            e_machine,
            _e_version,
            _e_entry,
            _e_phoff,
            e_shoff,
            e_flags,
            _e_ehsize,
            _e_phentsize,
            _e_phnum,
            e_shentsize,
            e_shnum,
            _e_shstrndx,
        ) = struct.unpack_from(hdr_fmt, data, 16)
        sh_fmt = endian_ch + "IIIIIIIIII"
        sym_fmt = endian_ch + "IIIBBH"
    else:
        hdr_fmt = endian_ch + "HHIQQQIHHHHHH"
        hdr_size = struct.calcsize(hdr_fmt)
        if len(data) < 16 + hdr_size:
            return None
        (
            _e_type,
            e_machine,
            _e_version,
            _e_entry,
            _e_phoff,
            e_shoff,
            e_flags,
            _e_ehsize,
            _e_phentsize,
            _e_phnum,
            e_shentsize,
            e_shnum,
            _e_shstrndx,
        ) = struct.unpack_from(hdr_fmt, data, 16)
        sh_fmt = endian_ch + "IIQQQQIIQQ"
        sym_fmt = endian_ch + "IBBHQQ"

    arch = EM_NAMES.get(e_machine, f"EM_{e_machine}")
    if e_machine == 40:
        eabi = (e_flags >> 24) & 0xFF
        if eabi:
            arch = f"ARM EABI{eabi}"

    sections: List[Tuple[int, int, int, int, int]] = []
    if e_shoff and e_shnum and e_shentsize >= struct.calcsize(sh_fmt):
        for idx in range(e_shnum):
            off = e_shoff + idx * e_shentsize
            if off + struct.calcsize(sh_fmt) > len(data):
                break
            fields = struct.unpack_from(sh_fmt, data, off)
            if bits == 32:
                sh_type, sh_offset, sh_size, sh_link, sh_entsize = (
                    fields[1],
                    fields[4],
                    fields[5],
                    fields[6],
                    fields[9],
                )
            else:
                sh_type, sh_offset, sh_size, sh_link, sh_entsize = (
                    fields[1],
                    fields[4],
                    fields[5],
                    fields[6],
                    fields[9],
                )
            sections.append((sh_type, sh_offset, sh_size, sh_link, sh_entsize))

    undef: Set[str] = set()
    defined: Set[str] = set()
    base_sym_size = struct.calcsize(sym_fmt)

    for sh_type, sh_offset, sh_size, sh_link, sh_entsize in sections:
        if sh_type not in (SHT_SYMTAB, SHT_DYNSYM):
            continue
        if sh_link >= len(sections):
            continue
        str_off, str_size = sections[sh_link][1], sections[sh_link][2]
        if str_off + str_size > len(data):
            continue
        strtab = data[str_off : str_off + str_size]
        step = sh_entsize if sh_entsize >= base_sym_size else base_sym_size
        if step <= 0 or sh_offset + sh_size > len(data):
            continue

        for pos in range(sh_offset, sh_offset + sh_size - base_sym_size + 1, step):
            if bits == 32:
                st_name, _st_val, _st_sz, st_info, _st_other, st_shndx = struct.unpack_from(
                    sym_fmt, data, pos
                )
            else:
                st_name, st_info, _st_other, st_shndx, _st_val, _st_sz = struct.unpack_from(
                    sym_fmt, data, pos
                )
            bind = st_info >> 4
            if bind not in (STB_GLOBAL, STB_WEAK):
                continue
            name = _read_cstr(strtab, st_name)
            if not name:
                continue
            if st_shndx == SHN_UNDEF:
                undef.add(name)
            else:
                defined.add(name)

    undef -= defined
    return BlobReport(
        path=label,
        arch=arch,
        bits=bits,
        endian=endian_name,
        flags=e_flags,
        undefined_symbols=sorted(undef),
        defined_symbols=sorted(defined),
    )


def _iter_ar_members(data: bytes, archive_label: str) -> Iterable[Tuple[str, bytes]]:
    pos = len(AR_MAGIC)
    ext_names = b""
    while pos + 60 <= len(data):
        hdr = data[pos : pos + 60]
        if hdr[58:60] != b"`\n":
            break
        raw_name = hdr[0:16].decode("ascii", errors="replace").strip()
        try:
            size = int(hdr[48:58].decode("ascii", errors="replace").strip() or "0")
        except ValueError:
            break
        body_start = pos + 60
        body_end = min(len(data), body_start + size)
        body = data[body_start:body_end]
        pos = body_end + (size % 2)

        if raw_name == "//":
            ext_names = body
            continue
        if raw_name == "/":
            continue
        if raw_name.startswith("/") and raw_name[1:].isdigit() and ext_names:
            off = int(raw_name[1:])
            end = ext_names.find(b"/\n", off)
            if end < 0:
                end = ext_names.find(b"\n", off)
            member_name = ext_names[off : end if end >= 0 else len(ext_names)].decode(
                "utf-8", errors="replace"
            )
        else:
            member_name = raw_name.rstrip("/")
        yield f"{archive_label}({member_name})", body


def inspect_binary_file(path: Path, rel_label: str) -> List[BlobReport]:
    """Inspect a .o ELF file or .a static archive and return BlobReports."""
    try:
        data = path.read_bytes()
    except OSError:
        return []

    if data.startswith(ELF_MAGIC):
        rep = parse_elf_bytes(data, rel_label)
        return [rep] if rep else []
    if data.startswith(AR_MAGIC):
        out: List[BlobReport] = []
        for member_label, body in _iter_ar_members(data, rel_label):
            rep = parse_elf_bytes(body, member_label)
            if rep:
                out.append(rep)
        return out
    return []


def load_kernel_symvers(kdir: Optional[Path]) -> Optional[Set[str]]:
    """Load exported symbol names from <kdir>/Module.symvers when available."""
    if not kdir:
        return None
    symvers = kdir / "Module.symvers"
    if not symvers.is_file():
        return None
    exported: Set[str] = set()
    for line in symvers.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split()
        if len(parts) >= 2:
            exported.add(parts[1])
    return exported


def render_blob_stubs(symbols: Iterable[str]) -> str:
    """Generate a C stub skeleton with WARN_ONCE guards for unresolved blob symbols."""
    syms = sorted(set(symbols))
    lines = [
        "// SPDX-License-Identifier: GPL-2.0",
        "/*",
        " * blob_stubs.c - generated symbol stubs for precompiled vendor .o/.a objects.",
        " * Replace symbols on active code paths with real shims; unused legacy OS",
        " * symbols warn once if unexpectedly reached at runtime.",
        " */",
        "#include <linux/kernel.h>",
        "#include <linux/module.h>",
        "",
        "#define VW_BLOB_STUB(name) \\",
        "\tunsigned long name(void); \\",
        "\tunsigned long name(void) \\",
        "\t{ \\",
        '\t\tWARN_ONCE(1, "vendorwrap: unimplemented blob symbol %s()\\n", #name); \\',
        "\t\treturn 0; \\",
        "\t}",
        "",
    ]
    for s in syms:
        if s.isidentifier():
            lines.append(f"VW_BLOB_STUB({s})")
    lines.append("")
    return "\n".join(lines)
