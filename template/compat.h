/* SPDX-License-Identifier: GPL-2.0 */
/*
 * compat.h - force-included (-include) before every vendor source file.
 *
 * Re-create here, on top of the current kernel, the legacy kernel API the
 * vendor code expects. Keep vendor/ untouched; when a change cannot be
 * expressed as a macro or helper, add a small patch under patches/ with
 * `vw mkpatch`.
 */
#ifndef WRAPPER_COMPAT_H
#define WRAPPER_COMPAT_H

#include <linux/version.h>

/* Core kernel API removals (timers, timespec64, VFS, class_create, ...). */
#include <vendorwrap/legacy_api.h>

/* Enable the subsystem headers needed by your driver (or run `vw init`): */
#include <vendorwrap/dma_compat.h>
#include <vendorwrap/sdio_compat.h>
/* #include <vendorwrap/usb_compat.h> */
/* #include <vendorwrap/net_compat.h> */
/* #include <vendorwrap/mac80211_compat.h> */
/* #include <vendorwrap/proc_compat.h> */
/* #include <vendorwrap/android_bsp.h> */

#endif /* WRAPPER_COMPAT_H */
