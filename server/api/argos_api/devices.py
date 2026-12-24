"""Which Pi and which phone label belong to each rider.

The only place in the API that knows the pairing. The database function
`app.session_at` (postgres/sql/schema.sql) knows the same Pi-to-phone pairs.
"""

# Rider (app.users.user_id) -> the Raspberry Pi assigned to that rider.
PI_BY_RIDER = {1: 'pi0805', 2: 'pi2305'}

# Pi -> the `device` label stored with GPS uploaded by that rider's iPhone.
# It names the pairing, not the phone hardware. Keep retired Pi assignments so
# historical rides and delayed phone uploads still resolve their original pair.
PHONE_DEVICE_BY_PI = {'pi0805': 'iphone08', 'pi2304': 'iphone23', 'pi2305': 'iphone23'}


def has_assigned_pi(rider):
    """An unregistered rider and a NULL assignment must never count as a match."""
    return (rider is not None and rider['user_id'] in PI_BY_RIDER
            and rider['userpi'] == PI_BY_RIDER[rider['user_id']])
