"""Guest accounts: a real Django user with an unusable password and a guest_ username.
Guests get server-side progress like everyone else and can upgrade to a normal account (same user, same progress)."""

GUEST_PREFIX = "guest_"
GUEST_SESSION_AGE = 60 * 60 * 24 * 7      # a guest session lasts 7 days
GUEST_LIMIT_PER_HOUR = 30                 # guest sessions one IP address may start per hour


def is_guest(user):
    return bool(user.is_authenticated and user.username.startswith(GUEST_PREFIX) and not user.has_usable_password())
