"""Only the window (cytellect_api/files.py) and the Store know where the saved files are (docs/architecture.md, Stored files).

Code that builds a path of its own works on a PC and finds nothing in the Web service, which keeps the files in object
storage. The source of the API and the worker is read for it: for the two methods that turn a name into a path and back, and
for every use of the data folder itself, whatever is joined to it later.
"""

import ast
from pathlib import Path

import pytest

SERVICES = Path(__file__).resolve().parents[1] / "services"
SOURCES = {"api": SERVICES / "api/src/cytellect_api", "worker": SERVICES / "worker/src/cytellect_worker"}
WINDOW = {"api/files.py", "api/db.py", "api/cloud/files.py"}
# These work with the data folder itself: the settings name it, and the others are what runs the PC version around the service.
AROUND_THE_SERVICE = {"api/config.py", "api/app_update.py", "api/cloud_account.py", "api/desktop.py", "api/local.py",
                      "api/local_storage.py"}
# The analysis child opens a Store of its own, so it is told the folder together with the other settings, and reads it there.
HANDED_ON = "configuration['data_dir'] = str(settings.data_dir)"
AROUND_THE_CHILD = "data['settings']['data_dir'] = Path(data['settings']['data_dir'])"


def direct_uses(source):
    """The lines of a module that ask for a path past the window, and what they use."""
    tree = ast.parse(source)
    handed_on = {id(node) for statement in ast.walk(tree) if isinstance(statement, ast.Assign) and ast.unparse(statement) in (HANDED_ON, AROUND_THE_CHILD)
                 for node in ast.walk(statement)}
    # As an attribute, or by its name in a dictionary of settings.
    named = {node: node.attr if isinstance(node, ast.Attribute) else node.value for node in ast.walk(tree) if isinstance(node, (ast.Attribute, ast.Constant))}
    return sorted((node.lineno, name) for node, name in named.items() if id(node) not in handed_on
                  and (name == "data_dir" or isinstance(node, ast.Attribute) and name in ("safe_path", "relative_path", "root")))


def test_only_the_window_builds_stored_paths():
    found, around = [], set()
    for service, folder in SOURCES.items():
        for path in sorted(folder.rglob("*.py")):
            module = f"{service}/{path.relative_to(folder).as_posix()}"
            for line, name in direct_uses(path.read_text(encoding="utf-8")):
                if module in AROUND_THE_SERVICE and name in ("root", "data_dir"):
                    around.add(module)
                elif module not in WINDOW:
                    found.append(f"{module}:{line} uses {name}")
    assert not found, f"Ask store.files instead (docs/architecture.md, Stored files): {'; '.join(found)}"
    assert around == AROUND_THE_SERVICE  # One that no longer needs the folder leaves the list.


@pytest.mark.parametrize("source,names", [
    ("store.safe_path('workspaces', wid)", ["safe_path"]),
    ("find = partial(store.safe_path, 'runs')", ["safe_path"]),
    ("result_dir = self.store.relative_path(output)", ["relative_path"]),
    ("store.root / 'runs'", ["root"]),
    ("root = store.root\nfolder = root / 'runs'", ["root"]),
    ("Path(store.root, 'runs')", ["root"]),
    ("f'{store.root}/runs'", ["root"]),
    ("settings.data_dir.resolve().joinpath('tmp')", ["data_dir"]),
    ("os.path.join(settings.data_dir, 'tmp')", ["data_dir"]),
    ("folder = str(settings.data_dir) + '/tmp'", ["data_dir"]),
    ("configuration['data_dir'] = str(settings.data_dir / 'tmp')", ["data_dir", "data_dir"]),
    (f"{HANDED_ON}\nfolder = Path(configuration['data_dir']) / 'tmp'", ["data_dir"]),
    ("def tidy(store):\n    for path in store.root.iterdir():\n        path.unlink()", ["root"]),
    # Not a path of a saved file.
    ("store.files.get(job['result_dir'], 'result.json')", []),
    ("relative_path = f'alternatives/{number}'\nsource = {'relative_path': relative_path}", []),
    (HANDED_ON, []),
    (AROUND_THE_CHILD, []),
])
def test_the_check_finds_a_direct_use(source, names):
    assert [name for _, name in direct_uses(source)] == names
