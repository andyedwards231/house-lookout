"""Names shared by the house pages."""

DOMAIN = "house_lookout"

SECTIONS = ("status", "household", "rooms", "forecast", "energy", "water", "cars")
# Follow Home Assistant, dark after sunset, always light, always dark.
THEMES = ("home_assistant", "auto", "light", "dark")

# Which kinds of entity each fixed reading may use.
SLOTS: dict[str, tuple[str, ...]] = {
    "weather": ("weather",),
    "mode": ("input_select", "select", "sensor"),
    "rate": ("sensor",),
    "demand": ("sensor",),
    "climate": ("climate",),
    "heating_status": ("sensor",),
    "parcel": ("sensor",),
    "parcel_alert": ("binary_sensor", "input_boolean"),
    "parcel_tap": ("input_boolean",),
    "bin": ("sensor",),
    "bin_when": ("sensor",),
    "bin_alert": ("binary_sensor", "input_boolean"),
    "forecast": ("sensor",),
    "rates_today": ("event", "sensor"),
    "rates_tomorrow": ("event", "sensor"),
    "cost_electricity": ("sensor",),
    "cost_gas": ("sensor",),
    "use_electricity": ("sensor",),
    "use_gas": ("sensor",),
    "water_meter": ("sensor",),
    "water_flow": ("sensor",),
    "water_problem": ("binary_sensor",),
    "water_time": ("sensor",),
    "water_camera": ("camera", "image"),
}

# A tile for each person, or hands on a clock of places. The first is the default.
HOUSEHOLD = ("tiles", "clock")

# Above these, in watts, the electricity being used is shown in yellow and then in red.
LIMITS = {"high": 800, "very_high": 1200}

# How each kind of control can be shown. The first is the default.
CONTROL_STYLES: dict[str, tuple[str, ...]] = {
    "light": ("toggle", "slider"),
    "fan": ("slider", "toggle"),
    "switch": ("toggle",),
    "input_boolean": ("toggle",),
    "climate": ("target", "toggle"),
    "number": ("target",),
    "input_number": ("target",),
}
AUTO_DOMAINS = ("light", "fan")
SUGGESTED_DOMAINS = (*AUTO_DOMAINS, "switch")

# Every alert there can be, for the event entity. Its words are in strings.json.
ALERTS = (
    "lingering",
    "still_there",
    "car_opened",
    "car_unlocked",
    "entry",
    "door_no_code",
    "keeps_opening",
    "stands_open",
    "left_open",
    "went_out",
    "one_sign",
    "more_inside",
    "pet_or_person",
    "warning",
    "break_in",
    "restarted_during",
    "lost_track",
    "code_lost",
    "still_on",
    "fault",
    "low_battery",
    "everyone_out",
    "welcome_home",
    "practice_over",
)
