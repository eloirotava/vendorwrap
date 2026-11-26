/* SPDX-License-Identifier: GPL-2.0 */
/*
 * vendorwrap/usb_compat.h - stack/vmalloc DMA bounce wrappers for USB
 * synchronous transfers in unmodified vendor drivers.
 *
 * Legacy 3.x/4.x USB Wi-Fi, DVB and serial vendor drivers routinely pass
 * small stack buffers (e.g. u8 val[4]) to usb_control_msg(), usb_bulk_msg()
 * and usb_interrupt_msg(). Mainline kernels reject non-kmalloc buffers in
 * usb_hcd_map_urb_for_dma() with -EAGAIN / WARN_ON_ONCE under
 * CONFIG_VMAP_STACK. Non-DMA-safe buffers are bounced through kmalloc.
 *
 * Opt-out: define VW_NO_USB_DMA_BOUNCE before including this header.
 */
#ifndef VENDORWRAP_USB_COMPAT_H
#define VENDORWRAP_USB_COMPAT_H

#include <linux/slab.h>
#include <linux/string.h>
#include <linux/usb.h>
#include <vendorwrap/dma_compat.h>

#ifndef VW_NO_USB_DMA_BOUNCE

static inline int vw_usb_control_msg(struct usb_device *dev, unsigned int pipe,
				     __u8 request, __u8 requesttype,
				     __u16 value, __u16 index,
				     void *data, __u16 size, int timeout)
{
	bool is_in = !!(requesttype & USB_DIR_IN);
	void *b;
	int ret;

	if (!size || !data || vw_dma_ok(data))
		return (usb_control_msg)(dev, pipe, request, requesttype,
					 value, index, data, size, timeout);
	b = kmalloc(size, GFP_NOIO);
	if (!b)
		return -ENOMEM;
	if (!is_in)
		memcpy(b, data, size);
	ret = (usb_control_msg)(dev, pipe, request, requesttype,
				value, index, b, size, timeout);
	if (is_in && ret > 0)
		memcpy(data, b, min_t(int, ret, size));
	kfree(b);
	return ret;
}

static inline int vw_usb_xfer_msg(struct usb_device *usb_dev, unsigned int pipe,
				  void *data, int len, int *actual_length,
				  int timeout, bool intr)
{
	bool is_in = usb_pipein(pipe);
	int act = 0;
	void *b;
	int ret;

	if (len <= 0 || !data || vw_dma_ok(data))
		return intr ? (usb_interrupt_msg)(usb_dev, pipe, data, len,
						  actual_length, timeout)
			    : (usb_bulk_msg)(usb_dev, pipe, data, len,
					     actual_length, timeout);
	b = kmalloc(len, GFP_NOIO);
	if (!b)
		return -ENOMEM;
	if (!is_in)
		memcpy(b, data, len);
	ret = intr ? (usb_interrupt_msg)(usb_dev, pipe, b, len, &act, timeout)
		   : (usb_bulk_msg)(usb_dev, pipe, b, len, &act, timeout);
	if (actual_length)
		*actual_length = act;
	if (is_in && ret == 0 && act > 0)
		memcpy(data, b, min(act, len));
	kfree(b);
	return ret;
}

#define usb_control_msg(d, p, r, rt, v, i, buf, sz, t) \
	vw_usb_control_msg((d), (p), (r), (rt), (v), (i), (buf), (sz), (t))
#define usb_bulk_msg(d, p, buf, l, a, t) \
	vw_usb_xfer_msg((d), (p), (buf), (l), (a), (t), false)
#define usb_interrupt_msg(d, p, buf, l, a, t) \
	vw_usb_xfer_msg((d), (p), (buf), (l), (a), (t), true)

#endif /* VW_NO_USB_DMA_BOUNCE */

#endif /* VENDORWRAP_USB_COMPAT_H */
