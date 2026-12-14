from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from . import models
from typing import List, Any
import RobotRaconteur as RR
from RobotRaconteurCompanion.Util import DateTimeUtil as rr_datetime_util
import datetime
import importlib.metadata
import json
import re
import secrets
import threading
import uuid

import numpy as np

from pyri.plugins import variable_tags as tag_plugins
from pyri.util import variable_tags as vt
from .tags import TagNotDefinedError, TagRegistry

import sqlalchemy

from .changes import VariableChangeJournal, VariableChangeFilters, VariableChangesGenerator, VariableFilterError
from RobotRaconteur import RobotRaconteurPython as RRPython
from RobotRaconteur.RobotRaconteurPython import MessageElementToBytes, MessageElementFromBytes
from RobotRaconteur.RobotRaconteurPythonUtil import PackMessageElement, UnpackMessageElement


def _rr_varvalue_to_bytes(val, node):
    m = PackMessageElement(val, "varvalue", node=node)
    return MessageElementToBytes(m)


def _rr_varvalue_from_bytes(b, node):
    m = MessageElementFromBytes(b)
    try:
        return UnpackMessageElement(m, "varvalue", node=node)
    except RR.MessageElementNotFoundException:
        # A value stored before its structure gained a field (such as PyriDeviceInfo.tags): read the new fields as
        # null. A new field that can't be null (a number) still fails
        if not _add_missing_structure_fields(m, node):
            raise
        return UnpackMessageElement(m, "varvalue", node=node)


# The message element types that hold nested elements: structure, map_int32, map_string and list
_NESTED_ELEMENT_TYPES = (
    RRPython.DataTypes_structure_t,
    RRPython.DataTypes_vector_t,
    RRPython.DataTypes_dictionary_t,
    RRPython.DataTypes_list_t,
    RRPython.DataTypes_varvalue_t,
)


def _add_missing_structure_fields(m, node) -> bool:
    """Add a null element for each field a packed structure (at any depth of m) is missing. Returns True if any was
    added"""
    if m.ElementType not in _NESTED_ELEMENT_TYPES:
        return False
    elements = m.GetData().Elements
    added = False
    for i in range(elements.size()):
        added = _add_missing_structure_fields(elements[i], node) or added
    if m.ElementType != RRPython.DataTypes_structure_t:
        return added
    try:
        fields = type(node.NewStructure(m.ElementTypeName)).__slots__
    except Exception:
        return added
    present = {elements[i].ElementName for i in range(elements.size())}
    for f in fields:
        if f not in present:
            e = RRPython.MessageElement()
            e.ElementName = f
            e.ElementType = RRPython.DataTypes_void_t
            elements.append(e)
            added = True
    return added


# A PyRI variable database has a pyri_database_info table (models.DatabaseInfo) with these rows, written when the
# database is created:
#   magic           PYRI_DATABASE_MAGIC: identifies a PyRI variable database
#   format_version  PYRI_DATABASE_FORMAT_VERSION. 1: joint angles and orientations in radians (PyRI 0.5)
#   angular_units   "radians"
#   linear_units    "meters"
#   database_id     a UUID, to tell databases (and copies) apart
#   created_by      the pyri-variable-storage version that created it
#   created_on      when it was created (ISO 8601, UTC)
# SQLite databases are also marked with the SQLite header field application_id (PYRI_DATABASE_APPLICATION_ID).
# Databases from before the table (PyRI 0.4 and earlier, which stored joint angles in degrees) are refused.
PYRI_DATABASE_MAGIC = "pyri-variable-storage-database"
PYRI_DATABASE_FORMAT_VERSION = 1
PYRI_DATABASE_APPLICATION_ID = 0x50795249  # "PyRI"


# The capabilities (storage features) this version supports: name -> highest version. A database that requires a
# capability not listed here, or a newer version of it, is refused; so is reading a variable whose
# required_capabilities name one. Nothing uses capabilities yet: every value is a varvalue packed as a Robot Raconteur
# message element, message format version 2 (_rr_varvalue_to_bytes)
SUPPORTED_CAPABILITIES = {}


class VariableStorageDatabaseError(Exception):
    """The database is not a PyRI variable database this version can use"""


def _new_database_info():
    try:
        created_by = f"pyri-variable-storage {importlib.metadata.version('pyri-variable-storage')}"
    except importlib.metadata.PackageNotFoundError:
        created_by = "pyri-variable-storage"
    return {
        "magic": PYRI_DATABASE_MAGIC,
        "format_version": str(PYRI_DATABASE_FORMAT_VERSION),
        "angular_units": "radians",
        "linear_units": "meters",
        "database_id": str(uuid.uuid4()),
        "created_by": created_by,
        "created_on": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }


def check_database(engine):
    """Check that the database is a PyRI variable database of the format this code uses, and set up a new (empty)
    database. Returns the database info (key -> value). Raises VariableStorageDatabaseError."""
    info_table = models.DatabaseInfo.__table__
    sqlite = engine.dialect.name == "sqlite"
    with engine.begin() as conn:
        tables = set(sqlalchemy.inspect(conn).get_table_names())
        application_id = conn.exec_driver_sql("PRAGMA application_id").scalar() if sqlite else None

        if len(tables) == 0 and not application_id:
            # A new database
            info = _new_database_info()
            info_table.create(conn)
            conn.execute(info_table.insert(), [{"key": k, "value": v} for k, v in info.items()])
            if sqlite:
                conn.exec_driver_sql(f"PRAGMA application_id = {PYRI_DATABASE_APPLICATION_ID}")
            return info

        if info_table.name not in tables:
            if models.Variable.__tablename__ in tables:
                raise VariableStorageDatabaseError(
                    "The database was created by PyRI 0.4 or earlier, which stored joint angles in degrees. PyRI "
                    "now uses radians, so the database can't be used: start a new database file"
                )
            raise VariableStorageDatabaseError("The database is not a PyRI variable database")

        info = {r.key: r.value for r in conn.execute(info_table.select())}
        info = _check_database_version(info, application_id, sqlite)
        _check_database_capabilities(conn, tables)
        return info


def _check_database_version(info, application_id, sqlite):
    if info.get("magic") != PYRI_DATABASE_MAGIC or (sqlite and application_id != PYRI_DATABASE_APPLICATION_ID):
        raise VariableStorageDatabaseError("The database is not a PyRI variable database")
    try:
        version = int(info.get("format_version"))
    except (TypeError, ValueError):
        version = None
    if version != PYRI_DATABASE_FORMAT_VERSION:
        newer = " newer" if version is not None and version > PYRI_DATABASE_FORMAT_VERSION else "n unknown"
        raise VariableStorageDatabaseError(
            f"The database was created by a{newer} version of PyRI (database format version "
            f"{info.get('format_version')}; this version uses format version {PYRI_DATABASE_FORMAT_VERSION})"
        )
    return info


def _check_database_capabilities(conn, tables):
    """Refuse a database that requires a capability this version doesn't support"""
    caps_table = models.DatabaseCapability.__table__
    if caps_table.name not in tables:
        return
    for r in conn.execute(caps_table.select()):
        if not r.database_required:
            continue
        supported = SUPPORTED_CAPABILITIES.get(r.name)
        if supported is None or r.version > supported:
            raise VariableStorageDatabaseError(
                f"The database requires the capability {r.name!r} (version {r.version}), which this version of "
                "PyRI doesn't support: update PyRI"
            )


_PERSISTENCE_NAMES = {0: "temporary", 1: "normal", 2: "persistent", 3: "const"}

# The source recorded for tags that clients add
# A tag's source when the node that added it isn't known (see VariableStorageDB._tag_source)
_CLIENT_SOURCE = "client"
DEFAULT_CONFIGURATION = "default"
# While a variable with this tag exists (the program master's, while a program runs), the current configuration
# can't change
_PROGRAM_RUNNING_TAG = vt.Tag("system", "program_running")


# Crockford base32, lowercase: no i, l, o or u, so a uid can't be misread or spell words
_UID_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"
UID_LENGTH = 16


def new_variable_uid() -> str:
    """A new random variable uid: UID_LENGTH lowercase Crockford base32 characters (80 bits)"""
    n = secrets.randbits(5 * UID_LENGTH)
    return "".join(_UID_ALPHABET[(n >> (5 * i)) & 31] for i in range(UID_LENGTH))


# Crockford decoding reads these letters as the digits they look like
_UID_ALIASES = str.maketrans("ilo", "110")


def _normalize_uid(uid: str) -> str:
    """uid in its stored form: lowercase, with Crockford's aliases (i and l for 1, o for 0) replaced"""
    return (uid or "").lower().translate(_UID_ALIASES)


def check_variable_uid(uid: str) -> str:
    """uid, checked: UID_LENGTH Crockford base32 characters. Uppercase and Crockford's aliases (i and l for 1, o for
    0) are accepted, and returned in the stored form (_normalize_uid)"""
    u = _normalize_uid(uid)
    if len(u) != UID_LENGTH or any(c not in _UID_ALPHABET for c in u):
        raise RR.InvalidArgumentException(
            f"Invalid variable uid {uid!r}: it must be {UID_LENGTH} Crockford base32 characters ({_UID_ALPHABET})"
        )
    return u


_NS_PER_SECOND = 1000000000
# NowUTC returns a naive datetime in UTC
_EPOCH = datetime.datetime(1970, 1, 1)


def _datetime_ns(dt) -> int:
    """A com.robotraconteur.datetime.DateTimeUTC as nanoseconds since the Unix epoch, as the database stores times"""
    return int(dt[0]["seconds"]) * _NS_PER_SECOND + int(dt[0]["nanoseconds"])


def _sensor_data_header(data):
    """The com.robotraconteur.sensordata.SensorDataHeader in a value of a standard sensor data type, or None.

    The standard types have it in a data_header or sensor_data field, or, if the struct has neither, in one of those
    in its first field whose name contains "_info" (ImageInfo, LaserScanInfo, OcTreeInfo), or, for a FreeformImage,
    in the first "_info" field of that (FreeformImageInfo.image_info). A sensor_data field can also be a SensorData
    (PointCloudSensorData), which has the header in its data_header"""
    return _sensor_data_header_in(data, 2)


def _sensor_data_header_in(data, info_depth):
    # _sensor_data_header, looking at most info_depth levels into "_info" fields
    fields = getattr(type(data), "__slots__", None)
    if not fields:
        return None
    if "data_header" not in fields and "sensor_data" not in fields:
        if info_depth == 0:
            return None
        info = next((f for f in fields if "_info" in f), None)
        if info is None:
            return None
        return _sensor_data_header_in(getattr(data, info, None), info_depth - 1)
    for name in ("data_header", "sensor_data"):
        h = getattr(data, name, None)
        if h is None:
            continue
        if not hasattr(h, "source_info"):
            h = getattr(h, "data_header", None)  # SensorData
        if h is not None and hasattr(h, "source_info"):
            return h
    return None


class _SourceInfoCodec:
    """Where a value came from, to and from the source_* columns (models._SourceInfoColumns): the source (an
    Identifier) of a com.robotraconteur.sensordata.SensorDataSourceInfo. The rest of the source info (pose, nonce,
    params) is not stored: a sensor data value carries all of it in its own header"""

    COLUMNS = ("source_name", "source_uuid")

    def __init__(self, node):
        self._node = node
        self._source_info_type = node.GetStructureType("com.robotraconteur.sensordata.SensorDataSourceInfo")
        self._identifier_type = node.GetStructureType("com.robotraconteur.identifier.Identifier")
        self._uuid_dt = node.GetPodDType("com.robotraconteur.uuid.UUID")
        self._pose_dt = node.GetNamedArrayDType("com.robotraconteur.geometry.Pose")

    def to_columns(self, si) -> dict:
        """The columns for a SensorDataSourceInfo (None, or one whose source is empty: no source)"""
        cols = dict.fromkeys(self.COLUMNS)
        ident = si.source if si is not None else None
        if ident is not None:
            cols["source_name"] = ident.name or None
            if ident.uuid is not None:
                b = np.asarray(ident.uuid["uuid_bytes"], dtype=np.uint8).tobytes()
                if any(b):
                    cols["source_uuid"] = b
        return cols

    def value_columns(self, value, given=None) -> dict:
        """The columns for a value: the source_info of its sensor data header (see _sensor_data_header), or, if it has
        none or its source is empty, the source_info given (VariableDefinition.source_info), or no source"""
        header = _sensor_data_header(getattr(value, "data", None))
        cols = self.to_columns(header.source_info if header is not None else None)
        if cols["source_name"] is None and cols["source_uuid"] is None:
            cols = self.to_columns(given)
        return cols

    @classmethod
    def columns_of(cls, row) -> dict:
        """The source_* columns of a pyri_variables or pyri_variable_values row (None: no row)"""
        if row is None:
            return dict.fromkeys(cls.COLUMNS)
        return {c: getattr(row, c) for c in cls.COLUMNS}

    @classmethod
    def set_columns(cls, row, cols: dict):
        for c in cls.COLUMNS:
            setattr(row, c, cols[c])

    def identifier(self, name, uuid_bytes):
        """A com.robotraconteur.identifier.Identifier from a name and the uuid's 16 bytes (either may be None)"""
        ident = self._identifier_type()
        ident.name = name or ""
        ident.uuid = np.zeros((1,), dtype=self._uuid_dt)
        if uuid_bytes:
            ident.uuid[0]["uuid_bytes"] = np.frombuffer(uuid_bytes, dtype=np.uint8)
        return ident

    def from_columns(self, cols: dict):
        """A SensorDataSourceInfo with the stored source; the other fields empty"""
        si = self._source_info_type()
        si.source = self.identifier(cols["source_name"], cols["source_uuid"])
        si.source_world_pose = np.zeros((1,), dtype=self._pose_dt)
        si.source_config_nonce = ""
        si.source_params = {}
        si.extended = {}
        return si

    @staticmethod
    def query_doc(cols: dict) -> dict:
        return {
            "name": cols["source_name"] or "",
            "uuid": str(uuid.UUID(bytes=cols["source_uuid"])) if cols["source_uuid"] else "",
        }


def _node_doc(name, uuid_bytes) -> dict:
    """A node (name, NodeID bytes) in a query document"""
    return {"name": name or "", "uuid": str(uuid.UUID(bytes=uuid_bytes)) if uuid_bytes else ""}


def _datetime_doc(dt):
    return {"seconds": int(dt[0]["seconds"]), "nanoseconds": int(dt[0]["nanoseconds"])}


class _VarMeta:
    """A variable's metadata, as the in-memory cache keeps it: everything but the values"""

    __slots__ = (
        "id",
        "uid",
        "device",
        "name",
        "datatype",
        "persistence",
        "default_protection",
        "doc",
        "created_on",
        "updated_on",
        "per_configuration",
        "source",
        "created_by",
        "updated_by",
        "tags",
        "required_capabilities",
        "query_doc",
        "query_json",
    )

    def tag_strings(self):
        return [str(t) for t in self.tags]


class VariableStorageDB(object):
    def __init__(
        self, connect_string: str = "sqlite:///:memory:", device_info=None, node: RR.RobotRaconteurNode = None
    ):
        self._lock = threading.Lock()
        if node is None:
            self._node = RR.RobotRaconteurNode.s
        else:
            self._node = node
        self.device_info = device_info
        # Made on first use: the service's robdefs (com.robotraconteur.datetime) are registered after the database
        # is opened
        self.__datetime_util = None
        self.__source_info_codec = None
        self.__exchange = None
        self.__database_tree = None
        self.__database_git = None
        # The largest file export_variables makes or import_variables accepts, in bytes
        self.max_transfer_size = 64 * 1024 * 1024
        # The folder of the git functions (database snapshots in git; see .database_tree.git_service). None: off
        self.git_dir = None

        self._engine = create_engine(connect_string)
        self._database_info = check_database(self._engine)
        self._Session = sessionmaker(bind=self._engine)
        self._session: Session = self._Session()
        models.Base.metadata.create_all(self._engine)
        # The version of each capability used in the database
        self._capabilities = {c.name: c.version for c in self._session.query(models.DatabaseCapability)}
        self._current_configuration = self._init_configurations()

        self._tags = TagRegistry()
        self._sync_tag_plugins()

        self._journal = VariableChangeJournal()
        self._filters = VariableChangeFilters()

        # The metadata of every variable, (device, name) -> _VarMeta. Loaded on first use (see _cache), and updated
        # with every change in _record_changes, which also sends the change notifications, so it can't drift from
        # the database
        self.__cache = None
        # The same metadata by uid: uid -> _VarMeta. Kept with the cache (_cache_put, _cache_remove)
        self.__by_uid = {}

    def _init_configurations(self):
        # A new database has one configuration, default, which is current. Exactly one is current
        try:
            configs = self._session.query(models.Configuration).order_by(models.Configuration.name).all()
            if not configs:
                c = models.Configuration(name=DEFAULT_CONFIGURATION, doc="The default configuration")
                c.created_on = self._now_ns()
                c.is_current = True
                self._session.add(c)
                configs = [c]
            current = [c for c in configs if c.is_current]
            if len(current) != 1:
                for c in configs:
                    c.is_current = c is configs[0]
                current = [configs[0]]
            self._session.commit()
            return current[0].name
        except:
            self._session.rollback()
            raise

    def _sync_tag_plugins(self):
        try:
            self._tags.sync_plugins(
                self._session,
                tag_plugins.get_all_tag_categories(),
                tag_plugins.get_all_tag_definitions(),
                self._now_ns(),
            )
            self._session.commit()
        except:
            self._session.rollback()
            raise
        self._tags.load(self._session)

    @property
    def _cache(self):
        # CALL LOCKED (or from RRServiceObjectInit)! Loaded on first use, not in __init__: reading the variables'
        # times needs the service's robdefs (com.robotraconteur.datetime), which are registered after the database
        # is opened
        if self.__cache is None:
            self.__cache = {}
            self.__by_uid = {}
            try:
                for var in self._session.query(models.Variable):
                    self._cache_put(var)
            except:
                self.__cache = None
                self.__by_uid = {}
                raise
        return self.__cache

    @property
    def _datetime_util(self):
        if self.__datetime_util is None:
            self.__datetime_util = rr_datetime_util.DateTimeUtil(self._node)
        return self.__datetime_util

    @property
    def _exchange(self):
        # Importing and exporting files (export_variables, import_variables): made on first use
        if self.__exchange is None:
            from .exchange import VariableExchange

            self.__exchange = VariableExchange(self, max_file_size=self.max_transfer_size)
        return self.__exchange

    @property
    def _database_tree(self):
        # Database trees (export_database_tree, import_database_tree): made on first use
        if self.__database_tree is None:
            from .database_tree.service import DatabaseTreeService

            self.__database_tree = DatabaseTreeService(self)
        return self.__database_tree

    @property
    def _database_git(self):
        # The git functions (git_snapshot, getf_git_history, ...): made on first use
        if self.__database_git is None:
            from .database_tree.git_service import DatabaseGit

            self.__database_git = DatabaseGit(self, self.git_dir)
        return self.__database_git

    @property
    def _source_info_codec(self):
        if self.__source_info_codec is None:
            self.__source_info_codec = _SourceInfoCodec(self._node)
        return self.__source_info_codec

    def _now_ns(self) -> int:
        # The time now, in nanoseconds since the Unix epoch, from the node's clock (as UtcNow). Usable before the
        # robdefs are registered
        d = self._node.NowUTC() - _EPOCH
        return (d.days * 86400 + d.seconds) * _NS_PER_SECOND + d.microseconds * 1000

    def _ns_datetime(self, ns: int):
        # A time stored in the database (nanoseconds since the Unix epoch) as a DateTimeUTC, with the clock_info the
        # service's own times have (the default clock)
        dt = self._datetime_util.UtcNow()
        dt[0]["seconds"] = ns // _NS_PER_SECOND
        dt[0]["nanoseconds"] = ns % _NS_PER_SECOND
        return dt

    @property
    def database_info(self):
        """The database's pyri_database_info rows (magic, format_version, angular_units, linear_units, ...)"""
        return dict(self._database_info)

    def RRServiceObjectInit(self, ctx, service_path):
        self._variable_not_found = self._node.GetExceptionType("tech.pyri.variable_storage.VariableNotFound")
        self._variable_tag_not_defined = self._node.GetExceptionType("tech.pyri.variable_storage.VariableTagNotDefined")
        self._variable_capability_not_supported = self._node.GetExceptionType(
            "tech.pyri.variable_storage.VariableCapabilityNotSupported"
        )
        self._variable_configuration_value_not_found = self._node.GetExceptionType(
            "tech.pyri.variable_storage.VariableConfigurationValueNotFound"
        )
        self._configuration = self._node.GetStructureType("tech.pyri.variable_storage.Configuration")
        self._variable_info = self._node.GetStructureType("tech.pyri.variable_storage.VariableInfo")
        self._variable_value_and_info = self._node.GetStructureType("tech.pyri.variable_storage.VariableValueAndInfo")
        self._variable_change = self._node.GetStructureType("tech.pyri.variable_storage.VariableChange")
        self._variable_change_list = self._node.GetStructureType("tech.pyri.variable_storage.VariableChangeList")
        self._variable_name = self._node.GetStructureType("tech.pyri.variable_storage.VariableName")
        self._bundle_member = self._node.GetStructureType("tech.pyri.variable_storage.BundleMember")
        self._tag_category = self._node.GetStructureType("tech.pyri.variable_storage.TagCategory")
        self._tag_definition = self._node.GetStructureType("tech.pyri.variable_storage.TagDefinition")
        self._variable_change_type = self._node.GetConstants("tech.pyri.variable_storage")["VariableChangeType"]
        with self._lock:
            self._cache

    # The metadata cache

    def _cache_put(self, var: models.Variable):
        # CALL LOCKED (or from __init__)! Cache var's metadata, from the database row
        m = _VarMeta()
        m.id = var.id
        m.uid = var.uid
        m.device = var.device
        m.name = var.name
        m.datatype = var.datatype
        m.persistence = var.persistence
        m.default_protection = var.default_protection
        m.doc = var.doc if var.doc is not None else ""
        m.created_on = self._ns_datetime(var.created_on)
        m.updated_on = self._ns_datetime(var.updated_on)
        m.created_by = (var.created_by_name, var.created_by_uuid)
        m.updated_by = (var.updated_by_name, var.updated_by_uuid)
        m.per_configuration = bool(var.per_configuration)
        # The source of the value clients see: for a per-configuration variable, the current configuration's
        m.source = _SourceInfoCodec.columns_of(
            self._value_row(var, self._current_configuration) if m.per_configuration else var
        )
        m.tags = [vt.Tag(t.category, t.name, t.param) for t in var.tags]
        m.required_capabilities = var.required_capabilities or ""
        m.query_doc = self._query_doc(m)
        m.query_json = json.dumps(m.query_doc)
        prev = self._cache.get((m.device, m.name))
        if prev is not None:
            self.__by_uid.pop(prev.uid, None)
        self._cache[(m.device, m.name)] = m
        self.__by_uid[m.uid] = m
        return m

    def _cache_remove(self, device: str, name: str):
        # CALL LOCKED! Remove a variable from the cache, and return its _VarMeta (or None)
        m = self._cache.pop((device, name), None)
        if m is not None:
            self.__by_uid.pop(m.uid, None)
        return m

    def _query_doc(self, m: _VarMeta):
        # The document queries and change filters are tested against
        return {
            "uid": m.uid,
            "device": m.device,
            "name": m.name,
            "datatype": m.datatype,
            "persistence": _PERSISTENCE_NAMES.get(m.persistence, str(m.persistence)),
            "doc": m.doc,
            "created_on": _datetime_doc(m.created_on),
            "updated_on": _datetime_doc(m.updated_on),
            "per_configuration": m.per_configuration,
            "source": _SourceInfoCodec.query_doc(m.source),
            "created_by": _node_doc(*m.created_by),
            "updated_by": _node_doc(*m.updated_by),
            "tags": m.tag_strings(),
            "tag": [
                {
                    "category": t.category,
                    "name": t.name,
                    "param": vt.param_value(self._tags.param_type(t.category, t.name), t.param),
                }
                for t in m.tags
            ],
        }

    def _meta(self, device: str, name: str) -> _VarMeta:
        # CALL LOCKED!
        m = self._cache.get((device, name))
        if m is None:
            raise self._variable_not_found(f"Variable {device},{name} not found")
        return m

    # Times and changes

    def _writer(self):
        # CALL in the request's thread! The node making the current change, as (NodeName or None, NodeID bytes): the
        # calling client's node, or the service's own node outside a request (a change the service makes itself, or
        # a call in this process). (None, None) when Robot Raconteur can't say: ServerEndpoint.GetCurrentRemoteNodeID
        # and GetCurrentRemoteNodeName are newer than Robot Raconteur 1.3.2
        try:
            RR.ServerEndpoint.GetCurrentEndpoint()
        except RR.InvalidOperationException:
            return self._node.NodeName or None, uuid.UUID(self._node.NodeID.ToString("D")).bytes
        get_nodeid = getattr(RR.ServerEndpoint, "GetCurrentRemoteNodeID", None)
        get_nodename = getattr(RR.ServerEndpoint, "GetCurrentRemoteNodeName", None)
        if get_nodeid is None or get_nodename is None:
            return None, None
        return get_nodename() or None, uuid.UUID(get_nodeid().ToString("D")).bytes

    def _tag_source(self):
        # CALL in the request's thread! The source of a tag a client adds: the node's name, or its NodeID
        name, uuid_bytes = self._writer()
        if name:
            return name
        return str(uuid.UUID(bytes=uuid_bytes)) if uuid_bytes else _CLIENT_SOURCE

    def _now_after(self, prev_updated_on):
        # CALL LOCKED! The time now (a DateTimeUTC), but later than prev_updated_on (as stored: nanoseconds, or None),
        # so that a variable's updated_on increases with every change even within one tick of the clock
        now = self._datetime_util.UtcNow()
        if prev_updated_on is not None and _datetime_ns(now) <= prev_updated_on:
            now = self._ns_datetime(prev_updated_on + 1)
        return now

    def _touch(self, var: models.Variable):
        # CALL LOCKED! Set updated_on for a change to var, and return it
        now = self._now_after(var.updated_on)
        var.updated_on = _datetime_ns(now)
        var.updated_by_name, var.updated_by_uuid = self._writer()
        return now

    def _record_change(self, change_type: str, var: models.Variable, updated_on):
        # CALL LOCKED, after the commit!
        self._record_changes([(change_type, var, updated_on)])

    def _record_changes(self, changes):
        # CALL LOCKED, after the commit! changes: (change_type, var, updated_on[, configuration[, old_name]]). Updates
        # the metadata cache, and adds the changes to the journal together. For "deleted", var is the deleted
        # variable's _VarMeta. For "configuration", var is None. For "renamed", old_name is the old name.
        # configuration defaults to the current one for a per-configuration variable's change
        now = self._datetime_util.UtcNow()
        writer = self._writer_for_journal()
        entries = []
        for change in changes:
            change_type, var, updated_on = change[:3]
            configuration = change[3] if len(change) > 3 else None
            old_name = change[4] if len(change) > 4 else ""
            if change_type == "configuration":
                entries.append(("configuration", "", "", "", [], None, now, "", None, configuration or "", writer))
                continue
            if change_type == "deleted":
                m = self._cache_remove(var.device, var.name) or var
            elif change_type == "renamed":
                self._cache_remove(var.device, old_name)
                m = self._cache_put(var)
            else:
                m = self._cache_put(var)
            if configuration is None:
                configuration = self._current_configuration if m.per_configuration else ""
            entries.append(
                (
                    change_type,
                    m.device,
                    m.name,
                    m.datatype,
                    m.tag_strings(),
                    updated_on,
                    now,
                    "",
                    m.query_doc,
                    configuration,
                    writer,
                    old_name,
                )
            )
        self._journal.add_many(entries)

    def _writer_for_journal(self):
        # CALL LOCKED, in the request's thread! The writer of a change, for the journal: (query document, Identifier)
        name, uuid_bytes = self._writer()
        return _node_doc(name, uuid_bytes), self._source_info_codec.identifier(name, uuid_bytes)

    # Reading

    def getf_device_names(self) -> List[str]:
        with self._lock:
            return sorted({k[0] for k in self._cache})

    def getf_variable_names(self, device: str) -> List[str]:
        with self._lock:
            return sorted(k[1] for k in self._cache if k[0] == device)

    def _make_variable_info(self, m: _VarMeta):
        # CALL LOCKED!
        res = self._variable_info()
        res.uid = m.uid
        res.name = m.name
        res.device = m.device
        res.datatype = m.datatype
        res.persistence = m.persistence
        res.default_protection = m.default_protection
        res.created_on = m.created_on
        res.updated_on = m.updated_on
        res.tags = m.tag_strings()
        res.doc = m.doc
        res.per_configuration = m.per_configuration
        res.configuration = self._current_configuration if m.per_configuration else ""
        res.source_info = self._source_info_codec.from_columns(m.source)
        res.created_by = self._source_info_codec.identifier(*m.created_by)
        res.updated_by = self._source_info_codec.identifier(*m.updated_by)
        res.user_permissions = []
        res.group_permissions = []
        res.extended = {}
        return res

    def _check_capabilities(self, m):
        # CALL LOCKED! Refuse to read a value that needs a capability this version doesn't support
        if not m.required_capabilities:
            return
        for cap in m.required_capabilities.split(","):
            cap = cap.strip()
            if not cap:
                continue
            supported = SUPPORTED_CAPABILITIES.get(cap)
            if supported is None or self._capabilities.get(cap, 1) > supported:
                raise self._variable_capability_not_supported(
                    f"Variable {m.device},{m.name} needs the capability {cap!r}, which this version of PyRI "
                    "doesn't support"
                )

    def _value_of(self, var: models.Variable, reset=False):
        # CALL LOCKED! The value (or reset value) of a variable: for a per-configuration variable, the current
        # configuration's
        self._check_capabilities(var)
        if var.per_configuration:
            row = self._value_row(var, self._current_configuration)
            if row is None:
                raise self._value_not_found(var, self._current_configuration)
            return _rr_varvalue_from_bytes(row.reset_value if reset else row.value, self._node)
        return _rr_varvalue_from_bytes(var.reset_value if reset else var.value, self._node)

    def _value_row(self, var: models.Variable, configuration: str):
        # CALL LOCKED! A per-configuration variable's value row for configuration, or None
        for row in var.configuration_values:
            if row.configuration == configuration:
                return row
        return None

    def _value_not_found(self, var: models.Variable, configuration: str):
        # CALL LOCKED!
        has = sorted(r.configuration for r in var.configuration_values)
        return self._variable_configuration_value_not_found(
            f"Variable {var.device},{var.name} has no value for the configuration {configuration}"
            + (f" (it has values for: {', '.join(has)})" if has else " (it has no values)")
        )

    def _set_value(self, var: models.Variable, value, configuration=None, reset=False):
        # CALL LOCKED! Set the value (or reset value) of a variable, and its updated_on; for a per-configuration
        # variable, configuration's (default the current one), adding the row if needed (its reset value is then the
        # value). Setting the value sets its source from the value's sensor data header (none if it has none);
        # setting the reset value leaves the source. Returns updated_on
        self._check_capabilities(var)
        b = _rr_varvalue_to_bytes(value, self._node)
        source = self._source_info_codec.value_columns(value)
        updated_on = self._touch(var)
        if var.per_configuration:
            configuration = configuration or self._current_configuration
            row = self._value_row(var, configuration)
            if row is None:
                row = models.VariableValue(configuration=configuration, value=b, reset_value=b)
                _SourceInfoCodec.set_columns(row, source)
                var.configuration_values.append(row)
            elif reset:
                row.reset_value = b
            else:
                row.value = b
                _SourceInfoCodec.set_columns(row, source)
            row.updated_on = var.updated_on
            row.updated_by_name, row.updated_by_uuid = var.updated_by_name, var.updated_by_uuid
        elif reset:
            var.reset_value = b
        else:
            var.value = b
            _SourceInfoCodec.set_columns(var, source)
        return updated_on

    def getf_variable_info(self, device: str, name: str) -> "tech.pyri.variable_storage.VariableInfo":  # noqa: F821 (a Robot Raconteur structure type)
        with self._lock:
            return self._make_variable_info(self._meta(device, name))

    def getf_variable_info_by_uid(self, uid: str) -> "tech.pyri.variable_storage.VariableInfo":  # noqa: F821 (a Robot Raconteur structure type)
        """The info (with device and name) of the variable with uid (uppercase and Crockford's aliases accepted, as in
        VariableDefinition)"""
        with self._lock:
            self._cache
            m = self.__by_uid.get(_normalize_uid(uid))
            if m is None:
                raise self._variable_not_found(f"No variable has the uid {uid!r}")
            return self._make_variable_info(m)

    def getf_variable(self, device: str, name: str) -> "tech.pyri.variable_storage.VariableValueAndInfo":  # noqa: F821 (a Robot Raconteur structure type)
        # The value and info are read under one lock, so info.updated_on is the value's
        with self._lock:
            m = self._meta(device, name)
            var = self._query_variable(device, name)
            res = self._variable_value_and_info()
            res.info = self._make_variable_info(m)
            res.value = self._value_of(var)
            res.doc = m.doc
            res.extended = {}
            return res

    # Adding variables

    def add_variable3(self, definition, overwrite: bool) -> None:
        self.add_variables([definition], overwrite)

    def add_variables(self, definitions, overwrite: bool) -> None:
        """Add variables in one transaction: all or none. With overwrite, an existing variable of the same device and
        name is replaced. The changes are added to the journal together, after the commit"""
        if definitions is None or len(definitions) == 0:
            return
        seen = set()
        seen_uids = set()
        uids = []
        for d in definitions:
            self._check_definition(d)
            key = (d.device, d.name)
            if key in seen:
                raise RR.InvalidArgumentException(f"Variable {d.device},{d.name} is defined twice")
            seen.add(key)
            uid = check_variable_uid(d.uid) if d.uid else None
            if uid is not None:
                if uid in seen_uids:
                    raise RR.InvalidArgumentException(f"The uid {uid} is given to more than one variable")
                seen_uids.add(uid)
            uids.append(uid)

        with self._lock:
            checked_tags = [self._check_tags(d.tags or []) for d in definitions]
            try:
                changes = []
                for d, tags, uid in zip(definitions, checked_tags, uids):
                    prev_var = self._find_variable(d.device, d.name)
                    if prev_var is not None and not overwrite:
                        raise RR.InvalidOperationException(f"Variable {d.name} already exists")
                    # A variable's uid never changes, and belongs to one variable
                    if uid is not None:
                        if prev_var is not None and prev_var.uid != uid:
                            raise RR.InvalidOperationException(
                                f"Variable {d.device},{d.name} has the uid {prev_var.uid}, not {uid}: a variable's "
                                "uid can't change"
                            )
                        if prev_var is None:
                            holder = (
                                self._session.query(models.Variable).filter(models.Variable.uid == uid).one_or_none()
                            )
                            if holder is not None:
                                raise RR.InvalidOperationException(
                                    f"The uid {uid} is already the uid of variable {holder.device},{holder.name}"
                                )
                    elif prev_var is not None:
                        uid = prev_var.uid
                    # Overwriting a variable is a change to it, so its updated_on still increases
                    ts_now = RR.VarValue(
                        self._now_after(prev_var.updated_on if prev_var is not None else None),
                        "com.robotraconteur.datetime.DateTimeUTC",
                    )
                    if prev_var is not None:
                        self._session.delete(prev_var)
                        self._session.flush()
                    # Overwriting keeps the variable's uid: it is still the same variable
                    var = self._new_variable(d, tags, ts_now, uid)
                    self._session.add(var)
                    self._session.flush()
                    if prev_var is not None:
                        changes.append(("value", var, ts_now.data))
                        changes.append(("info", var, ts_now.data))
                    else:
                        changes.append(("added", var, ts_now.data))
                self._session.commit()
                self._record_changes(changes)
            except:
                self._session.rollback()
                raise

    def _check_definition(self, d):
        if d is None:
            raise RR.InvalidArgumentException("The variable definition is missing")
        if not d.device:
            raise RR.InvalidArgumentException("The variable's device is empty")
        if not d.name:
            raise RR.InvalidArgumentException("The variable's name is empty")
        if not d.datatype:
            raise RR.InvalidArgumentException(f"Variable {d.name}: the datatype is empty")
        if d.value is None:
            raise RR.InvalidArgumentException(f"Variable {d.name}: the value is missing")
        if not 0 <= int(d.persistence) <= 3:
            raise RR.InvalidArgumentException(f"Variable {d.name}: invalid persistence {d.persistence}")
        if not 0 <= int(d.default_protection) <= 2:
            raise RR.InvalidArgumentException(f"Variable {d.name}: invalid default_protection {d.default_protection}")

    def _new_variable(self, d, tags, ts_now, uid=None) -> models.Variable:
        # CALL LOCKED!
        var = models.Variable()
        var.uid = uid if uid is not None else self._unused_uid()
        var.name = d.name
        var.device = d.device
        var.datatype = d.datatype
        value = _rr_varvalue_to_bytes(d.value, self._node)
        reset_value = d.reset_value if d.reset_value is not None else d.value
        reset_value = _rr_varvalue_to_bytes(reset_value, self._node)
        source = self._source_info_codec.value_columns(d.value, getattr(d, "source_info", None))
        writer = self._writer()
        if d.per_configuration:
            # The value is the current configuration's
            var.per_configuration = True
            row = models.VariableValue(
                configuration=self._current_configuration,
                value=value,
                reset_value=reset_value,
                updated_on=_datetime_ns(ts_now.data),
                updated_by_name=writer[0],
                updated_by_uuid=writer[1],
            )
            _SourceInfoCodec.set_columns(row, source)
            var.configuration_values.append(row)
        else:
            var.per_configuration = False
            var.value = value
            var.reset_value = reset_value
            _SourceInfoCodec.set_columns(var, source)
        self._apply_tags(var, [], tags, f"Variable {d.device},{d.name}")
        var.persistence = int(d.persistence)
        var.default_protection = int(d.default_protection)
        var.doc = d.doc or ""
        var.required_capabilities = ""
        var.created_on = _datetime_ns(ts_now.data)
        var.updated_on = _datetime_ns(ts_now.data)
        var.created_by_name, var.created_by_uuid = writer
        var.updated_by_name, var.updated_by_uuid = writer
        return var

    def _unused_uid(self):
        # CALL LOCKED! A new uid. 80 random bits make a collision very unlikely, but check the database anyway (the
        # column is unique, so a collision would otherwise fail the add)
        while True:
            uid = new_variable_uid()
            if self._session.query(models.Variable.id).filter(models.Variable.uid == uid).first() is None:
                return uid

    def _find_variable(self, device: str, name: str):
        # CALL LOCKED!
        return (
            self._session.query(models.Variable)
            .filter(models.Variable.device == device, models.Variable.name == name)
            .one_or_none()
        )

    def _query_variable(self, device: str, name: str) -> models.Variable:
        # CALL LOCKED!
        var = self._find_variable(device, name)
        if var is None:
            raise self._variable_not_found(f"Variable {device},{name} not found")
        return var

    # Values

    def getf_variable_value(self, device: str, name: str) -> Any:
        with self._lock:
            var = self._query_variable(device, name)
            return self._value_of(var)

    def setf_variable_value(self, device: str, name: str, value: Any) -> None:
        """Set the value. Its source (VariableInfo.source_info) is then its sensor data header's, or none"""
        with self._lock:
            var = self._query_variable(device, name)
            try:
                updated_on = self._set_value(var, value)
                self._session.commit()
                self._record_change("value", var, updated_on)
            except:
                self._session.rollback()
                raise

    def getf_variable_reset_value(self, device: str, name: str) -> Any:
        with self._lock:
            var = self._query_variable(device, name)
            return self._value_of(var, reset=True)

    def setf_variable_reset_value(self, device: str, name: str, value: Any) -> None:
        with self._lock:
            var = self._query_variable(device, name)
            try:
                updated_on = self._set_value(var, value, reset=True)
                self._session.commit()
                self._record_change("value", var, updated_on)
            except:
                self._session.rollback()
                raise

    def delete_variable(self, device: str, name: str) -> None:
        with self._lock:
            m = self._meta(device, name)
            var = self._query_variable(device, name)
            try:
                self._session.delete(var)
                self._session.commit()
                self._record_changes([("deleted", m, m.updated_on)])
            except:
                self._session.rollback()
                raise

    def rename_variable(self, device: str, name: str, new_name: str) -> None:
        """Rename a variable within its device, keeping everything else (it is the same variable): one renamed
        change"""
        if not new_name:
            raise RR.InvalidArgumentException("The variable's new name is empty")
        if new_name == name:
            with self._lock:
                self._query_variable(device, name)
            return
        with self._lock:
            var = self._query_variable(device, name)
            if self._find_variable(device, new_name) is not None:
                raise RR.InvalidOperationException(f"Variable {device},{new_name} already exists")
            try:
                var.name = new_name
                updated_on = self._touch(var)
                self._session.commit()
                self._record_changes([("renamed", var, updated_on, "", name)])
            except:
                self._session.rollback()
                raise

    def delete_device(self, device: str) -> None:
        with self._lock:
            try:
                count = 0
                for var in self._session.query(models.Variable).filter(models.Variable.device == device):
                    self._session.delete(var)
                    count += 1
                self._session.commit()
                if count > 0:
                    for k in [k for k in self._cache if k[0] == device]:
                        self._cache_remove(*k)
                    self._journal.add_many(
                        [
                            (
                                "reset",
                                device,
                                "",
                                "",
                                [],
                                None,
                                self._datetime_util.UtcNow(),
                                "",
                                None,
                                "",
                                self._writer_for_journal(),
                            )
                        ]
                    )
            except:
                self._session.rollback()
                raise

    # Tags

    def _check_tags(self, tags):
        # CALL LOCKED! Parse, check and normalize tags. Raises VariableTagNotDefined or InvalidArgumentException
        res = []
        for tag in tags:
            try:
                res.append(self._tags.check_tag(tag))
            except TagNotDefinedError as e:
                raise self._variable_tag_not_defined(str(e))
            except vt.TagError as e:
                raise RR.InvalidArgumentException(str(e))
        return res

    def _apply_tags(self, var: models.Variable, remove, add, what):
        # CALL LOCKED! Remove tags (by category and name, whatever the param), then add tags (vt.Tag, checked).
        # Enforces the "one" cardinality and the bundle attribute consistency. Returns True if var's tags changed
        changed = False
        remove_keys = {(t.category, t.name) for t in remove}
        for t in list(var.tags):
            if (t.category, t.name) in remove_keys:
                var.tags.remove(t)
                changed = True
        now = self._now_ns()
        for t in add:
            existing = next((x for x in var.tags if x.category == t.category and x.name == t.name), None)
            if existing is not None:
                if existing.param != t.param:
                    existing.param = t.param
                    changed = True
                continue
            cat = self._tags.category(t.category)
            if cat.cardinality == "one":
                other = next((x for x in var.tags if x.category == t.category), None)
                if other is not None:
                    raise RR.InvalidOperationException(
                        f"{what} already has the tag {vt.format_tag(other.category, other.name, other.param)}: a "
                        f"variable can have one {t.category} tag. Remove it first"
                    )
            var.tags.append(
                models.VariableTag(
                    category=t.category, name=t.name, param=t.param, created_on=now, source=self._tag_source()
                )
            )
            changed = True
        # Every bundle attribute tag (image_sequence:seq1) needs the bundle tag (bundle:seq1)
        bundles = {x.name for x in var.tags if x.category == "bundle"}
        for x in var.tags:
            cat = self._tags.category(x.category)
            if cat is not None and cat.bundle_attribute and x.name not in bundles:
                raise RR.InvalidOperationException(
                    f"{what}: the tag {x.category}:{x.name} says that bundle {x.name!r} is a {x.category}, but the "
                    f"variable is not in the bundle. Add bundle:{x.name} (or remove {x.category}:{x.name}) in the "
                    "same call"
                )
        return changed

    def _update_tags(self, device, name, remove_tags, add_tags):
        with self._lock:
            var = self._query_variable(device, name)
            add = self._check_tags(add_tags or [])
            remove = []
            for tag in remove_tags or []:
                try:
                    remove.append(vt.parse_tag(tag))
                except vt.TagError as e:
                    raise RR.InvalidArgumentException(str(e))
            try:
                changed = self._apply_tags(var, remove, add, f"Variable {device},{name}")
                if changed:
                    updated_on = self._touch(var)
                    self._session.commit()
                    self._record_change("info", var, updated_on)
                else:
                    self._session.rollback()
            except:
                self._session.rollback()
                raise

    def getf_variable_tags(self, device: str, name: str):
        with self._lock:
            return self._meta(device, name).tag_strings()

    def add_variable_tags(self, device: str, name: str, tags: List[str]):
        self._update_tags(device, name, [], tags)

    def remove_variable_tags(self, device: str, name: str, tags: List[str]):
        self._update_tags(device, name, tags, [])

    def update_variable_tags(self, device: str, name: str, remove_tags: List[str], add_tags: List[str]):
        self._update_tags(device, name, remove_tags, add_tags)

    def clear_variable_tags(self, device: str, name: str):
        with self._lock:
            var = self._query_variable(device, name)
            if len(var.tags) == 0:
                return
            try:
                var.tags.clear()
                updated_on = self._touch(var)
                self._session.commit()
                self._record_change("info", var, updated_on)
            except:
                self._session.rollback()
                raise

    # Bundles

    def _bundle_key(self, m: _VarMeta, bundle: str):
        # The param of m's bundle tag, or None if m is not in the bundle (False)
        for t in m.tags:
            if t.category == "bundle" and t.name == bundle:
                return t.param
        return False

    def _bundle_members(self, device: str, bundle: str):
        # CALL LOCKED! (key, _VarMeta) of the members, sorted by key, then by device and name
        res = []
        for (dev, _), m in self._cache.items():
            if device and dev != device:
                continue
            key = self._bundle_key(m, bundle)
            if key is not False:
                res.append((key, m))
        res.sort(key=lambda x: (vt.param_sort_key(vt.param_value("numbers", x[0])), x[1].device, x[1].name))
        return res

    def getf_bundle_names(self, device: str):
        with self._lock:
            names = set()
            for (dev, _), m in self._cache.items():
                if device and dev != device:
                    continue
                names.update(t.name for t in m.tags if t.category == "bundle")
            return sorted(names)

    def getf_bundle_variables(self, device: str, bundle: str):
        with self._lock:
            res = []
            for key, m in self._bundle_members(device, bundle):
                r = self._bundle_member()
                r.device = m.device
                r.name = m.name
                r.key = key if key is not None else ""
                r.extended = {}
                res.append(r)
            return res

    def add_to_bundle(self, device: str, bundle: str, name: str, key: str):
        tag = vt.format_tag("bundle", bundle, key if key else None)
        self._update_tags(device, name, [], [tag])

    def remove_from_bundle(self, device: str, bundle: str, name: str):
        with self._lock:
            m = self._meta(device, name)
            # The bundle attribute tags that name the bundle go too, or the variable would be inconsistent
            remove = [
                vt.format_tag(t.category, t.name)
                for t in m.tags
                if t.name == bundle and (t.category == "bundle" or self._is_bundle_attribute(t.category))
            ]
        if remove:
            self._update_tags(device, name, remove, [])

    def _is_bundle_attribute(self, category):
        c = self._tags.category(category)
        return c is not None and c.bundle_attribute

    def _bundle_is_quiet(self, bundle: str):
        # CALL LOCKED! A bundle is quiet (gets no row of its own) if every member says so with display:quiet_bundle
        members = self._bundle_members("", bundle)
        if not members:
            return True
        for _, m in members:
            q = next((t for t in m.tags if t.category == "display" and t.name == "quiet_bundle"), None)
            if q is None or (q.param is not None and q.param != bundle):
                return False
        return True

    def delete_bundle(self, device: str, bundle: str, delete_variables: bool):
        with self._lock:
            members = [m for _, m in self._bundle_members(device, bundle)]
            if not members:
                return
            to_delete = set()
            if delete_variables:
                for m in members:
                    others = [t.name for t in m.tags if t.category == "bundle" and t.name != bundle]
                    if all(self._bundle_is_quiet(b) for b in others):
                        to_delete.add((m.device, m.name))
            try:
                changes = []
                for m in members:
                    var = self._query_variable(m.device, m.name)
                    if (m.device, m.name) in to_delete:
                        self._session.delete(var)
                        changes.append(("deleted", m, m.updated_on))
                        continue
                    for t in list(var.tags):
                        if t.name == bundle and (t.category == "bundle" or self._is_bundle_attribute(t.category)):
                            var.tags.remove(t)
                    changes.append(("info", var, self._touch(var)))
                self._session.commit()
                self._record_changes(changes)
            except:
                self._session.rollback()
                raise

    # Configurations

    def _find_configuration(self, name: str):
        # CALL LOCKED!
        return self._session.query(models.Configuration).filter(models.Configuration.name == name).one_or_none()

    def _query_configuration(self, name: str):
        # CALL LOCKED!
        c = self._find_configuration(name)
        if c is None:
            raise RR.InvalidArgumentException(f"Configuration {name!r} not found")
        return c

    def _per_configuration_variable(self, device: str, name: str):
        # CALL LOCKED!
        var = self._query_variable(device, name)
        if not var.per_configuration:
            raise RR.InvalidOperationException(f"Variable {device},{name} is not per-configuration")
        return var

    def getf_configurations(self):
        with self._lock:
            res = []
            for c in self._session.query(models.Configuration).order_by(models.Configuration.name):
                r = self._configuration()
                r.name = c.name
                r.doc = c.doc or ""
                r.created_on = self._ns_datetime(c.created_on)
                r.is_current = bool(c.is_current)
                r.extended = {}
                res.append(r)
            return res

    def add_configuration(self, name: str, doc: str):
        if not vt.is_identifier(name):
            raise RR.InvalidArgumentException(
                f"Invalid configuration name {name!r}: use a letter, then letters, digits and _"
            )
        with self._lock:
            if self._find_configuration(name) is not None:
                raise RR.InvalidOperationException(f"Configuration {name!r} already exists")
            try:
                c = models.Configuration(name=name, doc=doc or "", created_on=self._now_ns(), is_current=False)
                self._session.add(c)
                self._session.commit()
                self._record_changes([("configuration", None, None, self._current_configuration)])
            except:
                self._session.rollback()
                raise

    def delete_configuration(self, name: str):
        with self._lock:
            c = self._query_configuration(name)
            if c.is_current:
                raise RR.InvalidOperationException(
                    f"Configuration {name!r} is the current one: change the configuration first"
                )
            try:
                rows = self._session.query(models.VariableValue).filter(models.VariableValue.configuration == name)
                changes = [("configuration", None, None, self._current_configuration)]
                for row in rows:
                    var = row.variable
                    var.configuration_values.remove(row)
                    changes.append(("value", var, self._touch(var), name))
                self._session.flush()
                self._session.delete(c)
                self._session.commit()
                self._record_changes(changes)
            except:
                self._session.rollback()
                raise

    def getf_current_configuration(self) -> str:
        with self._lock:
            return self._current_configuration

    def setf_current_configuration(self, name: str):
        """Change the current configuration: a configuration change, then a value change for each per-configuration
        variable. Refused while a program runs"""
        with self._lock:
            c = self._query_configuration(name)
            if name == self._current_configuration:
                return
            if any(_PROGRAM_RUNNING_TAG in [vt.Tag(t.category, t.name) for t in m.tags] for m in self._cache.values()):
                raise RR.InvalidOperationException("A program is running: stop it before changing the configuration")
            try:
                for other in self._session.query(models.Configuration):
                    other.is_current = other is c
                per_configuration = (
                    self._session.query(models.Variable).filter(models.Variable.per_configuration == True).all()  # noqa: E712
                )
                touched = [(var, self._touch(var)) for var in per_configuration]
                self._session.commit()
            except:
                self._session.rollback()
                raise
            self._current_configuration = name
            changes = [("configuration", None, None, name)]
            changes += [("value", var, updated_on, name) for var, updated_on in touched]
            self._record_changes(changes)

    def setf_variable_per_configuration(self, device: str, name: str, per_configuration: bool):
        with self._lock:
            var = self._query_variable(device, name)
            if bool(var.per_configuration) == bool(per_configuration):
                return
            try:
                self._check_capabilities(var)
                current = self._current_configuration
                if per_configuration:
                    row = models.VariableValue(
                        configuration=current,
                        value=var.value,
                        reset_value=var.reset_value,
                        updated_on=var.updated_on,
                        updated_by_name=var.updated_by_name,
                        updated_by_uuid=var.updated_by_uuid,
                    )
                    _SourceInfoCodec.set_columns(row, _SourceInfoCodec.columns_of(var))
                    var.configuration_values.append(row)
                    var.value = None
                    var.reset_value = None
                    _SourceInfoCodec.set_columns(var, _SourceInfoCodec.columns_of(None))
                    var.per_configuration = True
                else:
                    row = self._value_row(var, current)
                    if row is None:
                        raise self._value_not_found(var, current)
                    var.value = row.value
                    var.reset_value = row.reset_value
                    _SourceInfoCodec.set_columns(var, _SourceInfoCodec.columns_of(row))
                    var.configuration_values.clear()
                    var.per_configuration = False
                updated_on = self._touch(var)
                self._session.commit()
                self._record_changes([("info", var, updated_on), ("value", var, updated_on)])
            except:
                self._session.rollback()
                raise

    def getf_variable_configurations(self, device: str, name: str) -> List[str]:
        """The configurations a per-configuration variable has a value for ([] for a plain variable)"""
        with self._lock:
            var = self._query_variable(device, name)
            return sorted(r.configuration for r in var.configuration_values)

    def getf_variable_value_for_configuration(self, device: str, name: str, configuration: str):
        """A per-configuration variable's value in configuration. A plain variable has the same value in every
        configuration"""
        with self._lock:
            self._query_configuration(configuration)
            var = self._query_variable(device, name)
            self._check_capabilities(var)
            if not var.per_configuration:
                return _rr_varvalue_from_bytes(var.value, self._node)
            row = self._value_row(var, configuration)
            if row is None:
                raise self._value_not_found(var, configuration)
            return _rr_varvalue_from_bytes(row.value, self._node)

    def setf_variable_value_for_configuration(self, device: str, name: str, configuration: str, value):
        with self._lock:
            self._query_configuration(configuration)
            var = self._per_configuration_variable(device, name)
            try:
                updated_on = self._set_value(var, value, configuration)
                self._session.commit()
                self._record_changes([("value", var, updated_on, configuration)])
            except:
                self._session.rollback()
                raise

    def delete_variable_value_for_configuration(self, device: str, name: str, configuration: str):
        with self._lock:
            var = self._per_configuration_variable(device, name)
            row = self._value_row(var, configuration)
            if row is None:
                return
            try:
                var.configuration_values.remove(row)
                updated_on = self._touch(var)
                self._session.commit()
                self._record_changes([("value", var, updated_on, configuration)])
            except:
                self._session.rollback()
                raise

    # Tag categories and definitions

    def getf_tag_categories(self):
        with self._lock:
            res = []
            for c in self._tags.categories():
                r = self._tag_category()
                r.category = c.category
                r.doc = c.doc
                r.color = c.color
                r.cardinality = c.cardinality
                r.open_names = c.open_names
                r.bundle_attribute = c.bundle_attribute
                r.param_type = c.param_type
                r.source = c.source
                r.created_on = self._ns_datetime(c.created_on)
                r.extended = {}
                res.append(r)
            return res

    def getf_tag_definitions(self, category: str):
        with self._lock:
            res = []
            for d in self._tags.definitions(category):
                r = self._tag_definition()
                r.category = d.category
                r.name = d.name
                r.doc = d.doc
                r.color = d.color
                r.param_type = d.param_type
                r.source = d.source
                r.created_on = self._ns_datetime(d.created_on)
                r.extended = {}
                res.append(r)
            return res

    def _tag_registry_op(self, op):
        # CALL LOCKED! Run a change to the tag registry in a transaction, then reload it
        try:
            op()
            self._session.commit()
        except TagNotDefinedError as e:
            self._session.rollback()
            raise self._variable_tag_not_defined(str(e))
        except vt.TagError as e:
            self._session.rollback()
            raise RR.InvalidArgumentException(str(e))
        except:
            self._session.rollback()
            raise
        self._tags.load(self._session)

    def add_tag_category(self, category):
        with self._lock:
            self._tag_registry_op(
                lambda: self._tags.add_category(
                    self._session,
                    category.category,
                    category.doc,
                    category.color,
                    category.cardinality or "many",
                    category.open_names,
                    category.bundle_attribute,
                    category.param_type or "none",
                    self._now_ns(),
                )
            )

    def add_tag_definition(self, definition):
        with self._lock:
            self._tag_registry_op(
                lambda: self._tags.add_definition(
                    self._session,
                    definition.category,
                    definition.name,
                    definition.doc,
                    definition.color,
                    definition.param_type or "none",
                    self._now_ns(),
                )
            )

    def update_tag_category(self, category: str, doc: str, color: str):
        with self._lock:
            self._tag_registry_op(lambda: self._tags.update_category(self._session, category, doc, color))

    def update_tag_definition(self, category: str, name: str, doc: str, color: str):
        with self._lock:
            self._tag_registry_op(lambda: self._tags.update_definition(self._session, category, name, doc, color))

    def delete_tag_category(self, category: str):
        with self._lock:
            in_use = any(t.category == category for m in self._cache.values() for t in m.tags)
            self._tag_registry_op(lambda: self._tags.delete_category(self._session, category, in_use))

    def delete_tag_definition(self, category: str, name: str):
        with self._lock:
            in_use = any(t.category == category and t.name == name for m in self._cache.values() for t in m.tags)
            self._tag_registry_op(lambda: self._tags.delete_definition(self._session, category, name, in_use))

    # Queries

    def _query(self, filter_json: str) -> List[_VarMeta]:
        # CALL LOCKED! The variables that match a filter, sorted by device and name
        metas = [self._cache[k] for k in sorted(self._cache)]
        try:
            matched = self._filters.query(filter_json, [m.query_json for m in metas])
        except VariableFilterError as e:
            raise RR.InvalidArgumentException(str(e))
        return [m for m, ok in zip(metas, matched) if ok]

    def query_variables(self, filter: str):
        with self._lock:
            res = []
            for m in self._query(filter):
                n = self._variable_name()
                n.device = m.device
                n.name = m.name
                res.append(n)
            return res

    def query_variables_info(self, filter: str):
        with self._lock:
            return [self._make_variable_info(m) for m in self._query(filter)]

    def query_variables_count(self, filter: str):
        with self._lock:
            return len(self._query(filter))

    def query_tag_values(self, filter: str, category: str):
        with self._lock:
            res = {}
            for m in self._query(filter):
                for t in m.tags:
                    if t.category == category:
                        res[t.name] = res.get(t.name, 0) + 1
            return res

    def filter_variables(self, device: str, name_regex: str, tags: List[str]) -> List[str]:
        if not device:
            raise RR.InvalidArgumentException("device is empty")
        try:
            name_re = re.compile(name_regex) if name_regex else None
        except re.error as e:
            raise RR.InvalidArgumentException(f"Invalid name_regex {name_regex!r}: {e}")
        wanted = []
        for tag in tags or []:
            try:
                t = vt.parse_tag(tag)
            except vt.TagError as e:
                raise RR.InvalidArgumentException(str(e))
            wanted.append(t)
        with self._lock:
            res = []
            for (dev, name), m in sorted(self._cache.items()):
                if dev != device:
                    continue
                if name_re is not None and name_re.search(name) is None:
                    continue
                if wanted and not any(self._tag_matches(m, w) for w in wanted):
                    continue
                res.append(name)
            return res

    def _tag_matches(self, m: _VarMeta, wanted: vt.Tag):
        for t in m.tags:
            if t.category != wanted.category or t.name != wanted.name:
                continue
            if wanted.param is None:
                return True
            try:
                p = vt.normalize_param(self._tags.param_type(t.category, t.name), wanted.param)
            except vt.TagError:
                return False
            if p == t.param:
                return True
        return False

    # Docs

    def getf_variable_doc(self, device, name):
        with self._lock:
            return self._meta(device, name).doc

    def setf_variable_doc(self, device, name, doc):
        with self._lock:
            var = self._query_variable(device, name)
            try:
                var.doc = doc
                updated_on = self._touch(var)
                self._session.commit()
                self._record_change("info", var, updated_on)
            except:
                self._session.rollback()
                raise

    # Change notifications

    # Importing and exporting files (see .exchange)

    def getf_variable_formats(self, datatypes: List[str]):
        return self._exchange.getf_variable_formats(datatypes)

    def export_variables(self, device: str, names: List[str], format: str, options):
        return self._exchange.export_variables(device, names, format, options)

    def import_variables(
        self, device: str, name: str, datatype: str, select: List[str], overwrite: bool, dry_run: bool, options
    ):
        return self._exchange.import_variables(device, name, datatype, select, overwrite, dry_run, options)

    # Database trees: the database as files for git (see .database_tree)

    def getf_database_value_formats(self):
        return self._database_tree.getf_database_value_formats()

    def export_database_tree(self, options):
        return self._database_tree.export_database_tree(options)

    def import_database_tree(self, select: List[str], overwrite: bool, prune: bool, dry_run: bool, options):
        return self._database_tree.import_database_tree(select, overwrite, prune, dry_run, options)

    def getf_git_status(self):
        return self._database_git.getf_git_status()

    def getf_git_settings(self):
        return self._database_git.getf_git_settings()

    def setf_git_settings(self, settings):
        self._database_git.setf_git_settings(settings)

    def setf_git_token(self, token: str):
        self._database_git.setf_git_token(token)

    def clear_git_token(self):
        self._database_git.clear_git_token()

    def git_snapshot(self, message: str, push: bool, options):
        return self._database_git.git_snapshot(message, push, options)

    def getf_git_history(self, count: int):
        return self._database_git.getf_git_history(count)

    def git_import_commit(self, commit: str, select: List[str], overwrite: bool, prune: bool, dry_run: bool, options):
        return self._database_git.git_import_commit(commit, select, overwrite, prune, dry_run, options)

    def getf_variable_changes(self, filter: str):
        try:
            filter_id = self._filters.compile(filter)
        except VariableFilterError as e:
            raise RR.InvalidArgumentException(str(e))
        return VariableChangesGenerator(
            self._node,
            self._journal,
            self._filters,
            filter_id,
            self._variable_change_list,
            self._variable_change,
            self._variable_change_type,
        )

    def close(self):
        self._journal.close()
        self._filters.close()
        with self._lock:
            if self._session is not None:
                self._session.close()
                self._session = None
            # Close the pooled database connections too, so the database file is not left open (on Windows, an
            # open file cannot be deleted)
            self._engine.dispose()
