"""Schema library used by the running Home Assistant version."""

try:
    import probatio as vol
except ImportError:  # Older Home Assistant versions
    import voluptuous as vol  # type: ignore[no-redef]

__all__ = ["vol"]
