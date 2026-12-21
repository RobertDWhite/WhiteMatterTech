---
title: "A Broadcast-Style Clean Audio Track for Jellyfin, Built from Whisper Word Timestamps"
date: "2026-12-20"
draft: false
description: "How a self-hosted pipeline transcribes a film with faster-whisper large-v3-turbo, matches profanity against tiered word lists, mutes only the dialogue channel, and hands Jellyfin a separate clean track without modifying the video file."
ShowToc: true
categories:
  - "ai"
  - "homelab"
  - "kubernetes"
tags:
  - "whisper"
  - "jellyfin"
  - "ffmpeg"
  - "n8n"
  - "mcp"
  - "matrix"
  - "gpu"
cover:
  image: "cover.png"
  alt: "A filmstrip of a mountain sunset becomes six teal audio waveforms. Amber markers frame a brief silence in the third channel."
  relative: true
---

I wanted to be able to select a television edit of a movie in Jellyfin without keeping a second copy of the movie. In my case, the distinction between the two versions might amount to a minute and a half of dialogue in a two-hour film. I already had the video, the original soundtrack, and, in most instances, the English subtitles. What I needed was another audio track.

For _Die Hard 2_, that minute and a half amounted to 86.84 seconds, distributed over 150 separate intervals. I could have muted the entire soundtrack during each interval, but on a 5.1 mix I would have interrupted the score and the sound of the aircraft every time somebody swore. Instead, I used [clean-audio-mcp](https://github.com/RobertDWhite/clean-audio-mcp) to identify the intervals from Whisper’s word timestamps and apply the gain changes to the center channel alone. Jellyfin then gives me the option of selecting `English (Clean)` during playback.

> I use this workflow exclusively with lawfully acquired media in my personal library. All transcription, analysis, and audio processing take place on my own hardware. In the Jellyfin setup described here, the original movie file remains unchanged. I keep the additional audio tracks for private viewing in my household and distribute neither the movies nor the generated soundtracks.

## The path of a single film

![Flowchart: FileBot moves a film into the library; a log watcher posts the event to n8n; n8n starts a clean-audio dry run; clean-audio extracts the dialogue, checks its duration, sends it to faster-whisper on the GB10 GPU, matches words, and cross-checks subtitles; n8n posts the report with a signed Write link; a confirmed write renders E-AC-3 sidecar files that Jellyfin reads as extra tracks.](flow.svg)

1. FileBot’s automated media center (AMC) script moves a completed download into the library and writes `[MOVE] from [...] to [...]` to `amc.log`.
2. A sidecar container in the FileBot pod tails that log every 15 seconds and posts each result to an n8n webhook. The watcher queues undelivered events on disk and retries them when n8n becomes available.
3. n8n maps the FileBot output path onto the media paths that clean-audio uses and calls the MCP tool `clean_start` with `dry_run: true`. By default (`CLEAN_AUDIO_ON_IMPORT=movies`), only films and documentary films qualify; television episodes are left for manual runs.
4. clean-audio probes the file, transcribes the dialogue, matches words, checks the subtitles, and saves a report. Nothing on the media share changes during a dry run.
5. n8n polls the job every three minutes, up to 80 times, which allows a four-hour ceiling for slow transcriptions. When the dry run succeeds, n8n posts the summary to Matrix with a signed __Write clean audio__ link.
6. Confirming the action runs `clean_start` with `dry_run: false`. The cached transcript lets the write job skip transcription, and it renders, verifies, and places the sidecar files.

## Transcription: faster-whisper large-v3-turbo

### The model and its server

Transcription runs on [speaches](https://github.com/speaches-ai/speaches) `0.8.3`, which exposes [faster-whisper](https://github.com/SYSTRAN/faster-whisper) behind an OpenAI-compatible `/v1/audio/transcriptions` endpoint. The model is [`deepdml/faster-whisper-large-v3-turbo-ct2`](https://huggingface.co/deepdml/faster-whisper-large-v3-turbo-ct2), a CTranslate2 conversion of OpenAI’s [Whisper large-v3-turbo](https://huggingface.co/openai/whisper-large-v3-turbo). The turbo variant retains the large-v3 encoder and reduces the decoder from 32 layers to 4, bringing the model to roughly 809 million parameters. That distinction matters for this application. The encoder processes the audio features, whereas the decoder generates the transcript one token at a time. Reducing the decoder depth reduces the work repeated for each generated token. I needed the timing of individual words as well as the transcript, which ruled out using the segment boundaries alone.

The model runs in `float16` on an NVIDIA GB10 (DGX Spark), an arm64 Grace CPU paired with a Blackwell GPU of compute capability 12.1. The service keeps the model resident (`WHISPER__TTL=-1`), and a load from the local cache takes about three seconds. An init container downloads the checkpoint into a persistent volume, after which the server runs with `HF_HUB_OFFLINE=1` and has no dependency on Hugging Face at startup.

### A CUDA build of CTranslate2 for arm64

The aarch64 CTranslate2 wheel in the speaches image lacked CUDA support. To run Whisper on the GB10, I kept the upstream Python environment and rebuilt CTranslate2 for `sm_121` in three stages.

1. __The library.__ `nvidia/cuda:12.9.0-cudnn-devel-ubuntu24.04` compiles CTranslate2 4.9.4 from source. This toolkit targets `sm_121`, and it matches the CUDA userspace already in upstream’s image.

   ```text
   -DWITH_CUDA=ON -DWITH_CUDNN=ON -DCUDA_DYNAMIC_LOADING=ON
   -DCMAKE_CUDA_ARCHITECTURES=121 -DCMAKE_CUDA_FLAGS=-Xfatbin=-compress-all
   -DWITH_MKL=OFF -DWITH_RUY=ON -DWITH_OPENBLAS=ON -DOPENMP_RUNTIME=COMP
   ```

   cuDNN supplies the GPU implementation of Whisper’s convolutional front end. `CUDA_DYNAMIC_LOADING` loads cuBLAS at run time from the runtime image, and Ruy and OpenBLAS replace Intel MKL as the CPU backends on arm64.
2. __The binding.__ A second stage, built `FROM` upstream speaches, compiles the pybind11 extension against the venv’s own Python interpreter, which avoids any ABI mismatch with the rest of the environment.
3. __The runtime.__ The final stage copies `libctranslate2.so` into `/usr/local/lib`, reinstalls the wheel into the venv, and leaves everything else in upstream’s image untouched.

The cluster has one arm64 node, and the image is built there by a rootless BuildKit pod that tolerates the node’s dedicated taint. A smoke test on the GB10 reported one CUDA device and compute types from `float16` through `int8_float16`, and it transcribed with word timestamps, which exercises the cuDNN convolution path. GB10 memory is unified, and CUDA allocations count against the container’s memory cgroup. The deployment therefore requests one time-sliced GPU and sets a 10 GiB memory limit, enough for the fp16 model, the CUDA context, and the decoding buffers.

### Preparing the audio Whisper receives

For a recognized surround layout with a discrete center channel, ffmpeg keeps only the center channel (`pan=mono|c0=FC`), where film mixes conventionally place dialogue. Removing the left, right, and surround channels before transcription strips most of the score and effects from the signal Whisper must interpret. For stereo and mono sources I use `aresample=async=1` in place of the channel selection. ffmpeg downmixes stereo to mono for transcription.

ffmpeg then applies `dynaudnorm=f=150:g=15`, a dynamic normalizer with 150 ms frames and a 15-frame Gaussian smoothing window. Center channels are frequently mixed quietly, and quiet speech transcribes poorly. The result is written as 16 kHz mono FLAC, the sample rate Whisper’s feature extractor expects.

### Requests, chunking, and word timestamps

A two-hour film is cut into 600-second chunks with a 5-second overlap. Each chunk is submitted with these parameters:

```text
model                      deepdml/faster-whisper-large-v3-turbo-ct2
language                   en
response_format            verbose_json
timestamp_granularities[]  word, segment
temperature                0
vad_filter                 true
```

Fixing the language skips language detection. I request a decoding temperature of zero. Two runs on different hardware can still produce different transcripts. The voice activity detection (VAD) filter, which uses Silero VAD inside faster-whisper, removes long non-speech stretches before decoding, a frequent source of hallucinated text in music-heavy passages. Word-level timestamps come from faster-whisper’s alignment of cross-attention weights against the audio frames, and each word carries a probability.

Consider a word beginning 602 seconds into a movie. The first request covers seconds 0 through 605, and the second begins at 600. I add the chunk offset to each local timestamp and divide the overlap at 602.5 seconds. The first request owns a word starting at 602, and the second owns one starting exactly at 602.5. This convention depends on the two alignments placing the beginning of the word on the same side of the boundary.

I cache the word list before applying any of the filters. Changing the padding around a word or adding a second set of filters is inexpensive once I have the transcript. A cached dry run of _A Few Good Men_ took less than four seconds. The original job, including transcription and rendering, took about sixteen minutes. I subsequently changed the cache key after investigating a particularly short transcript, which I describe below.

## Matching: tiered regular expressions over normalized tokens

Matching uses regular expressions over Whisper’s tokens and does not use a language model. Each token is lowercased, surrounding punctuation is stripped, and apostrophes and hyphens are removed. A token must then _fully_ match one pattern in an enabled tier. For example, a pattern for the token `car` would leave `carpet` untouched. This distinction matters when a short expression occurs frequently within longer words.

| Tier | Default | Scope |
|---|---|---|
| `strong` | on | Strong profanity and its variants |
| `slurs` | on | Racial, ethnic, and homophobic slurs |
| `mild` | on | Milder expressions commonly removed in television edits |
| `religious` | off | Exclamatory use of religious names |
| Light subsets | off | Two word families within the strong tier |

One of my early false positives came from an apostrophe. Removing it from a contraction can leave a perfectly ordinary phrase indistinguishable from a word on the list. The matcher now checks the original spelling against a short list of contractions before accepting a match. It also examines adjacent tokens for a compound expression that Whisper sometimes splits in two. If Whisper masks part of a word with asterisks, the matcher treats that token as a candidate for the first Light subset.

## Cross-checking against subtitles

Whisper misses words, particularly when they are shouted, overlapped by other speech, or buried beneath effects. Subtitles provide an independent and reasonably accurate record of the same dialogue. The pipeline uses a sidecar `.srt` first and falls back to an embedded text subtitle track, ranking regular English subtitles above SDH and excluding forced subtitles.

For every cue, the matcher counts listed words in the subtitle text and compares that count with the Whisper hits inside the cue’s time range, extended by 1.5 seconds on each side. A cue with fewer hits than expected is re-transcribed in isolation: ffmpeg cuts the cue window from the extracted dialogue with one second of margin, and Whisper receives the cue text as its `prompt`. The prompt biases the decoder toward the words that the subtitles say are present. Any new hit more than 300 ms from an existing one is added with the source `subtitle-rescue`.

Cues that still fall short are listed in the report as `unresolved_subtitle_cues`. These cues can be muted manually with `extra_windows`. The dry run for _Die Hard 2_ (1990) shows both the value and the limitation of this pass:

- 9,223 words came back from Whisper for the 7,402-second film.
- 154 of them matched a list; padding and merging turned those into 150 windows and 86.84 seconds of muted center channel.
- 15 cues stayed unresolved. Nearly all were one- or two-word outbursts during gunfire, jet noise, or crosstalk.

Subtitle timings also deserve caution. They are authored for reading and can lead or trail the audio by several hundred milliseconds, which is one reason the pipeline uses subtitles to find missing words and leaves the timing to Whisper.

## Muting only the dialogue

The muting method depends on the channel layout of the selected track. The pipeline selects the default English track and, among equals, the one with the most channels.

| Source layout | Method | Effect during a mute window |
|---|---|---|
| 5.1, 7.1, and other layouts with a center channel | `center` | Only the center channel is silenced; music and effects in the other channels continue |
| Stereo | `midside` | The mix is replaced by its side signal, `0.5·(L−R)` and its inverse, which cancels center-panned dialogue |
| Mono and unknown layouts | `mute` | All channels are silenced |

For the `center` method, the ffmpeg graph splits the track with `channelsplit`, runs the center channel through a named `volume` filter, and rejoins the channels with `join`. The `join` filter receives an explicit channel map, because it otherwise routes inputs by channel name in a way that can reorder them. For `midside`, the graph splits the stereo signal, gates the original and side paths in opposite directions, and recombines them with `amix=normalize=0`. If the dialogue contributes the same signal to L and R, subtraction eliminates it. The same arithmetic eliminates any music common to both channels. A voice with unequal levels or a delay between channels remains audible.

The mute windows are delivered to the volume filters through `asendcmd`, which reads a command file of timestamped volume changes. `asetnsamples=n=480` at 48 kHz divides the audio into 10 ms frames, which sets the timing granularity of each switch. Each hit is padded by 100 ms before the word and 150 ms after it. Windows shorter than 250 ms are widened around their midpoint, and windows less than 150 ms apart are merged into one.

The output is encoded as E-AC-3 at 640 kb/s for surround, 256 kb/s for stereo, and 192 kb/s for mono. ffmpeg’s native E-AC-3 encoder supports at most 5.1 channels, and a 7.1 source is therefore folded down to 5.1 for the clean track. A two-hour surround track produces a sidecar of roughly half a gigabyte.

## Writing sidecars Jellyfin can pair with the film

By default, clean-audio writes files beside the video and leaves the video untouched:

```text
Die Hard 2 (1990).mkv
Die Hard 2 (1990).en.Clean.mka          English (Clean)
Die Hard 2 (1990).en.Clean.srt          redacted subtitles
Die Hard 2 (1990).en.Clean-Light.mka    English (Clean - Light)
Die Hard 2 (1990).en.Clean-Light.srt
```

Jellyfin’s external-file naming convention parses `.en.Clean` as language `en` and title `Clean`, and lists the file as an additional audio track for the film. `mkvmerge` writes the sidecar with `--sync` set to the source track’s start offset, which keeps the external audio aligned with the video during playback. Before the temporary file is renamed into place, `ffprobe` confirms that it contains exactly one audio stream and that its duration is within two seconds of the film’s. The redacted subtitle file replaces each matched word with an em dash.

The __Light__ variant limits muting to two word families in the strong tier. It is rendered from the same transcript and the same subtitle-rescue hits, matched again against the narrower tiers. In _Die Hard 2_, the default track mutes 154 words and the Light track mutes 70.

For Plex, which does not load external audio files, `output=track` remuxes the clean track into the video container through a hidden temporary copy. That mode verifies the stream count, the duration, and the video codecs before it replaces the original, and it refuses to start without free space equal to the file size plus a margin.

## The MCP server

clean-audio is a [FastMCP](https://github.com/modelcontextprotocol/python-sdk) server on streamable HTTP with bearer-token authentication. It exposes `clean_find`, `clean_inspect`, `clean_start`, `clean_status`, `clean_report`, `clean_cancel`, `clean_remove`, `clean_list`, and `clean_wordlist`. A single worker thread processes jobs in order, and a second job for a path that is already queued or running is rejected. The job records survive a pod restart; any job interrupted mid-run is requeued.

The container image is `python:3.13-slim` with ffmpeg 7.1 and MKVToolNix. In Kubernetes, the pod runs as UID 1026, GID 100, matching the media library’s owner on the Synology share. It mounts the library through NFS at the same paths Plex uses, `/movies`, `/tv`, and the two documentary roots, and rejects any path that resolves outside them. Job state, reports, transcripts, and a registry of written sidecars live on a Longhorn volume. The registry lets `clean_list` report orphaned sidecars without walking the NFS share. The pod joins the Linkerd mesh, and its ingress policy admits only the Envoy gateway and the n8n namespace.

Finished jobs post a short notice to the Matrix Media room through a Hookshot generic webhook.

## The n8n workflow

n8n holds the workflow as `mediaFilebotEvt1`. I maintain the workflow in Git. A Python script assembles the JSON from JavaScript files kept in git, and the deployment loads that JSON through a ConfigMap. The following excerpt shows the polling and retry branches.

```text
FileBot webhook → Parse events → Switch on event type
  moved:                      Start clean-audio dry run → Wait (3 min) → Check job → Finished?
                                                           ↑______________ wait ___|
                                                           report → Notify (Write link)
                                                           give_up → Notify still running
  failed / skipped / run_failed:  Notify failure (Retry link)
```

The __Write clean audio__ button is a signed URL. n8n computes an HMAC-SHA256 over the sorted query parameters, including an `exp` timestamp 48 hours in the future, and compares signatures in constant time when the link is opened. A `GET` request only renders a confirmation page; the action runs on the subsequent `POST`. Matrix clients that fetch link previews therefore cannot trigger a write. Messages that carry a signed action are routed to a dedicated Matrix Actions room with the Media label in their title, which keeps every pending decision in one place.

FileBot failures take the alternate branch. A failed or skipped import produces a __Retry__ link, which asks the watcher sidecar to remove the file from AMC’s exclude list, and AMC processes it again on its next pass.

## Measured results

I bypassed the transcript cache for a dry run of _Jingle All the Way_ (1996). The GB10 transcribed 93.7 minutes of dialogue and background audio in 172 seconds, or 32.7 times real time. Whisper returned 6,368 words, three of which matched the default lists.

I spent considerably more time waiting for ffmpeg to extract the audio than I did waiting for Whisper. The audio packets are interleaved with the video in a 27 GB Matroska file on an NFS share. During the 785 seconds required to read and demultiplex the file, ffmpeg accumulated only 28 seconds of CPU time. Two days earlier, the same extraction took 199 seconds.

Embedded subtitles incur another read of the container. On _Die Hard 2_, I spent 210 seconds extracting the subtitle stream and only 27 seconds transcribing the 42 cues that warranted a second pass. I could eliminate that additional read by mapping both streams to separate outputs in the same ffmpeg invocation.

_Jingle All the Way_ also exposes a gap in the subtitle check. Its only English subtitles are PGS bitmaps, which carry images of text and give the matcher nothing to compare.

_Runner_ exercised the stream selector. Its default audio track is a Russian dub, and the pipeline passed over it for the first English track. The default disposition alone would have selected the dub.

### How I got an eleven-minute transcript of a 97-minute movie

The dry run of _National Lampoon’s Christmas Vacation_ (1989) identified one word to mute and left 40 subtitle cues unresolved. I was initially more interested in what Whisper had missed. The first transcript contained 277 words. I bypassed the cache and ran the job again. Whisper returned 557 words, all within the first eleven minutes.

The first request took 15 seconds. Each of the remaining nine took less than a second. I went back to the intermediate file. Within the first 90 seconds of extraction, `speech.flac` had stopped growing, although ffmpeg continued reading the MKV for another quarter of an hour and ultimately exited with status 0.

At approximately 10:20, the Matroska demultiplexer reported an invalid EBML element at byte 4,505,931,582. It returned no subsequent audio packets. A run of zeros began at byte 4,505,731,072, and every block I sampled thereafter, including one near the end of the 42.49 GB file, contained only zeros. That left nearly 38 GB of suspect data. The samples were consistent with an incomplete, preallocated file. They could tell me very little about how it got into the library.

I had already allowed a two-second discrepancy between a finished audio track and the movie. I had neglected to make the same comparison on the way into Whisper. By the time the output check could have caught the problem, I would already have received a perfectly plausible dry-run report in Matrix.

In the local revision of `pipeline.py`, I use `ffprobe` to read the duration of the extracted FLAC before submitting the first chunk. The duration must be positive and within two seconds of the container duration. The same check applies when the subtitle pass needs the FLAC. A failure stops the job before Whisper receives that audio.

I also changed the transcript cache key. In addition to the path, audio stream ordinal, rounded duration, and model identifier, it includes the source file’s size, modification time in nanoseconds, and a version identifying the duration check. Otherwise, the next request for this movie could have retrieved the same 557 words without ever extracting the audio again.

## How to run this yourself

I would start with one movie and leave FileBot, n8n, and Matrix out of the first run. Their contribution is to start a job when a file arrives and put the result in front of me. An MCP client can make the same calls directly.

### Prepare the host and the library

This example assumes an x86-64 Linux host with an NVIDIA GPU, a working driver, the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html) configured for Docker, and Docker Compose 2.30 or later. The upstream CUDA image is sufficient for this example. The arm64 build described earlier is specific to my hardware.

You will also need Git, OpenSSL, curl, a running Jellyfin server, and an MCP client that supports Streamable HTTP and a bearer token. The clean-audio Dockerfile installs Python, ffmpeg, ffprobe, and MKVToolNix. I keep the model cache, job history, and temporary audio outside the Jellyfin library.

```sh
git clone https://github.com/RobertDWhite/clean-audio-mcp.git
cd clean-audio-mcp
git checkout 9f5aba7
mkdir -p movies state scratch models
printf '%s\n' movies state scratch models .git >> .dockerignore
export LOCAL_UID="$(id -u)" LOCAL_GID="$(id -g)"
export MCP_TOKEN="$(openssl rand -hex 32)"
```

Use the same shell for the commands below. Copy one movie you own into `movies` as `Example.mkv`. If you have matching English text subtitles, name them `Example.en.srt`. Give Jellyfin read access to that directory and add it as a Movies library. If Jellyfin runs in another container, mount the same host directory there as well. Only clean-audio needs write access to create the sidecars.

### Start the transcription and audio services

Save the following as `compose.yaml` alongside the Dockerfile. Both services run under your local user and group IDs. Docker resolves `speaches` on the Compose network. The only published port is the MCP service on the host’s loopback interface.

```yaml
services:
  speaches:
    image: ghcr.io/speaches-ai/speaches:0.8.3-cuda
    user: "${LOCAL_UID:?}:${LOCAL_GID:?}"
    gpus: all
    environment:
      HF_HOME: /models
      WHISPER__INFERENCE_DEVICE: cuda
      WHISPER__COMPUTE_TYPE: float16
      WHISPER__TTL: "-1"
      ENABLE_UI: "false"
    volumes:
      - ./models:/models
  clean:
    build: .
    user: "${LOCAL_UID:?}:${LOCAL_GID:?}"
    ports:
      - "127.0.0.1:8080:8080"
    environment:
      MCP_TOKEN: "${MCP_TOKEN:?}"
      WHISPER_URL: http://speaches:8000/v1
      WHISPER_MODEL: deepdml/faster-whisper-large-v3-turbo-ct2
      ALLOWED_ROOTS: /movies
      DEFAULT_OUTPUT: sidecar
    volumes:
      - ./movies:/movies
      - ./state:/state
      - ./scratch:/scratch
```

Download the checkpoint once into the mounted cache, then start both containers.

```sh
docker compose run --rm --entrypoint python speaches -c \
  'from huggingface_hub import snapshot_download; snapshot_download("deepdml/faster-whisper-large-v3-turbo-ct2")'
docker compose up -d --build
docker compose ps
curl -fsS http://127.0.0.1:8080/healthz
```

An `ok` response establishes that the MCP process is listening. The first transcription exercises the model and the GPU. If either service fails to start, inspect `docker compose logs speaches clean`. The token lasts for the current shell session. Store it in a password manager if you intend to reuse it when recreating the containers.

### Inspect, transcribe, and listen

On the same host, connect your MCP client to `http://127.0.0.1:8080/mcp`. Configure the Authorization header with `Bearer ` followed by the value of `MCP_TOKEN`. The examples below pair each tool name with its JSON arguments. The path is the one visible inside the clean-audio container.

```text
clean_inspect  {"path":"/movies/Example.mkv"}
clean_start    {"path":"/movies/Example.mkv","dry_run":true,"output":"sidecar","extra_variants":false}
clean_status   {"job_id":"ID_FROM_CLEAN_START"}
clean_report   {"job_id":"ID_FROM_CLEAN_START"}
```

Check the selected language and channel layout before starting the job. Substitute the returned `job_id` in both subsequent calls and wait for `done` before requesting the report. I review the timestamps and unresolved subtitle cues, particularly near the end of the movie. The public revision pinned above predates my local duration check. A report whose timestamps stop after the opening scenes warrants a look at the source audio before proceeding.

For the first write, I disable the Light variant to keep the result to one additional soundtrack. Submit the following call and poll `clean_status` with the new job ID.

```text
clean_start    {"path":"/movies/Example.mkv","dry_run":false,"output":"sidecar","extra_variants":false}
```

Once the job finishes, look for `Example.en.Clean.mka` beside the movie. Run a library scan in Jellyfin, select the Clean audio track, and play a few seconds on either side of a reported interval. Switch back to the original track and replay the same passage. On a 5.1 source, listen for continuity in the other channels and check that the next line of dialogue begins in sync with the picture.

## Limitations

- __Recognition gaps.__ Whisper misses short, shouted, or masked words. The subtitle cross-check recovers some and lists the rest. A film whose English subtitles exist only as PGS or VobSub bitmaps has no such check; optical character recognition of those tracks would close that gap.
- __Duration and intelligibility.__ An hour of silence occupies an hour in a FLAC file. The duration check catches a truncated extraction, but it cannot identify missing dialogue in a full-length recording. I have left words per minute out of the acceptance criteria because a long musical passage can legitimately contain very little speech.

- __Hard gates.__ Volume changes switch within a single 10 ms frame without a crossfade. On sustained center-channel music, a mute can be audible as a brief gap.
- __Stereo cancellation is approximate.__ The `midside` method removes center-panned material and leaves off-center dialogue partly audible.
- __Renames orphan sidecars.__ When Radarr or Sonarr upgrades or renames a film, its sidecars keep the old name. `clean_list orphans_only=true` finds them; the remedy is a new run on the new file and `clean_remove` on the orphan.
- __Jellyfin discovery.__ The server can notify Jellyfin of new files through `/Library/Media/Updated`, but the deployment currently has no Jellyfin API key configured. New sidecars appear after the next scheduled library scan.
- __Track selection.__ Both tracks are tagged English, and Jellyfin’s language preference cannot choose between them. A viewer selects __Clean__ once per title or enables _Remember audio selections_.

## Source

- Server and pipeline: [RobertDWhite/clean-audio-mcp](https://github.com/RobertDWhite/clean-audio-mcp)
- Model: [deepdml/faster-whisper-large-v3-turbo-ct2](https://huggingface.co/deepdml/faster-whisper-large-v3-turbo-ct2), served by [speaches](https://github.com/speaches-ai/speaches)
