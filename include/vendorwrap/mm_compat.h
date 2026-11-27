/* SPDX-License-Identifier: GPL-2.0 */
/*
 * vendorwrap/mm_compat.h - memory-management, VMA, shrinker and shmem shims
 * for unmodified GPU, multimedia and buffer-allocator vendor drivers on
 * Linux 6.x and 7.x.
 *
 * Covers:
 *   - register_shrinker() / unregister_shrinker() (removed in Linux 6.7):
 *     bridged via shrinker_alloc() / shrinker_register() with a trampoline
 *     that passes the original embedded struct shrinker * to callbacks so
 *     container_of(shrinker, ...) in vendor code continues to work!
 *   - shmem_file_setup() 3rd argument change to vma_flags_t in Linux 7.x
 *   - zap_vma_ptes() replacement by zap_special_vma_range() in Linux 7.x
 *   - vm_insert_pfn() -> vmf_insert_pfn() wrapper (4.20+)
 */
#ifndef VENDORWRAP_MM_COMPAT_H
#define VENDORWRAP_MM_COMPAT_H

#include <linux/version.h>
#include <linux/mm.h>
#include <linux/shmem_fs.h>
#include <linux/shrinker.h>

/* ---- shrinker API (embedded struct shrinker -> shrinker_alloc, 6.7+) */
#if !defined(VW_NO_SHRINKER_COMPAT) && LINUX_VERSION_CODE >= KERNEL_VERSION(6, 7, 0)
static inline unsigned long vw_shrink_count_tramp(struct shrinker *real,
						  struct shrink_control *sc)
{
	struct shrinker *orig = real->private_data;

	return (orig && orig->count_objects) ? orig->count_objects(orig, sc) : 0;
}

static inline unsigned long vw_shrink_scan_tramp(struct shrinker *real,
						 struct shrink_control *sc)
{
	struct shrinker *orig = real->private_data;

	return (orig && orig->scan_objects) ?
		orig->scan_objects(orig, sc) : SHRINK_STOP;
}

static inline int vw_register_shrinker(struct shrinker *s)
{
	struct shrinker *real;

	if (!s)
		return -EINVAL;
	real = shrinker_alloc(s->flags, "vendorwrap-shrinker");
	if (!real)
		return -ENOMEM;
	real->count_objects = vw_shrink_count_tramp;
	real->scan_objects  = vw_shrink_scan_tramp;
	real->batch         = s->batch;
	real->seeks         = s->seeks;
	real->private_data  = s;
	s->private_data     = real;
	shrinker_register(real);
	return 0;
}

static inline void vw_unregister_shrinker(struct shrinker *s)
{
	struct shrinker *real = s ? s->private_data : NULL;

	if (real) {
		shrinker_free(real);
		s->private_data = NULL;
	}
}

#ifndef register_shrinker
#define register_shrinker(s)	vw_register_shrinker(s)
#endif
#ifndef unregister_shrinker
#define unregister_shrinker(s)	vw_unregister_shrinker(s)
#endif
#endif /* >= 6.7 */

/* ---- shmem_file_setup(..., VM_NORESERVE) -> vma_flags_t (Linux 7.x) */
#if !defined(VW_NO_SHMEM_COMPAT) && defined(EMPTY_VMA_FLAGS)
static inline struct file *vw_shmem_file_setup_vma(const char *name, loff_t size,
						   vma_flags_t flags)
{
	return (shmem_file_setup)(name, size, flags);
}

static inline struct file *vw_shmem_file_setup_ul(const char *name, loff_t size,
						  unsigned long legacy_flags)
{
	vma_flags_t vf = EMPTY_VMA_FLAGS;

	vf.__vma_flags[0] = legacy_flags;
	return (shmem_file_setup)(name, size, vf);
}

#define shmem_file_setup(name, sz, fl)				\
	_Generic((fl),						\
		vma_flags_t: vw_shmem_file_setup_vma,		\
		default:     vw_shmem_file_setup_ul		\
	)((name), (sz), (fl))
#endif /* EMPTY_VMA_FLAGS */

/* ---- zap_vma_ptes() -> zap_special_vma_range() (Linux 7.1+) ------- */
#if !defined(VW_NO_ZAP_VMA_COMPAT) && LINUX_VERSION_CODE >= KERNEL_VERSION(7, 1, 0)
static inline int vw_zap_vma_ptes(struct vm_area_struct *vma,
				  unsigned long address, unsigned long size)
{
	zap_special_vma_range(vma, address, size);
	return 0;
}
#ifndef zap_vma_ptes
#define zap_vma_ptes(vma, addr, size)	vw_zap_vma_ptes((vma), (addr), (size))
#endif
#endif

/* ---- vm_insert_pfn() -> vmf_insert_pfn() (Linux 4.20+) ------------ */
#if !defined(VW_NO_VM_INSERT_PFN_COMPAT) && LINUX_VERSION_CODE >= KERNEL_VERSION(4, 20, 0)
static inline int vw_vm_insert_pfn(struct vm_area_struct *vma,
				   unsigned long addr, unsigned long pfn)
{
	vm_fault_t ret = vmf_insert_pfn(vma, addr, pfn);

	if (ret & VM_FAULT_OOM)
		return -ENOMEM;
	if (ret & VM_FAULT_ERROR)
		return -EFAULT;
	return 0;
}
#ifndef vm_insert_pfn
#define vm_insert_pfn(vma, addr, pfn)	vw_vm_insert_pfn((vma), (addr), (pfn))
#endif
#endif

#endif /* VENDORWRAP_MM_COMPAT_H */
