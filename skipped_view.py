"""The cards 'Skip cards I have' left off the scan list, each with a button to add it after all."""
import numpy as np
import cv2
from PIL import Image

from ui import design_size, BUTTON_HI, CARD_BG, MUTED, YELLOW, Dialog, Painter, SmoothDraw


class SkippedDialog(Dialog):
    VIS = 9

    def __init__(self, app):
        super().__init__("Skipped cards")
        self.app, self.scroll = app, 0

    def draw(self, canvas_bgr):
        H, W = design_size(canvas_bgr)
        p = Painter(W, H)
        p.img = Image.fromarray(cv2.cvtColor((canvas_bgr * 0.35).astype(np.uint8), cv2.COLOR_BGR2RGB))
        p.d = SmoothDraw(p.img)
        rows = self.app.skipped()
        x0, y0, x1, y1 = W // 2 - 340, 40, W // 2 + 340, H - 30
        p.d.rounded_rectangle((x0, y0, x1, y1), radius=14, fill=CARD_BG, outline=BUTTON_HI)
        p.text((x0 + 24, y0 + 20), f"{len(rows)} skipped - you already have these", font="name", fill=YELLOW)
        p.text((x0 + 24, y0 + 46), "They won't be added. Really an extra copy? Press Add it.", font="small", fill=MUTED)
        self.scroll = max(0, min(self.scroll, len(rows) - self.VIS))
        for i, e in enumerate(rows[self.scroll:self.scroll + self.VIS]):
            y = y0 + 74 + i * 48
            card = self.app.db.by_id(e["id"]) or {}
            p.paste(self.app.thumb(e["id"], 60), x0 + 24, y, 30, 42, radius=3)
            p.text((x0 + 68, y + 2), card.get("name", "?"), font="rowb", width=440)
            p.text((x0 + 68, y + 22), self.app.have_text(e)[1], font="small", fill=MUTED, width=440)
            p.button((x1 - 124, y + 6, x1 - 24, y + 36), "Add it", ("add", e))
        if len(rows) > self.VIS:
            p.text((x0 + 24, y1 - 34), "Scroll for more", font="small", fill=MUTED, anchor="lm")
        p.button((x1 - 124, y1 - 50, x1 - 24, y1 - 16), "Close", ("btn", None), style="primary")
        self.hits = p.hits
        return p.to_bgr()

    def click(self, x, y):
        for x0, y0, x1, y1, a in self.hits:
            if x0 <= x <= x1 and y0 <= y <= y1:
                if a[0] == "add":
                    self.app.unskip(a[1])
                if a[0] == "btn" or not self.app.skipped():
                    self.finish(None)
                return

    def wheel(self, delta):
        self.scroll += -3 if delta > 0 else 3
