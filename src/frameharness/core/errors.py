"""Errors the core raises on purpose. Their messages never quote cell values."""


class ActionError(ValueError):
    """An action was called wrongly or cannot do what was asked."""


class Cancelled(Exception):
    """The user stopped the work; nothing was committed."""
