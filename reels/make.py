"""Buzz's reel maker (BZ34.2), run by GitHub Actions. For each reels/todo/<id>.json {"svg": ..., "seconds": 9}:
reveal the painting element by element (as if painted stroke by stroke), hold the finished picture, and write
reels/out/<id>.mp4 (1080x1920, H.264, silent). Standard library + rsvg-convert + ffmpeg only."""
import glob
import json
import os
import re
import subprocess
import tempfile

FPS = 24
W, H = 1080, 1920
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def overlays(d: str, top: str, cta: str, cta_from: float) -> str:
    """BZ54: a hook at the top all through, and her call to action at the bottom once the painting is finished."""
    if not os.path.exists(FONT) or not (top or cta):
        return ""
    out = ""
    for name, text, y, when in (("top", top, "150", ""), ("cta", cta, "h-260", f":enable='gte(t,{cta_from:.2f})'")):
        if not text:
            continue
        open(f"{d}/{name}.txt", "w").write(text[:60])
        out += (f",drawtext=fontfile={FONT}:textfile={d}/{name}.txt:fontsize=52:fontcolor=0x2b2112:box=1:boxcolor=0xffd54a@0.9"
                f":boxborderw=22:x=(w-text_w)/2:y={y}{when}")
    return out


def parts(svg: str):
    head = svg[:svg.index(">", svg.index("<svg")) + 1]
    body = svg[len(head):svg.rindex("</svg>")]
    body = re.sub(r"<desc>.*?</desc>", "", body, flags=re.S)
    els, depth, start, i = [], 0, 0, 0
    for m in re.finditer(r"<(/?)([a-zA-Z][\w:-]*)[^>]*?(/?)>", body):
        closing, selfclose = m.group(1) == "/", m.group(3) == "/"
        if depth == 0 and not closing:
            start = m.start()
        if closing:
            depth -= 1
        elif not selfclose:
            depth += 1
        if depth == 0:
            els.append(body[start:m.end()])
    defs = [e for e in els if e.startswith(("<defs", "<style", "<linearGradient", "<radialGradient", "<filter", "<clipPath"))]
    draw = [e for e in els if e not in defs]
    return head, "".join(defs), draw


def make(spec_path: str) -> None:
    rid = os.path.splitext(os.path.basename(spec_path))[0]
    spec = json.load(open(spec_path))
    head, defs, draw = parts(spec["svg"])
    secs = max(6, min(15, int(spec.get("seconds", 9))))
    build, hold = int(FPS * secs * 0.7), int(FPS * secs * 0.3)
    os.makedirs("reels/out", exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        last = None
        for f in range(build + hold):
            # BZ54: people scroll past in 2-5 s, so the first frame already shows a third of the painting
            k = len(draw) if f >= build else max(1, round(len(draw) * (0.35 + 0.65 * ((f + 1) / build) ** 1.3)))
            png = f"{d}/f{f:05d}.png"
            if k == last:
                os.link(f"{d}/f{f - 1:05d}.png", png)
                continue
            src = f"{d}/s.svg"
            open(src, "w").write(head + defs + "".join(draw[:k]) + "</svg>")
            subprocess.run(["rsvg-convert", "-w", str(W), "-b", "#fffaf0", "-o", png, src], check=True)
            last = k
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", f"{d}/f%05d.png",
                        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-shortest",
                        "-vf", f"scale={W}:-2,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=0xfffaf0"
                        + overlays(d, spec.get("top", ""), spec.get("cta", ""), build / FPS) + ",format=yuv420p",
                        "-c:v", "libx264", "-profile:v", "high", "-preset", "medium", "-crf", "20", "-r", str(FPS),
                        "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", f"reels/out/{rid}.mp4"], check=True)
    os.remove(spec_path)
    print(f"made reels/out/{rid}.mp4 from {len(draw)} strokes")


if __name__ == "__main__":
    for p in sorted(glob.glob("reels/todo/*.json")):
        make(p)
