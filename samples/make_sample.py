"""Draws a fake Facebook Marketplace listing screenshot for local testing."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 750, 1334
img = Image.new("RGB", (W, H), "white")
d = ImageDraw.Draw(img)


def font(size: int, bold: bool = False):
    name = "Arial Bold.ttf" if bold else "Arial.ttf"
    for base in ("/System/Library/Fonts/Supplemental/", "/Library/Fonts/"):
        try:
            return ImageFont.truetype(base + name, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


d.rectangle([0, 0, W, 90], fill="#1877F2")
d.text((30, 28), "Marketplace", font=font(34, True), fill="white")

# Listing photo: a desk on a carpet, drawn crudely.
d.rectangle([0, 90, W, 640], fill="#C9B79C")
d.rectangle([120, 260, 630, 300], fill="#3B3B3B")
d.rectangle([140, 300, 170, 560], fill="#555555")
d.rectangle([580, 300, 610, 560], fill="#555555")
d.rectangle([300, 230, 450, 260], fill="#222222")
d.rounded_rectangle([660, 600, 730, 630], 12, fill="#00000088")
d.text((672, 603), "1/5", font=font(22), fill="white")

y = 670
d.text((30, y), "Autonomous SmartDesk Pro standing desk 53x29", font=font(34, True), fill="black")
y += 55
d.text((30, y), "$280", font=font(40, True), fill="black")
y += 60
d.text((30, y), "Listed 2 days ago in San Jose, CA", font=font(26), fill="#65676B")
y += 60
d.line([30, y, W - 30, y], fill="#DDDDDD", width=2)
y += 25
d.text((30, y), "Details", font=font(30, True), fill="black")
y += 50
d.text((30, y), "Condition          Used - Good", font=font(26), fill="black")
y += 50
d.text((30, y), "Dual motor, works great. Some scratches on top.", font=font(26), fill="black")
y += 40
d.text((30, y), "Must pick up, I can help load. Price is OBO.", font=font(26), fill="black")
y += 70
d.line([30, y, W - 30, y], fill="#DDDDDD", width=2)
y += 25
d.text((30, y), "Seller information", font=font(30, True), fill="black")
y += 50
d.ellipse([30, y, 90, y + 60], fill="#B0BEC5")
d.text((110, y + 12), "Jordan Lee", font=font(28, True), fill="black")
y += 110
d.rounded_rectangle([30, y, W - 30, y + 80], 14, fill="#1877F2")
d.text((290, y + 22), "Message", font=font(30, True), fill="white")

out = Path(__file__).with_name("fb_standing_desk.png")
img.save(out)
print(out)
