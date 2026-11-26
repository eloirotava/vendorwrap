/* SPDX-License-Identifier: GPL-2.0 */
/*
 * vendorwrap/android_bsp.h - mainline replacements for out-of-tree Android
 * kernel APIs (<linux/wakelock.h>, <linux/earlysuspend.h>) commonly included
 * by TV-box and SBC vendor drivers (Linux 3.4 / 3.10 / 4.4 BSPs).
 *
 * Add -I$(VENDORWRAP)/include/vendorwrap/android to ccflags-y so untouched
 * vendor #include <linux/wakelock.h> and <linux/earlysuspend.h> directives
 * resolve to this header automatically.
 *
 * wake_lock is mapped onto mainline struct wakeup_source so power-management
 * stay-awake semantics continue to work; define VW_WAKELOCK_NOOP for pure
 * no-op stubs.
 */
#ifndef VENDORWRAP_ANDROID_BSP_H
#define VENDORWRAP_ANDROID_BSP_H

#include <linux/device.h>
#include <linux/jiffies.h>
#include <linux/types.h>

enum {
	WAKE_LOCK_SUSPEND,
	WAKE_LOCK_IDLE,
	WAKE_LOCK_TYPE_COUNT
};

struct wake_lock {
#ifndef VW_WAKELOCK_NOOP
	struct wakeup_source *ws;
#else
	int dummy;
#endif
};

static inline void wake_lock_init(struct wake_lock *lock, int type,
				  const char *name)
{
	(void)type;
#ifndef VW_WAKELOCK_NOOP
	lock->ws = wakeup_source_register(NULL, name ? name : "vendorwrap");
#else
	(void)name;
	lock->dummy = 0;
#endif
}

static inline void wake_lock_destroy(struct wake_lock *lock)
{
#ifndef VW_WAKELOCK_NOOP
	if (lock && lock->ws) {
		wakeup_source_unregister(lock->ws);
		lock->ws = NULL;
	}
#else
	(void)lock;
#endif
}

static inline void wake_lock(struct wake_lock *lock)
{
#ifndef VW_WAKELOCK_NOOP
	if (lock && lock->ws)
		__pm_stay_awake(lock->ws);
#else
	(void)lock;
#endif
}

static inline void wake_lock_timeout(struct wake_lock *lock, long timeout)
{
#ifndef VW_WAKELOCK_NOOP
	if (lock && lock->ws)
		__pm_wakeup_event(lock->ws, jiffies_to_msecs(timeout));
#else
	(void)lock;
	(void)timeout;
#endif
}

static inline void wake_unlock(struct wake_lock *lock)
{
#ifndef VW_WAKELOCK_NOOP
	if (lock && lock->ws)
		__pm_relax(lock->ws);
#else
	(void)lock;
#endif
}

static inline int wake_lock_active(struct wake_lock *lock)
{
#ifndef VW_WAKELOCK_NOOP
	return (lock && lock->ws) ? lock->ws->active : 0;
#else
	(void)lock;
	return 0;
#endif
}

/* ---- Android early_suspend (removed with Android 4.x; safe no-ops) */
enum {
	EARLY_SUSPEND_LEVEL_BLANK_SCREEN = 50,
	EARLY_SUSPEND_LEVEL_STOP_DRAWING = 100,
	EARLY_SUSPEND_LEVEL_DISABLE_FB   = 150,
};

struct early_suspend {
	int level;
	void (*suspend)(struct early_suspend *h);
	void (*resume)(struct early_suspend *h);
};

static inline void register_early_suspend(struct early_suspend *handler)
{
	(void)handler;
}

static inline void unregister_early_suspend(struct early_suspend *handler)
{
	(void)handler;
}

#endif /* VENDORWRAP_ANDROID_BSP_H */
