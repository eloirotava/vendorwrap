/* SPDX-License-Identifier: GPL-2.0 */
/*
 * vendorwrap/legacy_api.h - core kernel API shims for 3.x/4.x/5.x vendor
 * drivers compiled unmodified on Linux 6.x and 7.x.
 *
 * Covers the mechanical removals seen across NAND/MTD, SoC platform, USB,
 * network and Wi-Fi vendor drivers:
 *   - MODULE_SUPPORTED_DEVICE (removed in 5.12)
 *   - strncpy (removed from <linux/string.h> in 6.8+)
 *   - 32-bit timespec / getnstimeofday / get_monotonic_boottime (removed 5.6)
 *   - del_timer / del_timer_sync -> timer_delete* (removed in 6.15)
 *   - get_fs / set_fs / KERNEL_DS + legacy 4-arg kernel_read & vfs_read/write
 *   - PDE_DATA -> pde_data (removed in 5.17)
 *   - ioremap_nocache -> ioremap (removed in 5.6)
 *   - 2-arg class_create(owner, name) -> 1-arg class_create(name) (6.4+)
 *   - sched_setscheduler -> sched_setattr_nocheck (unexported in 5.9)
 */
#ifndef VENDORWRAP_LEGACY_API_H
#define VENDORWRAP_LEGACY_API_H

#include <linux/version.h>
#include <linux/device/class.h>
#include <linux/err.h>
#include <linux/fs.h>
#include <linux/io.h>
#include <linux/kernel.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/proc_fs.h>
#include <linux/sched.h>
#include <linux/sched/clock.h>
#include <linux/string.h>
#include <linux/time64.h>
#include <linux/timekeeping.h>
#include <linux/timer.h>
#include <linux/uaccess.h>
#include <uapi/linux/sched/types.h>

#ifndef MODULE_SUPPORTED_DEVICE
#define MODULE_SUPPORTED_DEVICE(x)
#endif

#ifndef PTR_RET
#define PTR_RET(p)		PTR_ERR_OR_ZERO(p)
#endif

#ifndef ktime_get_boot_ns
#define ktime_get_boot_ns()	ktime_get_boottime_ns()
#endif

/* ---- CONFIG_PM_RUNTIME (merged into CONFIG_PM in Linux 3.19) ------ */
#if defined(CONFIG_PM) && !defined(CONFIG_PM_RUNTIME)
#define CONFIG_PM_RUNTIME	1
#endif

/*
 * ---- DT IORESOURCE_IRQ lookup (Linux 5.18+ of_device_alloc) -------
 * Commit a1a2b7125e10 stopped pre-populating IORESOURCE_IRQ entries in
 * platform_device->resource[] for Device Tree nodes, causing legacy
 * platform_get_resource*(pdev, IORESOURCE_IRQ, ...) calls to return NULL.
 */
#if !defined(VW_NO_PLATFORM_IRQ_COMPAT) && LINUX_VERSION_CODE >= KERNEL_VERSION(5, 18, 0)
static inline struct resource *vw_irq_to_resource(int irq, const char *name)
{
	static struct resource pool[16];
	static unsigned int idx;
	struct resource *r;

	if (irq <= 0)
		return NULL;
	r = &pool[(idx++) & 15];
	memset(r, 0, sizeof(*r));
	r->start = irq;
	r->end   = irq;
	r->flags = IORESOURCE_IRQ;
	r->name  = name;
	return r;
}

static inline struct resource *
vw_platform_get_resource(struct platform_device *dev, unsigned int type,
			 unsigned int num)
{
	struct resource *r = (platform_get_resource)(dev, type, num);

	if (!r && type == IORESOURCE_IRQ)
		r = vw_irq_to_resource(platform_get_irq_optional(dev, num),
				       dev_name(&dev->dev));
	return r;
}

static inline struct resource *
vw_platform_get_resource_byname(struct platform_device *dev, unsigned int type,
				const char *name)
{
	struct resource *r = (platform_get_resource_byname)(dev, type, name);

	if (!r && type == IORESOURCE_IRQ && name)
		r = vw_irq_to_resource(platform_get_irq_byname_optional(dev, name),
				       name);
	return r;
}

#define platform_get_resource(d, t, n) \
	vw_platform_get_resource((d), (t), (n))
#define platform_get_resource_byname(d, t, n) \
	vw_platform_get_resource_byname((d), (t), (n))
#endif

/* ---- 3-arg access_ok(type, addr, size) -> 2-arg (Linux 5.0+) ------ */
#if !defined(VW_NO_ACCESS_OK_COMPAT) && LINUX_VERSION_CODE >= KERNEL_VERSION(5, 0, 0)
#ifndef VERIFY_READ
#define VERIFY_READ	0
#define VERIFY_WRITE	1
#endif
static inline bool vw_access_ok(const void __user *addr, unsigned long size)
{
	return access_ok(addr, size);
}
#define __vw_access_ok_2(addr, size)		vw_access_ok((const void __user *)(uintptr_t)(addr), (size))
#define __vw_access_ok_3(type, addr, size)	({ (void)(type); vw_access_ok((const void __user *)(uintptr_t)(addr), (size)); })
#define __vw_access_ok_pick(_1, _2, _3, FN, ...)	FN
#undef access_ok
#define access_ok(...) \
	__vw_access_ok_pick(__VA_ARGS__, __vw_access_ok_3, __vw_access_ok_2)(__VA_ARGS__)
#endif

/* ---- 5-arg of_property_for_each_u32 -> 3/5-arg compatible --------- */
#if !defined(VW_NO_OF_U32_COMPAT) && defined(of_property_for_each_u32)
#define __vw_of_u32_3(np, propname, u)						\
	for (struct { const struct property *p; const __be32 *it; } __vw_it =	\
		{ of_find_property((np), (propname), NULL),			\
		  of_prop_next_u32(__vw_it.p, NULL, &(u)) };			\
	     __vw_it.it;							\
	     __vw_it.it = of_prop_next_u32(__vw_it.p, __vw_it.it, &(u)))
#define __vw_of_u32_5(np, propname, prop, p, u)					\
	for ((prop) = of_find_property((np), (propname), NULL),			\
	     (p) = of_prop_next_u32((prop), NULL, &(u));			\
	     (p);								\
	     (p) = of_prop_next_u32((prop), (p), &(u)))
#define __vw_of_u32_pick(_1, _2, _3, _4, _5, FN, ...)	FN
#undef of_property_for_each_u32
#define of_property_for_each_u32(...) \
	__vw_of_u32_pick(__VA_ARGS__, __vw_of_u32_5, _bad4, __vw_of_u32_3)(__VA_ARGS__)
#endif

/* ---- strncpy (removed from kernel headers in 6.8+) ---------------- */
#ifndef VW_NO_STRNCPY_COMPAT
static inline char *vw_strncpy(char *dst, const char *src, size_t n)
{
	size_t i;

	for (i = 0; i < n && src[i]; i++)
		dst[i] = src[i];
	for (; i < n; i++)
		dst[i] = '\0';
	return dst;
}
#undef strncpy
#define strncpy(d, s, n) vw_strncpy((d), (s), (n))
#endif

/* ---- 32-bit timespec -> timespec64 -------------------------------- */
#ifndef VW_NO_TIME32_COMPAT
#define timespec			timespec64
#define getnstimeofday(ts)		ktime_get_real_ts64(ts)
#define get_monotonic_boottime(ts)	ktime_get_boottime_ts64(ts)
#define timespec_sub(a, b)		timespec64_sub(a, b)
#define timespec_to_ns(ts)		timespec64_to_ns(ts)
#endif

/* ---- del_timer / del_timer_sync -> timer_delete* (6.2+, gone 6.15) */
#if !defined(VW_NO_TIMER_DELETE_COMPAT) && LINUX_VERSION_CODE >= KERNEL_VERSION(6, 2, 0)
#ifndef del_timer
#define del_timer(t)		timer_delete(t)
#endif
#ifndef del_timer_sync
#define del_timer_sync(t)	timer_delete_sync(t)
#endif
#endif

/* ---- get_fs / set_fs & legacy file I/O ---------------------------- */
#ifndef VW_NO_VFS_COMPAT
#ifndef KERNEL_DS
typedef int vw_mm_segment_t;
#define mm_segment_t	vw_mm_segment_t
#define KERNEL_DS	0
#define USER_DS		0
#define get_ds()	0
#define get_fs()	0
#define set_fs(x)	do { (void)(x); } while (0)
#endif

/*
 * Legacy kernel_read(file, offset, char *addr, unsigned long count) vs
 * modern kernel_read(file, void *buf, size_t count, loff_t *pos).
 * Dispatch at compile time via _Generic on the 2nd argument: integer offset
 * selects the 3.x/4.x wrapper; pointer selects the modern call.
 */
static inline ssize_t vw_kernel_read_legacy(struct file *file, loff_t offset,
					    void *buf, unsigned long count)
{
	return (kernel_read)(file, buf, count, &offset);
}

static inline ssize_t vw_kernel_read_modern(struct file *file, void *buf,
					    size_t count, loff_t *pos)
{
	return (kernel_read)(file, buf, count, pos);
}

#define kernel_read(f, a2, a3, a4)					\
	_Generic((a2),							\
		loff_t:        vw_kernel_read_legacy,			\
		int:           vw_kernel_read_legacy,			\
		long:          vw_kernel_read_legacy,			\
		unsigned int:  vw_kernel_read_legacy,			\
		unsigned long: vw_kernel_read_legacy,			\
		default:       vw_kernel_read_modern			\
	)((f), (a2), (a3), (a4))

#ifndef vfs_read
#define vfs_read(f, buf, n, pos)	(kernel_read)((f), (buf), (n), (pos))
#endif
#ifndef vfs_write
#define vfs_write(f, buf, n, pos)	kernel_write((f), (buf), (n), (pos))
#endif
#endif /* VW_NO_VFS_COMPAT */

/* ---- procfs PDE_DATA & ioremap_nocache ---------------------------- */
#ifndef PDE_DATA
#define PDE_DATA(inode)		pde_data(inode)
#endif

#ifndef ioremap_nocache
#define ioremap_nocache(pa, sz)	ioremap((pa), (sz))
#endif

/* ---- 2-arg class_create(owner, name) -> 1-arg (6.4+) -------------- */
#if !defined(VW_NO_CLASS_CREATE_COMPAT) && LINUX_VERSION_CODE >= KERNEL_VERSION(6, 4, 0)
#define __vw_class_create_1(name)		(class_create)(name)
#define __vw_class_create_2(owner, name)	({ (void)(owner); (class_create)(name); })
#define __vw_class_create_pick(_1, _2, FN, ...)	FN
#undef class_create
#define class_create(...) \
	__vw_class_create_pick(__VA_ARGS__, __vw_class_create_2, __vw_class_create_1)(__VA_ARGS__)
#endif

/* ---- sched_setscheduler -> sched_setattr_nocheck ------------------ */
#ifndef VW_NO_SCHED_COMPAT
static inline int vw_sched_setscheduler(struct task_struct *p, int policy,
					const struct sched_param *sp)
{
	struct sched_attr attr = {
		.size		= sizeof(attr),
		.sched_policy	= policy,
		.sched_priority	= sp ? sp->sched_priority : 0,
	};

	return sched_setattr_nocheck(p, &attr);
}
#define sched_setscheduler(p, pol, sp)	vw_sched_setscheduler((p), (pol), (sp))
#endif

#endif /* VENDORWRAP_LEGACY_API_H */
