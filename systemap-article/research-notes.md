# Systemap: research notes (2026-12-09)

Source: systemap.app home, /try, /templates, and three guides (animate-system-design-diagram,
architecture-diagram-to-video-powerpoint, claude-chatgpt). This is all the site's own copy and has not been checked hands-on yet.
/try is a JS app, so the fetch saw only "Loading… Opening the editor…".

## What it is
- Tagline: "Draw your architecture. Press play."
- Subhead: "Diagrams that animate: schemas, auth flows, request paths - drawn in the browser, exported as video or PowerPoint."
- Pitch: a static diagram shows the parts. An animated one shows "which request goes where, in what order, and what breaks."
- Version v1.0.4.

## Editor features
- Icon palette (Networking, AI & LLM, ...), shapes, text, tables. Connect two icons by dragging the green "spike".
- Packets: dots that travel along a connection, one per request, each placed on a timeline.
- Node states over time: Broken, Glow, Dimmed, plus badges.
- "⧗ Beats" timeline (drag to retime). "▶ Preview" plays the page exactly as the export captures it.
- Multiple pages. "Link to page" plus a double-click drills into the linked page (overview → service).
- "⌗ Import SQL": CREATE TABLE statements become an ER diagram, and a query can walk through the tables.
- "✦ Generate": one sentence becomes a draft diagram. Uses your own Claude or OpenAI key, which stays in the browser.
- About 30 templates (Sharding, Sessions vs JWT, OAuth PKCE, Kafka pipeline, RAG chatbot, incident runbook...), all Creator-only.

## Exports
- MP4: pages play in order. The first page sets the aspect: 16:9 desktop or 9:16 for Shorts and Reels.
- PPTX: one slide per page. Animated pages are embedded as MP4. Node links become clickable chips, and the speaker notes name each page.
- PNG: free, no watermark. Share: a read-only link that plays the diagram.

## MCP integration
- Endpoint https://systemap.app/api/mcp. No auth.
- Tools: animated diagram (2–8 components, ≤12 messages), DB schema (≤12 tables, ≤16 cols), flowchart (≤10 steps, ≤14 arrows).
- An over-limit request is rejected, and the assistant is asked for a smaller diagram (no silent truncation).
- Returns an image with Play plus a private link valid for 7 days. "Open in the editor" makes an editable copy.
- Keeps only the diagram's kind, title, content and timestamps, for 7 days.
- Setup per https://systemap.app/guides/claude-chatgpt (rechecked 2026-12-14, not verified in Claude):
  Claude: Customize → Connectors (older layout: Settings → Connectors) → + → Add custom connector,
  OAuth fields under Advanced settings empty. ChatGPT: Developer mode, Add custom MCP server, No authentication.

## Pricing
- Free: full editor, PNG, 720p video with a watermark. Saving and video need a free account.
- Creator, from $9/mo: 1080p without the watermark, videos up to 3 min, PPTX, all sounds, templates.

## Gaps / not supported (per site)
- No import from code, cloud, Terraform, K8s or OpenAPI. No SVG, Mermaid or draw.io export.

## To verify hands-on before writing
- Editor UX in /try, the MCP connector in Claude, and export quality (720p watermark), plus screenshots and GIFs.
