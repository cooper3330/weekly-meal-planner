"""Errors of saving feedback (ADR 0038)."""


class FeedbackInputError(ValueError):
    """The submitted rating or note is refused. Nothing was saved."""


class InvalidRatingError(FeedbackInputError):
    """The rating is not ``like``, ``dislike`` or ``none``."""


class NoteTooLongError(FeedbackInputError):
    """The note is longer than the limit once trimmed and normalized."""


class TagNotFoundError(LookupError):
    """No key point of this user has that id."""
