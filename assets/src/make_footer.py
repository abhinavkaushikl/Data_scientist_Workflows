"""Builds the README footer strip (dark and light): the finished pipeline in miniature, static."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from svgtext import GlyphSheet  # noqa: E402
from make_banner import DARK, LIGHT, STAGES, F400I  # noqa: E402

W, H = 1280, 120
LY = 46
XS = [290 + 100 * i for i in range(8)]


def build(p):
    g = GlyphSheet()
    ph = p["phases"]
    body = [f'<rect width="{W}" height="{H}" fill="url(#bgl)"/>']
    body.append(f'<path d="M190 {LY}H{W - 190}" stroke="url(#lg)" stroke-width="2"/>')
    for (n, _, _, phase, built), x in zip(STAGES, XS):
        col = ph[phase]
        if built:
            for c in (x - 24, x + 24):
                body.append(f'<path d="M{c} {LY - 4.5}L{c + 4.5} {LY}L{c} {LY + 4.5}L{c - 4.5} {LY}Z" fill="{p["human"]}"/>')
            body.append(f'<circle cx="{x}" cy="{LY}" r="15" fill="{col}" opacity="{p["halo_op"]}"/>')
            body.append(f'<circle cx="{x}" cy="{LY}" r="8" fill="{col}"/>')
        else:
            body.append(f'<circle cx="{x}" cy="{LY}" r="8" fill="{p["bg"]}" stroke="{col}" stroke-width="1.5" stroke-dasharray="2.5 3"/>')
    t, _ = g.text(F400I, "From a vague problem statement to a model you can defend", 18, W / 2, 96, "middle",
                  attrs=f'fill="{p["sub"]}"')
    body.append(t)

    def off(x):
        return f"{(x - 190) / (W - 380):.4f}"

    defs = (
        f'<clipPath id="card"><rect width="{W}" height="{H}" rx="18"/></clipPath>'
        f'<radialGradient id="bgl" cx="50%" cy="100%" r="90%"><stop offset="0" stop-color="{p["bg_top"]}"/><stop offset="1" stop-color="{p["bg"]}"/></radialGradient>'
        f'<linearGradient id="lg" gradientUnits="userSpaceOnUse" x1="190" y1="0" x2="{W - 190}" y2="0">'
        f'<stop offset="0" stop-color="{ph[0]}" stop-opacity="0"/><stop offset="{off(XS[0])}" stop-color="{ph[0]}"/>'
        f'<stop offset="{off(XS[2] + 15)}" stop-color="{ph[0]}"/><stop offset="{off(XS[3] - 15)}" stop-color="{ph[1]}"/>'
        f'<stop offset="{off(XS[4] + 15)}" stop-color="{ph[1]}"/><stop offset="{off(XS[5] - 15)}" stop-color="{ph[2]}"/>'
        f'<stop offset="{off(XS[7])}" stop-color="{ph[2]}"/><stop offset="1" stop-color="{ph[2]}" stop-opacity="0"/></linearGradient>'
    )
    border = f'<rect x=".5" y=".5" width="{W - 1}" height="{H - 1}" rx="17.5" fill="none" stroke="{p["border"]}" stroke-opacity="{p["border_op"]}"/>'
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t">'
        f'<title id="t">From a vague problem statement to a model you can defend</title>'
        f'<defs>{defs}{g.defs_xml()}</defs><g clip-path="url(#card)">{"".join(body)}</g>{border}</svg>'
    )


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for mode, pal in (("dark", DARK), ("light", LIGHT)):
        path = os.path.join(out, f"footer-{mode}.svg")
        with open(path, "w") as f:
            f.write(build(pal))
        print(path, os.path.getsize(path) // 1024, "KB")
