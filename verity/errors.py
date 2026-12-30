"""Domain errors. The web layer maps each one to its HTTP status."""


class VerityError(Exception):
    """A request the dashboard cannot carry out; the message is safe to show to the user."""

    status = 400


class NotFoundError(VerityError):
    status = 404


class UnavailableError(VerityError):
    """A dependency (the application under test, an integration) cannot be reached."""

    status = 503
