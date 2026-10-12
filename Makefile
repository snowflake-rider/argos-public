# Portable Argos build. Credentials and firmware outputs stay outside Dropbox.
CROSS_COMPILE ?= arm-none-eabi-
CONFIG_DIR ?= $(HOME)/.config/argos/stm32
BUILD_DIR ?= $(CONFIG_DIR)/build
TARGET := $(BUILD_DIR)/argos-stm32
REVERSE_API ?= 1
REVERSE_API_DIR ?= ../mac-server/reverse-geocoding
CC := $(CROSS_COMPILE)gcc
OBJCOPY := $(CROSS_COMPILE)objcopy
SIZE := $(CROSS_COMPILE)size

CPU := -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard
INCLUDES := -ICore/Inc -I$(CONFIG_DIR) -IDrivers/STM32F4xx_HAL_Driver/Inc \
            -IDrivers/STM32F4xx_HAL_Driver/Inc/Legacy \
            -IDrivers/CMSIS/Device/ST/STM32F4xx/Include -IDrivers/CMSIS/Include
CFLAGS := $(CPU) $(INCLUDES) -DUSE_HAL_DRIVER -DSTM32F411xE -std=gnu11 \
          -O0 -g3 -Wall -Wextra -ffunction-sections -fdata-sections -MMD -MP --specs=nano.specs
LDFLAGS := $(CPU) -TSTM32F411RETX_FLASH.ld --specs=nosys.specs --specs=nano.specs \
           -Wl,-Map=$(TARGET).map -Wl,--gc-sections -static -Wl,--start-group -lc -lm -Wl,--end-group
HAL_NAMES := stm32f4xx_hal stm32f4xx_hal_spi stm32f4xx_hal_adc stm32f4xx_hal_adc_ex \
             stm32f4xx_hal_cortex stm32f4xx_hal_dma stm32f4xx_hal_dma_ex \
             stm32f4xx_hal_exti stm32f4xx_hal_flash stm32f4xx_hal_flash_ex \
             stm32f4xx_hal_flash_ramfunc stm32f4xx_hal_gpio stm32f4xx_hal_pwr \
             stm32f4xx_hal_pwr_ex stm32f4xx_hal_rcc stm32f4xx_hal_rcc_ex stm32f4xx_hal_uart
SOURCES := $(wildcard Core/Src/*.c) $(addprefix Drivers/STM32F4xx_HAL_Driver/Src/,$(addsuffix .c,$(HAL_NAMES)))
OBJECTS := $(addprefix $(BUILD_DIR)/,$(SOURCES:.c=.o)) $(BUILD_DIR)/startup.o
ifeq ($(REVERSE_API),1)
CFLAGS += -DARGOS_REVERSE_API -I$(REVERSE_API_DIR)/firmware \
          -I$(REVERSE_API_DIR)/firmware/generated -I$(REVERSE_API_DIR)/firmware/nanopb
OBJECTS += $(BUILD_DIR)/reverse_http.o $(BUILD_DIR)/location.pb.o \
           $(BUILD_DIR)/pb_common.o $(BUILD_DIR)/pb_decode.o
$(BUILD_DIR)/reverse_http.o: $(REVERSE_API_DIR)/firmware/reverse_http.c
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -c $< -o $@
$(BUILD_DIR)/location.pb.o: $(REVERSE_API_DIR)/firmware/generated/location.pb.c
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -c $< -o $@
$(BUILD_DIR)/pb_%.o: $(REVERSE_API_DIR)/firmware/nanopb/pb_%.c
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -c $< -o $@
$(BUILD_DIR)/Core/Src/main.o $(BUILD_DIR)/Core/Src/esp.o: $(CONFIG_DIR)/argos_reverse_private.h
endif
.DEFAULT_GOAL := all

.PHONY: all
all: $(TARGET).bin

$(BUILD_DIR)/%.o: %.c $(CONFIG_DIR)/argos_private.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -c $< -o $@

$(BUILD_DIR)/startup.o: Core/Startup/startup_stm32f411retx.s
	@mkdir -p $(@D)
	$(CC) $(CPU) -g3 -c $< -o $@

$(TARGET).elf: $(OBJECTS) STM32F411RETX_FLASH.ld
	$(CC) $(OBJECTS) $(LDFLAGS) -o $@
	$(SIZE) $@

$(TARGET).bin: $(TARGET).elf
	$(OBJCOPY) -O binary $< $@

-include $(OBJECTS:.o=.d)
