# Issue tracker: GitHub

File tickets and specs in `wiktor-jedski/infra-vps`. Run `gh` in the clone.

**PRs as a request surface: no.**

## Issues

Use [state labels](triage-labels.md). Pass the full body on stdin for edits.

```sh
gh issue create --title "$title" --body-file -
gh issue view "$n" --comments
gh issue list --state open --json number,title,body,labels,assignees
gh issue edit "$n" --body-file -
gh issue comment "$n" --body "$text"
gh issue edit "$n" --remove-label "$old" --add-label "$new"
gh issue close "$n" --reason completed --comment "$text"
```

For `wontfix`, close with `--reason 'not planned'`.

## Wayfinding operations

- Label the map `wayfinder:map`. Record notes, decisions and open questions.
- Link sub-issues or use a task list with `Part of #<map>` on each ticket.
- Label each `wayfinder:<type>`: `research`, `prototype`, `grilling` or `task`.

Link blockers by database ID. If unsupported, write `Blocked by: #<number>`.

```sh
issues='repos/{owner}/{repo}/issues'
id=$(gh api "$issues/$blocker" --jq .id)
gh api --method POST "$issues/$child/dependencies/blocked_by" -F issue_id="$id"
```

1. In map order, skip closed, assigned, started or blocked tickets.
2. Claim with `gh issue edit "$n" --add-assignee @me` before other writes.
3. Mark work `started`. Post the answer, mark `solved` and close.
4. Add the decision and ticket link to the map.
