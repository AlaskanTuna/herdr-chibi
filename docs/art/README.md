# Cover and Cast Artwork

The cover pairs a generated pixel-art landscape with real character sprites. The lake in the banner is promotional artwork. See the desktop screenshots for the five scenes that ship in Chibi.

- [Lake](lake.png) is an original AI-generated sunset made for this project. [Banner](banner.html) places five existing sprites over it. An inline SVG sets the layered wordmark and caption. Edit the typography here without regenerating the artwork.
- [Cast](cast.html) builds the portraits and pose key from the sidebar's own assets. The stills use the same pixels as the desktop. The two rows are a roster, not a ten-character sidebar mode.
- The title uses [Jersey 10](https://github.com/google/fonts/tree/main/ofl/jersey10) and the labels use [Figtree](https://github.com/erikdkennedy/figtree). Keep the [Jersey](Jersey-OFL.txt) and [Figtree](OFL.txt) licenses with their embedded font data. These fonts stay in the documentation.

## Render the Artwork

Install Python Playwright and its Chromium browser in a development environment. Run `python3 docs/art/render.py` from the repo. Set `CHROMIUM` to an executable path to use an existing browser. The static PNG exports need no browser scripts, web fonts or animation on GitHub.

## Recreate the Desktop Scenarios

Use a disposable Linux home with no credentials, account integrations or existing terminals. Install Chibi into it. Set fixture variables to absolute paths before starting a new Herdr desktop process. Use a demo project and synthetic terminal output. Check each image for identifying information before sharing.

| Image | Scene and Fixture | Desktop Action |
| --- | --- | --- |
| Split Review | Late Night, `chibi-ui/t5-two.json` | Open two tabs and use `herdr-app do chibi-tabs.plus` to split the active tab |
| Tab Stats | Night, `chibi-ui/t5-hot.json` and `chibi-rest/stats-board.json` | Set the example tab name to Upload Retry and run `herdr-app do chibi-tabs.stats` |
| Rest | Dawn, `chibi-ui/five.json` and `chibi-rest/rest-day.json` | Run `herdr-app do chibi-tabs.rest` |
| Stretch | Night, `chibi-ui/five.json` and `chibi-rest/rest-prompt.json` | Let the reminder appear |
| Limit | Sunset, `chibi-ui/limit.json` | Keep the sidebar and the quota panel visible |

The fixture root is `tests/fixtures`. Use `CHIBI_FIXTURE` for the sidebar, `CHIBI_STATS_FIXTURE` for stats and `CHIBI_REST_FIXTURE` for breaks. The examples trim the lists, use a synthetic clock setting and suppress overlapping wind-down notices where needed. Run `herdr-app shot example.png` in the demo session. End the isolated session when finished.
