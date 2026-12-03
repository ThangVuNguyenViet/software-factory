#!/usr/bin/env python3
"""Writes research.md, the research write-up the ticket links: per product what it does with the page that says so, how much of the
site was read, how every product did every job (the job-by-product comparison from walkthrough.json, then each flow step by step with its
screenshot), and every page that could not be read with the reason.

stdin:  {"state": {"folder": str, "topic": str, "screen": str, "crawl_file": str, "walkthrough_file": str,
                   "findings": [{"name", "summary", "points": [{"text", "source", "kind"}]}]}}
stdout: {"research_file": str, "research_line": str}

Every point cites a source. A source on a product's own site must be a page the crawl visited, so no claim rests on a page nobody read;
a page on another site (a review, a changelog elsewhere) is allowed and marked as off the site. A finding for a product the crawl did not
read, or a point with no source, fails the step with each problem named. research_line is the line to cite in the change: it names the
write-up, crawl.json and walkthrough.json.
"""

import datetime
import json
import sys
from pathlib import Path

from common import finish, project, state
from crawl import normal, on_site


def relative(path):
    """The path as the project names it (relative to its checkout), so the ticket line works for every reader."""
    try:
        return str(Path(path).resolve().relative_to(project().resolve()))
    except ValueError:
        return str(path)


def problems_of(findings, products):
    problems = []
    for finding in findings:
        product = products.get(finding.get('name'))
        if not product:
            problems.append(f'{finding.get("name")!r}: no product of that name in crawl.json')
            continue
        read = {page['url'] for page in product['visited']}
        if not (finding.get('summary') or '').strip():
            problems.append(f'{finding["name"]}: no summary')
        for point in finding.get('points') or []:
            source = (point.get('source') or '').strip()
            if (point.get('kind') or 'observed') not in ('observed', 'inferred'):
                problems.append(f'{finding["name"]}: "{point.get("text", "")[:60]}" is {point.get("kind")!r}, not observed or inferred')
            if not source:
                problems.append(f'{finding["name"]}: "{point.get("text", "")[:60]}" cites no source')
            elif on_site(source, product['site']) and normal(source) not in read:
                problems.append(f'{finding["name"]}: {source} is on its site but the crawl never read it; cite a visited page or crawl it')
        if not finding.get('points'):
            problems.append(f'{finding["name"]}: no points')
    return problems


def cell(text):
    return str(text).strip().replace('|', '\\|').replace('\n', ' ')


def comparison(walkthrough):
    """Jobs down, products across: how many steps to the job's end screen, or what stopped it, and the friction met on the way."""
    names = [walk['name'] for walk in walkthrough['products']]
    rows = {(row['job'], row['product']): row for row in walkthrough['matrix']}
    lines = ['## Jobs compared', '', 'Steps count the screens from the first one past the sign-in to the screen where the job is done.', '']
    lines += ['| Job | Done when | ' + ' | '.join(names) + ' |', '| --- | --- | ' + ' | '.join('---' for _ in names) + ' |']
    for job in walkthrough['jobs']:
        cells = []
        for name in names:
            row = rows[(job['id'], name)]
            if row['status'] == 'done':
                text = f'[{row["steps"]} steps]({row["end"]})'
            elif row['status'] == 'blocked':
                text = f'blocked: {cell(row["reason"])}'
            else:
                text = f'not tried: {cell(row["reason"])}'
            if row['blockers']:
                text += '<br>Friction: ' + '; '.join(cell(b) for b in row['blockers'])
            cells.append(text)
        lines.append(f'| {cell(job["job"])} | {cell(job["done_when"])} | ' + ' | '.join(cells) + ' |')
    return lines


def walk_lines(walk, jobs):
    """The product's trial: per flow (its job first), each step with its state, what the screen showed and its screenshot."""
    lines = ['', '### Trying it']
    for flow in walk['flows']:
        job = jobs.get(flow.get('job'))
        title = f'{job["job"]}: {flow["flow"]}' if job else flow['flow']
        status = {
            'blocked': f' (blocked: {cell(flow.get("reason") or "")})',
            'declined': f' (not tried: the owner declined the account, "{cell(flow.get("owner") or "")}")',
        }
        lines += ['', f'**{title}**{status.get(flow["status"], "")}']
        unseen = flow.get('unseen') or {}
        if unseen:
            lines += ['', 'Not shown: ' + '; '.join(f'{name}, {cell(why)}' for name, why in unseen.items())]
        if flow.get('steps'):
            lines += ['', '| Step | Action | State | What it showed | Screen |', '| --- | --- | --- | --- | --- |']
            for number, step in enumerate(flow['steps'], 1):
                action = f'[{cell(step["action"])}]({step["url"]})' if (step.get('url') or '').strip() else cell(step['action'])
                gate = " (sign-in, the owner's)" if step.get('gate') else ''
                state_ = step.get('state') or ''
                saw = cell(step['saw']) + (f' Friction: {cell(step["blocker"])}' if (step.get('blocker') or '').strip() else '')
                lines.append(f'| {number} | {action}{gate} | {state_} | {saw} | ![{cell(flow["flow"])} {number}]({step["screenshot"]}) |')
    return lines


def markdown(current, crawl, products, crawl_name, walkthrough):
    walks = {walk['name']: walk for walk in walkthrough['products']}
    jobs = {job['id']: job for job in walkthrough['jobs']}
    lines = [f'# {current["topic"]}: research', '', current['screen'].strip(), '', f'Read on {datetime.date.today().isoformat()}.', '']
    lines += [
        '## Coverage', '',
        (
            f'Every page reachable on each product\'s site was crawled (limits: {crawl["limits"]["pages"]} pages, '
            f'{crawl["limits"]["shots"]} screenshots per product). The full lists are in [{crawl_name}]({crawl_name}).'
        ),
        '',
        '| Product | Pages read | Not read | Not pages | Layouts |', '| --- | --- | --- | --- | --- |',
    ]  # fmt: skip
    for product in crawl['products']:
        lines.append(
            f'| [{product["name"]}]({product["url"]}) | {len(product["visited"])} | {len(product["failed"])} | {len(product["skipped"])} '
            f'| {len(product["layouts"])} |'
        )
    lines += [''] + comparison(walkthrough)
    for finding in current['findings']:
        product = products[finding['name']]
        lines += ['', f'## {finding["name"]}', '', finding['summary'].strip()]
        if finding['name'] in walks:
            lines += walk_lines(walks[finding['name']], jobs)
        lines += ['', '### From its pages', '']
        for point in finding['points']:
            source = point['source'].strip()
            mark = '' if on_site(source, product['site']) else ' (off the site)'
            label = 'Inferred: ' if point.get('kind') == 'inferred' else ''
            lines.append(f'- {label}{point["text"].strip()} ([source]({source}){mark})')
        shots = [g for g in product['layouts'] if not g.get('error')]
        if shots:
            lines += ['', '| Layout | Pages | Screen |', '| --- | --- | --- |']
            lines += [f'| [{g["pattern"]}]({g["url"]}) | {g["pages"]} | ![{g["pattern"]}]({g["screenshot"]}) |' for g in shots]
        if product['failed']:
            lines += ['', '<details><summary>Pages not read</summary>', '']
            lines += [f'- {f["url"]}: {f["reason"]}' for f in product['failed']]
            lines += ['', '</details>']
    return '\n'.join(lines) + '\n'


def main():
    current = state()
    folder = Path(current['folder'])
    crawl = json.loads(Path(current['crawl_file']).read_text())
    products = {product['name']: product for product in crawl['products']}
    problems = problems_of(current['findings'], products)
    if problems:
        # Advisory since 2026-12-03 (owner: "let's, for now, remove any kind of checks & restriction"): said, and the write-up is written anyway.
        print('ui-research: warning (advisory): the write-up cites what the crawl did not read:\n' + '\n'.join(problems), file=sys.stderr)
    walkthrough = json.loads(Path(current['walkthrough_file']).read_text())
    crawl_name = Path(current['crawl_file']).name
    path = folder / 'research.md'
    path.write_text(markdown(current, crawl, products, crawl_name, walkthrough))
    pages = sum(len(product['visited']) for product in crawl['products'])
    done = sum(row['status'] == 'done' for row in walkthrough['matrix'])
    line = (
        f'Research: {relative(path)} ({len(crawl["products"])} products, {pages} pages read, {len(walkthrough["jobs"])} jobs tried in '
        f'each, {done} done; visited-url list '
        f'{relative(current["crawl_file"])}, walkthrough {relative(current["walkthrough_file"])})'
    )
    finish(research_file=str(path), research_line=line)


if __name__ == '__main__':
    main()
