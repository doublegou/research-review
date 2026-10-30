"""Build a source-only Codex plugin ZIP without runtime data or private workspaces."""
from pathlib import Path
import argparse
import tomllib
import zipfile


def build(destination):
    root = Path(__file__).resolve().parents[1]
    destination = Path(destination).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    entries = [root / p for p in ('plugin.json', 'pyproject.toml', 'README.md', 'LICENSE', 'AGENTS.md',
                                  '.agents/plugins/marketplace.json')]
    for folder in ('skills', 'research_review_agent', 'workflow'):
        entries.extend(p for p in (root / folder).rglob('*') if p.is_file())
    entries.append(root / 'docs/third-party-notices.md')
    with zipfile.ZipFile(destination, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(entries):
            if path.is_symlink():
                raise ValueError('Symlinks are not distributable')
            if '__pycache__' in path.parts or path.suffix == '.pyc':
                continue
            archive.write(path, 'research-review/' + str(path.relative_to(root)))
    return destination


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    root = Path(__file__).resolve().parents[1]
    import json
    version = json.loads((root / 'plugin.json').read_text())['version']
    package_version = tomllib.loads((root / 'pyproject.toml').read_text())['project']['version']
    if version.replace('-dev.', '.dev') != package_version:
        raise ValueError('Plugin and Python package versions must match')
    parser.add_argument('--output', default=f'dist/research-review-{version}.zip')
    print(build(parser.parse_args().output))
