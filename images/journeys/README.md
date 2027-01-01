# Journey media

`about-asa-oz-short.mp4` — the looping film on the About page (478×850, 72 s,
with its audio track). The poster image next to it is the first frame.

The About page has a sound button, so **keep the audio track** when re-encoding.

It is re-encoded rather than re-shot whenever the file changes, so the size
stays sane:

```bash
ffmpeg -i original.mp4 -c:v libx264 -preset slow -crf 22 \
       -pix_fmt yuv420p -c:a copy -movflags +faststart about-asa-oz-short.mp4
```

- `-c:a copy` keeps the source AAC track untouched. Do not pass `-an`: the
  sound control would have nothing to toggle. If the source audio is not AAC,
  use `-c:a aac -b:a 128k` instead.
- `crf 22` is the quality dial. At the time of writing the video is ~7.0 MB plus
  ~1.2 MB of AAC audio (down from the 13.5 MB original).
- `-movflags +faststart` puts the index at the front so the browser can start
  playing without downloading the whole file.

Check a re-encode before committing it:

```bash
ffmpeg -i original.mp4 -i new.mp4 -lavfi ssim -f null -   # SSIM All
ffmpeg -i original.mp4 -i new.mp4 -lavfi psnr -f null -   # PSNR average
```
