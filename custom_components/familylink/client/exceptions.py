"""Client-level exceptions for the Google Family Link API client."""

from __future__ import annotations


class FamilyLinkClientException(Exception):
    """Base exception for Family Link client operations."""


class AuthenticationError(FamilyLinkClientException):
    """Exception raised when authentication fails."""

class NoSupervisedChildrenError(FamilyLinkClientException):

class SessionExpiredError(FamilyLinkClientException):
    """Exception raised when session has expired."""


class NetworkError(FamilyLinkClientException):
    """Exception raised when network operations fail."""