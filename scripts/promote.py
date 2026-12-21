"""Propose the release verified by application CI."""

import json
import os
import re
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from release_spec import (
    COMPONENT_HEADER,
    INFRA,
    PACKAGES,
    image_path,
    release_mode,
    require,
    validate_refs,
)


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


def component(refs):
    text = COMPONENT_HEADER
    for ref in refs:
        name, digest = ref.split('@')
        text += f'  - name: {name}\n    digest: {digest}\n'
    return text


def describe(app, source, run, attempt, mode, refs, catalog):
    require(re.fullmatch('[0-9a-f]{40}', source), 'Invalid release source')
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
    mode = release_mode(event, env['GITHUB_REF'])
    require(repo in PACKAGES and mode,
            'Only master releases of known applications can promote')
    app = repo.split('/')[1]
    source = env['GITHUB_SHA']
    number, attempt = env['GITHUB_RUN_ID'], env['GITHUB_RUN_ATTEMPT']
    refs = env['RELEASE_REFS'].split()
    validate_refs(PACKAGES[repo], refs)
    content = component(refs)
    body = describe(app, source, number, attempt, mode, refs, env['DATA_REVISION'])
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


if __name__ == '__main__':
    if sys.argv[1] == 'prepare':
        proposal = prepare()
        with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
            print('proposal=' + json.dumps(proposal), file=output)
    elif sys.argv[1] == 'propose':
        propose(**json.loads(os.environ['PROPOSAL']))
    else:
        sys.exit('Expected prepare or propose')
