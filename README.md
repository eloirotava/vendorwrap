# vendorwrap

Run an **abandoned vendor Linux driver, unmodified**, on a current
mainline kernel.

Low-cost ARM boards, consumer routers, and repurposed embedded devices ship
with vendor drivers written for kernels that are a decade old—sometimes
including binary-only `.o` modules such as flash translation layers (FTLs).
`vendorwrap` is a C compatibility header library, a build template, and an
auditing/scaffolding CLI (`vw`) for *unmodified driver reuse through a
compatibility layer*: `vendor/` is compiled byte-for-byte as released, and
everything that depends on the new kernel or host platform lives in a thin,
verifiable wrapper around it. `vendorwrap` distills and generalizes the
compatibility shims and workflow developed across four prior hardware driver
projects (`amlnf`, `ssv6051-wrapper`, `ssv6x5x-wrapper`, and
`mali-utgard-wrapper`; see [`examples/`](examples/README.md)).

## Contents

| Path | Purpose |
|---|---|
| `include/vendorwrap/` | Modular kernel C headers (`legacy_api.h`, `dma_compat.h`, `mm_compat.h`, `sdio_compat.h`, `usb_compat.h`, `net_compat.h`, `mac80211_compat.h`, `proc_compat.h`, `android_bsp.h`) |
| `vendorwrap/` & `tools/vw` | Python CLI (`vw scan`, `vw init`, `vw stage`, `vw mkpatch`, `vw verify`) with pure-Python ELF `.o`/`.a` ABI inspection |
| `template/` | Reference `Makefile`, `Kbuild`, and `compat.h` |
| `docs/guide.md` | Step-by-step wrapping methodology and platform traps |
| `examples/` | Real-world wrapped drivers with archived Zenodo DOIs and benchmarks |
| `tests/` | Python unit/integration tests + live-loadable `vw_test.ko` kernel module |
| `paper/` | JOSS manuscript (`paper.md` and `paper.bib`) |

## What `vendorwrap` Fixes Automatically

1. **Compiler-invisible platform traps:**
   - **DMA from stack / `vmalloc` buffers (`CONFIG_VMAP_STACK`):** Vendor register helpers passing `u8 data[4]` on the stack to `sdio_memcpy_*()`, `usb_control_msg()`, or `usb_bulk_msg()` crash or fail on modern `arm64`/`x86_64` kernels. `sdio_compat.h` and `usb_compat.h` bounce non-DMA-safe buffers through `kmalloc`; `dma_compat.h` maps single-page `vmalloc` buffers in `dma_map_single()`.
   - **SDIO interrupt starvation (`MMC_CAP2_SDIO_IRQ_NOTHREAD`):** Calling `mmc_signal_sdio_irq()` disables the host IRQ and relies on `ksdioirqd`; hosts with hardware SDIO IRQs and no thread (e.g., `dw_mmc`) never re-enable it. `sdio_compat.h` dispatches `sdio_signal_irq()` on those hosts.
   - **Device Tree IRQ lookup & runtime PM silences:** in current kernels (verified on 6.18) `of_device_alloc()` no longer populates `IORESOURCE_IRQ` into `pdev->resource[]`, causing legacy `platform_get_resource*(pdev, IORESOURCE_IRQ, ...)` calls to return `NULL`; meanwhile `#ifdef CONFIG_PM_RUNTIME` silently compiles out `pm_runtime_get_sync()` and leaves SoC power domains off. `legacy_api.h` restores both automatically, while `mm_compat.h` and `vw scan` catch broken `0 != vmf_insert_pfn(...)` checks (`VM_FAULT_NOPAGE`).
2. **Legacy 3.x–5.x kernel API removals:**
   - `timespec` / `getnstimeofday` → `timespec64`, `del_timer*` → `timer_delete*`, `get_fs`/`set_fs` and legacy 4-arg `kernel_read` / `vfs_read`, 3-arg `access_ok`, 5-arg `of_property_for_each_u32`, `register_shrinker` → `shrinker_alloc` trampolines, `zap_vma_ptes` / `shmem_file_setup` (`vma_flags_t`), `proc_create` with `struct file_operations` → `struct proc_ops` trampolines, removed `pci_*` DMA wrappers, 2-arg `class_create`, 4-arg `netif_napi_add`, pre-MLO `mac80211` definitions, and Android `<linux/wakelock.h>` / `<linux/earlysuspend.h>` mapped onto `wakeup_source`.
3. **Static source & binary `.o` auditing (`vw scan`):**
   - Scans vendor `.c`/`.h`/`.mak` files for legacy APIs and stack-DMA hazards, inspects precompiled `.o`/`.a` ELF blobs in pure Python against `Module.symvers`, scaffolds wrappers with `WARN_ONCE` blob stubs (`vw init`), manages clean mechanical patch series (`vw stage` / `vw mkpatch`), and verifies via SHA-256 manifests that `vendor/` remains untouched (`vw verify`).

## History

`vendorwrap` consolidates a method developed on real hardware from April to
November 2026. The case-study repositories carry that history and are
archived on Zenodo: the SSV6051 direct port
([doi:10.5281/zenodo.24563758](https://doi.org/10.5281/zenodo.24563758), from April 2026),
the Amlogic NAND port
([doi:10.5281/zenodo.24563724](https://doi.org/10.5281/zenodo.24563724), September 2026),
the clean-room `ssv6xxx` rewrite
([doi:10.5281/zenodo.24563728](https://doi.org/10.5281/zenodo.24563728), September 2026),
and the wrappers in `examples/` (November 2026). This repository extracts
the reusable parts: the headers, the template, the guide and the `vw` tool.

## Validation Status

| Component | Status |
|---|---|
| `sdio_compat.h` (stack DMA bounce, IRQ signalling) | validated on hardware with two wrapped Wi-Fi drivers (S905X arm64, RK3229 arm) |
| `mm_compat.h` (`register_shrinker`, `vmf_insert_pfn` `VM_FAULT_NOPAGE`, `zap_vma_ptes`) & DT/PM/timer/user-access shims in `legacy_api.h` | validated on hardware with the wrapped ARM Mali Utgard GPU driver on RK3229 (`arm`, Linux 7.2.8) and S905X (`arm64`, Linux 6.18.38) |
| PAN / user-pointer & multi-string DT `compatible` traps | found and fixed in the Mali-400/450 wrapper on hardware (RK3229 & S905X) |
| **Experimental:** `dma_compat.h`, `usb_compat.h`, `net_compat.h`, `proc_compat.h`, `mac80211_compat.h`, `android_bsp.h` | build- and load-tested in CI (`tests/kmod/vw_test.c`); not yet exercised by a wrapped driver on hardware. Their interfaces may change once a real driver uses them. |
| `vw` CLI (scan, init, stage, mkpatch, verify) | unit- and integration-tested (25 tests in `tests/`) |

Note: `get_fs()`/`set_fs()` are compiled as no-ops, and legacy
`vfs_read`/`vfs_write` are mapped to `kernel_read`/`kernel_write`. Code that
uses `set_fs(KERNEL_DS)` to pass kernel buffers to other `__user` APIs must
be reviewed by hand.

## Measured Results

Two iComm SDIO Wi-Fi vendor drivers wrapped with `vendorwrap` vs. a clean-room `mac80211` rewrite (`ssv6xxx`), measured with TCP `iperf3` on identical hardware and access points (up/down, Mbit/s):

| Chip, board, kernel | Clean-room rewrite (`ssv6xxx`) | Vendor driver, wrapped |
|---|---|---|
| SSV6051, S905X, Linux 6.18, 2.4 GHz | 12.4 / 8.5 | **23.9 / 28.4** |
| SSV6256, RK3229, Linux 7.2, 2.4 GHz | 8.6 / 8.8 | **18.5 / 32.0** |
| SSV6256, RK3229, Linux 7.2, 5 GHz HT40 | 5.9 / 7.3 | **48.9 / 61.9** |

Unmodified ARM Mali Utgard (`r7p0`) GPU kernel driver wrapped with `vendorwrap` + `libmali` vs. mainline `lima` + Mesa 25.0, off-screen 640x360 fragment fractal with per-frame readback at identical GPU clocks (FPS):

| GPU, board, kernel, clock | Mainline `lima` (Mesa 25.0) | Vendor driver, wrapped (`libmali`) |
|---|---|---|
| Mali-400 MP2, RK3229 (`arm`), Linux 7.2.8, 300 MHz | 4.2 | **8.8** |
| Mali-450 MP3, S905X (`arm64`), Linux 6.18.38, 125 MHz | 3.5 | **7.4** |
| Mali-450 MP3, S905X (`arm64`), Linux 6.18.38, 400 MHz | 8.4 | **17.1** |

## Installation & Quick Start

Install the Python CLI (or invoke `./tools/vw` directly from a git checkout with zero external dependencies):

```sh
python3 -m pip install -e .
```

Audit an abandoned vendor driver, initialize a wrapper, and build against your target kernel `KDIR`:

```sh
vw scan /path/to/vendor-driver --kdir /lib/modules/$(uname -r)/build
vw init /path/to/vendor-driver -o mywrapper --kdir /lib/modules/$(uname -r)/build
make -C mywrapper KDIR=/lib/modules/$(uname -r)/build
vw verify mywrapper
```

When a change cannot be expressed in `compat/compat.h`, record a small build-time patch without touching `vendor/`:

```sh
vw stage mywrapper
$EDITOR mywrapper/work/hal.c
vw mkpatch -C mywrapper export-hal-symbol
vw verify mywrapper
```

See [`docs/guide.md`](docs/guide.md) for the complete guide.

## Running the Tests

```sh
# Python unit and CLI integration tests (stdlib unittest or pytest)
python3 -m unittest discover -s tests -v

# Kernel header compilation test (-Werror)
make -C tests/kmod KDIR=/lib/modules/$(uname -r)/build
```

## Citation & License

See [`CITATION.cff`](CITATION.cff) and [`paper/paper.md`](paper/paper.md). Licensed under **GPL-2.0-only** (see [`LICENSE`](LICENSE)).
