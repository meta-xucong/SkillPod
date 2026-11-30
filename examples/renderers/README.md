# Two-engine synthetic render acceptance

This test uses made-up content and a test audio tone. It does not use a cloud rendering API, client credentials, project assets or TTS. It does not install the skills into anyone's model client. The two engines produce separate 3-second cuts; the genuine, pinned Video Workflow Kit joins them into a frame-checked paced review.

In a throwaway Node project (Node 22 or newer), with permission to use the indicated software:

```bash
npm install --save-exact --ignore-scripts hyperframes@0.9.106 @remotion/cli@4.0.547 remotion@4.0.547 react@19.3.1 react-dom@19.3.1 gsap@3.14.2
```

Copy `remotion.jsx` to that Node project. Copy `hyperframes/index.html` into its `hyperframes` subdirectory, and copy `node_modules/gsap/dist/gsap.min.js` beside `index.html`. This project-relocated GSAP file is a runtime dependency and is not redistributed by Hub. Have a working Chromium-family binary and local FFmpeg / FFprobe ready.

```bash
DO_NOT_TRACK=1 npx --no-install remotion render remotion.jsx DeskLamp remotion.mp4 --browser-executable=/path/to/chrome --concurrency=1
DO_NOT_TRACK=1 HYPERFRAMES_NO_TELEMETRY=1 HYPERFRAMES_BROWSER_PATH=/path/to/chrome npx --no-install hyperframes render hyperframes --output hyperframes.mp4 --strict --no-best-effort --workers 1 --quality draft
```

On Windows, use PowerShell `$env:NAME='value'` for the environment variables and substitute the Windows browser path. Use the local CLI, not `--docker` or cloud render. Back in the Hub checkout, run:

```bash
python -m examples.renderers.assemble --kit /path/to/video-workflow-kit --remotion /path/to/remotion.mp4 --hyperframes /path/to/hyperframes.mp4 --out /path/to/paired.mp4
```

The approved Video Workflow Kit commit must have been fetched into that `--kit` repository. The smoke test executes only the pinned commit's Python modules in a scratch directory; no customer's workspace or model client is changed. Review success requires 144 video frames (24 fps), a 72-frame opening, preserved precomposed captions, and full audio/video decode. The test verifies an export chain, not the ability of every local client to orchestrate that chain.
