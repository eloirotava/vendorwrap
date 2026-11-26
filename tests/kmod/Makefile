KDIR ?= /lib/modules/$(shell uname -r)/build
INC  := $(abspath $(CURDIR)/../../include)

obj-m := vw_test.o
ccflags-y := -Wall -Werror -I$(INC) -I$(INC)/vendorwrap/android

all:
	$(MAKE) -C $(KDIR) M=$(CURDIR) modules

clean:
	$(MAKE) -C $(KDIR) M=$(CURDIR) clean

.PHONY: all clean
