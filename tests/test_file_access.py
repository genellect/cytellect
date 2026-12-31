"""Only the window (cytellect_api/files.py) and the Store know where the saved files are (docs/architecture.md, Stored files).

Code that builds a path of its own works on a PC and finds nothing in the Web service, which keeps the files in object
storage. The source of the API and the worker is read for it: for the two methods that turn a name into a path and back, and
for every use of the data folder itself, whatever is joined to it later.

The storage of the Web service can be silent, and what it gives can be damaged. That says nothing about what a request asks for, so
no code that reads a saved file may turn it into another answer (STORAGE_FAULTS in cytellect_api/files.py).
"""

import ast
from pathlib import Path

import pytest

SERVICES = Path(__file__).resolve().parents[1] / "services"
SOURCES = {"api": SERVICES / "api/src/cytellect_api", "worker": SERVICES / "worker/src/cytellect_worker"}
WINDOW = {"api/files.py", "api/db.py", "api/cloud/files.py", "worker/cloud/bundle_store.py"}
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


# Whoever catches one of these catches a fault of the storage, too.
WIDE = {"OSError", "ValueError", "Exception", "BaseException"}
READS = {"store", "files", "draft", "result_file", "find"}  # by which code comes to a saved file
# These may go on with less, or never see a storage.
GO_ON = {
    "api/acquisition.py read_missing_records": "reads it the next time",
    "api/outcomes.py _read": "lets a storage that does not answer pass, and says of a damaged result that it was not readable",
    "api/proposals.py draft_proposal": "sends the request without the pictures, and reads nothing else than rows",
    "api/proposals.py publish": "compares rows",
    "api/workspace_runs.py _start_step": "queues the next analysis from rows",
    "api/files.py draft": "passes it on after it has tidied up",
    "api/region_corrections.py correct_now": "passes it on after it has tidied up",
    "api/local_storage.py": "is of the PC version",
    "api/local_worker.py": "is of the PC version",
    "worker/child.py lease_is_live": "asks the database",
    "worker/child.py _run_job": "says which of them ended the job (error_code)",
    "worker/child.py session": "starts the engine, and reads nothing",
    "worker/main.py warm_ahead": "starts the engine, and reads nothing",
    "worker/main.py slot": "passes it on after it has stopped the others",
    "worker/main.py read_imports": "passes it on after it has stopped the others",
    "worker/imports.py run_import": "reads files that lie on the disk of a PC: in the Web service a container does it (cloud/reading.py)",
    "worker/cloud/reading.py read_import": "says which of them ended the job",
    "worker/imports.py import_loop": "tries it again a little later, and tells no one of a result",
    "api/cloud/maintenance.py remove_expired": "notes it, and the call fails after it has removed the others",
    "api/cloud/dispatch.py advance_all": "notes it, and the call fails after the other runs have gone on",
    "api/cloud/maintenance.py load_late": "loads libraries, and asks the storage for nothing",
    "api/cloud/worker_routes.py hand_over": "asks for containers, and tells no one of a result",
    "api/cloud/worker_routes.py bundled": "says which of them ended the job",
    "api/cloud/worker_routes.py declared": "compares rows",
    "worker/main.py cleanup": "tidies up, and tells no one of a result",
    "worker/supervision.py execute": "ends the job, and shows nothing of a result that did not arrive",
}


def hidden_faults(source):
    """The lines where a fault of the storage becomes something else, and the innermost function there."""
    tree, inside, found = ast.parse(source), {}, []
    for function in ast.walk(tree):  # From the outside to the inside.
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            inside.update(dict.fromkeys(map(id, ast.walk(function)), function.name))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try) or READS.isdisjoint(
                name.id for part in node.body for name in ast.walk(part) if isinstance(name, ast.Name)):
            continue
        for handler in node.handlers:
            caught = {name.id for name in ast.walk(handler.type) if isinstance(name, ast.Name)} if handler.type else WIDE
            if "STORAGE_FAULTS" in caught:
                if [ast.unparse(line) for line in handler.body] == ["raise"]:
                    break
            if caught & WIDE:
                found.append((handler.lineno, inside.get(id(node), "")))
                break
    return found


def test_a_fault_of_the_storage_is_not_told_as_something_else():
    found, used = [], set()
    for service, folder in SOURCES.items():
        for path in sorted(folder.rglob("*.py")):
            module = f"{service}/{path.relative_to(folder).as_posix()}"
            for line, function in hidden_faults(path.read_text(encoding="utf-8")):
                known = {module, f"{module} {function}"} & GO_ON.keys()
                used |= known
                if not known:
                    found.append(f"{module}:{line} in {function}")
    assert not found, f"Let STORAGE_FAULTS pass before the other errors: {'; '.join(found)}"
    assert used == GO_ON.keys()  # One that no longer catches them leaves the list.


@pytest.mark.parametrize("handlers,lines", [
    ("except ValueError:\n    pass", [3]), ("except (KeyError, OSError):\n    pass", [3]), ("except:\n    pass", [3]),
    ("except STORAGE_FAULTS:\n    raise\nexcept ValueError:\n    pass", []), ("except (HTTPException, *STORAGE_FAULTS):\n    raise\nexcept Exception:\n    pass", []),
    ("except ValueError:\n    pass\nexcept STORAGE_FAULTS:\n    raise", [3]), ("except STORAGE_FAULTS:\n    pass\nexcept ValueError:\n    pass", [5]),
    ("except FileNotFoundError:\n    pass", []),
])
def test_the_check_finds_a_hidden_fault(handlers, lines):
    assert [line for line, _ in hidden_faults(f"try:\n    store.files.get('a')\n{handlers}")] == lines
