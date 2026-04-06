"""Errors raised while resolving panel references."""


class RefResolutionError(Exception):
    """A panel reference cannot be resolved to a usable asset."""


class MissingRefAsset(RefResolutionError):
    """A required ref image, variation, or inset asset is missing or stale."""


class CompositeError(RefResolutionError):
    """Composite panel metadata is invalid."""


class VariationError(RefResolutionError):
    """A variation key or target is invalid."""
