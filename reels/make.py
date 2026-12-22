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
HAND = "reels/hand.ttf"  # BZ117: her hand-lettered font (Patrick Hand, SIL Open Font License), put here by Buzz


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
    if any(e.startswith("<image") for e in draw) and len(draw) < 12:
        d2, steps = _brushed(draw)
        return head, "".join(defs) + d2, steps
    return head, "".join(defs), draw


def _brushed(draw: list, n: int = 56):
    """BZ108: a painting from her image model is one picture, not strokes. So it appears brush stroke by brush stroke:
    the picture sits once in defs and each step shows it through one more stroke-shaped window, top to bottom."""
    import random
    img = next(e for e in draw if e.startswith("<image"))
    before = [e for e in draw[:draw.index(img)]]
    after = [e for e in draw[draw.index(img) + 1:]]
    rng = random.Random(len(img))
    pic = re.sub(r"^<image", '<image id="aipic"', img, count=1)
    m = re.search(r'\bx="([\d.]+)"[^>]*?\by="([\d.]+)"[^>]*?\bwidth="([\d.]+)"[^>]*?\bheight="([\d.]+)"', img)
    x0, y0, w, h = (float(v) for v in m.groups()) if m else (0.0, 0.0, 800.0, 1000.0)
    clips, steps = [], []
    for i in range(n):
        p = i / (n - 1)
        cy = y0 + h * min(1, max(0, p + rng.uniform(-.12, .12)))
        cx = x0 + w * rng.uniform(.1, .9)
        rx, ry, a = w * rng.uniform(.28, .5), h * rng.uniform(.06, .12), rng.uniform(-25, 25)
        clips.append(f'<clipPath id="bs{i}"><ellipse cx="{cx:.0f}" cy="{cy:.0f}" rx="{rx:.0f}" ry="{ry:.0f}" '
                     f'transform="rotate({a:.0f} {cx:.0f} {cy:.0f})"/></clipPath>')
        steps.append(f'<use xlink:href="#aipic" clip-path="url(#bs{i})"/>')
    steps.append('<use xlink:href="#aipic"/>')  # the last step is the whole picture, nothing missed
    return f'<defs>{pic}{"".join(clips)}</defs>', before + steps + after


BG = "0xfffaf0"
FONT_R = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FX = {  # BZ72 paint-reveal layers, made from the finished picture
    "pencil": "format=gray,edgedetect=low=0.06:high=0.2,negate,eq=contrast=1.4",
    "wash": "hue=s=0.25,eq=brightness=0.05:contrast=0.85",
}


def _wrap(text: str, n: int = 22, most: int = 5) -> str:
    words, lines, cur = (text or "").split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > n and cur:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    return "\n".join(lines[:most])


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
    bg = spec.get("bg", BG)
    font = HAND if spec.get("hand") and os.path.exists(HAND) else FONT
    k = 1.25 if font == HAND else 1.0  # her hand font runs small: letter it a little bigger  # BZ115: story Reels sit on her kraft paper
    if pic:
        inp = ["-i", pic]
        vf.append(f"scale={W}:{H}" if sl.get("fill") else
                  f"scale={W - 80}:{H - 520}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color={bg}")
    else:
        inp = ["-f", "lavfi", "-i", f"color=c={sl.get('bg', '0xffd54a')}:s={W}x{H}"]
    if sl.get("big") and os.path.exists(FONT):
        open(f"{d}/big{i}.txt", "w").write(_wrap(sl["big"], int(sl.get("wrap", 14)), 8))
        vf.append(f"drawtext=fontfile={font}:textfile={d}/big{i}.txt:fontsize={int(int(sl.get('size', 96)) * k)}:fontcolor=0x2b2112:line_spacing=18"
                  f":x=(w-text_w)/2:y=(h-text_h)/2-120")
    if sl.get("text") and os.path.exists(FONT):
        open(f"{d}/cap{i}.txt", "w").write(_wrap(sl["text"], 26))
        y = ("h-430" if font == HAND else "h-470") if pic else "(h/2)+140"
        vf.append(f"drawtext=fontfile={font}:textfile={d}/cap{i}.txt:fontsize={int(54 * k)}:fontcolor=0x2b2112:line_spacing=12"
                  f":box=1:boxcolor=0xfffaf0@0.92:boxborderw=24:x=(w-text_w)/2:y={y}")
    vf.append("format=rgb24")  # the pencil layer is grey: keep every still in colour so the frames match
    cmd = ["ffmpeg", "-y", "-loglevel", "error"] + inp + ["-frames:v", "1", "-vf", ",".join(vf)]
    subprocess.run(cmd + [out], check=True)
    return out


def make_slides(spec: dict, rid: str) -> None:
    """BZ72 promo formats: a short slideshow with soft cross-fades (paint-reveal layers, real hive then her
    painting, painting then products then price, three facts, an offer card)."""
    sl = spec["slides"][:9]
    durs = [max(0.6, min(4.0, float(x.get("secs", 2.2)))) for x in sl]
    T = 0.4
    os.makedirs("reels/out", exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        stills = [_still(d, i, x, spec) for i, x in enumerate(sl)]
        cmd = ["ffmpeg", "-y", "-loglevel", "error"]
        for p, t in zip(stills, durs):
            cmd += ["-loop", "1", "-t", f"{t + T:.2f}", "-framerate", str(FPS), "-i", p]
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
        chain, off = [], 0.0
        src = [f"[{i}:v]" for i in range(len(stills))]
        if spec.get("kb"):  # BZ115: a slow Ken Burns drift on each picture, alternating zoom in / out
            for i, t in enumerate(durs):
                n = max(1, round((t + T) * FPS))
                z = f"1+0.07*on/{n}" if i % 2 == 0 else f"1.07-0.07*on/{n}"
                chain.append(f"[{i}:v]scale={W * 3 // 2}:{H * 3 // 2},zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                             f":d=1:s={W}x{H}:fps={FPS},setsar=1[k{i}]")
                src[i] = f"[k{i}]"
        last = src[0]
        for i in range(1, len(stills)):
            off += durs[i - 1]
            chain.append(f"{last}{src[i]}xfade=transition=fade:duration={T}:offset={off:.2f}[x{i}]")
            last = f"[x{i}]"
        total = sum(durs) + T
        cta_from = sum(durs[:-1])
        chain.append(f"{last}fps={FPS}" + overlays(d, spec.get("top", ""), spec.get("cta", ""), cta_from) + ",format=yuv420p[v]")
        cmd += ["-filter_complex", ";".join(chain), "-map", "[v]", "-map", f"{len(stills)}:a", "-t", f"{total:.2f}",
                "-c:v", "libx264", "-profile:v", "high", "-preset", "medium", "-crf", "20", "-r", str(FPS),
                "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", f"reels/out/{rid}.mp4"]
        subprocess.run(cmd, check=True)


# ---------- BZ106: Buzz herself at her easel (Tom: "a video of her... Buzz actually painting like how you see it in the meadow") ----------
EASEL = {"x": 400, "y": 400, "w": 600, "h": 750}   # the canvas on the easel (the painting is 800x1000, same shape)
GROUND = 1380


KRAFT, TEAL, AMBER, CREAM, CHAR = "#c9a273", "#2f6f73", "#e0a526", "#f3e6c8", "#2b2620"


def _meadow() -> str:
    """BZ114: her signature backdrop: kraft paper with fibres, ink-line and gouache meadow in her palette, a hive-window
    border and her monogram. (No gradient sky, round sun or hill bands: that flat look isn't hers any more.)"""
    import math
    import random
    rng = random.Random(7)
    o = [f'<rect width="{W}" height="{H}" fill="{KRAFT}"/>']
    for _ in range(260):  # paper fibres
        x, y, a, n = rng.uniform(0, W), rng.uniform(0, H), rng.uniform(0, math.pi), rng.uniform(6, 22)
        o.append(f'<path d="M{x:.0f} {y:.0f} l{n * math.cos(a):.1f} {n * math.sin(a):.1f}" stroke="{rng.choice([CREAM, "#a9814f"])}" '
                 f'stroke-width="1.2" opacity=".35"/>')
    o.append(f'<path d="M0 {GROUND - 40} C 260 {GROUND - 90} 520 {GROUND + 10} 780 {GROUND - 50} S 1040 {GROUND - 30} {W} {GROUND - 60} '
             f'L {W} {H} L 0 {H} Z" fill="{TEAL}" opacity=".88"/>')
    o.append(f'<path d="M0 {GROUND - 40} C 260 {GROUND - 90} 520 {GROUND + 10} 780 {GROUND - 50} S 1040 {GROUND - 30} {W} {GROUND - 60}" '
             f'fill="none" stroke="{CHAR}" stroke-width="5" stroke-linecap="round"/>')
    for _ in range(40):  # dry-brush grass strokes
        x, y = rng.uniform(0, W), rng.uniform(GROUND, H - 30)
        o.append(f'<path d="M{x:.0f} {y:.0f} q{rng.uniform(-8, 8):.0f} -{rng.uniform(30, 70):.0f} {rng.uniform(-14, 14):.0f} -{rng.uniform(60, 110):.0f}" '
                 f'stroke="{rng.choice([CREAM, "#1f4f52", AMBER])}" stroke-width="{rng.uniform(2, 5):.1f}" fill="none" opacity=".7"/>')
    for _ in range(14):  # amber flower heads, inked
        x, y = rng.uniform(40, W - 40), rng.uniform(GROUND + 60, H - 80)
        o.append(f'<path d="M{x:.0f} {y + 40:.0f} q-6 -20 0 -40" stroke="{CHAR}" stroke-width="3" fill="none"/>')
        o += [f'<ellipse cx="{x + 11 * math.cos(a):.0f}" cy="{y + 11 * math.sin(a):.0f}" rx="9" ry="6" '
              f'transform="rotate({math.degrees(a):.0f} {x + 11 * math.cos(a):.0f} {y + 11 * math.sin(a):.0f})" fill="{AMBER}" '
              f'stroke="{CHAR}" stroke-width="2"/>' for a in (0, 1.26, 2.51, 3.77, 5.03)]
        o.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="6" fill="{CHAR}"/>')
    hexw = "540,40 1040,330 1040,1590 540,1880 40,1590 40,330"
    o.append(f'<polygon points="{hexw}" fill="none" stroke="{CHAR}" stroke-width="9" stroke-linejoin="round" opacity=".85"/>')
    o.append(f'<text x="{W - 70}" y="{H - 40}" text-anchor="end" font-family="Georgia, serif" font-style="italic" font-size="38" '
             f'fill="{CHAR}">Buzz</text>')
    return "".join(o)


def _easel() -> str:
    e = EASEL
    cx, bot = e["x"] + e["w"] / 2, e["y"] + e["h"]
    return (f'<path d="M{cx - 250:.0f} {GROUND + 120} L{cx - 40:.0f} {e["y"] - 60} M{cx + 250:.0f} {GROUND + 120} L{cx + 40:.0f} {e["y"] - 60} '
            f'M{cx:.0f} {e["y"] - 60} L{cx + 30:.0f} {GROUND + 90}" stroke="#8a5a2c" stroke-width="18" stroke-linecap="round" fill="none"/>'
            f'<rect x="{e["x"] - 30}" y="{bot}" width="{e["w"] + 60}" height="22" rx="6" fill="#6f4520"/>'
            f'<rect x="{e["x"] - 10}" y="{e["y"] - 10}" width="{e["w"] + 20}" height="{e["h"] + 20}" fill="#efe6d2" stroke="#6f4520" stroke-width="6"/>')


def _canvas(defs: str, draw: list, k: int) -> str:
    e = EASEL
    return (f'<svg x="{e["x"]}" y="{e["y"]}" width="{e["w"]}" height="{e["h"]}" viewBox="0 0 800 1000" preserveAspectRatio="none">'
            f'<rect width="800" height="1000" fill="#fbf7ee"/>{defs}{"".join(draw[:k])}</svg>')


def _pot() -> str:
    return ('<ellipse cx="300" cy="1455" rx="70" ry="20" fill="#5a3a1a"/><rect x="240" y="1395" width="120" height="62" rx="12" fill="#3f7fbf"/>'
            '<ellipse cx="300" cy="1397" rx="60" ry="16" fill="#e98a3a"/>')


def _munchalot(t: float) -> str:
    """Sir Munchalot, her caterpillar friend, watching from his leaf."""
    import math
    o = ['<ellipse cx="900" cy="1640" rx="150" ry="40" fill="#5f9a3e"/>']
    for i in range(6):
        x = 820 + i * 34
        y = 1600 - (10 * math.sin(t * 4 + i * .6) if i == 5 else 3 * math.sin(t * 3 + i))
        o.append(f'<circle cx="{x}" cy="{y:.0f}" r="{30 if i == 5 else 25}" fill="{"#ffd33f" if i % 2 else "#b5e555"}" stroke="#3b2a1a" stroke-width="3"/>')
    hy = 1600 - 10 * math.sin(t * 4 + 3)
    o.append(f'<circle cx="1000" cy="{hy - 6:.0f}" r="6" fill="#1e1a10"/><circle cx="1016" cy="{hy - 6:.0f}" r="6" fill="#1e1a10"/>'
             f'<path d="M998 {hy + 8:.0f} q10 8 20 0" stroke="#1e1a10" stroke-width="3" fill="none"/>')
    return "".join(o)


def _buzz(x: float, y: float, k: float, f: int, tip: tuple, paint: str) -> str:
    """Buzz as she looks in her meadow (yellow body, two black stripes, black head, white eye, pale wings),
    with an arm and a long brush reaching to the brush tip."""
    import math
    flap = 16 if f % 2 else 6
    sx, sy = x + 14 * k, y + 8 * k                      # shoulder
    dx, dy = tip[0] - sx, tip[1] - sy
    dist = max(1.0, math.hypot(dx, dy))
    hx, hy = sx + dx / dist * min(28 * k, dist * .4), sy + dy / dist * min(28 * k, dist * .4)
    return (f'<g transform="translate({x:.0f} {y:.0f}) scale({k})">'
            f'<ellipse cx="-8" cy="-24" rx="12" ry="{flap}" fill="#e6f6ff" opacity=".85" stroke="#9cc3d8" stroke-width=".6"/>'
            f'<ellipse cx="-20" cy="-20" rx="10" ry="{flap * .8:.1f}" fill="#e6f6ff" opacity=".7" stroke="#9cc3d8" stroke-width=".6"/>'
            '<ellipse cx="0" cy="0" rx="26" ry="18" fill="#f5b301" stroke="#2b2620" stroke-width="2.2"/>'
            '<path d="M-8 -17 q-5 17 0 34 M4 -18 q-5 18 0 36" stroke="#1e1a10" stroke-width="7" fill="none"/>'
            '<path d="M12 -12 q6 8 4 22 l-6 -6 l-4 8 q-2 -14 6 -24z" fill="#e98a2a" stroke="#2b2620" stroke-width="1.4"/>'
            '<path d="M-26 0 l-8 3 l8 3z" fill="#1e1a10"/>'
            '<circle cx="22" cy="-4" r="11" fill="#1e1a10"/><circle cx="26" cy="-7" r="3.5" fill="#fff"/>'
            '<path d="M22 -14 q2 -10 8 -12 M18 -14 q-2 -6 -6 -8 q2 -4 0 -8" stroke="#1e1a10" stroke-width="1.6" fill="none"/>'
            '<circle cx="30" cy="-26" r="2" fill="#1e1a10"/><circle cx="12" cy="-30" r="2" fill="#1e1a10"/></g>'
            f'<path d="M{sx:.0f} {sy:.0f} L{hx:.0f} {hy:.0f}" stroke="#1e1a10" stroke-width="{2.4 * k:.0f}" stroke-linecap="round"/>'
            f'<path d="M{hx:.0f} {hy:.0f} L{tip[0]:.0f} {tip[1]:.0f}" stroke="#a0662a" stroke-width="{1.6 * k:.0f}" stroke-linecap="round"/>'
            f'<circle cx="{tip[0]:.0f}" cy="{tip[1]:.0f}" r="{1.8 * k:.0f}" fill="{paint}" stroke="#1e1a10" stroke-width="2"/>')


def easel_frames(spec: dict, fps: int = FPS):
    """Yields (frame number, SVG) for Buzz painting at her easel: canvas fills stroke by stroke, two dips in the
    paint pot, she steps back to look, then the finished painting fills the screen."""
    import math
    head, defs, draw = parts(spec["svg"])
    secs = max(8, min(12, int(spec.get("seconds", 10))))
    n = secs * fps
    paint_end, back_end = int(n * .68), int(n * .8)
    dips = [(int(n * .22), int(n * .27)), (int(n * .45), int(n * .5))]
    bg, easel, pot = _meadow(), _easel(), _pot()
    colours = ["#e98a3a", "#f2c22a", "#7fa8d6", "#9bbf8a", "#e7a1b0"]
    e = EASEL
    painting_frames = paint_end - sum(b - a for a, b in dips)
    done = 0
    for f in range(n):
        t = f / fps
        dipping = next((a for a, b in dips if a <= f < b), None)
        if f < paint_end and dipping is None:
            done += 1
        k = len(draw) if f >= paint_end else max(1, round(len(draw) * (0.12 + 0.88 * (done / max(1, painting_frames)) ** 1.2)))
        if f >= back_end:  # the finished painting, full screen
            yield f, (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {W} {H}" width="{W}" height="{H}">'
                      f'<rect width="{W}" height="{H}" fill="{KRAFT}"/><svg x="40" y="{(H - 1250) // 2}" width="1000" height="1250" viewBox="0 0 800 1000">'
                      f'{defs}{"".join(draw)}</svg></svg>')
            continue
        bob = 14 * math.sin(t * 2 * math.pi * 1.1)
        bx, by = 215, 1010 + bob
        if paint_end <= f < back_end:  # steps back to look
            p = (f - paint_end) / max(1, back_end - paint_end)
            bx -= 90 * math.sin(p * math.pi / 2)
            tip = (bx + 120, by + 230)
        elif dipping is not None:
            tip = (300 + 20 * math.sin(t * 9), 1400)
        else:
            tip = (e["x"] + e["w"] * (.5 + .38 * math.sin(t * 2.3)), e["y"] + e["h"] * (.5 + .38 * math.sin(t * 1.7 + 1)))
        paint = colours[sum(1 for a, _ in dips if f >= a) % len(colours)]
        yield f, (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {W} {H}" width="{W}" height="{H}">'
                  f'{bg}{easel}{_canvas(defs, draw, k)}{pot}{_munchalot(t)}{_buzz(bx, by, 5.2, f, tip, paint)}</svg>')


def make_easel(spec: dict, rid: str) -> None:
    os.makedirs("reels/out", exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        n, cta_from = 0, 0.0
        last = None
        for f, svg in easel_frames(spec):
            png = f"{d}/f{f:05d}.png"
            if svg == last:
                os.link(f"{d}/f{f - 1:05d}.png", png)
            else:
                open(f"{d}/s.svg", "w").write(svg)
                subprocess.run(["rsvg-convert", "-w", str(W), "-h", str(H), "-b", "#fffaf0", "-o", png, f"{d}/s.svg"], check=True)
                last = svg
            n = f + 1
        cta_from = n * .8 / FPS
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", f"{d}/f%05d.png",
                        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-shortest",
                        "-vf", f"scale={W}:{H}" + overlays(d, spec.get("top", ""), spec.get("cta", ""), cta_from) + ",format=yuv420p",
                        "-c:v", "libx264", "-profile:v", "high", "-preset", "medium", "-crf", "20", "-r", str(FPS),
                        "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", f"reels/out/{rid}.mp4"], check=True)


def make(spec_path: str) -> None:
    rid = os.path.splitext(os.path.basename(spec_path))[0]
    spec = json.load(open(spec_path))
    if spec.get("slides"):
        make_slides(spec, rid)
        os.remove(spec_path)
        print(f"made reels/out/{rid}.mp4 ({spec.get('format', 'slides')}, {len(spec['slides'])} slides)")
        return
    if spec.get("format") == "buzz_paints":
        make_easel(spec, rid)
        os.remove(spec_path)
        print(f"made reels/out/{rid}.mp4 (Buzz at her easel)")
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
