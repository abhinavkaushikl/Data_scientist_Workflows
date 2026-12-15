"""Builds the README hero banner (dark and light) as self-contained animated SVGs.

Edit STAGES below when a stage changes (for example, set stage 6 to built), then run
`python3 make_banner.py` from this folder. See README.md here for setup.

The banner draws the pipeline: eight stages in order, coloured by phase, with a diamond on
each side of every built agent for its two human checkpoints. One pulse runs left to right,
pausing at each checkpoint and lighting each stage as it passes, then the whole line rests lit.
With reduced motion the banner shows the finished, fully lit state.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from svgtext import Font, GlyphSheet  # noqa: E402

FS = os.environ.get("FONTSOURCE_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "node_modules", "@fontsource"))
F600 = Font(f"{FS}/fraunces/files/fraunces-latin-600-normal.woff2", "a")
F400 = Font(f"{FS}/fraunces/files/fraunces-latin-400-normal.woff2", "b")
F400I = Font(f"{FS}/fraunces/files/fraunces-latin-400-italic.woff2", "c")
F500 = Font(f"{FS}/fraunces/files/fraunces-latin-500-normal.woff2", "d")
MONO = Font(f"{FS}/jetbrains-mono/files/jetbrains-mono-latin-500-normal.woff2", "m")

W, H = 1280, 440
CX = W / 2
XS = [150 + 140 * i for i in range(8)]
LY = 288

# (number, name, output, phase index, built?)
STAGES = [
    (1, "Screening", "brief.json", 0, True),
    (2, "Formulation", "formulation.json", 0, True),
    (3, "Explainer", "explainer.html", 0, True),
    (4, "Connector", "connections.json", 1, True),
    (5, "EDA", "eda.html", 1, True),
    (6, "ML solution", "planned", 2, False),
    (7, "Decisive", "decision.md", 2, True),
    (8, "DAG", "dag.html", 2, True),
]
PHASES = [("Business framing", 0, 2), ("Data investigation", 3, 4), ("Modelling", 5, 7)]

DARK = dict(
    bg="#0E1530", bg_top="#16204A", border="#8EA2FF", border_op=0.18,
    grid="#8EA2FF", minor_op=0.06, major_op=0.12,
    title="#F1F4FF", sub="#A9B3DA", muted="#7F8BBB",
    line="#27335F", node_fill="#111A3C",
    num_dim="#8C97C4", num_lit="#0E1530",
    phases=["#8EA2FF", "#3DDBB1", "#FFB454"], human="#FF7AB6",
    head="#FFFFFF", glow_op=0.55, halo_op=0.16,
)
LIGHT = dict(
    bg="#F7F9FD", bg_top="#FFFFFF", border="#4255D4", border_op=0.16,
    grid="#4255D4", minor_op=0.055, major_op=0.10,
    title="#111836", sub="#4B5579", muted="#69729A",
    line="#D3DAEC", node_fill="#EEF2FB",
    num_dim="#69729A", num_lit="#FFFFFF",
    phases=["#4659D8", "#0B9773", "#C2740A"], human="#D93B87",
    head="#111836", glow_op=0.28, halo_op=0.14,
)

# ---- animation timeline -------------------------------------------------------------
T = 10.0            # loop length, seconds
T_START = 0.4       # pulse leaves the left edge
SPEED = 230.0       # px per second
PAUSE = 0.16        # pause at each checkpoint
HOLD_END, FADE_END = 9.2, 9.7
XA, XB = 96, 1184   # pulse path
L = XB - XA


def checkpoints():
    pts = []
    for (n, _, _, _, built), x in zip(STAGES, XS):
        if built:
            pts += [x - 36, x + 36]
    return sorted(pts)


def head_keys():
    keys, t, x = [(0.0, XA), (T_START, XA)], T_START, XA
    for c in checkpoints():
        t += (c - x) / SPEED
        keys.append((t, c))
        t += PAUSE
        keys.append((t, c))
        x = c
    t += (XB - x) / SPEED
    keys.append((t, XB))
    return keys


KEYS = head_keys()
T_END = KEYS[-1][0]
assert T_END < HOLD_END, T_END


def time_at(xq):
    """First time the pulse reaches x."""
    for (t0, x0), (t1, x1) in zip(KEYS, KEYS[1:]):
        if x1 > x0 and x0 <= xq <= x1:
            return t0 + (xq - x0) / (x1 - x0) * (t1 - t0)
    raise ValueError(xq)


def pct(t):
    return f"{max(0.0, min(100.0, t / T * 100)):.3f}%"


def fade_keys(name, t_on, low, high, ramp=0.3):
    frames = [(0, low), (t_on, low), (t_on + ramp, high), (HOLD_END, high), (FADE_END, low), (T, low)]
    body = "".join(f"{pct(t)}{{opacity:{v}}}" for t, v in frames)
    return f"@keyframes {name}{{{body}}}"


def flash_keys(name, t_on, scale=2.4, dur=0.65, peak=0.9):
    frames = [
        (0, 0, 1), (t_on, 0, 1), (t_on + 0.02, peak, 1), (t_on + dur, 0, scale), (t_on + dur + 0.02, 0, 1), (T, 0, 1)
    ]
    body = "".join(f"{pct(t)}{{opacity:{o};transform:scale({s})}}" for t, o, s in frames)
    return f"@keyframes {name}{{{body}}}"


def build(p, mode):
    g = GlyphSheet()
    css, body = [], []
    css.append(
        ".anim{animation-duration:%ss;animation-iteration-count:infinite;animation-timing-function:linear}"
        ".pop{transform-box:fill-box;transform-origin:center}"
        "@media (prefers-reduced-motion:reduce){.anim{animation:none!important}}" % T
    )

    # ---- background, grid, card --------------------------------------------------------
    defs = [
        f'<clipPath id="card"><rect width="{W}" height="{H}" rx="22"/></clipPath>',
        f'<radialGradient id="bgl" cx="50%" cy="0%" r="85%"><stop offset="0" stop-color="{p["bg_top"]}"/><stop offset="1" stop-color="{p["bg"]}"/></radialGradient>',
        f'<pattern id="minor" width="20" height="20" x="10" y="8" patternUnits="userSpaceOnUse"><path d="M20 .5H.5V20" fill="none" stroke="{p["grid"]}" stroke-opacity="{p["minor_op"]}"/></pattern>',
        f'<pattern id="major" width="140" height="140" x="10" y="8" patternUnits="userSpaceOnUse"><path d="M140 .5H.5V140" fill="none" stroke="{p["grid"]}" stroke-opacity="{p["major_op"]}"/></pattern>',
        '<radialGradient id="fadeg" cx="50%" cy="62%" r="62%"><stop offset="0" stop-color="#fff"/><stop offset=".45" stop-color="#fff" stop-opacity=".9"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>',
        f'<mask id="fade"><rect width="{W}" height="{H}" fill="url(#fadeg)"/></mask>',
        '<filter id="blur" x="-20%" y="-300%" width="140%" height="700%"><feGaussianBlur stdDeviation="4"/></filter>',
        '<filter id="soft" x="-200%" y="-200%" width="500%" height="500%"><feGaussianBlur stdDeviation="5"/></filter>',
    ]
    ph = p["phases"]

    def off(x):
        return f"{(x - XA) / L:.4f}"

    defs.append(
        f'<linearGradient id="litg" gradientUnits="userSpaceOnUse" x1="{XA}" y1="0" x2="{XB}" y2="0">'
        f'<stop offset="0" stop-color="{ph[0]}" stop-opacity="0"/>'
        f'<stop offset="{off(XS[0] - 30)}" stop-color="{ph[0]}"/>'
        f'<stop offset="{off(XS[2] + 24)}" stop-color="{ph[0]}"/>'
        f'<stop offset="{off(XS[3] - 24)}" stop-color="{ph[1]}"/>'
        f'<stop offset="{off(XS[4] + 24)}" stop-color="{ph[1]}"/>'
        f'<stop offset="{off(XS[5] - 24)}" stop-color="{ph[2]}"/>'
        f'<stop offset="{off(XS[7] + 30)}" stop-color="{ph[2]}"/>'
        f'<stop offset="1" stop-color="{ph[2]}" stop-opacity="0"/></linearGradient>'
    )
    defs.append(
        f'<linearGradient id="baseg" gradientUnits="userSpaceOnUse" x1="70" y1="0" x2="{W - 70}" y2="0">'
        f'<stop offset="0" stop-color="{p["line"]}" stop-opacity="0"/><stop offset=".07" stop-color="{p["line"]}"/>'
        f'<stop offset=".93" stop-color="{p["line"]}"/><stop offset="1" stop-color="{p["line"]}" stop-opacity="0"/></linearGradient>'
    )

    body.append(f'<rect width="{W}" height="{H}" fill="url(#bgl)"/>')
    body.append(f'<g mask="url(#fade)"><rect width="{W}" height="{H}" fill="url(#minor)"/><rect width="{W}" height="{H}" fill="url(#major)"/></g>')

    # ---- title ---------------------------------------------------------------------------
    t, _ = g.text(F600, "DataScientist Agents", 76, CX, 120, "middle", tracking=-0.012, attrs=f'fill="{p["title"]}"')
    body.append(t)
    t, _ = g.text(F400, "Claude Code agents for every stage of a data science engagement", 23, CX, 162, "middle",
                  attrs=f'fill="{p["sub"]}"')
    body.append(t)

    # ---- phase brackets ------------------------------------------------------------------
    for label, i0, i1 in PHASES:
        col = ph[STAGES[i0][3]]
        x0, x1 = XS[i0] - 46, XS[i1] + 46
        by = 238
        body.append(f'<path d="M{x0} {by + 7}V{by}H{x1}V{by + 7}" fill="none" stroke="{col}" stroke-opacity=".45" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>')
        t, w = g.text(F400I, label, 16, (x0 + x1) / 2, 226, "middle", attrs=f'fill="{col}"')
        body.append(t)

    # ---- pipeline line -------------------------------------------------------------------
    body.append(f'<path d="M70 {LY}H{W - 70}" stroke="url(#baseg)" stroke-width="2"/>')
    line_frames = [(0, L)] + [(tk, L - (xk - XA)) for tk, xk in KEYS[1:]]
    line_frames += [(FADE_END, 0), (FADE_END + 0.05, L), (T, L)]
    dash_body = "".join(f"{pct(tk)}{{stroke-dashoffset:{v:.1f}}}" for tk, v in line_frames)
    css.append(f"@keyframes dash{{{dash_body}}}")
    op_frames = [(0, 1), (HOLD_END, 1), (FADE_END, 0), (FADE_END + 0.05, 0), (FADE_END + 0.1, 1), (T, 1)]
    css.append("@keyframes lineop{" + "".join(f"{pct(tk)}{{opacity:{v}}}" for tk, v in op_frames) + "}")
    css.append(".lit{stroke-dasharray:%d %d;animation-name:dash,lineop}" % (L, L + 4))
    body.append(f'<path class="lit anim" d="M{XA} {LY}H{XB}" stroke="url(#litg)" stroke-width="7" filter="url(#blur)" opacity="{p["glow_op"]}" style="stroke-dashoffset:0"/>')
    body.append(f'<path class="lit anim" d="M{XA} {LY}H{XB}" stroke="url(#litg)" stroke-width="2.5" style="stroke-dashoffset:0"/>')

    # ---- pulse head ----------------------------------------------------------------------
    hx = "".join(f"{pct(tk)}{{transform:translateX({xk:.1f}px)}}" for tk, xk in KEYS)
    hx += f"{pct(T)}{{transform:translateX({XB}px)}}"
    css.append(f"@keyframes hx{{{hx}}}")
    ho = [(0, 0), (T_START - 0.01, 0), (T_START + 0.15, 1), (T_END - 0.2, 1), (T_END + 0.1, 0), (T, 0)]
    css.append("@keyframes ho{" + "".join(f"{pct(tk)}{{opacity:{v}}}" for tk, v in ho) + "}")
    body.append(
        f'<g class="anim" style="animation-name:hx,ho;opacity:0">'
        f'<circle cx="0" cy="{LY}" r="9" fill="{p["head"]}" opacity=".55" filter="url(#soft)"/>'
        f'<circle cx="0" cy="{LY}" r="4" fill="{p["head"]}"/></g>'
    )

    # ---- checkpoints ---------------------------------------------------------------------
    k = 0
    for c in checkpoints():
        tc = time_at(c)
        d = f"M{c} {LY - 6.5}L{c + 6.5} {LY}L{c} {LY + 6.5}L{c - 6.5} {LY}Z"
        body.append(f'<path d="{d}" fill="{p["bg"]}" stroke="{p["human"]}" stroke-opacity=".55" stroke-width="1.5" stroke-linejoin="round"/>')
        css.append(fade_keys(f"cf{k}", tc, 0, 1, ramp=0.08))
        body.append(f'<path class="anim" style="animation-name:cf{k}" d="{d}" fill="{p["human"]}"/>')
        css.append(flash_keys(f"cx{k}", tc, scale=2.6))
        body.append(f'<path class="anim pop" style="animation-name:cx{k};opacity:0" d="{d}" fill="none" stroke="{p["human"]}" stroke-width="1.2"/>')
        k += 1

    # ---- stages --------------------------------------------------------------------------
    for (n, name, out, phase, built), x in zip(STAGES, XS):
        col = ph[phase]
        tn = time_at(x)
        num_d, _ = g.text(F600, str(n), 17, x, LY + 6, "middle", attrs=f'fill="{p["num_dim"]}"')
        num_l, _ = g.text(F600, str(n), 17, x, LY + 6, "middle", attrs=f'fill="{p["num_lit"]}"')
        if built:
            body.append(f'<circle cx="{x}" cy="{LY}" r="19" fill="{p["node_fill"]}" stroke="{col}" stroke-opacity=".55" stroke-width="1.5"/>')
            body.append(num_d)
            css.append(fade_keys(f"n{n}", tn, 0, 1, ramp=0.25))
            body.append(
                f'<g class="anim" style="animation-name:n{n}">'
                f'<circle cx="{x}" cy="{LY}" r="29" fill="{col}" opacity="{p["halo_op"]}"/>'
                f'<circle cx="{x}" cy="{LY}" r="19" fill="{col}"/>{num_l}</g>'
            )
        else:
            body.append(f'<circle cx="{x}" cy="{LY}" r="19" fill="{p["bg"]}" stroke="{p["muted"]}" stroke-opacity=".7" stroke-width="1.5" stroke-dasharray="3.5 4"/>')
            body.append(num_d)
            css.append(fade_keys(f"n{n}", tn, 0, 1, ramp=0.25))
            body.append(f'<circle class="anim" style="animation-name:n{n}" cx="{x}" cy="{LY}" r="19" fill="none" stroke="{col}" stroke-width="1.5" stroke-dasharray="3.5 4"/>')
        css.append(flash_keys(f"nx{n}", tn, scale=1.9, dur=0.75, peak=0.8))
        body.append(f'<circle class="anim pop" style="animation-name:nx{n};opacity:0" cx="{x}" cy="{LY}" r="19" fill="none" stroke="{col}" stroke-width="2"/>')

        css.append(fade_keys(f"l{n}", tn, 0.42, 1, ramp=0.3))
        t1, _ = g.text(F500, name, 18, x, LY + 48, "middle", attrs=f'fill="{p["title"]}"')
        if built:
            t2, _ = g.text(MONO, out, 12.5, x, LY + 71, "middle", attrs=f'fill="{col}"')
        else:
            t2, _ = g.text(F400I, out, 15, x, LY + 71, "middle", attrs=f'fill="{p["muted"]}"')
        body.append(f'<g class="anim" style="animation-name:l{n}">{t1}{t2}</g>')

    # ---- legend --------------------------------------------------------------------------
    ly = 410
    txt1 = "Each agent stops for you twice: before it starts and before it hands off"
    txt2 = "planned"
    w1 = F400.width(txt1, 15)
    w2 = F400.width(txt2, 15)
    total = 14 + 10 + w1 + 34 + 16 + 10 + w2
    x = CX - total / 2
    cy = ly - 5
    body.append(f'<path d="M{x + 7} {cy - 6.5}L{x + 13.5} {cy}L{x + 7} {cy + 6.5}L{x + 0.5} {cy}Z" fill="{p["human"]}"/>')
    t, _ = g.text(F400, txt1, 15, x + 24, ly, attrs=f'fill="{p["sub"]}"')
    body.append(t)
    x2 = x + 24 + w1 + 34
    body.append(f'<circle cx="{x2 + 8}" cy="{cy}" r="7.5" fill="none" stroke="{p["muted"]}" stroke-width="1.4" stroke-dasharray="2.6 3"/>')
    t, _ = g.text(F400, txt2, 15, x2 + 26, ly, attrs=f'fill="{p["sub"]}"')
    body.append(t)

    border = f'<rect x=".5" y=".5" width="{W - 1}" height="{H - 1}" rx="21.5" fill="none" stroke="{p["border"]}" stroke-opacity="{p["border_op"]}"/>'
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t d">'
        f'<title id="t">DataScientist Agents</title>'
        f'<desc id="d">Claude Code agents for every stage of a data science engagement. Eight stages in order: '
        f'1 Screening (brief.json), 2 Formulation (formulation.json), 3 Explainer (explainer.html), 4 Connector (connections.json), '
        f'5 EDA (eda.html), 6 ML solution (planned), 7 Decisive (decision.md), 8 DAG (dag.html). '
        f'Each agent stops for you twice: before it starts and before it hands off.</desc>'
        f'<style>{"".join(css)}</style>'
        f'<defs>{"".join(defs)}{g.defs_xml()}</defs>'
        f'<g clip-path="url(#card)">{"".join(body)}</g>{border}</svg>'
    )
    return svg


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for mode, pal in (("dark", DARK), ("light", LIGHT)):
        path = os.path.join(out, f"banner-{mode}.svg")
        with open(path, "w") as f:
            f.write(build(pal, mode))
        print(path, os.path.getsize(path) // 1024, "KB")
    print("pulse reaches the end at", round(T_END, 2), "s of", T)
