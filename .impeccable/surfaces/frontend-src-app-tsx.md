---
version: 1
slug: "frontend-src-app-tsx"
primary_target: "frontend/src/App.tsx"
related_targets: []
---

Scope: the ViewFlare web interface shell (navigation, header, theme) and the Overview home with its empty state. Mode: operate.
Audience and job: a creator running several channels checks, several times a day, how every channel and recent video is doing.
Constraints: read-only product; numbers can be late (Studio data arrives 1-2 days late); no real data yet, nothing invented.

## Direction contract

THESIS: Today's performance is set as a festival bill: the videos with momentum get headliner billing, the rest step down in tiers. It refuses the category default of identical stat cards led by one big number.

OWN-WORLD: The festival lineup poster. Light: marigold shell rail with poster-ink text on a cool paper ground. Dark: poster-ink ground, the rail a deeper ink, marigold kept for brand and selection. Big Shoulders Display sets only billing names and page titles; Hanken Grotesk sets every control, label and number, with tabular figures. State colours: vermilion for errors, amber for late data, teal for rising.

STORY: The creator sees which channels are on the bill and whether the API answers; with nothing booked, they learn that a channel groups accounts and where to add one.

FIRST VIEWPORT: Left rail with brand, Overview, Videos, Comments, Inbox, Settings and the theme switch; a header with the page title and API status; the main area holds the bill, headliner tier first. Empty: an unbilled poster frame whose primary action is "Add a channel".

FORM: Festival lineup poster, candidate 7 of 7, seed:29445b1ca8e09bda.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
