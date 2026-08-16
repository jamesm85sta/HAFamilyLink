"""Client-level exceptions for the Google Family Link API client."""

from __future__ import annotations


class FamilyLinkException(Exception):
    """Base exception for Family Link client operations."""


class NoSupervisedChildrenError(FamilyLinkException):
    """Exception raised when no supervised children found attached to the account."""


class NetworkError(FamilyLinkException):
    """Exception raised when network operations fail."""


class CapabilityUnsupportedError(FamilyLinkException):
    """Raised when an action is attempted on unsupported devices."""

    def __init__(self, device_ids: list[str], capabilities: list[str]):
        self.device_ids = device_ids
        self.capabilities = capabilities
        super().__init__(
            f"Devices {device_ids} do not support required capabilities: {capabilities}"
        )


class NoCapableDevicesError(FamilyLinkException):
    """Raised when an account-level action has no compatible devices."""

    def __init__(self, account_ids: list[str], capabilities: list[str]):
        self.account_ids = account_ids
        self.capabilities = capabilities
        super().__init__(
            f"Accounts {account_ids} have no registered devices supporting: {capabilities}"
        )
