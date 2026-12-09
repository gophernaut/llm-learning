---
title: "Diagrams That Move: Animating an AI Agent Pipeline with Systemap"
date: 2026-12-10T10:00:00+01:00
draft: true
featured: false
tags: ["ai-agents", "system-design", "mcp", "diagrams", "golang", "adk"]
summary: "A static diagram of an agent pipeline shows every box and arrow and still hides the one thing reviewers ask about: what happens in what order, and who is allowed to touch production. I animated mine with Systemap, first through its MCP server and then by hand in the editor."
description: "Hands-on with Systemap, a browser tool for animated architecture diagrams: drawing a four-agent incident-response pipeline through its MCP server, fixing the auto-layout in the editor, adding failure and recovery states, and what the free tier really exports."
---

![The incident-response pipeline animated in Systemap: an alert reaches Triage, the agents pass reports along, and the cluster goes from broken to healthy after the Reviewer's rollback](/images/systemap-swarm/swarm-animated.gif)

The diagram in my [incident-response-swarm](https://github.com/gophernaut/llm-learning/tree/main/incident-response-swarm) README is correct, and it doesn't explain anything:

```
alert  →  Triage  →  Diagnostics  →  Remediation  →  Reviewer  →  on-call
           read-only    read-only       propose         policy + HITL
```

The project is a four-agent triage pipeline in Go on Google's Agent Development Kit (ADK). Its whole point is *when* things happen and *who* may do them. Triage and Diagnostics only read. Remediation proposes a fix but can't run it. The Reviewer checks the proposal against a policy written in Go, pages a human, and runs the fix only after that human confirms. The arrows above show none of this. They show four boxes in a row.

So I tried [Systemap](https://systemap.app), a browser tool whose pitch is "Draw your architecture. Press play." You draw components and connections like in any diagram editor. Then you put requests on a timeline as moving dots, and you mark components as broken or healthy at given moments. The result plays, and you can export it as a video or as slides.

I drew the pipeline twice: once by describing it to Systemap's MCP server, and once by fixing that draft by hand in the editor. This post covers both, plus what the free tier really gives you.

## The pipeline in one paragraph

An alert ("checkout returns 502s") goes to a Triage agent. Triage reads metrics and logs from an in-memory cluster and writes a `triage_report`. Diagnostics reads that report, digs into deploy history, and writes `diagnostics_report`. Remediation reads both, asks `check_policy` whether its idea is allowed, and writes `remediation_plan`. The Reviewer runs `check_policy` again, because it doesn't trust Remediation's word. Then it pages on-call and calls `execute_remediation`, a tool that ADK holds until a human confirms:

```go
// tools/kit.go
exec, err := functiontool.New(functiontool.Config{
	Name:                "execute_remediation",
	RequireConfirmation: true,
}, k.executeRemediation)
```

In the demo scenario, `payments-svc` crash-loops with OOM after the `1.14.0` deploy, and the correct fix is a rollback, not a restart. That gives the diagram a story: the cluster starts broken, and four agents and a human bring it back.

## Draft 1: ask for it over MCP

Systemap runs an MCP server at `https://systemap.app/api/mcp` with no sign-in. In Claude you add it under Customize → Connectors → Add custom connector and leave the OAuth fields empty. ChatGPT needs Developer mode. The server offers three tools: an ER schema, a flowchart, and the one I wanted, `draw_animated_diagram`.

<!-- TODO(author): add a screenshot of the Claude chat with the connector card
     (img/claude-connector-card.png), and adjust the next paragraph if Claude picked
     different nodes than the call below. -->

Before trusting a chat UI with it, I called the server directly to read the tool schemas. They are strict and well documented:

- **2 to 8 nodes, at most 12 flows**, and up to 3 frames ("groups") drawn around nodes.
- Each node gets one of about 80 named icons, including `agent`, `shield`, `container` and `team`.
- A flow with `"response": true` is a request and its reply on one line: the packet goes out and comes back.
- Labels are capped at 24 characters for nodes and 28 for flows.

Eight nodes is exactly what this pipeline needs: the alert, four agents, the policy, the cluster and on-call. Here is the call, trimmed to its interesting parts:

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

The result is a picture and a private link that works for seven days without an account:

![The diagram Systemap's MCP server returned: correct nodes and frames, but the agents are in the order Triage, Reviewer, Diagnostics, Remediation, and three line labels overlap at the cluster](/images/systemap-swarm/mcp-preview.png)

The content is right: every node, every frame, ten flows in order. The layout is not. The auto-layout puts the agents in the order **Triage, Reviewer, Diagnostics, Remediation**, which is exactly the wrong story for a sequential pipeline. Three `via` labels sit on top of each other at the cluster. In the card preview, the play button covers the Triage label.

I also sent nine nodes to see what an oversized request does. It isn't trimmed. The call fails with `nodes has 9 items. The maximum is 8.`, so a chat assistant has to shrink the diagram itself rather than get a silently cropped one. I like that design. A diagram missing one component, without telling you, is worse than an error.

**What MCP is good for:** a correct first draft in one request, with node names, icons, frames and the order of messages done. That last part is most of the work in an animated diagram.

## Draft 2: fix it by hand

The share page has an "Open in the editor" button, which copies the diagram into the browser editor at `/try`. No account is needed. The editor draws on a canvas: an icon palette on the left, page and timing settings on the right, a timeline at the bottom.

![The Systemap editor with the MCP draft loaded: palette on the left, canvas in the middle, page settings and a timeline](/images/systemap-swarm/editor-mcp-draft.png)

Three edits turned the draft into something I would show in a review.

**1. Reorder the agents.** I dragged Diagnostics, Remediation and Reviewer into pipeline order and moved On-call to the end of the row, after the Reviewer that pages it. The connections and their packets follow the nodes. Once the lines were no longer crossing, the overlapping labels separated, mostly.

**2. Make the cluster start broken.** This is the editor's best idea. You move the playhead to a moment, select a node, and say what happens to it *from there*: ✕ Broken, ✦ Glow or ◌ Dimmed. With the playhead at 0, I marked CLUSTER as broken, which is `payments-svc` crash-looping before any agent has looked at it.

**3. Heal it when the rollback lands.** At 18.6 s, just after the Reviewer's `rollback payments-svc` packet arrives, I set CLUSTER to glow. My first try was wrong: states stack, so the node glowed *and* kept its red ✕. You have to switch Broken off at the same moment. The timeline then reads `0.0s ✕ broken` and `18.6s ok again · ✦ glow`, which is the story I wanted.

![The final frame: the agents in pipeline order, and the cluster glowing with no broken marker after the rollback](/images/systemap-swarm/swarm-healed.png)

The animation at the top of this post is the result: about 21 seconds, packets one after another, each labelled with what it carries. You can watch the two read-only agents go to the cluster and come back with nothing changed. Then the Reviewer goes to the policy, then to a human, and only then to the cluster. A still diagram can say "HITL" in a label. The animation makes you wait for the human.

## What the free tier gives you

I used only the free tier, without an account. Here is what I checked myself:

| | What I saw |
|---|---|
| Editor | Full editor with no sign-up. The drawing lives in the browser's storage. |
| Icons | The "Visual" set is free. The "Technical" set and about 40 extra network icons (WAF, VPN, BGP and others) are marked Creator. |
| PNG | **Save PNG** gave a 2161×986 image with no watermark. |
| Preview | Plays the page as the export will capture it: "20.7s · 1280×584 · watermark". |
| Video | "Free · 720p + watermark", and the free account needs a sign-up. I didn't export one. |
| Backup | **Backup file** downloads the document as about 10 KB of JSON (`"dsl": 1`). |

The paid Creator plan, from $9 a month according to the site, adds 1080p video without the watermark, videos up to 3 minutes, PowerPoint export and the templates. The PowerPoint export is the feature I'd pay for: each page becomes a slide, pages with motion are embedded as video, and links between pages become clickable. I haven't tried it, so I'm only repeating the site's description.

The backup file matters more than it looks. The MCP share link expires after seven days, and the free drawing lives in one browser's storage. A JSON file can go into the repository next to the code it describes, which is where my architecture diagrams should live anyway.

## Where it falls short

- **Nothing comes from your code.** Systemap doesn't read a repo, Terraform or a Kubernetes manifest. Every node exists because someone typed it in. For this post that was fine. For a diagram that has to stay in sync with a system, it isn't.
- **The exports are pictures.** No SVG, Mermaid or draw.io export, so you can't diff a change in review. The JSON backup is the nearest thing to a source file.
- **The MCP layout needs a human.** The tool picked the right parts and the wrong order. Expect to spend a few minutes in the editor on any draft you plan to show.
- **Free output has a watermark.** It's fine for a design review and noticeable in a conference talk.

## When I'd use it

Static diagrams describe structure well, and most of my diagrams will stay static. But some systems are about order and permission rather than structure: auth flows, retries, sagas, and especially agent pipelines, where "this agent can read but not write" is the design itself. For those, a diagram where you watch the request travel and the failure heal explains in twenty seconds what the README spends a table on.

The workflow I would keep: describe the system to an assistant with the MCP connector, open the draft in the editor, fix the layout, add the failure and the recovery, then commit the backup JSON next to the code.

The pipeline's code, tests and sample alerts are in [`incident-response-swarm/`](https://github.com/gophernaut/llm-learning/tree/main/incident-response-swarm). `go test ./...` runs without an API key.
