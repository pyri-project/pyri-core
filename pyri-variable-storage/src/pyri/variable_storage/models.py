from sqlalchemy import BigInteger, Boolean, Column, Index, Integer, String, LargeBinary, ForeignKey, Text
from sqlalchemy.orm import declarative_base, relationship, backref
from enum import IntEnum

from sqlalchemy.sql.schema import UniqueConstraint

Base = declarative_base()


class VariablePersistence(IntEnum):
    TEMPORARY = 0
    NORMAL = 1
    PERSISTENT = 2
    CONST = 3


class VariableProtectionLevel(IntEnum):
    PRIVATE = 0
    READ_ONLY = 1
    READ_WRITE = 2


class DatabaseInfo(Base):
    """What the database is: key/value rows written when the database is created (see storage.check_database)"""

    __tablename__ = "pyri_database_info"
    key = Column(String(128), primary_key=True)
    value = Column(Text())


class DatabaseCapability(Base):
    """A capability (a storage feature, such as compressed values) used in the database. A reader must support every
    capability with database_required set to open the database, and the capabilities a variable's
    required_capabilities lists to read its value (see storage.SUPPORTED_CAPABILITIES)"""

    __tablename__ = "pyri_database_capabilities"
    name = Column(String(128), primary_key=True)
    version = Column(Integer(), nullable=False, default=1)
    doc = Column(Text())
    # The pyri-variable-storage version that started using it in this database
    required_since = Column(String(128))
    database_required = Column(Boolean(), nullable=False, default=False)


class _SourceInfoColumns:
    """Where a value came from: a com.robotraconteur.sensordata.SensorDataSourceInfo (see
    storage._SourceInfoCodec). Every column is NULL for a value with no source, and each is NULL when its field is
    empty. extended is not stored"""

    source_name = Column(Text())  # source.name
    source_uuid = Column(LargeBinary())  # source.uuid, the 16 bytes
    source_world_pose = Column(LargeBinary())  # Pose: 7 little-endian doubles (orientation w, x, y, z; position)
    source_config_nonce = Column(Text())
    source_params = Column(LargeBinary())  # varvalue{string}, a packed Robot Raconteur message element


class Variable(_SourceInfoColumns, Base):
    __tablename__ = "pyri_variables"
    __table_args__ = (UniqueConstraint("name", "device", name="_unique_var"),)
    id = Column(Integer(), primary_key=True)
    # A globally unique identifier: 12 lowercase Crockford base32 characters (60 random bits), assigned when the
    # variable is added and never changed (overwriting the variable keeps it). See storage.new_variable_uid
    uid = Column(String(16), nullable=False, unique=True, index=True)
    name = Column(String(512), index=True)
    device = Column(String(128))
    datatype = Column(String(128))
    value = Column(LargeBinary())
    reset_value = Column(LargeBinary(), default=None)
    persistence = Column(Integer(), default=VariablePersistence.TEMPORARY)
    default_protection = Column(Integer(), default=VariableProtectionLevel.READ_WRITE)
    doc = Column(Text())
    # Nanoseconds since the Unix epoch, UTC (returned as com.robotraconteur.datetime.DateTimeUTC)
    created_on = Column(BigInteger(), nullable=False)
    updated_on = Column(BigInteger(), nullable=False)
    # Comma-separated names of the capabilities (pyri_database_capabilities) a reader must support to read the value.
    # Empty for a plain packed value
    required_capabilities = Column(Text(), nullable=False, default="")
    # A per-configuration variable keeps its values in pyri_variable_values, one per configuration; value,
    # reset_value and the source_* columns are then unused (None)
    per_configuration = Column(Boolean(), nullable=False, default=False)


class Configuration(Base):
    """A configuration (such as real and sim): the per-configuration variables have a value for each. Exactly one is
    current"""

    __tablename__ = "pyri_configurations"
    name = Column(String(128), primary_key=True)
    doc = Column(Text())
    created_on = Column(String(64))  # ISO 8601, UTC
    is_current = Column(Boolean(), nullable=False, default=False)


class VariableValue(_SourceInfoColumns, Base):
    """The value of a per-configuration variable in one configuration"""

    __tablename__ = "pyri_variable_values"
    __table_args__ = (UniqueConstraint("variable_id", "configuration", name="_unique_variable_value"),)
    value_id = Column(Integer(), primary_key=True)
    variable_id = Column(Integer(), ForeignKey("pyri_variables.id"), nullable=False)
    variable = relationship(
        "Variable", backref=backref("configuration_values", order_by=value_id, cascade="all, delete-orphan")
    )
    configuration = Column(String(128), ForeignKey("pyri_configurations.name"), nullable=False, index=True)
    value = Column(LargeBinary())
    reset_value = Column(LargeBinary())
    updated_on = Column(BigInteger(), nullable=False)  # Nanoseconds since the Unix epoch, UTC


class TagCategory(Base):
    """A tag category: what its tags are for (pyri.plugins.variable_tags). doc and color are the plugin's (or, for a
    user's category, the user's); user_doc and user_color are a user's edits of a plugin's category, which a plugin
    update keeps"""

    __tablename__ = "pyri_tag_categories"
    category = Column(String(128), primary_key=True)
    doc = Column(Text())
    color = Column(String(16))
    user_doc = Column(Text())
    user_color = Column(String(16))
    cardinality = Column(String(16), nullable=False, default="many")  # "one" or "many"
    open_names = Column(Boolean(), nullable=False, default=False)
    bundle_attribute = Column(Boolean(), nullable=False, default=False)
    param_type = Column(String(16), nullable=False, default="none")  # for open names
    source = Column(String(128), nullable=False)  # the plugin name, or "user"
    created_on = Column(String(64))  # ISO 8601, UTC


class TagDefinition(Base):
    """A defined tag name of a category that is not open. color, if set, overrides the category's"""

    __tablename__ = "pyri_tag_definitions"
    category = Column(String(128), primary_key=True)
    name = Column(String(128), primary_key=True)
    doc = Column(Text())
    color = Column(String(16))
    user_doc = Column(Text())
    user_color = Column(String(16))
    param_type = Column(String(16), nullable=False, default="none")
    source = Column(String(128), nullable=False)
    created_on = Column(String(64))


class VariableTag(Base):
    """A tag of a variable: category:name, or category:name=param (param normalized). Unique on (variable, category,
    name)"""

    __tablename__ = "pyri_variables_tags"
    __table_args__ = (
        UniqueConstraint("variable_id", "category", "name", name="_unique_tag"),
        Index("ix_pyri_variables_tags_category_name", "category", "name", "variable_id"),
    )
    tag_id = Column(Integer(), primary_key=True)
    variable_id = Column(Integer(), ForeignKey("pyri_variables.id"))
    variable = relationship("Variable", backref=backref("tags", order_by=tag_id, cascade="all, delete-orphan"))
    category = Column(String(128), nullable=False)
    name = Column(String(128), nullable=False)
    param = Column(Text())
    # Hidden metadata: when, and by whom (the client's node name, or the service) the tag was added
    created_on = Column(String(64))
    source = Column(String(256))


class VariableUserPermission(Base):
    __tablename__ = "pyri_variables_user_permissions"
    __table_args__ = (UniqueConstraint("variable_id", "username", name="_unique_permission"),)
    permission_id = Column(Integer(), primary_key=True)
    variable_id = Column(Integer(), ForeignKey("pyri_variables.id"))
    variable = relationship(
        "Variable", backref=backref("user_permissions", order_by=permission_id, cascade="all, delete-orphan")
    )
    username = Column(String(128))
    permission = Column(Integer())


class VariableGroupPermission(Base):
    __tablename__ = "pyri_variables_group_permissions"
    __table_args__ = (UniqueConstraint("variable_id", "groupname", name="_unique_permission"),)
    permission_id = Column(Integer(), primary_key=True)
    variable_id = Column(Integer(), ForeignKey("pyri_variables.id"))
    variable = relationship(
        "Variable", backref=backref("group_permissions", order_by=permission_id, cascade="all, delete-orphan")
    )
    groupname = Column(String(128))
    permission = Column(Integer())
