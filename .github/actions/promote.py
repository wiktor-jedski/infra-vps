"""Propose the release verified by application CI or check its public PR."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from release import PACKAGES, release_mode, validate_refs

INFRA = 'wiktor-jedski/infra-vps'
BOT = 'jedski-vps-releases[bot]'
APPS = {repo.split('/')[1] for repo in PACKAGES}


def require(condition, message):
    if not condition:
        sys.exit(message)


def api(path, *, data=None):
    body = json.dumps(data).encode() if data is not None else None
    request = Request(f'https://api.github.com/repos/{INFRA}/{path}', data=body,
                      headers={'Content-Type': 'application/json'})
    request.add_unredirected_header('Authorization', 'Bearer ' + os.environ['GH_TOKEN'])
    try:
        with urlopen(request, timeout=30) as response:
            return json.load(response)
    except HTTPError as error:
        sys.exit(f'{INFRA}: GitHub API returned HTTP {error.code} for {path}')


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


def prepare():
    env = os.environ
    repo = env['GITHUB_REPOSITORY']
    event = env['GITHUB_EVENT_NAME']
    require(repo in PACKAGES and release_mode(event, env['GITHUB_REF']),
            'Only master releases of known applications can promote')
    app = repo.split('/')[1]
    source = env['GITHUB_SHA']
    number, attempt = env['GITHUB_RUN_ID'], env['GITHUB_RUN_ATTEMPT']
    refs = env['RELEASE_REFS'].split()
    content = component(app, refs)
    body = describe(app, source, number, attempt, event, refs, env['DATA_REVISION'])
    title = f'Promote {app} {source[:8]}'
    if event == 'workflow_dispatch':
        title += ' (tests bypassed)'
    return dict(branch=f'releases/{app}/{number}-{attempt}', title=title, body=body,
                path=str(image_path(app)), content=content)


def propose(branch, title, body, path, content):
    previous = api(f'pulls?state=all&head=wiktor-jedski:{branch}')
    if previous:
        print('Already proposed:', previous[0]['html_url'])
        return
    master = api('commits/master')
    base = master['commit']['tree']['sha']
    tree = api('git/trees', data={
        'base_tree': base,
        'tree': [{'path': path, 'mode': '100644', 'type': 'blob', 'content': content}],
    })
    if tree['sha'] == base:
        print('No image changes')
        return
    existing = api('git/matching-refs/heads/' + branch)
    ref = 'refs/heads/' + branch
    if any(item['ref'] == ref for item in existing):
        require(api('commits/' + branch)['commit']['tree']['sha'] == tree['sha'],
                'Existing proposal branch differs')
    else:
        commit = api('git/commits', data={
            'message': title + '\\n\\n' + body, 'tree': tree['sha'], 'parents': [master['sha']],
        })
        api('git/refs', data={'ref': ref, 'sha': commit['sha']})
    pr = api('pulls', data={'head': branch, 'base': 'master', 'title': title, 'body': body})
    print(pr['html_url'])


def check_pr(pr, paths):
    changed = set(paths)
    if not any(image_path(app) in changed for app in APPS) and pr['user']['login'] != BOT:
        return
    require(pr['user']['login'] == BOT and pr['head']['repo']['full_name'] == INFRA,
            'Image updates require a release bot PR')
    match = re.fullmatch(r'releases/([a-z]+)/([1-9][0-9]*)-([1-9][0-9]*)', pr['head']['ref'])
    require(match and match[1] in APPS, 'Invalid release branch')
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
    allowed = {image_path(app) for app in APPS}
    for path in Path('apps').glob('*/images/**/*'):
        require(path in allowed, 'Unexpected image component file')
    for app in APPS:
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
    elif sys.argv[1] == 'prepare':
        proposal = prepare()
        with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
            print('proposal=' + json.dumps(proposal), file=output)
    elif sys.argv[1] == 'propose':
        propose(**json.loads(os.environ['PROPOSAL']))
