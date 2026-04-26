# Releasing

This repo is a public mirror of `video_splitter.py` from a private working copy. To release an update:

1. In this checkout, copy the latest `video_splitter.py` and `test_video_splitter.py` from the working copy:
   ```bash
   cp /Users/henrymartija/Documents/accessatrader/video_splitter.py ./video_splitter.py
   cp /Users/henrymartija/Documents/accessatrader/test_video_splitter.py ./test_video_splitter.py
   ```
2. Run the tests locally to confirm nothing broke in transit:
   ```bash
   python -m pytest test_video_splitter.py -v
   ```
3. Bump the `version` field in `.claude-plugin/plugin.json`. Semver: patch for fixes, minor for behavior changes, major for breaking flag changes.
4. Commit with a brief message describing what changed in the script:
   ```bash
   git add video_splitter.py test_video_splitter.py .claude-plugin/plugin.json
   git commit -m "release: vX.Y.Z — short description of the change"
   ```
5. Push to `main`:
   ```bash
   git push
   ```

No PRs, no tags required for v1. If the splitter ever grows non-trivially or contributors arrive, revisit.
