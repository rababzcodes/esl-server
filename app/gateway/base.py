"""The one place that talks to APs.

To support your real AP, make a new class like FakeGateway that implements
send_image() using your AP's API, SDK or protocol. Nothing else in the server
needs to change.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class SendResult:
    ok: bool
    battery: int | None = None  # percent, if the AP reports it
    error: str = ""


class APGateway(ABC):
    # True for APs that come and collect their pictures (see collecting.py).
    collects = False

    @abstractmethod
    def send_image(self, *, store_code: str, ap_id: str | None, label_id: str, model: str, png: bytes) -> SendResult:
        """Send one picture to one label and return the result."""

    def ap_online(self, ap_id: str) -> bool:  # noqa: ARG002
        return True
