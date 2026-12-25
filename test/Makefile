SIM ?= icarus
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../src
PROJECT_SOURCES = project.v obv_core.v obv_engine.v obv_host.v sram_bb.v
# IHP's behavioural model of the SRAM macro, for RTL and gate level
VERILOG_SOURCES += $(PWD)/sram_model/RM_IHPSG13_1P_1024x32_c2_bm_bist.v $(PWD)/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v
COMPILE_ARGS += -DFUNCTIONAL -DSIM
ifneq ($(GATES),yes)
SIM_BUILD = sim_build/rtl
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))
else
# DELAYS=x: x.v is the netlist with the delays of a corner in it (tools/delays.py)
NETLIST ?= $(if $(DELAYS),$(DELAYS).v,$(PWD)/gate_level_netlist.v)
SIM_BUILD = sim_build/gl$(notdir $(DELAYS))
ifdef DELAYS
COMPILE_ARGS += -DDELAYS
endif
COMPILE_ARGS += -DGL_TEST
VERILOG_SOURCES += $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_io/verilog/sg13cmos5l_io.v
VERILOG_SOURCES += $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/sg13cmos5l_stdcell.v
VERILOG_SOURCES += $(wildcard $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/sg13cmos5l_udp.v) $(NETLIST)
endif
COMPILE_ARGS += -I$(SRC_DIR)
VERILOG_SOURCES += $(PWD)/tb.v
TOPLEVEL = tb
COCOTB_TEST_MODULES = test
export PYTHONPATH := $(PWD)/..:$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim
