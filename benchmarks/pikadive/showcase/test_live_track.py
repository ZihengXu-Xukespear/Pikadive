"""Pixel-only tests for bright card localization."""

from io import BytesIO

from live_track import card_centers
from PIL import Image, ImageDraw


def jpeg(image: Image.Image) -> bytes:
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=88)
    return buffer.getvalue()


def test_moving_cards_are_sorted_by_row():
    image = Image.new("RGB", (800, 500), "#132633")
    draw = ImageDraw.Draw(image)
    for x, y, color in (
        (120, 155, "#b9a5ff"),
        (450, 260, "#8de5cf"),
        (280, 370, "#ffd098"),
    ):
        draw.rounded_rectangle((x, y, x + 180, y + 65), radius=10, fill=color)
    centers = card_centers(jpeg(image))
    assert len(centers) == 3
    for actual, expected in zip(
        centers, ((210, 188), (540, 293), (370, 403)), strict=True
    ):
        assert abs(actual[0] - expected[0]) <= 4
        assert abs(actual[1] - expected[1]) <= 4


def test_horizontal_mask_keeps_card_center():
    image = Image.new("RGB", (800, 500), "#132633")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((200, 200, 400, 280), radius=10, fill="#8de5cf")
    draw.rectangle((200, 233, 400, 247), fill="#545454")
    centers = card_centers(jpeg(image))
    assert len(centers) == 1
    assert abs(centers[0][0] - 300) <= 4
    assert abs(centers[0][1] - 240) <= 4


def test_dark_background_has_no_cards():
    assert card_centers(jpeg(Image.new("RGB", (800, 500), "#132633"))) == []
