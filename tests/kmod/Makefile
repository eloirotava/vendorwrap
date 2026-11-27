KDIR ?= /lib/modules/$(shell uname -r)/build
BUILD := $(CURDIR)/build

all: modules

modules:
	rm -rf $(BUILD)
	mkdir -p $(BUILD)
	cp vw_test.c Kbuild $(BUILD)/
	$(MAKE) -C $(KDIR) M=$(BUILD) modules
	cp -f $(BUILD)/vw_test.ko $(CURDIR)/vw_test.ko

clean:
	rm -rf $(BUILD) vw_test.ko

.PHONY: all modules clean
