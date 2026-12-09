<!--
Medium version. Shorter than post-hugo.md; the blog is the original.
Set the canonical link to the antonau.tech URL (Story settings → Advanced → canonical link).
Upload images from img/ in place of each ![...](img/...) line, with the alt text as the caption.
Medium has no tables: the free-tier list below is already a list.
-->

*Originally published on [antonau.tech](https://antonau.tech/posts/2026/12/animated-agent-pipeline-systemap/).*

# Diagrams That Move: Animating an AI Agent Pipeline

## My architecture diagram was correct and useless. Making it play fixed that.

![The incident-response pipeline animated in Systemap: an alert reaches Triage, the agents pass reports along, and the cluster goes from broken to healthy after the Reviewer's rollback](img/swarm-animated.gif)

I have a small Go project: four AI agents that triage a production incident. Its README diagram looks like this:

```
alert  →  Triage  →  Diagnostics  →  Remediation  →  Reviewer  →  on-call
```

The diagram is accurate, and it hides everything that matters. The design isn't the four boxes. It's the rules between them. Triage and Diagnostics can only read the cluster. Remediation proposes a fix but has no tool to run it. The Reviewer checks the fix against a policy written in Go, pages a human, and changes production only after that human confirms.

Those are rules about *order* and *permission*. A static diagram shows structure, so it can't show them. So I tried [Systemap](https://systemap.app), a browser tool built on one idea: draw your architecture, then press play.

## Step 1: describe it, get a draft

Systemap runs an MCP server (`https://systemap.app/api/mcp`, no sign-in), so you can add it to Claude or ChatGPT as a connector and ask for a diagram in plain words. Behind the chat there is a strict schema: 2 to 8 components, at most 12 messages in order, up to 3 frames around groups of components, and about 80 icons, including one for an "agent".

My pipeline fit in exactly eight nodes: the alert, four agents, the policy, the cluster and on-call. The draft came back with every node, every frame and all ten messages in the right order:

![The MCP draft: right parts, wrong order. The Reviewer sits between Triage and Diagnostics](img/mcp-preview.png)

The layout was wrong in a way that matters. The agents came out as Triage, **Reviewer**, Diagnostics, Remediation, and three line labels were stacked on top of each other.

One design choice I liked: when I sent nine components, the server didn't quietly drop one. It refused with "nodes has 9 items. The maximum is 8." A diagram that is silently missing a part is worse than an error.

## Step 2: fix it by hand, then add the story

"Open in the editor" copies the draft into a browser editor. No account is needed. I made three changes:

1. **Dragged the agents into pipeline order.** The connections follow, and the crossings disappear.
2. **Marked the cluster broken at time zero.** You move the playhead to a moment, select a component, and choose ✕ Broken, ✦ Glow or ◌ Dimmed "from here on".
3. **Healed it when the rollback lands.** At 18.6 seconds, as the Reviewer's rollback packet reaches the cluster, the cluster starts to glow. One catch: states stack. My first try glowed *and* still showed the red ✕ until I also switched Broken off.

![Final frame: the agents in pipeline order, the cluster healthy after the rollback](img/swarm-healed.png)

The animation at the top is the result: 21 seconds where you watch the read-only agents look and leave, the Reviewer check the policy and then wait for a human, and only after that does anything touch production. "Human in the loop" stops being a label. You see the pipeline wait for the human.

## What's free, and what isn't

I tested only the free tier, without an account:

- **The full editor**, with no sign-up. Your drawing lives in the browser.
- **PNG export**: 2161×986, no watermark.
- **Video**: 720p with a watermark, and it needs a free account.
- **Backup file**: the whole diagram as about 10 KB of JSON. Commit it next to your code, because MCP share links expire after 7 days.
- **Paid "Creator" plan** (from $9 a month): 1080p without the watermark, PowerPoint export with animated slides, templates and more icons.

## Where it falls short

It doesn't read your code, Terraform or Kubernetes manifests, so every component is typed in by hand, and the diagram drifts when the system changes. The exports are images and video, not SVG or Mermaid, so you can't review changes as a diff. And the auto-layout needs a human pass before you show the result to anyone.

## When it's worth it

Most diagrams should stay static. But for systems that are about order and permission, such as auth flows, retries, sagas and agent pipelines, watching one request travel and one failure heal explains in twenty seconds what a README needs a table for.

The workflow I'm keeping: describe the system to an assistant, fix the draft in the editor, add the failure and the recovery, and commit the JSON next to the code.

*The pipeline's code is on [GitHub](https://github.com/gophernaut/llm-learning/tree/main/incident-response-swarm), and the full walkthrough, with the MCP call and the agent code, is on [antonau.tech](https://antonau.tech/posts/2026/12/animated-agent-pipeline-systemap/).*
