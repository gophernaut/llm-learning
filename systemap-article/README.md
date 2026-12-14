# Systemap article: animating the incident-response-swarm pipeline

Article about [Systemap](https://systemap.app) (animated architecture diagrams), using
`../incident-response-swarm` as the example. The blog is the original; Medium is a shorter copy
with a canonical link back.

## Files

| Path | What |
|---|---|
| `post-hugo.md` | Blog post (about 1,930 words), Hugo front matter, `draft: false`, dated 2026-12-14; copied to the blog as posts/2026/12/animated-agent-pipeline-systemap.md |
| `post-medium.md` | Medium version (about 860 words), image paths relative to `img/` |
| `img/` | Images for both posts (see the mapping below) |
| `swarm-diagram.systemap.json` | Systemap "Backup file" of the final diagram. Open it in the editor with "⬆ Import file" |
| `research-notes.md` | What the site claims (from its own pages, 2026-12-09) |
| `research/mcp/` | Raw MCP session: `tools.json` (schemas), the tool-call request and response, the oversized test |
| `research/shots/` | Headless-browser screenshots, panel text dumps, the frames behind the GIF |

## Titles

1. **Trying Systemap: I Animated My Agent Pipeline Diagram** (used on the blog and Medium)
2. Diagrams That Move: Animating an AI Agent Pipeline with Systemap (first draft's title)
3. My Agent Pipeline Diagram Was Correct and Useless. Animating It Fixed That
4. Watch the Human in the Loop: Animated Architecture for an Agent Pipeline

## What was verified hands-on (2026-12-09)

- MCP server: `initialize`, `tools/list`, and `draw_animated_diagram` with the 8-node swarm
  (returned a WebP preview and a 7-day link); a 9-node call failed with
  `nodes has 9 items. The maximum is 8.`
- Editor (headless Chromium via Playwright, no account): opened the draft, dragged nodes,
  set Broken at 0.0 s and "ok again · Glow" at 18.6 s, played it in Preview,
  Save PNG (2161×986, no watermark), Backup file (JSON).
- `go test ./...` in incident-response-swarm passes.

**Not verified**: video export (needs a free account), PowerPoint (Creator), ✦ Generate (needs an
API key), and the Claude.ai connector UI. Claims about these in the posts are attributed to the site.

## Before publishing: TODO

- [x] Add the connector in Claude (done 2026-12-14; screenshot is the connector settings page), following https://systemap.app/guides/claude-chatgpt
      (it says: Customize → Connectors → + → Add custom connector, URL
      `https://systemap.app/api/mcp`, OAuth fields empty; not checked by me in Claude's UI).
      If the real path differs, you can mention it in the post. Ask for the pipeline and screenshot the
      card → `img/claude-connector-card.png`. Resolve the `TODO(author)` comment in `post-hugo.md`.
      The MCP draft in the post came from calling the server directly with the arguments in
      `research/mcp/swarm-args.json`, so Claude may choose differently.
- [ ] Optional: sign up free and export the MP4 to check the 720p watermark claim. A video
      could replace the GIF on Medium.
- [ ] Optional: polish the diagram further (the two `via` labels near CLUSTER still touch).
      Import `swarm-diagram.systemap.json`, edit, re-capture.
- [ ] The share link `systemap.app/open/4AMXE2YI…` expires around 2026-12-16. The posts
      don't link to it.

## Publishing on the blog

```bash
B=~/projects/sites/my-blog
mkdir -p $B/static/images/systemap-swarm
cp img/swarm-animated.gif img/mcp-preview.png img/editor-mcp-draft.png img/swarm-healed.png \
   $B/static/images/systemap-swarm/
cp post-hugo.md $B/content/posts/2026/12/animated-agent-pipeline-systemap.md
# set draft: false and the real date, then build public/ with plain `hugo` and commit
```

URL: `https://antonau.tech/posts/2026/12/animated-agent-pipeline-systemap/` (already used in
`post-medium.md`; update it there if the slug changes).

## Publishing on Medium

Same process as `../agents-micro-vm/article/medium-publishing.md`: publish on the blog first,
import or paste `post-medium.md`, upload the `img/` files in place of the image lines, set the
canonical link to the blog URL, and check it in the page source after publishing.
