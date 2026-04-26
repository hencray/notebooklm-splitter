import os

from video_splitter import (
    build_split_cmd,
    compute_split_plan,
    existing_parts,
    part_filename,
    scan_directory,
)

MB = 1024 * 1024


def test_plan_no_split_needed():
    # 30 min, 50 MB → under both limits
    assert compute_split_plan(1800, 50 * MB) is None


def test_plan_boundary_exactly_at_limits():
    # Exactly 60 min and 200 MB → no split
    assert compute_split_plan(3600, 200 * MB) is None


def test_plan_90min_150mb_duration_binding():
    # 90 min, 150 MB — bitrate 1.67 MB/min, size non-binding
    # target = 3600 sec, N = 2
    plan = compute_split_plan(5400, 150 * MB)
    assert plan == [(0, 3600), (3600, 1800)]


def test_plan_4hr_240mb_duration_binding():
    # 240 min, 240 MB — size non-binding
    # target = 3600 sec, N = 4, each part exactly 3600 sec
    plan = compute_split_plan(14400, 240 * MB)
    assert plan == [(0, 3600), (3600, 3600), (7200, 3600), (10800, 3600)]


def test_plan_just_over_60min():
    # 61 min, 100 MB → 2 parts: full 60-min + 60-sec tail
    plan = compute_split_plan(3660, 100 * MB)
    assert plan == [(0, 3600), (3600, 60)]


def test_plan_size_constrained_90min_300mb():
    # 90 min, 300 MB → bitrate 3.33 MB/min
    # bitrate_bps = 300*MB / 5400 = 58254.222 bytes/sec
    # size_target = 200*MB * 0.95 = 190*MB = 199,229,440 bytes
    # dmax = 199,229,440 / 58,254.222 = 3420.0 sec exactly
    # target = min(3600, 3420) = 3420
    # N = ceil(5400 / 3420) = 2
    # parts: (0, 3420), (3420, 5400 - 3420 = 1980)
    plan = compute_split_plan(5400, 300 * MB)
    assert plan == [(0, 3420), (3420, 1980)]


def test_plan_size_heavy_45min_400mb():
    # 45 min, 400 MB → bitrate 8.89 MB/min, size binding
    # bitrate_bps = 400*MB / 2700 = 155,344.59 bytes/sec
    # dmax = 199,229,440 / 155,344.59 = 1282.5 sec
    # target = min(3600, 1282.5) = 1282.5 → int(1282.5) = 1282
    # N = ceil(2700 / 1282.5) = 3
    # parts: (0, 1282), (1282, 1282), (2564, 136)
    plan = compute_split_plan(2700, 400 * MB)
    assert plan == [(0, 1282), (1282, 1282), (2564, 136)]


def test_plan_realistic_ps60_v3():
    # PS60 Masterclass V3.0 - Improvements To The System.mp4
    # ffprobe: duration=13356 sec, size=1,203,834,065 bytes
    # bitrate ≈ 90,134 bytes/sec
    # dmax = 199,229,440 / 90,134.33 ≈ 2210.36 sec → int 2210
    # N = ceil(13356 / 2210.36) = 7
    # parts 0..5: (i*2210, 2210). last: (13260, 13356 - 13260 = 96)
    plan = compute_split_plan(13356, 1203834065)
    assert len(plan) == 7
    for i in range(6):
        assert plan[i] == (i * 2210, 2210)
    assert plan[6] == (13260, 96)


def test_plan_custom_safety_margin_tighter():
    # Same as size_constrained but with safety=0.10 → smaller target
    # size_target = 200*MB * 0.90 = 180*MB = 188,743,680 bytes
    # bitrate = 58,254.222 → dmax = 188,743,680 / 58,254.222 = 3240.0 sec
    # target = 3240, N = ceil(5400/3240) = 2
    # parts: (0, 3240), (3240, 2160)
    plan = compute_split_plan(5400, 300 * MB, safety_margin=0.10)
    assert plan == [(0, 3240), (3240, 2160)]


def test_plan_custom_max_duration():
    # Override max_duration_sec to 30 min (1800 sec)
    # 90 min, 100 MB (size non-binding)
    # target = 1800, N = 3
    plan = compute_split_plan(5400, 100 * MB, max_duration_sec=1800)
    assert plan == [(0, 1800), (1800, 1800), (3600, 1800)]


def test_plan_within_duration_tolerance_skips():
    # 60:05 (3605 sec), size non-binding — stream-copy slack, don't split
    assert compute_split_plan(3605, 100 * MB) is None
    # 60:29 (3629 sec) — still within tolerance
    assert compute_split_plan(3629, 100 * MB) is None


def test_plan_just_past_duration_tolerance_splits():
    # 60:31 (3631 sec), size non-binding — just past tolerance, do split
    plan = compute_split_plan(3631, 100 * MB)
    assert plan is not None
    assert len(plan) == 2
    assert plan[0] == (0, 3600)
    assert plan[1] == (3600, 31)


def test_plan_never_produces_zero_duration_tail():
    # 120:00 exactly with tiny stream-copy overage (e.g., 7200.5 sec) would
    # naively yield parts (0,3600), (3600,3600), (7200,0) — the trailing 0 must
    # be dropped. 7200.5 is within tolerance (<= 3600 + 30? 7200.5 > 3630), so
    # split IS triggered. Target 3600, n_parts = ceil(7200.5/3600) = 3, tail=0.
    plan = compute_split_plan(7200.5, 100 * MB)
    assert plan is not None
    for (_start, dur) in plan:
        assert dur >= 1, f"zero-duration part in plan: {plan}"
    # The tail that would be 0 is dropped, leaving only the two full-target parts
    assert plan == [(0, 3600), (3600, 3600)]


def test_part_filename_basic():
    assert part_filename("/path/foo.mp4", 1, 3) == "/path/foo - Part 01.mp4"
    assert part_filename("/path/foo.mp4", 3, 3) == "/path/foo - Part 03.mp4"


def test_part_filename_width_stays_2_under_10_parts():
    assert part_filename("/path/foo.mp4", 1, 5) == "/path/foo - Part 01.mp4"
    assert part_filename("/path/foo.mp4", 5, 5) == "/path/foo - Part 05.mp4"


def test_part_filename_width_2_for_10_to_99_parts():
    assert part_filename("/path/foo.mp4", 1, 11) == "/path/foo - Part 01.mp4"
    assert part_filename("/path/foo.mp4", 11, 11) == "/path/foo - Part 11.mp4"


def test_part_filename_width_3_for_100_parts():
    assert part_filename("/path/foo.mp4", 1, 100) == "/path/foo - Part 001.mp4"
    assert part_filename("/path/foo.mp4", 100, 100) == "/path/foo - Part 100.mp4"


def test_part_filename_preserves_spaces_and_dots():
    assert (
        part_filename("/down/Access A Trader/PS60 Masterclass V3.0.mp4", 1, 7)
        == "/down/Access A Trader/PS60 Masterclass V3.0 - Part 01.mp4"
    )


def test_part_filename_non_mp4_input_gets_mp4_output():
    # Per spec: always output .mp4 (stream copy from common input containers works)
    assert part_filename("/path/foo.mkv", 1, 3) == "/path/foo - Part 01.mp4"
    assert part_filename("/path/foo.webm", 1, 3) == "/path/foo - Part 01.mp4"


def test_build_split_cmd_structure():
    cmd = build_split_cmd(
        input_path="/down/foo.mp4",
        start_sec=3600,
        duration_sec=1800,
        output_path="/down/foo - Part 02.mp4",
    )
    assert cmd[0] == "ffmpeg"

    # -ss must come BEFORE -i (input-level seek, fast)
    ss_idx = cmd.index("-ss")
    i_idx = cmd.index("-i")
    assert ss_idx < i_idx
    assert cmd[ss_idx + 1] == "3600"
    assert cmd[i_idx + 1] == "/down/foo.mp4"

    t_idx = cmd.index("-t")
    assert cmd[t_idx + 1] == "1800"

    c_idx = cmd.index("-c")
    assert cmd[c_idx + 1] == "copy"

    assert "-y" in cmd
    assert "-avoid_negative_ts" in cmd
    avoid_idx = cmd.index("-avoid_negative_ts")
    assert cmd[avoid_idx + 1] == "make_zero"

    assert "-map" in cmd
    map_idx = cmd.index("-map")
    assert cmd[map_idx + 1] == "0"

    # output is always the final arg
    assert cmd[-1] == "/down/foo - Part 02.mp4"


def test_scan_directory_finds_videos_recursively(tmp_path):
    (tmp_path / "a.mp4").touch()
    (tmp_path / "b.txt").touch()
    subdir = tmp_path / "course"
    subdir.mkdir()
    (subdir / "lecture.mp4").touch()
    (subdir / "thumb.jpg").touch()
    deep = subdir / "deep"
    deep.mkdir()
    (deep / "vid.mkv").touch()

    found = scan_directory(str(tmp_path))
    names = sorted([os.path.basename(p) for p in found])
    assert names == ["a.mp4", "lecture.mp4", "vid.mkv"]


def test_scan_directory_covers_all_declared_extensions(tmp_path):
    for ext in ("mp4", "mkv", "webm", "mov", "m4v"):
        (tmp_path / f"video.{ext}").touch()
    (tmp_path / "ignored.avi").touch()  # not in declared list

    found = scan_directory(str(tmp_path))
    names = sorted([os.path.basename(p) for p in found])
    assert names == ["video.m4v", "video.mkv", "video.mov", "video.mp4", "video.webm"]


def test_scan_directory_excludes_existing_part_files(tmp_path):
    (tmp_path / "original.mp4").touch()
    (tmp_path / "original - Part 01.mp4").touch()
    (tmp_path / "original - Part 02.mp4").touch()

    found = scan_directory(str(tmp_path))
    names = [os.path.basename(p) for p in found]
    assert names == ["original.mp4"]


def test_existing_parts_finds_matching_only(tmp_path):
    original = tmp_path / "video.mp4"
    original.touch()
    (tmp_path / "video - Part 01.mp4").touch()
    (tmp_path / "video - Part 02.mp4").touch()
    (tmp_path / "video - Part 03.mp4").touch()
    # Unrelated file with similar prefix
    (tmp_path / "video_other.mp4").touch()
    # Another video's parts
    (tmp_path / "other - Part 01.mp4").touch()

    parts = existing_parts(str(original))
    names = sorted([os.path.basename(p) for p in parts])
    assert names == [
        "video - Part 01.mp4",
        "video - Part 02.mp4",
        "video - Part 03.mp4",
    ]


def test_existing_parts_empty_when_none(tmp_path):
    original = tmp_path / "video.mp4"
    original.touch()
    assert existing_parts(str(original)) == []
