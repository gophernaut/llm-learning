# Systemap article: animating the incident-response-swarm pipeline

Article about [Systemap](https://systemap.app) (animated architecture diagrams), using
`../incident-response-swarm` as the example. Published only on antonau.tech (no Medium version).

## Files

| Path | What |
|---|---|
| `post-hugo.md` | The blog post, Hugo front matter, dated 2026-12-14. The blog's copy is posts/2026/12/animated-agent-pipeline-systemap.md |
| `img/` | Images for the post (served from `/images/systemap-swarm/` on the blog) |
| `swarm-diagram.systemap.json` | Systemap "Backup file" of the final, colored diagram. Open it in the editor with "⬆ Import file" |
| `research-notes.md` | What the site claims (from its own pages, 2026-12-09) |
| `research/mcp/` | Raw MCP session: `tools.json` (schemas), the tool-call request and response, the oversized test |
| `research/shots/` | Headless-browser screenshots and panel text dumps of the first (black-and-white) version |
| `research/color/` | The colored version: `swarm-colored.json` (recolored backup), the demo backup the color values came from, screenshots |

## Titles

1. **Trying Systemap: I Animated My Agent Pipeline Diagram** (used)
2. Diagrams That Move: Animating an AI Agent Pipeline with Systemap (first draft's title)
3. My Agent Pipeline Diagram Was Correct and Useless. Animating It Fixed That
4. Watch the Human in the Loop: Animated Architecture for an Agent Pipeline

## What was verified hands-on

- 2026-12-09, MCP server: `initialize`, `tools/list`, and `draw_animated_diagram` with the 8-node
  swarm (returned a WebP preview and a 7-day link); a 9-node call failed with
  `nodes has 9 items. The maximum is 8.`
- 2026-12-09, editor (headless Chromium via Playwright, no account): opened the draft, dragged nodes,
  set Broken at 0.0 s and "ok again · Glow" at 18.6 s, played it in Preview,
  Save PNG (2161×986, no watermark), Backup file (JSON).
- 2026-12-14, colors: the MCP schema has no color field and the draft is `"style": "plain"` with
  every node `"color": "text"`. The editor's demo backup uses `"style": "classic"` and the colors
  `blue`, `cyan`, `orange`, `purple`, `green`, `red`, `text` on nodes, frames, packets and replies.
  Recolored by editing the JSON and importing it back.
- 2026-12-14, the Claude connector page (the user's screenshot).
- `go test ./...` in incident-response-swarm passes.

**Not verified**: video export (needs a free account), PowerPoint (Creator), ✦ Generate (needs an
API key). The post attributes claims about these to the site.

## Optional follow-ups

- [ ] Sign up free and export the MP4 to check the 720p watermark claim.
- [ ] Polish the diagram (the two `via` labels near CLUSTER still touch): import
      `swarm-diagram.systemap.json`, edit, re-capture the GIF and `swarm-healed.png`.

## Updating the blog copy

```bash
B=~/projects/sites/my-blog
cp img/swarm-animated.gif img/mcp-preview.png img/editor-mcp-draft.png img/swarm-healed.png \
   img/claude-connector-card.png $B/static/images/systemap-swarm/
cp post-hugo.md $B/content/posts/2026/12/animated-agent-pipeline-systemap.md
cd $B && ./build.sh   # then commit content/, static/ and public/
```

URL: `https://antonau.tech/posts/2026/12/animated-agent-pipeline-systemap/`
