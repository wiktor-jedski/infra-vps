"""Read verified pull evidence, propose one complete release, or check a public PR."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from release import DIGEST, PACKAGES, REGISTRY, release_mode, validate_refs

INFRA = 'wiktor-jedski/infra-vps'
BOT = 'jedski-vps-releases[bot]'
TESTS = {
    'homepage': {'test'},
    'changes': {'API contract', 'TypeScript', 'Browser UI', 'Browser integration',
                'Backend (accounts)', 'Backend (other)', 'Backend (recordings)', 'Compose routing'},
    'obiad': {'Backend checks', 'Frontend static checks', 'End-to-end checks',
              'Search performance checks'},
}


def require(condition, message):
    if not condition:
        sys.exit(message)


def api(repo, path, *, data=None, log=False, public=False):
    body = json.dumps(data).encode() if data is not None else None
    request = Request(f'https://api.github.com/repos/{repo}/{path}', data=body,
                      headers={'Content-Type': 'application/json'})
    token = os.environ.get('PUBLIC_TOKEN') if public else os.environ['GH_TOKEN']
    if token:
        # Never forward credentials to a job log's signed download URL.
        request.add_unredirected_header('Authorization', 'Bearer ' + token)
    try:
        with urlopen(request, timeout=30) as response:
            return response.read().decode(errors='replace') if log else json.load(response)
    except HTTPError as error:
        sys.exit(f'{repo}: GitHub API returned HTTP {error.code} for {path.split("/")[0]}')


def image_path(app):
    return Path('apps', app, 'images', 'kustomization.yaml')


def component(app, refs):
    packages = PACKAGES['wiktor-jedski/' + app]
    require(len(refs) == len(packages), 'Incomplete release')
    validate_refs(packages, refs)
    text = 'apiVersion: kustomize.config.k8s.io/v1alpha1\nkind: Component\nimages:\n'
    for ref in refs:
        name, digest = ref.split('@')
        text += f'  - name: {name}\n    digest: {digest}\n'
    return text


def evidence(app, jobs, event, get_log):
    results = {job['name']: job for job in jobs}
    expected = 'success' if event == 'push' else 'skipped'
    require(all(results.get(name, {}).get('conclusion') == expected for name in TESTS[app]),
            'Unexpected test results')
    publish = results.get('Publish pinned release' if app == 'obiad' else 'publish', {})
    pull = results.get('verify-registry', {})
    require(publish.get('conclusion') == pull.get('conclusion') == 'success',
            'Publication or registry verification did not pass')
    require(any(step['name'].startswith('Scan and publish ') and step['conclusion'] == 'success'
                for step in publish['steps']), 'Missing successful publication scan')
    # Compare the entire input from publish with Docker's actual pull results.
    # Only digest references leave this function, never the private job log.
    log = get_log(pull['id'])
    inputs = re.findall(r'(?m)^\S+ +RELEASE_REFS: ([^\r\n]+)', log)
    require(len(inputs) == 1, 'Expected one registry verification input')
    refs = inputs[0].split()
    component(app, refs)
    pulled = re.findall(rf'(?m)^\S+ ({re.escape(REGISTRY)}[^\s]+@{DIGEST})\r?$', log)
    digests = re.findall(rf'(?m)^\S+ Digest: ({DIGEST})\r?$', log)
    require(pulled == refs and digests == [ref.split('@')[1] for ref in refs],
            'Registry pulls differ from published release')
    return refs


def describe(app, source, run, attempt, event, refs, catalog):
    mode = release_mode(event, 'refs/heads/master')
    require(mode and re.fullmatch('[0-9a-f]{40}', source), 'Invalid release source')
    require(re.fullmatch('[0-9a-f]{40}' if app == 'obiad' else '', catalog), 'Invalid catalog pin')
    link = f'https://github.com/wiktor-jedski/{app}/actions/runs/{run}/attempts/{attempt}'
    lines = [f'[{app} source run]({link})', f'Source: `{source}`', f'**{mode}**']
    if catalog:
        lines.append(f'Catalog: `{catalog}`')
    lines.extend(f'`{ref}`' for ref in refs)
    return '\n\n'.join(lines)


def select(app, requested, since):
    require(app in TESTS and os.environ.get('GH_TOKEN'), 'Missing source access or unknown app')
    repo = 'wiktor-jedski/' + app
    workflow = 'ci.yml' if app == 'obiad' else 'images.yml'
    base = f'actions/workflows/{workflow}/runs?branch=master&per_page=1&event='
    pushes = api(repo, base + 'push')['workflow_runs']
    manuals = api(repo, base + 'workflow_dispatch')['workflow_runs']
    latest = max(pushes + manuals, key=lambda item: item['id'])
    if requested:
        require(re.fullmatch('[1-9][0-9]*', requested), 'Invalid run ID')
        run = api(repo, 'actions/runs/' + requested)
    else:
        if latest['created_at'] < since or latest['conclusion'] != 'success':
            return
        run = latest
    require(run['head_repository']['full_name'] == repo and run['head_branch'] == 'master'
            and run['path'] == '.github/workflows/' + workflow
            and run['event'] in ('push', 'workflow_dispatch') and run['conclusion'] == 'success'
            and run['head_sha'] == pushes[0]['head_sha'], 'Not a successful current master release')
    number, attempt = run['id'], run['run_attempt']
    source = run['head_sha']
    branch = f'releases/{app}/{number}-{attempt}'
    if api(INFRA, f'pulls?state=all&head=wiktor-jedski:{branch}', public=True):
        print('Already proposed:', branch)
        return
    if latest['id'] != number:
        print(f'::warning::Newer run {latest["id"]} exists. Review it before merging.')
    jobs = api(repo, f'actions/runs/{number}/attempts/{attempt}/jobs')['jobs']
    refs = evidence(app, jobs, run['event'], lambda job: api(repo, f'actions/jobs/{job}/logs', log=True))
    catalog = ''
    if app == 'obiad':
        pin = api(repo, f'contents/data?ref={source}', public=True)
        require(pin['type'] == 'submodule', 'Missing catalog submodule')
        catalog = pin['sha']
    body = describe(app, source, number, attempt, run['event'], refs, catalog)
    path = image_path(app)
    content = component(app, refs)
    if path.exists() and path.read_text() == content:
        print('No image changes')
        return
    title = f'Promote {app} {source[:8]}'
    if run['event'] == 'workflow_dispatch':
        title += ' (tests bypassed)'
    proposal = dict(branch=branch, title=title, body=body, path=str(path), content=content)
    print(body)
    with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
        print('proposal=' + json.dumps(proposal), file=output)


def propose(branch, title, body, path, content):
    master = api(INFRA, 'commits/master')
    require(master['sha'] == os.environ['GITHUB_SHA'], 'Master moved; rerun promotion')
    tree = api(INFRA, 'git/trees', data={
        'base_tree': master['commit']['tree']['sha'],
        'tree': [{'path': path, 'mode': '100644', 'type': 'blob', 'content': content}],
    })
    existing = api(INFRA, 'git/matching-refs/heads/' + branch)
    ref = 'refs/heads/' + branch
    if any(item['ref'] == ref for item in existing):
        require(api(INFRA, 'commits/' + branch)['commit']['tree']['sha'] == tree['sha'],
                'Existing proposal branch differs')
    else:
        commit = api(INFRA, 'git/commits', data={
            'message': title + '\\n\\n' + body, 'tree': tree['sha'], 'parents': [master['sha']],
        })
        api(INFRA, 'git/refs', data={'ref': ref, 'sha': commit['sha']})
    pr = api(INFRA, 'pulls', data={'head': branch, 'base': 'master', 'title': title, 'body': body})
    print(pr['html_url'])


def check_pr(pr, paths):
    changed = set(paths)
    if not any(image_path(app) in changed for app in TESTS) and pr['user']['login'] != BOT:
        return
    require(pr['user']['login'] == BOT and pr['head']['repo']['full_name'] == INFRA,
            'Image updates require a release bot PR')
    match = re.fullmatch(r'releases/([a-z]+)/([1-9][0-9]*)-([1-9][0-9]*)', pr['head']['ref'])
    require(match and match[1] in TESTS, 'Invalid release branch')
    app, number, attempt = match.groups()
    path = image_path(app)
    require(changed == {path}, 'A release must change only its own image list')
    body = (pr['body'] or '').replace('\r\n', '\n').strip()
    refs = re.findall(r'(?m)^`(ghcr\.io/[^`]+)`$', body)
    require(path.is_file() and not path.is_symlink() and path.read_text() == component(app, refs),
            'Image list differs from the complete release record')
    source = re.search(r'Source: `([a-f0-9]{40})`', body)
    catalog = re.search(r'Catalog: `([a-f0-9]{40})`', body)
    event = 'workflow_dispatch' if 'Manual: tests bypassed' in body else 'push'
    require(source and body == describe(app, source[1], number, attempt, event, refs,
                                        catalog[1] if catalog else ''), 'Invalid release record')


def check():
    allowed = {image_path(app) for app in TESTS}
    for path in Path('apps').glob('*/images/**/*'):
        require(path in allowed, 'Unexpected image component file')
    for app in TESTS:
        path = image_path(app)
        if path.exists():
            text = path.read_text()
            refs = [f'{name}@{digest}' for name, digest in
                    re.findall(r'  - name: (\S+)\n    digest: (\S+)', text)]
            require(not path.is_symlink() and text == component(app, refs), 'Invalid image list')
    if os.getenv('GITHUB_EVENT_NAME') == 'pull_request':
        pr = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())['pull_request']
        diff = subprocess.check_output(['git', 'diff', '--no-renames', '--name-only', '-z',
                                        pr['base']['sha'] + '...' + pr['head']['sha']])
        check_pr(pr, [Path(name) for name in os.fsdecode(diff).split('\0') if name])


if __name__ == '__main__':
    if sys.argv[1] == 'check':
        check()
    elif sys.argv[1] == 'select':
        select(os.environ['APP'], os.environ['SOURCE_RUN'], os.environ['SINCE'])
    elif sys.argv[1] == 'propose':
        propose(**json.loads(os.environ['PROPOSAL']))
