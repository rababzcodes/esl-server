"""APs that connect to this server and collect their work (the emulator, and many real APs).

The server does not push pictures. It marks jobs as "sent" (ready for the AP).
The AP calls GET /ap/v1/poll to collect them and POST /ap/v1/result to confirm.
Those two endpoints are in app/ap_api.py.
"""
from .base import APGateway, SendResult


class CollectingGateway(APGateway):
    collects = True

    def send_image(self, *, store_code, ap_id, label_id, model, png) -> SendResult:  # pragma: no cover
        raise NotImplementedError("APs collect their pictures through /ap/v1/poll")
