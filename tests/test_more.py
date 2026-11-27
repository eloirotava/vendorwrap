"""Additional unit and CLI tests for vendorwrap (unittest or pytest)."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from vendorwrap import __version__
from vendorwrap.cli import main as cli_main
from vendorwrap.elf_inspect import load_kernel_symvers, parse_elf_bytes, render_blob_stubs
from vendorwrap.scaffold import init_wrapper, make_patch, prepare_stage, verify_wrapper
from vendorwrap.scanner import _split_args, scan_vendor_tree, strip_c_comments


def _quiet(argv):
    """Run the CLI with stdout/stderr captured; return (rc, stdout)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = cli_main(argv)
        except SystemExit as e:  # argparse --version / errors
            rc = e.code
    return rc, out.getvalue()


def _scan_src(src: str, name: str = "drv.c"):
    with tempfile.TemporaryDirectory() as tmp:
        vdir = Path(tmp)
        (vdir / name).write_text(src, encoding="utf-8")
        return scan_vendor_tree(vdir)


class ScannerTests(unittest.TestCase):
    def test_strip_block_comment_keeps_line_count(self) -> None:
        src = "a();\n/* one\n two\n three */\nb();\n"
        out = strip_c_comments(src)
        self.assertEqual(out.count("\n"), src.count("\n"))
        self.assertNotIn("two", out)
        self.assertIn("b();", out)

    def test_strip_keeps_comment_markers_inside_strings(self) -> None:
        src = 'const char *s = "http://x/*y*/";\n// gone\n'
        out = strip_c_comments(src)
        self.assertIn('"http://x/*y*/"', out)
        self.assertNotIn("gone", out)

    def test_split_args_respects_nesting(self) -> None:
        self.assertEqual(
            _split_args("f, g(a, b), buf[i, j], 4"),
            ["f", "g(a, b)", "buf[i, j]", "4"],
        )

    def test_stack_dma_found_in_static_helper(self) -> None:
        # Vendor register helpers are usually static; they must be scanned.
        rep = _scan_src(
            "static int __must_check rd(struct sdio_func *f, u32 addr, u32 *v)\n"
            "{\n"
            "    u8 data[4];\n"
            "    return sdio_memcpy_fromio(f, data, addr, 4);\n"
            "}\n"
        )
        self.assertIn("stack_dma", {t.trap_id for t in rep.traps})

    def test_heap_buffer_is_not_a_stack_dma_trap(self) -> None:
        rep = _scan_src(
            "int rd(struct sdio_func *f, u32 addr)\n"
            "{\n"
            "    u8 *buf = kmalloc(4, GFP_KERNEL);\n"
            "    return sdio_memcpy_fromio(f, buf, addr, 4);\n"
            "}\n"
        )
        self.assertNotIn("stack_dma", {t.trap_id for t in rep.traps})

    def test_clean_modern_source_has_no_traps(self) -> None:
        rep = _scan_src(
            "#include <linux/module.h>\n"
            "static int __init m_init(void) { return 0; }\n"
            "module_init(m_init);\n"
            'MODULE_LICENSE("GPL");\n'
        )
        self.assertEqual(rep.traps, [])

    def test_counts_c_files_and_ignores_others(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vdir = Path(tmp)
            (vdir / "a.c").write_text("int a(void) { return 0; }\n", encoding="utf-8")
            (vdir / "b.h").write_text("int a(void);\n", encoding="utf-8")
            (vdir / "README").write_text("text\n", encoding="utf-8")
            rep = scan_vendor_tree(vdir)
            self.assertEqual(rep.c_files, 1)


class ElfTests(unittest.TestCase):
    def test_non_elf_returns_none(self) -> None:
        self.assertIsNone(parse_elf_bytes(b"not an elf file at all", "x.o"))

    def test_truncated_elf_does_not_crash(self) -> None:
        self.assertIsNone(parse_elf_bytes(b"\x7fELF\x01\x01\x01", "t.o"))

    def test_symvers_loading(self) -> None:
        self.assertIsNone(load_kernel_symvers(None))
        with tempfile.TemporaryDirectory() as tmp:
            kdir = Path(tmp)
            self.assertIsNone(load_kernel_symvers(kdir))
            (kdir / "Module.symvers").write_text(
                "0x0\tprintk\tvmlinux\tEXPORT_SYMBOL\n"
                "0x0\tkmalloc_caches\tvmlinux\tEXPORT_SYMBOL\n",
                encoding="utf-8",
            )
            self.assertEqual(load_kernel_symvers(kdir), {"printk", "kmalloc_caches"})

    def test_blob_stubs_are_sorted_and_unique(self) -> None:
        out = render_blob_stubs(["zeta", "alpha", "zeta"])
        self.assertEqual(out.count("VW_BLOB_STUB(zeta)"), 1)
        self.assertLess(out.index("VW_BLOB_STUB(alpha)"), out.index("VW_BLOB_STUB(zeta)"))


class ScaffoldTests(unittest.TestCase):
    def _vendor(self, root: Path) -> Path:
        vdir = root / "vendor_src"
        vdir.mkdir()
        (vdir / "chip.c").write_text("int chip(void) { return 1; }\n", encoding="utf-8")
        return vdir

    def test_init_refuses_non_empty_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vdir = self._vendor(root)
            out = root / "w"
            out.mkdir()
            (out / "keep").write_text("x", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                init_wrapper(vdir, out)

    def test_init_rejects_missing_vendor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                init_wrapper(Path(tmp) / "nope", Path(tmp) / "w")

    def test_module_name_is_sanitized(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "w"
            init_wrapper(self._vendor(root), out, module_name="my-wrap.v2")
            self.assertIn("my_wrap_v2", (out / "Kbuild").read_text(encoding="utf-8"))

    def test_verify_reports_added_and_missing_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "w"
            init_wrapper(self._vendor(root), out)
            (out / "vendor" / "new.c").write_text("int n;\n", encoding="utf-8")
            (out / "vendor" / "chip.c").unlink()
            res = verify_wrapper(out)
            self.assertFalse(res["ok"])
            self.assertEqual(res["added"], ["new.c"])
            self.assertEqual(res["missing"], ["chip.c"])

    def test_stage_requires_vendor_and_mkpatch_requires_stage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                prepare_stage(empty)
            with self.assertRaises(FileNotFoundError):
                make_patch(empty, "x")

    def test_patches_are_numbered_in_sequence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "w"
            init_wrapper(self._vendor(root), out)
            for i, body in enumerate(("int chip(void) { return 2; }\n",
                                      "int chip(void) { return 3; }\n"), start=1):
                _, work = prepare_stage(out)
                (work / "chip.c").write_text(body, encoding="utf-8")
                p = make_patch(out, f"step{i}")
                self.assertEqual(p.name, f"{i:04d}-step{i}.patch")
            res = verify_wrapper(out)
            self.assertTrue(res["ok"])
            self.assertEqual(res["patches_checked"],
                             ["0001-step1.patch", "0002-step2.patch"])


class CliTests(unittest.TestCase):
    def test_version_flag(self) -> None:
        rc, out = _quiet(["--version"])
        self.assertEqual(rc, 0)
        self.assertIn(__version__, out)

    def test_scan_json_is_valid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vdir = Path(tmp)
            (vdir / "d.c").write_text("int d(void) { return 0; }\n", encoding="utf-8")
            rc, out = _quiet(["scan", str(vdir), "--json"])
            self.assertEqual(rc, 0)
            data = json.loads(out)
            self.assertIn("traps", data)

    def test_init_then_verify_json_ok_and_tamper_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vdir = root / "src"
            vdir.mkdir()
            (vdir / "c.c").write_text("int c(void) { return 0; }\n", encoding="utf-8")
            out = root / "w"
            rc, _ = _quiet(["init", str(vdir), "-o", str(out)])
            self.assertEqual(rc, 0)
            rc, txt = _quiet(["verify", str(out), "--json"])
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(txt)["ok"])
            (out / "vendor" / "c.c").write_text("/* changed */\n", encoding="utf-8")
            rc, _ = _quiet(["verify", str(out)])
            self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
