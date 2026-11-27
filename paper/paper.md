---
title: 'vendorwrap: A Compatibility Toolkit for Running Unmodified Legacy Vendor Drivers on Modern Linux Kernels'
tags:
  - C
  - Python
  - Linux kernel
  - device drivers
  - embedded systems
  - compatibility layer
authors:
  - name: Eloi Rotava
    orcid: 0000-0001-5269-9835
    affiliation: 1
affiliations:
  - name: Universidade Federal de São Paulo (UNIFESP), Brazil
    index: 1
date: 27 November 2026
bibliography: paper.bib
---

# Summary

Low-cost embedded systems—single-board computers, consumer routers, and repurposed ARM appliances—often depend on out-of-tree Linux device drivers released once against an obsolete vendor kernel (such as Linux 3.4 or 3.10) and never upstreamed. Researchers and engineers then face an expensive choice between running an unmaintained kernel or spending months reverse-engineering hardware quirks for a clean-room driver.

`vendorwrap` is an open-source C header library, build template, and Python static-analysis toolkit (`vw`) for *unmodified driver reuse through a compatibility layer*. It keeps the original vendor source tree (and precompiled `.o`/`.a` objects when present) byte-for-byte untouched, reconstructing legacy kernel APIs and fixing broken platform assumptions through force-included headers (`-include`) and small, auditable build-time patches.

# Statement of Need

In experimental systems research, wireless testbeds, and low-cost scientific instrumentation, repurposing commodity ARM boards on mainline Linux is frequently blocked by missing peripheral support (flash storage, SDIO/PCIe Wi-Fi, or GPUs). Clean-room rewrites require reverse-engineering undocumented register sequences, RF calibration tables, rate-control heuristics, and silicon errata workarounds already encoded in the vendor release—or locked inside binary-only modules such as raw NAND flash translation layers (FTLs).

`vendorwrap` addresses two research software engineering needs:

1. **Rapid mainline enablement:** Mechanical API evolution across a decade of Linux releases can be bridged quickly, whereas silent runtime platform mismatches cause kernel panics or severe throughput collapse that compilers cannot diagnose. `vendorwrap` packages reusable kernel shims and a static detector for these traps.
2. **Executable reference oracles:** When writing clean-room upstream drivers, running the original vendor driver unmodified on the *exact same* modern kernel, host controller, and user space provides a ground-truth behavioral and performance baseline [@rotava_ssv6xxx_2026].

# State of the Field

Existing tools address different problems. Linux `backports` [@backports] moves *modern* upstream drivers *backward* onto older kernels—the inverse direction. Collateral-evolution tools such as Coccinelle [@padioleau_2008] rewrite driver source in place, mixing API edits with vendor logic. NDISWrapper [@ndiswrapper] executes Windows network binaries through a foreign OS ABI rather than compiling native Linux C/ELF drivers against current headers. `vendorwrap` targets native Linux out-of-tree drivers by keeping `vendor/` immutable and isolating kernel and SoC adaptations in a thin, verifiable wrapper.

# Software Design

`vendorwrap` comprises three components:

- **Modular C compatibility headers (`include/vendorwrap/`):** Force-included before every vendor translation unit:
  - `sdio_compat.h`, `dma_compat.h`, `usb_compat.h`, and `mm_compat.h` address **compiler-invisible platform traps**: bouncing stack-allocated buffers through `kmalloc` under `CONFIG_VMAP_STACK` for `sdio_memcpy_*()` and USB control/bulk transfers; mapping single-page `vmalloc` buffers in `dma_map_single()`; redirecting `mmc_signal_sdio_irq()` to `sdio_signal_irq()` on `MMC_CAP2_SDIO_IRQ_NOTHREAD` hosts (`dw_mmc`); and bridging `vmf_insert_pfn()` `VM_FAULT_NOPAGE` return-code inversions, embedded `register_shrinker()` trampolines, `zap_vma_ptes()`, and `shmem_file_setup()` flags.
  - `legacy_api.h`, `proc_compat.h`, `net_compat.h`, `mac80211_compat.h`, and `android_bsp.h` restore removed 3.x–5.x interfaces on Linux 6.x/7.x (`timespec64`, `timer_delete*`, `get_fs`/`set_fs`, 4-argument `kernel_read`, 3-argument `access_ok`, Device Tree `IORESOURCE_IRQ` lookups removed in Linux 5.18, `CONFIG_PM_RUNTIME` guards, `proc_ops` trampolines, legacy `pci_*` DMA helpers, 2-argument `class_create`, 4-argument `netif_napi_add`, pre-MLO `mac80211` helpers, and Android `wakelock` wrappers).
- **Auditor and scaffolding CLI (`vw`):** Dependency-free Python CLI providing `vw scan` (maps legacy APIs to `<vendorwrap/*.h>`, flags stack-DMA hazards, `vmf_insert_pfn` return checks, build-flag traps, and unresolved ELF32/ELF64 `.o`/`.a` symbols against `Module.symvers`), `vw init`, `vw stage`, `vw mkpatch`, and `vw verify` (SHA-256 verification that `vendor/` stays untouched).
- **Test suites (`tests/`):** Python unit/integration tests and a live kernel module (`vw_test.ko`) built with `-Werror`, loaded (`insmod`), exercised via `/proc/vw_test`, and unloaded (`rmmod`) in CI.

# Research Impact and Case Studies

The toolkit consolidates a method developed on real hardware from April to November 2026; the case-study repositories, archived on Zenodo, carry that development history. `vendorwrap` distills reusable patterns from hardware-validated wrappers across two subsystems and architectures (`arm` and `arm64`). Two abandoned iComm SDIO Wi-Fi drivers (`ssv6051`, 2016; `ssv6x5x`, 2019) run unmodified on Linux 6.18 and 7.2 [@rotava_ssv6051_2026; @rotava_ssv6x5x_2026], reaching **23.9 / 28.4 Mbit/s** (SSV6051, S905X, 2.4 GHz) and **48.9 / 61.9 Mbit/s** (SSV6256, RK3229, 5 GHz HT40) TCP `iperf3` up/down against `12.4 / 8.5` and `5.9 / 7.3 Mbit/s` for a clean-room `mac80211` rewrite [@rotava_ssv6xxx_2026], with roughly one-tenth of the rewrite's code. In graphics, one unified wrapper runs the unmodified 163-file ARM Mali Utgard (`r7p0`) GPU kernel driver [@rotava_mali_2026] on both a 32-bit Rockchip RK3229 (Mali-400 MP2, Linux 7.2.8) and a 64-bit Amlogic S905X (Mali-450 MP3, Linux 6.18.38), serving ARM's binary OpenGL ES 2.0 userspace (`libmali`). At matched hardware clocks, it renders an off-screen fragment fractal twice as fast as mainline `lima` (**8.8 vs. 4.2 FPS** at 300 MHz on RK3229; **17.1 vs. 8.4 FPS** at 400 MHz on S905X), with read-back checksums bit-identical to Mesa `llvmpipe`; on S905X it runs stably up to the device-tree maximum of 744 MHz, and a GPU-only test scales linearly with clock. A related port of a 2014 Amlogic NAND driver links its binary FTL unmodified to boot Debian on Linux 6.12 [@rotava_amlnf_2026].

Each deployment surfaced runtime platform traps now handled or flagged by `vendorwrap`: SDIO stack-buffer DMA under `CONFIG_VMAP_STACK`, host SDIO IRQ signalling mismatches, `vmf_insert_pfn()` `VM_FAULT_NOPAGE` checks, Device Tree interrupts no longer registered as platform resources, `CONFIG_PM_RUNTIME` silences, and direct `__user` reads under ARM privileged-access-never (PAN). `sdio_compat.h`, `mm_compat.h`, and the Device Tree/PM/timer/user-access shims in `legacy_api.h` are validated on hardware; the remaining shims (`dma_compat.h`, `usb_compat.h`, `net_compat.h`, `proc_compat.h`, `mac80211_compat.h`, `android_bsp.h`) are marked experimental: build- and load-tested in CI, but not yet used by a wrapped driver on hardware.

# Acknowledgements

The author acknowledges institutional context at Universidade Federal de São Paulo (UNIFESP).

# AI Usage Disclosure

Large language model coding assistants were used throughout this work: Anthropic Claude (Opus 5 and 5.5, via Claude Code) and Google Gemini helped write and debug the compatibility headers, Python tooling, tests, and case-study wrappers, and helped draft this paper. The author directed the work, validated hardware results, reviewed all code and text, and takes full responsibility for the content.

# References
