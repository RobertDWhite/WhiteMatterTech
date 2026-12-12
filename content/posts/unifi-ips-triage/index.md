---
title: "UniFi IPS Triage with n8n, Qwen, and Matrix"
date: "2026-12-11"
draft: false
summary: "A local workflow for reviewing UniFi IPS events before adding a firewall block."
tags: ["security", "unifi", "n8n", "matrix", "llm", "kubernetes"]
cover:
  image: "cover.png"
  alt: "An amber signal passes from a UniFi gateway through a branching n8n workflow to a teal Qwen processor and a Matrix notification."
  relative: true
---

> **Disclosure:** This post was written by AI to share technical information quickly. It does not reflect the site owner’s writing voice. The owner approved it for publication.

UniFi’s intrusion prevention system (IPS) can drop traffic at the gateway. Blocking the source address for the next 30 days is a separate decision. n8n gathers the evidence for that decision, a local Qwen model writes a short assessment, and Matrix delivers it with links for review.

## From the gateway to Matrix

![Flowchart: the UniFi collector sends events to n8n; n8n groups and enriches them, calls Qwen through vLLM, and posts to Matrix through Hookshot. A confirmed action either updates the UniFi block group or suppresses further notifications.](flow.svg)

A Kubernetes job polls UniFi every five minutes. The collector writes an IPS event record to Loki without the source IP and forwards public-source events with their addresses to n8n. The workflow accepts the UniFi events rated `HIGH` or above, groups them by source address, records sightings, and suppresses repeat notifications during a cooldown. The resulting message can distinguish the events that prompted this run from what the workflow has seen before.

## The evidence behind `watch`

The notification shows one `HIGH` UniFi IPS event, described as blocked, and one sighting in the workflow’s reported 30-day history. RDAP supplied network registration details. [MISP](https://www.misp-project.org/documentation/) found zero matching indicators in the data it searched. [Yeti](https://github.com/yeti-platform/yeti), which searches its own store of observables, returned an error. The alert leaves the Yeti result unresolved.

[IntelOwl](https://intelowlproject.github.io/docs/IntelOwl/api_docs/) returned nine successful analyzer reports. That count includes results that add context or find no listing. The model’s summary cites GreyNoise’s [`benign` classification](https://docs.greynoise.io/docs/understanding-greynoise-classifications) and several list checks with no match. GreyNoise is describing the scanner; UniFi is describing traffic it saw. With one local sighting and no positive corroboration in the message, Qwen suggested `watch` at low confidence.

![Redacted Matrix notification posted by Hookshot. It shows one high-severity UniFi IPS event, zero MISP matches, a Yeti error, nine IntelOwl reports, and a low-confidence watch recommendation.](matrix-notification.png)

*The original notification, cropped to the alert and redacted.*

[CrowdSec](https://docs.crowdsec.net/u/getting_started/intro/) decisions and Envoy access logs can also supply source IPs through Loki. Those inputs were added after the first sighting shown here. An Envoy log can show what a client requested; a CrowdSec decision can show that a detection rule matched. The two can refer to the same traffic. [Falco](https://falco.org/docs/) has a separate runtime workflow for activity on a node or inside a container. The message above lists only UniFi as the detection source.

## What Qwen writes and what n8n can change

The alert names `qwen4-35b-a3b`. vLLM serves a locally modified, NVFP4-quantized build of [Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B) on an NVIDIA DGX Spark. The same service previously ran [Qwen3.6-35B-A3B](https://huggingface.co/nvidia/Qwen3.6-35B-A3B-NVFP4), the documented rollback option.

n8n sends event details, local history, and lookup results to Qwen as text, with thinking disabled. It requests three [structured JSON](https://docs.vllm.ai/en/latest/features/structured_outputs/) fields: a summary, a recommendation (`block`, `watch`, or `ignore`), and a confidence label. The label is the model’s assessment. It carries no calibrated probability. If inference fails, n8n can still send a rule-based summary.

The model call stays inside the cluster. RDAP and some IntelOwl analyzers still send the public source IP to outside services. n8n builds the evidence footer from the lookup results and event fields, then posts the message to the Matrix Actions room through [Hookshot](https://matrix-org.github.io/matrix-hookshot/latest/setup/webhooks.html). Here, the model omitted the Yeti error from its summary. The footer kept it visible.

An action link opens an n8n confirmation page. Submitting the page sends a separate request, and n8n checks the link’s signature and expiry before applying the choice. For IPv4, **Block 30d** adds the address to an existing UniFi firewall group. n8n can also add a CrowdSec decision for traffic entering through the reverse proxy. It logs the block, offers an undo link, and expires the entry. **Ignore 7d** only suppresses repeat notices. A `watch` recommendation makes no change to firewall policy.
