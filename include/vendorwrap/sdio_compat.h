/* SPDX-License-Identifier: GPL-2.0 */
/*
 * vendorwrap/sdio_compat.h - platform fixes for unmodified SDIO vendor
 * drivers running on current mainline kernels.
 *
 * Force-include this header (ccflags-y += -include ...) before every
 * vendor source file. It changes no vendor code; it redirects a few
 * kernel calls whose assumptions no longer hold on mainline hosts.
 *
 * 1. SDIO DMA from stack / vmalloc buffers.
 *    Vendor drivers often pass local buffers (u8 data[4]) straight to
 *    sdio_memcpy_*() / sdio_readsb() / sdio_writesb(). With
 *    CONFIG_VMAP_STACK the stack lives in vmalloc space and is not
 *    DMA-able; hosts such as meson-gx-mmc then fault the kernel. Buffers
 *    that are not DMA-able are bounced through kmalloc.
 *
 * 2. Signalling the SDIO interrupt from the driver.
 *    Some vendor HCIs "kick" their interrupt handler on enqueue with
 *    mmc_signal_sdio_irq(). That helper disables the host's SDIO IRQ and
 *    relies on the ksdioirqd thread to re-enable it. Hosts with real SDIO
 *    interrupts and no thread (MMC_CAP2_SDIO_IRQ_NOTHREAD, e.g. dw_mmc)
 *    never re-enable it on that path; for them sdio_signal_irq() is used.
 *
 * Opt-outs: define VW_NO_SDIO_DMA_BOUNCE or VW_NO_SDIO_IRQ_SIGNAL before
 * including this header to keep the original calls.
 */
#ifndef VENDORWRAP_SDIO_COMPAT_H
#define VENDORWRAP_SDIO_COMPAT_H

#include <linux/mmc/host.h>
#include <linux/mmc/sdio_func.h>
#include <linux/slab.h>
#include <linux/string.h>
#include <vendorwrap/dma_compat.h>

#ifndef VW_NO_SDIO_DMA_BOUNCE

static inline int vw_sdio_xfer(struct sdio_func *f, void *buf,
			       unsigned int addr, int cnt, bool rd, bool fifo)
{
	void *b;
	int ret;

	if (vw_dma_ok(buf))
		return rd ? (fifo ? sdio_readsb(f, buf, addr, cnt)
				  : sdio_memcpy_fromio(f, buf, addr, cnt))
			  : (fifo ? sdio_writesb(f, addr, buf, cnt)
				  : sdio_memcpy_toio(f, addr, buf, cnt));
	b = kmalloc(cnt, GFP_ATOMIC);
	if (!b)
		return -ENOMEM;
	if (!rd)
		memcpy(b, buf, cnt);
	ret = rd ? (fifo ? sdio_readsb(f, b, addr, cnt)
			 : sdio_memcpy_fromio(f, b, addr, cnt))
		 : (fifo ? sdio_writesb(f, addr, b, cnt)
			 : sdio_memcpy_toio(f, addr, b, cnt));
	if (rd && !ret)
		memcpy(buf, b, cnt);
	kfree(b);
	return ret;
}

#define sdio_memcpy_fromio(f, d, a, c) vw_sdio_xfer((f), (d), (a), (c), true, false)
#define sdio_memcpy_toio(f, a, s, c)   vw_sdio_xfer((f), (void *)(s), (a), (c), false, false)
#define sdio_readsb(f, d, a, c)        vw_sdio_xfer((f), (d), (a), (c), true, true)
#define sdio_writesb(f, a, s, c)       vw_sdio_xfer((f), (void *)(s), (a), (c), false, true)

#endif /* VW_NO_SDIO_DMA_BOUNCE */

#ifndef VW_NO_SDIO_IRQ_SIGNAL

static inline void vw_signal_sdio_irq(struct mmc_host *h)
{
	if (h->caps2 & MMC_CAP2_SDIO_IRQ_NOTHREAD)
		sdio_signal_irq(h);
	else
		mmc_signal_sdio_irq(h);
}

#define mmc_signal_sdio_irq(h) vw_signal_sdio_irq(h)

#endif /* VW_NO_SDIO_IRQ_SIGNAL */

#endif /* VENDORWRAP_SDIO_COMPAT_H */
