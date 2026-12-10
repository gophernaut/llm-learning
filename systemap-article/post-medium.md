<!--
Medium version. Shorter than post-hugo.md; the blog is the original.
Set the canonical link to the antonau.tech URL (Story settings → Advanced → canonical link).
Upload images from img/ in place of each ![...](img/...) line, with the alt text as the caption.
-->

*Originally published on [antonau.tech](https://antonau.tech/posts/2026/12/animated-agent-pipeline-systemap/).*

# Trying Systemap: I Animated My Agent Pipeline Diagram

## A tool for diagrams that play like a video, tested on four AI agents and one broken cluster

![The incident-response pipeline animated in Systemap: an alert reaches Triage, the agents pass reports along, and the cluster goes from broken to healthy after the Reviewer's rollback](img/swarm-animated.gif)

A few days ago I came across [Systemap](https://systemap.app). The pitch is "Draw your architecture. Press play.": you draw boxes and arrows, then put requests on a timeline as dots that travel along the arrows, and you can mark a component as broken and later as fine again. The diagram plays like a short video.

I had a good project to try it on. Some time ago I built a small Go experiment where four AI agents triage a production incident, one after another. Its README diagram is this:

```
alert  →  Triage  →  Diagnostics  →  Remediation  →  Reviewer  →  on-call
```

It's correct, and it says almost nothing. The interesting part of the design is who may do what. Triage and Diagnostics can only read the cluster. Remediation can suggest a fix but can't run it. The Reviewer checks the suggestion against a policy written in Go, pages a human, and touches production only after that human says yes. None of that shows up in a row of arrows.

## Letting the MCP server draw it

Systemap has an MCP server (`https://systemap.app/api/mcp`, no sign-in), so you can add it to Claude or ChatGPT as a connector and ask for a diagram in plain words. Behind the chat there's a strict schema: 2 to 8 components, at most 12 messages in order, and about 80 icons. There's even one for an "agent".

My pipeline needed exactly eight nodes. The draft came back with everything I asked for, in the right order:

![The MCP draft: the right parts, but the Reviewer sits between Triage and Diagnostics](img/mcp-preview.png)

Except the layout. The agents came out as Triage, Reviewer, Diagnostics, Remediation, which is almost funny for a pipeline that's all about order. A few labels also landed on top of each other.

I also tried nine nodes, expecting it to quietly drop one. It didn't. It refused with "nodes has 9 items. The maximum is 8." I'd much rather get that than find out in a review that a component is missing.

## Fixing it by hand

"Open in the editor" copies the draft into a browser editor, still without an account. I dragged the agents into the right order, and the arrows and dots followed.

Then came the part I liked most. You move the playhead to a moment, click a component and say what happens to it from then on: Broken, Glow or Dimmed. I made the cluster broken from the start and had it glow once the Reviewer's rollback reached it, at about 18.6 seconds. My first try looked silly: states stack, so the cluster glowed *and* kept its red cross until I also switched Broken off.

![The final frame: the agents in order, and the cluster healthy after the rollback](img/swarm-healed.png)

The GIF at the top is the result. What I didn't expect: you actually see the read-only agents go to the cluster and come back without changing anything, and you see the Reviewer stop and wait for a person before the rollback. In the README, "human in the loop" is a label. Here you sit through the wait.

## What's free

I stayed on the free tier. You get the full editor with no sign-up, and the PNG export has no watermark. Video is 720p with a watermark and needs a free account. There's also a "Backup file" button that saves the diagram as about 10 KB of JSON. I'd commit that next to the code, because the MCP links expire after a week. The paid plan, from $9 a month, adds 1080p without the watermark, PowerPoint export and templates. I didn't try those.

## What bugged me

It doesn't read your code, Terraform or Kubernetes manifests. You type every component in yourself, so the diagram drifts when the system changes. The exports are images and video, not SVG or Mermaid, so you can't review a change as a diff. And in my test the MCP drafts needed a few minutes of dragging before I'd show them to anyone.

## Would I use it again?

For most diagrams, no. Boxes and arrows are fine for showing what talks to what. But for flows where order and permissions are the point, like auth, retries and agent pipelines, I think I'll come back to it. Twenty seconds of watching one request go through and one failure get fixed explained my project better than its README does.

*The pipeline's code is on [GitHub](https://github.com/gophernaut/llm-learning/tree/main/incident-response-swarm). The full version, with the MCP call and the agent code, is on [antonau.tech](https://antonau.tech/posts/2026/12/animated-agent-pipeline-systemap/).*
