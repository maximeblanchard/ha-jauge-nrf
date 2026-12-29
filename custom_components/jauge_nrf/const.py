"""Constants for Jauge NRF integration."""

DOMAIN = "jauge_nrf"

CONF_NAME = "name"
CONF_SOURCE_ENTITY = "source_entity"
CONF_DEVICE_ID = "device_id"
CONF_LDR_THRESHOLD = "ldr_threshold"
CONF_MIN_DELTA = "min_delta"
CONF_TABLE = "table"
CONF_BATTERY_CAPACITY_MAH = "battery_capacity_mah"
CONF_SLEEP_CURRENT_UA = "sleep_current_ua"
CONF_SERVO_CURRENT_MA = "servo_current_ma"

DEFAULT_NAME = "Jauge NRF"
DEFAULT_LDR_THRESHOLD = 30.0
DEFAULT_MIN_DELTA = 3.0
DEFAULT_TABLE = "0:180, 500:145, 1500:105, 3000:65, 6000:0"
DEFAULT_BATTERY_CAPACITY_MAH = 550.0
DEFAULT_SLEEP_CURRENT_UA = 80.0
DEFAULT_SERVO_CURRENT_MA = 200.0

PLATFORMS = ["sensor", "binary_sensor", "switch", "button"]
