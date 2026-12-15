import subprocess

import imageio_ffmpeg

subprocess.run(
    [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-loglevel",
        "error",
        "-y",
        "-framerate",
        "1/4",
        "-start_number",
        "1",
        "-i",
        "data/frame%d.png",
        "-vf",
        "fps=24",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "site/demo.mp4",
    ],
    check=True,
)
