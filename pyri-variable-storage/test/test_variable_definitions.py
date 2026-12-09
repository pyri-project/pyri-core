"""add_variable3 and add_variables (VariableDefinition), extended fields, capabilities, and VariableChange.subpath"""

import sqlite3
import uuid

import numpy as np

import pytest
import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC

from pyri.plugins import robdef as robdef_plugins
from pyri.util.variable_storage import new_variable_definition
from pyri.variable_storage import storage
from pyri.variable_storage.storage import VariableStorageDB, VariableStorageDatabaseError


@pytest.fixture
def node():
    node = RR.RobotRaconteurNode()
    node.Init(1)
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    yield node
    node.Shutdown()


@pytest.fixture
def db(node):
    db = VariableStorageDB("sqlite:///:memory:", node=node)
    db.RRServiceObjectInit(None, "")
    yield db
    db.close()


@pytest.fixture
def change_type_names(node):
    return {v: k for k, v in node.GetConstants("tech.pyri.variable_storage")["VariableChangeType"].items()}


def _def(node, device, name, value, **kwargs):
    return new_variable_definition(node, None, device, name, "string", value, **kwargs)


def test_add_variable3(db, node):
    d = _def(
        node,
        "dev",
        "v1",
        "a",
        tags=["bundle:t1"],
        persistence="persistent",
        reset_value="r",
        default_protection="read_only",
        doc="the doc",
        extended={"note": RR.VarValue("hello", "string")},
    )
    db.add_variable3(d, False)
    v = db.getf_variable("dev", "v1")
    assert v.value.data == "a"
    assert v.doc == "the doc" and v.info.doc == "the doc"
    assert db.getf_variable_reset_value("dev", "v1").data == "r"
    info = v.info
    assert info.persistence == 2 and info.default_protection == 1
    assert list(info.tags) == ["bundle:t1"]
    # extended is in the robdef for later versions; this version doesn't store it
    assert dict(info.extended) == {}
    assert dict(v.extended) == {}

    # The reset value defaults to the value
    db.add_variable3(_def(node, "dev", "v2", "b"), False)
    assert db.getf_variable_reset_value("dev", "v2").data == "b"
    assert dict(db.getf_variable_info("dev", "v2").extended) == {}


def test_add_variable3_overwrite(db, node, change_type_names):
    db.add_variable3(_def(node, "dev", "v1", "a"), False)
    with pytest.raises(RR.InvalidOperationException, match="already exists"):
        db.add_variable3(_def(node, "dev", "v1", "b"), False)
    gen = db.getf_variable_changes("")
    db.add_variable3(_def(node, "dev", "v1", "c", doc="new"), True)
    assert db.getf_variable_value("dev", "v1").data == "c"
    assert db.getf_variable_doc("dev", "v1") == "new"
    assert [change_type_names[c.change_type] for c in gen.Next().changes] == ["value", "info"]
    gen.Close()


@pytest.mark.parametrize(
    "field,value,message",
    [
        ("device", "", "device is empty"),
        ("name", "", "name is empty"),
        ("datatype", "", "datatype is empty"),
        ("persistence", 7, "invalid persistence"),
        ("default_protection", 9, "invalid default_protection"),
    ],
)
def test_invalid_definition(db, node, field, value, message):
    d = _def(node, "dev", "v1", "a")
    setattr(d, field, value)
    with pytest.raises(RR.InvalidArgumentException, match=message):
        db.add_variable3(d, False)


def test_add_variables_all_or_none(db, node, change_type_names):
    db.add_variable3(_def(node, "dev", "exists", "a"), False)
    gen = db.getf_variable_changes("")
    # The third one exists: nothing is added
    with pytest.raises(RR.InvalidOperationException):
        db.add_variables(
            [_def(node, "dev", "n1", "a"), _def(node, "dev", "n2", "b"), _def(node, "dev", "exists", "c")], False
        )
    assert sorted(db.getf_variable_names("dev")) == ["exists"]
    assert db.getf_variable_value("dev", "exists").data == "a"
    # A name twice in one batch
    with pytest.raises(RR.InvalidArgumentException, match="defined twice"):
        db.add_variables([_def(node, "dev", "n1", "a"), _def(node, "dev", "n1", "b")], False)
    assert sorted(db.getf_variable_names("dev")) == ["exists"]

    db.add_variables([_def(node, "dev", f"n{i}", str(i)) for i in range(5)], False)
    assert sorted(db.getf_variable_names("dev")) == ["exists"] + [f"n{i}" for i in range(5)]
    res = gen.Next()
    assert [(change_type_names[c.change_type], c.name) for c in res.changes] == [("added", f"n{i}") for i in range(5)]
    gen.Close()


def test_add_variables_overwrite(db, node):
    db.add_variable3(_def(node, "dev", "a", "1"), False)
    db.add_variables([_def(node, "dev", "a", "2"), _def(node, "dev", "b", "3")], True)
    assert db.getf_variable_value("dev", "a").data == "2"
    assert db.getf_variable_value("dev", "b").data == "3"


def test_add_variables_changes_come_together(db, node):
    # Every change of a batch is in the journal before any Next can see one of them
    journal = db._journal
    calls = []
    orig = journal.add_many
    journal.add_many = lambda changes: (calls.append(len(changes)), orig(changes))[1]
    db.add_variables([_def(node, "dev", f"n{i}", "x") for i in range(4)], False)
    assert calls == [4]


def test_change_subpath_is_empty_for_whole_values(db, node):
    gen = db.getf_variable_changes("")
    db.add_variable3(_def(node, "dev", "v1", "a"), False)
    db.setf_variable_value("dev", "v1", RR.VarValue("b", "string"))
    res = gen.Next()
    assert [c.subpath for c in res.changes] == ["", ""]
    assert dict(res.extended) == {}
    gen.Close()


# Capabilities


def _set_up(node, path):
    VariableStorageDB(f"sqlite:///{path}", node=node).close()


def test_database_requiring_unsupported_capability_is_refused(node, tmp_path):
    path = tmp_path / "caps.db"
    _set_up(node, path)
    with sqlite3.connect(path) as c:
        c.execute(
            "INSERT INTO pyri_database_capabilities (name, version, database_required) VALUES ('compressed', 1, 1)"
        )
    with pytest.raises(VariableStorageDatabaseError, match="capability 'compressed'"):
        _set_up(node, path)


def test_capability_not_required_by_the_database_is_accepted(node, tmp_path):
    path = tmp_path / "caps.db"
    _set_up(node, path)
    with sqlite3.connect(path) as c:
        c.execute(
            "INSERT INTO pyri_database_capabilities (name, version, database_required) VALUES ('compressed', 1, 0)"
        )
    _set_up(node, path)


def test_supported_capability_version(node, tmp_path, monkeypatch):
    path = tmp_path / "caps.db"
    _set_up(node, path)
    with sqlite3.connect(path) as c:
        c.execute(
            "INSERT INTO pyri_database_capabilities (name, version, database_required) VALUES ('compressed', 2, 1)"
        )
    monkeypatch.setattr(storage, "SUPPORTED_CAPABILITIES", {"compressed": 2})
    _set_up(node, path)
    monkeypatch.setattr(storage, "SUPPORTED_CAPABILITIES", {"compressed": 1})
    with pytest.raises(VariableStorageDatabaseError, match="capability 'compressed'"):
        _set_up(node, path)


def test_variable_with_unsupported_capability_is_not_read(node, tmp_path):
    path = tmp_path / "caps.db"
    db = VariableStorageDB(f"sqlite:///{path}?check_same_thread=False", node=node)
    db.RRServiceObjectInit(None, "")
    db.add_variable3(_def(node, "dev", "v1", "a"), False)
    db.add_variable3(_def(node, "dev", "v2", "b"), False)
    db.close()
    with sqlite3.connect(path) as c:
        c.execute("UPDATE pyri_variables SET required_capabilities = 'compressed' WHERE name = 'v1'")

    db = VariableStorageDB(f"sqlite:///{path}?check_same_thread=False", node=node)
    db.RRServiceObjectInit(None, "")
    try:
        for read in (db.getf_variable_value, db.getf_variable, db.getf_variable_reset_value):
            with pytest.raises(RR.RobotRaconteurException, match="capability 'compressed'"):
                read("dev", "v1")
        # Its info can still be read, and other variables are not affected
        assert db.getf_variable_info("dev", "v1").name == "v1"
        assert db.getf_variable_value("dev", "v2").data == "b"
    finally:
        db.close()


def test_open_existing_database_before_robdefs_are_registered(node, tmp_path):
    """The service opens the database before it registers its robdefs (see __main__): opening a database that has
    variables must not need them"""
    url = f"sqlite:///{tmp_path / 'db.sqlite'}"
    db = VariableStorageDB(url, node=node)
    db.RRServiceObjectInit(None, "")
    db.add_variable3(_def(node, "globals", "v1", "a"), False)
    db.close()

    node2 = RR.RobotRaconteurNode()
    node2.Init(1)
    try:
        db = VariableStorageDB(url, node=node2)
        RRC.RegisterStdRobDefServiceTypes(node2)
        robdef_plugins.register_all_plugin_robdefs(node2)
        db.RRServiceObjectInit(None, "")
        assert db.getf_variable_names("globals") == ["v1"]
        assert db.getf_variable_value("globals", "v1").data == "a"
        db.close()
    finally:
        node2.Shutdown()


def test_variable_uid(db, node):
    db.add_variables([_def(node, "dev", "v1", "a"), _def(node, "dev", "v2", "b")], False)
    uid1 = db.getf_variable_info("dev", "v1").uid
    uid2 = db.getf_variable_info("dev", "v2").uid
    for uid in (uid1, uid2):
        assert len(uid) == storage.UID_LENGTH
        assert set(uid) <= set("0123456789abcdefghjkmnpqrstvwxyz")
    assert uid1 != uid2
    assert db.getf_variable("dev", "v1").info.uid == uid1

    # Overwriting keeps the uid; setting the value doesn't change it
    db.add_variable3(_def(node, "dev", "v1", "c"), True)
    db.setf_variable_value("dev", "v1", RR.VarValue("d", "string"))
    assert db.getf_variable_info("dev", "v1").uid == uid1

    # Found with a query, and directly
    found = db.query_variables('{"uid": "%s"}' % uid2)
    assert [(v.device, v.name) for v in found] == [("dev", "v2")]
    info = db.getf_variable_info_by_uid(uid2)
    assert (info.device, info.name, info.uid) == ("dev", "v2", uid2)
    assert db.getf_variable_info_by_uid(uid1).name == "v1"
    # As VariableDefinition.uid, uppercase is accepted
    assert db.getf_variable_info_by_uid(uid2.upper()).name == "v2"
    # Not a uid at all: not found (VariableNotFound), not an invalid argument
    for bad in ("", "x", "i" * storage.UID_LENGTH):
        with pytest.raises(Exception, match="No variable has the uid"):
            db.getf_variable_info_by_uid(bad)

    # A deleted and re-added variable is a new variable
    db.delete_variable("dev", "v2")
    with pytest.raises(Exception, match="No variable has the uid"):
        db.getf_variable_info_by_uid(uid2)
    db.add_variable3(_def(node, "dev", "v2", "b"), False)
    uid3 = db.getf_variable_info("dev", "v2").uid
    assert uid3 not in (uid1, uid2)
    assert db.getf_variable_info_by_uid(uid3).name == "v2"

    # Deleting a device removes its variables from the index
    db.delete_device("dev")
    for uid in (uid1, uid3):
        with pytest.raises(Exception, match="No variable has the uid"):
            db.getf_variable_info_by_uid(uid)


def test_variable_uid_index_after_reopen(node, tmp_path):
    url = f"sqlite:///{tmp_path / 'vars.db'}"
    db = VariableStorageDB(url, node=node)
    db.RRServiceObjectInit(None, "")
    db.add_variable3(_def(node, "dev", "v1", "a"), False)
    uid = db.getf_variable_info("dev", "v1").uid
    db.close()
    db = VariableStorageDB(url, node=node)
    db.RRServiceObjectInit(None, "")
    try:
        assert db.getf_variable_info_by_uid(uid).name == "v1"
    finally:
        db.close()


def test_new_variable_uid_is_random():
    uids = {storage.new_variable_uid() for _ in range(1000)}
    assert len(uids) == 1000
    assert storage.UID_LENGTH == 16 and all(len(u) == 16 for u in uids)


def test_definition_uid(db, node):
    uid = "0123456789abcdef"
    db.add_variable3(_def(node, "dev", "v1", "a", uid=uid.upper()), False)  # Uppercase is stored lowercase
    assert db.getf_variable_info("dev", "v1").uid == uid
    assert db.getf_variable_info_by_uid(uid).name == "v1"

    # Overwriting with the same uid, or none, keeps it; a different one is refused
    db.add_variable3(_def(node, "dev", "v1", "b", uid=uid), True)
    db.add_variable3(_def(node, "dev", "v1", "c"), True)
    assert db.getf_variable_info("dev", "v1").uid == uid
    with pytest.raises(RR.InvalidOperationException, match="can't change"):
        db.add_variable3(_def(node, "dev", "v1", "d", uid="fedcba9876543210"), True)
    assert db.getf_variable_value("dev", "v1").data == "c"

    # Another variable's uid is refused
    with pytest.raises(RR.InvalidOperationException, match="already the uid of variable dev,v1"):
        db.add_variable3(_def(node, "dev", "v2", "a", uid=uid), False)

    # Invalid uids are refused
    for bad in ("0123456789abcde", "0123456789abcdefg", "0123456789abcdeu", "0123456789abcde-"):
        with pytest.raises(RR.InvalidArgumentException, match="Invalid variable uid"):
            db.add_variable3(_def(node, "dev", "v2", "a", uid=bad), False)

    # One uid twice in add_variables refuses all of them
    other = "fedcba9876543210"
    with pytest.raises(RR.InvalidArgumentException, match="more than one variable"):
        db.add_variables([_def(node, "dev", "v2", "a", uid=other), _def(node, "dev", "v3", "a", uid=other)], False)
    assert db.getf_variable_names("dev") == ["v1"]

    # Crockford decoding: i and l read as 1, o as 0 (in a definition, and to find a variable)
    assert storage.check_variable_uid("O1234567890ABCIL") == "01234567890abc11"
    db.add_variable3(_def(node, "dev", "v4", "a", uid="o123456789abcdel"), False)
    assert db.getf_variable_info("dev", "v4").uid == "0123456789abcde1"
    assert db.getf_variable_info_by_uid("O123456789ABCDEI").name == "v4"

    # A deleted variable's uid can be given again: loading the same external item again
    db.delete_variable("dev", "v1")
    db.add_variable3(_def(node, "dev", "v1_renamed", "a", uid=uid), False)
    assert db.getf_variable_info_by_uid(uid).name == "v1_renamed"


def _source_info(node, name="camera1", uid="6f1c2a7e-3b4d-4c5e-8f90-a1b2c3d4e5f6"):
    from RobotRaconteurCompanion.Util.IdentifierUtil import IdentifierUtil

    si = node.NewStructure("com.robotraconteur.sensordata.SensorDataSourceInfo")
    si.source = IdentifierUtil(node).CreateIdentifier(name, uid)
    si.source_world_pose = np.zeros((1,), dtype=node.GetNamedArrayDType("com.robotraconteur.geometry.Pose"))
    si.source_config_nonce = "n1"
    si.source_params = {}
    si.extended = {}
    return si


def _header(node, source_info):
    h = node.NewStructure("com.robotraconteur.sensordata.SensorDataHeader")
    h.ts = np.zeros((1,), dtype=node.GetPodDType("com.robotraconteur.datetime.TimeSpec2"))
    h.seqno = 7
    h.source_info = source_info
    return h


def _image(node, source_info):
    """A CompressedImage: the header is in image_info.data_header (the first *_info field)"""
    img = node.NewStructure("com.robotraconteur.image.CompressedImage")
    info = node.NewStructure("com.robotraconteur.image.ImageInfo")
    info.width = info.height = info.step = info.encoding = 0
    info.data_header = _header(node, source_info) if source_info is not None else None
    info.extended = {}
    img.image_info = info
    img.data = np.zeros(4, dtype=np.uint8)
    return RR.VarValue(img, "com.robotraconteur.image.CompressedImage")


def _sensor_data(node, source_info):
    """A SensorData: the header is its data_header"""
    sd = node.NewStructure("com.robotraconteur.sensor.SensorData")
    sd.data_header = _header(node, source_info)
    sd.data_flags = 0
    sd.data = np.zeros(3)
    sd.data_type = node.NewStructure("com.robotraconteur.datatype.DataType")
    sd.data_type.name = ""
    sd.data_type.type_code = 0
    sd.data_type.type_string = ""
    sd.data_type.array_type_code = 0
    sd.data_type.array_var_len = False
    sd.data_type.array_len = np.zeros(0, dtype=np.uint32)
    sd.data_units = []
    sd.parameters = {}
    sd.extended = {}
    return sd


def _image_def(node, name, header_source, **kwargs):
    return new_variable_definition(
        node, None, "dev", name, "com.robotraconteur.image.CompressedImage", _image(node, header_source), **kwargs
    )


def _source(info):
    si = info.source_info
    return si.source.name, str(uuid.UUID(bytes=si.source.uuid[0]["uuid_bytes"].tobytes()))


_NO_SOURCE = ("", "00000000-0000-0000-0000-000000000000")
_UUID = "6f1c2a7e-3b4d-4c5e-8f90-a1b2c3d4e5f6"


def test_sensor_data_header():
    # The places the standard sensor data types keep their header (see storage._sensor_data_header)
    node = RR.RobotRaconteurNode()
    node.Init(1)
    RRC.RegisterStdRobDefServiceTypes(node)
    try:
        si = _source_info(node)
        assert storage._sensor_data_header(_image(node, si).data).seqno == 7  # image_info.data_header
        assert storage._sensor_data_header(_image(node, None).data) is None
        sd = _sensor_data(node, si)
        assert storage._sensor_data_header(sd).seqno == 7  # data_header
        fid = node.NewStructure("com.robotraconteur.fiducial.FiducialSensorData")
        fid.sensor_data = _header(node, si)
        assert storage._sensor_data_header(fid).seqno == 7  # sensor_data, a SensorDataHeader
        pc = node.NewStructure("com.robotraconteur.pointcloud.sensor.PointCloudSensorData")
        pc.sensor_data = sd
        assert storage._sensor_data_header(pc).seqno == 7  # sensor_data, a SensorData
        scan = node.NewStructure("com.robotraconteur.laserscan.LaserScan")
        scan.scan_info = node.NewStructure("com.robotraconteur.laserscan.LaserScanInfo")
        scan.scan_info.data_header = _header(node, si)
        assert storage._sensor_data_header(scan).seqno == 7  # scan_info.data_header
        # FreeformImage and FreeformImagePart: a FreeformImageInfo, whose image_info has the header
        for t in ("FreeformImage", "FreeformImagePart"):
            ff = node.NewStructure(f"com.robotraconteur.image.{t}")
            ff.image_info = node.NewStructure("com.robotraconteur.image.FreeformImageInfo")
            ff.image_info.image_info = _image(node, si).data.image_info
            assert storage._sensor_data_header(ff).seqno == 7  # image_info.image_info.data_header
            ff.image_info.image_info = None
            assert storage._sensor_data_header(ff) is None
        # A device info is not sensor data, although its first *_info field is a struct
        cam = node.NewStructure("com.robotraconteur.imaging.camerainfo.CameraInfo")
        cam.device_info = node.NewStructure("com.robotraconteur.device.DeviceInfo")
        assert storage._sensor_data_header(cam) is None
        # Not sensor data
        assert storage._sensor_data_header("text") is None
        assert storage._sensor_data_header(np.zeros(6)) is None
        assert storage._sensor_data_header(node.NewStructure("com.robotraconteur.geometry.NamedPose")) is None
    finally:
        node.Shutdown()


def test_source_info(db, node):
    # From the value's header
    db.add_variable3(_image_def(node, "img", _source_info(node)), False)
    assert _source(db.getf_variable_info("dev", "img")) == ("camera1", _UUID)
    info = db.getf_variable_info("dev", "img").source_info
    assert info.source_config_nonce == ""  # Only the source is kept: the value's header has the rest
    # Given, for a value without a header; a header's source wins over the given one
    db.add_variable3(
        _def(
            node,
            "dev",
            "file",
            "a",
            source_info=_source_info(node, "calib_file", "11111111-2222-4333-8444-555555555555"),
        ),
        False,
    )
    assert _source(db.getf_variable_info("dev", "file"))[0] == "calib_file"
    db.add_variable3(
        _image_def(
            node,
            "img2",
            _source_info(node),
            source_info=_source_info(node, "other", "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"),
        ),
        False,
    )
    assert _source(db.getf_variable_info("dev", "img2"))[0] == "camera1"
    db.add_variable3(
        _image_def(node, "img3", None, source_info=_source_info(node, "other", "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee")),
        False,
    )
    assert _source(db.getf_variable_info("dev", "img3"))[0] == "other"
    db.add_variable3(_def(node, "dev", "plain", "a"), False)
    assert _source(db.getf_variable_info("dev", "plain")) == _NO_SOURCE

    # Queries see the source's name and uuid
    assert [v.name for v in db.query_variables('{"source.uuid": "%s"}' % _UUID)] == ["img", "img2"]
    assert [v.name for v in db.query_variables('{"source.name": "calib_file"}')] == ["file"]

    # The source follows the value: a new value's header, or none
    db.setf_variable_value("dev", "img", _image(node, _source_info(node, "camera2")))
    assert _source(db.getf_variable_info("dev", "img"))[0] == "camera2"
    db.setf_variable_reset_value("dev", "img", _image(node, None))  # The reset value leaves it
    assert _source(db.getf_variable_info("dev", "img"))[0] == "camera2"
    db.setf_variable_value("dev", "img", _image(node, None))
    assert _source(db.getf_variable_info("dev", "img")) == _NO_SOURCE
    db.setf_variable_value("dev", "file", RR.VarValue("b", "string"))
    assert _source(db.getf_variable_info("dev", "file")) == _NO_SOURCE

    # An empty source is no source
    db.setf_variable_value("dev", "img", _image(node, _source_info(node, "", None)))
    with db._lock:
        row = db._find_variable("dev", "img")
        assert all(getattr(row, c) is None for c in storage._SourceInfoCodec.COLUMNS)


def test_source_info_per_configuration(db, node):
    db.add_configuration("sim", "")
    db.add_variable3(_image_def(node, "img", _source_info(node, "real"), per_configuration=True), False)
    db.setf_variable_value_for_configuration("dev", "img", "sim", _image(node, _source_info(node, "simcam")))
    assert _source(db.getf_variable_info("dev", "img"))[0] == "real"
    db.setf_current_configuration("sim")
    assert _source(db.getf_variable_info("dev", "img"))[0] == "simcam"
    assert [v.name for v in db.query_variables('{"source.name": "simcam"}')] == ["img"]

    # Back to plain: the current configuration's value keeps its source; and per-configuration again
    db.setf_variable_per_configuration("dev", "img", False)
    assert _source(db.getf_variable_info("dev", "img"))[0] == "simcam"
    db.setf_variable_per_configuration("dev", "img", True)
    assert _source(db.getf_variable_info("dev", "img"))[0] == "simcam"
    with db._lock:
        row = db._find_variable("dev", "img")
        assert row.source_name is None and row.configuration_values[0].source_name == "simcam"


def test_times_stored_as_nanoseconds(node, tmp_path):
    url = f"sqlite:///{tmp_path / 'vars.db'}"
    db = VariableStorageDB(url, node=node)
    db.RRServiceObjectInit(None, "")
    db.add_variable3(_def(node, "dev", "v1", "a"), False)
    for i in range(5):  # updated_on increases with every change, even within one tick of the clock
        db.setf_variable_value("dev", "v1", RR.VarValue(str(i), "string"))
    info = db.getf_variable_info("dev", "v1")
    db.close()

    c = sqlite3.connect(str(tmp_path / "vars.db"))
    created, updated = c.execute("SELECT created_on, updated_on FROM pyri_variables").fetchone()
    c.close()
    assert isinstance(created, int) and isinstance(updated, int) and updated > created
    assert created == int(info.created_on[0]["seconds"]) * 1000000000 + int(info.created_on[0]["nanoseconds"])

    db = VariableStorageDB(url, node=node)
    db.RRServiceObjectInit(None, "")
    try:
        info2 = db.getf_variable_info("dev", "v1")
        for a, b in ((info.created_on, info2.created_on), (info.updated_on, info2.updated_on)):
            assert (a[0]["seconds"], a[0]["nanoseconds"]) == (b[0]["seconds"], b[0]["nanoseconds"])
            assert a[0]["clock_info"]["clock_type"] == b[0]["clock_info"]["clock_type"]
    finally:
        db.close()
