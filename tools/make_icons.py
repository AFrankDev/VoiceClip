"""Generate VoiceClip logo PNGs from geometric shapes (Pillow, no SVG engine needed).

Design: bold solid white microphone with pale sound waves on a vivid blue
rounded badge - the old dark badge was invisible against the black top bar.
Filled shapes (not outlines) keep it legible down to 16 px in the top bar.
"""

from pathlib import Path

from PIL import Image, ImageDraw

ASSETS = Path(__file__).resolve().parent.parent / "assets"
S = 1024  # master size

FG = (255, 255, 255, 255)      # solid mic (white)
WAVE = (215, 228, 255, 255)    # pale blue waves on the blue badge
BG = (76, 110, 245, 255)       # vivid blue badge (#4c6ef5)
EDGE = (130, 157, 255, 255)    # lighter blue border

# geometry (master coordinates, mic centered on cx=512)
CAP_W, CAP_H = 150, 290        # capsule size
CAP_TOP = 220                  # capsule top
CAP_BOT = CAP_TOP + CAP_H      # 510
ARC_HALF = 120                 # holder half width
ARC_END_Y = 450                # holder arm bottom / arc endpoints
ARM_H = 120                    # arm rise above arc end
LW = 44                        # mic stroke width
STEM_TOP = 500
STEM_BOT = 780  # ends at the base bar center so they connect
BASE_Y = 780
BASE_HALF = 95
WAVE_CY = 365                  # wave center height (capsule middle)
WAVE_R1, WAVE_R2 = 190, 280    # inner / outer wave radius
WAVE_LW = 30


def _disc(d: ImageDraw.ImageDraw, xy, r, fill):
    x, y = xy
    d.ellipse([x - r, y - r, x + r, y + r], fill=fill)


def _mic(d: ImageDraw.ImageDraw, cx: int, fill=FG):
    """Solid microphone: capsule + U-holder + stem + base."""
    # capsule
    d.rounded_rectangle(
        [cx - CAP_W // 2, CAP_TOP, cx + CAP_W // 2, CAP_BOT],
        radius=CAP_W // 2,
        fill=fill,
    )

    # U-holder: two arms + bottom curve, endpoints flush with the arms
    for sx in (-ARC_HALF, ARC_HALF):
        d.line(
            [(cx + sx, ARC_END_Y - ARM_H), (cx + sx, ARC_END_Y)],
            fill=fill,
            width=LW,
        )
        _disc(d, (cx + sx, ARC_END_Y - ARM_H), LW // 2, fill)
    # bottom half of an ellipse whose horizontal diameter sits at ARC_END_Y
    # (box top/bottom chosen so the arc dips to y=560)
    d.arc(
        [cx - ARC_HALF, 340, cx + ARC_HALF, 560],
        start=0,
        end=180,
        fill=fill,
        width=LW,
    )

    # stem + base
    d.line([(cx, STEM_TOP), (cx, STEM_BOT)], fill=fill, width=LW)
    d.line(
        [(cx - BASE_HALF, BASE_Y), (cx + BASE_HALF, BASE_Y)],
        fill=fill,
        width=LW,
    )
    _disc(d, (cx - BASE_HALF, BASE_Y), LW // 2, fill)
    _disc(d, (cx + BASE_HALF, BASE_Y), LW // 2, fill)


def _waves(d: ImageDraw.ImageDraw, cx: int, fill=WAVE):
    """Two bold accent arcs on each side of the capsule."""
    for r, span in ((WAVE_R1, 26), (WAVE_R2, 22)):
        box = [cx - r, WAVE_CY - r, cx + r, WAVE_CY + r]
        d.arc(box, start=360 - span, end=span, fill=fill, width=WAVE_LW)
        d.arc(box, start=180 - span, end=180 + span, fill=fill, width=WAVE_LW)


def build_master() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # badge
    d.rounded_rectangle([36, 36, S - 36, S - 36], radius=230, fill=BG, outline=EDGE, width=10)

    # waves behind, mic in front
    _waves(d, 512)
    _mic(d, 512)

    return img


def build_header() -> Image.Image:
    """Badge-less variant for the dark app header: same art, transparent bg."""
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    _waves(d, 512)
    _mic(d, 512)
    return img


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    master = build_master()
    master.save(ASSETS / "logo.png")  # full size master
    for size in (512, 256, 128, 64, 48, 32, 24, 22, 16):
        img = master.resize((size, size), Image.LANCZOS)
        img.save(ASSETS / f"logo-{size}.png")
        # also installable hicolor tree (used as a local icon theme search path)
        hdir = ASSETS / "icons" / "hicolor" / f"{size}x{size}" / "apps"
        hdir.mkdir(parents=True, exist_ok=True)
        img.save(hdir / "voiceclip.png")

    hdr = build_header()
    for size in (256, 128, 64, 32):
        hdr.resize((size, size), Image.LANCZOS).save(ASSETS / f"logo-header-{size}.png")

    print("icons written to", ASSETS)


if __name__ == "__main__":
    main()
