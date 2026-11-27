# Battery bridge: only compiled when enabled (dongle build).
if(CONFIG_ZMK_BATTERY_BRIDGE)
  target_sources(app PRIVATE src/battery_bridge.c src/zbb_format.c)
endif()
