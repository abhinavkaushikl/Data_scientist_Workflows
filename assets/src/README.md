# README artwork

The banner (`../banner-dark.svg`, `../banner-light.svg`) and footer (`../footer-dark.svg`, `../footer-light.svg`) are generated, so the text in them is drawn as outlines and looks the same on every machine. Don't edit the SVGs by hand: change the script and run it again.

## When to regenerate

- A stage changes: its name, its output, or stage 6 gets built. Edit `STAGES` near the top of `make_banner.py`. The last field in each entry is `built`: set it to `True` and the stage gets a solid node and its two checkpoint diamonds.
- The title or tagline changes: edit the `g.text(...)` lines in `build()`.

## How

```bash
cd assets/src
npm install                                   # the two fonts: Fraunces and JetBrains Mono
python3 -m pip install fonttools brotli uharfbuzz
python3 make_banner.py                        # writes ../banner-dark.svg and ../banner-light.svg
python3 make_footer.py                        # writes ../footer-dark.svg and ../footer-light.svg
```

The banner runs one animation: a pulse travels the pipeline, pausing at each checkpoint diamond, then the whole line rests lit for a moment and loops. With reduced motion turned on, it shows the finished, fully lit state.

The screenshots in `../screens/` are taken from the worked grocery example's reports, in light and dark themes, at 1600 × 1000.
