---
title: "Fifteen Years of Audio and the Interface Beneath the Interface"
date: "2026-08-17"
categories:
  - "business"
  - "data"
  - "research"
tags:
  - "data-migration"
  - "archives"
  - "api"
  - "reverse-engineering"
  - "web-scraping"
  - "python"
  - "research"
aliases:
  - /posts/archive-migration-census/archive-migration-census
  - /2026/archive-migration-census
cover:
  image: "cover.png"
  alt: "Reels of tape moving along a conveyor from an old cabinet into a new archive, with a few locked in a glass case"
  caption: "The transfer was never the hard part. The census was."
  relative: true
---

--------------------------------------------------
# Introduction

A client of mine needed fifteen years of recorded audio moved off a content management system they were leaving and into the platform they had already started using for everything else. On its face this is the least interesting category of technical work: a pile of files in one place, a pile of files wanted in another, and a bounded amount of tedium in between. The framing is also completely wrong, and the way it is wrong is worth writing down, because the actual difficulty in an archive migration is almost never the transfer. It is the census. You cannot move what you have not enumerated, and the failure mode that matters is not a transfer that errors — errors are loud and self-announcing — but a transfer that succeeds against an incomplete inventory and reports success. The archive arrives at its destination looking whole, the old system is decommissioned on the strength of that appearance, and the gap is discovered at some later date by a person looking for a specific recording that no longer exists anywhere. There is a prior attempt at this migration that had already been run, and it is a good illustration of the pattern. It had worked, in the sense that it produced files. It had also silently missed most of the archive.

# What the Site Actually Was

The existing tool was a browser automation script. It launched a headless browser, walked a list of pages, clicked each item in the media widget on those pages, waited for the embedded player to update, and scraped the title and date out of the DOM before downloading whatever audio the player was pointing at. This is a reasonable thing to write, and I want to be fair to it, because when the only affordance a system offers is a rendered page, driving that page is the correct response. But the design has two properties that make its coverage unverifiable from the inside. The first is that the list of pages to visit was hard-coded — eleven of them — with a further hand-maintained list of pages to skip because they had been observed to be empty. The second is that the unit of work is a click, and the evidence that a click produced the right result is that the player looked right afterward, which is a claim about timing rather than a claim about data.

The census I ran first was deliberately independent of any of that. The site published a sitemap, which listed a hundred and ninety-nine pages rather than eleven. Of those, thirty-four carried a media widget. Several of the pages on the tool's skip list did in fact hold audio. Most consequentially, the page the tool treated as the primary sermon archive was no longer an archive page at all — the client had already migrated their recent recordings to the new platform and replaced that page with an embed pointing at it, so the tool had been dutifully scraping a page that mostly reflected the destination. The real historical archive had been moved to a differently-named page that appeared nowhere in the tool's configuration, and that page alone held nine hundred and eighty-two items. The final census came to one thousand one hundred and seventy-seven, spanning July 2011 to the present.

I want to be precise about why the original tool could not have discovered this on its own. Nothing about it was broken. It visited the pages it was told to visit and it downloaded what it found there. The defect is architectural: a system whose scope is a hand-maintained list has no way to represent the concept of something outside the list, and therefore no way to report that its coverage is partial. It will always terminate with a success message. The lesson generalises well beyond scraping. Any inventory process that draws its scope from a human-curated seed needs a second, structurally different process to bound it — in this case a sitemap crawl, but the specific mechanism matters less than the independence.

# The Interface Beneath the Interface

The other thing that fell out of the census was that the clicking had been unnecessary. The media widget on each page was a client-side component, and the page source carried its configuration as an inline blob of JSON — the shape you get when a server-rendered application hands initial state to a JavaScript component. That configuration contained a player identifier, and that identifier resolved against an unauthenticated endpoint on the platform's media host which returned the entire playlist for the widget in one response: every item, with title, description, date, speaker, series, content type, and a direct URL to the audio file on the vendor's object storage.

This is worth sitting with, because it is the single largest reduction in complexity in the whole project and it required no privileged access whatsoever. The scraping approach and the data approach were reading the same information; the difference is that one of them was reading it after it had been rendered into a user interface, and the other was reading it before. Everything difficult about the first approach — the race between the click and the player update, the risk of pairing one recording's title with another's audio, the pagination, the timeouts, the need for a browser at all — is an artifact of choosing the rendered form. None of it is intrinsic to the problem. When a page displays structured data, that data existed in structured form immediately prior to being displayed, and the question worth asking before writing any automation is whether you can reach it in that state. Often the answer is in the page source, in plain sight, in a script tag.

The direct download was also better than a transfer, not merely faster. The files retrieved this way are the original uploads, byte-for-byte, rather than anything re-encoded or re-containered on the way through a player.

# Provenance, and the Part That Could Not Be Recovered

The census also made the shape of the gap legible, which mattered more than the shape of the success. Of the eleven hundred and seventy-seven items, roughly half were hosted on the old platform's own storage and downloaded without incident. The remainder were not files at all: they were references to videos on a third-party video host, published there and embedded back into the site. A good number of those were duplicates of recordings I already had in audio form, which is the sort of thing you can only establish by normalising titles and dates and comparing, and which quietly removed about a third of the apparent problem. What was left was a few hundred recordings — almost the entire pre-2018 era — that existed nowhere except that video host.

Those embeds returned an authorization error. The obvious inference is that something about my request was wrong: the wrong headers, the wrong referrer, a bot filter reacting to an automated client. I have made that inference before and been wrong in both directions, so I tested it rather than asserting it. I loaded a known-public video from the same host, in a real browser, from the client's own origin, and it played. I then loaded one of the client's videos through exactly the same path, and it returned the same authorization error it had returned to my scripts. That is a control, and it converts a guess into a finding: the videos are privacy-restricted to the account that owns them, and no amount of header tuning will change it.

The finding had a consequence nobody had asked me to look for, which is that those recordings do not play on the client's live site either. Anyone who had visited the archive in the past several years and clicked something from 2014 got an error rather than audio. The migration had surfaced a pre-existing outage in the source system. I think this is the most useful thing an inventory does, and it is a good argument for doing the census as a distinct phase rather than folding it into the transfer: once you have an authoritative list of what should exist, every discrepancy against it is information, and some of that information is about the system you are leaving rather than the one you are building.

A partial recovery was possible. The site that predated the CMS had served audio at predictable date-based paths, which I found referenced in old podcast feeds, and although those paths now return nothing, a public web archive had captured a subset of them years ago. That yielded a few dozen recordings that would otherwise have been lost, all from a single year. The rest of the pre-2011 era is genuinely gone: I can enumerate five hundred and sixty-seven filenames from the old site, but the files behind them were never archived by anyone, and no amount of cleverness produces audio that does not exist. Recording that precisely, with the filenames preserved, is more useful to the client than a vaguer and more comfortable summary.

# Metadata Is the Migration

The audio was the easy half. A recording without its date, its speaker, and its position in the series it belongs to is substantially less valuable than one with them, and the destination platform's bulk import — like most bulk imports — accepted files and metadata through entirely separate channels. Files uploaded to the ingest bucket arrived as unnamed drafts carrying no date at all; everything else had to be applied afterwards through a spreadsheet keyed on an identifier the platform assigns at import time.

That separation is a place where data goes missing, so I made the dates redundant across three independent carriers. Every filename began with an ISO date, which meant the ingest step itself preserved chronology in the item titles. The spreadsheet carried the dates explicitly in the format the platform required. And I wrote dates, speakers, and series into the audio files' own tags, so that the local archive remains self-describing even if it is ever separated from the tooling that produced it. Any one of these surviving is enough to reconstruct the others.

The series required actual repair rather than transcription. Fifteen years of a small organisation's data entry produces drift: the same teaching series renamed halfway through its run, near-duplicate names differing by a word, and outright typos. Migrated verbatim, each variant becomes a separate series in the destination, and a twenty-part course arrives split into two unrelated fragments of nineteen and one. Catching this required looking at the series names as a set rather than row by row — sorting them, eyeballing the near-collisions, and checking each candidate merge against the dates of the items inside it to confirm the two names really did describe one continuous run. I also dropped a category of series that existed only as an artifact: single-item series whose name merely restated the title of the one recording inside them, which are noise rather than structure.

# The Undocumented Half of the Destination

Alongside the recordings were a couple of hundred handouts — mostly PDFs, plus a set of word processor documents in two other formats. The vendor's documentation describes exactly one way to get files in, and it is the same bulk ingest used for audio, which would have turned each handout into its own standalone media item rather than an attachment on the recording it belonged to. That is worse than not migrating them.

The path that worked came from reading the platform's own API rather than its documentation. Querying a media item for its related objects revealed that documents are a first-class resource with their own endpoint, entirely absent from the help articles. Creating a record there returns an identifier, a permanent CDN URL, and a pre-signed upload URL. One detail cost me a round of debugging worth recording: the pre-signed URL signs a canned-ACL header, and omitting it produces a flat authorization failure that looks exactly like a credentials problem rather than a missing-header problem. The other detail was a gift: the pre-signed URLs remained valid for six hours while the session token I was using to mint them expired in ten minutes, so the correct strategy was to create every record in one short authenticated burst and then upload the files at leisure afterwards, entirely unauthenticated. Recognising that asymmetry turned a task constrained by a ten-minute window into one that was not.

The documents that were not PDFs I converted locally by scripting the word processor already installed on the machine, which is inelegant and completely effective.

# The Race in the Importer

The metadata spreadsheet applied cleanly to seven hundred and fifty-six of seven hundred and fifty-nine rows. The three failures reported a generic error about not being able to update the speaker field, which reads like a data formatting problem and is not one. Sorting the failures by their position in the file showed the pattern immediately: in each case, the failing row was the one immediately following the first appearance of a speaker who did not yet exist in the destination. The row before it, which introduced that speaker, succeeded. The row after it succeeded too. The importer creates the speaker record on first use and processes rows concurrently, so the row adjacent to the creation collides with a record that is half-written.

There was a decoy in the data. All three failures shared an identical value in another column, which is exactly the sort of coincidence that produces a confident wrong diagnosis. Checking how many rows carried that value and did not fail — sixty-seven of them — disposed of it. The fix was to re-upload the same three rows unchanged, since the speaker records existed by then, and they applied without complaint. I mention this less for the specific bug than for the habit: when a small number of items fail out of a large batch, the ordering of the failures within the batch is usually more informative than their contents, and it is the first thing worth looking at.

# Wrapping Up

The transfer itself was the smallest part of this. What determined whether the migration was any good was the census that preceded it, the willingness to test an assumption about access rather than accept the first plausible explanation for an error, and the discipline of writing down precisely what could not be recovered instead of quietly rounding the archive up to complete. The two technical decisions that paid for themselves repeatedly were reaching for the application's data layer instead of its rendered output, and treating metadata as the substance of the migration rather than as trailing cleanup.

The part I would emphasise to anyone facing similar work is the independent count. Every automated process I wrote here reported success, including the ones that were wrong, and the only reason I know which was which is that I built a separate inventory and reconciled against it. A migration is a claim about completeness, and a claim about completeness needs evidence that does not come from the thing making the claim.
