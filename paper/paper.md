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
    affiliation: 1
affiliations:
  - name: Universidade Federal de São Paulo (UNIFESP), Brazil
    index: 1
date: 26 November 2026
bibliography: paper.bib
---

# Summary

Low-cost embedded systems—single-board computers, consumer routers, and repurposed ARM appliances—frequently rely on out-of-tree Linux device drivers released once against a vendor kernel (such as Linux 3.4 or 3.10) and never upstreamed. Once the vendor kernel becomes obsolete, researchers and engineers face an expensive choice between maintaining an insecure kernel or spending months reverse-engineering hardware quirks to write a clean-room mainline driver.

`vendorwrap` is an open-source C header library, build template, and Python static-analysis toolkit (`vw`) for *unmodified driver reuse through a compatibility layer*. Instead of editing or rewriting vendor code, `vendorwrap` keeps the original vendor source tree (including precompiled binary `.o`/`.a` objects when present) byte-for-byte untouched, reconstructing the legacy kernel API and fixing broken platform assumptions through force-included headers (`-include`) and small, auditable build-time patches.

# Statement of Need

In experimental systems research, wireless testbeds, and low-cost scientific instrumentation, repurposing commodity ARM boards on current Linux kernels is often blocked by missing peripheral support (flash storage, SDIO/PCIe Wi-Fi, or custom buses). Clean-room rewrites require reverse-engineering undocumented register sequences, RF calibration tables, rate-control heuristics, and silicon errata workarounds that are already encoded inside the vendor release—or locked inside binary-only modules such as raw NAND flash translation layers (FTLs).

`vendorwrap` addresses two distinct needs in research software engineering:

1. **Rapid hardware enablement on mainline kernels:** Mechanical API evolution across a decade of Linux releases can be bridged quickly (especially when assisted by compiler-guided coding agents), whereas silent runtime platform mismatches cause crashes or severe throughput collapse that compilers cannot diagnose. `vendorwrap` packages reusable kernel shims and an automated detector for these runtime traps.
2. **Executable reference oracles:** When developing clean-room upstream drivers (e.g., against `mac80211`), running the original vendor driver unmodified on the *exact same* modern kernel, host controller, and user space provides a ground-truth behavioral and throughput baseline [@rotava_ssv6xxx_2026].

# State of the Field

Existing approaches occupy opposite ends of the maintenance spectrum. The Linux `backports` project [@backports] moves *modern* upstream drivers *backward* onto older kernels—the inverse of running an *old* vendor driver on a *current* kernel. Automated collateral-evolution tools such as Coccinelle [@padioleau_2008] transform driver source code in place, entangling mechanical API edits with vendor logic and complicating verification when binary objects are involved. Conversely, NDISWrapper [@ndiswrapper] executes Windows x86 network binaries through a foreign OS ABI layer rather than compiling native Linux C/ELF drivers against current kernel headers. `vendorwrap` fills the gap for native Linux out-of-tree drivers by keeping `vendor/` immutable and isolating kernel-version and host-controller adaptations in a thin, verifiable wrapper.

# Software Design

`vendorwrap` comprises three components:

- **Modular C compatibility headers (`include/vendorwrap/`):** Force-included before every vendor translation unit without modifying vendor files:
  - `dma_compat.h`, `sdio_compat.h`, and `usb_compat.h` fix **compiler-invisible platform traps**: under `CONFIG_VMAP_STACK` (default on `arm64` and `x86_64`), stack-allocated register buffers passed to `sdio_memcpy_*()` or `usb_control_msg()` fault or fail DMA mapping and are transparently bounced through `kmalloc`; single-page `vmalloc` buffers in `dma_map_single()` fall back to page mapping; and `mmc_signal_sdio_irq()` is redirected to `sdio_signal_irq()` on `MMC_CAP2_SDIO_IRQ_NOTHREAD` hosts (e.g., `dw_mmc`), preventing permanent IRQ starvation.
  - `legacy_api.h`, `proc_compat.h`, `net_compat.h`, `mac80211_compat.h`, and `android_bsp.h` bridge common 3.x–5.x removals onto Linux 6.x/7.x (`timespec64`, `timer_delete*`, `get_fs`/`set_fs`, legacy 4-argument `kernel_read`, `struct proc_ops` trampolines, removed `pci_*` DMA wrappers, 2-argument `class_create`, 4-argument `netif_napi_add`, pre-MLO `mac80211` symbols, and Android `<linux/wakelock.h>` mapped onto `wakeup_source`).
- **Auditor and scaffolding CLI (`vw`):** Written in dependency-free Python:
  - `vw scan` audits a vendor tree, mapping legacy calls to `<vendorwrap/*.h>` headers, detecting stack-allocated buffers passed to SDIO/USB/DMA sinks, flagging build-flag hazards (`-Werror`, commented-out HCI enqueue wakeups), and parsing ELF32/ELF64 `.o`/`.a` binary blobs in pure Python to list unresolved external symbols against a target `Module.symvers`.
  - `vw init`, `vw stage`, `vw mkpatch`, and `vw verify` generate the wrapper layout (`vendor/`, `compat/`, `patches/`, `Kbuild`, `Makefile`), emit `WARN_ONCE` C stub templates for binary blobs, record deterministic unified diffs, and verify via SHA-256 manifests that `vendor/` remains untouched.
- **Kernel and unit test suites (`tests/`):** Verified in CI via Python unit tests and by compiling, loading (`insmod`), exercising `/proc/vw_test`, and unloading (`rmmod`) `vw_test.ko` with `-Werror` on a live Linux kernel.

# Research Impact and Case Studies

`vendorwrap` distills patterns validated on hardware across storage and wireless subsystems: wrapping a 2014 Amlogic raw NAND driver with a binary-only FTL object to boot Debian from flash on Linux 6.12; wrapping a factory router Wi-Fi driver on Linux 6.12; and wrapping two abandoned iComm SDIO Wi-Fi drivers (`ssv6051` from 2016 and `ssv6x5x` from 2019) on Linux 6.18 and 7.2 [@rotava_ssv6051_2026; @rotava_ssv6x5x_2026]. On identical boards and access points, the wrapped vendor drivers achieve **23.9 / 28.4 Mbit/s** (SSV6051, 2.4 GHz) and **48.9 / 61.9 Mbit/s** (SSV6256, 5 GHz HT40) up/down in TCP `iperf3`, outperforming a clean-room `mac80211` rewrite (`12.4 / 8.5` and `5.9 / 7.3 Mbit/s`) [@rotava_ssv6xxx_2026] at roughly one-tenth the code size.

# Acknowledgements

The author acknowledges hardware and institutional support context at Universidade Federal de São Paulo (UNIFESP).

# References
