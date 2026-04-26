import math
import os
import re
import subprocess
import sys
import argparse


MB = 1024 * 1024
DEFAULT_MAX_DURATION_SEC = 60 * 60
DEFAULT_MAX_SIZE_BYTES = 200 * MB
DEFAULT_SAFETY_MARGIN = 0.05
# Stream copy can produce output a few seconds past `-t` due to mid-file
# keyframe-aligned seek. NotebookLM has no hard duration cap, so parts that
# are slightly over the user-defined ceiling are acceptable; treat anything
# within DURATION_TOLERANCE_SEC of the ceiling as "effectively at the ceiling".
DURATION_TOLERANCE_SEC = 30


def compute_split_plan(
    duration_sec,
    size_bytes,
    max_duration_sec=DEFAULT_MAX_DURATION_SEC,
    max_size_bytes=DEFAULT_MAX_SIZE_BYTES,
    safety_margin=DEFAULT_SAFETY_MARGIN,
):
    """Compute split plan for a video.

    Returns a list of (start_sec, duration_sec) integer tuples, or None if no
    split is needed. Splits sequentially: parts 1..N-1 are target_sec seconds
    each; the last part covers whatever remains.
    """
    if duration_sec <= max_duration_sec + DURATION_TOLERANCE_SEC and size_bytes <= max_size_bytes:
        return None

    bitrate_bps = size_bytes / duration_sec
    size_target_bytes = max_size_bytes * (1 - safety_margin)
    dmax_size_sec = size_target_bytes / bitrate_bps
    target_sec_float = min(max_duration_sec, dmax_size_sec)
    target_sec = int(target_sec_float)
    if target_sec < 1:
        target_sec = 1

    n_parts = math.ceil(duration_sec / target_sec_float)

    plan = []
    for i in range(n_parts - 1):
        plan.append((i * target_sec, target_sec))
    last_start = (n_parts - 1) * target_sec
    last_duration = int(duration_sec) - last_start
    # Drop a 0-duration tail. Prevents runaway sub-splits when the parent's
    # duration is a multiple of target (plus fractional stream-copy overage).
    if last_duration >= 1:
        plan.append((last_start, last_duration))
    return plan if plan else None


def part_filename(original_path, part_num, total_parts):
    """Build the output path for a single part.

    Zero-pads part_num to width max(2, len(str(total_parts))). Always emits .mp4.
    """
    directory = os.path.dirname(original_path)
    stem = os.path.splitext(os.path.basename(original_path))[0]
    width = max(2, len(str(total_parts)))
    suffix = f" - Part {part_num:0{width}d}.mp4"
    return os.path.join(directory, stem + suffix)


def build_split_cmd(input_path, start_sec, duration_sec, output_path):
    """Build the ffmpeg argv list for one part.

    Uses `-ss` before `-i` for fast input-level seek. Stream copy + avoid
    negative timestamps so each part plays standalone.
    """
    return [
        "ffmpeg",
        "-y",
        "-ss", str(int(start_sec)),
        "-i", input_path,
        "-t", str(int(duration_sec)),
        "-c", "copy",
        "-avoid_negative_ts", "make_zero",
        "-map", "0",
        output_path,
    ]


VIDEO_EXTENSIONS = (".mp4", ".mkv", ".webm", ".mov", ".m4v")
_PART_SUFFIX_RE = re.compile(r" - Part \d+\.mp4$")


def _is_part_file(path):
    return bool(_PART_SUFFIX_RE.search(path))


def scan_directory(root):
    """Recursively find video files under root, excluding already-produced parts.

    Returns a sorted list of absolute paths.
    """
    found = []
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            if not name.lower().endswith(VIDEO_EXTENSIONS):
                continue
            if _is_part_file(name):
                continue
            found.append(os.path.join(dirpath, name))
    found.sort()
    return found


def existing_parts(original_path):
    """Return sorted list of existing `{stem} - Part NN.mp4` paths next to original."""
    directory = os.path.dirname(original_path)
    stem = os.path.splitext(os.path.basename(original_path))[0]
    pattern = re.compile(re.escape(stem) + r" - Part \d+\.mp4$")
    matches = []
    if not directory:
        directory = "."
    for name in os.listdir(directory):
        if pattern.match(name):
            matches.append(os.path.join(directory, name))
    matches.sort()
    return matches


def probe_video(path):
    """Return {duration_sec: float, size_bytes: int} via ffprobe."""
    size_bytes = os.path.getsize(path)
    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            path,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    duration_sec = float(result.stdout.strip())
    return {"duration_sec": duration_sec, "size_bytes": size_bytes}


def verify_part(path, max_duration_sec, max_size_bytes):
    """Check a written part satisfies both ceilings. Returns (ok, info).

    Allows DURATION_TOLERANCE_SEC slack on the duration ceiling to match
    compute_split_plan; size is enforced strictly (NotebookLM's hard cap).
    """
    info = probe_video(path)
    over_dur = info["duration_sec"] > max_duration_sec + DURATION_TOLERANCE_SEC
    over_size = info["size_bytes"] > max_size_bytes
    return (not (over_dur or over_size), info)


def die(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def check_tools():
    for tool in ("ffmpeg", "ffprobe"):
        try:
            subprocess.run([tool, "-version"], capture_output=True, check=True)
        except FileNotFoundError:
            die(f"{tool} not found in PATH. Install it: brew install ffmpeg")


def _tmp_part_path(original_path, index):
    """Path for a staging tmp file next to the original."""
    directory = os.path.dirname(original_path) or "."
    stem = os.path.splitext(os.path.basename(original_path))[0]
    return os.path.join(directory, f"{stem}.split-{index:04d}.mp4")


def _cleanup_tmp_files(original_path):
    """Delete any leftover `{stem}.split-NNNN.mp4` files from a prior run."""
    directory = os.path.dirname(original_path) or "."
    stem = os.path.splitext(os.path.basename(original_path))[0]
    prefix = f"{stem}.split-"
    for name in os.listdir(directory):
        if name.startswith(prefix) and name.endswith(".mp4"):
            os.remove(os.path.join(directory, name))


def _run_ffmpeg_split(input_path, start_sec, duration_sec, output_path):
    """Run one ffmpeg split. Dies on non-zero exit."""
    cmd = build_split_cmd(input_path, start_sec, duration_sec, output_path)
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        die(f"ffmpeg failed writing {output_path}:\n{result.stderr[-1000:]}")


def split_video(original_path, initial_plan, max_dur_sec, max_size_bytes, safety_margin, max_recursion=3):
    """Run initial split plus recursive sub-split for oversized parts.

    Always uses the ORIGINAL file as ffmpeg input (adjusting start offsets for
    sub-splits) so no quality loss from chained stream copies. Stages output in
    `{stem}.split-NNNN.mp4` temp files, then renames to the final continuous
    `{stem} - Part NN.mp4` numbering.

    Returns (final_paths, warnings) where warnings is [(path, probe_info), ...]
    for parts still over the limits after max_recursion sub-split passes.
    """
    tmp_counter = [0]

    def next_tmp():
        tmp_counter[0] += 1
        return _tmp_part_path(original_path, tmp_counter[0])

    # Phase 1: initial split of the original into temp files
    print(f"  initial split: {len(initial_plan)} parts")
    segments = []
    for i, (start, dur) in enumerate(initial_plan, start=1):
        tmp = next_tmp()
        print(f"    [{i}/{len(initial_plan)}] start={start}s dur={dur}s")
        _run_ffmpeg_split(original_path, start, dur, tmp)
        segments.append({"tmp": tmp, "start": start, "dur": dur})

    # Phase 2: verify each segment, recursively sub-split oversized ones
    for _depth in range(max_recursion):
        new_segments = []
        did_subsplit = False
        for seg in segments:
            ok, seg_info = verify_part(seg["tmp"], max_dur_sec, max_size_bytes)
            if ok:
                new_segments.append(seg)
                continue
            sub_plan = compute_split_plan(
                seg_info["duration_sec"],
                seg_info["size_bytes"],
                max_duration_sec=max_dur_sec,
                max_size_bytes=max_size_bytes,
                safety_margin=safety_margin,
            )
            if sub_plan is None or len(sub_plan) < 2:
                new_segments.append(seg)
                continue
            did_subsplit = True
            sub_size_mb = seg_info["size_bytes"] / MB
            print(
                f"  sub-split oversized part ({sub_size_mb:.0f} MB, "
                f"{seg_info['duration_sec']/60:.1f} min) into {len(sub_plan)} sub-parts"
            )
            for j, (sub_start, sub_dur) in enumerate(sub_plan, start=1):
                abs_start = seg["start"] + sub_start
                sub_tmp = next_tmp()
                print(f"    [{j}/{len(sub_plan)}] abs-start={abs_start}s dur={sub_dur}s")
                _run_ffmpeg_split(original_path, abs_start, sub_dur, sub_tmp)
                new_segments.append({"tmp": sub_tmp, "start": abs_start, "dur": sub_dur})
            os.remove(seg["tmp"])
        segments = new_segments
        if not did_subsplit:
            break

    # Phase 3: sort by start time, rename temp files to continuous Part NN
    segments.sort(key=lambda s: s["start"])
    total = len(segments)
    final_paths = []
    for i, seg in enumerate(segments, start=1):
        final = part_filename(original_path, i, total)
        os.rename(seg["tmp"], final)
        final_paths.append(final)

    # Phase 4: final verification sweep for warnings
    warnings = []
    for p in final_paths:
        ok, info = verify_part(p, max_dur_sec, max_size_bytes)
        if not ok:
            warnings.append((p, info))

    return (final_paths, warnings)


def format_size_mb(size_bytes):
    return size_bytes / MB


def format_minutes(seconds):
    return seconds / 60


def process_path(path, args):
    """Process a single file path: probe, plan, split (with recursive sub-split)."""
    try:
        info = probe_video(path)
    except (subprocess.CalledProcessError, ValueError) as e:
        print(f"{path}: ffprobe failed: {e}")
        return

    max_dur_sec = args.max_duration_min * 60
    max_size_bytes = args.max_size_mb * MB

    plan = compute_split_plan(
        info["duration_sec"],
        info["size_bytes"],
        max_duration_sec=max_dur_sec,
        max_size_bytes=max_size_bytes,
        safety_margin=args.safety_margin,
    )

    duration_min = format_minutes(info["duration_sec"])
    size_mb = format_size_mb(info["size_bytes"])

    if plan is None:
        print(f"{path}  {duration_min:.1f} min  {size_mb:.0f} MB  -> skip (under limits)")
        return

    avg_part_min = (info["duration_sec"] / len(plan)) / 60
    print(f"{path}  {duration_min:.1f} min  {size_mb:.0f} MB  -> {len(plan)} parts x ~{avg_part_min:.1f} min")

    if args.dry_run:
        return

    existing = existing_parts(path)
    if existing and not args.force:
        print(f"  skip: {len(existing)} part files already exist (use --force to re-split)")
        return

    if existing and args.force:
        for p in existing:
            os.remove(p)
        print(f"  cleaned {len(existing)} stale part files")
    _cleanup_tmp_files(path)

    final_paths, warnings = split_video(
        path, plan, max_dur_sec, max_size_bytes, args.safety_margin,
    )

    if len(final_paths) != len(plan):
        print(f"  finalized: {len(final_paths)} parts (initial plan was {len(plan)}; sub-splits applied)")

    for w_path, w_info in warnings:
        print(
            f"  WARNING: {os.path.basename(w_path)} still exceeds limits after sub-split: "
            f"{format_minutes(w_info['duration_sec']):.1f} min, "
            f"{format_size_mb(w_info['size_bytes']):.0f} MB"
        )

    if args.delete_original and not warnings:
        os.remove(path)
        print(f"  deleted original: {path}")


def main():
    parser = argparse.ArgumentParser(
        description="Split videos into NotebookLM-ready parts (<=60min, <=200MB).",
    )
    parser.add_argument("path", help="Video file or directory to scan recursively.")
    parser.add_argument(
        "--max-duration-min",
        type=int,
        default=DEFAULT_MAX_DURATION_SEC // 60,
        help="Hard duration ceiling per part in minutes (default: 60).",
    )
    parser.add_argument(
        "--max-size-mb",
        type=int,
        default=DEFAULT_MAX_SIZE_BYTES // MB,
        help="Hard size ceiling per part in MB (default: 200).",
    )
    parser.add_argument(
        "--safety-margin",
        type=float,
        default=DEFAULT_SAFETY_MARGIN,
        help="Fractional headroom against the size ceiling (default: 0.05).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the split plan per file without calling ffmpeg.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-split even if part files already exist (deletes stale parts first).",
    )
    parser.add_argument(
        "--delete-original",
        action="store_true",
        help="Delete source file after successful split.",
    )
    args = parser.parse_args()

    check_tools()

    if os.path.isfile(args.path):
        targets = [args.path]
    elif os.path.isdir(args.path):
        targets = scan_directory(args.path)
        print(f"Found {len(targets)} video files under {args.path}")
    else:
        die(f"Path not found: {args.path}")

    for target in targets:
        process_path(target, args)


if __name__ == "__main__":
    main()
