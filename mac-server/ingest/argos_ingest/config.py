"""Names and limits that more than one ingest module uses."""

# Rider user IDs. Each rider has its own GPS stream, consumer and matcher loop.
RIDERS = (1, 2)

# Values of app.gps_points.device: each rider's Pi and the phone paired with it.
PI_DEVICES = ("pi0805", "pi2304")
PHONE_DEVICES = ("iphone08", "iphone23")

# Longest source session ID, in UTF-8 bytes. A Pi sends one per process start.
MAX_SESSION_ID_BYTES = 512
