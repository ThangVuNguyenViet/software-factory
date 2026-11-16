#!/usr/bin/env python3
"""Writes research.md, the research write-up the ticket links: per product what it does with the page that says so, how much of the
site was read, how it went to use it (every flow walked, step by step, with its screenshot), and every page that could not be read with the
reason.

stdin:  {"state": {"folder": str, "topic": str, "screen": str, "crawl_file": str, "walkthrough_file": str,
                   "findings": [{"name", "summary", "points": [{"text", "source", "kind"}]}]}}
stdout: {"research_file": str, "research_line": str}

Every point cites a source. A source on a product's own site must be a page the crawl visited, so no claim rests on a page nobody read;
a page on another site (a review, a changelog elsewhere) is allowed and marked as off the site. A finding for a product the crawl did not
read, or a point with no source, fails the step with each problem named. research_line is the line to paste on the ticket: it names the
write-up, crawl.json and walkthrough.json, which bin/sdlc-check looks for.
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


def walk_lines(walk):
    """The product's walkthrough: per flow, each step with what the screen showed and its screenshot."""
    lines = ['', '### Trying it']
    for flow in walk['flows']:
        status = {'done': '', 'declined': f' (not walked: the owner declined the account, "{(flow.get("owner") or "").strip()}")'}
        lines += ['', f'**{flow["flow"]}**{status.get(flow["status"], "")}']
        if flow.get('steps'):
            lines += ['', '| Step | Action | What it showed | Screen |', '| --- | --- | --- | --- |']
            for number, step in enumerate(flow['steps'], 1):
                action = f'[{step["action"].strip()}]({step["url"]})' if (step.get('url') or '').strip() else step['action'].strip()
                cell = step['saw'].strip().replace('|', '\\|').replace('\n', ' ')
                gate = ' (sign-in, the owner\'s)' if step.get('gate') else ''
                lines.append(f'| {number} | {action}{gate} | {cell} | ![{flow["flow"]} {number}]({step["screenshot"]}) |')
    return lines


def markdown(current, crawl, products, crawl_name, walks):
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
    for finding in current['findings']:
        product = products[finding['name']]
        lines += ['', f'## {finding["name"]}', '', finding['summary'].strip()]
        if finding['name'] in walks:
            lines += walk_lines(walks[finding['name']])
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
        sys.exit('ui-research: the write-up cites what the crawl did not read:\n' + '\n'.join(problems))
    walkthrough = json.loads(Path(current['walkthrough_file']).read_text())
    walks = {walk['name']: walk for walk in walkthrough['products']}
    crawl_name = Path(current['crawl_file']).name
    path = folder / 'research.md'
    path.write_text(markdown(current, crawl, products, crawl_name, walks))
    pages = sum(len(product['visited']) for product in crawl['products'])
    flows = sum(len(walk['flows']) for walk in walks.values())
    line = (
        f'Research: {relative(path)} ({len(crawl["products"])} products, {pages} pages read, {flows} flows used; visited-url list '
        f'{relative(current["crawl_file"])}, walkthrough {relative(current["walkthrough_file"])})'
    )
    finish(research_file=str(path), research_line=line)


if __name__ == '__main__':
    main()
