# notebooklm-splitter

Split videos into NotebookLM-ready parts (≤ 60 min, ≤ 200 MB) using `ffmpeg` stream-copy. No re-encoding, lossless, fast.

## Why

NotebookLM caps local file uploads at **200 MB per source**. Long lecture recordings, course videos, and webinars routinely exceed that. This script splits each input into ordered parts that each fit under the cap, then names them `{original} - Part 01.mp4`, `Part 02.mp4`, etc. — alphabetical sort matches play order.

## Requirements

- **Python 3.8+** (standard library only; no `pip install` step)
- **`ffmpeg` and `ffprobe` on PATH**
  - macOS: `brew install ffmpeg`
  - Debian/Ubuntu: `sudo apt install ffmpeg`
  - Windows: download from <https://ffmpeg.org/download.html> or `winget install ffmpeg`

## Install (CLI users)

```bash
git clone https://github.com/hencray/notebooklm-splitter.git
cd notebooklm-splitter
```

That's it. No build step.

## Usage

Single file:
```bash
python video_splitter.py path/to/lecture.mp4
```

Directory (recursive — splits any video under the path that exceeds the limits):
```bash
python video_splitter.py path/to/course/
```

Preview without writing anything:
```bash
python video_splitter.py path/to/course/ --dry-run
```

Output looks like:
```
path/to/course/Module 1 - Intro.mp4   12.3 min   72 MB    -> skip (under limits)
path/to/course/Module 2 - Deep Dive.mp4   222.6 min   1148 MB    -> 7 parts x ~36.8 min
```

After a real run, the parts sit alongside the original:
```
path/to/course/
├── Module 2 - Deep Dive.mp4              ← untouched
├── Module 2 - Deep Dive - Part 01.mp4
├── Module 2 - Deep Dive - Part 02.mp4
└── ...
```

## Flags

| Flag | Default | Purpose |
|---|---|---|
| `--max-duration-min` | `60` | Hard duration ceiling per part (minutes). |
| `--max-size-mb` | `200` | Hard size ceiling per part (MB). NotebookLM's hard cap. |
| `--safety-margin` | `0.05` | Fractional headroom against the size ceiling. `0.05` → target 190 MB. |
| `--dry-run` | off | Print the split plan per file; don't call ffmpeg. |
| `--force` | off | Re-split even if part files already exist (deletes stale parts first). |
| `--delete-original` | off | Delete the source file after all parts verify successfully. |

If a part still exceeds the size cap after a recursive sub-split fallback, the script prints a `WARNING:` line — re-run that file with `--safety-margin 0.10` for more headroom.

## Install (Claude Code users)

This repo is also a Claude Code plugin. Install it via:

```
/plugin install hencray/notebooklm-splitter
```

After install, in any conversation say something like *"split these videos for NotebookLM"* or hand Claude a path. The bundled skill activates, runs `--dry-run` first, asks for confirmation, then runs the real split. `ffmpeg` still needs to be on PATH.

## How it works

Size-aware greedy splitting: ffprobe measures duration and size, then per-part target duration is `min(60 min, (max_size × (1 - safety_margin)) / bitrate)`. Each part is a `ffmpeg -c copy` stream-copy from the original — no re-encoding, runs at >3000× realtime on most files. After splitting, each part is verified with ffprobe; any part still over the size cap is recursively sub-split (up to 3 passes) before warning.

## Tests

```bash
python -m pytest test_video_splitter.py -v
```

Tests cover the pure planning functions (split-plan computation, filename naming, ffmpeg command construction). They do not exercise actual ffmpeg — that is verified manually.

## License

MIT — see [LICENSE](LICENSE).
