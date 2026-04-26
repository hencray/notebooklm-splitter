---
name: notebooklm-splitter
description: Use when the user wants to split video files to fit within NotebookLM's 200 MB / 60 min upload limits, or when a user hands you a video too large to upload to NotebookLM. Works on a single video file or a directory of videos. Requires ffmpeg and ffprobe on PATH.
---

# NotebookLM Splitter

Split video files into ordered parts that each fit within NotebookLM's 200 MB local-upload cap and a 60-minute per-part navigation rule. Uses `ffmpeg` stream-copy under the hood — no re-encoding, lossless, fast.

## When to invoke this skill

- User mentions NotebookLM uploads of a video that is "too big" or "won't upload".
- User asks to "split this video", "break this into parts under 200 MB", or similar.
- User hands you a video file path with the implicit goal of NotebookLM upload.
- User wants to batch-split a folder of recordings (e.g., a course or lecture series).

## Pre-flight

Before doing anything else, verify both `ffmpeg` and `ffprobe` are on PATH:

```bash
which ffmpeg ffprobe
```

If either is missing, tell the user how to install and **stop**. Do not attempt to install for them.

- macOS: `brew install ffmpeg`
- Debian/Ubuntu: `sudo apt install ffmpeg`
- Windows: download from https://ffmpeg.org/download.html or `winget install ffmpeg`

## How to call the script

The script is bundled with this plugin at `${CLAUDE_PLUGIN_ROOT}/video_splitter.py`. Run it as:

```bash
python "${CLAUDE_PLUGIN_ROOT}/video_splitter.py" <user-path> [flags]
```

**Always run with `--dry-run` first**, present the proposed split plan to the user, get confirmation, then run for real. Skip the dry-run gate only if the user explicitly says "just do it" or similar.

Example flow:

```bash
# 1. Show the user what would happen
python "${CLAUDE_PLUGIN_ROOT}/video_splitter.py" /path/to/video.mp4 --dry-run

# 2. After user confirms
python "${CLAUDE_PLUGIN_ROOT}/video_splitter.py" /path/to/video.mp4
```

## Reading the output

Each input file produces one summary line:

- `→ skip (under limits)` — file is already within both ceilings; nothing to do.
- `→ N parts × ~M.M min` — file will be split into N parts averaging M.M minutes each.

After a real run, the script writes parts named `{original stem} - Part 01.mp4`, `Part 02.mp4`, … next to the original.

**Surface any `WARNING: still exceeds limits` lines verbatim to the user.** That warning means a part remains over the size cap even after the recursive sub-split fallback. Suggest the user re-run that file with a tighter safety margin: `--safety-margin 0.10`.

## Common flag adjustments

| Flag | When to use |
|---|---|
| `--dry-run` | Always, on the first run, to preview the plan. |
| `--force` | When stale `Part NN.mp4` files exist from a prior split and the user wants a fresh re-split. Deletes old parts before splitting. |
| `--delete-original` | Only when the user explicitly opts in. Deletes the source file after all parts verify successfully. |
| `--max-size-mb 25` | When the user is targeting a different platform with a smaller upload cap (Discord, etc.) instead of NotebookLM. |
| `--safety-margin 0.10` | When a part hit the `WARNING: still exceeds limits` message on a previous run. |

## What not to do

- Do not modify `video_splitter.py` or "improve" it from inside the skill.
- Do not run the splitter on directories the user did not specify.
- Do not delete the original file unless the user explicitly opts in via `--delete-original`.
- Do not silently pass `--force` — always confirm with the user before deleting their part files.
