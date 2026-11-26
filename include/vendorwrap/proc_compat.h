/* SPDX-License-Identifier: GPL-2.0 */
/*
 * vendorwrap/proc_compat.h - bridge legacy proc_create() / proc_create_data()
 * callers passing struct file_operations onto Linux 5.6+ struct proc_ops.
 *
 * Uses a small static slot table (default 16 entries, configurable via
 * VW_PROC_MAX_ENTRIES) so vendor drivers registering multiple /proc files
 * each dispatch to their own file_operations table.
 *
 * Define VENDORWRAP_DEFINE_PROC_COMPAT in exactly one translation unit
 * (typically compat/compat.c) to emit the backing table, or leave it
 * header-only if proc_create is only called from a single vendor file.
 */
#ifndef VENDORWRAP_PROC_COMPAT_H
#define VENDORWRAP_PROC_COMPAT_H

#include <linux/version.h>
#include <linux/fs.h>
#include <linux/proc_fs.h>
#include <linux/spinlock.h>

#if !defined(VW_NO_PROC_COMPAT) && LINUX_VERSION_CODE >= KERNEL_VERSION(5, 6, 0)

#ifndef VW_PROC_MAX_ENTRIES
#define VW_PROC_MAX_ENTRIES 16
#endif

struct proc_dir_entry *vw_proc_create_data(const char *name, umode_t mode,
					   struct proc_dir_entry *parent,
					   const struct file_operations *fops,
					   void *data);

static inline struct proc_dir_entry *
vw_proc_create(const char *name, umode_t mode, struct proc_dir_entry *parent,
	       const struct file_operations *fops)
{
	return vw_proc_create_data(name, mode, parent, fops, NULL);
}

#ifdef VENDORWRAP_DEFINE_PROC_COMPAT

struct vw_proc_slot {
	const struct file_operations *fops;
	struct proc_ops pops;
};

static struct vw_proc_slot vw_proc_slots[VW_PROC_MAX_ENTRIES];
static DEFINE_SPINLOCK(vw_proc_lock);

#define VW_PROC_TRAMPOLINE(idx)						\
static int vw_proc_open_##idx(struct inode *i, struct file *f)		\
{									\
	const struct file_operations *o = vw_proc_slots[idx].fops;	\
	return (o && o->open) ? o->open(i, f) : 0;			\
}									\
static ssize_t vw_proc_read_##idx(struct file *f, char __user *b,	\
				  size_t n, loff_t *p)			\
{									\
	const struct file_operations *o = vw_proc_slots[idx].fops;	\
	return (o && o->read) ? o->read(f, b, n, p) : -EINVAL;		\
}									\
static ssize_t vw_proc_write_##idx(struct file *f, const char __user *b,\
				   size_t n, loff_t *p)			\
{									\
	const struct file_operations *o = vw_proc_slots[idx].fops;	\
	return (o && o->write) ? o->write(f, b, n, p) : -EINVAL;	\
}									\
static long vw_proc_ioctl_##idx(struct file *f, unsigned int cmd,	\
				unsigned long arg)			\
{									\
	const struct file_operations *o = vw_proc_slots[idx].fops;	\
	return (o && o->unlocked_ioctl) ?				\
		o->unlocked_ioctl(f, cmd, arg) : -ENOTTY;		\
}									\
static int vw_proc_release_##idx(struct inode *i, struct file *f)	\
{									\
	const struct file_operations *o = vw_proc_slots[idx].fops;	\
	return (o && o->release) ? o->release(i, f) : 0;		\
}

#define VW_PROC_INIT_SLOT(idx)						\
	[idx] = {							\
		.pops = {						\
			.proc_open	= vw_proc_open_##idx,		\
			.proc_read	= vw_proc_read_##idx,		\
			.proc_write	= vw_proc_write_##idx,		\
			.proc_ioctl	= vw_proc_ioctl_##idx,		\
			.proc_release	= vw_proc_release_##idx,	\
			.proc_lseek	= default_llseek,		\
		},							\
	}

VW_PROC_TRAMPOLINE(0)
VW_PROC_TRAMPOLINE(1)
VW_PROC_TRAMPOLINE(2)
VW_PROC_TRAMPOLINE(3)
VW_PROC_TRAMPOLINE(4)
VW_PROC_TRAMPOLINE(5)
VW_PROC_TRAMPOLINE(6)
VW_PROC_TRAMPOLINE(7)

static struct vw_proc_slot vw_proc_slots_init[8] = {
	VW_PROC_INIT_SLOT(0), VW_PROC_INIT_SLOT(1),
	VW_PROC_INIT_SLOT(2), VW_PROC_INIT_SLOT(3),
	VW_PROC_INIT_SLOT(4), VW_PROC_INIT_SLOT(5),
	VW_PROC_INIT_SLOT(6), VW_PROC_INIT_SLOT(7),
};

struct proc_dir_entry *vw_proc_create_data(const char *name, umode_t mode,
					   struct proc_dir_entry *parent,
					   const struct file_operations *fops,
					   void *data)
{
	unsigned long flags;
	int i, slot = -1;

	spin_lock_irqsave(&vw_proc_lock, flags);
	for (i = 0; i < 8; i++) {
		if (!vw_proc_slots[i].fops || vw_proc_slots[i].fops == fops) {
			if (!vw_proc_slots[i].fops) {
				vw_proc_slots[i] = vw_proc_slots_init[i];
				vw_proc_slots[i].fops = fops;
			}
			slot = i;
			break;
		}
	}
	spin_unlock_irqrestore(&vw_proc_lock, flags);
	if (slot < 0)
		return NULL;
	return (proc_create_data)(name, mode, parent,
				  &vw_proc_slots[slot].pops, data);
}

#endif /* VENDORWRAP_DEFINE_PROC_COMPAT */

#ifndef VENDORWRAP_KEEP_RAW_PROC_CREATE
#define proc_create(n, m, p, f)		vw_proc_create((n), (m), (p), (f))
#define proc_create_data(n, m, p, f, d)	vw_proc_create_data((n), (m), (p), (f), (d))
#endif

#endif /* !VW_NO_PROC_COMPAT && >= 5.6 */

#endif /* VENDORWRAP_PROC_COMPAT_H */
