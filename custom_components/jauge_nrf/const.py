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

CONF_BUZZER_LOW_ENABLED = "buzzer_low_enabled"
CONF_BUZZER_LOW_THRESHOLD = "buzzer_low_threshold"
CONF_BUZZER_HIGH_ENABLED = "buzzer_high_enabled"
CONF_BUZZER_HIGH_THRESHOLD = "buzzer_high_threshold"

DEFAULT_NAME = "Jauge NRF"
DEFAULT_LDR_THRESHOLD = 30.0
DEFAULT_MIN_DELTA = 3.0
DEFAULT_TABLE = "0:180, 500:145, 1500:105, 3000:65, 6000:0"
DEFAULT_BATTERY_CAPACITY_MAH = 550.0
DEFAULT_SLEEP_CURRENT_UA = 80.0
DEFAULT_SERVO_CURRENT_MA = 200.0

DEFAULT_BUZZER_LOW_ENABLED = False
DEFAULT_BUZZER_LOW_THRESHOLD = 100.0
DEFAULT_BUZZER_HIGH_ENABLED = False
DEFAULT_BUZZER_HIGH_THRESHOLD = 5000.0

PLATFORMS = ["sensor", "binary_sensor", "switch", "button"]

STATIC_URL_BASE = "/jauge_nrf_static"
PANEL_URL_PATH = "jauges-nrf"
PANEL_COMPONENT_NAME = "jauge-nrf-panel"
