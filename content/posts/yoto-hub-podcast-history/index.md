---
title: "Yoto Hub: Putting a Podcast's Entire History on Yoto Cards"
date: "2026-12-20"
description: "Why I built a self-hosted podcast manager for Yoto players, and how it turns a full RSS feed into cards that stay current."
categories:
  - "home-automation"
  - "kubernetes"
  - "homelab"
tags:
  - "yoto"
  - "podcasts"
  - "rss"
  - "python"
  - "fastapi"
  - "argocd"
  - "kubernetes"
  - "self-hosted"
aliases:
  - /2026/yoto-hub-podcast-history
cover:
  image: "cover.webp"
  relative: true
  alt: "Illustration of podcast episodes flowing from an RSS feed icon into a set of picture cards, with one card slotted into a small cube-shaped audio player"
---

--------------------------------------------------
# Twenty Episodes Out of 194

A Yoto player is a small speaker that children operate by pushing a card into a slot. Yoto also carries podcasts, but a podcast on the player showed us only about the twenty most recent episodes. One of the shows we listen to has 194, going back to March 2023. The older ones are still published and free. We had no way to reach them from the player.

The show's RSS feed lists every episode. Yoto has a developer API, and its Make Your Own cards accept up to 100 tracks each, including tracks that stream from a URL. Reading the feed and writing the cards myself would close the gap, so I built [Yoto Hub](https://github.com/RobertDWhite/yoto-hub) to do that. Once it was signed in to our account, it made sense to manage the rest of the card library and the players from the same page.

It is open source under the MIT license, unofficial, and not affiliated with Yoto.

--------------------------------------------------------
# From Feed to Card

Yoto Hub is a FastAPI service with a SQLite database and a plain JavaScript page. Every six hours it does the following for each podcast:

1. Fetch the feed, following paged feeds to the end, and store every episode. An episode the publisher later drops from the feed stays in the database and on its card.
2. Decide which episodes belong on which card.
3. Build each card as JSON, hash it, and compare the hash with the one saved after the last sync.
4. Send only the changed cards to Yoto, reusing the existing card ID.

The order of the episodes matters more than I first expected. Card 1 holds the oldest episodes, and the cuts are made from that end. A new episode therefore changes only the last card. Filling cards from the newest end would shift every episode on every card each week. Because each card keeps its ID, a physical card linked to it keeps working as the contents grow. An optional "Latest" card holds the newest episodes for anyone who wants the usual podcast order.

--------------------------------------------------------
# Giving the Player a Simple URL

The enclosure URL in a podcast feed is often the start of a chain. It passes through one or more redirects for download counting or ad insertion and ends at a long signed address that expires. Players can fail on those.

Yoto Hub gives each episode its own short address instead:

```text
https://podcasts.example.com/m/<random token>.mp3
```

The card stores that address as a streaming track:

```json
{
  "key": "01",
  "title": "Episode title",
  "type": "stream",
  "format": "mp3",
  "trackUrl": "https://podcasts.example.com/m/<random token>.mp3"
}
```

When a player asks for it, the service either sends a saved copy from disk or follows the publisher's redirects and passes the audio through. Range requests work both ways, so seeking works too. I stream ours, which means the publisher still serves the audio for each play.

--------------------------------------------------------
# Splitting a Show Where It Makes Sense

Fifty episodes per card suits a show without seasons. Two others needed something better.

One tells a story in seasons but leaves the season tags out of its feed. The titles carry the information, in the form "Autumn: Chapter 1." Yoto Hub reads that prefix and treats each unbroken run as a season, so next year's Autumn becomes a new card and does not join this year's. Each episode also has seasonal artwork, and the most common image in a season becomes that card's cover.

The other has season tags that do not match how the show is organized. It mixes a weekly series with an Advent series and a Holy Week series. For that one I wrote rules, matched against the title in order:

```text
^Jesse Tree => Jesse Tree {year}
^Day \d+:|Easter => Holy Week {year}
* => A–Z {school_year}
```

The app previews the resulting cards before saving anything.

--------------------------------------------------------
# Telling the Cards Apart

The fourth-generation Yoto players have a Green Button that lets a child turn through a list of titles without a physical card. The player shows [each title's artwork](https://us.yotoplay.com/players/yoto-player-4) as the button turns. Our five cards for one show all had the same picture, so there was no telling which was which.

Version 0.3.0 checks for that. When several cards in a podcast would share a cover, each gets its own, with the show's artwork above a large label and a different background color. Cards that already have distinct seasonal art are left alone.

![Four covers with the same artwork, labeled Latest, Vol 1, Vol 2, and Vol 3 on red, blue, green, and purple backgrounds](labelled-covers.webp)

The label deliberately omits the episode range. The range on the newest card changes with every episode, and including it would mean a new cover upload each time.

--------------------------------------------------------
# What the Yoto API Taught Me

**Permissions are exact.** I asked for the "manage" permission on devices and assumed it included viewing them. It does not, and the API returned a 403 until I requested both.

**Refresh tokens work once.** Each renewal returns a new refresh token and retires the old one. The app has to save the new token every time, and two renewals must not run at once. The database that holds it is now the one file worth backing up. It also records which card belongs to which podcast.

**Groups want an image field.** Creating a library group fails without `imageId`, although an empty string is accepted.

--------------------------------------------------------
# How I Run It

The management page has no login. On my cluster it is reachable only from the internal network. The players need the audio wherever they are, so a separate public hostname routes `GET` and `HEAD` requests under `/m/` and nothing else. The tokens in those addresses are random, and an address works only for an episode in the database.

My cluster runs the public repository directly. The Argo CD application has two sources: the Kubernetes manifests on Yoto Hub's `main` branch, and a directory in my [homelab repository](https://github.com/RobertDWhite/whitehouse-rke2/tree/main/apps/home/yoto) with the hostnames, encrypted secret, and network policy. A release is a tag, a multi-architecture image built by GitHub Actions, and a one-line change to the image version. I also told Argo CD never to prune the storage volume, because losing it would mean signing in again and giving every podcast new cards.

--------------------------------------------------------
# Run It Yourself

You need a Yoto account, a computer that stays on, and Docker or Kubernetes. The image runs on Intel and ARM machines.

**1. Register a Yoto app.** Create one at [dashboard.yoto.dev](https://dashboard.yoto.dev) as a public client, which has no secret. Add this as an allowed callback URL. It has to match the address you use for the app exactly:

```text
http://localhost:8080/auth/callback
```

**2. Get the files.**

```sh
git clone https://github.com/RobertDWhite/yoto-hub.git
cd yoto-hub
cp .env.example .env
```

**3. Edit `.env`.**

```sh
YOTO_CLIENT_ID=your-client-id
APP_BASE_URL=http://localhost:8080
PUBLIC_BASE_URL=http://192.0.2.10:8080
```

`APP_BASE_URL` is where you open the management page. `PUBLIC_BASE_URL` is where the players fetch audio, so replace the example with your server's address on the home network. It cannot be `localhost`, because the player would look for the audio on itself.

These values assume you open the page on the same machine that runs it. If you will use another address, change `APP_BASE_URL` and the callback URL together.

**4. Start it.**

```sh
docker compose up -d
```

**5. Add a podcast.** Open `APP_BASE_URL`, sign in with Yoto under **Account**, then search for a show or paste its feed URL under **Podcasts**. The new playlists appear in your Yoto library. Link each one to a blank Make Your Own card in the Yoto app, or add it to the Green Button on a fourth-generation player.

**Keep the page private.** Anyone who can open it can control your players and edit your library, so do not forward port 8080 to the internet. To listen away from home, publish only `GET` and `HEAD` requests under `/m/` on a public hostname, and set `PUBLIC_BASE_URL` to that hostname.

**Back up the database.** It is `yoto-hub.db` in the `yoto-hub-data` volume.

**On Kubernetes**, create the namespace and the secret:

```sh
kubectl create namespace yoto-hub
kubectl -n yoto-hub create secret generic yoto-hub \
  --from-literal=YOTO_CLIENT_ID=your-client-id
```

Then use `deploy/kubernetes` as a Kustomize base and patch in your two addresses. The repository has examples for [Argo CD](https://github.com/RobertDWhite/yoto-hub/blob/main/deploy/examples/argocd-application.yaml) and for [routes that expose only the audio](https://github.com/RobertDWhite/yoto-hub/blob/main/deploy/examples/httproute.yaml). Run a single replica, because the database is SQLite. The [README](https://github.com/RobertDWhite/yoto-hub#readme) lists every setting.

--------------------------------------------------------
# Limits

A card holds 100 tracks, so a long show will always take several. Streaming tracks play on the players but not in the Yoto phone app. The service also has to be running and reachable whenever a card streams from it.

The podcasts belong to the people who make them. This is for listening at home, not for republishing anyone's audio.

The code is at [github.com/RobertDWhite/yoto-hub](https://github.com/RobertDWhite/yoto-hub), and issues and pull requests are welcome.
