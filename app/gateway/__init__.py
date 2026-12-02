from .. import config
from .base import APGateway, SendResult
from .collecting import CollectingGateway
from .fake import FakeGateway

_gateway: APGateway | None = None


def get_gateway() -> APGateway:
    """Pick the AP gateway from config. Add your real AP here later."""
    global _gateway
    if _gateway is None:
        if config.GATEWAY == "fake":
            _gateway = FakeGateway(config.OUTPUT_DIR)
        elif config.GATEWAY == "emulator":
            _gateway = CollectingGateway()
        else:
            raise ValueError(f"Unknown GATEWAY '{config.GATEWAY}'")
    return _gateway


def set_gateway(g: APGateway) -> None:
    """Used by tests to plug in another gateway."""
    global _gateway
    _gateway = g


__all__ = ["APGateway", "SendResult", "FakeGateway", "CollectingGateway", "get_gateway", "set_gateway"]
