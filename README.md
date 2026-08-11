# LABXNOVA IMAGE CONVERTER - BAYENTICS

Vercel-ready single-image preparation tool.

Output validation:
- At least 1 MiB (1,048,576 bytes)
- Shorter side at least 1080 px
- Allowed ratios: 4:3, 3:4, 16:9, 9:16, 1:1, 3:2, 2:3, 4:5, 5:4, 21:9, 9:21

Pipeline:
1. Read EXIF orientation.
2. Select the mathematically closest allowed ratio.
3. Center-crop to that ratio.
4. Resize shorter side to 1080 px.
5. Export JPEG at quality 100.
6. If the JPEG is below 1 MiB, progressively upscale while preserving the exact ratio until it reaches 1 MiB.
7. Validate the final file on the server.
8. Return it to the browser for final checks and download.

Deploy by importing this repository into Vercel.
