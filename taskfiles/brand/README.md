# Brand

- `brand:icons`, `brand:social` and `brand:check` write and verify web icons and share images. Pillow comes from
  each script's inline metadata, so no project dependency is needed.
- No logo, colour, font or text is built in. Give them as arguments or in `crepidoma.toml`; an argument wins. A
  path argument is relative to the current folder, a configured path to the repository root.
- Outputs stay inside the repository, never replace an input, and replace an existing file only with `--force`.
  A source smaller than an output needs `--upscale`.

## Settings

```toml
[brand]                      # brand:icons
source = "art/mark.png"      # required; raster, not SVG
out = "web/public"           # required
background = "#000000"       # required for apple and maskable icons of a transparent source
padding = 0                  # share of each side kept clear
ico_sizes = [16, 32, 48]     # an empty list skips a group
favicon_sizes = [48, 96]
apple_sizes = [180]
app_sizes = [192, 512]
maskable_sizes = [192, 512]

[brand.social]               # brand:social
title = "..."                # required, usually passed as --title
out = "web/public/share.png" # required; .png, .jpg or .jpeg
font = "art/title.ttf"       # required; it must cover every character of the title
color = "#ffffff"            # required, text colour
background = "#000000"       # this or image
image = "art/backdrop.png"   # scaled and cropped to cover
size = "1200x630"
font_size = 78               # largest size tried; shrinks to a third of it
padding = 0.08
align = "center"             # or left
break_words = false          # true splits a word too wide at the smallest size
quality = 88                 # JPEG only

[brand.check]                # brand:check
dir = "web/dist"             # required
site_url = "https://example.com/" # maps full URLs, such as og:image, into dir
max_share_kb = 5120
max_icon_kb = 100            # no limit unless set
```

- Maskable icons keep every visible pixel inside the safe zone, so a full square plate comes out at about 57%
  of the side on the background colour.
- `brand:check` honours `<base href>` and takes `og:image:*` properties from the `og:image` before them.
- `brand:check` reads `.html`, `.htm`, `.webmanifest` and web `manifest.json` files under the folder. It fails
  when no image was checked; URLs outside the folder are counted as skipped.
- Words stay whole while the title shrinks. Chinese or Japanese text without spaces counts as one word, so a
  long run of it needs `--break-words`.
- Outputs are replaced as a set: on a failure the previous files are put back and the blocker is named.
- Text that needs right-to-left or complex shaping depends on the Pillow build; look at the result.

## Contents

<!-- contents:start -->

- [`Taskfile.yml`](Taskfile.yml) - Task namespace with 3 tasks.

<!-- contents:end -->
