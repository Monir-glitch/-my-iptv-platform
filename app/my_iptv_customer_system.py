"""Compatibility import: customer and admin features live in app.main."""
from .main import app

__all__ = ["app"]
