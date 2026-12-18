# Issue tracker: GitHub

Use GitHub Issues for issues and specifications in `wiktor-jedski/infra-vps`. Run `gh` in the clone to select the repository from the remote.

## Conventions

- Publish a ticket: `gh issue create --title "..." --body-file -`. Supply the body on standard input.
- Fetch a ticket: `gh issue view <number> --comments`. For structured data, use `--json body,labels,comments,state`.
- List open issues: `gh issue list --state open --json number,title,body,labels,assignees`. Check state labels as specified in `docs/agents/triage-labels.md`.
- Update the body: `gh issue edit <number> --body-file -`. Supply the full updated body.
- Comment: `gh issue comment <number> --body "..."`.
- Change labels: `gh issue edit <number> --add-label "..." --remove-label "..."`. Use only the applicable options.
- Close: `gh issue close <number> --reason completed --comment "..."`. Use `--reason 'not planned'` for `wontfix`.

## Pull requests as a triage surface

**PRs as a request surface: no.**

## Wayfinding operations

- Map: Create one issue with the `wayfinder:map` label and sections for notes, decisions, and open questions.
- Tickets: Link each ticket as a sub-issue. If unavailable, use a task list in the map and put `Part of #<map>` in each ticket. Use `wayfinder:<type>` for `research`, `prototype`, `grilling`, or `task`.
- Blockers: Get the blocker database ID with `gh api repos/{owner}/{repo}/issues/<number> --jq .id`. Add the dependency with `gh api --method POST repos/{owner}/{repo}/issues/<child>/dependencies/blocked_by -F issue_id=<id>`. If unavailable, add `Blocked by: #<number>` to the ticket body.
- Selection: In map order, select the first open, unassigned ticket with no open blockers and no `started` label.
- Claim: Run `gh issue edit <number> --add-assignee @me` first. Mark the ticket `started` when work begins.
- Resolve: Post the answer, mark the ticket `solved`, close it, and add a summary and link to the map's decisions.
