---
title: "Trying Systemap: I Animated My Agent Pipeline Diagram"
date: 2026-12-14T10:00:00+01:00
draft: false
featured: false
tags: ["ai-agents", "system-design", "mcp", "diagrams", "golang", "adk"]
summary: "I came across Systemap, a tool for diagrams that play like a short video, and tried it on the four-agent incident-response pipeline from an earlier experiment. Some of it worked better than I expected, and some of it needed a lot of dragging."
description: "Hands-on with Systemap, a browser tool for animated architecture diagrams: drawing a four-agent incident-response pipeline through its MCP server, fixing the auto-layout in the editor, adding failure and recovery states, and what the free tier really exports."
---

![The incident-response pipeline animated in Systemap: an alert reaches Triage, the agents pass reports along, and the cluster goes from broken to healthy after the Reviewer's rollback](/images/systemap-swarm/swarm-animated.gif)

A few days ago I came across [Systemap](https://systemap.app). Its homepage says "Draw your architecture. Press play.", and the idea is pretty much that: you draw boxes and arrows like in any diagram tool, then put requests on a timeline as little dots that travel along the arrows. You can also mark a component as broken at some point and as fine again later. The whole thing plays like a short video.

My first thought was that this was a toy. My second was that I had a perfect project to test it on.

Some time ago I built [incident-response-swarm](https://github.com/gophernaut/llm-learning/tree/main/incident-response-swarm), a small experiment in Go with Google's Agent Development Kit (ADK). Four agents triage a production incident one after another. The README has this diagram:

```
alert  →  Triage  →  Diagnostics  →  Remediation  →  Reviewer  →  on-call
           read-only    read-only       propose         policy + HITL
```

It's correct, but it doesn't explain much. The interesting part of that pipeline isn't the boxes. It's who's allowed to do what, and when. Triage and Diagnostics can only read the cluster. Remediation can suggest a fix but has no tool to run one. The Reviewer checks the suggestion against a policy written in Go, pages a human, and changes anything only after that human says yes. You can write "read-only" under an arrow, but you don't really *see* it.

So I wanted to know whether an animated diagram would do better. I tried it two ways: first I let Systemap's MCP server draw it from a description, then I fixed the result by hand in the editor.

## A quick reminder of what the pipeline does

An alert comes in: checkout is returning 502s. Triage looks at metrics and logs in a fake in-memory cluster and writes a `triage_report`. Diagnostics picks that up, digs through deploy history and writes `diagnostics_report`. Remediation reads both, asks `check_policy` whether its idea is even allowed, and writes `remediation_plan`. Then the Reviewer runs `check_policy` again, because it shouldn't take Remediation's word for it, pages on-call and calls `execute_remediation`. ADK doesn't run that tool until a human confirms it:

```go
// tools/kit.go
exec, err := functiontool.New(functiontool.Config{
	Name:                "execute_remediation",
	RequireConfirmation: true,
}, k.executeRemediation)
```

In the demo scenario, `payments-svc` keeps getting OOM-killed after the `1.14.0` deploy, and the right fix is a rollback (a restart doesn't change the image). For a diagram that's a nice little story: the cluster starts broken, four agents and one human pass things along, and at the end it's healthy again.

## First attempt: let the MCP server draw it

Systemap has an MCP server at `https://systemap.app/api/mcp`, with no sign-in. You add it to Claude or ChatGPT as a custom connector (Systemap has a [setup guide](https://systemap.app/guides/claude-chatgpt) for both) and then just ask for a diagram in chat.

![Claude's settings page for the Systemap custom connector: connected to https://systemap.app/api/mcp, with three tools: draw_animated_diagram, draw_database_schema and draw_flowchart](/images/systemap-swarm/claude-connector-card.png)

Instead of asking in chat right away, I called the server directly to see exactly what it accepts. There are three tools: an ER schema, a flowchart, and `draw_animated_diagram`, the one I wanted. The schema is strict. You get 2 to 8 nodes and at most 12 flows, each node picks one of about 80 icons (there's even an `agent` icon), and you can draw up to three frames around groups of nodes. A flow can be marked as `"response": true`, which means the dot goes there and comes back on the same line, so a request and its reply are one flow.

Eight nodes turned out to be exactly enough: the alert, four agents, the policy, the cluster and on-call. Here's roughly what I sent, with the boring parts cut:

```json
{"title": "Incident response swarm: one alert, four agents",
 "nodes": [
  {"id": "alert", "label": "ALERT", "icon": "bell"},
  {"id": "triage", "label": "TRIAGE", "icon": "agent"},
  ...
  {"id": "policy", "label": "POLICY (GO)", "icon": "shield"},
  {"id": "cluster", "label": "CLUSTER", "icon": "container"},
  {"id": "oncall", "label": "ON-CALL", "icon": "team"}],
 "flows": [
  {"from": "alert", "to": "triage", "label": "checkout 502s"},
  {"from": "triage", "to": "cluster", "label": "metrics, logs", "response": true},
  {"from": "triage", "to": "diagnostics", "label": "triage_report"},
  ...
  {"from": "reviewer", "to": "oncall", "label": "page + confirm?", "response": true},
  {"from": "reviewer", "to": "cluster", "label": "rollback payments-svc",
   "line": "dashed", "via": "execute_remediation (HITL)"}],
 "groups": [
  {"label": "ADK SequentialAgent",
   "nodes": ["triage", "diagnostics", "remediation", "reviewer"]},
  {"label": "Deterministic Go", "nodes": ["policy", "cluster"], "line": "dashed"}]}
```

What came back was a picture plus a private link that works for seven days without an account:

![The diagram Systemap's MCP server returned: correct nodes and frames, but the agents are in the order Triage, Reviewer, Diagnostics, Remediation, and three line labels overlap at the cluster](/images/systemap-swarm/mcp-preview.png)

Honestly, a mixed result. Everything I asked for is there: all the nodes, both frames, and the ten flows in the right order. But the auto-layout put the agents in the order Triage, Reviewer, Diagnostics, Remediation. For a pipeline whose whole point is the order, that's almost funny. Three labels also ended up on top of each other near the cluster, and the play button on the preview card covers "TRIAGE".

Out of curiosity I also sent nine nodes. I expected it to quietly drop one, and it didn't: the call failed with `nodes has 9 items. The maximum is 8.` I actually prefer that. If a component goes missing, I'd rather get an error than discover it during a review.

So the MCP route gave me a decent first draft in one request. Not something I'd put in front of people yet.

## Second attempt: fixing it by hand

The share page has an "Open in the editor" button that copies the diagram into the browser editor, still without an account. It's a fairly normal editor: icons on the left, page settings on the right, a timeline at the bottom.

![The Systemap editor with the MCP draft loaded: palette on the left, canvas in the middle, page settings and a timeline](/images/systemap-swarm/editor-mcp-draft.png)

First I dragged the agents into the right order and moved On-call to the end of the row, after the Reviewer that pages it. Connections and their dots follow the nodes, so nothing broke. With fewer crossing lines, the stacked labels mostly came apart. Two of them still touch a bit, and I left it like that.

The draft from the MCP server is black and white, and the request has no field for colors. In the editor every node, frame and packet has its own color, so I gave them meaning: the alert is red, the two read-only agents are blue, Remediation (which only proposes) is teal, and the Reviewer and on-call, the two that can actually act, are purple. The Go policy is green and the cluster is orange. Packets take the color of whoever sends them, and replies are green. I did this by editing the "Backup file" JSON and importing it back, which turned out to be faster than clicking through every node: each element has a `"color"` field with values like `"blue"` or `"purple"`.

Then came the part I actually liked. You move the playhead to some moment, click a node and say what happens to it from there on: Broken, Glow or Dimmed. I put the playhead at zero and marked CLUSTER as broken. That's `payments-svc` crash-looping before any agent has even looked.

Then I wanted it to heal at the end, just after the Reviewer's `rollback payments-svc` dot reaches the cluster, at about 18.6 seconds. My first try looked silly: states stack, so the cluster glowed *and* kept its red cross. You have to switch Broken off at the same moment you turn Glow on. After that the node's timeline reads `0.0s ✕ broken` and `18.6s ok again · ✦ glow`, which is what I meant in the first place.

![The final frame: the colored agents in pipeline order, and the orange cluster glowing with no broken marker after the rollback](/images/systemap-swarm/swarm-healed.png)

The GIF at the top of the post is the result, about 21 seconds. Watching it, I noticed something the static diagram never showed me: you see the read-only agents go to the cluster and come back with nothing changed. Then the Reviewer goes to the policy, then to a person, and only after that does anything touch production. In the README, "HITL" is four letters under an arrow. In the animation you actually sit there and wait for the human, and that's the closest I've come to showing what the design is about.

## What you get for free

I stayed on the free tier and never made an account. The editor is the full one, and the drawing is kept in your browser's storage. The "Visual" icon set is free. The "Technical" set and about 40 extra network icons (WAF, VPN, BGP and so on) are paid.

Save PNG gave me a 2161×986 image without a watermark. Video is another story: the Preview dialog says "Free · 720p + watermark", and exporting it needs a free account. I didn't export one. The GIF in this post comes from the preview, which is why you can see the faint "systemap.app" text across it.

The paid plan, called Creator, starts at $9 a month according to the site. It adds 1080p without the watermark, videos up to 3 minutes, templates, and PowerPoint export. The PowerPoint part is what tempts me: per the site, every page becomes a slide, animated pages are embedded as video, and links between pages become clickable. I haven't tried it, so take that from their docs, not from me.

The "Backup file" button I used for the colors is the small thing I liked more than I expected. It downloads the whole diagram as about 10 KB of JSON. The MCP link dies after a week and the free drawing lives in one browser, so I'd rather commit that file next to the code. That's where my diagrams should be anyway, and where they almost never are.

## What bugged me

It doesn't read anything from your code. No repo import, no Terraform, no Kubernetes manifests. Every node is there because someone typed it, so the diagram will drift as the system changes, like every hand-drawn diagram I've ever had.

The exports are pictures and video. There's no SVG, Mermaid or draw.io export, so a change to the diagram can't be reviewed as a diff. The JSON backup is the closest thing to a source file.

As for the MCP drafts, they get the parts right and the layout wrong, at least in my one test, so plan a few minutes in the editor before showing anyone. And the watermark on the free video is fine for an internal review. In a conference talk I'd notice it.

## Would I use it again?

For most diagrams, no. Boxes and arrows are fine when you only want to show what talks to what. But for things where order and permissions are the whole point, like auth flows, retries, and especially agent pipelines like this one, I think I'll come back to it. Twenty seconds of watching a request go through and a failure get fixed explained my project better than the table in its README.

If I do this again, I'll describe the system in chat, fix the draft in the editor, add the failure and the recovery, and commit the JSON next to the code.

The pipeline's code, tests and sample alerts are in [`incident-response-swarm/`](https://github.com/gophernaut/llm-learning/tree/main/incident-response-swarm). `go test ./...` runs without an API key, if you want to poke at it.
