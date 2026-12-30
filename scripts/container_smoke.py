"""Non-root, read-only, offline container smoke: the nuclei of the registered public image that the package ships
(BBBC013 A01, DRAQ), and regions of a second channel made of 合成の数値, bright squares at equal distances. It says whether
the container runs the engine, nothing about nucleoli."""
import json
import os
import socket
import tempfile
from pathlib import Path

import numpy as np
import tifffile
from cytellect_analysis.contracts import Recipe
from cytellect_analysis.engine import detect
from cytellect_analysis.install_check import FIXTURE
from cytellect_analysis.options import fast

assert os.geteuid() == 10001, "worker_must_be_nonroot"
assert os.statvfs("/").f_flag & os.ST_RDONLY, "root_filesystem_must_be_readonly"
assert {name for _, name in socket.if_nameindex()} == {"lo"}, "worker_network_interface_present"
with socket.socket() as connection:
    connection.settimeout(2)
    try:
        connection.connect(("198.51.100.1", 443))
    except OSError:
        pass
    else:
        raise AssertionError("worker_outbound_connection_succeeded")
assert Path(tempfile.gettempdir()).resolve() == Path("/data/tmp"), "temporary_data_not_private"
image = tifffile.imread(FIXTURE)
rows, columns = np.indices(image.shape)
squares = (rows % 12 < 4) & (columns % 12 < 4)
channels = {"dapi": image, "ncl": np.where(squares, 900, 100).astype(np.uint16)}
originals = {role: values.copy() for role, values in channels.items()}
prepared = fast("engine-start")
output = Path("/data/smoke-prepared" if prepared else "/data/smoke")
nuclei, nucleoli, provenance = detect(channels, Recipe(), output, os.environ["CYTELLECT_FIJI_EXECUTABLE"])
# Without the engine that the image ships, the bridge is compiled into the output.
assert (output / "classes").exists() != prepared, "prepared_engine_not_used"
assert len(np.unique(nuclei))-1 == 350  # as in fixtures/public/baseline
found = nucleoli > 0
assert found.any() and squares[found].all() and nuclei[found].all()
assert all(np.array_equal(channels[role], pixels) for role, pixels in originals.items())
assert provenance["headless"]
print(json.dumps({"nonroot": True, "read_only_root": True, "network": "loopback_only_outbound_denied", "private_temp": True, "actual_fiji_nuclei": 350, "regions_of_second_channel": len(np.unique(nucleoli))-1, "prepared_engine": prepared, "model_sha256": provenance["model_sha256"]}))
