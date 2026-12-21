---
title: "Open Source"
date: "2026-12-20"
description: "Open-source projects by Robert D. White / WhiteMatterTech: dashboards, MCP servers, SDR tooling, iOS apps, and homelab infrastructure."
---

<h1>Open Source</h1>

<p>Software I build and run on my own infrastructure and publish for others to use, fork, or learn from. Most of these started as part of my <a href="https://github.com/RobertDWhite/whitehouse-rke2">homelab GitOps monorepo</a> and were later split into their own repositories. Everything below except TallyOS is MIT licensed, and issues and PRs are welcome on all of it.</p>

<p>For a live feed of what I'm committing, see <a href="/git/">Git</a>.</p>

<hr>

<h2>TallyOS</h2>

<img src="/oss/tallyos.webp" width="1400" height="788" style="height:auto" loading="lazy" alt="Illustration of a stack of coins and a receipt with a chart beside a toy cash register showing a house">

<p><strong>Self-hosted personal finance for one household.</strong> <em>Private beta. Source release coming.</em></p>

<p>Track balances, budget, review transactions, match Amazon purchases, and compare card rewards from the web or iOS. Start with manual accounts, OFX/QFX statements, or a Copilot CSV. Bank sync, email, browser capture, and model integrations are all optional.</p>

<ul>
    <li>Go backend on PostgreSQL, SwiftUI iOS app with widgets, browser extension</li>
    <li>SimpleFIN bank sync, OFX/QFX and Copilot import</li>
    <li>Amazon order reconciliation and a versioned card-rewards catalog</li>
    <li>MFA, sealed credentials, and encrypted backup and restore</li>
    <li>Docker Compose install and a single-household Helm chart</li>
</ul>

<p>The self-hosting beta is in private testing. The repository will be published here once licensing and release review are complete.</p>

<hr>

<h2>SDR Research Stack</h2>

<img src="/oss/sdr-research-stack.webp" width="1400" height="788" style="height:auto" loading="lazy" alt="Illustration of aircraft and ship signals reaching a dish antenna that feeds a radio with a waterfall display">

<p><strong>An always-on, multi-band radio intelligence platform on Kubernetes.</strong></p>

<p>Continuous recording and decoding across HF, VHF, and UHF, with AI transcription and tagging, a PostgreSQL archive, and a web UI that ties it all together.</p>

<ul>
    <li>Decoders for FT8/WSPR, APRS, HFDL, ADS-B, and more</li>
    <li>Whisper transcription and LLM tagging of voice traffic</li>
    <li>Spot maps, band activity, and long-term propagation history</li>
    <li>FastAPI backend, React UI, MCP server, and Kubernetes manifests deployed by ArgoCD</li>
</ul>

<p>
    <a href="https://github.com/RobertDWhite/whitehouse-rke2/tree/main/apps/radio/sdr-research">Source on GitHub</a> &nbsp;·&nbsp;
    <a href="/posts/sdr-research-stack/">Write-up</a> &nbsp;·&nbsp;
    <a href="https://w3rdw.radio">W3RDW</a>
</p>

<hr>

<h2>Astronomy</h2>

<img src="/oss/astronomy.webp" width="1400" height="788" style="height:auto" loading="lazy" alt="Illustration of a telescope pointed at a view of the sun, an aurora, and a space station above Earth">

<p><strong>An astronomy and space-weather dashboard.</strong></p>

<p>A FastAPI backend that aggregates NASA, NOAA space-weather, ISS, and launch feeds, with a React + Vite frontend. CI publishes multi-arch container images on every push.</p>

<ul>
    <li>Solar imagery, geomagnetic and space-weather conditions</li>
    <li>ISS position and upcoming launches</li>
    <li>Container images: <code>ghcr.io/robertdwhite/astronomy-{api,ui}</code></li>
</ul>

<p>
    <a href="https://github.com/RobertDWhite/astronomy">Source on GitHub</a>
</p>

<hr>

<h2>Congress Trades</h2>

<img src="/oss/congress-trades.webp" width="1400" height="788" style="height:auto" loading="lazy" alt="Illustration of paper filings flowing from a domed capitol building into a bar chart">

<p><strong>A tracker for every congressional (and presidential) stock disclosure.</strong></p>

<p>Ingest pipelines parse STOCK Act filings, including many poorly scanned PDFs, into PostgreSQL. A React UI and an MCP server sit on top so you can research trades by browsing or through an AI assistant.</p>

<ul>
    <li>FastAPI backend with about 17 scheduled ingest jobs</li>
    <li>Presidential transaction disclosures from the Office of Government Ethics</li>
    <li>MCP tools for trade dossiers, conflict scoring, and unusual-activity ranking</li>
    <li>Multi-arch images: <code>ghcr.io/robertdwhite/congress-{app,ui,mcp}</code></li>
</ul>

<p>
    <a href="https://github.com/RobertDWhite/congress-trades">Source on GitHub</a> &nbsp;·&nbsp;
    <a href="https://github.com/RobertDWhite/congress-mcp">MCP server</a> &nbsp;·&nbsp;
    <a href="/posts/congress-trades/">Write-up</a>
</p>

<hr>

<h2>Weather Dashboard</h2>

<img src="/oss/weather-dashboard.webp" width="1400" height="788" style="height:auto" loading="lazy" alt="Illustration of a tabletop console showing sun, a thunderstorm, and a radar sweep">

<p><strong>A self-hosted, NWS-grade weather operations console.</strong></p>

<p>Built entirely on free public data: the National Weather Service API, NOAA SPC, AviationWeather Center, NDBC marine, USGS earthquakes, and radar mosaics. Runs in a browser, on a kiosk, or on a TV.</p>

<p>
    <a href="https://github.com/RobertDWhite/weather-dashboard">Source on GitHub</a> &nbsp;·&nbsp;
    <a href="/posts/weather-dashboard/">Write-up</a>
</p>

<hr>

<h2>Politics Dashboard</h2>

<img src="/oss/politics-dashboard.webp" width="1400" height="788" style="height:auto" loading="lazy" alt="Illustration of several newspapers condensed into a single summary page">

<p><strong>A self-hosted, AI-summarized news and X feed reader.</strong></p>

<p>Aggregates political and government news from RSS feeds, summarizes each story with the LLM of your choice (Ollama, Anthropic, or any OpenAI-compatible endpoint), and builds a 24-hour digest grouped by theme.</p>

<p>
    <a href="https://github.com/RobertDWhite/politics-dashboard">Source on GitHub</a> &nbsp;·&nbsp;
    <a href="/posts/politics-dashboard/">Write-up</a>
</p>

<hr>

<h2>Yoto Hub</h2>

<img src="/oss/yoto-hub.webp" width="1672" height="941" style="height:auto" loading="lazy" alt="Illustration of podcast episodes flowing from an RSS feed icon into a set of picture cards, with one card slotted into a small cube-shaped audio player">

<p><strong>A podcast's entire history on Yoto cards, plus player and library management.</strong></p>

<p>Podcast cards on a Yoto player usually show only the latest handful of episodes. Yoto Hub reads the whole feed, splits it into playlists for blank Make Your Own cards, and keeps them current as new episodes come out. Unofficial, and not affiliated with Yoto.</p>

<ul>
    <li>Split a show by episode count, by season with its own artwork, or by title rules</li>
    <li>Save episodes locally or stream them from the publisher on demand</li>
    <li>Edit cards, icons, and library groups, and control players from the browser</li>
    <li>Docker Compose or Kubernetes, with a multi-arch image: <code>ghcr.io/robertdwhite/yoto-hub</code></li>
</ul>

<p>
    <a href="https://github.com/RobertDWhite/yoto-hub">Source on GitHub</a> &nbsp;·&nbsp;
    <a href="/posts/yoto-hub-podcast-history/">Write-up</a>
</p>

<hr>

<h2>MCP Servers</h2>

<img src="/oss/mcp-servers.webp" width="1400" height="788" style="height:auto" loading="lazy" alt="Illustration of a small hub cabled to audio, calendar, contacts, and home apps">

<p><strong>Model Context Protocol servers that give AI assistants access to self-hosted apps.</strong></p>

<ul>
    <li><a href="https://github.com/RobertDWhite/pages-mcp">pages-mcp</a>: a static-site host with an MCP upload tool, so an agent has somewhere to publish (<a href="/posts/pages-mcp/">write-up</a>)</li>
    <li><a href="https://github.com/RobertDWhite/HomeMCPBridge">HomeMCPBridge</a>: a native macOS menu-bar app that exposes HomeKit to MCP clients, with no Homebridge or cloud</li>
    <li><a href="https://github.com/RobertDWhite/clean-audio-mcp">clean-audio-mcp</a>: builds an "English (Clean)" audio track for movies and TV. Whisper transcribes the dialogue and only the profanity is muted, so music and effects keep playing. Output is Jellyfin sidecar files or a remuxed track.</li>
    <li><a href="https://github.com/RobertDWhite/action1-mcp">action1-mcp</a>: the Action1 RMM API, covering endpoint inventory, missing patches, vulnerabilities, and software, with confirm-gated update installs, reboots, and scripts</li>
    <li><a href="https://github.com/RobertDWhite/meerkat-mcp">meerkat-mcp</a>: contacts, notes, activities, reminders, and relationships in the self-hosted Meerkat CRM, a companion to Meerkat iOS</li>
    <li><a href="https://github.com/RobertDWhite/x-mcp">x-mcp</a>: the X API v2 with confirm-first, two-step posting and deliberately no delete tool</li>
    <li><a href="https://github.com/RobertDWhite/freshrss-mcp">freshrss-mcp</a>, <a href="https://github.com/RobertDWhite/googlenews-mcp">googlenews-mcp</a>, <a href="https://github.com/RobertDWhite/gsc-mcp">gsc-mcp</a>, <a href="https://github.com/RobertDWhite/jetlog-mcp">jetlog-mcp</a>: one pattern applied across self-hosted apps (<a href="/posts/mcp-server-fleet/">write-up</a>)</li>
</ul>

<hr>

<h2>iOS Apps</h2>

<img src="/oss/ios-apps.webp" width="1400" height="788" style="height:auto" loading="lazy" alt="Illustration of a phone on a stand showing charts and a list of contacts">

<ul>
    <li><a href="/graflens/">GrafLens</a>: a native iOS viewer for Grafana dashboards, with home screen widgets (<a href="https://github.com/whitematter-tech/graflens">source</a>)</li>
    <li><a href="https://github.com/RobertDWhite/meerkat-ios">Meerkat iOS</a>: a SwiftUI client for the self-hosted Meerkat personal CRM</li>
</ul>

<hr>

<h2>Infrastructure</h2>

<img src="/oss/infrastructure.webp" width="1400" height="788" style="height:auto" loading="lazy" alt="Illustration of a branching commit graph sending packages to a server rack inside a house">

<ul>
    <li><a href="https://github.com/RobertDWhite/whitehouse-rke2">whitehouse-rke2</a>: the GitOps monorepo for my RKE2 Kubernetes cluster, covering ArgoCD, Envoy Gateway, SOPS, and every app above</li>
    <li><a href="https://github.com/RobertDWhite/argocd-security-runtime">argocd-security-runtime</a>: a reproducible Argo CD image with rebuilt and patched helper toolchains (Helm, Kustomize, KSOPS, Git LFS)</li>
    <li><a href="https://github.com/RobertDWhite/encrypted-matrix-server">encrypted-matrix-server</a>: a self-hosted, end-to-end encrypted Matrix deployment (<a href="/posts/encrypted-matrix-server/">write-up</a>)</li>
    <li><a href="https://github.com/RobertDWhite/smtp2webhook">smtp2webhook</a>: a tiny SMTP-to-webhook relay</li>
</ul>

<hr>

<h2>Home &amp; Hardware</h2>

<img src="/oss/home-hardware.webp" width="1400" height="788" style="height:auto" loading="lazy" alt="Illustration of a light bulb shifting from warm to cool between sun and moon, beside a circuit board and sensor">

<ul>
    <li><a href="https://github.com/RobertDWhite/hue_circadian_lighting_bridge">hue_circadian_lighting_bridge</a>: syncs Circadian Lighting values into Hue scenes from Home Assistant (<a href="/posts/live-better-with-circadian-lighting/">write-up</a>)</li>
    <li><a href="https://github.com/RobertDWhite/home-assistant">home-assistant</a>: my Home Assistant configuration</li>
    <li><a href="https://github.com/RobertDWhite/arduino_mq-3b">arduino_mq-3b</a>: an Arduino ethanol vapor sensor for behavioral neuroscience research (<a href="/posts/arduino-mq-3b-ethanol-sensor-behavioral-neuroscience-research/">write-up</a>)</li>
</ul>
