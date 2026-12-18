
"""Destination adapters."""
from .base import (
    BaseDestination,
    DeliveryResult,
    DestinationError,
    destination_descriptions,
    get_destination,
    list_destinations,
    register_destination,
)

__all__ = [
    "BaseDestination", "DeliveryResult", "DestinationError", "destination_descriptions",
    "get_destination", "list_destinations", "register_destination",
]
