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


BG = "0xfffaf0"
FONT_R = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FX = {  # BZ72 paint-reveal layers, made from the finished picture
    "pencil": "format=gray,edgedetect=low=0.06:high=0.2,negate,eq=contrast=1.4",
    "wash": "hue=s=0.25,eq=brightness=0.05:contrast=0.85",
}


def _wrap(text: str, n: int = 22) -> str:
    words, lines, cur = (text or "").split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > n and cur:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    return "\n".join(lines[:5])


def _src_png(d: str, i: int, sl: dict, spec: dict) -> str | None:
    """The picture for one slide as a PNG (None for a plain card)."""
    import base64
    src = sl.get("src", "")
    out = f"{d}/src{i}.png"
    if src in ("svg", "painting", "pencil", "wash"):
        full = f"{d}/full.png"
        if not os.path.exists(full):
            if spec.get("svg"):
                open(f"{d}/p.svg", "w").write(spec["svg"])
                subprocess.run(["rsvg-convert", "-w", str(W), "-b", "#fffaf0", "-o", full, f"{d}/p.svg"], check=True)
            else:
                open(f"{d}/p.jpg", "wb").write(base64.b64decode(spec["jpeg"]))
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", f"{d}/p.jpg", full], check=True)
        if src in FX:
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", full, "-vf", FX[src], out], check=True)
            return out
        return full
    if src.startswith("b64:"):
        open(f"{d}/in{i}.jpg", "wb").write(base64.b64decode(src[4:]))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", f"{d}/in{i}.jpg", out], check=True)
        return out
    if src.startswith("file:"):
        path = os.path.normpath(src[5:])
        if path.startswith("..") or os.path.isabs(path) or not os.path.exists(path):
            return None
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", path, out], check=True)
        return out
    return None


def _still(d: str, i: int, sl: dict, spec: dict) -> str:
    """One 1080x1920 frame: the picture centred on cream, or a big text card, with its caption."""
    out = f"{d}/still{i}.png"
    pic = _src_png(d, i, sl, spec)
    vf = []
    if pic:
        inp = ["-i", pic]
        vf.append(f"scale={W - 80}:{H - 520}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color={BG}")
    else:
        inp = ["-f", "lavfi", "-i", f"color=c={sl.get('bg', '0xffd54a')}:s={W}x{H}"]
    if sl.get("big") and os.path.exists(FONT):
        open(f"{d}/big{i}.txt", "w").write(_wrap(sl["big"], 14))
        vf.append(f"drawtext=fontfile={FONT}:textfile={d}/big{i}.txt:fontsize=96:fontcolor=0x2b2112:line_spacing=18"
                  f":x=(w-text_w)/2:y=(h-text_h)/2-120")
    if sl.get("text") and os.path.exists(FONT):
        open(f"{d}/cap{i}.txt", "w").write(_wrap(sl["text"], 26))
        y = "h-470" if pic else "(h/2)+140"
        vf.append(f"drawtext=fontfile={FONT}:textfile={d}/cap{i}.txt:fontsize=54:fontcolor=0x2b2112:line_spacing=12"
                  f":box=1:boxcolor=0xfffaf0@0.92:boxborderw=24:x=(w-text_w)/2:y={y}")
    vf.append("format=rgb24")  # the pencil layer is grey: keep every still in colour so the frames match
    cmd = ["ffmpeg", "-y", "-loglevel", "error"] + inp + ["-frames:v", "1", "-vf", ",".join(vf)]
    subprocess.run(cmd + [out], check=True)
    return out


def make_slides(spec: dict, rid: str) -> None:
    """BZ72 promo formats: a short slideshow with soft cross-fades (paint-reveal layers, real hive then her
    painting, painting then products then price, three facts, an offer card)."""
    sl = spec["slides"][:7]
    durs = [max(0.6, min(4.0, float(x.get("secs", 2.2)))) for x in sl]
    T = 0.4
    os.makedirs("reels/out", exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        stills = [_still(d, i, x, spec) for i, x in enumerate(sl)]
        cmd = ["ffmpeg", "-y", "-loglevel", "error"]
        for p, t in zip(stills, durs):
            cmd += ["-loop", "1", "-t", f"{t + T:.2f}", "-framerate", str(FPS), "-i", p]
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
        chain, last, off = [], "[0:v]", 0.0
        for i in range(1, len(stills)):
            off += durs[i - 1]
            chain.append(f"{last}[{i}:v]xfade=transition=fade:duration={T}:offset={off:.2f}[x{i}]")
            last = f"[x{i}]"
        total = sum(durs) + T
        cta_from = sum(durs[:-1])
        chain.append(f"{last}fps={FPS}" + overlays(d, spec.get("top", ""), spec.get("cta", ""), cta_from) + ",format=yuv420p[v]")
        cmd += ["-filter_complex", ";".join(chain), "-map", "[v]", "-map", f"{len(stills)}:a", "-t", f"{total:.2f}",
                "-c:v", "libx264", "-profile:v", "high", "-preset", "medium", "-crf", "20", "-r", str(FPS),
                "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", f"reels/out/{rid}.mp4"]
        subprocess.run(cmd, check=True)


def make(spec_path: str) -> None:
    rid = os.path.splitext(os.path.basename(spec_path))[0]
    spec = json.load(open(spec_path))
    if spec.get("slides"):
        make_slides(spec, rid)
        os.remove(spec_path)
        print(f"made reels/out/{rid}.mp4 ({spec.get('format', 'slides')}, {len(spec['slides'])} slides)")
        return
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
