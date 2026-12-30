"""Element screenshot comparison, the pytest counterpart of ``toHaveScreenshot``."""
from __future__ import annotations

import io
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops
from playwright.sync_api import Locator

from tests.support import recorder
from tests.support.checks import failure

MAX_DIFF_PIXEL_RATIO = 0.01
PIXEL_TOLERANCE = 51
"""Per-channel difference (0-255) below which two pixels count as equal (anti-aliasing)."""


@dataclass(frozen=True)
class Comparison:
    ratio: float
    """Share of differing pixels; 1.0 when the sizes differ."""
    received: str
    diff: bytes | None = None

    @property
    def matches(self) -> bool:
        return self.ratio <= MAX_DIFF_PIXEL_RATIO


def compare(baseline: bytes, actual: bytes) -> Comparison:
    expected_image = Image.open(io.BytesIO(baseline)).convert("RGB")
    actual_image = Image.open(io.BytesIO(actual)).convert("RGB")
    if expected_image.size != actual_image.size:
        width, height = actual_image.size
        return Comparison(1.0, f"an image of {width}x{height} pixels")
    red, green, blue = ImageChops.difference(expected_image, actual_image).split()
    changed = ImageChops.lighter(ImageChops.lighter(red, green), blue).point(
        lambda value: 255 if value > PIXEL_TOLERANCE else 0
    )
    count = changed.histogram()[255]
    total = expected_image.width * expected_image.height
    faded = Image.blend(actual_image, Image.new("RGB", actual_image.size, "white"), 0.7)
    faded.paste("red", mask=changed)
    buffer = io.BytesIO()
    faded.save(buffer, format="PNG")
    ratio = count / total
    return Comparison(ratio, f"{ratio:.2%} different pixels ({count} of {total})", buffer.getvalue())


@dataclass(frozen=True)
class Snapshots:
    directory: Path
    update: bool = False
    timeout_s: float = 5.0

    def match(self, locator: Locator, name: str, *, mask: Sequence[Locator] = ()) -> None:
        """Waits until the element looks like the baseline; creates the baseline if there is none."""
        baseline_path = self.directory / name
        baseline = None if self.update or not baseline_path.exists() else baseline_path.read_bytes()
        deadline = time.monotonic() + self.timeout_s
        previous = None
        while True:
            shot = locator.screenshot(animations="disabled", caret="hide", scale="css", mask=list(mask))
            if baseline is not None:
                result = compare(baseline, shot)
                if result.matches:
                    return
            elif shot == previous:  # two identical frames: stable enough to become the baseline
                self.directory.mkdir(parents=True, exist_ok=True)
                baseline_path.write_bytes(shot)
                recorder.annotate("snapshot", f"wrote baseline {name}")
                return
            if time.monotonic() > deadline:
                break
            previous = shot
            locator.page.wait_for_timeout(100)

        stem = Path(name).stem
        recorder.attach(f"{stem}-actual.png", shot, "image/png")
        if baseline is None:
            raise failure(f"Screenshot never stabilised: {name}", expected="a stable image", received="changing pixels")
        recorder.attach(f"{stem}-expected.png", baseline, "image/png")
        if result.diff:
            recorder.attach(f"{stem}-diff.png", result.diff, "image/png")
        raise failure(
            f"Screenshot comparison failed: {name}",
            expected=f"the baseline image with at most {MAX_DIFF_PIXEL_RATIO:.0%} different pixels",
            received=result.received,
        )
