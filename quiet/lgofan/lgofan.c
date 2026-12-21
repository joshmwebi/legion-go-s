// SPDX-License-Identifier: GPL-2.0
/*
 * lgofan - hold APU power limits on the Lenovo Legion Go S through AMD ALIB
 * function 0x0C, the same call the firmware's SAPL method makes. Lets the
 * gamezone profile (and so the EC fan table) be chosen independently of the
 * power limit. See docs/longshot-quiet-spec.md.
 *
 * Interface (binds the Fan Method WMI GUID only as an anchor device):
 *   hold   (0200, write) "spl sppt fppt" in watts holds those limits;
 *                         "0" releases to the EC custom TDP, "q" to the
 *                         firmware Quiet limits. Holds renew the dead-man timer.
 *   status (0444, read)   current state and last release reason.
 *
 * Safety:
 *   - Bounds: SPL/SPPT 8..22 W (25 with allow_test_max=1), FPPT SPL..27 W.
 *   - Dead-man: a hold not renewed for 30 s is released.
 *   - Released on suspend/hibernate and module unload.
 *   - A requested release ("0") re-applies the EC's custom TDP registers.
 *     Dead-man, suspend and unload releases apply a conservative 10/10/20 W
 *     (the firmware's Quiet values), because the fan may be on the fixed
 *     Quiet table. The EC replaces them the next time it sets limits itself.
 */
#include <linux/module.h>
#include <linux/wmi.h>
#include <linux/acpi.h>
#include <linux/mutex.h>
#include <linux/workqueue.h>
#include <linux/suspend.h>
#include <linux/unaligned.h>

#define LGOFAN_ANCHOR_GUID "92549549-4BDE-4F06-AC04-CE8BF898DBAA"
#define EC_PATH "\\_SB.PCI0.LPC0.EC0."
#define DEADMAN_MS 30000

static bool allow_test_max;
module_param(allow_test_max, bool, 0644);
MODULE_PARM_DESC(allow_test_max, "Allow SPL/SPPT up to 25 W (watchdog testing only)");

static DEFINE_MUTEX(lock);
static bool holding;
static unsigned int h_spl, h_sppt, h_fppt;
static char last_release[48] = "none";
static struct delayed_work deadman;

static int alib_set(unsigned int spl_mw, unsigned int sppt_mw, unsigned int fppt_mw)
{
	u8 d[0x11] = { 0 };
	union acpi_object args[2];
	struct acpi_object_list al = { 2, args };

	put_unaligned_le16(0x11, &d[0]);
	d[0x02] = 0x05; put_unaligned_le32(spl_mw, &d[0x03]);
	d[0x07] = 0x07; put_unaligned_le32(sppt_mw, &d[0x08]);
	d[0x0c] = 0x06; put_unaligned_le32(fppt_mw, &d[0x0d]);
	args[0].type = ACPI_TYPE_INTEGER; args[0].integer.value = 0x0c;
	args[1].type = ACPI_TYPE_BUFFER; args[1].buffer.length = sizeof(d);
	args[1].buffer.pointer = d;
	return ACPI_FAILURE(acpi_evaluate_object(NULL, "\\_SB.ALIB", &al, NULL)) ? -EIO : 0;
}

static unsigned long long lg_ec_field(const char *field, unsigned long long dflt)
{
	unsigned long long v;
	char path[40];

	snprintf(path, sizeof(path), EC_PATH "%s", field);
	return ACPI_SUCCESS(acpi_evaluate_integer(NULL, path, NULL, &v)) ? v : dflt;
}

/*
 * caller holds lock. @safe: the daemon is gone (dead-man, suspend, unload), so
 * the fan may still be on the fixed Quiet table: always fall back to the
 * firmware's conservative Quiet limits. THMM can't tell us the gamezone
 * profile (it reads 0xFF in Quiet too), so only a requested release, done
 * by a live daemon that restores the profile itself, uses the EC's custom TDP.
 */
static void release_locked(const char *why, bool safe)
{
	unsigned long long thmm, spl, sppt, fppt;

	if (!holding)
		return;
	holding = false;
	thmm = lg_ec_field("THMM", 1);
	if (!safe && thmm == 0xff) {
		spl = lg_ec_field("CTDP", 10);
		sppt = lg_ec_field("CSTP", 10);
		fppt = lg_ec_field("CFTP", 20);
		if (!spl || spl > 33) spl = 10;
		if (!sppt || sppt > 33) sppt = 10;
		if (!fppt || fppt > 35) fppt = 20;
	} else {
		spl = 10; sppt = 10; fppt = 20;
	}
	alib_set(spl * 1000, sppt * 1000, fppt * 1000);
	strscpy(last_release, why, sizeof(last_release));
	pr_info("lgofan: released (%s), applied EC limits %llu/%llu/%llu W (thmm 0x%llx)\n",
		why, spl, sppt, fppt, thmm);
}

static void deadman_fn(struct work_struct *w)
{
	mutex_lock(&lock);
	release_locked("deadman", true);
	mutex_unlock(&lock);
}

static ssize_t hold_store(struct device *dev, struct device_attribute *attr,
			  const char *buf, size_t count)
{
	unsigned int spl, sppt, fppt, max = allow_test_max ? 25 : 22;
	int n, ret;

	if (sysfs_streq(buf, "q")) {	/* release to the firmware Quiet limits */
		cancel_delayed_work_sync(&deadman);
		mutex_lock(&lock);
		holding = true;	/* apply the Quiet limits even if nothing was held */
		release_locked("quiet", true);
		mutex_unlock(&lock);
		return count;
	}
	n = sscanf(buf, "%u %u %u", &spl, &sppt, &fppt);
	if (n == 1 && spl == 0) {
		cancel_delayed_work_sync(&deadman);
		mutex_lock(&lock);
		release_locked("requested", false);
		mutex_unlock(&lock);
		return count;
	}
	if (n != 3)
		return -EINVAL;
	if (spl < 8 || spl > max || sppt < 8 || sppt > max || fppt < spl || fppt > 27)
		return -ERANGE;

	mutex_lock(&lock);
	ret = alib_set(spl * 1000, sppt * 1000, fppt * 1000);
	if (!ret) {
		if (!holding || spl != h_spl || sppt != h_sppt || fppt != h_fppt)
			pr_info("lgofan: holding %u/%u/%u W\n", spl, sppt, fppt);
		holding = true;
		h_spl = spl; h_sppt = sppt; h_fppt = fppt;
		mod_delayed_work(system_dfl_wq, &deadman, msecs_to_jiffies(DEADMAN_MS));
	}
	mutex_unlock(&lock);
	return ret ? ret : count;
}
static DEVICE_ATTR(hold, 0200, NULL, hold_store);

static ssize_t status_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	ssize_t n;

	mutex_lock(&lock);
	if (holding)
		n = sysfs_emit(buf, "holding %u %u %u last_release=%s\n", h_spl, h_sppt, h_fppt,
			       last_release);
	else
		n = sysfs_emit(buf, "idle last_release=%s\n", last_release);
	mutex_unlock(&lock);
	return n;
}
static DEVICE_ATTR_RO(status);

static struct attribute *lgofan_attrs[] = { &dev_attr_hold.attr, &dev_attr_status.attr, NULL };
ATTRIBUTE_GROUPS(lgofan);

static int lgofan_pm(struct notifier_block *nb, unsigned long action, void *data)
{
	if (action == PM_SUSPEND_PREPARE || action == PM_HIBERNATION_PREPARE) {
		cancel_delayed_work_sync(&deadman);
		mutex_lock(&lock);
		release_locked("suspend", true);
		mutex_unlock(&lock);
	}
	return NOTIFY_OK;
}
static struct notifier_block lgofan_pm_nb = { .notifier_call = lgofan_pm };

static int lgofan_probe(struct wmi_device *wdev, const void *ctx)
{
	dev_info(&wdev->dev, "power hold interface ready\n");
	return 0;
}

static void lgofan_remove(struct wmi_device *wdev)
{
	cancel_delayed_work_sync(&deadman);
	mutex_lock(&lock);
	release_locked("unload", true);
	mutex_unlock(&lock);
}

static const struct wmi_device_id lgofan_id_table[] = {
	{ LGOFAN_ANCHOR_GUID, NULL },
	{ }
};
MODULE_DEVICE_TABLE(wmi, lgofan_id_table);

static struct wmi_driver lgofan_driver = {
	.driver = { .name = "lgofan", .dev_groups = lgofan_groups },
	.id_table = lgofan_id_table,
	.probe = lgofan_probe,
	.remove = lgofan_remove,
};

static int __init lgofan_init(void)
{
	int ret;

	INIT_DELAYED_WORK(&deadman, deadman_fn);
	ret = register_pm_notifier(&lgofan_pm_nb);
	if (ret)
		return ret;
	ret = wmi_driver_register(&lgofan_driver);
	if (ret)
		unregister_pm_notifier(&lgofan_pm_nb);
	return ret;
}

static void __exit lgofan_exit(void)
{
	wmi_driver_unregister(&lgofan_driver);
	unregister_pm_notifier(&lgofan_pm_nb);
	cancel_delayed_work_sync(&deadman);
}
module_init(lgofan_init);
module_exit(lgofan_exit);

MODULE_DESCRIPTION("Legion Go S APU power hold via ALIB, with dead-man release");
MODULE_LICENSE("GPL");
