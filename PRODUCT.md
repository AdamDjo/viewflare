# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

React + TypeScript + Vite, Tailwind CSS and shadcn/ui, Recharts for charts. FastAPI (Python) serves the JSON API under `/api` and the built interface; SQLite stores everything. Decided by the maintainer: end users never need Node, the interface is built in CI.

## Users

Video creators who run several channels at once, often across YouTube, TikTok and Instagram, and often still testing which channels work. They check the app several times a day, usually at a desk on a large screen right after publishing, sometimes on a phone in between. The job: see at a glance how every channel and every recent video is doing, without opening one studio per channel.

## Product Purpose

One dashboard for all of a creator's channels. A channel is a user-defined group of accounts (YouTube, TikTok, Instagram) plus a contact email alias. ViewFlare collects the numbers of every video (release date, views, likes, comments, and YouTube Studio metrics such as click-through rate, watch time and subscribers gained), keeps an hourly history, and counts unread emails per channel alias. Success: the creator opens one page and knows which video is taking off, which is stalling, and what needs an answer.

## Positioning

Self-hosted and open source (AGPL-3.0): each creator runs their own copy with their own API keys, so their data never leaves their machine. Unlimited history, several channels across platforms in one place, Studio metrics included, for free. Strictly read-only: it never posts, replies or edits anything on an account.

## Operating Context

- Runs locally on the creator's computer (later on their own server behind a password), opened in a desktop browser.
- Numbers refresh hourly; YouTube Studio metrics arrive one to two days late (a Google limit the interface must make visible, not hide).
- Channels are renamed, moved and archived often while they are being tested; history must survive every change.
- A morning summary goes to Discord (later version), so the app is not the only place numbers are read.

## Capabilities and Constraints

- Official platform APIs only; no scraping and no engagement exchange (sub4sub, follow-for-follow).
- Every feature can be turned on or off per channel in Settings.
- English is the default language; French comes later as a translation.
- Planned order: V1 settings, YouTube stats and Studio, hourly history, unread emails, comments to answer; V2 launch alerts, Discord summary, traffic sources, retention, best time to post; V3 Instagram, fans and collabs, calendar; V4 one-command install, French, demo mode, TikTok.
- Undecided: login and multi-user access (none yet; the app binds to localhost).

## Brand Commitments

- Name: ViewFlare. No logo or visual identity exists yet.
- The maintainer wants a polished, professional product, not a template-looking page.

## Evidence on Hand

No real channel data, screenshots, testimonials or users yet. Any data shown in the interface during development is synthetic and must be labeled as such; never invent user counts, reviews or benchmarks.

## Product Principles

1. The numbers lead: every screen answers "how is it doing?" before anything else.
2. Honest data: show when a number is late, missing or estimated instead of smoothing it over.
3. Read-only and private by design: nothing in the interface suggests acting on an account.
4. Built for many channels: comparing channels and videos side by side is the normal case, not an extra.
5. Calm under change: renaming, moving or archiving never loses history, and the interface says so.

## Accessibility & Inclusion

WCAG 2.2 AA: keyboard navigation, visible focus, sufficient contrast in light and dark themes, charts readable without colour alone.

<!-- Inferred from the maintainer's project notes and the public README, not from a live interview: the maintainer asked for autonomous work and reviews the result in the pull request. -->
