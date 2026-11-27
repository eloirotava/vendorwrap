"""Unit and integration test suite for vendorwrap (compatible with unittest and pytest)."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from vendorwrap.cli import main as cli_main
from vendorwrap.elf_inspect import inspect_binary_file, parse_elf_bytes, render_blob_stubs
from vendorwrap.scaffold import init_wrapper, make_patch, prepare_stage, verify_wrapper
from vendorwrap.scanner import scan_vendor_tree, strip_c_comments


def _build_synthetic_elf32_le(undef_name: bytes, def_name: bytes) -> bytes:
    """Construct a minimal valid 32-bit little-endian ARM ELF .o with 2 symbols."""
    strtab = b"\x00" + undef_name + b"\x00" + def_name + b"\x00"
    if len(strtab) % 4:
        strtab += b"\x00" * (4 - (len(strtab) % 4))

    undef_off = 1
    def_off = 1 + len(undef_name) + 1

    # Elf32_Sym: st_name(I), st_value(I), st_size(I), st_info(B), st_other(B), st_shndx(H)
    sym_null = struct.pack("<IIIBBH", 0, 0, 0, 0, 0, 0)
    sym_undef = struct.pack("<IIIBBH", undef_off, 0, 0, (1 << 4) | 2, 0, 0)  # STB_GLOBAL, SHN_UNDEF
    sym_def = struct.pack("<IIIBBH", def_off, 0x10, 4, (1 << 4) | 2, 0, 1)   # STB_GLOBAL, sec 1
    symtab = sym_null + sym_undef + sym_def

    ehdr_size = 52
    sec1_data = b"\x00\x00\xa0\xe1"  # mov r0, r0
    off_sec1 = ehdr_size
    off_str = off_sec1 + len(sec1_data)
    off_sym = off_str + len(strtab)
    off_shdr = off_sym + len(symtab)

    # 4 sections: NULL, .text(1), .strtab(2), .symtab(3 -> link=2)
    sh_null = struct.pack("<10I", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    sh_text = struct.pack("<10I", 0, 1, 6, 0, off_sec1, len(sec1_data), 0, 0, 4, 0)
    sh_str = struct.pack("<10I", 0, 3, 0, 0, off_str, len(strtab), 0, 0, 1, 0)
    sh_sym = struct.pack("<10I", 0, 2, 0, 0, off_sym, len(symtab), 2, 1, 4, 16)
    shdrs = sh_null + sh_text + sh_str + sh_sym

    e_ident = b"\x7fELF\x01\x01\x01" + b"\x00" * 9
    e_flags = 0x05000000  # ARM EABI5
    ehdr_rest = struct.pack(
        "<HHIIIIIHHHHHH",
        1,          # ET_REL
        40,         # EM_ARM
        1,          # EV_CURRENT
        0,
        0,
        off_shdr,
        e_flags,
        ehdr_size,
        0,
        0,
        40,
        4,
        0,
    )
    return e_ident + ehdr_rest + sec1_data + strtab + symtab + shdrs


class VendorwrapTests(unittest.TestCase):
    def test_strip_comments_preserves_lines_and_strings(self) -> None:
        src = (
            "int a = 1; /* multi\n"
            "line comment init_timer(&t) */\n"
            'const char *s = "/* not a comment */ // neither";\n'
            "// del_timer(&t);\n"
            "del_timer_sync(&t);\n"
        )
        cleaned = strip_c_comments(src)
        self.assertEqual(src.count("\n"), cleaned.count("\n"))
        self.assertNotIn("init_timer", cleaned)
        self.assertNotIn("del_timer(&t)", cleaned)
        self.assertIn("/* not a comment */", cleaned)
        self.assertIn("del_timer_sync(&t);", cleaned)

    def test_scanner_detects_apis_and_stack_dma_traps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vdir = Path(tmp) / "vendor"
            vdir.mkdir()
            (vdir / "config.mak").write_text(
                "ccflags-y += -Werror\n"
                "# ccflags-y += -DENABLE_WAKE_IO_ISR_WHEN_HCI_ENQUEUE\n",
                encoding="utf-8",
            )
            (vdir / "drv.c").write_text(
                "#include <linux/wakelock.h>\n"
                "#include <mach/hardware.h>\n"
                "MODULE_SUPPORTED_DEVICE(\"chip\");\n"
                "int reg_read(struct sdio_func *f, unsigned int addr)\n"
                "{\n"
                "    u8 buf[4];\n"
                "    struct timespec ts;\n"
                "    getnstimeofday(&ts);\n"
                "    mmc_signal_sdio_irq(f->card->host);\n"
                "    return sdio_memcpy_fromio(f, buf, addr, 4);\n"
                "}\n"
                "int usb_poke(struct usb_device *u)\n"
                "{\n"
                "    u32 val = 0x12;\n"
                "    int r = vmf_insert_pfn(vma, 0, 0);\n"
                "    if (0 != r) return -1;\n"
                "    register_shrinker(&my_shrinker);\n"
                "    vma->vm_flags |= VM_IO;\n"
                "    return usb_control_msg(u, 0, 1, 0x40, 0, 0, &val, 4, 100);\n"
                "}\n",
                encoding="utf-8",
            )

            rep = scan_vendor_tree(vdir)
            self.assertEqual(rep.c_files, 1)
            self.assertTrue(rep.needs_android_incdir)
            self.assertIn("vendorwrap/legacy_api.h", rep.recommended_headers)
            self.assertIn("vendorwrap/mm_compat.h", rep.recommended_headers)
            self.assertIn("vendorwrap/sdio_compat.h", rep.recommended_headers)
            self.assertIn("vendorwrap/usb_compat.h", rep.recommended_headers)
            self.assertIn("vendorwrap/android_bsp.h", rep.recommended_headers)

            trap_ids = {t.trap_id for t in rep.traps}
            self.assertIn("stack_dma", trap_ids)
            self.assertIn("vmf_insert_pfn_zero_check", trap_ids)
            self.assertIn("sdio_irq_nothread", trap_ids)
            self.assertIn("sdio_poll_wait", trap_ids)
            self.assertIn("vendor_werror", trap_ids)

            stack_locs = [t.detail for t in rep.traps if t.trap_id == "stack_dma"]
            self.assertEqual(len(stack_locs), 2)

    def test_elf32_synthetic_and_native_gcc_object_inspection(self) -> None:
        blob = _build_synthetic_elf32_le(b"aml_nand_LegacySym", b"ftl_init")
        rep = parse_elf_bytes(blob, "ftl.o")
        self.assertIsNotNone(rep)
        assert rep is not None
        self.assertEqual(rep.arch, "ARM EABI5")
        self.assertEqual(rep.bits, 32)
        self.assertEqual(rep.undefined_symbols, ["aml_nand_LegacySym"])
        self.assertEqual(rep.defined_symbols, ["ftl_init"])

        stubs = render_blob_stubs(rep.undefined_symbols)
        self.assertIn("VW_BLOB_STUB(aml_nand_LegacySym)", stubs)

        if shutil.which("gcc") and shutil.which("ar"):
            with tempfile.TemporaryDirectory() as tmp:
                tdir = Path(tmp)
                cfile = tdir / "piece.c"
                ofile = tdir / "piece.o"
                afile = tdir / "libblob.a"
                cfile.write_text(
                    "extern int vendor_missing_helper(int x);\n"
                    "int blob_entry(int v) { return vendor_missing_helper(v) + 1; }\n",
                    encoding="utf-8",
                )
                subprocess.run(["gcc", "-c", str(cfile), "-o", str(ofile)], check=True)
                subprocess.run(["ar", "rcs", str(afile), str(ofile)], check=True)

                reps = inspect_binary_file(afile, "libblob.a")
                self.assertEqual(len(reps), 1)
                self.assertIn("vendor_missing_helper", reps[0].undefined_symbols)
                self.assertIn("blob_entry", reps[0].defined_symbols)

    def test_scaffold_init_mkpatch_and_verify_integrity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            vdir = tdir / "orig_vendor"
            wdir = tdir / "wrapped"
            kdir = tdir / "fake_kdir"
            vdir.mkdir()
            kdir.mkdir()

            (kdir / "Module.symvers").write_text(
                "0x00000000\tprintk\tvmlinux\tEXPORT_SYMBOL\n",
                encoding="utf-8",
            )
            (vdir / "chip.c").write_text(
                "static int internal_fn(void) { return 0; }\n"
                "int driver_entry(void) { del_timer_sync(&t); return internal_fn(); }\n",
                encoding="utf-8",
            )
            (vdir / "ftl_core.o").write_bytes(
                _build_synthetic_elf32_le(b"legacy_os_alloc", b"ftl_core_init")
            )

            init_wrapper(vdir, wdir, module_name="chip_wrap", kdir=kdir)
            self.assertTrue((wdir / "compat" / "compat.h").is_file())
            self.assertTrue((wdir / "compat" / "blob_stubs.c").is_file())
            self.assertIn(
                "VW_BLOB_STUB(legacy_os_alloc)",
                (wdir / "compat" / "blob_stubs.c").read_text(encoding="utf-8"),
            )

            ver = verify_wrapper(wdir)
            self.assertTrue(ver["ok"])

            # Stage, modify work/, generate 0001 patch, and re-verify
            _, work = prepare_stage(wdir)
            (work / "chip.c").write_text(
                "int internal_fn(void) { return 0; }\n"
                "int driver_entry(void) { del_timer_sync(&t); return internal_fn(); }\n",
                encoding="utf-8",
            )
            p1 = make_patch(wdir, "export-internal-fn")
            self.assertEqual(p1.name, "0001-export-internal-fn.patch")

            ver2 = verify_wrapper(wdir)
            self.assertTrue(ver2["ok"])
            self.assertEqual(ver2["patches_checked"], ["0001-export-internal-fn.patch"])

            # Tamper with vendor/ -> verify MUST fail
            (wdir / "vendor" / "chip.c").write_text("/* edited! */\n", encoding="utf-8")
            ver_bad = verify_wrapper(wdir)
            self.assertFalse(ver_bad["ok"])
            self.assertEqual(ver_bad["modified"], ["chip.c"])

    def test_cli_json_scan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vdir = Path(tmp)
            (vdir / "net.c").write_text(
                "void f(struct net_device *d, struct napi_struct *n) {\n"
                "    netif_napi_add(d, n, poll_fn, 64);\n"
                "}\n",
                encoding="utf-8",
            )
            rc = cli_main(["scan", str(vdir), "--json"])
            self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
