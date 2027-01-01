# Hexodus brand guide

This folder holds the logo of Hexodus: the files for every use, the colors, and the rules for using them.
Every logo file here is final artwork. Use it as it is, and never draw it again.

## The logo

![The parts of the mark](guide/anatomy.svg)

The logo has two parts.

- **The mark** is a regular hexagon that stands on a point, drawn as a band, with an arrow that begins at its center and
  leaves it up and to the right. The hexagon is the "hex" of the name: six sides for six legs. The arrow that leaves is
  the "exodus". The band is open where the arrow passes, and the arrow is exactly as thick as the band. The hexagon is
  black and the arrow is orange; on black the hexagon is white.
- **The name** is the word "hexodus" in lower case, set in Montserrat Bold. In every logo file the letters are outlines,
  so no font is needed to show them.

## Which logo to use

| Logo | Preview | Use it for |
| --- | --- | --- |
| Horizontal lockup | <img src="logo/with-background/on-white/svg/hexodus-lockup-color-on-white.svg" alt="horizontal lockup" width="300"> | The default: the top of a README, a site header, slides, documents, wherever there is more width than height |
| Stacked lockup | <img src="logo/with-background/on-white/svg/hexodus-lockup-stacked-color-on-white.svg" alt="stacked lockup" width="170"> | Square or tall places: a title slide, a poster, a sticker |
| Mark | <img src="logo/with-background/on-white/svg/hexodus-mark-color-on-white.svg" alt="mark" width="90"> | Small or square places: a browser tab, an app icon, an avatar, and wherever the name already stands beside it |
| Wordmark | <img src="logo/with-background/on-white/svg/hexodus-wordmark-color-on-white.svg" alt="wordmark" width="220"> | Only where the mark is already in sight, such as a footer under a large mark |

A lockup is a fixed arrangement of the mark and the name. Never put one together yourself: use the files.

Each of the four comes in four versions with nothing behind it, so that the background shows through:

- **color-on-light**: black hexagon, orange arrow, black name. For white and light backgrounds.
- **color-on-dark**: white hexagon, a lighter orange arrow, white name. For black and dark backgrounds.
- **black**: all black. For printing in one color, engraving, and light backgrounds where the orange does not show.
- **white**: all white. For dark or colored backgrounds and photographs.

And in four versions with the background built in, under `logo/with-background/`: the color version and the all-black one
on white, the color version and the all-white one on black. Take these where you cannot choose the background yourself, or
where the same picture must be readable in a light and in a dark interface. They carry the clear space described below.

## Clear space and smallest size

The unit of measure is **b**, the thickness of the hexagon's band: about one seventh of the hexagon's height. Keep at
least **2 b** of empty space on every side of the mark or of a lockup. No text, no other logo and no edge of a card or
screen comes closer.

![Clear space: twice the thickness of the band on every side](guide/clear-space.svg)

| Artwork | Smallest on a screen | Smallest in print |
| --- | --- | --- |
| Mark, in color | 16 px high | 5 mm high |
| Mark, all black or all white | 32 px high | 10 mm high |
| Horizontal lockup | 24 px high (about 100 px wide) | 30 mm wide |
| Stacked lockup | 64 px wide | 20 mm wide |

Below 32 px the gap between an arrow and a hexagon of the same color closes, so the one-color mark needs more room than
the color one.

## Colors

![The colors](colors/palette.png)

| Color | Hex | RGB | Against white | Against the black |
| --- | --- | --- | --- | --- |
| Black | `#16181d` | 22, 24, 29 | 17.76:1 | 1:1 |
| Orange | `#f76707` | 247, 103, 7 | 3.04:1 | 5.83:1 |
| Orange on dark | `#ff922b` | 255, 146, 43 | 2.23:1 | 7.95:1 |
| White | `#ffffff` | 255, 255, 255 | 1:1 | 17.76:1 |

The numbers are contrast ratios as WCAG 2 counts them. Text needs 4.5:1, and 3:1 from 24 px up.
The same values are in [colors/tokens.json](colors/tokens.json) and [colors/tokens.css](colors/tokens.css).

- **Orange belongs to the arrow.** In the logo nothing else is orange, and the arrow is never another color except in the
  all-black and all-white versions.
- **On black, use the lighter orange** `#ff922b`. The files named color-on-dark already do.
- **Orange is not a color for small text on white**: its contrast there is 3:1. Use it for large headings, lines and
  marks, and write small text in the black.
- The black is not pure black. Use `#16181d` where a black background is meant to match the logo files.

## Typeface

The name is set in [Montserrat](https://github.com/JulietaUla/Montserrat) Bold, with the letters one hundredth of the type
size closer together than the typeface sets them. Montserrat is free, under the SIL Open Font License 1.1. The typeface
is not in this folder: the logo files hold the letters as outlines, in [source/name.svg](source/name.svg).

Never type the name in another typeface next to the mark, and never type it in place of the wordmark: use a logo file.
In running text the name is written Hexodus.

## Backgrounds

- The color versions go on white and light backgrounds (color-on-light) or on black and dark ones (color-on-dark).
- On any other color, on a photograph or on a gradient, use the all-white or the all-black version, whichever stands out
  more, and keep the area behind the logo calm.
- App icons, avatars and link previews carry the mark on a square of the black, in white and orange. Do not use the mark
  with nothing behind it as an avatar: in a dark interface its black hexagon disappears.

## Do and do not

Do:

| ![The color version on white](guide/do-color-on-white.svg) | ![The color-on-dark version on black](guide/do-color-on-black.svg) | ![The white version on a color](guide/do-white-on-color.svg) | ![The black version on light gray](guide/do-black-on-light.svg) |
| --- | --- | --- | --- |
| The color version on white | The color-on-dark version on black | The white version on a color | The black version on a light tint |

Do not:

| ![Stretched](guide/dont-stretch.svg) | ![In other colors](guide/dont-recolor.svg) | ![Colors swapped](guide/dont-swap-colors.svg) | ![Turned](guide/dont-rotate.svg) |
| --- | --- | --- | --- |
| Stretch or squash it | Give it other colors | Swap the two colors | Turn or tilt it |
| ![With an outline](guide/dont-outline.svg) | ![With a shadow](guide/dont-shadow.svg) | ![Parts moved](guide/dont-rearrange.svg) | ![Hard to see](guide/dont-low-contrast.svg) |
| Add an outline | Add a shadow, a glow or another effect | Move or resize the parts | Put it where it does not stand out |
| ![Another typeface](guide/dont-other-font.svg) | ![Crowded](guide/dont-crowd.svg) | | |
| Type the name in another typeface or case | Crowd it inside its clear space | | |

## The files

Every logo comes as SVG, which stays sharp at any size and is the one to take wherever it is accepted, and as PNG.
The end of a PNG's name is its size: `-64.png` is 64 x 64 px, and `-800w.png` is 800 px wide.

```
brand/
|-- README.md                   this guide
|-- logo/
|   |-- mark/                   the hexagon and arrow alone, in a square; PNG from 16 to 1024 px
|   |-- lockup/horizontal/      the mark with the name beside it (the default); PNG 400, 800 and 1600 px wide
|   |-- lockup/stacked/         the mark with the name under it; PNG 400, 800 and 1600 px wide
|   |-- wordmark/               the name alone; PNG 400 and 800 px wide
|   `-- with-background/
|       |-- on-white/           the color and the all-black version on white
|       `-- on-black/           the color and the all-white version on black
|-- icons/
|   |-- favicon/                favicon.svg (black on a light tab, white on a dark one), favicon-on-black.svg,
|   |                           favicon.ico (16, 32, 48), PNGs
|   |-- app/                    apple-touch-icon (180), android-chrome 192 and 512, maskable 192 and 512, and their SVGs
|   |-- avatar/                 the mark on a square of the black: SVG, PNG 72, 512 and 1024 px
|   `-- social/                 link preview 1200 x 630 and GitHub social preview 1280 x 640
|-- colors/                     palette.svg, palette.png, tokens.json, tokens.css
|-- guide/                      the pictures of this guide
`-- source/name.svg             the name as outlines, from which the files are made
```

Inside `mark/`, `lockup/` and `wordmark/` the files lie in `svg/<version>/` and `png/<version>/`, where the version is
`color-on-light`, `color-on-dark`, `black` or `white`.

| I need... | Take |
| --- | --- |
| The logo at the top of a README or on a web page | `logo/lockup/horizontal/svg/color-on-light/`, and `color-on-dark/` for dark mode |
| One picture that reads in light and in dark mode | `logo/with-background/on-white/` or `on-black/` |
| The logo with nothing behind it | any file under `logo/mark/`, `logo/lockup/` or `logo/wordmark/` |
| The logo on a black background | `logo/with-background/on-black/`, `...-color-on-black` |
| All white on black | `logo/with-background/on-black/`, `...-white-on-black` |
| All black with nothing behind it | `svg/black/` or `png/black/` of the mark, a lockup or the wordmark |
| Only the mark, without the name | `logo/mark/` |
| The mark with the name | `logo/lockup/horizontal/` or `logo/lockup/stacked/` |
| The icon of a browser tab | `icons/favicon/favicon.svg`, with `icons/favicon/favicon.ico` for browsers that do not take SVG |
| The icon of a browser tab, on a site that forbids inline styles | `icons/favicon/favicon-on-black.svg` |
| The icon on an iPhone or iPad home screen | `icons/app/apple-touch-icon.png` |
| The icons of a web app manifest | `icons/app/android-chrome-192.png` and `-512.png`; `maskable-192.png` and `-512.png` with `"purpose": "maskable"` |
| An avatar | `icons/avatar/hexodus-avatar-512.png` or `-1024.png`: it stays whole when it is cut to a circle |
| The picture of a link preview | `icons/social/open-graph-1200x630.png` |
| The social preview of the repository on GitHub | `icons/social/github-social-preview-1280x640.png` |
| Printing in one color, engraving, embroidery | `svg/black/` or `svg/white/` |
| The colors in code | `colors/tokens.css` or `colors/tokens.json` |

The icons of a browser tab, in HTML:

```html
<link rel="icon" href="/favicon.ico" sizes="48x48" />
<link rel="icon" href="/favicon.svg" type="image/svg+xml" />
<link rel="apple-touch-icon" href="/apple-touch-icon.png" />
```

`favicon.svg` changes with the browser's light or dark mode through a style inside the file. A site whose Content Security
Policy forbids inline styles shows that file all black. Such a site takes `favicon-on-black.svg`: the mark in white and
orange on a rounded square of the black, which shows on a light tab and on a dark one. The `.ico` and the PNGs beside it
are that picture too.

## Where this project uses them

- The top of [README.md](../README.md) shows the horizontal lockup: color-on-light, and color-on-dark for readers in dark
  mode.
- The page that the robot serves has the mark on a square of the black as the icon of its browser tab and of the
  installed app. The page forbids inline styles, so its tab takes `favicon-on-black.svg`. Those files lie in
  `page/public/` and are made together with this folder.
- The social preview of the repository on GitHub is set by hand, in the settings of the repository, from
  `icons/social/github-social-preview-1280x640.png`.

## How the files are made

`npm run brand` in `page/` writes every file of this folder except this guide and `source/name.svg`, and the icons in
`page/public/`. The program is `page/tools/brand.ts`: it holds the measures of the mark and the colors. After a change
there, run it and look at the pictures before you keep them.
