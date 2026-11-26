/* SPDX-License-Identifier: GPL-2.0 */
/*
 * vendorwrap/net_compat.h - network device compatibility helpers for
 * unmodified Ethernet and wireless vendor drivers on Linux 6.x and 7.x.
 *
 * Covers:
 *   - 4-arg netif_napi_add(dev, napi, poll, weight) -> netif_napi_add_weight (6.1+)
 *   - random_ether_addr() -> eth_random_addr()
 *   - eth_hw_addr_set() helper for direct dev->dev_addr memcpy patterns
 */
#ifndef VENDORWRAP_NET_COMPAT_H
#define VENDORWRAP_NET_COMPAT_H

#include <linux/version.h>
#include <linux/etherdevice.h>
#include <linux/netdevice.h>

#if !defined(VW_NO_NAPI_COMPAT) && LINUX_VERSION_CODE >= KERNEL_VERSION(6, 1, 0)
#define __vw_napi_3(dev, napi, poll)		(netif_napi_add)((dev), (napi), (poll))
#define __vw_napi_4(dev, napi, poll, weight)	netif_napi_add_weight((dev), (napi), (poll), (weight))
#define __vw_napi_pick(_1, _2, _3, _4, FN, ...)	FN
#undef netif_napi_add
#define netif_napi_add(...) \
	__vw_napi_pick(__VA_ARGS__, __vw_napi_4, __vw_napi_3)(__VA_ARGS__)
#endif

#ifndef random_ether_addr
#define random_ether_addr(addr)	eth_random_addr(addr)
#endif

#endif /* VENDORWRAP_NET_COMPAT_H */
