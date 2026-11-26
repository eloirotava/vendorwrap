/* SPDX-License-Identifier: GPL-2.0 */
/*
 * vendorwrap/mac80211_compat.h - mac80211/cfg80211 compatibility definitions
 * for pre-MLO (3.x/4.x) vendor SoftMAC Wi-Fi drivers on Linux 6.x and 7.x.
 *
 * Covers enum/constant renames, tx_status -> tx_status_skb, 4-arg
 * ieee80211_beacon_get_tim() -> 5-arg (link_id = 0), and single-link
 * accessors for sta->deflink and vif->bss_conf.
 */
#ifndef VENDORWRAP_MAC80211_COMPAT_H
#define VENDORWRAP_MAC80211_COMPAT_H

#include <linux/version.h>
#include <net/mac80211.h>

#ifndef IEEE80211_BAND_2GHZ
#define ieee80211_band		nl80211_band
#define IEEE80211_BAND_2GHZ	NL80211_BAND_2GHZ
#define IEEE80211_BAND_5GHZ	NL80211_BAND_5GHZ
#define IEEE80211_NUM_BANDS	NUM_NL80211_BANDS
#endif

#ifndef IEEE80211_MAX_AMPDU_BUF
#define IEEE80211_MAX_AMPDU_BUF	IEEE80211_MAX_AMPDU_BUF_HT
#endif

#ifndef FIF_PROMISC_IN_BSS
#define FIF_PROMISC_IN_BSS	0
#endif

#ifndef ieee80211_tx_status
#define ieee80211_tx_status(hw, skb)	ieee80211_tx_status_skb((hw), (skb))
#endif

#ifndef rate_control_send_low
#define rate_control_send_low(sta, priv_sta, txrc)	false
#endif

#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 0, 0)
#define __vw_beacon_tim_4(hw, vif, off, len) \
	(ieee80211_beacon_get_tim)((hw), (vif), (off), (len), 0)
#define __vw_beacon_tim_5(hw, vif, off, len, link) \
	(ieee80211_beacon_get_tim)((hw), (vif), (off), (len), (link))
#define __vw_beacon_tim_pick(_1, _2, _3, _4, _5, FN, ...)	FN
#undef ieee80211_beacon_get_tim
#define ieee80211_beacon_get_tim(...) \
	__vw_beacon_tim_pick(__VA_ARGS__, __vw_beacon_tim_5, __vw_beacon_tim_4)(__VA_ARGS__)

static inline struct ieee80211_sta_ht_cap *vw_sta_ht_cap(struct ieee80211_sta *sta)
{
	return &sta->deflink.ht_cap;
}

static inline u32 vw_sta_supp_rates(struct ieee80211_sta *sta,
				    enum nl80211_band band)
{
	return sta->deflink.supp_rates[band];
}
#endif /* >= 6.0 */

#endif /* VENDORWRAP_MAC80211_COMPAT_H */
