"""
Tao bieu tuong chuong trinh ICTC Camera An Ninh AI (da do phan giai 16..256px)
bang ky thuat supersampling 1024x1024 -> LANCZOS cho duong net sac net tren Windows 10/11.
"""

from pathlib import Path
from PIL import Image, ImageDraw

ASSETS = Path(__file__).resolve().parent / "assets"
ASSETS.mkdir(parents=True, exist_ok=True)


def generate_pro_icon():
    S = 1024
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img, "RGBA")

    # 1. Nen bo goc Dark OLED Navy + Vien xanh Cyan
    draw.rounded_rectangle([36, 36, S - 36, S - 36], radius=210, fill=(11, 18, 34, 255), outline=(56, 189, 248, 255), width=26)
    draw.rounded_rectangle([74, 74, S - 74, S - 74], radius=178, fill=(15, 23, 42, 255), outline=(30, 58, 95, 255), width=8)

    # 2. Khien bao ve an ninh ICTC (Gradient-like layered shield)
    shield_outer = [(512, 148), (824, 270), (804, 560), (512, 868), (220, 560), (200, 270)]
    shield_inner = [(512, 186), (786, 294), (768, 544), (512, 822), (256, 544), (238, 294)]
    draw.polygon(shield_outer, fill=(34, 197, 94, 255))
    draw.polygon(shield_inner, fill=(15, 32, 54, 255))

    # 3. Ong kinh AI Camera o trung tam khien
    cx, cy = 512, 488
    draw.ellipse([cx - 190, cy - 190, cx + 190, cy + 190], fill=(11, 18, 34, 255), outline=(56, 189, 248, 255), width=22)
    draw.ellipse([cx - 122, cy - 122, cx + 122, cy + 122], fill=(2, 132, 199, 230), outline=(34, 197, 94, 255), width=14)
    draw.ellipse([cx - 62, cy - 62, cx + 62, cy + 62], fill=(15, 23, 42, 255))
    # Diem sang phan chieu thau kinh + cham trang thai AI
    draw.ellipse([cx - 42, cy - 42, cx - 8, cy - 8], fill=(224, 242, 254, 235))
    draw.ellipse([cx + 150, cy - 175, cx + 206, cy - 119], fill=(239, 68, 68, 255), outline=(255, 255, 255, 240), width=10)

    # 4. 4 goc ngam Tactical Brackets quanh ong kinh
    b = 228
    L = 56
    col = (34, 197, 94, 235)
    for (x0, y0, dx, dy) in [
        (cx - b, cy - b, L, L),
        (cx + b, cy - b, -L, L),
        (cx - b, cy + b, L, -L),
        (cx + b, cy + b, -L, -L),
    ]:
        draw.line([(x0, y0), (x0 + dx, y0)], fill=col, width=16)
        draw.line([(x0, y0), (x0, y0 + dy)], fill=col, width=16)

    png_path = ASSETS / "ictc_cam.png"
    ico_path = ASSETS / "ictc_cam.ico"
    img.resize((512, 512), Image.Resampling.LANCZOS).save(str(png_path), format="PNG")
    img.save(
        str(ico_path),
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"[OK] Da tao icon sac net: {ico_path} ({ico_path.stat().st_size} bytes)")


if __name__ == "__main__":
    generate_pro_icon()
