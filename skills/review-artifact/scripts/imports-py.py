"""Print a Python package's import graph as design-diff JSON, read by grimp without importing the package.

uv run --no-project --with grimp==3.19 python -I imports-py.py <folder holding the package> <package>
"""

import json
import sys
from pathlib import Path

import grimp


def module_file(folder, module):
    """The file of a module, relative to the folder that holds its package."""
    path = Path(*module.split('.'))
    return str(path / '__init__.py') if (folder / path / '__init__.py').exists() else str(path.with_suffix('.py'))


def main():
    folder, package = Path(sys.argv[1]).resolve(), sys.argv[2]
    sys.path.insert(0, str(folder))
    graph = grimp.build_graph(package, cache_dir=None)
    modules = sorted(graph.modules)
    nodes = [{'id': module, 'label': module, 'file': module_file(folder, module)} for module in modules]
    edges = [
        {'from': module, 'to': imported, 'kind': 'import'}
        for module in modules
        for imported in sorted(graph.find_modules_directly_imported_by(module))
    ]
    json.dump({'nodes': nodes, 'edges': edges}, sys.stdout)


if __name__ == '__main__':
    main()
