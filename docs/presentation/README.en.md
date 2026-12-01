# argos-presentation

[한국어](README.md) · **English**

Slides for the Argos presentation and the documents prepared for its Q&A defense.

| Path | Contents |
| --- | --- |
| [index.html](index.html) | 19 slides. A single file with no external dependencies |
| [qa-defense/](qa-defense/00-overview.md) | 8 source-code analysis documents, one per component. Start at `00-overview.md` |

## Viewing the slides

Open `index.html` in a browser.

| Key | Action |
| --- | --- |
| `→` `Space` `Enter`, click the right side of the screen | Next slide |
| `←` `Backspace`, click the left side of the screen | Previous slide |
| `Home` / `End` | First / last |
| `P` | Print (saving as PDF puts one slide per page) |

Add a number to the end of the address, such as `#7`, to start on that slide. Colors follow the system's light/dark mode.

## Basis

Written from reading commit `83db76c` of the Argos repository and the 2026-10-12 working trees of the
separate repositories (`argos-pi`, `argos-ios`, `argos-stm32`, `argos-osrm`). It is a read-only analysis of the
source: no tests were run, no Pi or database was accessed, and nothing was compared against running
containers.

The code links in the `qa-defense/` documents (`../../mac-server/...`, `../../argos-pi/...`) open when this
folder sits directly under the Argos project root (`Argos/argos-presentation/`).

The numbers on the slides are taken from the `qa-defense/` documents. When the code changes, fix the documents first, then update the slides.
