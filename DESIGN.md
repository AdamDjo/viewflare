---
name: ViewFlare
description: One read-only dashboard for every channel, in the colours and lettering of a festival poster.
colors:
  marigold: "oklch(0.845 0.155 82)"
  marigold-deep: "oklch(0.785 0.15 78)"
  marigold-edge: "oklch(0.75 0.13 76)"
  marigold-lit: "oklch(0.88 0.13 84)"
  poster-ink: "oklch(0.22 0.03 265)"
  poster-ink-press: "oklch(0.24 0.035 265)"
  ink-ring: "oklch(0.42 0.09 265)"
  cool-paper: "oklch(0.975 0.006 250)"
  paper-sheet: "oklch(0.995 0.003 250)"
  paper-wash: "oklch(0.935 0.01 255)"
  paper-muted: "oklch(0.945 0.008 252)"
  faded-ink: "oklch(0.46 0.03 262)"
  paper-rule: "oklch(0.885 0.012 255)"
  paper-input: "oklch(0.86 0.014 255)"
  night-ink: "oklch(0.17 0.01 265)"
  night-rail: "oklch(0.135 0.01 265)"
  night-marigold: "oklch(0.27 0.05 82)"
  night-sheet: "oklch(0.205 0.01 265)"
  night-muted: "oklch(0.235 0.01 265)"
  night-wash: "oklch(0.25 0.01 265)"
  night-rule: "oklch(0.3 0.01 265)"
  night-input: "oklch(0.34 0.01 265)"
  moonlit-paper: "oklch(0.95 0.008 250)"
  dim-moon: "oklch(0.73 0.03 255)"
  ink-on-marigold: "oklch(0.2 0.01 265)"
  vermilion: "oklch(0.56 0.2 32)"
  vermilion-night: "oklch(0.68 0.19 32)"
  amber: "oklch(0.55 0.13 62)"
  amber-night: "oklch(0.8 0.13 70)"
  teal: "oklch(0.52 0.1 185)"
  teal-night: "oklch(0.76 0.11 185)"
  published: "oklch(0.55 0.15 148)"
  published-night: "oklch(0.7 0.16 148)"
  scheduled: "oklch(0.62 0.18 48)"
  scheduled-night: "oklch(0.73 0.17 50)"
typography:
  display:
    fontFamily: "Big Shoulders Display Variable, Arial Narrow, sans-serif"
    fontSize: "4.5rem"
    fontWeight: 800
    lineHeight: 0.9
  headline:
    fontFamily: "Big Shoulders Display Variable, Arial Narrow, sans-serif"
    fontSize: "1.875rem"
    fontWeight: 800
    lineHeight: 1
  wordmark:
    fontFamily: "Big Shoulders Display Variable, Arial Narrow, sans-serif"
    fontSize: "1.5rem"
    fontWeight: 800
    lineHeight: 1
  title:
    fontFamily: "Hanken Grotesk Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.125rem"
    fontWeight: 600
    lineHeight: 1.55
  body:
    fontFamily: "Hanken Grotesk Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.5
    fontFeature: "\"ss01\""
  label:
    fontFamily: "Hanken Grotesk Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 500
    lineHeight: 1.43
    fontFeature: "\"ss01\", \"tnum\""
rounded:
  sm: "0.225rem"
  md: "0.3rem"
  lg: "0.375rem"
  full: "9999px"
spacing:
  xs: "0.5rem"
  sm: "0.75rem"
  md: "1rem"
  lg: "1.5rem"
  xl: "2.5rem"
components:
  button-primary:
    backgroundColor: "{colors.poster-ink-press}"
    textColor: "{colors.cool-paper}"
    typography: "{typography.label}"
    rounded: "{rounded.lg}"
    padding: "0 0.625rem"
    height: "2.25rem"
  button-primary-dark:
    backgroundColor: "{colors.marigold}"
    textColor: "{colors.ink-on-marigold}"
    typography: "{typography.label}"
    rounded: "{rounded.lg}"
    padding: "0 0.625rem"
    height: "2.25rem"
  button-outline:
    backgroundColor: "{colors.cool-paper}"
    textColor: "{colors.poster-ink}"
    typography: "{typography.label}"
    rounded: "{rounded.lg}"
    padding: "0 0.625rem"
    height: "2rem"
  poster-frame:
    textColor: "{colors.poster-ink}"
    rounded: "{rounded.sm}"
    padding: "{spacing.xl}"
  rail:
    backgroundColor: "{colors.marigold}"
    textColor: "{colors.poster-ink}"
    width: "16rem"
  rail-dark:
    backgroundColor: "{colors.night-rail}"
    textColor: "{colors.moonlit-paper}"
    width: "16rem"
  nav-item-active:
    backgroundColor: "{colors.marigold-deep}"
    textColor: "{colors.poster-ink}"
    typography: "{typography.label}"
    rounded: "{rounded.md}"
    height: "2rem"
  nav-item-active-dark:
    backgroundColor: "{colors.night-marigold}"
    textColor: "{colors.marigold-lit}"
    typography: "{typography.label}"
    rounded: "{rounded.md}"
    height: "2rem"
  status-dot-online:
    backgroundColor: "{colors.teal}"
    rounded: "{rounded.full}"
    size: "0.5rem"
  status-dot-offline:
    backgroundColor: "{colors.vermilion}"
    rounded: "{rounded.full}"
    size: "0.5rem"
---

# Design System: ViewFlare

## Overview

**Creative North Star: "The Festival Bill"**

ViewFlare is a working tool in operate mode, printed like a festival poster: its inks, its tall condensed page titles and its flat surfaces. The content itself stays quiet: the figures, then one card per channel, those needing attention on top. There are no rows of identical stat cards led by one big number.

The palette is printed matter. In light, a marigold rail runs down a cool paper ground with poster-ink text. In dark, the ground turns to near-neutral ink and marigold survives as the brand, the primary action and the selection. A tall condensed display face sets only titles; a quiet grotesque sets every control, label and number. Surfaces stay flat, except the offset figure cards (see Elevation). Depth comes from rules, never from blur.

Data honesty is part of the look: state colours mean one thing each, and every status carries its words next to its colour.

**Key Characteristics:**
- What needs attention comes first; lists are rows on 1px rules, not cards.
- Two faces with strict jobs: condensed display for titles, grotesque for everything operable.
- A marigold rail (light) or ink rail (dark) beside a flat paper or ink ground.
- 1px rules everywhere; one heavy 2px ink poster frame on the empty first screen.
- Three state colours, always paired with a text label.

## Colors

Printed poster stock: cool paper, poster ink and a single marigold, with three reserved state inks.

### Primary
- **Marigold** (marigold): the brand. The light rail's ground, the dark theme's primary action, focus ring and text selection in both themes. **Marigold Deep** and **Marigold Edge** are the light rail's hover/active fill and its border; **Night Marigold** (a dark marigold tint) fills the active and hovered item on the dark rail, with **Marigold Lit** as its label.
- **Poster Ink** (poster-ink, poster-ink-press): text in light, the brand mark on the light rail, and the light primary button. **Ink Ring** is the light focus ring.

### Tertiary (state inks)
- **Vermilion** (vermilion / vermilion-night): errors and an offline API. Nothing else.
- **Amber** (amber / amber-night): late data only, such as Studio metrics that arrive one to two days behind.
- **Teal** (teal / teal-night): rising, and an online API.
- **Published** green and **Scheduled** orange: the edge of a release on the calendar, and nothing else.

### Neutral
- **Cool Paper** (cool-paper): the light ground. **Paper Sheet** lifts cards and popovers one step; **Paper Wash** and **Paper Muted** fill secondary and hover surfaces.
- **Faded Ink** (faded-ink): secondary text in light.
- **Paper Rule** / **Paper Input** (paper-rule, paper-input): 1px rules and field strokes in light.
- **Night Ink** (night-ink): the dark ground, chroma 0.01. **Night Rail** is the darker rail; **Night Sheet**, **Night Muted** and **Night Wash** step surfaces up.
- **Moonlit Paper** / **Dim Moon** (moonlit-paper, dim-moon): primary and secondary text in dark.
- **Night Rule** / **Night Input** (night-rule, night-input): rules and field strokes in dark.
- **Ink on Marigold** (ink-on-marigold): text on any marigold fill.

### Named Rules
**The One Marigold Rule.** Marigold is the only brand colour. In light it is the rail; in dark it is the primary action and selection. It never fills content areas.

**The One Accent Rule.** Marigold is the default accent, and the Appearance menu can swap it for Ocean, Sage or Slate (the quiet, neutral one). A palette changes the accent only: the rail in light; the primary action, focus ring and selection in dark. Ink, paper, the state inks and the layout never change. Palettes live in `index.css` under `data-palette`, and their swatches in `theme-menu.tsx`.

**The Reserved Inks Rule.** Vermilion means error, amber means late, teal means rising. A state colour never decorates, and it never appears without its text label.

## Typography

**Display Font:** Big Shoulders Display Variable (with Arial Narrow)
**Body Font:** Hanken Grotesk Variable (with ui-sans-serif, system-ui)

Both are self-hosted through @fontsource.

**Character:** a tall, condensed poster face for titles, set against a calm grotesque that does the work. The display face is always uppercase at weight 800; the grotesque runs stylistic set ss01 throughout.

### Hierarchy
- **Display** (800, 3rem to 4.5rem by breakpoint, line-height 0.9, uppercase): the poster's headline, such as the title of the empty Overview.
- **Headline** (800, 1.875rem, line-height 1, uppercase): the page title in the header.
- **Wordmark** (800, 1.5rem, uppercase): "ViewFlare" beside the brand mark.
- **Title** (Hanken 600, 1.125rem): headings of plain panels and messages.
- **Body** (Hanken 400, 1rem, line-height 1.5): explanations, held to 60ch.
- **Label** (Hanken 500, 0.875rem): buttons, navigation, status lines, in sentence case.

### Named Rules
**The Titles-Only Rule.** Big Shoulders sets page titles, the empty-state headline and the wordmark. Nothing operable: no buttons, labels, menus or numbers in tables.

**The Plain Titles Option.** The Appearance menu can set titles to Plain: Hanken Grotesk at 700, sentence case, -0.02em tracking, for a calmer tool look. The wordmark stays a poster in every mode (`data-wordmark`).

**The Tabular Figures Rule.** Every number is set in Hanken Grotesk with tabular figures (tnum), so columns and live counters never jitter.

## Layout

A left rail plus a content inset. The rail is 16rem wide on desktop, collapses to a 3rem icon strip, and becomes an 18rem slide-over sheet on mobile. The header is sticky and slim, separated by a 1px bottom rule, and holds one row in the content's column: title and filter. The rail toggle sits in the rail beside the wordmark (at the end of the title line on a phone).

Content padding steps with the viewport: 1rem, 1.5rem from 640px, 2.5rem from 1024px. Overview and channel pages are a centred column at an 80rem maximum, Videos at 72rem; Settings and plain panels stay at 48rem. Breakpoints are Tailwind's defaults (640, 768, 1024px).

## Elevation & Depth

Flat by design. No shadows mark rest, hover or focus on any custom surface; depth comes from tonal steps (paper to sheet, ink to night sheet), 1px rules, and the 2px ink frame. Vendored menus and tooltips keep their stock primitive styling.

### Named Rules
**The Printed-Flat Rule.** Surfaces are ink on paper. Separate with a rule or a tonal step, never with a shadow, a glow or a frosted layer.

**The one exception, the offset card** (`Card offset` in `ui/card.tsx`): a 2px ink frame with a hard `--pop` offset behind it, never a fixed colour. 6px on channel cards, with the picture in an ink ring and the name in the condensed face; 4px on the figure cards of Overview and a channel page. Gaps around them are at least 24px. A channel card moves 2px into its offset on hover and focus, not with reduced motion. Never on To do or Advice rows, tables, dropdown menus or the filter.

**The family.** Header, menu and containers share the cards' ink: 2px `border-foreground`, the 0.375rem radius, the condensed uppercase face for titles.
- Header: the page title (or the last breadcrumb step) in the display face, large, over a 2px ink rule. The channel button and period control have the ink frame and one height; the selected period is ink fill, never yellow. No offset behind the header.
- Menu: a 2px ink rule on its edge; channel pictures in a thin ink ring. Only the current entry is framed, with a 3px offset: paper on the light rail, `--pop` in dark. Its frame is reserved on every entry so nothing moves. Hover stays light.
- Tabs, primary buttons and the main containers of the Inbox and Settings (`frame` in `index.css`) take the same border, never the offset. If yellow competes with the figures, take it off the frame first, never off the cards.

## Shapes

Gently squared corners from one radius (0.375rem): buttons use it whole, nav items at 0.3rem, and the poster frame at 0.225rem so it reads as a printed edge. The poster frame is the one heavy stroke: a solid 2px border in the text colour, with a matching 2px rule above its footer. Everything else uses 1px rules. The only round shape is the 0.5rem status dot. The brand mark is a rounded square holding three bars that step down in width, the bill in miniature.

## Components

All controls are shadcn/ui primitives used close to stock, re-coloured by the theme tokens. The custom character lives in the page titles, the poster frame and the rail.

### Buttons
- **Shape:** gently squared (0.375rem).
- **Primary:** poster ink on paper in light, marigold with ink text in dark; 2.25rem tall for the main call to action, with a leading icon.
- **Hover / Focus:** fill fades to 80%; a 2px focus outline in the ring colour with 2px offset; a 1px press-down on active.
- **Outline:** paper ground, 1px rule, used for secondary actions such as "Try again".

### Poster Frame (signature)
The empty Overview: 2px ink border, 0.225rem corners, a display headline, the primary action and the read-only promise. Only there.

### Channels and Networks
Channel first, network second. A channel is the brand and groups its YouTube, TikTok and Instagram accounts: there is no page or menu per network. Network is a filter beside the period, on every filtered page (`network=` in the address), offered only when the chosen channel, or all channels that are on, has two networks with data; a phone says All, YT, IG or TT. An unknown network, or one without data, means all. Views of different networks are never added into one figure, "usual" values stay per network, and advice compares a video with the same channel on the same network. A view figure names its network; advice and actions name it once a channel has two with data.

All networks shows each one's figures side by side under its name (a channel card with several takes the whole row), each curve on its own scale. A table mixing networks is sorted by date only: no ranking across networks. Highlights, growth, money, to do, advice and comments come from YouTube: they say "YouTube" beside another network's figures and are left out when another network is chosen. A metric a network does not give is left out; a history too short says so ("Not enough history yet"), never 0.

Settings > Networks switches a network for the whole app, unlike the filter, which only chooses what is looked at. A network that is off is shown nowhere outside Settings and is never called; nothing is deleted. With one left, the filter and the Inbox tabs go. A channel with no network left on says which is off, with the link to Settings.

### Overview
It answers in order: what works, what to fix, why. On top, three cards, never a sum of channels: "What works" (the clearest reliable rise), "Fix first" (the clearest reliable problem, linking the video when one video explains it) and the video of the moment. A card with nothing reliable says so in a few words; the two never contradict each other. Then pill tabs: "Channels" (open first; one card per channel, the whole card opening it, as many columns as fit), "Growth", "To do" (at most three action cards, one primary button) and "Advice" (one per channel, what to fix before what works).

Card rules: not enough data, no conclusion. "Usual" is a median: for a period, that of the channel's earlier full weeks (four at least, scaled to the period). A percentage needs a base of 500 and stops at a doubling; beyond that the two figures are shown. Growth that one video made is said as such ("Mostly one video"). No card for an empty figure; a change is a chip beside its number, or a short quiet reason; a missing figure is small and in words, never a lone dash or a zero. To do holds only what asks for an action. A video that is the message of a top card is not repeated in Advice. A rise that ends in a clear fall says both ("slowing since …") and gets no green chip; a channel without a new video for two weeks says since when. A table column or filter that no listed video can fill is left out until one can.

### Advice
Three parts: the finding, the number against the channel's own usual, and one next step that follows from it (none when nothing honest follows), then the video that proves it. No invented benchmark and no promise. With too little data, say what is missing and, when known, from which day.

### Channel Page
Picture, name in the page-title face and "…" menu, then tabs: "Views" (views with their curve, net subscribers, the video of the moment and the best time), "To do" and "Advice" ("To improve" and "What works"). "Growth" comes second, then "Money". An unknown or archived channel is one quiet sentence with a link to Overview.

### Growth
From thumbnail shown to subscriber, a count against what the channel usually does and a rate against its previous period, long videos and Shorts in their own column, the weakest step said in one sentence and marked "Weakest" in ink. A click rate is compared only on enough clicks in both periods; the click rate of Shorts is shown and never judged; a fall that one video explains names that video, not the channel. The steps are never drawn or worked out as a subtraction: they come from reports with different days. On a channel page it sits beside at most three next steps (shaped like Advice, about the channel as a whole), above views and click rate by traffic source. On Overview, one card per channel in the channel list's order, never by size.

### Money
What the views earn or would earn, long videos and Shorts in their own column: a total, then estimate or revenue, views and RPM with its source in a few words. Only Google's revenue is called real; an estimate is a low-high range, "If monetized" until Google has paid the channel. No RPM, no number: "Set your RPM". Never two currencies added, never a total across channels. Beside it, the two Partner Program tiers as ink progress bars with figures, a month only when recent growth reaches it within a year.

### Inbox
Who is waiting for an answer. Two tabs, Comments and Emails, each with its count (no tabs when only emails apply); one list per tab across channels, newest first, each row naming its channel when all are shown. One empty state per tab, never one per channel. What keeps a list short of complete (off, not set up, no address, an error, a cut list) is one quiet line above it, with the link to Settings. Rows are on 1px rules; "Reply in Studio" is the only link that leaves the app.

### Release Calendar
A view of Videos, beside the list (two links, "List" and "Calendar"), not a menu entry. One month, Monday first, in an ink frame; under 52rem of room, the same month as a list by day. Previous, Today, Next; no period control. Each release: time, network, channel, title, and its views once published (short: "1.2K views"). Published has a solid green 1px edge and opens its page; scheduled has a dashed orange edge, a clock and the word (spoken in the grid), and opens its details, never a dead link. "Close" marks a day where two channels release within 3 hours on one network: a fact, in ink, with no advice. Read-only: nothing is dragged or edited. What is missing is one short line each above the month.

### Filter and Breadcrumb
The header is one row in the content's own column: the title or breadcrumb on the left, the filter on the right, ending on the cards' edge, sticky. The app has one width, 80rem, owned by `App.tsx`; pages set none. The filter has no band and no words: a channel button (avatar, name, chevron; a cross beside it returns to all channels) and a 7d / 28d / 90d segmented control with a quiet selected state (no period on the Inbox). The network menu sits between them. No filter on Settings or a video. On a phone it takes one line under the title.

### Plain Panels
Messages and placeholder pages: 1px rule, 0.375rem corners, sheet ground, 1.5rem to 2rem padding, a Title and Body. Error panels swap to a vermilion rule at 40% over a 5% vermilion wash with a warning icon and a retry button.

### Navigation
The rail holds the brand mark and wordmark, then Overview, a "Channels" group (one item per channel, its picture and name), Videos, Inbox (with a quiet count of what waits) and Settings, with 16px line icons and Label type, and the theme menu at the foot. Active and hover items fill with marigold deep in light, or night marigold with marigold-lit text in dark; the active item is semibold and carries aria-current. Collapsed, items show tooltips. The current entry's frame is described under Elevation.

### Status Line
Silent while the API answers. When it does not, a vermilion dot and "API offline" at the right of the header, re-checked every 30 seconds. The version sits in small muted type at the foot of the sidebar.

### Loading
Skeleton blocks in the shape of the content to come, pulsing on the muted fill.

### Settings and Forms

Settings is a list to scan, not a long page to scroll.

- One "…" menu per row holds every action of that row (rename, switches, accounts, archive). Never two menus on a row.
- "Networks" is one short framed list under the channels: one name and one switch per line, the last one on locked with "At least one stays on".
- Per-row switches are checkbox items in that menu, which stays open so several can change at once. A switch that is off also shows as a small badge on the row, so the state is visible without opening the menu.
- Creating something is a button ("Add a channel") that opens a modal, not a form kept on the page.
- Every modal is built from the pieces in `components/ui/dialog.tsx`: `DialogContent` (it owns the padding, the gap between parts and the room for the close button), `DialogHeader` (title + at most one short help line), `DialogBody` (the fields; `asChild` makes the form the body) and `DialogFooter` (the button row, main action first). Never add padding, a hand-made title or a button row to a modal.
- Sections that are not always there (archived items) become tabs only when they exist.
- Confirmations are a short toast at the bottom that fades after a few seconds; errors stay inline until fixed.
- No intro paragraph under a page title. A label gets at most one short line of help.

## Do's and Don'ts

### Do:
- **Do** put what needs attention first.
- **Do** keep Big Shoulders to page titles, the wordmark and the empty-state headline, uppercase at weight 800.
- **Do** set every control, label, body text and number in Hanken Grotesk, numbers with tabular figures.
- **Do** pair every status colour with a text label.
- **Do** separate with 1px rules; keep the 2px ink frame for the empty first screen.
- **Do** respect the global prefers-reduced-motion rule, which collapses animations and transitions to near zero.

### Don't:
- **Don't** lay out performance as a row of identical stat cards led by one big number.
- **Don't** add kickers or eyebrows above headings.
- **Don't** use gradient text, glass or frosted surfaces, hard offset shadows outside the offset card, or side-stripe borders.
- **Don't** use amber for anything but late data, teal for anything but rising or online, vermilion for anything but errors.
- **Don't** fill content areas with marigold; it belongs to the rail, the primary action and selection.
