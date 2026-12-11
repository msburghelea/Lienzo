import random

import pytest

from lienzo.core.color import contrast, luminance, mix, over, parse_hex, readable_on, to_hex, to_hls, with_lightness
from lienzo.core.palette import DEFAULT_ACCENT, Palette, dominant_accent, extract_palette, normalise_accent
from lienzo.core.style import CRISTAL, MAX_PANEL_ALPHA, TEXT_CONTRAST, get_style, legible_alpha, resolve


def test_hex_round_trip_and_short_form():
    assert parse_hex("#F2C56E") == (242, 197, 110)
    assert parse_hex("f2c56e") == (242, 197, 110)
    assert parse_hex("#fff") == (255, 255, 255)
    assert to_hex((242, 197, 110)) == "#F2C56E"


@pytest.mark.parametrize("bad", ["", "#12", "#GGGGGG", "rojo", "#1234567"])
def test_bad_hex_is_rejected(bad):
    with pytest.raises(ValueError):
        parse_hex(bad)


def test_contrast_known_values():
    assert contrast((0, 0, 0), (255, 255, 255)) == pytest.approx(21.0)
    assert contrast((255, 255, 255), (255, 255, 255)) == pytest.approx(1.0)
    assert contrast((119, 119, 119), (255, 255, 255)) == pytest.approx(4.48, abs=0.01)  # the classic #777 on white
    assert contrast((10, 20, 30), (200, 210, 220)) == contrast((200, 210, 220), (10, 20, 30))


def test_mix_over_and_readable():
    assert mix((0, 0, 0), (255, 255, 255), 0.5) == (128, 128, 128)
    assert mix((0, 0, 0), (255, 255, 255), 2) == (255, 255, 255)
    assert over((0, 0, 0), 0.25, (200, 200, 200)) == (150, 150, 150)
    assert readable_on((242, 197, 110)) == (0, 0, 0)
    assert readable_on((30, 30, 80)) == (255, 255, 255)
    assert luminance(with_lightness((200, 30, 30), 0.07)) < 0.02


def test_accent_comes_from_the_most_vivid_colour():
    # a grey picture with an orange sun: the accent must be orange, not grey
    pixels = [(60, 60, 62)] * 900 + [(240, 150, 40)] * 100
    accent = extract_palette(pixels).accent
    hue = to_hls(accent)[0] * 360
    assert 20 <= hue <= 45
    assert accent != DEFAULT_ACCENT


def test_accent_picks_the_dominant_hue_not_a_tiny_spot():
    pixels = [(40, 90, 220)] * 500 + [(230, 40, 40)] * 20 + [(20, 20, 20)] * 480
    hue = to_hls(dominant_accent(pixels))[0] * 360
    assert 200 <= hue <= 240


def test_grey_picture_falls_back_to_the_default_accent():
    pixels = [(v, v, v) for v in range(0, 256)]
    assert dominant_accent(pixels) is None
    assert extract_palette(pixels).accent == DEFAULT_ACCENT
    assert extract_palette([]) == Palette()


def test_accent_is_always_usable_on_dark_glass():
    random.seed(7)
    for _ in range(200):
        color = (random.randrange(256), random.randrange(256), random.randrange(256))
        accent = normalise_accent(color)
        _, lightness, saturation = to_hls(accent)
        assert 0.60 <= lightness <= 0.86
        assert 0.25 <= saturation <= 0.5  # natural colours, never neon
        assert contrast(accent, (22, 18, 12)) >= 4.5


def test_panel_is_dark_and_keeps_the_hue_of_the_shadows():
    pixels = [(30, 20, 60)] * 600 + [(250, 240, 200)] * 400
    palette = extract_palette(pixels)
    assert luminance(palette.panel) < 0.02
    assert palette.panel[2] > palette.panel[1]  # still bluish
    assert luminance(palette.bright) > 0.7


def test_palette_survives_a_damaged_config():
    palette = Palette.from_dict({"accent": "#112233", "panel": "no", "text": 5})
    assert palette.accent == (17, 34, 51)
    assert palette.panel == Palette().panel
    assert Palette.from_dict("basura") == Palette()
    assert Palette.from_dict(Palette().to_dict()) == Palette()


def test_manual_accent_also_warms_the_text():
    palette = Palette().with_accent((0, 200, 255))
    assert palette.accent == (0, 200, 255)
    assert palette.text[0] < palette.text[2]


# --------------------------------------------------------------- legibility
def test_glass_gets_thicker_over_a_bright_background():
    text, panel = (255, 255, 255), (22, 18, 12)
    dark = legible_alpha(text, panel, (20, 20, 30), 0.5)
    bright = legible_alpha(text, panel, (250, 250, 245), 0.5)
    assert dark == 0.5
    assert bright > 0.5
    assert contrast(text, over(panel, bright, (250, 250, 245))) >= TEXT_CONTRAST


def test_legible_alpha_never_exceeds_the_limit():
    # unreadable on purpose: light text on a light panel
    assert legible_alpha((255, 255, 255), (240, 240, 240), (255, 255, 255), 0.5) == MAX_PANEL_ALPHA


def test_resolved_theme_is_readable_for_any_wallpaper_brightness():
    for value in range(0, 256, 15):
        palette = Palette(bright=(value, value, value))
        for blurred in (True, False):
            theme = resolve(CRISTAL, palette, blurred=blurred)
            assert contrast(theme.text, over(theme.panel, theme.panel_alpha, palette.bright)) >= TEXT_CONTRAST


def test_without_blur_the_glass_is_denser():
    palette = Palette(bright=(10, 10, 10))
    assert resolve(CRISTAL, palette, blurred=False).panel_alpha > resolve(CRISTAL, palette, blurred=True).panel_alpha


def test_unknown_style_falls_back():
    assert get_style("no-existe") is CRISTAL
