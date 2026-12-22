# F&lt;n&gt; — &lt;Feature name&gt;

> Status: Draft · Release: v0.&lt;n&gt; · Priority: P&lt;n&gt; · Owner role: &lt;VC | BD | IP&gt;
> Tasks: &lt;T1.x, T1.y&gt;

## 1. Problem

One or two sentences: what the user cannot do today, in their words rather than
the system's.

## 2. Scope

**In.** What this feature covers.

**Out.** What it deliberately does not, with the feature or release that does.

## 3. User stories

- As a &lt;user&gt;, I want &lt;goal&gt;, so that &lt;reason&gt;.

## 4. Behaviour

How it works, step by step, including what happens when it fails. Name the
module and the IPC messages involved.

## 5. Interfaces

| Direction | Message or tool | Notes |
| --- | --- | --- |

Tools this feature adds, if any:

| Tool | Arguments | Risk tier | Undoable |
| --- | --- | --- | --- |

## 6. Risk tier and Guard rules

The tier for each tool and why. What the Guard does with untrusted content in a
turn that uses this feature. What this feature may never do.

## 7. Privacy

What is captured, what is stored, what is logged at which level, what leaves the
device, and what is deleted when.

## 8. Acceptance criteria

Four to ten, each testable:

- **AC1.** Given &lt;state&gt;, when &lt;action&gt;, then &lt;observable result&gt;.

## 9. Test plan

| Suite | What it covers |
| --- | --- |
| Unit | |
| Integration | |
| Evaluation | |
| Safety | |
| Manual | |

## 10. Performance budget

| Stage | Target | Source |
| --- | --- | --- |

## 11. Evaluation commands

At least five English and five Hinglish, each with the route and tool calls
expected. These are added to `tests/eval/commands.yaml`.

| Text | Language | Route | Expected tool calls |
| --- | --- | --- | --- |

## 12. Open questions

- What the design spec does not say, and what this spec assumed in the meantime.
