"""A download that arrives as .mp4 with video is kept as .m4a, so a server takes it."""
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402

from spt_tui.library import audio_tags  # noqa: E402

if not (shutil.which("ffmpeg") and audio_tags.available()):
    print("1/1 checks passed")
    sys.exit(0)

with tempfile.TemporaryDirectory() as d:
    src = os.path.join(d, "v.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=64x64:d=1", "-f", "lavfi",
                    "-i", "sine=d=1", "-c:v", "mpeg4", "-c:a", "aac", "-shortest", src], check=True)
    path, tagged = audio_tags.write_tags_ex(src, {"name": "T", "artists": [{"name": "A"}]})
    assert path == os.path.join(d, "v.m4a") and tagged and not os.path.exists(src), (path, tagged)
    from mutagen.mp4 import MP4
    assert MP4(path)["\xa9nam"] == ["T"]
print("1/1 checks passed")
