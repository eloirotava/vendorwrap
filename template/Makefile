# vendorwrap: build an unmodified vendor driver against a current kernel.
# vendor/ is never edited. The build copies it to build/, adds compat/ and
# the shared vendorwrap headers, applies patches/*.patch in order and runs
# Kbuild there.
#
#   make KDIR=/path/to/kernel/build [ARCH=arm CROSS_COMPILE=arm-linux-gnueabihf-]
#
KDIR ?= /lib/modules/$(shell uname -r)/build
BUILD ?= $(CURDIR)/build
VENDORWRAP ?= $(CURDIR)/vendorwrap

all: modules

$(BUILD)/.stamp: $(wildcard vendor/*/* vendor/* compat/* patches/* $(VENDORWRAP)/include/vendorwrap/*.h) Kbuild
	rm -rf $(BUILD)
	cp -a vendor $(BUILD)
	cp -a compat $(BUILD)/compat
	mkdir -p $(BUILD)/compat/include
	cp -a $(VENDORWRAP)/include/vendorwrap $(BUILD)/compat/include/
	cp Kbuild $(BUILD)/Kbuild
	rm -f $(BUILD)/Makefile
	set -e; for p in $$(ls patches/*.patch 2>/dev/null | sort); do \
		echo "patch $$p"; patch -s -p1 -d $(BUILD) < $$p; done
	touch $@

modules: $(BUILD)/.stamp
	$(MAKE) -C $(KDIR) M=$(BUILD) modules

clean:
	rm -rf $(BUILD)

.PHONY: all modules clean
