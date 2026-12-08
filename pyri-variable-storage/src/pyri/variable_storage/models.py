from sqlalchemy import Boolean, Column, Integer, String, LargeBinary, ForeignKey, Text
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
    extended = Column(LargeBinary())  # packed varvalue{string}


class Variable(Base):
    __tablename__ = "pyri_variables"
    __table_args__ = (UniqueConstraint("name", "device", name="_unique_var"),)
    id = Column(Integer(), primary_key=True)
    name = Column(String(512), index=True)
    device = Column(String(128))
    datatype = Column(String(128))
    value = Column(LargeBinary())
    reset_value = Column(LargeBinary(), default=None)
    persistence = Column(Integer(), default=VariablePersistence.TEMPORARY)
    default_protection = Column(Integer(), default=VariableProtectionLevel.READ_WRITE)
    doc = Column(Text())
    created_on = Column(LargeBinary())  # com.robotraconteur.datetime.TimeSpec2
    updated_on = Column(LargeBinary())  # com.robotraconteur.datetime.TimeSpec2
    # Comma-separated names of the capabilities (pyri_database_capabilities) a reader must support to read the value.
    # Empty for a plain packed value
    required_capabilities = Column(Text(), nullable=False, default="")
    extended = Column(LargeBinary())  # packed varvalue{string}


class VariableTag(Base):
    __tablename__ = "pyri_variables_tags"
    __table_args__ = (UniqueConstraint("variable_id", "tag", name="_unique_tag"),)
    tag_id = Column(Integer(), primary_key=True)
    variable_id = Column(Integer(), ForeignKey("pyri_variables.id"))
    variable = relationship("Variable", backref=backref("tags", order_by=tag_id, cascade="all, delete-orphan"))
    tag = Column(String(128))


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


class VariableAttribute(Base):
    __tablename__ = "pyri_variables_attributes"
    __table_args__ = (UniqueConstraint("variable_id", "name", name="_unique_attribute"),)
    attribute_id = Column(Integer(), primary_key=True)
    variable_id = Column(Integer(), ForeignKey("pyri_variables.id"))
    variable = relationship(
        "Variable", backref=backref("attributes", order_by=attribute_id, cascade="all, delete-orphan")
    )
    name = Column(String(128))
    value = Column(String(1024))
