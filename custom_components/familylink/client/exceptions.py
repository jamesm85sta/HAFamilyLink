"""Client-level exceptions for the Google Family Link API client."""

from __future__ import annotations


class FamilyLinkClientException(Exception):
    """Base exception for Family Link client operations."""


class NoSupervisedChildrenError(FamilyLinkClientException):
    """Exception raised when no supervised children found attached to the account."""


class NetworkError(FamilyLinkClientException):
    """Exception raised when network operations fail."""
