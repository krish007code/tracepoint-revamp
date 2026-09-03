class ExtractionError(RuntimeError):
    """The local model returned unusable output."""


class ModelUnavailableError(ExtractionError):
    """The configured local model endpoint cannot be reached."""


class ModelTimeoutError(ExtractionError):
    """The local model did not finish the current chunk in time."""


class UnsupportedFileError(ValueError):
    """The uploaded file cannot be read safely as local text."""
