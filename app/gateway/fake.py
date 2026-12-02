"""A fake AP: saves each label picture as a PNG file so you can look at it."""
from pathlib import Path

from .base import APGateway, SendResult


class FakeGateway(APGateway):
    def __init__(self, output_dir: Path, fail_labels: set[str] | None = None):
        self.output_dir = Path(output_dir)
        self.fail_labels = fail_labels or set()  # for tests: these labels always fail
        self.sent: list[str] = []

    def send_image(self, *, store_code, ap_id, label_id, model, png) -> SendResult:
        if label_id in self.fail_labels:
            return SendResult(ok=False, error="fake failure (no answer from label)")
        folder = self.output_dir / "labels" / store_code
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{label_id}.png").write_bytes(png)
        self.sent.append(label_id)
        return SendResult(ok=True, battery=100)
