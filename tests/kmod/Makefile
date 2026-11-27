KDIR ?= /lib/modules/$(shell uname -r)/build
BUILD := $(CURDIR)/build

all: modules

modules:
	rm -rf $(BUILD)
	mkdir -p $(BUILD)
	cp vw_test.c Kbuild $(BUILD)/
	$(MAKE) -C $(KDIR) M=$(BUILD) modules

clean:
	rm -rf $(BUILD)

.PHONY: all modules clean
