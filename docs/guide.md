# Wrapping an abandoned vendor driver

This guide is the method behind the three wrappers in `examples/`. It took
months to learn; with it, each of those wrappers took a few hours.

The goal: build the vendor's driver **unmodified** against a current
kernel. All knowledge about the new kernel and the new platform goes into
a small compatibility layer. The vendor tree is never edited.

## 1. Lay out the wrapper

```
mywrapper/
├── vendor/      the vendor driver, exactly as released (never edited)
├── compat/      compat.h (force-included) and compat.c (helpers)
├── patches/     small, mechanical patches applied at build time
├── Kbuild       the vendor's flags + platform changes
├── Makefile     from template/
└── vendorwrap/  this repository (submodule or symlink)
```

Copy `template/Makefile`, `template/Kbuild` and `template/compat.h`, or let
`vw` audit the vendor tree and generate them automatically:

```sh
vw scan /path/to/vendor --kdir /lib/modules/$(uname -r)/build
vw init /path/to/vendor -o mywrapper --kdir /lib/modules/$(uname -r)/build
```

The Makefile copies `vendor/` to `build/`, adds `compat/` and the vendorwrap
headers, applies `patches/*.patch` in order and runs Kbuild there. `vw verify`
checks the SHA-256 manifest to ensure `vendor/` stays untouched.

## 2. Start from the vendor's own build flags

Vendor trees carry a flag file (`config.mak`, `platform-config.mak`, ...).
Include it from `Kbuild` and change only what is platform-specific: drop
the vendor platform (Android, the SoC vendor kernel), keep everything that
describes the chip. Read the commented-out options too: some of them are
the platform switches you will need (see section 6).

## 3. Compile, and map each error to the new API

Build, take the first error, and fix it in `compat.h`, not in the vendor
code. Typical gaps between a 2015-2019 driver and a 6.x/7.x kernel:

| old | new | where |
|---|---|---|
| `sta->ht_cap`, `sta->supp_rates` | `sta->deflink.*` | mac80211 (MLO) |
| `bss_conf.assoc`, `aid` | `vif->cfg.*` | mac80211 |
| `init_timer`, `.data` | `timer_setup` | timers |
| `RX_FLAG_HT`, `RX_FLAG_40MHZ` | `rx_status->encoding`, `bw` | mac80211 RX |
| `hw->flags \|= ...` | `ieee80211_hw_set()` | mac80211 |
| `.remove` returns `int` | returns `void` | platform drivers |
| `task->state` | `task->__state` | scheduler |
| `fp->f_op->read` | `kernel_read()` | VFS |
| `michael_mic`, `ecb(arc4)` hashes | `lib/crypto` | crypto |

Callbacks whose signature changed (most of `struct ieee80211_ops`) are
bridged in `compat.c`: register a table of new-style callbacks that call
the vendor's old-style ones. An LLM assistant is very good at this part:
it is mechanical and every step is checked by the compiler.

## 4. When a macro is not enough, write a patch

Some changes cannot be expressed as a macro (a `static` symbol that is
exported, a structure member that moved). Make them as small patches:

```sh
vw stage mywrapper
$EDITOR mywrapper/work/path/to/file.c       # the mechanical change
vw mkpatch -C mywrapper short-name
vw verify mywrapper
```

Keep each patch mechanical and explain it in one line. The two examples
need nine or ten patches of about 100 lines in total.

## 5. Never trust "it compiles"

The compiler cannot see semantic breakage. Watch for:

- **Constants in place of removed fields.** Replacing a field that no
  longer exists by `0` or `true` compiles and silently disables features.
- **Two drivers for one card.** If another driver for the same SDIO ID
  is installed, udev may load it when your wrapper re-initialises the
  card; two modules built from the same vendor code export the same
  symbols and the kernel crashes. Block the other one while testing:
  `echo "install other_module /bin/false" > /etc/modprobe.d/block.conf`.
- **Measure over the air.** If the board also has Ethernet on the same
  subnet, Wi-Fi measurements can silently leave through Ethernet. Lock
  the access point by BSSID, pin traffic from the Wi-Fi address to the
  Wi-Fi interface with a policy route, and compare the transfer volume
  with the interface byte counters.

## 6. Platform assumptions: the real cost

The vendor wrote the driver for one SoC and one vendor kernel. On a
mainline host, these assumptions broke in our examples; the fixes are in
`include/vendorwrap/sdio_compat.h` and the flag below.

1. **DMA from the stack.** Register helpers pass `u8 data[4]` on the
   stack to `sdio_memcpy_*()`. With `CONFIG_VMAP_STACK` (common on arm64)
   that buffer is not DMA-able and the host controller can crash the
   kernel. `sdio_compat.h` bounces such buffers through `kmalloc`.
2. **Waiting for an interrupt that is polled.** The vendor HCI may queue a
   frame and wait for the chip's interrupt before sending it. On hosts
   without SDIO interrupts (`meson-gx-mmc` without `cap-sdio-irq`) the
   MMC core polls once per tick, so every packet waits a tick: about 225
   packets per second with an idle CPU. Look for a vendor option to send
   on enqueue (in the iComm drivers:
   `ENABLE_WAKE_IO_ISR_WHEN_HCI_ENQUEUE`) and enable it in `Kbuild`.
3. **Kicking the interrupt on a host without an IRQ thread.** Sending on
   enqueue calls `mmc_signal_sdio_irq()`, which disables the SDIO IRQ and
   relies on `ksdioirqd` to re-enable it. Hosts with real SDIO interrupts
   and no thread (`MMC_CAP2_SDIO_IRQ_NOTHREAD`, e.g. `dw_mmc`) never do,
   and throughput collapses to well under 1 Mbit/s. `sdio_compat.h` calls
   `sdio_signal_irq()` on those hosts.
4. **Device Tree IRQ resources & `CONFIG_PM_RUNTIME` on SoC power domains.**
   In current kernels (verified on 6.18), `of_device_alloc()` no longer
   lets Device Tree `platform_device`s pre-populate `IORESOURCE_IRQ` into `pdev->resource[]`, so legacy
   `platform_get_resource*(pdev, IORESOURCE_IRQ, ...)` calls silently return
   `NULL`. Meanwhile `CONFIG_PM_RUNTIME` was folded into `CONFIG_PM` in
   Linux 3.19, compiling out `#ifdef CONFIG_PM_RUNTIME` guards and leaving
   SoC generic power domains (`genpd`) off when MMIO begins (causing instant
   AXI bus lockups). `legacy_api.h` restores both automatically.
5. **`vmf_insert_pfn()` return-code inversion (`VM_FAULT_NOPAGE`).**
   `vm_insert_pfn()` returned `0` on success, whereas `vmf_insert_pfn()`
   (4.20+) returns `VM_FAULT_NOPAGE` (`0x100`). Naive ports that keep
   `if (0 != ret)` fail every `mmap()` with `-EFAULT` despite compiling
   cleanly. `mm_compat.h` and `vw scan` catch and bridge this automatically.
6. **Reading user memory directly (ARM PAN).** Old drivers sometimes copy
   an ioctl argument with `copy_from_user()` and then read one more field
   through the original `__user` pointer. Kernels with privileged-access-
   never protection (`CONFIG_CPU_SW_DOMAIN_PAN` on 32-bit ARM, PAN on
   arm64) fault on that access (`page domain fault` on the first ioctl
   that reaches it). Grep for `uargs->`-style dereferences of `__user`
   pointers and read the field from the copied structure instead; in the
   Mali-400/450 wrapper this is a one-line patch.
7. **Multi-string Device Tree `compatible` & synchronous clock muxes.**
   Vendor DT code that calls `of_property_read_string(np, "compatible", ...)`
   inspects only the first compatible string (e.g. `"amlogic,meson-gxl-mali"`)
   and misses `"arm,mali-450"`, misconfiguring internal IP blocks and triggering
   ARM64 `Asynchronous SError`; shim it with `of_device_is_compatible()`.
   Likewise, on SoCs with synchronous glitch-free clock muxes (`CLK_SET_RATE_GATE`,
   e.g. Amlogic Meson GX `CLKID_MALI`), always call `clk_prepare_enable()`
   *before* `clk_set_rate()` so the mux never switches with gated inputs.

The symptom of traps 1 to 3 is the same: the driver works, slowly or
briefly, with an idle CPU. When you see that, look for a wait, not for a
slow code path. Traps 4 to 7 crash or fail at the first use instead.

## 7. What you inherit

A wrapper reproduces the vendor driver faithfully, bugs included. In the
examples: WPA2-Enterprise did not complete on one board, and the module
refuses `rmmod`. Fix such bugs with further small patches, outside
`vendor/`. A rewrite is only worth its cost if the goal is upstream
inclusion.
