"""Command-line interface for vendorwrap (`vw`)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import List, Optional

from . import __version__
from .scaffold import init_wrapper, make_patch, prepare_stage, verify_wrapper
from .scanner import ScanReport, scan_vendor_tree


def _print_scan_human(rep: ScanReport) -> None:
    print(f"vendorwrap scan: {rep.vendor_dir}")
    print(
        f"  files: {rep.c_files} .c, {rep.h_files} .h, "
        f"{rep.build_files} build files, {len(rep.blobs)} binary object(s)"
    )

    print("\nRecommended <vendorwrap/*.h> headers:")
    for h in rep.recommended_headers:
        print(f"  - #include <{h}>")
    if rep.needs_android_incdir:
        print("  - Kbuild flag: -I$(src)/compat/include/vendorwrap/android")
    if rep.needs_proc_impl:
        print("  - compat.c define: #define VENDORWRAP_DEFINE_PROC_COMPAT")

    if rep.traps:
        print(f"\nRuntime / platform traps ({len(rep.traps)}):")
        for t in rep.traps[:25]:
            print(f"  [{t.severity.upper()}] {t.location} ({t.trap_id}): {t.detail}")
            print(f"         fix: {t.fix}")
        if len(rep.traps) > 25:
            print(f"  ... and {len(rep.traps) - 25} more trap location(s)")
    else:
        print("\nRuntime / platform traps: none detected")

    auto = [f for f in rep.api_findings if f.mode == "header"]
    manual = [f for f in rep.api_findings if f.mode == "manual"]

    if auto:
        print(f"\nLegacy APIs handled automatically by vendorwrap ({len(auto)}):")
        for f in auto:
            locs = ", ".join(f.locations[:3])
            print(f"  - [{f.count}x] {f.summary} -> <{f.header}> ({locs})")

    if manual:
        print(f"\nLegacy APIs requiring compat.c bridge or small patch ({len(manual)}):")
        for f in manual:
            locs = ", ".join(f.locations[:3])
            print(f"  - [{f.count}x] {f.summary} ({locs})")

    if rep.blobs:
        print(f"\nPrecompiled binary blobs ({len(rep.blobs)}):")
        for b in rep.blobs:
            extra = (
                f", {len(b.missing_in_kernel)} missing from target Module.symvers"
                if b.missing_in_kernel
                else ""
            )
            print(
                f"  - {b.path}: {b.arch} ({b.bits}-bit {b.endian}-endian), "
                f"{len(b.defined_symbols)} exported, {len(b.undefined_symbols)} external undefined{extra}"
            )
            sample = (b.missing_in_kernel or b.undefined_symbols)[:10]
            if sample:
                print(f"    sample unresolved: {', '.join(sample)}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="vw",
        description="vendorwrap: audit, scaffold and maintain wrappers around unmodified Linux vendor drivers.",
    )
    p.add_argument("--version", action="version", version=f"vendorwrap {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s_scan = sub.add_parser("scan", help="Audit an untouched vendor driver tree and any .o/.a blobs")
    s_scan.add_argument("vendor_dir", type=Path, help="Path to vendor driver source directory")
    s_scan.add_argument("--kdir", type=Path, default=None, help="Optional target kernel build tree")
    s_scan.add_argument("--json", action="store_true", help="Emit machine-readable JSON report")

    s_init = sub.add_parser("init", help="Scaffold a new wrapper directory around a vendor driver")
    s_init.add_argument("vendor_dir", type=Path, help="Path to original vendor driver directory")
    s_init.add_argument("-o", "--output", type=Path, required=True, help="Destination wrapper directory")
    s_init.add_argument("--name", default=None, help="Kernel module name (defaults to output directory name)")
    s_init.add_argument("--symlink", action="store_true", help="Symlink vendor/ instead of copying")
    s_init.add_argument("--kdir", type=Path, default=None, help="Optional target kernel build tree")
    s_init.add_argument("--no-blob-stubs", action="store_true", help="Skip generating compat/blob_stubs.c")

    s_stage = sub.add_parser("stage", help="Create stage/ and work/ trees to prepare a mechanical patch")
    s_stage.add_argument("wrapper_dir", type=Path, nargs="?", default=Path("."))

    s_patch = sub.add_parser("mkpatch", help="Record changes in work/ vs stage/ as patches/NNNN-name.patch")
    s_patch.add_argument("name", help="Short patch slug (e.g. export-hal-init)")
    s_patch.add_argument("-C", "--wrapper-dir", type=Path, default=Path("."))

    s_ver = sub.add_parser("verify", help="Verify vendor/ SHA-256 manifest and dry-run patches/*.patch")
    s_ver.add_argument("wrapper_dir", type=Path, nargs="?", default=Path("."))
    s_ver.add_argument("--json", action="store_true", help="Emit JSON result")

    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    if args.cmd == "scan":
        if not args.vendor_dir.is_dir():
            print(f"error: directory not found: {args.vendor_dir}", file=sys.stderr)
            return 2
        rep = scan_vendor_tree(args.vendor_dir, kdir=args.kdir)
        if args.json:
            print(json.dumps(rep.to_dict(), indent=2))
        else:
            _print_scan_human(rep)
        return 0

    if args.cmd == "init":
        try:
            rep = init_wrapper(
                args.vendor_dir,
                args.output,
                module_name=args.name,
                symlink_vendor=args.symlink,
                kdir=args.kdir,
                emit_blob_stubs=not args.no_blob_stubs,
            )
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(f"Initialized wrapper in {args.output}")
        print(f"  vendor files hashed : {rep.c_files + rep.h_files + rep.build_files + len(rep.vendor_objects)}")
        print(f"  headers enabled     : {', '.join(rep.recommended_headers)}")
        print(f"  runtime traps noted : {len(rep.traps)}")
        return 0

    if args.cmd == "stage":
        stage, work = prepare_stage(args.wrapper_dir)
        print(f"Prepared {stage} and {work}. Edit files under work/, then run `vw mkpatch <name>`.")
        return 0

    if args.cmd == "mkpatch":
        patch_path = make_patch(args.wrapper_dir, args.name)
        print(f"Wrote {patch_path}")
        return 0

    if args.cmd == "verify":
        res = verify_wrapper(args.wrapper_dir)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            status = "OK" if res["ok"] else "FAILED"
            print(
                f"verify {status}: {res['vendor_files']} vendor files untouched={res['vendor_clean']}, "
                f"{len(res['patches_checked'])} patch(es) verified"
            )
            for k in ("modified", "missing", "added"):
                if res[k]:
                    print(f"  {k}: {', '.join(res[k])}")
            if res["patch_error"]:
                print(f"  patch error: {res['patch_error']}")
        return 0 if res["ok"] else 1

    return 2
