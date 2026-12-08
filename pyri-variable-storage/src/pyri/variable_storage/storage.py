from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session, Query
from sqlalchemy.orm import exc as orm_exc
from sqlalchemy import exc
from . import models
from typing import List, Any
import RobotRaconteur as RR
from RobotRaconteurCompanion.Util import DateTimeUtil as rr_datetime_util
import datetime
import importlib.metadata
import threading
import uuid

import sqlalchemy

from .changes import VariableChangeJournal, VariableChangeFilters, VariableChangesGenerator, VariableFilterError
from RobotRaconteur.RobotRaconteurPython import MessageElementToBytes, MessageElementFromBytes
from RobotRaconteur.RobotRaconteurPythonUtil import PackMessageElement, UnpackMessageElement


def _rr_varvalue_to_bytes(val, node):
    m = PackMessageElement(val, "varvalue", node=node)
    return MessageElementToBytes(m)


def _rr_varvalue_from_bytes(b, node):
    m = MessageElementFromBytes(b)
    return UnpackMessageElement(m, "varvalue", node=node)


def _pack_extended(extended, node):
    """Pack an `extended` map (varvalue{string}) for an extended column: None when it is empty"""
    if not extended:
        return None
    m = PackMessageElement(dict(extended), "varvalue{string}", node=node)
    return MessageElementToBytes(m)


def _unpack_extended(b, node):
    if b is None:
        return {}
    m = MessageElementFromBytes(b)
    res = UnpackMessageElement(m, "varvalue{string}", node=node)
    return dict(res) if res is not None else {}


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
# required_capabilities name one. Nothing uses capabilities yet: every value is a plain packed varvalue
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

        self._engine = create_engine(connect_string)
        self._database_info = check_database(self._engine)
        self._Session = sessionmaker(bind=self._engine)
        self._session: Session = self._Session()
        models.Base.metadata.create_all(self._engine)
        # The version of each capability used in the database
        self._capabilities = {c.name: c.version for c in self._session.query(models.DatabaseCapability)}

        self._journal = VariableChangeJournal()
        self._filters = VariableChangeFilters()

    @property
    def database_info(self):
        """The database's pyri_database_info rows (magic, format_version, angular_units, linear_units, ...)"""
        return dict(self._database_info)

    def RRServiceObjectInit(self, ctx, service_path):
        self._datetime_util = rr_datetime_util.DateTimeUtil(self._node)
        self._variable_not_found = self._node.GetExceptionType("tech.pyri.variable_storage.VariableNotFound")
        self._variable_capability_not_supported = self._node.GetExceptionType(
            "tech.pyri.variable_storage.VariableCapabilityNotSupported"
        )
        self._variable_info = self._node.GetStructureType("tech.pyri.variable_storage.VariableInfo")
        self._variable_value_and_info = self._node.GetStructureType("tech.pyri.variable_storage.VariableValueAndInfo")
        self._variable_change = self._node.GetStructureType("tech.pyri.variable_storage.VariableChange")
        self._variable_change_list = self._node.GetStructureType("tech.pyri.variable_storage.VariableChangeList")
        self._variable_change_type = self._node.GetConstants("tech.pyri.variable_storage")["VariableChangeType"]

    def _now_after(self, prev_updated_on):
        # CALL LOCKED! The time now, but later than prev_updated_on (stored bytes, or None), so that a variable's
        # updated_on increases with every change even within one tick of the clock
        now = self._datetime_util.UtcNow()
        if prev_updated_on is None:
            return now
        prev = _rr_varvalue_from_bytes(prev_updated_on, self._node).data
        prev_s, prev_ns = int(prev[0]["seconds"]), int(prev[0]["nanoseconds"])
        if (int(now[0]["seconds"]), int(now[0]["nanoseconds"])) <= (prev_s, prev_ns):
            now = prev.copy()
            ns = prev_ns + 1
            now[0]["seconds"] = prev_s + ns // 1000000000
            now[0]["nanoseconds"] = ns % 1000000000
        return now

    def _touch(self, var: models.Variable):
        # CALL LOCKED! Set updated_on for a change to var, and return it
        now = self._now_after(var.updated_on)
        var.updated_on = _rr_varvalue_to_bytes(RR.VarValue(now, "com.robotraconteur.datetime.DateTimeUTC"), self._node)
        return now

    def _record_change(self, change_type: str, var: models.Variable, updated_on):
        # CALL LOCKED, after the commit!
        self._record_changes([(change_type, var, updated_on)])

    def _record_changes(self, changes):
        # CALL LOCKED, after the commit! changes: (change_type, var, updated_on), added to the journal together
        now = self._datetime_util.UtcNow()
        self._journal.add_many(
            [
                (change_type, var.device, var.name, var.datatype, [t.tag for t in var.tags], updated_on, now)
                for change_type, var, updated_on in changes
            ]
        )

    # TODO: Don't read all columns when not needed
    def getf_device_names(self) -> List[str]:
        with self._lock:
            query = self._session.query(models.Variable.device.label("device_name")).distinct()
            device_names = [row.device_name for row in query.all()]
            return device_names

    def getf_variable_names(self, device: str) -> List[str]:
        with self._lock:
            query = (
                self._session.query(models.Variable.name.label("variable_name"))
                .distinct()
                .filter(models.Variable.device == device)
            )
            variable_names = [row.variable_name for row in query.all()]
            return variable_names

    def _make_variable_info(self, var: models.Variable):
        # CALL LOCKED!
        res = self._variable_info()
        res.name = var.name
        res.device = var.device
        res.datatype = var.datatype
        res.persistence = var.persistence
        res.default_protection = var.default_protection
        res.created_on = _rr_varvalue_from_bytes(var.created_on, self._node).data
        res.updated_on = _rr_varvalue_from_bytes(var.updated_on, self._node).data
        res.tags = [t.tag for t in var.tags]
        res.attributes = {a.name: a.value for a in var.attributes}
        res.extended = _unpack_extended(var.extended, self._node)
        return res

    def _check_capabilities(self, var: models.Variable):
        # CALL LOCKED! Refuse to read a value that needs a capability this version doesn't support
        if not var.required_capabilities:
            return
        for cap in var.required_capabilities.split(","):
            cap = cap.strip()
            if not cap:
                continue
            supported = SUPPORTED_CAPABILITIES.get(cap)
            if supported is None or self._capabilities.get(cap, 1) > supported:
                raise self._variable_capability_not_supported(
                    f"Variable {var.device},{var.name} needs the capability {cap!r}, which this version of PyRI "
                    "doesn't support"
                )

    def _value_of(self, var: models.Variable):
        # CALL LOCKED!
        self._check_capabilities(var)
        return _rr_varvalue_from_bytes(var.value, self._node)

    def getf_variable_info(self, device: str, name: str) -> "tech.pyri.variable_storage.VariableInfo":  # noqa: F821 (a Robot Raconteur structure type)
        with self._lock:
            var = self._query_variable(device, name)
            return self._make_variable_info(var)

    def getf_variable(self, device: str, name: str) -> "tech.pyri.variable_storage.VariableValueAndInfo":  # noqa: F821 (a Robot Raconteur structure type)
        # The value and info are read under one lock, so info.updated_on is the value's
        with self._lock:
            var = self._query_variable(device, name)
            res = self._variable_value_and_info()
            res.info = self._make_variable_info(var)
            res.value = self._value_of(var)
            res.doc = var.doc if var.doc is not None else ""
            res.extended = {}
            return res

    def add_variable3(self, definition, overwrite: bool) -> None:
        self.add_variables([definition], overwrite)

    def add_variables(self, definitions, overwrite: bool) -> None:
        """Add variables in one transaction: all or none. With overwrite, an existing variable of the same device and
        name is replaced. The changes are added to the journal together, after the commit"""
        if definitions is None or len(definitions) == 0:
            return
        seen = set()
        for d in definitions:
            self._check_definition(d)
            key = (d.device, d.name)
            if key in seen:
                raise RR.InvalidArgumentException(f"Variable {d.device},{d.name} is defined twice")
            seen.add(key)

        with self._lock:
            try:
                changes = []
                for d in definitions:
                    prev_var = self._find_variable(d.device, d.name)
                    if prev_var is not None and not overwrite:
                        raise RR.InvalidOperationException(f"Variable {d.name} already exists")
                    # Overwriting a variable is a change to it, so its updated_on still increases
                    ts_now = RR.VarValue(
                        self._now_after(prev_var.updated_on if prev_var is not None else None),
                        "com.robotraconteur.datetime.DateTimeUTC",
                    )
                    if prev_var is not None:
                        self._session.delete(prev_var)
                        self._session.flush()
                    var = self._new_variable(d, ts_now)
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
        if d.per_configuration:
            raise RR.NotImplementedException("Per-configuration variables are not implemented yet")

    def _new_variable(self, d, ts_now) -> models.Variable:
        # CALL LOCKED!
        var = models.Variable()
        var.name = d.name
        var.device = d.device
        var.datatype = d.datatype
        var.value = _rr_varvalue_to_bytes(d.value, self._node)
        for tag in d.tags or []:
            if any(t.tag == tag for t in var.tags):
                continue
            model_tag = models.VariableTag()
            model_tag.tag = tag
            var.tags.append(model_tag)
        var.persistence = int(d.persistence)
        reset_value = d.reset_value if d.reset_value is not None else d.value
        var.reset_value = _rr_varvalue_to_bytes(reset_value, self._node)
        var.default_protection = int(d.default_protection)
        var.doc = d.doc or ""
        var.required_capabilities = ""
        var.extended = _pack_extended(d.extended, self._node)
        var.created_on = _rr_varvalue_to_bytes(ts_now, self._node)
        var.updated_on = _rr_varvalue_to_bytes(ts_now, self._node)
        return var

    def _find_variable(self, device: str, name: str):
        # CALL LOCKED!
        return (
            self._session.query(models.Variable)
            .filter(models.Variable.device == device, models.Variable.name == name)
            .one_or_none()
        )

    def _query_variable(self, device: str, name: str) -> models.Variable:
        # CALL LOCKED!
        try:
            return (
                self._session.query(models.Variable)
                .filter(models.Variable.device == device, models.Variable.name == name)
                .one()
            )
        except orm_exc.NoResultFound:
            raise self._variable_not_found(f"Variable {device},{name} not found")

    def getf_variable_value(self, device: str, name: str) -> Any:

        with self._lock:
            var = self._query_variable(device, name)
            return self._value_of(var)

    def setf_variable_value(self, device: str, name: str, value: Any) -> None:
        with self._lock:
            var = self._query_variable(device, name)
            try:
                self._check_capabilities(var)
                var.value = _rr_varvalue_to_bytes(value, self._node)
                updated_on = self._touch(var)
                self._session.commit()
                self._record_change("value", var, updated_on)
            except:
                self._session.rollback()
                raise

    def getf_variable_reset_value(self, device: str, name: str) -> Any:

        with self._lock:
            var = self._query_variable(device, name)
            self._check_capabilities(var)
            return _rr_varvalue_from_bytes(var.reset_value, self._node)

    def setf_variable_reset_value(self, device: str, name: str, value: Any) -> None:
        with self._lock:
            var = self._query_variable(device, name)
            try:
                self._check_capabilities(var)
                var.reset_value = _rr_varvalue_to_bytes(value, self._node)
                updated_on = self._touch(var)
                self._session.commit()
                self._record_change("value", var, updated_on)
            except:
                self._session.rollback()
                raise

    def delete_variable(self, device: str, name: str) -> None:
        with self._lock:
            var = self._query_variable(device, name)
            try:
                updated_on = _rr_varvalue_from_bytes(var.updated_on, self._node).data
                tags = [t.tag for t in var.tags]
                datatype = var.datatype
                self._session.delete(var)
                self._session.commit()
                self._journal.add("deleted", device, name, datatype, tags, updated_on, self._datetime_util.UtcNow())
            except:
                self._session.rollback()
                raise

    def delete_device(self, device: str) -> None:
        with self._lock:
            try:
                count = self._session.query(models.Variable).filter(models.Variable.device == device).delete()
                self._session.commit()
                if count > 0:
                    self._journal.add("reset", device, "", "", [], None, self._datetime_util.UtcNow())
            except:
                self._session.rollback()
                raise

    def filter_variables(self, device: str, name_regex: str, tags: List[str]) -> List[str]:
        with self._lock:
            query: Query = (
                self._session.query(models.Variable.name.label("name"))
                .distinct()
                .outerjoin(models.VariableTag)
                .filter(models.Variable.device == device)
            )
            assert device is not None and len(device) > 0

            if name_regex is not None and len(name_regex) > 0:
                query = query.filter(models.Variable.name.regexp_match(name_regex))

            if tags is not None and len(tags) > 0:
                query = query.filter(models.VariableTag.tag.in_(tags))

            query_res = query.all()

            res = []
            for r in query_res:
                res.append(r.name)

            return res

    def getf_variable_tags(self, device: str, name: str):
        with self._lock:
            query = (
                self._session.query(models.VariableTag.tag.label("tag"))
                .distinct()
                .outerjoin(models.Variable)
                .filter(models.Variable.device == device, models.Variable.name == name)
            )
            all_tags = query.all()
            res = []
            for tag in all_tags:
                res.append(tag.tag)
            return res

    def add_variable_tags(self, device: str, name: str, tags: List[str]):

        assert len(tags) > 0
        with self._lock:
            # TODO: make this more efficient?
            var = self._query_variable(device, name)

            try:
                changed = False
                for tag in tags:
                    tag_found = False
                    for var_tag in var.tags:
                        if var_tag.tag == tag:
                            tag_found = True
                            break

                    if not tag_found:
                        new_var_tag = models.VariableTag()
                        new_var_tag.tag = tag
                        var.tags.append(new_var_tag)
                        changed = True
                if changed:
                    updated_on = self._touch(var)
                self._session.commit()
                if changed:
                    self._record_change("info", var, updated_on)
            except:
                self._session.rollback()
                raise

    def list_all_tags(self):
        with self._lock:
            query = self._session.query(models.VariableTag.tag.label("tag")).distinct()
            all_tags = query.all()
            res = []
            for tag in all_tags:
                res.append(tag.tag)
            return res

    def remove_variable_tags(self, device: str, name: str, tags: List[str]):

        assert len(tags) > 0
        with self._lock:
            try:
                var = (
                    self._session.query(models.Variable)
                    .filter(models.Variable.device == device, models.Variable.name == name)
                    .one_or_none()
                )
                var_id = var.id if var is not None else None

                query: Query = (
                    self._session.query(models.VariableTag)
                    .filter(models.VariableTag.tag.in_(tags))
                    .filter(models.VariableTag.variable_id == var_id)
                )
                count = query.delete()
                if count > 0:
                    updated_on = self._touch(var)
                self._session.commit()
                if count > 0:
                    self._record_change("info", var, updated_on)
            except:
                self._session.rollback()
                raise

    def clear_variable_tags(self, device: str, name: str):

        with self._lock:
            try:
                var = (
                    self._session.query(models.Variable)
                    .filter(models.Variable.device == device, models.Variable.name == name)
                    .one_or_none()
                )
                var_id = var.id if var is not None else None

                query: Query = self._session.query(models.VariableTag).filter(models.VariableTag.variable_id == var_id)
                count = query.delete()
                if count > 0:
                    updated_on = self._touch(var)
                self._session.commit()
                if count > 0:
                    self._record_change("info", var, updated_on)
            except:
                self._session.rollback()
                raise

    def getf_variable_attributes(self, device: str, name: str):
        with self._lock:
            var = self._query_variable(device, name)
            res = dict()
            for attribute in var.attributes:
                res[attribute.name] = attribute.value
            return res

    def add_variable_attribute(self, device: str, name: str, attribute_name: str, attribute_value: str):

        assert len(attribute_name) > 0
        with self._lock:
            # TODO: make this more efficient?
            var = self._query_variable(device, name)

            try:
                model_attr = models.VariableAttribute()
                model_attr.name = attribute_name
                model_attr.value = attribute_value
                var.attributes.append(model_attr)
                updated_on = self._touch(var)
                self._session.commit()
                self._record_change("info", var, updated_on)
            except:
                self._session.rollback()
                raise

    def remove_variable_attribute(self, device: str, name: str, attribute_name: str):

        assert len(attribute_name) > 0
        with self._lock:
            try:
                var = (
                    self._session.query(models.Variable)
                    .filter(models.Variable.device == device, models.Variable.name == name)
                    .one_or_none()
                )
                var_id = var.id if var is not None else None

                query: Query = (
                    self._session.query(models.VariableAttribute)
                    .filter(models.VariableAttribute.name == attribute_name)
                    .filter(models.VariableAttribute.variable_id == var_id)
                )
                count = query.delete()
                if count > 0:
                    updated_on = self._touch(var)
                self._session.commit()
                if count > 0:
                    self._record_change("info", var, updated_on)
            except:
                self._session.rollback()
                raise

    def clear_variable_attributes(self, device: str, name: str):

        with self._lock:
            try:
                var = (
                    self._session.query(models.Variable)
                    .filter(models.Variable.device == device, models.Variable.name == name)
                    .one_or_none()
                )
                var_id = var.id if var is not None else None

                query: Query = self._session.query(models.VariableAttribute).filter(
                    models.VariableAttribute.variable_id == var_id
                )
                count = query.delete()
                if count > 0:
                    updated_on = self._touch(var)
                self._session.commit()
                if count > 0:
                    self._record_change("info", var, updated_on)
            except:
                self._session.rollback()
                raise

    def getf_variable_doc(self, device, name):
        with self._lock:
            var = self._query_variable(device, name)
            return var.doc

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
