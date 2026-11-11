"""Constants for the BLLED Plus integration."""

DOMAIN = "blled_plus"
MANUFACTURER = "BLLED Plus"

# ha-bambulab's printer devices use (bambu_lab, <printer serial>) as their identifier; when that
# integration is set up, the controller is linked to its printer.
BAMBU_DOMAIN = "bambu_lab"

# The strip's modes on the controller (POST /api/quick mode=...) and their names in Home Assistant
MODES = {
    "auto": "Follow printer",
    "white": "Work light",
    "rainbow": "Rainbow",
}
# What /api/status reports as "mode" -> the /api/quick mode that keeps it
STATUS_TO_MODE = {"auto": "auto", "idle-off": "auto", "maintenance": "white", "rgbcycle": "rainbow"}

STATUS_POLL_SECONDS = 30  # backup to the live connection, also notices the controller going away
UPDATE_CHECK_MINUTES = 60
