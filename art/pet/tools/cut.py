"""Cut the two pet pictures out of their backgrounds (isnet-anime) and save masks to look at."""

import os
import sys
from pathlib import Path

os.environ.setdefault("U2NET_HOME", r"D:\data\u2net")
from PIL import Image
from rembg import new_session, remove

src = Path(sys.argv[1])
out = Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
session = new_session("isnet-anime")
for name in ("berry", "tide"):
    im = Image.open(src / f"{name}-source.png").convert("RGB")
    cut = remove(im, session=session, post_process_mask=True)
    cut.save(out / f"{name}-cut.png")
    # Preview on a checker-free mid grey so edges are visible.
    bg = Image.new("RGBA", cut.size, (120, 120, 120, 255))
    bg.alpha_composite(cut)
    bg.convert("RGB").save(out / f"{name}-cut-preview.jpg", quality=85)
    print(name, im.size)
