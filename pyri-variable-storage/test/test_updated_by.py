"""created_by and updated_by: the Robot Raconteur node that added or last changed a variable"""

import uuid

import pytest
import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC

from pyri.plugins import robdef as robdef_plugins
from pyri.util.variable_storage import new_variable_definition
from pyri.variable_storage.storage import VariableStorageDB

# ServerEndpoint.GetCurrentRemoteNodeID/Name are newer than Robot Raconteur 1.3.2: without them, the service can't
# tell which client calls, and records the writer as unknown
_HAS_REMOTE_NODE = hasattr(RR.ServerEndpoint, "GetCurrentRemoteNodeID")


def _node(name=None):
    node = RR.RobotRaconteurNode()
    if name:
        node.SetNodeName(name)
    node.Init()
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    return node


def _ident(ident):
    u = bytes(ident.uuid[0]["uuid_bytes"])
    return ident.name, (str(uuid.UUID(bytes=u)) if any(u) else "")


def _node_ident(node):
    return node.NodeName, node.NodeID.ToString("D")


def _def(node, client, name, value):
    return new_variable_definition(node, client, "dev", name, "string", RR.VarValue(value, "string"))


@pytest.fixture
def server():
    node = _node("updated_by_test_service")
    db = VariableStorageDB("sqlite:///:memory:", node=node)
    db.RRServiceObjectInit(None, "")
    yield node, db
    db.close()
    node.Shutdown()


def test_updated_by_service_itself(server):
    # Outside a request (a change the service makes itself, or a call in this process), the writer is the service's
    # own node
    node, db = server
    gen = db.getf_variable_changes("")
    db.add_variable3(_def(node, None, "v1", "a"), False)
    info = db.getf_variable_info("dev", "v1")
    assert _ident(info.created_by) == _node_ident(node) and _ident(info.updated_by) == _node_ident(node)
    assert [_ident(c.updated_by) for c in gen.Next().changes] == [_node_ident(node)]
    found = db.query_variables('{"updated_by.uuid": "%s"}' % node.NodeID.ToString("D"))
    assert [v.name for v in found] == ["v1"]
    # Change filters can use it
    mine = db.getf_variable_changes('{"updated_by.uuid": "%s"}' % node.NodeID.ToString("D"))
    db.setf_variable_value("dev", "v1", RR.VarValue("b", "string"))
    assert [c.name for c in mine.Next().changes] == ["v1"]
    db.add_variable_tags("dev", "v1", ["bundle:b1"])
    with db._lock:
        tag = db._find_variable("dev", "v1").tags[0]
        assert tag.source == "updated_by_test_service"


def _serve(server_node, db):
    t = RR.IntraTransport(server_node)
    server_node.RegisterTransport(t)
    t.StartServer()
    server_node.RegisterService("variable_storage", "tech.pyri.variable_storage.VariableStorage", db)


def _client(name):
    node = _node(name)
    t = RR.IntraTransport(node)
    node.RegisterTransport(t)
    c = node.ConnectService("rr+intra:///?nodename=updated_by_test_service&service=variable_storage")
    return node, c


def test_updated_by_client(tmp_path):
    # A database file, as the service uses: Robot Raconteur calls from its own threads
    server_node = _node("updated_by_test_service")
    db = VariableStorageDB(f"sqlite:///{tmp_path / 'vars.db'}", node=server_node)
    _serve(server_node, db)
    client1, c1 = _client("updated_by_client1")
    client2, c2 = _client(None)  # A client node with no name
    try:
        expected1 = _node_ident(client1) if _HAS_REMOTE_NODE else ("", "")
        expected2 = ("", client2.NodeID.ToString("D")) if _HAS_REMOTE_NODE else ("", "")
        gen = c2.getf_variable_changes("")

        c1.add_variable3(_def(client1, c1, "v1", "a"), False)
        info = c2.getf_variable_info("dev", "v1")
        assert _ident(info.created_by) == expected1 and _ident(info.updated_by) == expected1

        c2.setf_variable_value("dev", "v1", RR.VarValue("b", "string"))
        info = c1.getf_variable_info("dev", "v1")
        assert _ident(info.created_by) == expected1 and _ident(info.updated_by) == expected2

        # Each change says who made it, so a client can tell its own changes
        changes = gen.Next().changes
        assert [_ident(c.updated_by) for c in changes] == [expected1, expected2]
    finally:
        client1.Shutdown()
        client2.Shutdown()
        db.close()
        server_node.Shutdown()
