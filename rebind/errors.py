"""Errors shown to the user in the UI language."""
from __future__ import annotations


class MessageError(RuntimeError):
    """`message` is the Korean source string the UI translates (its i18n key); `vars` fill its
    {placeholders}. str(e) is the filled-in Korean text, for logs."""

    def __init__(self, message: str, **vars):
        super().__init__(message.format(**vars))
        self.message, self.vars = message, vars
