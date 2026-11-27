// SPDX-License-Identifier: GPL-2.0
/*
 * vw_test.c - compile and live-load test for vendorwrap kernel headers.
 *
 * Exercises vendorwrap headers the way unmodified 3.x/4.x vendor drivers do:
 *   - legacy_api.h   : MODULE_SUPPORTED_DEVICE, strncpy, timespec/getnstimeofday,
 *                      del_timer_sync, get_fs/set_fs, 2-arg class_create, PDE_DATA
 *   - dma_compat.h   : vw_dma_ok, dma_map_single vmalloc path, pci_*_consistent
 *   - sdio_compat.h  : stack buffers in sdio_memcpy_* and mmc_signal_sdio_irq
 *   - usb_compat.h   : stack buffers in usb_control_msg / usb_bulk_msg
 *   - net_compat.h   : 4-arg netif_napi_add, random_ether_addr
 *   - proc_compat.h  : proc_create with legacy struct file_operations
 *   - android_bsp.h  : #include <linux/wakelock.h> and <linux/earlysuspend.h>
 *   - mac80211_compat.h (when CONFIG_MAC80211 is enabled)
 *
 * Loading vw_test.ko registers a non-matching SDIO driver, exercises timers,
 * timespec and wakelocks, and exposes /proc/vw_test ("vendorwrap ok\n").
 */
#define VENDORWRAP_DEFINE_PROC_COMPAT

#include <linux/module.h>
#include <linux/uaccess.h>
#include <linux/wakelock.h>
#include <linux/earlysuspend.h>

#include <vendorwrap/legacy_api.h>
#include <vendorwrap/dma_compat.h>
#include <vendorwrap/mm_compat.h>
#include <vendorwrap/sdio_compat.h>
#include <vendorwrap/usb_compat.h>
#include <vendorwrap/net_compat.h>
#include <vendorwrap/proc_compat.h>
#if IS_ENABLED(CONFIG_MAC80211)
#include <vendorwrap/mac80211_compat.h>
#endif

MODULE_SUPPORTED_DEVICE("vw_test");

static struct wake_lock vw_wl;
static struct early_suspend vw_es;
static struct timer_list vw_timer;
static struct proc_dir_entry *vw_pde;

static void vw_timer_cb(struct timer_list *t)
{
	(void)t;
}

/* ---- SDIO stack-buffer & IRQ-kick paths (compile-checked) ---------- */
static int __maybe_unused vw_test_sdio(struct sdio_func *func, u32 addr, u32 *val)
{
	u8 data[4] = { 1, 2, 3, 4 };	/* on stack, as in legacy vendor code */
	int ret;

	sdio_claim_host(func);
	ret = sdio_memcpy_toio(func, addr, data, sizeof(data));
	if (!ret)
		ret = sdio_memcpy_fromio(func, data, addr, sizeof(data));
	sdio_release_host(func);
	if (!ret)
		*val = data[0] | (data[1] << 8) | (data[2] << 16) | (data[3] << 24);
	mmc_signal_sdio_irq(func->card->host);
	return ret;
}

/* ---- USB stack-buffer bounce paths (compile-checked) --------------- */
static int __maybe_unused vw_test_usb(struct usb_device *udev)
{
	u8 reg[4] = { 0 };
	int act = 0;
	int ret;

	ret = usb_control_msg(udev, usb_rcvctrlpipe(udev, 0),
			      0x01, USB_DIR_IN | USB_TYPE_VENDOR,
			      0, 0, reg, sizeof(reg), 100);
	if (ret < 0)
		return ret;
	return usb_bulk_msg(udev, usb_rcvbulkpipe(udev, 1),
			    reg, sizeof(reg), &act, 100);
}

/* ---- Netdev 4-arg NAPI & ether helpers (compile-checked) ----------- */
static int __maybe_unused vw_dummy_poll(struct napi_struct *napi, int budget)
{
	(void)napi;
	(void)budget;
	return 0;
}

static void __maybe_unused vw_test_net(struct net_device *dev,
				       struct napi_struct *napi)
{
	u8 mac[ETH_ALEN];

	netif_napi_add(dev, napi, vw_dummy_poll, 64);
	random_ether_addr(mac);
}

#if IS_ENABLED(CONFIG_MAC80211)
static int __maybe_unused vw_test_mac80211(struct ieee80211_sta *sta)
{
	enum ieee80211_band b = IEEE80211_BAND_2GHZ;

	return (int)vw_sta_supp_rates(sta, b) + IEEE80211_MAX_AMPDU_BUF;
}
#endif

/* ---- Legacy file_operations bridged to proc_ops -------------------- */
struct vw_shrink_holder {
	unsigned long items;
	struct shrinker shrink;
};

static unsigned long vw_shrink_count(struct shrinker *s, struct shrink_control *sc)
{
	struct vw_shrink_holder *h = container_of(s, struct vw_shrink_holder, shrink);

	(void)sc;
	return h->items;
}

static unsigned long vw_shrink_scan(struct shrinker *s, struct shrink_control *sc)
{
	(void)s;
	(void)sc;
	return SHRINK_STOP;
}

static struct vw_shrink_holder vw_sh = {
	.items = 0,
	.shrink = {
		.count_objects = vw_shrink_count,
		.scan_objects  = vw_shrink_scan,
		.seeks         = DEFAULT_SEEKS,
	},
};

static int __maybe_unused vw_test_mm(struct vm_area_struct *vma,
				     struct platform_device *pdev)
{
	struct file *shm = shmem_file_setup("vw_shm", PAGE_SIZE, VM_NORESERVE);

	if (!IS_ERR(shm))
		fput(shm);
	(void)platform_get_resource_byname(pdev, IORESOURCE_IRQ, "gp");
	zap_vma_ptes(vma, vma->vm_start, PAGE_SIZE);
	return vm_insert_pfn(vma, vma->vm_start, 0);
}

static ssize_t vw_proc_read(struct file *file, char __user *ubuf,
			    size_t count, loff_t *ppos)
{
	static const char msg[] = "vendorwrap ok\n";

	if (!access_ok(VERIFY_WRITE, ubuf, count))
		return -EFAULT;
	(void)PDE_DATA(file_inode(file));
	return simple_read_from_buffer(ubuf, count, ppos, msg, sizeof(msg) - 1);
}

static const struct file_operations vw_legacy_fops = {
	.owner = THIS_MODULE,
	.read  = vw_proc_read,
};

static int vw_test_probe(struct sdio_func *func, const struct sdio_device_id *id)
{
	u32 v = 0;

	(void)id;
	return vw_test_sdio(func, 0, &v);
}

static void vw_test_remove(struct sdio_func *func)
{
	(void)func;
}

static const struct sdio_device_id vw_test_ids[] = {
	{ SDIO_DEVICE(0xffff, 0xfffe) },	/* matches no real card */
	{ }
};
MODULE_DEVICE_TABLE(sdio, vw_test_ids);

static struct sdio_driver vw_test_driver = {
	.name		= "vw_test",
	.id_table	= vw_test_ids,
	.probe		= vw_test_probe,
	.remove		= vw_test_remove,
};

static int __init vw_test_init(void)
{
	mm_segment_t oldfs;
	struct timespec ts;
	char buf[16];
	int ret;

	oldfs = get_fs();
	set_fs(KERNEL_DS);
	set_fs(oldfs);

	strncpy(buf, "vendorwrap", sizeof(buf));
	if (buf[15] != '\0')
		return -EINVAL;

	getnstimeofday(&ts);
	if (timespec_to_ns(&ts) <= 0)
		return -EINVAL;

	timer_setup(&vw_timer, vw_timer_cb, 0);
	del_timer_sync(&vw_timer);

	wake_lock_init(&vw_wl, WAKE_LOCK_SUSPEND, "vw_test");
	wake_lock(&vw_wl);
	if (!wake_lock_active(&vw_wl)) {
		wake_lock_destroy(&vw_wl);
		return -EINVAL;
	}
	wake_unlock(&vw_wl);
	register_early_suspend(&vw_es);

	vw_pde = proc_create("vw_test", 0444, NULL, &vw_legacy_fops);
	if (!vw_pde) {
		unregister_early_suspend(&vw_es);
		wake_lock_destroy(&vw_wl);
		return -ENOMEM;
	}

	ret = register_shrinker(&vw_sh.shrink);
	if (ret) {
		remove_proc_entry("vw_test", NULL);
		unregister_early_suspend(&vw_es);
		wake_lock_destroy(&vw_wl);
		return ret;
	}

	ret = sdio_register_driver(&vw_test_driver);
	if (ret) {
		unregister_shrinker(&vw_sh.shrink);
		remove_proc_entry("vw_test", NULL);
		unregister_early_suspend(&vw_es);
		wake_lock_destroy(&vw_wl);
		return ret;
	}
	return 0;
}

static void __exit vw_test_exit(void)
{
	sdio_unregister_driver(&vw_test_driver);
	unregister_shrinker(&vw_sh.shrink);
	remove_proc_entry("vw_test", NULL);
	unregister_early_suspend(&vw_es);
	wake_lock_destroy(&vw_wl);
}

module_init(vw_test_init);
module_exit(vw_test_exit);

MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("vendorwrap compatibility headers test module");
