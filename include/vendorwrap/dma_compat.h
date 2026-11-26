/* SPDX-License-Identifier: GPL-2.0 */
/*
 * vendorwrap/dma_compat.h - DMA safety and legacy PCI DMA wrappers for
 * unmodified vendor drivers running on modern mainline kernels.
 *
 * 1. Stack / vmalloc DMA check (vw_dma_ok).
 *    With CONFIG_VMAP_STACK (default on arm64 and x86_64), kernel stacks
 *    live in vmalloc space and cannot be passed to streaming DMA APIs.
 *
 * 2. Single-page vmalloc fallback for dma_map_single().
 *    Linux 6.x rejects vmalloc pointers in dma_map_single() with
 *    DMA_MAPPING_ERROR. Legacy vendor OS layers (e.g. router Wi-Fi rings)
 *    occasionally pass single-page vmalloc buffers; mapping the underlying
 *    page preserves behaviour without touching vendor code.
 *
 * 3. Legacy PCI DMA API (pci_alloc_consistent, pci_map_single, ...).
 *    Removed in Linux 5.18; mapped onto dma_alloc_coherent / dma_map_*.
 *    Allocations use GFP_KERNEL when sleepable so probe paths do not
 *    exhaust the 256 KiB atomic coherent pool on small ARM boards.
 *
 * Opt-outs: VW_NO_DMA_VMALLOC_FALLBACK, VW_NO_PCI_DMA_COMPAT.
 */
#ifndef VENDORWRAP_DMA_COMPAT_H
#define VENDORWRAP_DMA_COMPAT_H

#include <linux/version.h>
#include <linux/dma-mapping.h>
#include <linux/irqflags.h>
#include <linux/mm.h>
#include <linux/preempt.h>
#include <linux/sched/task_stack.h>
#include <linux/slab.h>
#include <linux/vmalloc.h>

/* True if @p lies in linear kernel memory suitable for streaming DMA. */
static inline bool vw_dma_ok(const void *p)
{
	return p && virt_addr_valid(p) && !object_is_on_stack(p);
}

#ifndef VW_NO_DMA_VMALLOC_FALLBACK
static inline dma_addr_t vw_dma_map_single(struct device *dev, void *ptr,
					   size_t size,
					   enum dma_data_direction dir)
{
	if (is_vmalloc_addr(ptr)) {
		unsigned long off = offset_in_page(ptr);

		if (off + size <= PAGE_SIZE)
			return dma_map_page(dev, vmalloc_to_page(ptr), off,
					    size, dir);
	}
	return dma_map_single_attrs(dev, ptr, size, dir, 0);
}

#undef dma_map_single
#define dma_map_single(d, p, s, dir) \
	vw_dma_map_single((d), (p), (size_t)(s), (enum dma_data_direction)(dir))
#endif /* VW_NO_DMA_VMALLOC_FALLBACK */

#if !defined(VW_NO_PCI_DMA_COMPAT) && !defined(PCI_DMA_TODEVICE)
#include <linux/pci.h>

#define PCI_DMA_BIDIRECTIONAL	DMA_BIDIRECTIONAL
#define PCI_DMA_TODEVICE	DMA_TO_DEVICE
#define PCI_DMA_FROMDEVICE	DMA_FROM_DEVICE
#define PCI_DMA_NONE		DMA_NONE

static inline struct device *vw_pci_dev(struct pci_dev *hwdev)
{
	return hwdev ? &hwdev->dev : NULL;
}

static inline void *pci_alloc_consistent(struct pci_dev *hwdev, size_t size,
					 dma_addr_t *dma_handle)
{
	gfp_t gfp = (in_atomic() || irqs_disabled()) ? GFP_ATOMIC : GFP_KERNEL;

	return dma_alloc_coherent(vw_pci_dev(hwdev), size, dma_handle,
				  gfp | __GFP_ZERO);
}

static inline void pci_free_consistent(struct pci_dev *hwdev, size_t size,
				       void *vaddr, dma_addr_t dma_handle)
{
	dma_free_coherent(vw_pci_dev(hwdev), size, vaddr, dma_handle);
}

static inline dma_addr_t pci_map_single(struct pci_dev *hwdev, void *ptr,
					size_t size, int direction)
{
	return dma_map_single(vw_pci_dev(hwdev), ptr, size,
			      (enum dma_data_direction)direction);
}

static inline void pci_unmap_single(struct pci_dev *hwdev, dma_addr_t dma_addr,
				    size_t size, int direction)
{
	dma_unmap_single(vw_pci_dev(hwdev), dma_addr, size,
			 (enum dma_data_direction)direction);
}

static inline int pci_map_sg(struct pci_dev *hwdev, struct scatterlist *sg,
			     int nents, int direction)
{
	return dma_map_sg(vw_pci_dev(hwdev), sg, nents,
			  (enum dma_data_direction)direction);
}

static inline void pci_unmap_sg(struct pci_dev *hwdev, struct scatterlist *sg,
				int nents, int direction)
{
	dma_unmap_sg(vw_pci_dev(hwdev), sg, nents,
		     (enum dma_data_direction)direction);
}

static inline int pci_dma_mapping_error(struct pci_dev *hwdev,
					dma_addr_t dma_addr)
{
	return dma_mapping_error(vw_pci_dev(hwdev), dma_addr);
}
#endif /* !VW_NO_PCI_DMA_COMPAT && !PCI_DMA_TODEVICE */

#endif /* VENDORWRAP_DMA_COMPAT_H */
